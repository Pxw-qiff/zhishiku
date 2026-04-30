---
title: WebSocket长时间AI任务实时通信
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - WebSocket
  - 实时通信
  - 长时间任务
  - 连接管理
  - 进度推送
scenes:
  - AI长时间任务进度推送
  - 实时状态同步
  - 前端实时展示AI处理进度
pitfalls:
  - WebSocket连接频繁断开
  - 消息丢失导致前端状态不同步
  - Nginx代理WebSocket超时
created: 2026-04-09
complexity: ⭐⭐⭐⭐
related:
  - FastAPI WebSocket实时通信实践
capabilities:
  - WebSocket实时通信与连接管理
---
## 业务背景

AI生成PPT是一个长时间任务，完整流程需要2-5分钟：需求分析(10s) → 资料搜索(30s) → 大纲生成(20s) → 逐页内容生成(2-3min) → PPTX导出(10s)。用户需要实时了解当前进度，并且可以随时中途停止任务。

**核心挑战：**

- 如何保持长时间的WebSocket连接稳定？
- 如何设计消息格式支持不同类型的进度推送？
- 用户刷新页面后如何恢复连接和状态同步？
- 如何处理网络断开时的消息重传和状态一致性？
- 如何支持用户在任意时刻停止正在进行的AI任务？

**业务约束：**

- 支持项目级连接管理（一个项目可以有多个浏览器标签页同时连接）
- 关键事件必须持久化到数据库，避免因连接断开丢失重要信息
- 停止命令必须有REST API后备方案，确保即使WebSocket断开也能执行
- 支持自动重连，用户无感知恢复连接

## 业务规则与数据设计

### WebSocket事件约定

```typescript
// 前端→后端事件
type ClientEvents = {
  "message:send": { message: string; webSearch?: boolean; model?: string }
  "requirement:confirm": { }
  "outline:confirm": { outline?: any }
  "visual:confirm": { templateId: string; userDescription?: string }
  "page:edit": { pageIndex: number; instruction: string; images?: string[] }
  "generation:stop": { }
}

// 后端→前端事件  
type ServerEvents = {
  "requirement:parsed": { topic: string; audience: string; pageCount: number }
  "search:started": { }
  "search:progress": { query: string; resultCount: number }
  "outline:generated": { outline: any[] }
  "page:generating": { pageIndex: number; total: number; title: string }
  "generation:completed": { totalPages: number }
  "error": { message: string; retryAction?: string }
}
```

### 连接管理数据结构

```python
class ConnectionManager:
    # 项目级连接池：project_id -> Set[WebSocket]
    project_connections: Dict[str, Set[WebSocket]] = {}
    
    # 需要持久化的关键事件映射
    PERSIST_EVENT_MAP = {
        "requirement:parsed": "requirement_card",
        "outline:generated": "outline_card", 
        "generation:completed": "text",
        "error": "text"
    }
```

### 消息优先级与处理策略

```python
# 关键命令事件（需要特殊处理）
CRITICAL_EVENTS = ["generation:stop", "requirement:confirm", "outline:confirm"]

# 进度通知事件（允许丢失，但需要记录日志）  
PROGRESS_EVENTS = ["search:progress", "page:generating"]

# 状态变更事件（必须持久化到数据库）
STATE_CHANGE_EVENTS = ["requirement:parsed", "outline:generated", "visual:ready"]
```

## 完整实现流程

### 1. WebSocket连接建立与认证

```mermaid
sequenceDiagram
    participant C as 前端Client
    participant W as WebSocket端点
    participant A as 认证模块  
    participant M as ConnectionManager
    participant D as Database
    
    C->>W: 连接请求 /ws/project/{id}?token=xxx
    W->>A: 提取并验证JWT令牌
    A->>D: 查询用户权限
    D-->>A: 返回用户信息
    A->>W: 验证项目访问权限
    W->>M: 将连接加入项目连接池
    M-->>C: 连接建立成功
```

**认证实现关键代码：**

```python
async def _authenticate_websocket_user(websocket: WebSocket) -> User:
    """认证WebSocket连接用户"""
    token = _get_websocket_token(websocket)  # 支持Header和Query两种方式
    if not token:
        raise ValueError("未提供访问令牌")
    
    try:
        payload = verify_token(token)
        user_id = payload.get("sub")
        if not user_id or payload.get("type") != "access":
            raise ValueError("无效凭证")
            
        async with async_session_factory() as db:
            user = await db.get(User, user_id)
            if not user or not user.is_active:
                raise ValueError("用户不存在或已禁用")
            return user
    except pyjwt.ExpiredSignatureError:
        raise ValueError("令牌已过期")
```

