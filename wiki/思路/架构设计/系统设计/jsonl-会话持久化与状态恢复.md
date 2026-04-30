---
title: JSONL会话持久化与状态恢复
category: 架构设计
direction: 系统设计
tags:
  - JSONL
  - 会话持久化
  - 状态恢复
  - append-only日志
  - 崩溃恢复
scenes:
  - 长时间任务需要崩溃后恢复进度
  - 会话历史需要跨重启保持
  - 多会话切换与分叉管理
pitfalls:
  - 会话文件过大导致加载缓慢
  - 恢复时状态重放不一致
  - 并发写入导致日志损坏
  - 延迟写入丢失最后几条消息
created: 2026-04-10
updated: 2026-04-20
complexity: ⭐⭐⭐
project: claude-code
related:
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-会话持久化与上下文压缩闭环
    note: 本文总结 JSONL append-only 会话持久化的通用模式，对方补足 Hermes 在 SQLite + JSONL 双存储、父子会话分裂和跨入口恢复上的项目级落地。
  - type: 互补方案
    doc: 项目经验/开源项目/mem0/mem0-记忆历史审计与变更追踪
    note: 本文聚焦会话级 transcript 的 append-only 持久化与恢复，对方聚焦单条 memory 的 SQLite 审计时间线、新旧值记录和删除前快照。
capabilities:
  - 长时间任务需要崩溃后恢复进度
  - 会话历史需要跨重启保持
---

## 业务背景

AI Agent会话通常是长时间运行的交互过程，面临以下持久化挑战：

1. **崩溃恢复**：进程意外终止后，需要从最后状态恢复而非从头开始
2. **会话历史**：用户可能需要查看、继续、分叉之前的会话
3. **状态同步**：文件修改历史、代码归因、工具调用记录等需要持久化
4. **多会话管理**：同一项目可能有多个并行会话，需要隔离存储

claude-code采用JSONL（JSON Lines）append-only日志格式实现会话持久化，结合懒创建、异步队列、原子切换等机制，构建了一个高效可靠的会话管理系统。

**核心设计决策：**
- **JSONL格式**：每行一条JSON记录，append-only写入，天然支持增量追加和崩溃恢复
- **用户消息同步写**：关键数据立即落盘，确保崩溃后不丢失
- **助手消息异步队列**：高频输出通过有序队列批量写入，避免I/O瓶颈
- **懒文件创建**：只有实际产生消息时才创建文件，避免空会话文件污染

## 业务规则与数据设计

### 会话文件路径规范

```text
~/.claude/
└── projects/
    └── <project-hash>/           # 项目目录的MD5哈希
        └── sessions/
            ├── <session-id-1>.jsonl
            ├── <session-id-2>.jsonl
            └── ...
```

**路径生成规则：**

```typescript
// 获取项目配置根目录
function getClaudeConfigHomeDir(): string {
  return process.env.CLAUDE_CONFIG_DIR || join(homedir(), '.claude');
}

// 获取当前会话的transcript路径
function getTranscriptPath(): string {
  const projectDir = getSessionProjectDir() || getProjectDirFromCwd(getOriginalCwd());
  return join(projectDir, 'sessions', `${STATE.sessionId}.jsonl`);
}

// 为指定会话ID获取路径
function getTranscriptPathForSession(sessionId: string): string {
  return join(getProjectsDir(), getCurrentProjectHash(), 'sessions', `${sessionId}.jsonl`);
}
```

### Entry类型体系

```typescript
// JSONL中的条目基类型
type EntryBase = {
  timestamp: number;      // Unix毫秒时间戳
  version?: string;       // Claude Code版本号
};

// 消息类条目
type UserMessageEntry = EntryBase & {
  type: 'user';
  content: string;
  attachments?: Attachment[];
};

type AssistantMessageEntry = EntryBase & {
  type: 'assistant';
  content: ContentBlock[];
  usage?: TokenUsage;
  stopReason?: string;
};

type SystemMessageEntry = EntryBase & {
  type: 'system';
  subtype: 'compact_boundary' | 'error' | 'info';
  content: string;
};

// 状态快照类条目
type FileHistorySnapshotEntry = EntryBase & {
  type: 'file-history-snapshot';
  files: Record<string, FileState>;  // 文件路径 → 状态
};

type AttributionSnapshotEntry = EntryBase & {
  type: 'attribution-snapshot';
  attributions: CharacterAttribution[];  // 字符级Claude贡献记录
};

// 元数据类条目
type SummaryEntry = EntryBase & {
  type: 'summary';
  content: string;           // AI生成的会话摘要
};

type TagEntry = EntryBase & {
  type: 'tag';
  tag: string;               // 用户设置的会话标签
};

type CustomTitleEntry = EntryBase & {
  type: 'custom-title';
  title: string;             // 用户自定义标题
};

type AITitleEntry = EntryBase & {
  type: 'ai-title';
  title: string;             // AI生成的标题
};

// 控制类条目
type ContentReplacementEntry = EntryBase & {
  type: 'content-replacement';
  originalId: string;
  replacement: any;          // 恢复时的内容替换决策
};

type ModeEntry = EntryBase & {
  type: 'mode';
  mode: 'interactive' | 'autonomous';
};

// 联合类型
type Entry = 
  | UserMessageEntry 
  | AssistantMessageEntry 
  | SystemMessageEntry
  | FileHistorySnapshotEntry
  | AttributionSnapshotEntry
  | SummaryEntry
  | TagEntry
  | CustomTitleEntry
  | AITitleEntry
  | ContentReplacementEntry
  | ModeEntry
  | WorktreeStateEntry
  | AgentNameEntry
  | AgentColorEntry
  | PRLinkEntry
  | TaskSummaryEntry
  | LastPromptEntry;
```

