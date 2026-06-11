---
title: Swarm多代理协作系统实现
category: AI知识
direction: AI应用开发
tech: 多Agent协作
tags:
  - 多Agent系统
  - 协作架构
  - 进程管理
  - 通信机制
created: 2026-04-09
complexity: ⭐⭐⭐
project: claude-code
---

## 业务背景

在复杂的AI任务处理中，单一Agent往往面临以下挑战：

1. **任务复杂度过高**：单个Agent难以处理需要多种专业技能的复合任务
2. **并行处理需求**：某些子任务可以并行执行以提高效率
3. **资源隔离要求**：不同任务需要独立的执行环境和权限控制
4. **容错和恢复**：单点故障可能导致整个任务失败

claude-code项目通过Swarm（群体）系统解决这一问题，实现了Leader-Teammate多代理协作架构。Leader Agent负责任务分解和协调，Teammate Agent负责具体子任务执行。

核心业务场景包括：
- **代码重构**：Leader分析整体架构，Teammate并行处理不同模块
- **测试执行**：Leader制定测试计划，Teammate并行运行不同测试套件
- **文档生成**：Leader规划文档结构，Teammate生成不同章节内容
- **问题排查**：Leader统筹排查思路，Teammate并行检查不同组件

## 业务规则与数据设计

### 核心协作模型

```typescript
// Agent角色定义
enum AgentRole {
  LEADER = 'leader',      // 主Agent，负责任务分解和协调
  TEAMMATE = 'teammate'   // 子Agent，负责具体任务执行
}

// 任务类型定义
enum TaskType {
  CODE_REVIEW = 'code_review',
  TESTING = 'testing', 
  DOCUMENTATION = 'documentation',
  DEBUGGING = 'debugging',
  REFACTORING = 'refactoring'
}

// Agent状态管理
type AgentState = {
  id: string;
  role: AgentRole;
  status: 'idle' | 'working' | 'completed' | 'failed';
  currentTask?: string;
  parentAgentId?: string;  // Teammate指向Leader
  childAgentIds?: string[]; // Leader管理的Teammate列表
}

// 协作任务定义
type CollaborationTask = {
  id: string;
  type: TaskType;
  description: string;
  assignedTo?: string;     // 分配给哪个Agent
  dependencies?: string[]; // 依赖的其他任务
  status: 'pending' | 'in_progress' | 'completed' | 'failed';
  result?: any;
}
```

### 后端架构设计

```mermaid
graph TD
    A[Leader Agent] --> B{选择后端类型}
    B -->|进程内模式| C[InProcessBackend]
    B -->|终端窗格模式| D[PaneBackendExecutor]
    
    C --> E[AsyncLocalStorage隔离]
    C --> F[共享资源<br/>API客户端/MCP连接]
    C --> G[文件邮箱通信]
    
    D --> H[TmuxBackend]
    D --> I[ITermBackend]
    
    H --> J[Tmux窗格分割]
    I --> K[iTerm2窗格分割]
    
    E --> L[Teammate实例]
    F --> L
    G --> L
    J --> M[独立终端Teammate]
    K --> M
    
    L --> N[Leader轮询邮箱]
    M --> N
    N --> O[权限同步]
    N --> P[任务结果汇总]
```

## 完整实现流程

### 1. 后端选择和初始化

```typescript
class SwarmCoordinator {
  private backend: TeammateExecutor | null = null;
  
  async initializeSwarm(): Promise<void> {
    // 1. 检测运行环境和用户配置
    const shouldUseInProcess = this.shouldUseInProcessMode();
    
    if (shouldUseInProcess) {
      this.backend = new InProcessBackend(this.appState);
    } else {
      // 2. 尝试检测可用的窗格后端
      const paneBackend = await this.detectPaneBackend();
      
      if (paneBackend) {
        this.backend = new PaneBackendExecutor(paneBackend, this.appState);
      } else {
        // 3. 回退到进程内模式
        console.warn('未检测到窗格后端，回退到进程内模式');
        this.backend = new InProcessBackend(this.appState);
      }
    }
  }
  
  private shouldUseInProcessMode(): boolean {
    // 非交互式会话强制使用进程内
    if (!process.stdout.isTTY) {
      return true;
    }
    
    // 用户配置检查
    const teammateMode = this.appState.settings.teammateMode;
    if (teammateMode === 'in-process') {
      return true;
    }
    
    // 环境检查
    const hasWindowManager = process.env.TMUX || process.env.TERM_PROGRAM === 'iTerm.app';
    return !hasWindowManager && teammateMode === 'auto';
  }
  
  private async detectPaneBackend(): Promise<PaneBackend | null> {
    // 优先检测tmux
    if (process.env.TMUX) {
      try {
        await execAsync('tmux list-sessions');
        return new TmuxBackend();
      } catch (error) {
        console.warn('Tmux检测失败:', error.message);
      }
    }
    
    // 检测iTerm2
    if (process.env.TERM_PROGRAM === 'iTerm.app') {
      try {
        await execAsync('which it2');
        return new ITermBackend();
      } catch (error) {
        console.warn('iTerm2 CLI检测失败:', error.message);
      }
    }
    
    return null;
  }
}
```