### 2. 项目级连接池管理

```mermaid
graph TB
    A[新WebSocket连接] --> B{验证项目访问权限}
    B -->|成功| C[加入项目连接池]
    B -->|失败| D[关闭连接]
    C --> E[项目连接池Map<project_id, Set<WebSocket>>]
    F[连接断开] --> G[从连接池移除]
    G --> H{连接池是否为空}
    H -->|是| I[清理项目连接池条目]
    H -->|否| J[保留其他连接]
```

**连接池核心实现：**

```python
class ConnectionManager:
    def __init__(self):
        self.project_connections: Dict[str, Set[WebSocket]] = {}

    async def connect(self, ws: WebSocket, project_id: str):
        await ws.accept()
        self.project_connections.setdefault(project_id, set()).add(ws)
        logger.debug(f"WebSocket连接建立: project_id={project_id}")

    def disconnect(self, ws: WebSocket, project_id: str):
        if project_id in self.project_connections:
            self.project_connections[project_id].discard(ws)
            # 自动清理空的连接池
            if not self.project_connections[project_id]:
                del self.project_connections[project_id]
        logger.debug(f"WebSocket连接断开: project_id={project_id}")
```

### 3. 消息路由与事件分发

```mermaid
graph LR
    A[接收WebSocket消息] --> B[JSON解析]
    B --> C{事件类型路由}
    C -->|message:send| D[聊天消息处理]
    C -->|generation:stop| E[停止任务处理]
    C -->|requirement:confirm| F[需求确认处理]
    C -->|page:edit| G[页面编辑处理]
    D --> H[调用业务服务]
    E --> H
    F --> H
    G --> H
    H --> I[推送结果到前端]
```

**消息路由核心代码：**

```python
@router.websocket("/ws/project/{project_id}")
async def websocket_project(websocket: WebSocket, project_id: str):
    user = await _authorize_websocket_project_access(websocket, project_id)
    if not user:
        return
        
    await ws_manager.connect(websocket, project_id)
    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            event = message.get("event", "")
            payload = message.get("data", {})
            
            # 事件路由分发
            if event == "message:send":
                await _handle_chat_message(project_id, payload)
            elif event == "generation:stop":
                await _handle_generation_stop(project_id, payload)
            elif event == "requirement:confirm":
                await _handle_requirement_confirm(project_id, payload)
            # ... 其他事件处理
                
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, project_id)
```

### 4. 关键事件自动持久化机制

**业务规则：** 重要的AI处理结果必须自动保存到聊天记录，确保用户刷新页面后能看到完整历史

```python
async def send_to_project(self, project_id: str, message: dict):
    """向项目的所有连接发送消息，并对关键事件自动持久化"""
    event = message.get("event", "")
    connections = self.project_connections.get(project_id, set()).copy()
    
    # 发送WebSocket消息到所有连接
    for ws in connections:
        try:
            await ws.send_json(message)
        except Exception as e:
            logger.warning(f"WebSocket发送失败: {e}")
            self.project_connections.get(project_id, set()).discard(ws)
    
    # 自动持久化关键事件到聊天记录
    if event in self.PERSIST_EVENT_MAP:
        msg_type = self.PERSIST_EVENT_MAP[event]
        data = message.get("data", {})
        content = self._generate_chat_content(event, data)
        
        chat_msg = {
            "id": f"ai-{int(time.time() * 1000)}-{event.replace(':', '-')}",
            "role": "ai",
            "content": content,
            "type": msg_type,
            "data": data,
            "timestamp": int(time.time() * 1000),
        }
        
        try:
            async with async_session_factory() as db:
                service = ProjectService(db)
                await service.append_chat_message(project_id, chat_msg)
        except Exception as e:
            logger.warning(f"持久化消息失败: {e}")
```

### 5. 自动重连与连接恢复

```mermaid
graph TB
    A[WebSocket连接断开] --> B{是否为主动断开}
    B -->|是| C[不重连]
    B -->|否| D[启动重连定时器]
    D --> E[等待3秒]
    E --> F[尝试重新连接]
    F --> G{连接是否成功}
    G -->|成功| H[恢复正常通信]
    G -->|失败| D
```

**前端自动重连实现：**

