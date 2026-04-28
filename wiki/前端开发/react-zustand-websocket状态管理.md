# React + Zustand + WebSocket实时状态管理

**摘要**：> 来源项目：PPT-AI-Bot — 前端使用 Zustand 管理全局状态，WebSocket 接收后端实时推送
**标签**：#React #Zustand #WebSocket #状态管理
**创建日期**：2026-04-09

---

# React + Zustand + WebSocket实时状态管理

> 来源项目：PPT-AI-Bot — 前端使用 Zustand 管理全局状态，WebSocket 接收后端实时推送

---

## 一、WebSocket管理器封装

### 1.1 单例模式

```typescript
export class WebSocketManager {
  private ws: WebSocket | null = null
  private callbacks: Map<string, WSCallback[]> = new Map()
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private projectId: string = ''
  private intentionalClose: boolean = false   // 区分主动断开和意外断开
}

export const wsManager = new WebSocketManager()
```

### 1.2 连接管理

```typescript
connect(projectId: string) {
  this.projectId = projectId
  // 关闭旧连接：先清除事件处理器，避免旧连接的onclose触发误重连
  if (this.ws) {
    this.ws.onclose = null
    this.ws.onerror = null
    this.ws.onmessage = null
    this.ws.close()
    this.ws = null
  }

  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const token = localStorage.getItem('access_token')
  const url = `${protocol}//${window.location.host}/ws/project/${projectId}?token=${token}`
  this.ws = new WebSocket(url)

  this.ws.onclose = () => {
    if (!this.intentionalClose) {
      this._scheduleReconnect()   // 意外断开才重连
    }
  }
}

disconnect() {
  this.intentionalClose = true   // 标记为主动断开
  this.ws?.close()
}
```

**关键设计：** `intentionalClose` 标志区分主动断开和意外断开，避免页面切换时触发不必要的重连。

### 1.3 事件发布/订阅

```typescript
// 注册监听
wsManager.on('ai:page', (msg) => { /* 处理页面生成事件 */ })

// 通配符监听（调试用）
wsManager.on('*', (msg) => console.log('[WS]', msg))

// 发送消息
wsManager.send('message:send', { content: '用户输入' })

// 移除监听
wsManager.off('ai:page')
```

### 1.4 REST后备通道

WebSocket断连时，关键命令自动降级到REST API：

```typescript
send(event: string, data: Record<string, any> = {}) {
  if (this.ws?.readyState === WebSocket.OPEN) {
    this.ws.send(JSON.stringify({ event, data }))
  } else {
    // 关键命令走REST后备
    if (event === 'generation:stop') {
      this._stopViaRest()
    }
  }
}
```

---

## 二、Zustand状态管理

### 2.1 Store设计模式

```typescript
import { create } from 'zustand'

interface ProjectStore {
  projects: Project[]
  currentProject: Project | null
  loading: boolean
  fetchProjects: () => Promise<void>
  setCurrentProject: (project: Project) => void
}

export const useProjectStore = create<ProjectStore>((set) => ({
  projects: [],
  currentProject: null,
  loading: false,
  fetchProjects: async () => {
    set({ loading: true })
    const res = await projectApi.list()
    set({ projects: res.data.items, loading: false })
  },
  setCurrentProject: (project) => set({ currentProject: project }),
}))
```

### 2.2 命名约定

- Store文件：`xxxStore.ts`
- Hook导出：`useXxxStore`
- 位置：`src/stores/` 目录

### 2.3 与WebSocket联动

在React组件中，通过 `useEffect` 注册WebSocket监听，更新Zustand状态：

```typescript
useEffect(() => {
  const handlePage = (msg: WSMessage) => {
    useProjectStore.getState().addPage(msg.data)
  }
  wsManager.on('ai:page', handlePage)
  return () => wsManager.off('ai:page', handlePage)
}, [])
```

---

## 三、自动重连策略

```typescript
private _scheduleReconnect() {
  if (this.projectId) {
    this.reconnectTimer = setTimeout(() => {
      this.connect(this.projectId)
    }, 3000)   // 3秒后重连
  }
}
```

---

## 四、实践经验

1. **清除旧连接事件**：切换项目时，必须先把旧WebSocket的 `onclose` 设为null再关闭，否则会触发误重连
2. **intentionalClose标志**：页面卸载时设为true，防止卸载后仍在重连
3. **Token通过URL传递**：WebSocket不支持自定义Header，JWT通过查询参数传递
4. **Zustand vs Redux**：Zustand更轻量，无需Provider包裹，适合中小型项目
5. **通配符监听**：`wsManager.on('*', cb)` 在开发调试时非常有用，可以监控所有事件

## 相关页面