### 2. InProcess后端实现

```typescript
class InProcessBackend implements TeammateExecutor {
  private teammates = new Map<string, TeammateContext>();
  private asyncStorage = new AsyncLocalStorage<TeammateContext>();
  
  constructor(private appState: AppState) {}
  
  async spawn(request: SpawnRequest): Promise<TeammateHandle> {
    // 1. 创建独立的上下文和控制器
    const teammateId = generateTeammateId();
    const abortController = new AbortController();
    
    const context: TeammateContext = {
      id: teammateId,
      parentId: request.parentId,
      task: request.task,
      workingDirectory: request.cwd || this.appState.cwd,
      abortController,
      mailbox: new FileMailbox(teammateId),
      sharedResources: this.createSharedResources()
    };
    
    // 2. 注册到AppState中
    this.teammates.set(teammateId, context);
    this.registerTeammateTask(context);
    
    // 3. 启动Teammate执行循环
    this.startTeammateExecution(context);
    
    return {
      id: teammateId,
      terminate: () => this.terminate(teammateId),
      sendMessage: (msg) => this.sendMessage(teammateId, msg)
    };
  }
  
  private async startTeammateExecution(context: TeammateContext): Promise<void> {
    try {
      // 使用AsyncLocalStorage创建隔离环境
      await this.asyncStorage.run(context, async () => {
        // 创建隔离的QueryEngine实例
        const queryEngine = new QueryEngine({
          cwd: context.workingDirectory,
          tools: this.createIsolatedTools(context),
          commands: this.appState.commands,
          // 共享API客户端和MCP连接以提高效率
          anthropicClient: context.sharedResources.anthropicClient,
          mcpClients: context.sharedResources.mcpClients
        });
        
        // 执行初始任务
        const initialPrompt = this.buildInitialPrompt(context.task);
        
        for await (const message of queryEngine.submitMessage(initialPrompt)) {
          // 处理Teammate的消息输出
          await this.handleTeammateMessage(context, message);
          
          // 检查是否收到终止信号
          if (context.abortController.signal.aborted) {
            break;
          }
          
          // 检查邮箱中的Leader消息
          await this.processLeaderMessages(context);
        }
      });
    } catch (error) {
      await this.handleTeammateError(context, error);
    } finally {
      this.cleanupTeammate(context.id);
    }
  }
  
  private createSharedResources(): SharedResources {
    return {
      // 共享Anthropic客户端，避免重复认证
      anthropicClient: this.appState.anthropicClient,
      // 共享MCP连接，但权限隔离
      mcpClients: this.appState.mcpClients,
      // 共享文件缓存，但读写权限分离
      fileCache: this.appState.fileCache.createReadOnlyView()
    };
  }
  
  private createIsolatedTools(context: TeammateContext): Tool[] {
    // 创建受限的工具集合
    return [
      new RestrictedBashTool(context.workingDirectory),
      new RestrictedFileEditTool(context.workingDirectory),
      // 添加团队协作专用工具
      new TeammateMailboxTool(context.mailbox),
      new TaskProgressTool(context.id)
    ];
  }
}
```

### 3. Tmux后端实现

