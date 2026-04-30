---
title: Bridge远程控制系统设计
category: 架构设计
direction: 系统设计
tech: 远程控制架构
tags:
  - 远程控制
  - 长轮询
  - OAuth认证
  - 会话管理
created: 2026-04-09
updated: 2026-04-23
complexity: ⭐⭐⭐
project: claude-code
capabilities:
  - Bridge远程控制系统设计核心实现
related:
  - type: 互补方案
    doc: 项目经验/开源项目/claw-code/claw-code-worker-boot-信任门可观测与提示恢复
    note: 本文聚焦远程环境如何通过网络桥接调用本地 Agent，对方聚焦本地 CLI worker 如何通过 `.claw/worker-state.json` 暴露状态、识别 trust gate 并恢复提示误投。
---

## 业务背景

现代开发环境中，开发者经常需要在多种环境间切换工作：

1. **本地开发环境**：拥有完整的开发工具链和系统访问权限
2. **远程开发环境**：Cloud IDE、远程服务器、容器化环境
3. **Web界面**：浏览器中的在线编辑器、协作平台
4. **移动设备**：平板电脑、手机上的代码查看和简单编辑

传统方案的局限性：
- **SSH方式**：需要复杂的网络配置，防火墙穿透困难
- **VPN连接**：企业环境复杂，个人使用门槛高
- **文件同步**：实时性差，冲突处理困难
- **Web IDE**：功能受限，无法访问本地资源

claude-code的Bridge系统通过"反向连接"模式解决了这一痛点：本地CLI主动连接到云端服务，建立安全的双向通信通道，使远程环境（如Claude.ai网页端）能够直接调用本地Agent执行代码操作。

## 业务规则与数据设计

### 核心架构模型

```typescript
// 环境注册信息
type BridgeEnvironment = {
  id: string;                    // 环境唯一标识
  name: string;                  // 机器名称
  workingDirectory: string;      // 工作目录
  gitBranch?: string;           // Git分支信息
  capabilities: string[];        // 支持的能力列表
  status: 'online' | 'offline' | 'busy';
  lastHeartbeat: number;        // 最后心跳时间
}

// 工作单元定义
type WorkItem = {
  id: string;
  sessionId: string;            // 会话标识
  type: 'session_start' | 'message' | 'session_end';
  payload: any;                 // 具体工作内容
  priority: 'high' | 'normal' | 'low';
  createdAt: number;
  expiresAt: number;           // 工作过期时间
}

// 会话状态管理
type BridgeSession = {
  id: string;
  environmentId: string;        // 关联的环境ID
  remoteOrigin: string;         // 远程发起方（如claude.ai）
  transport: 'sse' | 'websocket'; // 传输协议
  status: 'connecting' | 'active' | 'closed';
  createdAt: number;
  metadata?: {
    userAgent?: string;
    ipAddress?: string;
    features?: string[];
  };
}
```

### 长轮询工作模型

```mermaid
graph TD
    A[本地CLI启动] --> B[OAuth认证]
    B --> C[注册Bridge环境]
    C --> D[进入轮询循环]
    
    D --> E[pollForWork API调用]
    E --> F{有新工作?}
    F -->|否| G[等待30s后重试]
    G --> E
    
    F -->|是| H[接收WorkItem]
    H --> I[创建会话传输]
    I --> J[建立SSE/WebSocket]
    J --> K[处理远程消息]
    K --> L[执行本地Agent]
    L --> M[返回执行结果]
    
    M --> N{会话结束?}
    N -->|否| K
    N -->|是| O[关闭传输连接]
    O --> P[发送心跳更新]
    P --> E
    
    Q[错误/超时] --> R[指数退避重试]
    R --> S{重试次数<限制?}
    S -->|是| E
    S -->|否| T[退出Bridge模式]
```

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

## 关键代码实现

### 错误恢复和重连机制