## 完整实现流程

### 1. 会话文件懒创建

```typescript
class Project {
  private sessionFileMaterialized = false;
  private bufferedEntries: Entry[] = [];
  private bufferedMetadata: Entry[] = [];
  
  // 核心：延迟到第一条实际消息时才创建文件
  async materializeSessionFile(): Promise<void> {
    // 已创建则跳过
    if (this.sessionFileMaterialized) return;
    
    // 跳过条件检查
    if (this.skipPersistence()) return;
    
    // 1. 确保目录存在
    const transcriptPath = getTranscriptPath();
    await fs.mkdir(dirname(transcriptPath), { recursive: true });
    
    // 2. 先写入缓冲的元数据（tag, title等）
    for (const meta of this.bufferedMetadata) {
      await this.writeEntrySync(meta);
    }
    this.bufferedMetadata = [];
    
    // 3. 再写入缓冲的消息
    for (const entry of this.bufferedEntries) {
      await this.writeEntrySync(entry);
    }
    this.bufferedEntries = [];
    
    this.sessionFileMaterialized = true;
    
    // 4. 触发远程持久化（如果配置了云端）
    await this.persistToRemote();
  }
  
  // 追加条目：文件未创建时先缓冲
  async appendEntry(entry: Entry): Promise<void> {
    if (!this.sessionFileMaterialized) {
      if (isMetadataEntry(entry)) {
        this.bufferedMetadata.push(entry);
      } else {
        this.bufferedEntries.push(entry);
      }
      return;
    }
    
    await this.enqueueWrite(entry);
  }
}
```

**设计动机**：避免用户启动后立即退出时产生大量空会话文件。只有真正开始对话时才创建文件。

### 2. 差异化写入策略

```typescript
class Project {
  private writeQueue: AsyncQueue<Entry>;
  
  constructor() {
    // 助手消息使用异步队列，保证顺序但不阻塞
    this.writeQueue = new AsyncQueue({
      concurrency: 1,  // 串行写入保证顺序
      onError: (err) => logger.error('写入失败', err)
    });
  }
  
  // 用户消息：同步写入，确保崩溃恢复
  async appendUserMessage(message: UserMessageEntry): Promise<void> {
    // 触发文件创建
    await this.materializeSessionFile();
    
    // 关键：同步等待写入完成
    await this.writeEntrySync(message);
    
    logger.debug('用户消息已持久化');
  }
  
  // 助手消息：异步队列，fire-and-forget但保序
  appendAssistantMessage(message: AssistantMessageEntry): void {
    // 不等待，加入队列即返回
    this.writeQueue.enqueue(async () => {
      await this.writeEntrySync(message);
    });
  }
  
  // 进度消息：内联写入，下次查询时去重
  appendProgressMessage(progress: ProgressEntry): void {
    // 进度消息频繁，采用批量合并
    this.progressBuffer.push(progress);
    
    // 节流：最多100ms写一次
    if (!this.progressFlushScheduled) {
      this.progressFlushScheduled = true;
      setTimeout(() => this.flushProgress(), 100);
    }
  }
  
  // 底层同步写入
  private async writeEntrySync(entry: Entry): Promise<void> {
    const line = JSON.stringify(entry) + '\n';
    await fs.appendFile(getTranscriptPath(), line, 'utf8');
  }
  
  // 结果返回时刷新队列
  async flushOnResult(): Promise<void> {
    await this.writeQueue.drain();
    await this.flushProgress();
  }
}
```

**写入策略对比**：