```typescript
class TmuxBackend implements PaneBackend {
  async createTeammatePaneInSwarmView(request: SpawnRequest): Promise<PaneInfo> {
    const leaderInTmux = this.isLeaderInTmux();
    
    if (leaderInTmux) {
      return await this.createTeammatePaneWithLeader(request);
    } else {
      return await this.createTeammatePaneExternal(request);
    }
  }
  
  private async createTeammatePaneWithLeader(request: SpawnRequest): Promise<PaneInfo> {
    // 1. 分割当前窗口：Leader 30% | Teammate 70%
    const paneResult = await execAsync(
      `tmux split-window -h -p 70 -P -F '#{pane_id}'`
    );
    const paneId = paneResult.stdout.trim();
    
    // 2. 在新窗格中启动Teammate
    const teammateCommand = this.buildTeammateCommand(request);
    await execAsync(`tmux send-keys -t ${paneId} '${teammateCommand}' Enter`);
    
    // 3. 设置窗格标题
    await execAsync(`tmux select-pane -t ${paneId} -T 'Teammate-${request.task.type}'`);
    
    return {
      paneId,
      windowId: await this.getCurrentWindowId(),
      sessionId: await this.getCurrentSessionId()
    };
  }
  
  private async createTeammatePaneExternal(request: SpawnRequest): Promise<PaneInfo> {
    // 1. 创建或附加到swarm会话
    const sessionName = 'claude-swarm';
    const windowName = 'swarm-view';
    
    try {
      // 尝试创建新会话
      await execAsync(`tmux new-session -d -s ${sessionName} -n ${windowName}`);
    } catch (error) {
      // 会话已存在，使用现有会话
    }
    
    // 2. 在swarm-view窗口中创建新窗格
    const paneResult = await execAsync(
      `tmux split-window -t ${sessionName}:${windowName} -h -P -F '#{pane_id}'`
    );
    const paneId = paneResult.stdout.trim();
    
    // 3. 重新平衡窗格布局（平铺模式）
    await this.rebalancePanesTiled(sessionName, windowName);
    
    // 4. 启动Teammate
    const teammateCommand = this.buildTeammateCommand(request);
    await execAsync(`tmux send-keys -t ${paneId} '${teammateCommand}' Enter`);
    
    return { paneId, windowId: windowName, sessionId: sessionName };
  }
  
  private async rebalancePanesTiled(sessionName: string, windowName: string): Promise<void> {
    // 获取当前窗格数量
    const panesResult = await execAsync(
      `tmux list-panes -t ${sessionName}:${windowName} -F '#{pane_id}'`
    );
    const paneCount = panesResult.stdout.trim().split('\n').length;
    
    if (paneCount <= 4) {
      // 使用tiled布局，适合少量窗格
      await execAsync(`tmux select-layout -t ${sessionName}:${windowName} tiled`);
    } else {
      // 使用main-horizontal，主窗格在上方
      await execAsync(`tmux select-layout -t ${sessionName}:${windowName} main-horizontal`);
    }
  }
  
  private buildTeammateCommand(request: SpawnRequest): string {
    // 构建启动Teammate的命令
    const envVars = [
      `TEAMMATE_ID=${request.teammateId}`,
      `PARENT_AGENT_ID=${request.parentId}`,
      `TASK_TYPE=${request.task.type}`,
      `WORKING_DIR=${request.cwd}`
    ];
    
    return `${envVars.join(' ')} claude-code teammate --task="${request.task.description}"`;
  }
  
  private isLeaderInTmux(): boolean {
    return !!process.env.TMUX;
  }
}
```

### 4. 邮箱通信机制

