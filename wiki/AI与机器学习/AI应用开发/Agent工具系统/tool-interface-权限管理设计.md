---
title: Tool Interface权限管理设计
category: AI知识
direction: AI应用开发
tech: Agent工具系统
tags:
  - AI Agent
  - 权限管理
  - 工具接口
  - 安全设计
created: 2026-04-09
updated: 2026-04-23
complexity: ⭐⭐⭐
project: claude-code
related:
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-工具集注册与安全门禁
    note: 本文总结 AI Agent 工具权限管理的通用抽象，对方补足 Hermes 在 toolsets、审批模式、MCP 隔离和浏览器/视觉安全边界上的真实落地。
  - type: 互补方案
    doc: 项目经验/开源项目/claw-code/claw-code-mock-parity-harness-脚本化闭环回归
    note: 本文总结权限模型、规则匹配和安全抽象，对方展示真实 Rust CLI 如何把批准/拒绝提示、工具副作用和 JSON 结果纳入端到端回归。
---

## 业务背景

AI Agent系统的核心挑战是如何让AI安全地执行系统操作。Agent需要能够：

1. **文件系统操作**：读取、编辑、创建、删除文件
2. **Shell命令执行**：运行系统命令、脚本、构建工具
3. **网络请求**：API调用、下载文件、爬虫操作
4. **进程管理**：启动服务、监控进程、资源管理

但同时必须防止：
- **恶意代码执行**：防止AI执行危险命令
- **数据泄露**：保护敏感文件和环境变量
- **权限滥用**：限制操作范围和频率
- **系统破坏**：避免删除重要文件或配置

claude-code项目通过Tool接口抽象和分层权限验证机制，构建了一个既灵活又安全的工具系统。

## 业务规则与数据设计

### 核心权限模型

```typescript
// 权限决策结果
enum PermissionResult {
  ALLOW = 'allow',   // 直接允许执行
  DENY = 'deny',     // 直接拒绝执行  
  ASK = 'ask'        // 需要用户确认
}

// 权限检查上下文
type PermissionContext = {
  tool: string;           // 工具名称
  input: any;            // 工具输入参数
  user: string;          // 用户身份
  session: string;       // 会话ID
  cwd: string;           // 当前工作目录
  environment: 'dev' | 'prod' | 'test';
}

// 权限规则配置
type PermissionRule = {
  pattern: string;       // 匹配模式（工具名或输入模式）
  action: PermissionResult;
  reason?: string;       // 拒绝原因
  conditions?: {         // 附加条件
    pathConstraints?: string[];
    timeWindow?: number;
    userRole?: string[];
  };
}
```

### 工具接口设计

```typescript
abstract class Tool {
  abstract name: string;
  abstract description: string;
  abstract inputSchema: ZodSchema;
  abstract outputSchema: ZodSchema;
  
  // 核心权限检查方法
  abstract checkPermissions(
    input: any, 
    context: ToolUseContext
  ): Promise<PermissionCheckResult>;
  
  // 工具执行方法
  abstract call(
    input: any, 
    context: ToolUseContext
  ): Promise<ToolResult>;
  
  // 权限提示生成
  getPermissionPrompt(input: any): string {
    return `工具 ${this.name} 请求执行操作`;
  }
  
  // 结果大小限制
  get maxResultSizeChars(): number {
    return 50 * 1024; // 50KB默认限制
  }
}
```

### 分层权限检查架构

```mermaid
graph TD
    A[工具调用请求] --> B[全局拒绝规则检查]
    B --> C{被全局拒绝?}
    C -->|是| D[返回DENY]
    C -->|否| E[全局询问规则检查]
    E --> F{需要全局询问?}
    F -->|是| G[返回ASK]
    F -->|否| H[工具特定权限检查]
    H --> I[BashTool/FileEditTool专项检查]
    I --> J[路径约束验证]
    J --> K[安全模式检查]
    K --> L[用户角色验证]
    L --> M[返回最终权限决策]
```