| 消息类型 | 写入方式 | 原因 |
|---------|---------|------|
| 用户消息 | 同步await | 崩溃恢复的锚点，必须立即落盘 |
| 助手消息 | 异步队列 | 高频输出，串行队列保序但不阻塞UI |
| 进度消息 | 批量节流 | 极高频，100ms批量写入一次 |
| 元数据 | 缓冲→懒写 | 非关键，可延迟到文件创建时 |

### 3. 会话恢复流程

```typescript
// CLI启动时的会话恢复入口
async function handleSessionResume(options: CLIOptions): Promise<ResumeResult> {
  let source: string | undefined;
  
  // 确定恢复来源
  if (options.continue) {
    // --continue: 恢复当前目录最近的会话
    source = undefined;  // loadConversationForResume会自动找最近的
  } else if (options.resume) {
    // --resume <id>: 恢复指定会话
    source = options.resume;
  }
  
  if (!source && !options.continue) {
    // 新会话，不恢复
    return { isNewSession: true };
  }
  
  // 1. 加载会话数据
  const { conversation, sessionId, projectDir } = await loadConversationForResume(source);
  
  // 2. 处理恢复逻辑
  return await processResumedConversation(conversation, sessionId, projectDir, options);
}

async function loadConversationForResume(
  source?: string
): Promise<LoadResult> {
  // 未指定source时，查找当前项目最近的会话
  if (!source) {
    const sessions = await listProjectSessions(getCurrentProjectDir());
    // 按修改时间倒序
    sessions.sort((a, b) => b.mtime - a.mtime);
    source = sessions[0]?.id;
  }
  
  if (!source) {
    throw new Error('没有可恢复的会话');
  }
  
  // 读取JSONL文件，解析为Entry数组
  const transcriptPath = getTranscriptPathForSession(source);
  const content = await fs.readFile(transcriptPath, 'utf8');
  const entries = content
    .split('\n')
    .filter(Boolean)
    .map(line => JSON.parse(line) as Entry);
  
  // 重建会话状态
  const conversation = reconstructConversation(entries);
  
  return {
    conversation,
    sessionId: source,
    projectDir: dirname(dirname(transcriptPath))
  };
}

async function processResumedConversation(
  conversation: Conversation,
  sessionId: string,
  projectDir: string,
  options: CLIOptions
): Promise<ResumeResult> {
  
  // 1. Fork模式：创建新会话ID，但复制历史
  if (options.forkSession) {
    const newSessionId = generateSessionId();
    
    // 原子切换到新会话
    switchSession(newSessionId, projectDir);
    
    // 记录父会话关系
    STATE.parentSessionId = sessionId;
    
    // 复制历史到新文件
    await copySessionHistory(sessionId, newSessionId);
    
    return {
      isNewSession: false,
      forkedFrom: sessionId,
      sessionId: newSessionId,
      messages: conversation.messages
    };
  }
  
  // 2. 普通恢复：直接切换到目标会话
  switchSession(sessionId, projectDir);
  
  // 3. 恢复元数据
  await restoreSessionMetadata(conversation);
  
  // 4. 恢复状态快照
  await restoreSessionStateFromLog(conversation.entries);
  
  return {
    isNewSession: false,
    sessionId,
    messages: conversation.messages
  };
}
```

### 4. 原子会话切换

```typescript
// 全局状态存储
const STATE = {
  sessionId: '',
  sessionProjectDir: '',
  parentSessionId: undefined as string | undefined
};

// 原子切换：同时更新sessionId和projectDir，防止不一致
function switchSession(sessionId: string, projectDir: string): void {
  // 1. 刷新当前会话的写入队列
  getCurrentProject()?.flushOnResult();
  
  // 2. 原子更新状态
  STATE.sessionId = sessionId;
  STATE.sessionProjectDir = projectDir;
  
  // 3. 重置会话级缓存
  resetSessionCache();
  
  // 4. 发射切换信号，通知其他模块
  emitSignal('sessionSwitched', { sessionId, projectDir });
  
  logger.info(`会话已切换: ${sessionId}`);
}

// 订阅切换信号的示例
onSignal('sessionSwitched', ({ sessionId }) => {
  // MCP连接管理器：重新绑定会话
  mcpManager.bindSession(sessionId);
  
  // 权限管理器：加载会话级权限配置
  permissionManager.loadSessionConfig(sessionId);
});
```

### 5. 状态快照与恢复

