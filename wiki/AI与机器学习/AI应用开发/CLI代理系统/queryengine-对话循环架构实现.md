---
title: QueryEngine对话循环架构实现
category: AI知识
direction: AI应用开发
tech: CLI代理系统
tags:
  - AI Agent
  - 对话系统
  - 异步生成器
  - 上下文管理
  - 多层压缩
  - Token管理
scenes:
  - CLI AI助手的对话循环与工具调用
  - 长对话中token溢出的自动压缩管理
  - AI Agent上下文窗口控制与摘要策略
pitfalls:
  - prompt too long错误触发被动压缩
  - 连续压缩失败导致对话卡死
  - 压缩后关键语义丢失
  - 媒体内容超限被剥离
created: 2026-04-09
updated: 2026-04-23
complexity: ⭐⭐⭐
project: claude-code
related:
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-多入口ai代理平台全景
    note: 本文侧重 CLI Agent 的对话循环实现，对方侧重同一 Agent 内核如何服务 CLI、Gateway、ACP 和 Batch 等多入口。
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-会话持久化与上下文压缩闭环
    note: 本文侧重循环内的上下文管理与工具调用，对方补足 preflight compression、Gateway hygiene、session split 和双存储持久化闭环。
  - type: 互补方案
    doc: 项目经验/开源项目/claw-code/claw-code-自治编码cli项目全景与控制面分层
    note: 本文聚焦 CLI 对话循环与工具执行主链路，对方聚焦开源 CLI Agent 如何把 REPL、状态命令、MCP、插件和诊断入口收束到统一控制面。
  - type: 互补方案
    doc: 项目经验/开源项目/claw-code/claw-code-mock-parity-harness-脚本化闭环回归
    note: 本文解释循环内部实现，对方验证流式文本、权限提示、多工具单轮和插件工具的对外协议面没有漂移。
---

## 业务背景

在构建CLI AI代理系统时，面临的核心挑战是如何设计一个稳定的对话循环架构，能够：

1. **持续处理用户输入**：支持多轮对话，保持会话状态
2. **管理LLM交互**：处理API调用、错误重试、流式响应
3. **执行工具调用**：根据LLM响应触发系统操作并返回结果
4. **控制上下文窗口**：在长对话中管理token限制和内存使用

claude-code项目中的QueryEngine正是为解决这一场景设计的核心架构。

## 业务规则与数据设计

### 核心业务规则

1. **单线程执行**：同一时间只处理一个用户输入，避免状态冲突
2. **异步流控制**：使用异步生成器实现流式响应和中断控制
3. **消息类型区分**：
   - `user` - 用户输入消息
   - `assistant` - AI响应消息
   - `stream_event` - 流式事件（token使用、停止原因）
   - `attachment` - 结构化输出（工具结果、限制信息）
   - `system` - 系统消息（压缩边界、错误信息）

### 关键数据结构

```typescript
// 消息类型定义
type SDKMessage = {
  type: 'user' | 'assistant' | 'stream_event' | 'attachment' | 'system' | 'result'
  content?: string
  usage?: TokenUsage
  stopReason?: string
  attachments?: any[]
}

// QueryEngine配置
type QueryEngineConfig = {
  cwd: string
  tools: Tool[]
  commands: Command[]
  userSpecifiedModel?: ModelSetting
  fallbackModel?: ModelSetting
  maxTurns?: number
  canUseTool: (tool: string, input: any) => PermissionResult
}

// 对话历史存储
type Message = {
  role: 'user' | 'assistant' | 'system'
  content: string | ToolUse[]
  metadata?: any
}
```

## 完整实现流程

### 1. 对话循环入口：ask() 方法

```typescript
async function* ask(config: AskConfig): AsyncGenerator<SDKMessage> {
  // 1. 创建QueryEngine实例
  const engine = new QueryEngine({
    cwd: config.cwd,
    tools: config.tools,
    commands: config.commands,
    // ... 其他配置
  });

  // 2. 调用核心提交方法
  yield* engine.submitMessage(config.prompt);

  // 3. 更新文件状态缓存
  if (config.readFileState) {
    updateFileStateCache(config.readFileState);
  }
}
```

### 2. 核心执行循环：submitMessage() 方法