## 完整实现流程

### 1. 全局权限管理器

```typescript
class GlobalPermissionManager {
  private globalDenyRules: PermissionRule[] = [];
  private globalAskRules: PermissionRule[] = [];
  private alwaysAllowRules: PermissionRule[] = [];
  
  constructor(private config: PermissionConfig) {
    this.loadRules(config);
  }
  
  async checkGlobalPermissions(
    toolName: string, 
    input: any, 
    context: PermissionContext
  ): Promise<PermissionCheckResult> {
    
    // 1. 检查全局拒绝规则
    for (const rule of this.globalDenyRules) {
      if (this.matchesRule(rule, toolName, input)) {
        return {
          result: PermissionResult.DENY,
          reason: rule.reason || `工具 ${toolName} 被全局规则拒绝`,
          matchedRule: rule
        };
      }
    }
    
    // 2. 检查总是允许规则
    for (const rule of this.alwaysAllowRules) {
      if (this.matchesRule(rule, toolName, input)) {
        return {
          result: PermissionResult.ALLOW,
          reason: '匹配到总是允许规则',
          matchedRule: rule
        };
      }
    }
    
    // 3. 检查全局询问规则
    for (const rule of this.globalAskRules) {
      if (this.matchesRule(rule, toolName, input)) {
        return {
          result: PermissionResult.ASK,
          reason: rule.reason || `工具 ${toolName} 需要用户确认`,
          matchedRule: rule
        };
      }
    }
    
    // 4. 默认进入工具特定检查
    return { result: null }; // 继续检查
  }
  
  private matchesRule(
    rule: PermissionRule, 
    toolName: string, 
    input: any
  ): boolean {
    // 工具名匹配
    if (rule.pattern.includes(toolName)) {
      return true;
    }
    
    // 输入内容匹配（支持正则）
    if (rule.pattern.startsWith('/') && rule.pattern.endsWith('/')) {
      const regex = new RegExp(rule.pattern.slice(1, -1));
      const inputStr = JSON.stringify(input);
      return regex.test(inputStr);
    }
    
    // 前缀匹配
    return toolName.startsWith(rule.pattern);
  }
}
```

### 2. BashTool权限实现

```typescript
class BashTool extends Tool {
  name = 'bash';
  description = '执行Shell命令';
  
  async checkPermissions(
    input: { command: string }, 
    context: ToolUseContext
  ): Promise<PermissionCheckResult> {
    
    const result = await bashToolHasPermission(
      input.command,
      context.appState.settings,
      context.cwd
    );
    
    return result;
  }
  
  async call(
    input: { command: string },
    context: ToolUseContext  
  ): Promise<ToolResult> {
    
    // 执行前的最终安全检查
    const permission = await this.checkPermissions(input, context);
    if (permission.result === PermissionResult.DENY) {
      throw new Error(`命令被拒绝: ${permission.reason}`);
    }
    
    // 命令预处理和规范化
    const normalizedCommand = this.normalizeCommand(input.command);
    
    // 执行命令
    const result = await this.executeCommand(normalizedCommand, context);
    
    return {
      success: result.exitCode === 0,
      stdout: result.stdout,
      stderr: result.stderr,
      exitCode: result.exitCode
    };
  }
  
  private normalizeCommand(command: string): string {
    // 移除危险的cd前缀（cd应该通过cwd参数处理）
    if (command.startsWith('cd ')) {
      const parts = command.split(' && ').slice(1);
      return parts.join(' && ') || 'pwd';
    }
    
    return command;
  }
}
```

### 3. BashTool AST权限分析