```typescript
class FileMailbox {
  private mailboxPath: string;
  private pollInterval = 500; // 500ms轮询间隔
  
  constructor(private agentId: string) {
    this.mailboxPath = path.join(tmpdir(), `claude-mailbox-${agentId}.jsonl`);
  }
  
  async sendMessage(recipientId: string, message: TeammateMessage): Promise<void> {
    const recipientMailbox = path.join(tmpdir(), `claude-mailbox-${recipientId}.jsonl`);
    
    const envelope = {
      id: generateMessageId(),
      timestamp: Date.now(),
      from: this.agentId,
      to: recipientId,
      message
    };
    
    // 原子性写入，避免并发冲突
    await this.atomicAppend(recipientMailbox, JSON.stringify(envelope));
  }
  
  async pollForMessages(): Promise<TeammateMessage[]> {
    if (!fs.existsSync(this.mailboxPath)) {
      return [];
    }
    
    try {
      const content = await fs.promises.readFile(this.mailboxPath, 'utf8');
      const lines = content.trim().split('\n').filter(Boolean);
      
      const messages: TeammateMessage[] = [];
      const processedLines: string[] = [];
      
      for (const line of lines) {
        try {
          const envelope = JSON.parse(line);
          
          // 检查消息是否已处理
          if (!this.isMessageProcessed(envelope.id)) {
            messages.push(envelope.message);
            this.markMessageProcessed(envelope.id);
          } else {
            // 已处理的消息保留在邮箱中
            processedLines.push(line);
          }
        } catch (error) {
          // 保留无法解析的行
          processedLines.push(line);
        }
      }
      
      // 清理已处理的消息
      if (processedLines.length !== lines.length) {
        await this.atomicWrite(this.mailboxPath, processedLines.join('\n') + '\n');
      }
      
      return messages;
      
    } catch (error) {
      console.warn(`邮箱读取失败 ${this.mailboxPath}:`, error.message);
      return [];
    }
  }
  
  private async atomicWrite(filePath: string, content: string): Promise<void> {
    const tempPath = `${filePath}.tmp.${Date.now()}`;
    
    try {
      await fs.promises.writeFile(tempPath, content, 'utf8');
      await fs.promises.rename(tempPath, filePath);
    } catch (error) {
      // 清理临时文件
      try {
        await fs.promises.unlink(tempPath);
      } catch {}
      throw error;
    }
  }
  
  private async atomicAppend(filePath: string, line: string): Promise<void> {
    const lockPath = `${filePath}.lock`;
    const maxRetries = 10;
    let retries = 0;
    
    while (retries < maxRetries) {
      try {
        // 尝试获取锁
        await fs.promises.writeFile(lockPath, process.pid.toString(), { flag: 'wx' });
        
        // 获得锁，执行追加
        await fs.promises.appendFile(filePath, line + '\n', 'utf8');
        
        // 释放锁
        await fs.promises.unlink(lockPath);
        return;
        
      } catch (error) {
        if (error.code === 'EEXIST') {
          // 锁被其他进程持有，等待后重试
          retries++;
          await sleep(Math.random() * 100); // 随机等待避免雷群
          continue;
        }
        
        // 其他错误，尝试清理锁后重试
        try {
          await fs.promises.unlink(lockPath);
        } catch {}
        
        if (retries >= maxRetries - 1) {
          throw error;
        }
        
        retries++;
        await sleep(100);
      }
    }
    
    throw new Error('邮箱写入超过最大重试次数');
  }
}
```

### 5. 权限同步机制

```typescript
class PermissionSynchronizer {
  private pendingRequests = new Map<string, PermissionRequest>();
  
  async requestPermissionFromLeader(
    teammateId: string,
    toolName: string,
    input: any,
    reason: string
  ): Promise<boolean> {
    
    const requestId = generateRequestId();
    const request: PermissionRequest = {
      id: requestId,
      teammateId,
      toolName,
      input: this.sanitizeInput(input),
      reason,
      timestamp: Date.now()
    };
    
    // 1. 记录待处理请求
    this.pendingRequests.set(requestId, request);
    
    // 2. 发送权限请求给Leader
    const message = createPermissionRequestMessage(request);
    await this.mailbox.sendMessage(request.leaderAgentId, message);
    
    // 3. 轮询等待响应
    const timeout = 60000; // 60秒超时
    const startTime = Date.now();
    
    while (Date.now() - startTime < timeout) {
      const messages = await this.mailbox.pollForMessages();
      
      for (const msg of messages) {
        if (msg.type === 'permission_response' && msg.requestId === requestId) {
          // 清理请求记录
          this.pendingRequests.delete(requestId);
          
          return msg.approved;
        }
      }
      
      await sleep(500); // 轮询间隔
    }
    
    // 超时处理
    this.pendingRequests.delete(requestId);
    throw new Error(`权限请求超时: ${toolName}`);
  }
  
  async handlePermissionResponse(
    leaderAgent: Agent,
    request: PermissionRequest
  ): Promise<void> {
    
    // 1. 在Leader UI中显示权限请求
    const userApproval = await leaderAgent.userInterface.requestPermission({
      title: `Teammate权限请求`,
      description: `Agent ${request.teammateId} 请求执行 ${request.toolName}`,
      details: {
        工具: request.toolName,
        参数: request.input,
        原因: request.reason,
        请求时间: new Date(request.timestamp).toLocaleString()
      },
      options: ['批准', '拒绝', '批准此类操作']
    });
    
    // 2. 发送响应给Teammate
    const response = createPermissionResponseMessage({
      requestId: request.id,
      approved: userApproval.approved,
      createRule: userApproval.createRule
    });
    
    await this.mailbox.sendMessage(request.teammateId, response);
    
    // 3. 如果用户选择创建规则，更新权限配置
    if (userApproval.createRule) {
      await this.createAutoApprovalRule(request);
    }
  }
  
  private async createAutoApprovalRule(request: PermissionRequest): Promise<void> {
    const rule: PermissionRule = {
      pattern: `teammate:${request.toolName}`,
      action: PermissionResult.ALLOW,
      reason: `Teammate ${request.toolName} 工具自动批准`,
      conditions: {
        scope: ['teammate'],
        inputPattern: this.extractInputPattern(request.input)
      }
    };
    
    await this.appState.settings.addPermissionRule(rule);
  }
}
```

