# Bridge远程控制系统设计 — 完整实现流程

**摘要**：Bridge远程控制系统设计的完整实现流程部分。
**标签**：#远程控制 #长轮询 #OAuth认证 #会话管理
**创建日期**：2026-04-09
**来源**：从 [[bridge-远程控制系统设计]] 拆分

---

## 完整实现流程

### 1. Bridge环境注册

```typescript
class BridgeApiClient {
  private baseUrl = 'https://api.claude.ai/v1/bridge';
  private oauthTokens: OAuthTokens;
  
  async registerBridgeEnvironment(): Promise<BridgeEnvironment> {
    // 1. 收集环境信息
    const environmentInfo = await this.collectEnvironmentInfo();
    
    // 2. 发起注册请求
    const response = await this.authenticatedRequest('POST', '/environments', {
      name: environmentInfo.machineName,
      workingDirectory: environmentInfo.cwd,
      gitInfo: environmentInfo.gitInfo,
      capabilities: [
        'file_operations',
        'shell_execution', 
        'code_analysis',
        'project_navigation'
      ],
      clientVersion: this.getClientVersion(),
      platform: process.platform,
      arch: process.arch
    });
    
    const environment: BridgeEnvironment = response.environment;
    
    // 3. 保存环境ID用于后续通信
    this.environmentId = environment.id;
    
    return environment;
  }
  
  private async collectEnvironmentInfo(): Promise<EnvironmentInfo> {
    const gitInfo = await this.getGitInfo();
    
    return {
      machineName: os.hostname(),
      cwd: process.cwd(),
      gitInfo: {
        branch: gitInfo.currentBranch,
        remoteUrl: gitInfo.remoteOrigin,
        isDirty: gitInfo.hasUncommittedChanges,
        lastCommit: gitInfo.lastCommitHash
      },
      systemInfo: {
        platform: process.platform,
        arch: process.arch,
        nodeVersion: process.version,
        availableMemory: os.freemem(),
        cpuCores: os.cpus().length
      }
    };
  }
  
  private async getGitInfo(): Promise<GitInfo> {
    try {
      const [branch, remote, status, lastCommit] = await Promise.all([
        execAsync('git rev-parse --abbrev-ref HEAD'),
        execAsync('git remote get-url origin'),
        execAsync('git status --porcelain'),
        execAsync('git rev-parse HEAD')
      ]);
      
      return {
        currentBranch: branch.stdout.trim(),
        remoteOrigin: remote.stdout.trim(),
        hasUncommittedChanges: status.stdout.trim().length > 0,
        lastCommitHash: lastCommit.stdout.trim().substring(0, 8)
      };
    } catch (error) {
      // 非Git仓库或Git未安装
      return {
        currentBranch: null,
        remoteOrigin: null,
        hasUncommittedChanges: false,
        lastCommitHash: null
      };
    }
  }
}
```

### 2. 长轮询工作循环

```typescript
class BridgeWorkPoller {
  private isPolling = false;
  private pollBackoff = new ExponentialBackoff({
    minDelay: 1000,     // 最小1秒
    maxDelay: 30000,    // 最大30秒
    maxRetries: 10      // 最多重试10次
  });
  
  async startWorkPollLoop(): Promise<void> {
    this.isPolling = true;
    
    while (this.isPolling) {
      try {
        await this.pollForWorkOnce();
        // 成功后重置退避策略
        this.pollBackoff.reset();
        
      } catch (error) {
        console.error('工作轮询失败:', error.message);
        
        // 根据错误类型决定是否继续
        if (this.isFatalError(error)) {
          console.error('遇到致命错误，停止Bridge连接');
          break;
        }
        
        // 等待退避时间后重试
        const delay = this.pollBackoff.nextDelay();
        if (delay === null) {
          console.error('超过最大重试次数，停止Bridge连接');
          break;
        }
        
        await sleep(delay);
      }
    }
  }
  
  private async pollForWorkOnce(): Promise<void> {
    // 1. 发起长轮询请求（30秒超时）
    const response = await this.apiClient.pollForWork({
      environmentId: this.environmentId,
      timeout: 30000,
      capabilities: this.getAvailableCapabilities()
    });
    
    if (!response.work) {
      // 无工作，继续下次轮询
      return;
    }
    
    // 2. 接收到工作，开始处理
    const workItem: WorkItem = response.work;
    console.log(`接收到工作: ${workItem.type} (${workItem.id})`);
    
    // 3. 根据工作类型分发处理
    switch (workItem.type) {
      case 'session_start':
        await this.handleSessionStart(workItem);
        break;
      case 'message':
        await this.handleMessage(workItem);
        break;
      case 'session_end':
        await this.handleSessionEnd(workItem);
        break;
      default:
        console.warn(`未知的工作类型: ${workItem.type}`);
    }
  }
  
  private async handleSessionStart(workItem: WorkItem): Promise<void> {
    const sessionInfo = workItem.payload as SessionStartPayload;
    
    // 1. 创建新的Bridge会话
    const session = await this.sessionManager.createSession({
      id: sessionInfo.sessionId,
      remoteOrigin: sessionInfo.origin,
      transport: sessionInfo.preferredTransport || 'sse'
    });
    
    // 2. 建立传输连接
    const transport = await this.createTransport(session, sessionInfo);
    
    // 3. 启动消息处理循环
    this.startMessageHandling(session, transport);
    
    // 4. 发送会话就绪确认
    await this.apiClient.confirmSessionReady(sessionInfo.sessionId);
  }
  
  private isFatalError(error: any): boolean {
    // 认证失败
    if (error.status === 401) {
      return true;
    }
    
    // 环境被删除或禁用
    if (error.status === 404 || error.status === 403) {
      return true;
    }
    
    // 客户端版本过低
    if (error.status === 426) {
      return true;
    }
    
    return false;
  }
}
```

