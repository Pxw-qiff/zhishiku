# Axios拦截器与JWT令牌自动刷新

**摘要**：> 来源项目：PPT-AI-Bot — 前端统一API层，通过Axios拦截器实现JWT注入和自动刷新
**标签**：#Axios #JWT #拦截器 #Token刷新
**创建日期**：2026-04-09

---

# Axios拦截器与JWT令牌自动刷新

> 来源项目：PPT-AI-Bot — 前端统一API层，通过Axios拦截器实现JWT注入和自动刷新

---

## 一、API实例创建

```typescript
import axios from 'axios'

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
})
```

---

## 二、请求拦截器：自动注入Token

```typescript
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})
```

**要点：** 每次请求自动从 `localStorage` 读取Token，无需每个API调用手动传入。

---

## 三、响应拦截器：401自动刷新

```typescript
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error.response?.status === 401) {
      const refreshToken = localStorage.getItem('refresh_token')
      if (refreshToken) {
        try {
          // 使用独立axios实例发请求，避免被拦截器递归拦截
          const res = await axios.post('/api/v1/auth/token/refresh', {
            refresh_token: refreshToken,
          })
          // 存储新Token
          localStorage.setItem('access_token', res.data.access_token)
          localStorage.setItem('refresh_token', res.data.refresh_token)
          // 用新Token重放原请求
          error.config.headers.Authorization = `Bearer ${res.data.access_token}`
          return api(error.config)
        } catch {
          // 刷新也失败，清除登录状态，跳转登录页
          localStorage.clear()
          window.location.href = '/login'
        }
      } else {
        localStorage.clear()
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)
```

### 关键细节

1. **使用原始axios**：刷新请求用 `axios.post` 而非 `api.post`，避免触发请求拦截器用过期Token
2. **重放原请求**：刷新成功后用 `api(error.config)` 重发失败的请求，用户无感知
3. **双Token更新**：后端实现了 Refresh Token Rotation，每次刷新都返回新的双Token

---

## 四、API模块化组织

按资源维度导出API对象，组件中直接调用：

```typescript
// 认证API
export const authApi = {
  sendSms: (phone: string) => api.post('/auth/sms/send', { phone }),
  loginByPhone: (phone: string, code: string) =>
    api.post('/auth/login/phone', { phone, code }),
  logout: () => api.post('/auth/logout'),
}

// 项目API
export const projectApi = {
  create: (title?: string) => api.post('/projects', { title }),
  list: (page = 1) => api.get('/projects', { params: { page } }),
  export: (id: string, format = 'pptx') =>
    api.post(`/projects/${id}/export`, { format }, { responseType: 'blob' }),
}

// 文件上传（覆盖Content-Type）
export const projectApi = {
  uploadReference: (id: string, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post(`/projects/${id}/upload-reference`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 60000,    // 上传文件超时设长
    })
  },
}
```

---

## 五、实践经验

1. **统一API层**：所有请求通过 `api` 实例发出，Token管理收敛在拦截器中
2. **文件下载**：导出PPTX等二进制文件时需设置 `responseType: 'blob'`
3. **文件上传**：使用 `FormData` + `multipart/form-data`，超时时间需单独加长
4. **并发刷新问题**：如果多个请求同时401，需要加锁避免多次刷新Token（本项目场景简单暂未加锁）
5. **清除策略**：刷新失败用 `localStorage.clear()` 一次性清除所有登录态

## 相关页面