```typescript
export class WebSocketManager {
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private intentionalClose: boolean = false

  connect(projectId: string) {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const token = localStorage.getItem('access_token')
    const url = `${protocol}//${window.location.host}/ws/project/${projectId}?token=${encodeURIComponent(token)}`
    
    this.ws = new WebSocket(url)
    
    this.ws.onclose = () => {
      if (!this.intentionalClose) {
        this._scheduleReconnect()
      }
    }
  }

  private _scheduleReconnect() {
    if (this.projectId) {
      this.reconnectTimer = setTimeout(() => {
        console.log('[WS] 尝试重连...')
        this.connect(this.projectId)
      }, 3000)
    }
  }
}
```

### 6. 停止命令的双通道保障

**业务问题：** 用户点击停止按钮时，WebSocket可能已断开，必须确保停止命令能够送达

**解决方案：** WebSocket + REST API双通道，任一成功即可

```typescript
send(event: string, data: Record<string, any> = {}) {
  if (this.ws?.readyState === WebSocket.OPEN) {
    this.ws.send(JSON.stringify({ event, data }))
  } else {
    console.warn(`[WS] 连接未就绪，事件=${event}`)
    // 关键命令自动走REST API后备
    if (event === 'generation:stop') {
      this._stopViaRest()
    }
  }
}

private async _stopViaRest() {
  try {
    const token = localStorage.getItem('access_token')
    const url = `/api/projects/${this.projectId}/stop-generation?token=${encodeURIComponent(token)}`
    const resp = await fetch(url, { method: 'POST' })
    if (resp.ok) {
      console.log('[WS] 通过REST API成功发送停止请求')
    }
  } catch (e) {
    console.error('[WS] REST API停止请求异常:', e)
  }
}
```

## 关键代码实现

### WebSocket端点完整实现

```python
@router.websocket("/ws/project/{project_id}")
async def websocket_project(websocket: WebSocket, project_id: str):
    """项目WebSocket端点，处理实时双向通信"""
    user = await _authorize_websocket_project_access(websocket, project_id)
    if not user:
        return

    await ws_manager.connect(websocket, project_id)
    logger.info(f"WebSocket连接已授权: project_id={project_id}, user_id={user.id}")
    
    try:
        while True:
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
                event = message.get("event", "")
                payload = message.get("data", {})

                logger.debug(f"WebSocket收到消息: project_id={project_id}, event={event}")

                # 根据事件类型分发处理
                if event == "message:send":
                    await _handle_chat_message(project_id, payload)
                elif event == "generation:stop":
                    await _handle_generation_stop(project_id, payload)
                elif event == "requirement:confirm":
                    await _handle_requirement_confirm(project_id, payload)
                # ... 其他事件处理器

            except json.JSONDecodeError:
                logger.warning(f"无效的WebSocket消息格式: {data[:100]}")
                
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, project_id)
    except RuntimeError as e:
        # 连接在处理期间被关闭
        logger.debug(f"WebSocket连接异常关闭: project_id={project_id}, error={e}")
        ws_manager.disconnect(websocket, project_id)
    except Exception as e:
        logger.error(f"WebSocket未知异常: project_id={project_id}, error={e}")
        ws_manager.disconnect(websocket, project_id)
```

### 全局停止标志管理

```python
# 全局生成停止标志：project_id -> True 表示该项目需要停止生成
_generation_stop_flags: Dict[str, bool] = {}

async def _handle_generation_stop(project_id: str, payload: dict):
    """处理用户停止生成请求"""
    _generation_stop_flags[project_id] = True
    logger.info(f"用户请求停止生成: project_id={project_id}")
    
    # 更新项目状态为已停止
    try:
        async with async_session_factory() as db:
            service = ProjectService(db)
            await service.update_status(project_id, "EDITING")
    except Exception as e:
        logger.warning(f"更新停止状态失败: {e}")
    
    # 通知前端停止完成
    await ws_manager.send_to_project(project_id, {
        "event": "generation:stopped",
        "data": {"status": "ok"}
    })

def is_generation_stopped(project_id: str) -> bool:
    """检查生成任务是否被用户停止"""
    return _generation_stop_flags.get(project_id, False)

def clear_stop_flag(project_id: str):
    """清除停止标志（任务完成或重新开始时调用）"""
    _generation_stop_flags.pop(project_id, None)
```

### 消息内容模板生成

```python
# 事件内容模板映射
EVENT_CONTENT_MAP = {
    "requirement:parsed": "我理解你的需求如下：",
    "search:all-completed": lambda d: f"资料搜集完成，找到 {d.get('resultCount', 0)} 条相关结果。",
    "outline:generated": "大纲已生成！你可以调整后确认，或直接确认继续：",
    "generation:completed": lambda d: f"PPT已全部完成！共 {d.get('totalPages', 0)} 页。",
    "error": lambda d: f"[错误] {d.get('message', '发生了错误，请重试')}"
}