### 3. OAuth认证和令牌管理

```typescript
class BridgeOAuthManager {
  private tokenRefreshPromise: Promise<OAuthTokens> | null = null;
  
  async ensureValidToken(): Promise<OAuthTokens> {
    const currentTokens = await this.getStoredTokens();
    
    if (!currentTokens) {
      throw new Error('未找到OAuth令牌，请先登录');
    }
    
    // 检查访问令牌是否即将过期（提前5分钟刷新）
    const expiresIn = currentTokens.expiresAt - Date.now();
    if (expiresIn > 5 * 60 * 1000) {
      // 令牌仍然有效
      return currentTokens;
    }
    
    // 需要刷新令牌
    return await this.refreshTokenWithDeduplication();
  }
  
  private async refreshTokenWithDeduplication(): Promise<OAuthTokens> {
    // 防止并发刷新导致的竞争条件
    if (this.tokenRefreshPromise) {
      return await this.tokenRefreshPromise;
    }
    
    this.tokenRefreshPromise = this.performTokenRefresh();
    
    try {
      const newTokens = await this.tokenRefreshPromise;
      return newTokens;
    } finally {
      this.tokenRefreshPromise = null;
    }
  }
  
  private async performTokenRefresh(): Promise<OAuthTokens> {
    const currentTokens = await this.getStoredTokens();
    
    if (!currentTokens.refreshToken) {
      throw new Error('刷新令牌不存在，需要重新登录');
    }
    
    try {
      const response = await fetch('https://auth.claude.ai/oauth/token', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'User-Agent': this.getUserAgent()
        },
        body: JSON.stringify({
          grant_type: 'refresh_token',
          refresh_token: currentTokens.refreshToken,
          client_id: this.getClientId()
        })
      });
      
      if (!response.ok) {
        if (response.status === 400) {
          throw new Error('刷新令牌已失效，需要重新登录');
        }
        throw new Error(`令牌刷新失败: ${response.statusText}`);
      }
      
      const tokenData = await response.json();
      const newTokens: OAuthTokens = {
        accessToken: tokenData.access_token,
        refreshToken: tokenData.refresh_token || currentTokens.refreshToken,
        expiresAt: Date.now() + (tokenData.expires_in * 1000),
        scope: tokenData.scope,
        tokenType: tokenData.token_type
      };
      
      // 安全存储新令牌
      await this.storeTokensSecurely(newTokens);
      
      return newTokens;
      
    } catch (error) {
      // 刷新失败，清理本地令牌
      await this.clearStoredTokens();
      throw error;
    }
  }
  
  async authenticatedRequest(
    method: string,
    url: string, 
    body?: any
  ): Promise<any> {
    
    const maxRetries = 2;
    let retryCount = 0;
    
    while (retryCount <= maxRetries) {
      try {
        const tokens = await this.ensureValidToken();
        
        const response = await fetch(this.baseUrl + url, {
          method,
          headers: {
            'Authorization': `Bearer ${tokens.accessToken}`,
            'Content-Type': 'application/json',
            'User-Agent': this.getUserAgent()
          },
          body: body ? JSON.stringify(body) : undefined
        });
        
        if (response.status === 401 && retryCount < maxRetries) {
          // 令牌可能过期，强制刷新后重试
          await this.clearTokenCache();
          retryCount++;
          continue;
        }
        
        if (!response.ok) {
          throw new Error(`API请求失败: ${response.status} ${response.statusText}`);
        }
        
        return await response.json();
        
      } catch (error) {
        if (retryCount >= maxRetries) {
          throw error;
        }
        retryCount++;
        await sleep(1000 * retryCount); // 递增延迟
      }
    }
  }
}
```

