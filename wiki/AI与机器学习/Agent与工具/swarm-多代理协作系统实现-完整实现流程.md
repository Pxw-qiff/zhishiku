# Swarm多代理协作系统实现 — 完整实现流程

**摘要**：Swarm多代理协作系统实现的完整实现流程部分。
**标签**：#多Agent系统 #协作架构 #进程管理 #通信机制
**创建日期**：2026-04-09
**来源**：从 [[swarm-多代理协作系统实现]] 拆分

---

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


## 相关页面
- [[swarm-多代理协作系统实现]] — 总览