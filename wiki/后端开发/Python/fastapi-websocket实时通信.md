# FastAPI WebSocket实时通信实践

**摘要**：> 来源项目：PPT-AI-Bot — AI驱动的PPT生成系统，后端通过WebSocket向前端推送AI生成的实时进度
**标签**：#FastAPI #WebSocket #实时通信 #连接管理
**创建日期**：2026-04-09

---

# FastAPI WebSocket实时通信实践

> 来源项目：PPT-AI-Bot — AI驱动的PPT生成系统，后端通过WebSocket向前端推送AI生成的实时进度

---

## 一、核心架构

### 1.1 连接管理器（ConnectionManager）

采用 **项目级WebSocket连接池**，同一项目的多个客户端共享消息：

```python
class ConnectionManager:
    def __init__(self):
        # key=project_id, value=该项目下所有WebSocket连接
        self.project_connections: Dict[str, Set[WebSocket]] = {}

    async def connect(self, ws: WebSocket, project_id: str):
        await ws.accept()
        self.project_connections.setdefault(project_id, set()).add(ws)

    def disconnect(self, ws: WebSocket, project_id: str):
        if project_id in self.project_connections:
            self.project_connections[project_id].discard(ws)
            if not self.project_connections[project_id]:
                del self.project_connections[project_id]
```

**设计要点：**
- 使用 `Set[WebSocket]` 而非 `List`，避免重复连接
- 断开连接后检查集合是否为空，及时释放内存
- 按项目维度隔离，广播消息只发给相关用户

### 1.2 事件驱动消息协议

前后端统一使用 JSON 格式，包含 `event` 和 `data` 两个字段：

```python
# 发送消息格式
{"event": "ai:message", "data": {"content": "生成中..."}}

# 接收消息格式
{"event": "message:send", "data": {"content": "用户输入"}}
```

**事件类型约定表：**

| 事件名 | 方向 | 说明 |
|--------|------|------|
| `message:send` | 前端→后端 | 用户发送消息 |
| `outline:direct-submit` | 前端→后端 | 大纲直出模式 |
| `generation:stop` | 前端→后端 | 停止生成 |
| `requirement:parsed` | 后端→前端 | 需求分析完成 |
| `outline:generated` | 后端→前端 | 大纲生成完成 |
| `ai:page` | 后端→前端 | 单页内容生成完成 |
| `generation:completed` | 后端→前端 | 全部生成完成 |
| `error` | 后端→前端 | 错误信息 |

---

## 二、消息自动持久化

通过事件映射表，关键事件在推送给前端的同时自动存入数据库聊天记录：

```python
# 需要持久化的事件 → ChatMessage.type 映射
PERSIST_EVENT_MAP = {
    "requirement:parsed": "requirement_card",
    "outline:generated": "outline_card",
    "generation:completed": "text",
    "error": "text",
}

# 事件 → 聊天消息内容模板（支持静态字符串和动态lambda）
EVENT_CONTENT_MAP = {
    "requirement:parsed": "我理解你的需求如下：",
    "generation:completed": lambda d: f"PPT已全部完成！共 {d.get('totalPages', 0)} 页。",
    "error": lambda d: f"[错误] {d.get('message', '发生了错误，请重试')}",
}
```

**优势：** 将消息持久化逻辑收敛在 `send_to_project` 方法内，避免散落在各Agent中，维护成本低。

---

## 三、WebSocket认证

WebSocket不支持标准HTTP头，通过URL查询参数传递JWT Token：

```python
@router.websocket("/ws/project/{project_id}")
async def ws_endpoint(ws: WebSocket, project_id: str):
    token = ws.query_params.get("token")
    if token:
        payload = verify_token(token)
        # 验证用户身份和项目访问权限
```

---

## 四、全局停止标志

使用内存字典实现生成任务的即时取消：

```python
# 全局生成停止标志：project_id -> True
_generation_stop_flags: Dict[str, bool] = {}

# Agent循环中检查
if _generation_stop_flags.get(project_id):
    logger.info(f"生成已被用户停止: project_id={project_id}")
    break
```

---

## 五、踩坑经验

1. **连接复用**：前端切换页面时必须先关闭旧连接再建新连接，否则旧连接的 `onclose` 会触发误重连
2. **大纲直出事件**：`directOutline` 模式必须走 `outline:direct-submit` 事件，不能走 `message:send`，否则会误入需求拆解流程
3. **REST后备**：WebSocket断连时，关键命令（如停止生成）需要REST API后备通道
4. **日志含连接数**：广播日志中打印当前连接数，方便排查"消息已发但客户端没收到"的问题

## 相关页面