def _generate_chat_content(self, event: str, data: dict) -> str:
    """根据事件类型生成聊天消息内容"""
    content_tmpl = self.EVENT_CONTENT_MAP.get(event, "")
    return content_tmpl(data) if callable(content_tmpl) else content_tmpl
```

## 遇到的问题与解决过程

### 问题1：WebSocket连接频繁断开重连

**现象：** 用户报告页面会间歇性显示"连接断开，正在重连..."，影响使用体验

**排查过程：**

1. 通过Nginx access日志发现大量WebSocket握手失败记录
2. 检查负载均衡配置，发现websocket相关超时设置过短
3. 监控发现某些长时间AI任务导致连接空闲超过默认超时

**解决方案：**

```nginx
# Nginx WebSocket配置优化
location /ws/ {
    proxy_pass http://backend;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    
    # 增加超时配置
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;
    proxy_connect_timeout 10s;
}
```

```python
# 后端增加心跳机制
async def _send_heartbeat(self, project_id: str):
    """定期发送心跳，保持连接活跃"""
    while project_id in self.project_connections:
        await asyncio.sleep(30)  # 每30秒发送一次
        await self.send_to_project(project_id, {
            "event": "heartbeat",
            "data": {"timestamp": int(time.time())}
        })
```

### 问题2：消息丢失导致前端状态不同步

**现象：** 用户刷新页面后，看不到之前的AI生成结果，需要重新开始

**根因分析：**

- WebSocket消息是临时的，连接断开后无法重传
- 关键的AI处理结果没有持久化到数据库
- 前端重连后没有状态恢复机制

**解决方案：**

```python
# 关键事件自动持久化到聊天记录
PERSIST_EVENT_MAP = {
    "requirement:parsed": "requirement_card",
    "search:all-completed": "text", 
    "outline:generated": "outline_card",
    "visual:ready": "visual_card",
    "generation:completed": "text",
    "error": "text"
}

# 前端重连时主动拉取历史记录
async reconnectAndSync() {
  await this.connect(this.projectId)
  
  // 重新拉取项目状态和聊天历史
  const project = await projectApi.get(this.projectId)
  const chatHistory = project.chat_messages || []
  
  // 恢复前端状态
  this.restoreStateFromHistory(chatHistory)
}
```

### 问题3：并发连接下的消息广播性能问题

**现象：** 当单个项目有多个浏览器标签页时，消息推送延迟明显增加

**性能分析：**

- `send_to_project`方法对每个连接逐个发送，没有并发处理
- 某个连接发送失败会阻塞其他连接的消息推送
- 连接池清理逻辑在发送过程中执行，影响性能

**优化方案：**

```python
async def send_to_project(self, project_id: str, message: dict):
    """并发发送消息到项目的所有连接"""
    connections = self.project_connections.get(project_id, set()).copy()
    if not connections:
        return
        
    # 并发发送到所有连接
    async def send_to_connection(ws: WebSocket):
        try:
            await ws.send_json(message)
            return ws, True
        except Exception as e:
            logger.warning(f"WebSocket发送失败: {e}")
            return ws, False
    
    # 使用asyncio.gather并发处理
    results = await asyncio.gather(
        *[send_to_connection(ws) for ws in connections],
        return_exceptions=True
    )
    
    # 清理失效连接
    failed_connections = {ws for ws, success in results if not success}
    if failed_connections:
        self.project_connections[project_id] -= failed_connections
```

### 问题4：停止命令时序问题

**现象：** 用户点击停止后，AI任务仍然继续执行了几秒才真正停止

**根因：** 停止标志检查不够频繁，AI Agent在长时间处理时没有及时响应停止信号

**解决方案：**

```python
# 在AI Agent的关键循环中增加停止检查
async def generate_all_pages(self, project_id: str, ...):
    for i, page_outline in enumerate(pages):
        # 每页生成前检查停止标志
        if is_generation_stopped(project_id):
            logger.info(f"生成被停止: project={project_id}, 完成 {i}/{len(pages)} 页")
            break
            
        # 生成当前页面内容...
        page_content = await self._generate_single_page(page_outline)
        
        # 生成完成后再次检查（避免无用的后续处理）
        if is_generation_stopped(project_id):
            break