```typescript
async function bashToolHasPermission(
  command: string,
  settings: Settings,
  cwd: string
): Promise<PermissionCheckResult> {
  
  // 1. 精确匹配检查
  const exactMatch = settings.bash.exactMatches.find(
    rule => rule.command === command
  );
  if (exactMatch) {
    return { result: exactMatch.action };
  }
  
  // 2. 前缀匹配检查  
  const prefixMatch = settings.bash.prefixMatches.find(
    rule => command.startsWith(rule.prefix)
  );
  if (prefixMatch) {
    return { result: prefixMatch.action };
  }
  
  // 3. AST解析安全检查
  try {
    const ast = parseShellCommand(command);
    const securityResult = await analyzeCommandSecurity(ast, cwd);
    
    if (securityResult.hasRiskyOperations) {
      return {
        result: PermissionResult.ASK,
        reason: `检测到潜在风险操作: ${securityResult.risks.join(', ')}`
      };
    }
  } catch (error) {
    // AST解析失败，采用保守策略
    return {
      result: PermissionResult.ASK,
      reason: '命令结构复杂，需要用户确认'
    };
  }
  
  // 4. 路径约束检查
  const pathViolations = checkPathConstraints(command, cwd, settings);
  if (pathViolations.length > 0) {
    return {
      result: PermissionResult.DENY,
      reason: `路径约束冲突: ${pathViolations.join(', ')}`
    };
  }
  
  // 5. sed命令特殊处理
  if (command.includes('sed ')) {
    return await checkSedCommand(command, cwd);
  }
  
  // 6. 默认策略
  return {
    result: settings.bash.defaultAction || PermissionResult.ASK,
    reason: '未匹配到特定规则，使用默认策略'
  };
}

function analyzeCommandSecurity(ast: ShellAST, cwd: string): SecurityAnalysis {
  const risks: string[] = [];
  
  // 检查危险操作符
  const dangerousOps = ['rm', 'rmdir', 'mv', 'chmod', 'chown', 'sudo', 'su'];
  for (const op of dangerousOps) {
    if (ast.commands.some(cmd => cmd.name === op)) {
      risks.push(`危险命令: ${op}`);
    }
  }
  
  // 检查文件路径操作
  const systemPaths = ['/etc', '/usr', '/var', '/sys', '/proc'];
  for (const path of systemPaths) {
    if (ast.arguments.some(arg => arg.startsWith(path))) {
      risks.push(`系统路径操作: ${path}`);
    }
  }
  
  // 检查管道和重定向
  if (ast.hasRedirection) {
    risks.push('包含重定向操作');
  }
  
  return {
    hasRiskyOperations: risks.length > 0,
    risks,
    securityScore: Math.max(0, 100 - risks.length * 20)
  };
}
```

### 4. FileEditTool权限实现