### 4. 会话传输管理

```typescript
class BridgeTransportManager {
  private activeSessions = new Map<string, BridgeSession>();
  
  async createTransport(
    session: BridgeSession,
    sessionInfo: SessionStartPayload
  ): Promise<HybridTransport> {
    
    const transport = new HybridTransport({
      sessionId: session.id,
      preferredProtocol: session.transport,
      fallbackEnabled: true
    });
    
    // 1. 建立SSE连接用于接收远程消息
    const sseEndpoint = `${this.baseUrl}/sessions/${session.id}/events`;
    await transport.connectSSE(sseEndpoint, {
      headers: await this.getAuthHeaders(),
      heartbeatInterval: 30000,
      reconnectPolicy: {
        maxRetries: 5,
        backoffMultiplier: 2,
        maxDelay: 10000
      }
    });
    
    // 2. 准备WebSocket连接用于发送消息（按需建立）
    const wsEndpoint = `${this.baseUrl}/sessions/${session.id}/messages`.replace('https:', 'wss:');
    transport.prepareWebSocket(wsEndpoint, {
      headers: await this.getAuthHeaders(),
      pingInterval: 25000
    });
    
    // 3. 设置消息处理器
    transport.onMessage = async (message) => {
      await this.handleIncomingMessage(session, message);
    };
    
    transport.onError = (error) => {
      console.error(`传输错误 [${session.id}]:`, error.message);
      this.handleTransportError(session, error);
    };
    
    transport.onClose = () => {
      console.log(`传输连接关闭 [${session.id}]`);
      this.cleanupSession(session.id);
    };
    
    return transport;
  }
  
  private async handleIncomingMessage(
    session: BridgeSession,
    message: BridgeMessage
  ): Promise<void> {
    
    try {
      switch (message.type) {
        case 'user_input':
          await this.handleUserInput(session, message.payload);
          break;
          
        case 'interrupt':
          await this.handleInterrupt(session, message.payload);
          break;
          
        case 'config_update':
          await this.handleConfigUpdate(session, message.payload);
          break;
          
        default:
          console.warn(`未知的消息类型: ${message.type}`);
      }
      
    } catch (error) {
      console.error(`消息处理失败:`, error);
      
      // 发送错误响应
      await this.sendErrorResponse(session, message.id, error.message);
    }
  }
  
  private async handleUserInput(
    session: BridgeSession,
    payload: UserInputPayload
  ): Promise<void> {
    
    // 1. 创建本地QueryEngine实例
    const queryEngine = new QueryEngine({
      cwd: payload.workingDirectory || process.cwd(),
      tools: this.getAvailableTools(),
      commands: this.getAvailableCommands(),
      sessionId: session.id
    });
    
    // 2. 执行用户输入
    const responseStream = queryEngine.submitMessage(payload.message);
    
    // 3. 流式发送响应
    for await (const chunk of responseStream) {
      await this.sendMessageChunk(session, {
        type: 'assistant_response',
        chunk: chunk,
        messageId: payload.messageId
      });
    }
    
    // 4. 发送完成标记
    await this.sendMessage(session, {
      type: 'message_complete',
      messageId: payload.messageId,
      timestamp: Date.now()
    });
  }
  
  private async sendMessage(
    session: BridgeSession,
    message: any
  ): Promise<void> {
    
    const transport = this.getSessionTransport(session.id);
    if (!transport) {
      throw new Error(`会话传输不存在: ${session.id}`);
    }
    
    // 对于大消息优先使用WebSocket
    const messageSize = JSON.stringify(message).length;
    const useWebSocket = messageSize > 1024; // 1KB阈值
    
    if (useWebSocket && transport.isWebSocketReady()) {
      await transport.sendViaWebSocket(message);
    } else {
      // 回退到HTTP POST
      await this.sendViaHttpPost(session.id, message);
    }
  }
}
```