```mermaid
graph TD
    A[用户输入] --> B[processUserInput处理]
    B --> C{需要查询LLM?}
    C -->|否| D[返回本地命令结果]
    C -->|是| E[调用query函数]
    E --> F[LLM API交互]
    F --> G[处理响应类型]
    G --> H{工具调用?}
    H -->|是| I[执行工具]
    I --> J[收集工具结果]
    J --> E
    H -->|否| K[收集最终响应]
    K --> L[返回result消息]
```

**详细实现步骤：**

```typescript
async function* submitMessage(prompt: string): AsyncGenerator<SDKMessage> {
  // 步骤1: 初始化配置和状态
  const { cwd, tools, commands, userSpecifiedModel, fallbackModel } = this.config;
  let mutableMessages: Message[] = [...this.messages];
  
  // 步骤2: 处理用户输入
  const userInputContext = {
    mutableMessages,
    setMessages: (msgs: Message[]) => { mutableMessages = msgs; },
    tools, commands, appState: this.appState
  };
  
  const {
    messagesFromUserInput,
    shouldQuery,
    allowedTools
  } = await processUserInput(prompt, userInputContext);
  
  mutableMessages.push(...messagesFromUserInput);
  
  // 步骤3: 如果是本地命令，直接返回
  if (!shouldQuery) {
    yield { type: 'result', content: '本地命令执行完成' };
    return;
  }
  
  // 步骤4: 进入LLM交互循环
  const queryConfig = {
    messages: mutableMessages,
    tools: allowedTools,
    model: userSpecifiedModel || fallbackModel,
    systemPrompt: await this.getSystemPrompt(),
    maxTurns: this.config.maxTurns || 25
  };
  
  for await (const message of query(queryConfig)) {
    switch (message.type) {
      case 'assistant':
      case 'user':
        // 记录对话消息
        mutableMessages.push(message);
        yield message;
        break;
        
      case 'stream_event':
        // 更新使用统计
        if (message.usage) {
          this.currentUsage.merge(message.usage);
        }
        if (message.stopReason) {
          this.lastStopReason = message.stopReason;
        }
        yield message;
        break;
        
      case 'attachment':
        // 处理工具结果和结构化输出
        yield message;
        break;
        
      case 'system':
        if (message.subtype === 'compact_boundary') {
          // 触发上下文压缩
          await this.handleContextCompaction(mutableMessages);
        }
        yield message;
        break;
    }
  }
  
  // 步骤5: 返回最终结果
  yield {
    type: 'result',
    duration: Date.now() - startTime,
    turnCount: this.turnCount,
    usage: this.currentUsage,
    cost: calculateCost(this.currentUsage)
  };
}
```

### 3. LLM交互核心：query() 函数

```typescript
async function* query(config: QueryConfig): AsyncGenerator<SDKMessage> {
  let turnCount = 0;
  let allMessages = [...config.messages];
  
  while (turnCount < config.maxTurns) {
    // 1. 检查token限制，必要时压缩
    if (countTokens(allMessages) > getAutoCompactThreshold()) {
      const compactedMessages = await compactConversation(allMessages);
      allMessages = compactedMessages;
      yield { type: 'system', subtype: 'compact_boundary' };
    }
    
    // 2. 构建API请求
    const apiRequest = {
      messages: allMessages,
      tools: config.tools,
      model: config.model,
      system: config.systemPrompt,
      stream: true
    };
    
    // 3. 调用Claude API
    const stream = await anthropic.messages.create(apiRequest);
    
    let assistantMessage = { role: 'assistant', content: [] };
    
    // 4. 处理流式响应
    for await (const event of stream) {
      switch (event.type) {
        case 'content_block_delta':
          if (event.delta.type === 'text') {
            assistantMessage.content.push(event.delta.text);
            yield {
              type: 'stream_event',
              content: event.delta.text
            };
          }
          break;
          
        case 'message_delta':
          if (event.usage) {
            yield {
              type: 'stream_event',
              usage: event.usage,
              stopReason: event.delta.stop_reason
            };
          }
          break;
          
        case 'content_block_start':
          if (event.content_block.type === 'tool_use') {
            // 工具调用开始
            const toolCall = event.content_block;
            assistantMessage.content.push(toolCall);
          }
          break;
      }
    }
    
    // 5. 记录助手消息
    allMessages.push(assistantMessage);
    yield { type: 'assistant', content: assistantMessage };
    
    // 6. 执行工具调用
    const toolCalls = extractToolCalls(assistantMessage);
    if (toolCalls.length === 0) {
      // 没有工具调用，对话结束
      break;
    }
    
    // 7. 并行执行所有工具调用
    const toolResults = await Promise.all(
      toolCalls.map(async (toolCall) => {
        try {
          const tool = config.tools.find(t => t.name === toolCall.name);
          const result = await tool.call(toolCall.input);
          return {
            tool_use_id: toolCall.id,
            content: result,
            is_error: false
          };
        } catch (error) {
          return {
            tool_use_id: toolCall.id,
            content: error.message,
            is_error: true
          };
        }
      })
    );
    
    // 8. 添加工具结果到消息历史
    allMessages.push({
      role: 'user',
      content: toolResults
    });
    
    yield {
      type: 'attachment',
      attachments: toolResults
    };
    
    turnCount++;
  }
  
  if (turnCount >= config.maxTurns) {
    yield {
      type: 'system',
      content: `达到最大轮次限制 (${config.maxTurns})`
    };
  }
}
```