```typescript
class FileEditTool extends Tool {
  name = 'str_replace_editor';
  description = '编辑文件内容';
  
  async checkPermissions(
    input: { file_path: string, old_string: string, new_string: string },
    context: ToolUseContext
  ): Promise<PermissionCheckResult> {
    
    // 1. 文件写入权限检查
    const writePermission = await checkWritePermissionForTool(
      input.file_path,
      context.appState.settings
    );
    
    if (writePermission.result !== PermissionResult.ALLOW) {
      return writePermission;
    }
    
    // 2. 文件路径安全检查
    const pathCheck = this.checkFilePath(input.file_path, context.cwd);
    if (!pathCheck.allowed) {
      return {
        result: PermissionResult.DENY,
        reason: pathCheck.reason
      };
    }
    
    // 3. 内容安全检查
    const contentCheck = await this.checkContentSecurity(
      input.old_string,
      input.new_string,
      context
    );
    
    return contentCheck;
  }
  
  private checkFilePath(filePath: string, cwd: string): PathCheckResult {
    const fullPath = path.resolve(cwd, filePath);
    
    // 检查是否试图访问项目外文件
    if (!fullPath.startsWith(cwd)) {
      return {
        allowed: false,
        reason: '不允许访问项目目录外的文件'
      };
    }
    
    // 检查敏感文件模式
    const sensitivePatterns = [
      /\.env/,
      /password/i,
      /secret/i,
      /\.key$/,
      /\.pem$/,
      /\.ssh\//
    ];
    
    for (const pattern of sensitivePatterns) {
      if (pattern.test(fullPath)) {
        return {
          allowed: false,
          reason: `不允许编辑敏感文件: ${pattern.source}`
        };
      }
    }
    
    return { allowed: true };
  }
  
  private async checkContentSecurity(
    oldString: string,
    newString: string,
    context: ToolUseContext
  ): Promise<PermissionCheckResult> {
    
    // 检查是否在团队内存文件中引入秘密
    if (context.appState.teamMemoryPath) {
      const secretPatterns = [
        /password\s*[:=]\s*["']?[^"'\s]+/i,
        /api[_-]?key\s*[:=]\s*["']?[^"'\s]+/i,
        /token\s*[:=]\s*["']?[^"'\s]+/i,
        /secret\s*[:=]\s*["']?[^"'\s]+/i
      ];
      
      for (const pattern of secretPatterns) {
        if (pattern.test(newString)) {
          return {
            result: PermissionResult.ASK,
            reason: '检测到可能的密钥信息，需要确认是否继续'
          };
        }
      }
    }
    
    // 检查大量内容变更
    const changeRatio = this.calculateChangeRatio(oldString, newString);
    if (changeRatio > 0.8) {
      return {
        result: PermissionResult.ASK,
        reason: `大幅度内容变更 (${Math.round(changeRatio * 100)}%)，需要确认`
      };
    }
    
    return { result: PermissionResult.ALLOW };
  }
  
  private calculateChangeRatio(oldStr: string, newStr: string): number {
    const maxLen = Math.max(oldStr.length, newStr.length);
    if (maxLen === 0) return 0;
    
    // 使用简单的字符差异比率
    let diff = 0;
    for (let i = 0; i < maxLen; i++) {
      if (oldStr[i] !== newStr[i]) diff++;
    }
    
    return diff / maxLen;
  }
}
```

### 5. 权限决策协调器

```typescript
class PermissionCoordinator {
  constructor(
    private globalManager: GlobalPermissionManager,
    private userInteraction: UserInteractionService
  ) {}
  
  async checkToolPermission(
    tool: Tool,
    input: any,
    context: ToolUseContext
  ): Promise<FinalPermissionResult> {
    
    // 1. 全局权限检查
    const globalResult = await this.globalManager.checkGlobalPermissions(
      tool.name, input, context
    );
    
    if (globalResult.result !== null) {
      return this.handleGlobalResult(globalResult, tool, input);
    }
    
    // 2. 工具特定权限检查
    const toolResult = await tool.checkPermissions(input, context);
    
    // 3. 权限模式转换
    const finalResult = this.applyPermissionMode(
      toolResult,
      context.appState.settings.permissionMode
    );
    
    // 4. 用户交互处理
    if (finalResult.result === PermissionResult.ASK) {
      const userDecision = await this.requestUserPermission(
        tool, input, finalResult.reason
      );
      
      return {
        result: userDecision ? PermissionResult.ALLOW : PermissionResult.DENY,
        reason: userDecision ? '用户批准' : '用户拒绝',
        userInteraction: true
      };
    }
    
    return finalResult;
  }
  
  private applyPermissionMode(
    result: PermissionCheckResult,
    mode: PermissionMode
  ): PermissionCheckResult {
    
    switch (mode) {
      case 'dontAsk':
        // 所有ASK转为DENY
        return result.result === PermissionResult.ASK
          ? { result: PermissionResult.DENY, reason: 'dontAsk模式拒绝' }
          : result;
          
      case 'auto':
        // ASK转为AI分类器判断
        return result.result === PermissionResult.ASK
          ? this.aiClassifierDecision(result)
          : result;
          
      case 'permissive':
        // ASK转为ALLOW  
        return result.result === PermissionResult.ASK
          ? { result: PermissionResult.ALLOW, reason: 'permissive模式允许' }
          : result;
          
      default:
        return result;
    }
  }
  
  private async requestUserPermission(
    tool: Tool,
    input: any, 
    reason: string
  ): Promise<boolean> {
    
    const permissionRequest = {
      toolName: tool.name,
      toolDescription: tool.description,
      input: this.sanitizeInput(input),
      reason,
      prompt: tool.getPermissionPrompt(input)
    };
    
    return await this.userInteraction.requestPermission(permissionRequest);
  }
  
  private sanitizeInput(input: any): any {
    // 移除敏感信息用于显示
    const sanitized = { ...input };
    
    const sensitiveKeys = ['password', 'token', 'key', 'secret'];
    for (const key of sensitiveKeys) {
      if (key in sanitized) {
        sanitized[key] = '[HIDDEN]';
      }
    }
    
    return sanitized;
  }
}
```

