---
title: AI API 网关整体架构设计
category: 架构设计
direction: 系统设计
tags:
  - API网关
  - 分层架构
  - Go
  - 微服务
related:
  - type: 同源模式
    doc: 项目经验/AI项目/MindAPI/MindAPI-项目全景与核心架构
    note: 本文侧重通用架构设计，对方侧重项目实战与具体实现
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 多提供商适配器模式
  - 统一API规范转换
  - 负载均衡与故障转移
  - 动态限流与熔断机制
---

# AI API 网关整体架构设计

> 来源项目：Go + React 构建的 AI API 网关，聚合 40+ 上游 AI 提供商，提供统一 API、用户管理、计费、速率限制和管理后台。

## 系统定位

将多种 AI 提供商（OpenAI、Claude、Gemini、AWS Bedrock 等）统一到一个 OpenAI 兼容的 API 背后，让客户端只需对接一个 API，无需关心底层使用哪家提供商。

```
客户端 ──► 统一 API（OpenAI 兼容）──► 网关 ──► 40+ 上游 AI 提供商
                                        │
                                 ┌──────┼──────┐
                                 │      │      │
                            用户管理  计费系统  速率限制
```

## 分层架构

```
Router（路由层）
  ├── api-router      → 管理后台 API（用户、令牌、渠道管理）
  ├── relay-router    → AI 请求中继路由（/v1/chat/completions 等）
  └── web-router      → React 前端静态资源
          │
Middleware（中间件层）
  ├── Auth            → 多级认证（Session / JWT / API Token）
  ├── Distribute      → 智能渠道分发（亲和性 → 固定渠道 → 随机选择）
  ├── QPSLimit        → QPS 限速（两阶段令牌桶）
  ├── TPMLimit        → TPM 限速（每分钟 Token 数限制）
  ├── ModelRateLimit  → 模型级速率限制
  └── CORS / Gzip     → 通用中间件
          │
Controller（控制器层）
  ├── relay_handler   → 中继请求处理入口
  ├── user / token    → 管理功能控制器
  └── task_handler    → 异步任务控制器
          │
Relay（中继核心层）
  ├── TextHelper      → 文本对话的完整处理流程
  ├── Adaptor         → 适配器模式（40+ 提供商格式转换）
  ├── StreamScanner   → SSE 流式响应处理
  └── TaskSubmit      → 异步任务提交与轮询
          │
Service（服务层）
  ├── billing         → 预扣费 → 结算
  ├── channel_select  → 渠道选择策略
  └── log_consume     → 消费日志记录
          │
Model（数据层）
  ├── GORM ORM        → 多数据库兼容（SQLite/MySQL/PostgreSQL）
  ├── Redis Cache     → Token 缓存、渠道缓存、限速计数
  └── Memory Cache    → 本地内存缓存（降级方案）
```

## 请求完整生命周期

一个 `/v1/chat/completions` 请求的完整流转：

```
1. 路由匹配
   relay-router → /v1/chat/completions

2. 中间件链
   Auth(TokenAuth) → QPSLimit → TPMLimit → Distribute → RelayHandler

3. 认证阶段（TokenAuth）
   解析 Bearer Token → 查询 Token 缓存 → 验证状态/额度/过期时间
   → 设置上下文：userId, tokenId, group, modelLimit

4. 限速阶段
   QPSLimit → 检查套餐/分组 QPS 限制
   TPMLimit → 检查每分钟 Token 消耗限制

5. 渠道分发（Distribute）
   解析模型名 → 检查 Token 模型权限
   → 亲和性优先（上次成功的渠道）
   → 固定渠道列表过滤
   → 分组优先级排序
   → 随机选择可用渠道（带权重/优先级）
   → 设置上下文：channelId, apiType, baseUrl, apiKey

6. 中继处理（TextHelper）
   模型映射（用户模型名 → 实际模型名）
   → 获取适配器（GetAdaptor）
   → 转换请求格式（ConvertOpenAIRequest）
   → 注入系统提示（如配置）
   → 发送上游请求（DoRequest）
   → 处理响应/流式转发（DoResponse）
   → 计费结算（postConsumeQuota）

7. 失败重试
   上游返回错误 → 自动重试其他渠道
   → 最多重试 N 次（可配置）
   → 重试排除已失败的渠道
```

## 关键设计决策

### 1. 中间件管道 vs 单体处理

选择 **Gin 中间件管道**，每个关注点独立为一个中间件，通过 `gin.Context` 传递数据。

**优势**：
- 认证、限速、分发、中继互不耦合
- 不同路由可组合不同中间件（管理 API 不需要限速/分发）
- 新增关注点只需插入新中间件

**代价**：
- 大量数据通过 Context KV 传递，类型不安全
- 需要 `constant/context.go` 统一管理 Key 名避免冲突

### 2. 缓存优先 + 降级策略

```
读取路径：Redis 缓存 → 内存缓存 → 数据库
写入路径：数据库 → 失效 Redis 缓存 → 定时同步

Redis 不可用时：
  - 自动降级到内存缓存
  - 限速降级到单实例模式
  - 渠道选择降级到无亲和性
```

### 3. 统一错误处理 + 状态码映射

上游返回的错误码不一致（Claude 用 400，OpenAI 用 429），通过 `status_code_mapping` 配置统一映射：

```go
// 支持按渠道自定义状态码映射
service.ResetStatusCode(apiErr, statusCodeMappingStr)
```

### 4. 多租户隔离

```
User → Token → Group → Channel
  │      │       │        │
 用户  API密钥  分组     渠道（上游提供商）
  └──── 一个用户多个 Token
         └──── 一个 Token 归属一个分组
                └──── 一个分组关联多个渠道
```

## 技术栈选型理由

| 选项 | 选择 | 理由 |
|------|------|------|
| Web 框架 | Gin | 高性能、中间件生态成熟、Go 社区主流 |
| ORM | GORM v2 | 多数据库兼容、AutoMigrate 简化部署 |
| 缓存 | go-redis | 限速、缓存、分布式状态共享 |
| 前端 | React + Semi Design | 企业级 UI 组件库、i18n 支持好 |
| 包管理 | Bun | 比 npm 快 25x，锁文件更紧凑 |
| JSON 库 | 自封装 common/json | 一处切换底层实现（未来可换 sonic） |
| 精度计算 | shopspring/decimal | 计费金额不能用浮点数 |

## 适用场景

- 多 AI 提供商聚合平台
- 企业内部 AI 网关/代理
- AI API 转售/分发平台
- 任何需要统一 API + 多后端的代理网关