## 关键代码实现

### 上下文压缩机制（三层体系）

query()循环中，每轮API调用前按固定顺序执行三层压缩，逐层削减token：

```mermaid
graph LR
    A[每轮开始] --> B[Snip压缩]
    B --> C[Micro压缩]
    C --> D{token > 阈值?}
    D -->|是| E[autoCompact摘要压缩]
    D -->|否| F[正常调用API]
    E --> F
    F --> G{API返回413?}
    G -->|是| H[Reactive被动压缩]
    G -->|否| I[继续循环]
    H --> I
```

#### 关键阈值常量

```typescript
// 上下文窗口管理的核心阈值
const AUTOCOMPACT_BUFFER_TOKENS = 13_000;    // autoCompact触发缓冲区
const WARNING_THRESHOLD_BUFFER_TOKENS = 20_000; // token警告阈值
const ERROR_THRESHOLD_BUFFER_TOKENS = 20_000;   // token错误阈值
const MANUAL_COMPACT_BUFFER_TOKENS = 3_000;     // 手动/compact命令缓冲区
const MAX_CONSECUTIVE_AUTOCOMPACT_FAILURES = 3;  // 连续失败熔断次数

// autoCompactThreshold = 模型有效上下文窗口 - AUTOCOMPACT_BUFFER_TOKENS
// 例: Claude 200K窗口 → 阈值 = 200000 - 13000 = 187000 tokens
```

#### 第一层：Snip压缩（清理僵尸消息）

```typescript
// 移除"僵尸消息"和过期标记，零API调用开销
async function snipCompactIfNeeded(messages: Message[]): Promise<SnipResult> {
  // 1. 删除compact_boundary之前的已失效标记消息
  // 2. 移除已清理工具的残留tool_result占位
  // 3. 清理空的assistant消息块
  const cleaned = messages.filter(msg => !isZombieMessage(msg));
  
  const tokensFreed = estimateTokens(messages) - estimateTokens(cleaned);
  return { messages: cleaned, tokensFreed };
  // tokensFreed会计入autoCompact阈值判断，避免重复压缩
}
```

**业务含义**：每次压缩后会残留边界标记和空消息块，Snip负责清理这些"垃圾"，类似GC。

#### 第二层：Micro压缩（局部编辑优化）

```typescript
// 对单条消息内的冗余内容做局部压缩，不涉及API调用
async function microcompactMessages(messages: Message[]): Promise<Message[]> {
  return messages.map(msg => {
    // 1. 截断过长的工具输出（保留首尾，中间用摘要替代）
    if (msg.role === 'tool_result' && msg.content.length > MAX_TOOL_OUTPUT) {
      return truncateToolOutput(msg);
    }
    
    // 2. 合并连续相同角色的消息块
    // 3. 移除重复的系统提示内容
    // 4. 缓存编辑结果，延迟到API响应后再提交（避免影响流式处理）
    return msg;
  });
}
```

**业务含义**：在不改变对话语义的前提下，压缩单条消息的体积。特别适用于工具返回了大量文件内容的场景。

#### 第三层：autoCompact摘要压缩（核心）