## 关键代码实现

### 任务分解和派发器

```typescript
class TaskDecomposer {
  async decomposeTask(
    task: string,
    context: TaskContext
  ): Promise<CollaborationPlan> {
    
    // 1. 使用AI分析任务复杂度
    const analysis = await this.analyzeTaskComplexity(task, context);
    
    if (analysis.complexity === 'simple') {
      // 简单任务，单Agent处理
      return {
        strategy: 'single_agent',
        tasks: [{ id: '1', description: task, assignedTo: 'leader' }]
      };
    }
    
    // 2. 复杂任务，生成分解计划
    const decomposition = await this.generateDecompositionPlan(task, context);
    
    // 3. 分析任务依赖关系
    const dependencies = this.analyzeDependencies(decomposition.subtasks);
    
    // 4. 确定并行执行策略
    const executionPlan = this.createExecutionPlan(decomposition.subtasks, dependencies);
    
    return {
      strategy: 'multi_agent',
      tasks: executionPlan.tasks,
      dependencies: executionPlan.dependencies,
      maxConcurrency: this.calculateOptimalConcurrency(executionPlan)
    };
  }
  
  private async analyzeTaskComplexity(
    task: string, 
    context: TaskContext
  ): Promise<TaskAnalysis> {
    
    const prompt = `
分析以下任务的复杂度和是否适合多Agent协作：

任务描述: ${task}
项目上下文: ${context.projectInfo}
可用资源: ${context.availableTools.join(', ')}

请分析：
1. 任务复杂度（simple/medium/complex）
2. 是否可以分解为并行子任务
3. 预估需要的Agent数量
4. 主要的技能需求

以JSON格式回答。
`;
    
    const response = await this.llmClient.complete({
      prompt,
      model: 'claude-3-sonnet-20240229',
      maxTokens: 500
    });
    
    return JSON.parse(response);
  }
  
  private calculateOptimalConcurrency(plan: ExecutionPlan): number {
    // 基于系统资源和任务特性计算最优并发数
    const systemCores = os.cpus().length;
    const taskCount = plan.tasks.length;
    const parallelTasks = this.countParallelizableTasks(plan);
    
    // 保守策略：不超过CPU核心数的一半，且不超过4个
    return Math.min(
      Math.floor(systemCores / 2),
      Math.min(parallelTasks, 4),
      taskCount
    );
  }
}
```

### 任务监控和结果汇总

