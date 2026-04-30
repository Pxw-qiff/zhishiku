---
title: MindAPI 项目全景与核心架构
category: 项目经验
direction: AI项目
project: MindAPI
tags:
  - Go
  - Gin
  - GORM
  - 适配器模式
  - 中继系统
  - 分层架构
scenes:
  - AI API聚合网关
  - 多提供商统一接入
  - SaaS计费平台
  - AI中转站运营
capabilities:
  - 适配器模式统一多提供商
  - 计费会话原子化
  - 混合缓存降级
  - 三数据库兼容
complexity: ⭐⭐⭐⭐⭐
created: 2026-04-10
---

# MindAPI 项目全景与核心架构

## 项目定位

MindAPI（代码库名 new-api）是一个用 Go 构建的 **AI API 网关/代理系统**，将 40+ 个上游 AI 提供商（OpenAI、Claude、Gemini、Azure、AWS Bedrock 等）聚合到统一的 API 后面，提供：

- **统一 API 接口**：屏蔽上游差异，对外暴露 OpenAI 兼容格式
- **用户管理**：注册、登录、OAuth、WebAuthn/Passkeys
- **计费系统**：钱包充值、订阅套餐、按量/按次计费
- **渠道管理**：多渠道负载均衡、智能选择、故障隔离
- **管理后台**：React 前端，提供完整的运营管理功能

## 技术栈

| 层级 | 技术选型 |
|------|----------|
| **后端框架** | Go 1.25+, Gin Web Framework |
| **ORM** | GORM v2（支持 SQLite/MySQL/PostgreSQL） |
| **缓存** | Redis (go-redis) + 内存缓存 (samber/hot) |
| **前端** | React 18, Vite, Semi Design UI |
| **包管理** | Bun（前端优先） |
| **认证** | JWT, WebAuthn, OAuth (GitHub/Discord/OIDC) |

## 分层架构

```
┌─────────────────────────────────────────────────────────────┐
│                        Router 层                            │
│  router/api_router.go, router/relay_router.go, etc.        │
│  - HTTP 路由定义                                            │
│  - 中间件挂载                                               │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                     Middleware 层                           │
│  middleware/auth.go, middleware/distributor.go, etc.       │
│  - 认证鉴权                                                 │
│  - 渠道分发                                                 │
│  - 速率限制                                                 │
│  - 日志记录                                                 │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                     Controller 层                           │
│  controller/user.go, controller/channel.go, etc.           │
│  - 请求参数验证                                             │
│  - 调用 Service 层                                          │
│  - 响应格式化                                               │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                      Service 层                             │
│  service/billing_session.go, service/channel_select.go     │
│  - 业务逻辑编排                                             │
│  - 计费会话管理                                             │
│  - 渠道选择算法                                             │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                       Model 层                              │
│  model/user.go, model/channel.go, model/subscription.go    │
│  - 数据模型定义                                             │
│  - GORM 数据库访问                                          │
│  - 缓存封装                                                 │
└─────────────────────────────────────────────────────────────┘
```

## 核心模块职责

### 1. Relay 中继系统 (`relay/`)

中继系统是 API 网关的核心，负责：

- **请求转换**：将 OpenAI 格式请求转换为各提供商格式
- **响应转换**：将各提供商响应转换回 OpenAI 格式
- **流式处理**：SSE 流式响应的中继和格式化
- **计费集成**：预扣费、结算、退款的生命周期管理

```
relay/
├── channel/           # 提供商适配器
│   ├── adapter.go     # Adaptor/TaskAdaptor 接口定义
│   ├── openai/        # OpenAI 适配器
│   ├── claude/        # Claude 适配器
│   ├── gemini/        # Gemini 适配器
│   ├── aws/           # AWS Bedrock 适配器
│   └── ...            # 40+ 其他提供商
├── helper/            # 辅助函数
│   ├── price.go       # 价格计算
│   └── stream_scanner.go  # SSE 流处理
└── common/            # 中继公共结构
```

### 2. 计费系统 (`service/billing_session.go`)

统一的计费会话管理，支持：

- **预扣费**：请求前锁定额度
- **结算**：请求完成后按实际消耗扣费
- **退款**：请求失败时退还预扣额度
- **双资金源**：钱包和订阅自动回退

### 3. 渠道管理 (`service/channel_select.go`)

智能渠道选择，支持：

- **分组优先级**：按分组轮转选择
- **跨分组重试**：当前分组无可用渠道时跨分组
- **固定渠道**：令牌绑定特定渠道
- **渠道亲和性**：请求粘滞到同一渠道

### 4. 订阅系统 (`model/subscription.go`)

SaaS 订阅模型，支持：

- **订阅计划**：时长单位、额度、重置周期
- **用户订阅**：乐观锁防并发超扣
- **龙虾套餐**：模型白名单 + 固定渠道

### 5. 异步任务 (`service/task_polling.go`)

视频/音乐生成等异步任务：

- **任务轮询**：15秒周期检查状态
- **超时清理**：CAS 防止状态覆盖
- **差额结算**：轮询完成后计费调整

## 请求处理流程

```
客户端请求
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  1. Auth Middleware                                         │
│     - 验证 API Key / JWT                                    │
│     - 提取用户信息、令牌权限                                │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  2. Distributor Middleware                                  │
│     - 解析请求中的模型名                                    │
│     - 检查渠道亲和性缓存                                    │
│     - 选择合适的渠道                                        │
│     - 设置渠道上下文                                        │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  3. Relay Handler                                           │
│     - 创建 BillingSession                                   │
│     - 预扣费                                                │
│     - 调用 Adaptor 转换请求                                 │
│     - 发送到上游                                            │
│     - 处理响应（流式/非流式）                               │
│     - 结算计费                                              │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
客户端响应
```

## 关键设计决策

### 1. 适配器模式统一接口

所有 AI 提供商实现统一的 `Adaptor` 接口，新增提供商只需实现接口方法：

```go
type Adaptor interface {
    Init(info *RelayInfo)
    GetRequestURL(info *RelayInfo) (string, error)
    SetupRequestHeader(c *gin.Context, req *http.Header, info *RelayInfo) error
    ConvertOpenAIRequest(c *gin.Context, info *RelayInfo, request *dto.GeneralOpenAIRequest) (any, error)
    DoRequest(c *gin.Context, info *RelayInfo, body io.Reader) (*http.Response, error)
    DoResponse(c *gin.Context, resp *http.Response, info *RelayInfo) (usage *dto.Usage, err *dto.OpenAIErrorWithStatusCode)
    GetModelList() []string
    GetChannelName() string
}
```

### 2. 计费会话原子化

`BillingSession` 封装完整的计费生命周期，确保资金安全：

- 预扣费失败 → 请求直接拒绝
- 请求失败 → 自动退款
- 请求成功 → 按实际消耗结算

### 3. 混合缓存降级

`HybridCache` 支持 Redis 优先 + 内存降级：

- Redis 可用 → 使用 Redis
- Redis 不可用 → 降级到内存 LRU
- 保证高可用

### 4. 三数据库兼容

所有数据库代码必须同时兼容 SQLite、MySQL、PostgreSQL：

- 优先使用 GORM 抽象
- 避免数据库特定函数
- SQLite 特殊处理 `ALTER COLUMN`

## 相关文档

- [[统一认证与双通道身份校验]]
- [[多因子认证与统一安全验证体系]]
- [[多提供商渠道适配器模式]]
- [[统一计费会话生命周期管理]]
- [[SaaS订阅系统与额度管理]]
- [[渠道选择与智能负载均衡]]
- [[异步任务轮询与状态同步]]
- [[分销佣金与提现闭环实现]]