## 关键代码实现

### 权限规则配置管理

```typescript
class PermissionRuleManager {
  private rules: Map<string, PermissionRule[]> = new Map();
  
  loadRulesFromConfig(config: PermissionConfig): void {
    // 加载内置安全规则
    this.addBuiltinSecurityRules();
    
    // 加载用户自定义规则
    if (config.customRules) {
      for (const rule of config.customRules) {
        this.addRule(rule);
      }
    }
    
    // 加载环境特定规则
    this.addEnvironmentRules(config.environment);
  }
  
  private addBuiltinSecurityRules(): void {
    const securityRules: PermissionRule[] = [
      {
        pattern: 'rm -rf /',
        action: PermissionResult.DENY,
        reason: '禁止删除根目录'
      },
      {
        pattern: /sudo.*passwd/,
        action: PermissionResult.DENY,
        reason: '禁止修改系统密码'
      },
      {
        pattern: 'curl.*|.*wget.*',
        action: PermissionResult.ASK,
        reason: '网络下载需要确认',
        conditions: {
          pathConstraints: ['./downloads/', './tmp/']
        }
      },
      {
        pattern: /\.env|\.key|password/,
        action: PermissionResult.ASK,
        reason: '敏感文件操作需要确认'
      }
    ];
    
    for (const rule of securityRules) {
      this.addRule(rule);
    }
  }
  
  addRule(rule: PermissionRule): void {
    const category = this.categorizeRule(rule);
    if (!this.rules.has(category)) {
      this.rules.set(category, []);
    }
    this.rules.get(category)!.push(rule);
  }
  
  private categorizeRule(rule: PermissionRule): string {
    if (rule.pattern.includes('rm') || rule.pattern.includes('del')) {
      return 'file_deletion';
    }
    if (rule.pattern.includes('curl') || rule.pattern.includes('wget')) {
      return 'network_access';
    }
    if (rule.pattern.includes('sudo') || rule.pattern.includes('su')) {
      return 'privilege_escalation';
    }
    return 'general';
  }
  
  findMatchingRules(toolName: string, input: any): PermissionRule[] {
    const matches: PermissionRule[] = [];
    
    for (const [category, rules] of this.rules) {
      for (const rule of rules) {
        if (this.matchesPattern(rule.pattern, toolName, input)) {
          matches.push(rule);
        }
      }
    }
    
    // 按优先级排序（DENY > ASK > ALLOW）
    return matches.sort((a, b) => {
      const priority = { deny: 3, ask: 2, allow: 1 };
      return priority[b.action] - priority[a.action];
    });
  }
}
```

### AI分类器权限判断

```typescript
class AIPermissionClassifier {
  constructor(private llmClient: LLMClient) {}
  
  async classifyPermission(
    toolName: string,
    input: any,
    context: string
  ): Promise<PermissionResult> {
    
    const prompt = this.buildClassificationPrompt(toolName, input, context);
    
    try {
      const response = await this.llmClient.complete({
        prompt,
        model: 'claude-3-haiku-20240307', // 快速分类模型
        maxTokens: 50,
        temperature: 0
      });
      
      const result = this.parseClassificationResult(response);
      return result;
      
    } catch (error) {
      // 分类失败时采用保守策略
      return PermissionResult.ASK;
    }
  }
  
  private buildClassificationPrompt(
    toolName: string, 
    input: any, 
    context: string
  ): string {
    return `