```typescript
class BridgeResilience {
  private reconnectAttempts = 0;
  private maxReconnectAttempts = 10;
  private baseDelay = 1000; // 1秒基础延迟
  
  async handleConnectionLoss(): Promise<void> {
    console.log('检测到连接丢失，开始恢复流程...');
    
    while (this.reconnectAttempts < this.maxReconnectAttempts) {
      try {
        // 1. 等待指数退避延迟
        const delay = this.calculateBackoffDelay();
        console.log(`等待 ${delay}ms 后重试连接...`);
        await sleep(delay);
        
        // 2. 检查网络连通性
        const networkOk = await this.checkNetworkConnectivity();
        if (!networkOk) {
          console.log('网络不可达，跳过本次重连尝试');
          this.reconnectAttempts++;
          continue;
        }
        
        // 3. 尝试重新认证
        await this.oauthManager.ensureValidToken();
        
        // 4. 重新注册环境
        const environment = await this.apiClient.registerBridgeEnvironment();
        console.log(`环境重新注册成功: ${environment.id}`);
        
        // 5. 恢复会话（如果有）
        await this.recoverActiveSessions();
        
        // 6. 重启轮询循环
        this.restartWorkPollLoop();
        
        console.log('连接恢复成功');
        this.reconnectAttempts = 0;
        return;
        
      } catch (error) {
        console.error(`重连尝试 ${this.reconnectAttempts + 1} 失败:`, error.message);
        this.reconnectAttempts++;
        
        // 某些错误表示永久失败，不应继续重试
        if (this.isPermanentFailure(error)) {
          console.error('遇到永久性错误，停止重连');
          break;
        }
      }
    }
    
    console.error('达到最大重连次数，放弃重连');
    await this.shutdown();
  }
  
  private calculateBackoffDelay(): number {
    // 指数退避：1s, 2s, 4s, 8s, ..., 最大60s
    const exponentialDelay = Math.min(
      this.baseDelay * Math.pow(2, this.reconnectAttempts),
      60000
    );
    
    // 添加随机抖动避免雷群效应
    const jitter = Math.random() * 1000;
    
    return exponentialDelay + jitter;
  }
  
  private async checkNetworkConnectivity(): Promise<boolean> {
    try {
      // 尝试连接到已知的可靠服务
      const response = await fetch('https://www.google.com/generate_204', {
        method: 'HEAD',
        timeout: 5000
      });
      
      return response.ok;
    } catch {
      return false;
    }
  }
  
  private async recoverActiveSessions(): Promise<void> {
    // 从本地存储恢复会话信息
    const persistedSessions = await this.loadPersistedSessions();
    
    for (const sessionInfo of persistedSessions) {
      try {
        // 检查远程会话是否仍然有效
        const isValid = await this.apiClient.validateSession(sessionInfo.id);
        
        if (isValid) {
          // 重建传输连接
          await this.sessionManager.restoreSession(sessionInfo);
          console.log(`会话恢复成功: ${sessionInfo.id}`);
        } else {
          // 清理无效会话
          await this.cleanupPersistedSession(sessionInfo.id);
        }
      } catch (error) {
        console.error(`会话恢复失败 [${sessionInfo.id}]:`, error.message);
      }
    }
  }
}
```

### 安全和权限控制