```typescript
async function autoCompactIfNeeded(
  messages: Message[],
  model: string
): Promise<CompactResult | null> {
  // 1. 检查是否需要压缩
  if (!shouldAutoCompact(messages, model)) return null;
  
  // 2. 先尝试sessionMemory压缩（轻量级）
  const memoryResult = await sessionMemoryCompaction(messages);
  if (memoryResult.sufficient) return memoryResult;
  
  // 3. 不够则执行完整对话摘要
  return await compactConversation(messages, model);
}

function shouldAutoCompact(messages: Message[], model: string): boolean {
  // 环境变量可禁用：DISABLE_COMPACT / DISABLE_AUTO_COMPACT
  if (process.env.DISABLE_COMPACT) return false;
  
  // REACTIVE_COMPACT模式下不主动压缩（等413再压）
  if (feature('REACTIVE_COMPACT')) return false;
  
  // CONTEXT_COLLAPSE模式下由collapse机制优先处理
  if (feature('CONTEXT_COLLAPSE')) return false;
  
  // 核心判断：当前token是否超过阈值
  const currentTokens = tokenCountWithEstimation(messages);
  const threshold = getEffectiveContextWindow(model) - AUTOCOMPACT_BUFFER_TOKENS;
  return currentTokens > threshold;
}
```

#### Token计数估算算法

```typescript
// 关键设计：不是每次都精确计算所有消息的token
// 而是用"上次API返回的精确值 + 新增消息的估算值"
function tokenCountWithEstimation(messages: Message[]): number {
  // 1. 从消息末尾向前找最近一条带usage信息的消息
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].usage) {
      // 2. 取该条消息的精确token用量（input + output + cache）
      const baseTokens = messages[i].usage.inputTokens 
        + messages[i].usage.outputTokens 
        + (messages[i].usage.cacheReadTokens || 0);
      
      // 3. 对该条之后的新消息做估算（按字符数 * 系数）
      let estimatedAdditional = 0;
      for (let j = i + 1; j < messages.length; j++) {
        estimatedAdditional += estimateMessageTokens(messages[j]);
      }
      
      return baseTokens + estimatedAdditional;
    }
  }
  
  // 4. 无基准值时全量估算
  return messages.reduce((sum, msg) => sum + estimateMessageTokens(msg), 0);
}
```

**设计动机**：精确token计算代价高（需要tokenizer），利用API每次返回的usage数据作为锚点，只估算增量部分，兼顾精度和性能。

#### 摘要压缩的Prompt策略

```typescript
async function compactConversation(messages: Message[], model: string): Promise<CompactResult> {
  // 1. 执行pre-compact hooks（用户自定义）
  await executePreCompactHooks(messages);
  
  // 2. 构建结构化摘要Prompt，要求AI生成10个维度的摘要
  const summaryPrompt = `
请为以下对话生成结构化摘要，必须包含以下章节：

1. **Primary Request and Intent** — 用户的核心目标
2. **Key Technical Concepts** — 涉及的技术概念和方案
3. **Files and Code Sections** — 讨论/修改过的文件和代码片段
4. **Errors and Fixes** — 遇到的错误及解决方案
5. **Problem Solving** — 推理过程和决策路径
6. **All User Messages** — 所有用户消息的要点（不可遗漏）
7. **Pending Tasks** — 尚未完成的任务
8. **Work Completed** — 已完成的工作
9. **Context for Continuing Work** — 继续工作所需的关键上下文
10. **Current State** — 当前进展状态
`;
  
  // 3. 调用Claude API生成摘要
  const summary = await anthropic.messages.create({
    messages: [{ role: 'user', content: summaryPrompt + formatMessages(messages) }],
    model: model
  });
  
  // 4. 用compact_boundary标记替换旧消息
  const compactedMessages = [
    { role: 'system', type: 'compact_boundary', content: summary },
    ...getRecentMessages(messages, 5) // 保留最近5条原始消息
  ];
  
  // 5. 压缩后清理缓存和追踪状态
  runPostCompactCleanup();
  
  return { messages: compactedMessages, tokensFreed: calculateFreed(messages, compactedMessages) };
}
```

#### Reactive被动压缩（413错误恢复）

```typescript
// API返回"prompt too long"(413)时的被动恢复机制
async function handlePromptTooLong(messages: Message[], error: APIError): Promise<Message[]> {
  // 优先级1：如果启用了Context Collapse，先排空暂存的折叠
  if (feature('CONTEXT_COLLAPSE')) {
    const collapseResult = await drainStagedCollapses(messages);
    if (collapseResult.success) {
      return collapseResult.messages; // collapse_drain_retry
    }
  }
  
  // 优先级2：如果是媒体大小超限，剥离图片
  if (isMediaSizeError(error)) {
    return stripImagesFromMessages(messages);
  }
  
  // 优先级3：强制执行reactiveCompact摘要压缩
  const compacted = await reactiveCompact(messages);
  return compacted.messages;
}
```

