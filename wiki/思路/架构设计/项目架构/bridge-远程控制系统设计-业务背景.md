# Bridge远程控制系统设计 — 业务背景

**摘要**：Bridge远程控制系统设计的业务背景部分。
**标签**：#远程控制 #长轮询 #OAuth认证 #会话管理
**创建日期**：2026-04-09
**来源**：从 [[bridge-远程控制系统设计]] 拆分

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


## 相关页面
- [[bridge-远程控制系统设计]] — 总览