```typescript
class BridgeSecurity {
  private trustedOrigins = new Set<string>();
  private sessionPermissions = new Map<string, SessionPermissions>();
  
  constructor() {
    // 预配置可信来源
    this.trustedOrigins.add('https://claude.ai');
    this.trustedOrigins.add('https://console.anthropic.com');
  }
  
  async validateIncomingSession(
    sessionInfo: SessionStartPayload
  ): Promise<SecurityValidation> {
    
    // 1. 验证来源域名
    if (!this.trustedOrigins.has(sessionInfo.origin)) {
      return {
        allowed: false,
        reason: `不受信任的来源: ${sessionInfo.origin}`
      };
    }
    
    // 2. 检查用户身份一致性
    const sessionUser = sessionInfo.userId;
    const currentUser = await this.getCurrentAuthenticatedUser();
    
    if (sessionUser !== currentUser.id) {
      return {
        allowed: false,
        reason: '用户身份不匹配'
      };
    }
    
    // 3. 验证会话权限要求
    const requestedPermissions = sessionInfo.requestedPermissions || [];
    const grantedPermissions = await this.evaluatePermissionRequests(
      requestedPermissions, 
      sessionInfo
    );
    
    // 4. 检查并发会话限制
    const activeSessions = this.sessionManager.getActiveSessionCount();
    if (activeSessions >= this.getMaxConcurrentSessions()) {
      return {
        allowed: false,
        reason: '已达到最大并发会话数限制'
      };
    }
    
    return {
      allowed: true,
      grantedPermissions
    };
  }
  
  private async evaluatePermissionRequests(
    requested: string[],
    sessionInfo: SessionStartPayload
  ): Promise<SessionPermissions> {
    
    const permissions: SessionPermissions = {
      canExecuteShell: false,
      canReadFiles: false,
      canWriteFiles: false,
      canAccessNetwork: false,
      allowedPaths: [],
      timeLimit: 3600000, // 1小时默认限制
      rateLimits: {
        commandsPerMinute: 10,
        fileOperationsPerMinute: 20
      }
    };
    
    // 根据来源和用户设置确定权限
    for (const permission of requested) {
      switch (permission) {
        case 'shell_execution':
          permissions.canExecuteShell = await this.askUserPermission(
            '远程会话请求Shell命令执行权限',
            sessionInfo
          );
          break;
          
        case 'file_read':
          permissions.canReadFiles = true; // 读取通常是安全的
          break;
          
        case 'file_write':
          permissions.canWriteFiles = await this.askUserPermission(
            '远程会话请求文件写入权限',
            sessionInfo
          );
          break;
          
        case 'network_access':
          permissions.canAccessNetwork = await this.askUserPermission(
            '远程会话请求网络访问权限',
            sessionInfo
          );
          break;
      }
    }
    
    // 应用路径限制
    permissions.allowedPaths = this.getWorkspaceRestrictedPaths();
    
    return permissions;
  }
  
  async checkMessagePermission(
    sessionId: string,
    message: BridgeMessage
  ): Promise<boolean> {
    
    const permissions = this.sessionPermissions.get(sessionId);
    if (!permissions) {
      console.error(`未找到会话权限配置: ${sessionId}`);
      return false;
    }
    
    switch (message.type) {
      case 'user_input':
        return this.checkUserInputPermission(message.payload, permissions);
        
      case 'file_operation':
        return this.checkFileOperationPermission(message.payload, permissions);
        
      case 'shell_command':
        return permissions.canExecuteShell;
        
      default:
        return true; // 其他消息类型默认允许
    }
  }
  
  private checkUserInputPermission(
    payload: UserInputPayload,
    permissions: SessionPermissions
  ): boolean {
    
    // 分析用户输入中是否包含需要特殊权限的操作
    const input = payload.message.toLowerCase();
    
    // 检查Shell命令模式
    if (input.includes('run ') || input.includes('execute ') || input.includes('bash ')) {
      return permissions.canExecuteShell;
    }
    
    // 检查文件操作
    if (input.includes('delete ') || input.includes('remove ') || input.includes('rm ')) {
      return permissions.canWriteFiles;
    }
    
    // 检查网络操作
    if (input.includes('curl ') || input.includes('wget ') || input.includes('download ')) {
      return permissions.canAccessNetwork;
    }
    
    return true; // 一般性输入允许
  }
  
  private async askUserPermission(
    description: string,
    sessionInfo: SessionStartPayload
  ): Promise<boolean> {
    
    // 在CLI中显示权限请求对话框
    const answer = await prompt({
      type: 'confirm',
      message: `${description}\n来源: ${sessionInfo.origin}\n用户: ${sessionInfo.userEmail}\n是否允许?`,
      default: false
    });
    
    return answer;
  }
}
```

## 遇到的问题与解决过程

### 问题1：长轮询连接不稳定

**现象**：Bridge连接经常断开，特别是在网络环境较差或防火墙较严的企业环境中。

**排查过程**：
1. 发现企业防火墙对长时间HTTP连接有超时限制
2. 某些代理服务器不支持长轮询或SSE
3. 移动网络环境下IP地址频繁变更导致连接中断