```typescript
class TaskMonitor {
  private taskStatus = new Map<string, TaskStatus>();
  private resultCollector = new Map<string, TaskResult>();
  
  async monitorTaskExecution(plan: CollaborationPlan): Promise<CollaborationResult> {
    
    // 1. 初始化任务状态
    for (const task of plan.tasks) {
      this.taskStatus.set(task.id, {
        status: 'pending',
        startTime: null,
        endTime: null,
        errors: []
      });
    }
    
    // 2. 启动任务执行监控
    const executionPromises = plan.tasks.map(task => 
      this.executeTask(task, plan.dependencies)
    );
    
    // 3. 等待所有任务完成
    const results = await Promise.allSettled(executionPromises);
    
    // 4. 汇总结果
    return this.aggregateResults(results, plan);
  }
  
  private async executeTask(
    task: CollaborationTask,
    dependencies: Map<string, string[]>
  ): Promise<TaskResult> {
    
    // 1. 等待依赖任务完成
    const deps = dependencies.get(task.id) || [];
    await this.waitForDependencies(deps);
    
    // 2. 分配Agent执行任务
    const agent = await this.assignAgent(task);
    
    // 3. 开始执行
    this.updateTaskStatus(task.id, 'running');
    
    try {
      const result = await agent.executeTask(task);
      
      this.updateTaskStatus(task.id, 'completed');
      this.resultCollector.set(task.id, result);
      
      return result;
      
    } catch (error) {
      this.updateTaskStatus(task.id, 'failed', error);
      throw error;
    }
  }
  
  private async waitForDependencies(dependencyIds: string[]): Promise<void> {
    const checkInterval = 1000; // 1秒检查间隔
    
    while (true) {
      const allCompleted = dependencyIds.every(id => {
        const status = this.taskStatus.get(id);
        return status?.status === 'completed';
      });
      
      if (allCompleted) {
        break;
      }
      
      // 检查是否有依赖任务失败
      const failedDeps = dependencyIds.filter(id => {
        const status = this.taskStatus.get(id);
        return status?.status === 'failed';
      });
      
      if (failedDeps.length > 0) {
        throw new Error(`依赖任务失败: ${failedDeps.join(', ')}`);
      }
      
      await sleep(checkInterval);
    }
  }
  
  private aggregateResults(
    results: PromiseSettledResult<TaskResult>[],
    plan: CollaborationPlan
  ): CollaborationResult {
    
    const successful: TaskResult[] = [];
    const failed: TaskError[] = [];
    
    results.forEach((result, index) => {
      const task = plan.tasks[index];
      
      if (result.status === 'fulfilled') {
        successful.push(result.value);
      } else {
        failed.push({
          taskId: task.id,
          error: result.reason,
          task: task
        });
      }
    });
    
    return {
      totalTasks: plan.tasks.length,
      successful: successful.length,
      failed: failed.length,
      results: successful,
      errors: failed,
      executionTime: this.calculateTotalExecutionTime(),
      efficiency: this.calculateEfficiency(plan, results)
    };
  }
}
```

## 遇到的问题与解决过程

### 问题1：Agent间状态同步延迟

**现象**：Teammate Agent的状态更新无法及时反映到Leader，导致重复任务分配。

**排查过程**：
1. 发现文件邮箱轮询间隔过长（2秒）
2. 高并发场景下文件锁竞争严重
3. 状态更新消息丢失或延迟

**解决方案**：
```typescript
class RealtimeStateSync {
  private stateChannel: EventEmitter = new EventEmitter();
  private stateSnapshot = new Map<string, AgentState>();
  
  constructor() {
    // 启用内存状态缓存
    this.setupStateCache();
    // 减少轮询间隔
    this.setupFastPolling();
  }
  
  async updateAgentState(agentId: string, update: Partial<AgentState>): Promise<void> {
    // 1. 立即更新内存状态
    const currentState = this.stateSnapshot.get(agentId) || this.createDefaultState(agentId);
    const newState = { ...currentState, ...update };
    
    this.stateSnapshot.set(agentId, newState);
    
    // 2. 触发实时事件
    this.stateChannel.emit('state-change', { agentId, state: newState });
    
    // 3. 异步持久化到邮箱
    setImmediate(() => {
      this.persistStateUpdate(agentId, newState);
    });
  }
  
  private setupFastPolling(): void {
    // 对关键状态变更使用100ms快速轮询
    setInterval(async () => {
      const criticalUpdates = await this.pollCriticalUpdates();
      for (const update of criticalUpdates) {
        this.stateChannel.emit('critical-update', update);
      }
    }, 100);
  }
}
```

### 问题2：资源竞争和死锁

**现象**：多个Teammate同时访问同一文件时发生冲突，甚至出现死锁。

**根因分析**：
- 文件锁机制过于简单，未考虑读写锁区分
- 缺乏超时机制和死锁检测
- Agent间缺乏资源协调机制

