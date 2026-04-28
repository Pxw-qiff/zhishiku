# Bridge远程控制系统设计 — 关键代码实现

**摘要**：Bridge远程控制系统设计的关键代码实现部分。
**标签**：#远程控制 #长轮询 #OAuth认证 #会话管理
**创建日期**：2026-04-09
**来源**：从 [[bridge-远程控制系统设计]] 拆分

---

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


## 相关页面
- [[bridge-远程控制系统设计]] — 总览