#### 连续失败熔断

```typescript
// autoCompact连续失败3次后停止重试，防止无限循环消耗API配额
let consecutiveFailures = 0;

async function autoCompactWithCircuitBreaker(messages: Message[]): Promise<CompactResult | null> {
  if (consecutiveFailures >= MAX_CONSECUTIVE_AUTOCOMPACT_FAILURES) {
    // 熔断：不再尝试自动压缩，等待用户手动/compact
    logger.warn('autoCompact连续失败3次，已熔断。请手动执行 /compact');
    return null;
  }
  
  try {
    const result = await autoCompactIfNeeded(messages);
    consecutiveFailures = 0; // 成功则重置计数
    return result;
  } catch (error) {
    consecutiveFailures++;
    logger.error(`autoCompact失败 (${consecutiveFailures}/${MAX_CONSECUTIVE_AUTOCOMPACT_FAILURES})`);
    return null;
  }
}
```

### 错误处理与重试机制

```typescript
async function callLLMWithRetry(request: APIRequest, maxRetries: number = 3) {
  let lastError: Error;
  
  for (let attempt = 0; attempt < maxRetries; attempt++) {
    try {
      return await anthropic.messages.create(request);
    } catch (error) {
      lastError = error;
      
      // 根据错误类型决定是否重试
      if (error.status === 429) { // 速率限制
        const delay = Math.pow(2, attempt) * 1000; // 指数退避
        await sleep(delay);
        continue;
      }
      
      if (error.status >= 500) { // 服务器错误
        await sleep(1000 * (attempt + 1));
        continue;
      }
      
      // 客户端错误，不重试
      throw error;
    }
  }
  
  throw new Error(`LLM调用失败，已重试${maxRetries}次: ${lastError.message}`);
}
```

### 权限检查集成

```typescript
async function executeToolWithPermission(toolCall: ToolCall): Promise<ToolResult> {
  // 1. 检查工具权限
  const permission = await this.canUseTool(toolCall.name, toolCall.input);
  
  switch (permission.result) {
    case 'allow':
      // 直接执行
      break;
    case 'deny':
      return {
        tool_use_id: toolCall.id,
        content: `权限被拒绝: ${permission.reason}`,
        is_error: true
      };
    case 'ask':
      // 请求用户确认
      const userApproval = await this.requestUserPermission({
        tool: toolCall.name,
        input: toolCall.input,
        reason: permission.reason
      });
      
      if (!userApproval) {
        return {
          tool_use_id: toolCall.id,
          content: '用户拒绝了工具执行权限',
          is_error: true
        };
      }
      break;
  }
  
  // 2. 执行工具
  const tool = this.tools.find(t => t.name === toolCall.name);
  return await tool.call(toolCall.input, this.toolContext);
}
```

## 遇到的问题与解决过程

### 问题1：长对话中的内存泄漏

**现象**：在长时间对话中，内存使用持续增长，最终导致进程崩溃。

**排查过程**：
1. 通过`process.memoryUsage()`监控内存使用
2. 发现`mutableMessages`数组无限增长
3. 分析发现工具结果中包含大量二进制数据未被释放

**解决方案**：
```typescript
// 实现消息大小限制和垃圾收集
function limitMessageSize(message: Message): Message {
  const maxSize = 50 * 1024; // 50KB限制
  
  if (message.content.length > maxSize) {
    // 将大内容持久化到磁盘
    const filePath = this.persistLargeContent(message.content);
    return {
      ...message,
      content: `[大内容已保存到文件: ${filePath}]`,
      metadata: { persistedFile: filePath }
    };
  }
  
  return message;
}
```

### 问题2：API调用频率限制导致的阻塞

**现象**：在高频工具调用场景下，频繁遇到429错误，导致对话卡死。

**根因分析**：
- 并行工具调用导致API请求突发
- 简单的重试机制无法有效应对速率限制
- 缺乏请求队列和令牌桶机制