**解决方案**：
```typescript
class ResourceCoordinator {
  private resourceLocks = new Map<string, ResourceLock>();
  private lockQueue = new Map<string, LockRequest[]>();
  
  async acquireResourceLock(
    agentId: string,
    resource: string,
    lockType: 'read' | 'write',
    timeout: number = 30000
  ): Promise<ResourceLock> {
    
    const request: LockRequest = {
      agentId,
      resource,
      lockType,
      timestamp: Date.now(),
      timeout
    };
    
    // 1. 检查资源是否可用
    if (this.canAcquireLock(resource, lockType)) {
      return this.grantLock(request);
    }
    
    // 2. 加入等待队列
    if (!this.lockQueue.has(resource)) {
      this.lockQueue.set(resource, []);
    }
    
    this.lockQueue.get(resource)!.push(request);
    
    // 3. 等待锁释放
    return new Promise((resolve, reject) => {
      const timeoutId = setTimeout(() => {
        this.removeFromQueue(resource, request);
        reject(new Error(`资源锁获取超时: ${resource}`));
      }, timeout);
      
      request.onGranted = (lock: ResourceLock) => {
        clearTimeout(timeoutId);
        resolve(lock);
      };
    });
  }
  
  private canAcquireLock(resource: string, lockType: 'read' | 'write'): boolean {
    const currentLock = this.resourceLocks.get(resource);
    
    if (!currentLock) {
      return true; // 资源空闲
    }
    
    if (lockType === 'read' && currentLock.type === 'read') {
      return true; // 多读锁兼容
    }
    
    return false; // 写锁互斥
  }
  
  async releaseLock(lockId: string): Promise<void> {
    const lock = this.findLockById(lockId);
    if (!lock) return;
    
    // 1. 释放当前锁
    this.resourceLocks.delete(lock.resource);
    
    // 2. 处理等待队列
    const queue = this.lockQueue.get(lock.resource);
    if (!queue || queue.length === 0) {
      return;
    }
    
    // 3. 按FIFO顺序分配锁，优先考虑读锁批量分配
    this.processLockQueue(lock.resource);
  }
  
  private processLockQueue(resource: string): void {
    const queue = this.lockQueue.get(resource);
    if (!queue || queue.length === 0) return;
    
    const firstRequest = queue[0];
    
    if (firstRequest.lockType === 'write') {
      // 写锁：只分配给第一个请求
      const request = queue.shift()!;
      const lock = this.grantLock(request);
      request.onGranted?.(lock);
    } else {
      // 读锁：批量分配给连续的读请求
      const readRequests: LockRequest[] = [];
      
      while (queue.length > 0 && queue[0].lockType === 'read') {
        readRequests.push(queue.shift()!);
      }
      
      for (const request of readRequests) {
        const lock = this.grantLock(request);
        request.onGranted?.(lock);
      }
    }
  }
}
```

### 问题3：任务分解策略不当

**现象**：某些任务被过度分解，导致通信开销大于执行收益。

**解决方案**：智能分解决策器
```typescript
class TaskDecompositionOptimizer {
  private executionHistory = new Map<string, ExecutionMetrics>();
  
  async optimizeDecomposition(
    task: string,
    context: TaskContext
  ): Promise<DecompositionStrategy> {
    
    // 1. 分析历史执行数据
    const historical = this.findSimilarTasks(task);
    const baseline = await this.estimateSingleAgentCost(task, context);
    
    // 2. 生成多种分解方案
    const strategies = await this.generateAlternativeStrategies(task, context);
    
    // 3. 评估各方案的成本效益
    const evaluations = await Promise.all(
      strategies.map(strategy => this.evaluateStrategy(strategy, baseline))
    );
    
    // 4. 选择最优策略
    const bestStrategy = this.selectOptimalStrategy(evaluations);
    
    // 5. 记录决策用于学习
    this.recordDecompositionDecision(task, bestStrategy, evaluations);
    
    return bestStrategy;
  }
  
  private async evaluateStrategy(
    strategy: DecompositionStrategy,
    baseline: CostEstimate
  ): Promise<StrategyEvaluation> {
    
    const estimatedCosts = {
      execution: await this.estimateExecutionCost(strategy),
      communication: this.estimateCommunicationCost(strategy),
      coordination: this.estimateCoordinationCost(strategy),
      overhead: this.estimateOverheadCost(strategy)
    };
    
    const totalCost = Object.values(estimatedCosts).reduce((a, b) => a + b, 0);
    const efficiency = baseline.cost / totalCost;
    const parallelization = this.calculateParallelizationBenefit(strategy);
    
    return {
      strategy,
      costs: estimatedCosts,
      totalCost,
      efficiency,
      parallelizationBenefit: parallelization,
      score: efficiency * parallelization * this.getReliabilityFactor(strategy)
    };
  }
}
```