**解决方案**：
```typescript
class AdaptivePolling {
  private adaptiveTimeout = 30000; // 自适应超时时间
  private connectionQuality = 'good'; // good | fair | poor
  
  async adaptPollingStrategy(): Promise<void> {
    // 根据连接质量调整策略
    switch (this.connectionQuality) {
      case 'poor':
        this.adaptiveTimeout = 10000; // 短轮询
        this.enableFallbackMode();
        break;
      case 'fair':
        this.adaptiveTimeout = 20000; // 中等轮询
        break;
      case 'good':
        this.adaptiveTimeout = 30000; // 长轮询
        break;
    }
  }
  
  private enableFallbackMode(): void {
    // 启用降级模式：HTTP轮询 + WebSocket心跳
    this.useFallbackTransport = true;
    this.heartbeatInterval = 15000; // 加快心跳频率
  }
  
  async measureConnectionQuality(): Promise<void> {
    const start = Date.now();
    
    try {
      await this.apiClient.ping();
      const latency = Date.now() - start;
      
      if (latency < 200) {
        this.connectionQuality = 'good';
      } else if (latency < 1000) {
        this.connectionQuality = 'fair';
      } else {
        this.connectionQuality = 'poor';
      }
      
    } catch (error) {
      this.connectionQuality = 'poor';
    }
  }
}
```

### 问题2：会话状态同步问题

**现象**：远程端和本地端的会话状态不一致，导致消息丢失或重复处理。

**根因分析**：
- 网络中断时会话状态没有正确保存
- 重连后没有进行状态同步
- 消息去重机制不完善

**解决方案**：
```typescript
class SessionStateSync {
  private stateChecksum = new Map<string, string>();
  
  async synchronizeSessionState(sessionId: string): Promise<void> {
    // 1. 获取本地会话状态
    const localState = this.getLocalSessionState(sessionId);
    const localChecksum = this.calculateChecksum(localState);
    
    // 2. 获取远程会话状态
    const remoteState = await this.apiClient.getSessionState(sessionId);
    const remoteChecksum = remoteState.checksum;
    
    // 3. 比较校验和
    if (localChecksum === remoteChecksum) {
      console.log(`会话状态一致 [${sessionId}]`);
      return;
    }
    
    console.log(`检测到状态不一致 [${sessionId}]，开始同步...`);
    
    // 4. 执行状态同步
    const syncResult = await this.performStateSync(
      sessionId,
      localState,
      remoteState
    );
    
    // 5. 更新本地状态
    await this.updateLocalSessionState(sessionId, syncResult.mergedState);
    
    console.log(`会话状态同步完成 [${sessionId}]`);
  }
  
  private async performStateSync(
    sessionId: string,
    localState: SessionState,
    remoteState: SessionState
  ): Promise<SyncResult> {
    
    // 基于时间戳的三方合并策略
    const mergedMessages = this.mergeMessageHistory(
      localState.messages,
      remoteState.messages
    );
    
    // 合并会话配置（远程优先）
    const mergedConfig = {
      ...localState.config,
      ...remoteState.config
    };
    
    // 处理执行状态冲突
    const mergedExecutionState = this.resolveExecutionStateConflict(
      localState.executionState,
      remoteState.executionState
    );
    
    return {
      mergedState: {
        messages: mergedMessages,
        config: mergedConfig,
        executionState: mergedExecutionState,
        lastSyncTimestamp: Date.now()
      },
      conflicts: this.detectConflicts(localState, remoteState)
    };
  }
}
```

### 问题3：大量并发会话的资源管理

**现象**：多个Bridge会话同时活跃时，系统资源消耗过大，影响性能。

**解决方案**：
```typescript
class SessionResourceManager {
  private resourcePools = {
    queryEngines: new Pool<QueryEngine>({
      create: () => new QueryEngine(this.defaultConfig),
      destroy: (engine) => engine.cleanup(),
      max: 5, // 最多5个QueryEngine实例
      min: 1
    }),
    
    fileHandles: new Pool<FileHandle>({
      max: 20, // 最多20个文件句柄
      acquireTimeout: 5000
    })
  };
  
  async allocateSessionResources(sessionId: string): Promise<SessionResources> {
    // 1. 检查资源配额
    const currentSessions = this.getActiveSessionCount();
    if (currentSessions >= this.getMaxConcurrentSessions()) {
      throw new Error('已达到最大并发会话数');
    }
    
    // 2. 分配QueryEngine
    const queryEngine = await this.resourcePools.queryEngines.acquire();
    
    // 3. 设置资源限制
    const memoryLimit = this.calculateMemoryLimit(currentSessions);
    queryEngine.setMemoryLimit(memoryLimit);
    
    // 4. 注册资源清理钩子
    this.registerCleanupHook(sessionId, () => {
      this.resourcePools.queryEngines.release(queryEngine);
    });
    
    return {
      queryEngine,
      memoryLimit,
      cpuQuota: this.calculateCpuQuota(currentSessions)
    };
  }
  
  private calculateMemoryLimit(activeSessions: number): number {
    const totalMemory = os.totalmem();
    const baseReservation = totalMemory * 0.3; // 保留30%给系统
    const availableForSessions = totalMemory - baseReservation;
    
    // 平均分配给会话，但最少保证100MB
    const perSessionLimit = Math.max(
      availableForSessions / (activeSessions + 1),
      100 * 1024 * 1024
    );
    
    return perSessionLimit;
  }
}
```