```typescript
// 文件历史快照：记录会话期间的文件变更
async function insertFileHistorySnapshot(project: Project): Promise<void> {
  const fileHistory = getFileHistoryTracker();
  
  const snapshot: FileHistorySnapshotEntry = {
    type: 'file-history-snapshot',
    timestamp: Date.now(),
    files: fileHistory.getSnapshot()
  };
  
  await project.appendEntry(snapshot);
}

// 归因快照：记录Claude对代码的字符级贡献
async function insertAttributionSnapshot(project: Project): Promise<void> {
  const attributions = getAttributionTracker().getSnapshot();
  
  const snapshot: AttributionSnapshotEntry = {
    type: 'attribution-snapshot',
    timestamp: Date.now(),
    attributions
  };
  
  await project.appendEntry(snapshot);
}

// 从日志恢复状态
async function restoreSessionStateFromLog(entries: Entry[]): Promise<void> {
  // 1. 找到最后一个文件历史快照
  const fileHistorySnapshot = entries
    .filter(e => e.type === 'file-history-snapshot')
    .pop() as FileHistorySnapshotEntry | undefined;
  
  if (fileHistorySnapshot) {
    getFileHistoryTracker().restoreFromSnapshot(fileHistorySnapshot.files);
  }
  
  // 2. 找到最后一个归因快照
  const attributionSnapshot = entries
    .filter(e => e.type === 'attribution-snapshot')
    .pop() as AttributionSnapshotEntry | undefined;
  
  if (attributionSnapshot) {
    getAttributionTracker().restoreFromSnapshot(attributionSnapshot.attributions);
  }
  
  // 3. 恢复Context Collapse状态
  const collapseEntries = entries.filter(e => e.type === 'context-collapse-state');
  if (collapseEntries.length > 0) {
    restoreContextCollapseState(collapseEntries.pop()!);
  }
  
  // 4. 恢复工作树状态（多Agent场景）
  const worktreeState = entries
    .filter(e => e.type === 'worktree-state')
    .pop();
  
  if (worktreeState) {
    restoreWorktreeState(worktreeState);
  }
}
```

### 6. 远程持久化（云端会话）

```typescript
// 远程会话持久化入口
async function persistToRemote(): Promise<void> {
  // 检查是否启用远程持久化
  if (!process.env.ENABLE_SESSION_PERSISTENCE) return;
  if (!STATE.remoteIngressUrl) return;
  
  const transcriptPath = getTranscriptPath();
  
  // 方式1：通过sessionIngress服务上传
  if (sessionIngress) {
    await sessionIngress.appendSessionLog({
      sessionId: STATE.sessionId,
      projectHash: getCurrentProjectHash(),
      logPath: transcriptPath
    });
    return;
  }
  
  // 方式2：CCR v2内部事件写入
  if (internalEventWriter) {
    await internalEventWriter.writeEvent({
      type: 'session_log_append',
      sessionId: STATE.sessionId,
      logPath: transcriptPath
    });
  }
}

// JWT认证的远程会话加载
async function loadRemoteSession(sessionId: string): Promise<Conversation | null> {
  const jwt = await getSessionJWT();
  if (!jwt) return null;
  
  try {
    const response = await fetch(`${REMOTE_SESSION_API}/sessions/${sessionId}`, {
      headers: {
        'Authorization': `Bearer ${jwt}`
      }
    });
    
    if (!response.ok) return null;
    
    const data = await response.json();
    return reconstructConversation(data.entries);
  } catch (error) {
    logger.warn('远程会话加载失败', error);
    return null;
  }
}
```

## 遇到的问题与解决过程

### 问题1：高频写入导致I/O瓶颈

**现象**：AI流式输出时，每个token都触发一次appendEntry，导致磁盘I/O成为瓶颈，UI卡顿。

**根因分析**：
- 助手消息每秒可能产生数十次写入
- fs.appendFile是同步阻塞的系统调用
- Node.js单线程被I/O阻塞时无法处理UI更新

**解决方案**：异步队列 + 批量写入

```typescript
class AsyncWriteQueue {
  private queue: Entry[] = [];
  private flushing = false;
  private flushInterval = 50; // 50ms批量写入一次
  
  enqueue(entry: Entry): void {
    this.queue.push(entry);
    this.scheduleFlush();
  }
  
  private scheduleFlush(): void {
    if (this.flushing) return;
    
    setTimeout(() => this.flush(), this.flushInterval);
  }
  
  private async flush(): Promise<void> {
    if (this.queue.length === 0) return;
    
    this.flushing = true;
    
    // 批量序列化
    const lines = this.queue.map(e => JSON.stringify(e)).join('\n') + '\n';
    this.queue = [];
    
    // 单次写入
    await fs.appendFile(getTranscriptPath(), lines, 'utf8');
    
    this.flushing = false;
    
    // 队列中可能有新数据
    if (this.queue.length > 0) {
      this.scheduleFlush();
    }
  }
}
```