## 可复用经验

### 1. 多Agent系统设计模式

**核心原则**：
- **单一职责**：每个Agent专注于特定领域或任务类型
- **松耦合通信**：通过消息传递而非共享状态进行协作  
- **容错设计**：任何单个Agent失败不应影响整个系统
- **资源隔离**：不同Agent拥有独立的执行环境和权限

### 2. 通信机制选择策略

```typescript
enum CommunicationPattern {
  FILE_MAILBOX = 'file_mailbox',     // 跨进程，持久化，容错性好
  MEMORY_CHANNEL = 'memory_channel', // 进程内，高性能，实时性好  
  SOCKET_IPC = 'socket_ipc',         // 跨机器，网络通信，扩展性好
  SHARED_MEMORY = 'shared_memory'    // 同机器，极高性能，复杂度高
}

// 根据部署模式选择通信机制
function selectCommunicationPattern(deployment: DeploymentMode): CommunicationPattern {
  switch (deployment) {
    case 'single_process':
      return CommunicationPattern.MEMORY_CHANNEL;
    case 'multi_process_local':
      return CommunicationPattern.FILE_MAILBOX;
    case 'distributed':
      return CommunicationPattern.SOCKET_IPC;
    case 'high_performance':
      return CommunicationPattern.SHARED_MEMORY;
  }
}
```

### 3. 任务分解启发式规则

**分解判断条件**：
```typescript
function shouldDecomposeTask(task: TaskAnalysis): boolean {
  return (
    task.estimatedDuration > 300 && // 超过5分钟
    task.parallelizableComponents >= 2 && // 至少2个可并行部分
    task.complexity > 'medium' && // 中等以上复杂度
    task.resourceRequirements.diverse && // 需要多种资源
    !task.hasStrictOrdering // 没有严格的顺序依赖
  );
}
```

### 4. 优雅关闭和清理机制

```typescript
class GracefulShutdown {
  private shutdownHooks: Array<() => Promise<void>> = [];
  
  registerShutdownHook(hook: () => Promise<void>): void {
    this.shutdownHooks.push(hook);
  }
  
  async shutdown(signal: string): Promise<void> {
    console.log(`收到${signal}信号，开始优雅关闭...`);
    
    // 1. 停止接受新任务
    this.stopAcceptingNewTasks();
    
    // 2. 等待当前任务完成（最多30秒）
    await this.waitForCurrentTasks(30000);
    
    // 3. 终止所有Teammate
    await this.terminateAllTeammates();
    
    // 4. 执行清理钩子
    for (const hook of this.shutdownHooks) {
      try {
        await hook();
      } catch (error) {
        console.error('关闭钩子执行失败:', error);
      }
    }
    
    // 5. 清理临时资源
    await this.cleanupTempResources();
  }
}
```

## 适用场景

### 直接适用场景

- **代码生成工具**：主Agent分析需求，子Agent生成不同模块代码
- **测试自动化**：主Agent制定测试策略，子Agent并行执行测试套件  
- **文档处理**：主Agent规划文档结构，子Agent生成各章节内容
- **数据处理管道**：主Agent协调流程，子Agent处理不同数据源

### 需要适配的场景

- **Web服务**：通信机制改为HTTP API或WebSocket
- **微服务架构**：每个Agent作为独立服务部署
- **云函数**：Agent作为无服务器函数，通过消息队列协作
- **容器化部署**：每个Agent运行在独立容器中

### 技术栈要求

- **进程管理经验**：理解进程生命周期、信号处理、资源隔离
- **异步编程**：熟练使用Promise、async/await、事件驱动模式
- **IPC通信**：了解进程间通信的各种方式和适用场景
- **资源管理**：文件锁、内存管理、连接池等资源协调经验
- **终端工具**：tmux、screen等终端多窗格工具的使用和API

## 相关页面

- [[langchain4j-agents]] — LangChain4j 多 Agent 编排（Java 声明式注解方式）