**解决方案**：
```typescript
class RateLimiter {
  private queue: Array<() => Promise<any>> = [];
  private processing = false;
  private lastRequest = 0;
  private minInterval = 100; // 最小请求间隔100ms
  
  async execute<T>(fn: () => Promise<T>): Promise<T> {
    return new Promise((resolve, reject) => {
      this.queue.push(async () => {
        try {
          const result = await fn();
          resolve(result);
        } catch (error) {
          reject(error);
        }
      });
      
      this.processQueue();
    });
  }
  
  private async processQueue() {
    if (this.processing || this.queue.length === 0) return;
    
    this.processing = true;
    
    while (this.queue.length > 0) {
      const now = Date.now();
      const timeSinceLastRequest = now - this.lastRequest;
      
      if (timeSinceLastRequest < this.minInterval) {
        await sleep(this.minInterval - timeSinceLastRequest);
      }
      
      const task = this.queue.shift()!;
      this.lastRequest = Date.now();
      
      try {
        await task();
      } catch (error) {
        console.error('队列任务执行失败:', error);
      }
    }
    
    this.processing = false;
  }
}
```

### 问题3：工具调用死循环检测

**现象**：AI在某些场景下会反复调用相同工具，进入死循环。

**解决方案**：
```typescript
class LoopDetector {
  private recentToolCalls: Array<{tool: string, input: string, timestamp: number}> = [];
  private maxSameCallsInWindow = 3;
  private windowMs = 10000; // 10秒窗口
  
  checkForLoop(toolName: string, input: any): boolean {
    const now = Date.now();
    const inputStr = JSON.stringify(input);
    
    // 清理过期记录
    this.recentToolCalls = this.recentToolCalls.filter(
      call => now - call.timestamp < this.windowMs
    );
    
    // 检查相同调用次数
    const sameCallCount = this.recentToolCalls.filter(
      call => call.tool === toolName && call.input === inputStr
    ).length;
    
    if (sameCallCount >= this.maxSameCallsInWindow) {
      return true; // 检测到循环
    }
    
    // 记录本次调用
    this.recentToolCalls.push({
      tool: toolName,
      input: inputStr,
      timestamp: now
    });
    
    return false;
  }
}
```

## 可复用经验

### 1. 异步生成器模式用于流式处理

**适用场景**：需要流式返回结果的系统
```typescript
async function* processStream<T>(input: AsyncIterable<T>): AsyncGenerator<ProcessedT> {
  for await (const item of input) {
    const processed = await process(item);
    yield processed;
  }
}
```

### 2. 消息类型化设计

**核心思想**：用类型系统约束消息流，避免运行时错误
```typescript
type MessageType = 'user' | 'assistant' | 'system' | 'tool_result';
type Message<T extends MessageType = MessageType> = {
  type: T;
  content: T extends 'tool_result' ? ToolResult : string;
  metadata?: any;
}
```

### 3. 上下文窗口管理策略（三层渐进式压缩）

**架构模板**：
```text
Snip(零开销清理) → Micro(局部截断) → autoCompact(AI摘要) → Reactive(413兜底)
```

**关键原则**：
- **渐进式压缩**：按成本递增顺序执行，Snip零开销→Micro无API→autoCompact一次API→Reactive被动兜底
- **阈值管理**：设置多级阈值（`模型窗口 - 13K`触发自动压缩、`- 20K`触发警告、413触发被动压缩）
- **语义保护**：摘要Prompt强制输出10个结构化章节，保留所有用户消息要点
- **估算优先**：token计数用"API返回精确值 + 增量估算"替代全量精确计算
- **熔断保护**：连续失败N次后停止自动压缩，避免消耗API配额
- **Context Collapse**：实验性特性，将非活跃消息折叠为占位符而非删除，413时再排空

### 4. 工具调用安全模式

**设计原则**：
```typescript
enum PermissionMode {
  ASK = 'ask',     // 每次询问用户
  AUTO = 'auto',   // AI分类器自动判断
  ALLOW = 'allow', // 全部允许
  DENY = 'deny'    // 全部拒绝
}
```

## 适用场景

### 直接适用场景
- **CLI AI助手**：终端中的智能助手工具
- **聊天机器人**：需要工具调用能力的对话系统  
- **代码助手**：VS Code插件、IDE集成
- **自动化Agent**：RPA、测试自动化

### 需要适配的场景
- **Web应用**：需要替换CLI特定的组件
- **移动端**：需要适配触屏交互模式
- **嵌入式系统**：需要优化内存和性能

### 技术栈要求
- **Node.js/TypeScript**：核心运行环境
- **异步编程经验**：理解Generator和Promise
- **LLM API经验**：熟悉Anthropic Claude或OpenAI接口
- **权限管理理解**：安全意识和权限设计经验