### 5. 心跳和连接维护

```typescript
class BridgeConnectionManager {
  private heartbeatInterval: NodeJS.Timeout | null = null;
  private connectionHealth = new Map<string, ConnectionHealth>();
  
  startHeartbeat(): void {
    // 每30秒发送心跳
    this.heartbeatInterval = setInterval(async () => {
      await this.sendHeartbeat();
    }, 30000);
  }
  
  private async sendHeartbeat(): Promise<void> {
    try {
      const healthInfo = await this.collectHealthInfo();
      
      const response = await this.apiClient.heartbeatWork({
        environmentId: this.environmentId,
        status: this.getCurrentStatus(),
        health: healthInfo,
        activeSessions: this.getActiveSessionIds(),
        timestamp: Date.now()
      });
      
      // 处理心跳响应中的指令
      if (response.commands) {
        await this.processServerCommands(response.commands);
      }
      
      // 更新连接健康度
      this.updateConnectionHealth('heartbeat', true);
      
    } catch (error) {
      console.error('心跳发送失败:', error.message);
      this.updateConnectionHealth('heartbeat', false);
      
      // 连续失败时采取措施
      await this.handleHeartbeatFailure(error);
    }
  }
  
  private async collectHealthInfo(): Promise<HealthInfo> {
    const memUsage = process.memoryUsage();
    const cpuUsage = process.cpuUsage();
    
    return {
      memory: {
        used: memUsage.heapUsed,
        total: memUsage.heapTotal,
        external: memUsage.external
      },
      cpu: {
        user: cpuUsage.user,
        system: cpuUsage.system
      },
      uptime: process.uptime(),
      platform: {
        nodeVersion: process.version,
        platform: process.platform,
        arch: process.arch
      },
      environment: {
        workingDirectory: process.cwd(),
        nodeEnv: process.env.NODE_ENV,
        availableTools: this.getAvailableTools().map(t => t.name)
      }
    };
  }
  
  private getCurrentStatus(): EnvironmentStatus {
    const activeSessions = this.sessionManager.getActiveSessionCount();
    const memUsage = process.memoryUsage();
    
    // 根据负载情况确定状态
    if (activeSessions >= 3) {
      return 'busy';
    }
    
    if (memUsage.heapUsed / memUsage.heapTotal > 0.8) {
      return 'busy';
    }
    
    return 'online';
  }
  
  private async handleHeartbeatFailure(error: any): Promise<void> {
    const health = this.connectionHealth.get('heartbeat');
    if (!health) return;
    
    health.consecutiveFailures++;
    
    if (health.consecutiveFailures >= 3) {
      console.warn('心跳连续失败，尝试重新连接...');
      
      // 尝试重新认证
      try {
        await this.oauthManager.clearTokenCache();
        await this.oauthManager.ensureValidToken();
        
        // 重置失败计数
        health.consecutiveFailures = 0;
        
      } catch (authError) {
        console.error('重新认证失败:', authError.message);
        
        if (health.consecutiveFailures >= 5) {
          // 连续失败太多次，退出Bridge模式
          console.error('连接无法恢复，退出Bridge模式');
          await this.shutdown();
        }
      }
    }
  }
  
  async shutdown(): Promise<void> {
    console.log('正在关闭Bridge连接...');
    
    // 1. 停止心跳
    if (this.heartbeatInterval) {
      clearInterval(this.heartbeatInterval);
      this.heartbeatInterval = null;
    }
    
    // 2. 优雅关闭所有活跃会话
    const activeSessions = this.sessionManager.getActiveSessions();
    
    await Promise.all(activeSessions.map(async (session) => {
      try {
        await this.sessionManager.closeSession(session.id, 'shutdown');
      } catch (error) {
        console.error(`关闭会话失败 [${session.id}]:`, error.message);
      }
    }));
    
    // 3. 注销环境
    try {
      await this.apiClient.unregisterEnvironment(this.environmentId);
    } catch (error) {
      console.error('环境注销失败:', error.message);
    }
    
    // 4. 清理资源
    this.connectionHealth.clear();
    this.sessionManager.cleanup();
    
    console.log('Bridge连接已关闭');
  }
}
```


## 相关页面
- [[bridge-远程控制系统设计]] — 总览