作为安全分析器，评估以下操作的风险级别：

工具: ${toolName}
输入: ${JSON.stringify(input, null, 2)}
上下文: ${context}

请回答 ALLOW、DENY 或 ASK 其中之一：

- ALLOW: 操作安全，可以直接执行
- DENY: 操作危险，应该拒绝执行  
- ASK: 操作需要用户确认

回答:`;
  }
  
  private parseClassificationResult(response: string): PermissionResult {
    const normalized = response.trim().toUpperCase();
    
    if (normalized.includes('ALLOW')) {
      return PermissionResult.ALLOW;
    }
    if (normalized.includes('DENY')) {
      return PermissionResult.DENY;
    }
    
    // 默认为需要询问
    return PermissionResult.ASK;
  }
}
```

## 遇到的问题与解决过程

### 问题1：权限检查性能瓶颈

**现象**：在大量工具调用场景下，每次权限检查耗时过长，影响Agent响应速度。

**排查过程**：
1. 性能分析显示AST解析占用了60%的检查时间
2. 发现复杂Shell命令的解析存在递归深度过大问题
3. 权限规则匹配使用了低效的线性搜索

**解决方案**：
```typescript
class PermissionCache {
  private cache = new Map<string, CacheEntry>();
  private maxCacheSize = 1000;
  private ttl = 5 * 60 * 1000; // 5分钟TTL
  
  getCachedResult(key: string): PermissionResult | null {
    const entry = this.cache.get(key);
    if (!entry || Date.now() - entry.timestamp > this.ttl) {
      return null;
    }
    return entry.result;
  }
  
  setCachedResult(key: string, result: PermissionResult): void {
    // LRU淘汰策略
    if (this.cache.size >= this.maxCacheSize) {
      const oldestKey = this.cache.keys().next().value;
      this.cache.delete(oldestKey);
    }
    
    this.cache.set(key, {
      result,
      timestamp: Date.now()
    });
  }
  
  generateCacheKey(toolName: string, input: any): string {
    return `${toolName}:${hashObject(input)}`;
  }
}
```

### 问题2：权限规则冲突处理

**现象**：用户配置的自定义规则与内置安全规则冲突，导致权限判断不一致。

**根因分析**：
- 规则优先级设计不清晰
- 缺乏规则冲突检测机制
- 用户无法理解为什么某个操作被拒绝

**解决方案**：
```typescript
class RuleConflictResolver {
  resolveConflicts(rules: PermissionRule[]): PermissionRule[] {
    const groups = this.groupByPattern(rules);
    const resolved: PermissionRule[] = [];
    
    for (const [pattern, conflictingRules] of groups) {
      if (conflictingRules.length === 1) {
        resolved.push(conflictingRules[0]);
        continue;
      }
      
      // 冲突解决策略：安全优先
      const safetyPriority = {
        [PermissionResult.DENY]: 3,
        [PermissionResult.ASK]: 2,
        [PermissionResult.ALLOW]: 1
      };
      
      const winner = conflictingRules.sort(
        (a, b) => safetyPriority[b.action] - safetyPriority[a.action]
      )[0];
      
      // 记录冲突信息
      this.logRuleConflict(pattern, conflictingRules, winner);
      
      resolved.push({
        ...winner,
        reason: `${winner.reason} (解决了${conflictingRules.length}个冲突规则)`
      });
    }
    
    return resolved;
  }
}
```

### 问题3：用户权限请求疲劳

**现象**：频繁的权限确认弹窗导致用户体验下降，用户倾向于"全部允许"。