### 问题2：崩溃后恢复丢失最后几条消息

**现象**：用户报告崩溃恢复后，最后几条助手消息丢失。

**根因分析**：
- 助手消息使用异步队列
- 崩溃时队列中的消息尚未落盘
- 只有用户消息是同步写入的

**解决方案**：关键时机强制刷新

```typescript
// 在关键时机强制刷新队列
async function flushOnCriticalMoment(): Promise<void> {
  await writeQueue.drain();
}

// 注册信号处理
process.on('SIGINT', async () => {
  await flushOnCriticalMoment();
  process.exit(0);
});

process.on('SIGTERM', async () => {
  await flushOnCriticalMoment();
  process.exit(0);
});

// 每次query完成时刷新
async function* query(...) {
  try {
    // ... query逻辑
  } finally {
    await flushOnCriticalMoment();
  }
}
```

### 问题3：大会话文件加载缓慢

**现象**：长对话产生的JSONL文件可能达到数MB，恢复时解析耗时明显。

**解决方案**：流式解析 + 增量重建

```typescript
async function loadLargeSession(sessionId: string): Promise<Conversation> {
  const transcriptPath = getTranscriptPathForSession(sessionId);
  
  // 使用流式读取，避免一次性加载整个文件到内存
  const fileStream = fs.createReadStream(transcriptPath, { encoding: 'utf8' });
  const rl = readline.createInterface({ input: fileStream });
  
  const conversation = new Conversation();
  
  for await (const line of rl) {
    if (!line.trim()) continue;
    
    try {
      const entry = JSON.parse(line) as Entry;
      // 增量重建会话状态
      conversation.processEntry(entry);
    } catch (error) {
      logger.warn(`跳过损坏的条目: ${line.slice(0, 100)}`);
    }
  }
  
  return conversation;
}
```

## 可复用经验

### 1. JSONL append-only日志模式

**适用场景**：需要持久化的有序事件流

```text
优势：
- 天然支持崩溃恢复（最多丢失最后一条未完成写入）
- 追加写入性能好（无需读取修改回写）
- 易于调试（直接cat查看）
- 支持增量同步（只传输新增行）

劣势：
- 无法原地修改历史记录
- 文件会持续增长
- 查询需要遍历（可建立内存索引）
```

### 2. 差异化写入策略

**核心原则**：根据数据重要性和频率选择写入方式

```typescript
// 策略选择模板
if (isCriticalForRecovery(data)) {
  await syncWrite(data);           // 关键数据：同步
} else if (isHighFrequency(data)) {
  batchQueue.enqueue(data);        // 高频数据：批量队列
} else {
  asyncQueue.enqueue(data);        // 普通数据：异步队列
}
```

### 3. 懒创建文件避免污染

**设计原则**：只有真正需要时才创建资源

```typescript
// 通用懒创建模式
class LazyResource<T> {
  private resource: T | null = null;
  private buffer: any[] = [];
  
  async getOrCreate(factory: () => Promise<T>): Promise<T> {
    if (!this.resource) {
      this.resource = await factory();
      await this.flushBuffer();
    }
    return this.resource;
  }
  
  bufferUntilCreated(item: any): void {
    if (this.resource) {
      this.process(item);
    } else {
      this.buffer.push(item);
    }
  }
}
```

### 4. 原子状态切换

**关键要点**：相关联的状态必须同时更新

```typescript
// 错误示例：分步更新可能导致不一致
STATE.sessionId = newId;
// 此时如果发生异常，sessionId和projectDir不匹配
STATE.projectDir = newDir;

// 正确示例：原子切换
function atomicSwitch(newId: string, newDir: string): void {
  const oldState = { ...STATE };
  try {
    STATE.sessionId = newId;
    STATE.projectDir = newDir;
    emitSignal('switched');
  } catch (error) {
    // 回滚
    Object.assign(STATE, oldState);
    throw error;
  }
}
```

## 适用场景

### 直接适用场景

- **AI对话系统**：ChatBot、Agent的会话历史持久化
- **日志系统**：结构化日志的append-only存储
- **事件溯源**：Event Sourcing架构的事件存储
- **编辑器自动保存**：增量保存编辑历史

### 需要适配的场景

- **高并发写入**：需要引入WAL或LSM树结构
- **大规模数据**：需要分片和压缩机制
- **实时查询**：需要建立内存索引或使用数据库

### 技术栈要求

- **Node.js/TypeScript**：fs.appendFile、readline、stream API
- **文件系统理解**：append语义、fsync、原子性
- **并发编程**：队列、信号、原子操作