```

## 可复用经验

### 1. 项目级连接池设计模式

**适用场景：** 需要按业务实体（项目、房间、频道等）组织WebSocket连接的场景

**核心思想：** 

- 使用`Map<业务ID, Set<连接>>`的数据结构管理连接
- 支持一对多广播（一个业务实体对应多个客户端连接）
- 自动清理空的连接池，避免内存泄漏

**复用模板：**

```python
class BusinessConnectionManager:
    def __init__(self):
        self.connections: Dict[str, Set[WebSocket]] = {}
    
    async def join_business(self, ws: WebSocket, business_id: str):
        await ws.accept() 
        self.connections.setdefault(business_id, set()).add(ws)
        
    def leave_business(self, ws: WebSocket, business_id: str):
        if business_id in self.connections:
            self.connections[business_id].discard(ws)
            if not self.connections[business_id]:
                del self.connections[business_id]
                
    async def broadcast_to_business(self, business_id: str, message: dict):
        connections = self.connections.get(business_id, set()).copy()
        for ws in connections:
            try:
                await ws.send_json(message)
            except Exception:
                self.connections.get(business_id, set()).discard(ws)
```

### 2. 关键事件自动持久化机制

**核心价值：** 解决WebSocket临时性消息在连接断开后丢失的问题

**设计要点：**

- 定义关键事件白名单，只持久化重要的业务结果
- 事件内容使用模板生成，保持格式一致性
- 持久化操作使用独立的数据库事务，不影响主业务流程

**复用代码：**

```python
class EventPersistenceManager:
    # 定义需要持久化的事件类型
    PERSIST_EVENTS = {"task:completed", "error:occurred", "milestone:reached"}
    
    # 事件内容生成模板
    CONTENT_TEMPLATES = {
        "task:completed": lambda d: f"任务已完成: {d.get('taskName')}",
        "error:occurred": lambda d: f"发生错误: {d.get('message')}"
    }
    
    async def send_and_persist(self, business_id: str, event: str, data: dict):
        # 发送实时消息
        await self.broadcast(business_id, {"event": event, "data": data})
        
        # 持久化关键事件
        if event in self.PERSIST_EVENTS:
            await self._persist_event(business_id, event, data)
    
    async def _persist_event(self, business_id: str, event: str, data: dict):
        content_gen = self.CONTENT_TEMPLATES.get(event)
        content = content_gen(data) if content_gen else f"事件: {event}"
        
        record = {
            "business_id": business_id,
            "event_type": event,
            "content": content,
            "data": data,
            "timestamp": int(time.time() * 1000)
        }
        
        try:
            async with get_db_session() as db:
                await save_event_record(db, record)
        except Exception as e:
            logger.warning(f"事件持久化失败: {e}")
```

### 3. 双通道命令传输模式

**应用场景：** 关键操作（如停止、取消、紧急处理）需要高可靠性传输

**实现策略：**

- 主通道：WebSocket实时传输，响应速度快
- 备用通道：HTTP REST API，可靠性高
- 自动降级：WebSocket不可用时自动切换到REST API

**通用实现：**

```typescript
class ReliableCommandSender {
  async sendCriticalCommand(command: string, data: any): Promise<boolean> {
    // 优先尝试WebSocket
    if (this.isWebSocketReady()) {
      try {
        await this.sendViaWebSocket(command, data)
        return true
      } catch (error) {
        console.warn('WebSocket发送失败，切换到REST API')
      }
    }
    
    // 降级到REST API
    try {
      await this.sendViaRestAPI(command, data)
      return true
    } catch (error) {
      console.error('所有通道都失败:', error)
      return false
    }
  }
  
  private async sendViaWebSocket(command: string, data: any) {
    this.ws.send(JSON.stringify({ event: command, data }))
  }
  
  private async sendViaRestAPI(command: string, data: any) {
    const response = await fetch(`/api/commands/${command}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    })
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
  }
}
```

## 适用场景

### 完全适用的场景

1. **AI内容生成类应用**
   - 文档生成、视频制作、代码生成等长时间AI任务
   - 需要实时进度反馈和用户交互确认
   - 支持随时停止和修改需求

2. **协同编辑类应用**  
   - 多人在线文档、白板、设计工具
   - 需要实时同步状态和操作历史
   - 支持离线重连和状态恢复

3. **任务监控类应用**
   - 数据处理管道、批处理任务监控
   - 需要实时状态推送和进度追踪
   - 支持任务控制（开始、停止、重试）

### 需要调整的场景

1. **高并发场景**：需要增加连接池分片和消息队列
2. **跨服务器场景**：需要引入Redis等外部存储做连接状态共享
3. **强安全要求场景**：需要增加消息加密和访问控制

### 扩展建议

1. **引入消息队列**：对于高并发场景，可以使用Redis Stream或RabbitMQ做消息缓冲
2. **支持集群部署**：使用Redis做连接状态共享，支持WebSocket负载均衡
3. **增加监控告警**：监控连接数、消息延迟、失败率等关键指标