## 可复用经验

### 1. 反向连接模式设计

**核心思想**：客户端主动连接服务端，避免NAT/防火墙问题
```typescript
// 传统模式：服务端 → 客户端（需要开放端口）
// 反向模式：客户端 → 服务端（无需配置防火墙）

interface ReverseConnectionPattern {
  // 客户端主动注册并轮询工作
  registerAndPoll(): Promise<void>;
  
  // 服务端队列化工作分发
  enqueueWork(work: WorkItem): Promise<void>;
  
  // 双向通信通过已建立的连接
  establishBidirectionalChannel(): Promise<Channel>;
}
```

### 2. 混合传输协议策略

**适用场景**：需要兼顾实时性和可靠性
```typescript
enum TransportProtocol {
  HTTP_LONG_POLL,  // 兼容性最好，穿透能力强
  SERVER_SENT_EVENTS, // 实时性好，单向推送
  WEBSOCKET,       // 双向实时，但可能被阻断
  HTTP_POST        // 可靠性最高，但延迟较大
}

class HybridTransport {
  async selectOptimalTransport(capabilities: NetworkCapabilities): Promise<TransportProtocol> {
    // 根据网络能力选择最佳传输方式
    if (capabilities.supportsWebSocket && capabilities.isLowLatency) {
      return TransportProtocol.WEBSOCKET;
    }
    
    if (capabilities.supportsSSE) {
      return TransportProtocol.SERVER_SENT_EVENTS;
    }
    
    return TransportProtocol.HTTP_LONG_POLL;
  }
}
```

### 3. 自适应重连策略

**关键要素**：
- **指数退避**：避免服务端过载
- **最大重试限制**：防止无限重连
- **网络探测**：区分网络问题和服务问题
- **错误分类**：永久性错误不应重试

### 4. 会话生命周期管理

```typescript
class SessionLifecycle {
  // 会话状态机
  private states = ['created', 'connecting', 'active', 'suspended', 'closing', 'closed'];
  
  async transitionState(sessionId: string, newState: string): Promise<void> {
    const currentState = this.getSessionState(sessionId);
    
    // 验证状态转换合法性
    if (!this.isValidTransition(currentState, newState)) {
      throw new Error(`无效的状态转换: ${currentState} -> ${newState}`);
    }
    
    // 执行转换前钩子
    await this.executePreTransitionHooks(sessionId, currentState, newState);
    
    // 更新状态
    this.updateSessionState(sessionId, newState);
    
    // 执行转换后钩子
    await this.executePostTransitionHooks(sessionId, newState);
  }
}
```

## 适用场景

### 直接适用场景

- **远程开发工具**：Cloud IDE、远程VS Code、在线编辑器
- **CI/CD系统**：构建代理、测试执行器、部署工具
- **运维管理**：远程服务器管理、批量运维操作
- **协作开发**：结对编程、代码审查、技术支持

### 需要适配的场景

- **P2P连接**：点对点直连，无需中央服务器
- **局域网环境**：企业内网环境，使用内部服务发现
- **离线模式**：支持离线工作队列和同步机制
- **移动端适配**：针对移动网络特点优化连接策略

### 技术栈要求

- **网络编程经验**：HTTP长连接、WebSocket、SSE等协议
- **认证授权**：OAuth 2.0、JWT令牌管理、安全存储
- **异步编程**：Promise、Stream、事件驱动架构
- **错误处理**：重试机制、降级策略、优雅关闭
- **资源管理**：连接池、内存管理、并发控制