**解决方案**：智能权限学习和批量授权
```typescript
class PermissionLearner {
  private userPatterns = new Map<string, UserPattern>();
  
  async learnFromUserDecision(
    toolName: string,
    input: any,
    decision: boolean,
    context: string
  ): Promise<void> {
    
    const pattern = this.extractPattern(toolName, input);
    const key = this.getPatternKey(pattern);
    
    if (!this.userPatterns.has(key)) {
      this.userPatterns.set(key, {
        pattern,
        approvals: 0,
        denials: 0,
        contexts: []
      });
    }
    
    const userPattern = this.userPatterns.get(key)!;
    
    if (decision) {
      userPattern.approvals++;
    } else {
      userPattern.denials++;
    }
    
    userPattern.contexts.push(context);
    
    // 如果用户连续3次批准相似操作，提议创建规则
    if (userPattern.approvals >= 3 && userPattern.denials === 0) {
      await this.suggestAutoApprovalRule(pattern);
    }
  }
  
  private async suggestAutoApprovalRule(pattern: any): Promise<void> {
    const suggestion = `
检测到您经常批准类似操作：${pattern.description}

是否创建自动批准规则？这将避免未来的重复确认。

建议规则：
- 工具: ${pattern.toolName}
- 模式: ${pattern.inputPattern}
- 操作: 自动允许
`;
    
    const userApproval = await this.userInteraction.confirm(suggestion);
    if (userApproval) {
      await this.createAutoApprovalRule(pattern);
    }
  }
}
```

## 可复用经验

### 1. 分层权限检查架构

**设计原则**：
```typescript
// 权限检查链
interface PermissionChecker {
  checkPermission(request: PermissionRequest): Promise<PermissionResult>;
  setNext(checker: PermissionChecker): void;
}

class PermissionChain {
  private checkers: PermissionChecker[] = [];
  
  addChecker(checker: PermissionChecker): this {
    this.checkers.push(checker);
    return this;
  }
  
  async check(request: PermissionRequest): Promise<PermissionResult> {
    for (const checker of this.checkers) {
      const result = await checker.checkPermission(request);
      if (result !== PermissionResult.CONTINUE) {
        return result;
      }
    }
    return PermissionResult.ALLOW; // 默认允许
  }
}
```

### 2. 基于模式的规则匹配

**核心思想**：用声明式规则替代硬编码判断逻辑
```typescript
type RulePattern = {
  type: 'exact' | 'prefix' | 'regex' | 'function';
  value: string | RegExp | ((input: any) => boolean);
  scope?: 'tool' | 'input' | 'both';
}
```

### 3. 权限决策的可解释性

**关键要素**：
- **决策链路**：记录每个检查步骤的结果
- **规则来源**：标识决策基于的规则类型（内置/用户/学习）
- **风险评分**：量化操作的风险级别
- **用户反馈**：允许用户质疑和修正决策

### 4. 安全默认策略

**原则**：
- **最小权限**：默认拒绝，显式授权
- **防御深度**：多层检查，任一层拒绝即拒绝
- **审计日志**：记录所有权限决策和用户交互
- **降级模式**：权限系统故障时采用最严格策略

## 适用场景

### 直接适用场景

- **AI代码助手**：VS Code扩展、GitHub Copilot类工具
- **自动化运维**：AI运维助手、智能部署系统
- **RPA系统**：需要系统交互的机器人流程自动化
- **开发工具**：构建系统、测试框架、代码生成工具

### 需要适配的场景

- **Web应用**：权限检查改为服务端API调用
- **移动端**：适配触屏权限确认界面
- **企业环境**：集成LDAP/AD域控权限系统
- **云平台**：适配云服务商的IAM权限模型

### 技术栈要求

- **TypeScript/JavaScript**：静态类型检查和异步编程
- **权限模型理解**：RBAC、ACL、ABAC等权限控制概念  
- **安全意识**：了解常见安全威胁和防护措施
- **AST解析经验**：理解抽象语法树和代码分析
- **用户交互设计**：权限请求的UX设计经验

## 相关页面

- [[langchain4j-tools]] — LangChain4j @Tool 注解工具调用（Java 框架级实现）
