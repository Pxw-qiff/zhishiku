---
title: Go 适配器模式实战 — AI API 网关多提供商统一接入
category: 架构设计
direction: 设计模式
tags:
  - 适配器模式
  - 接口设计
  - Go接口
  - API网关
related:
  - type: 互补方案
    doc: 项目经验/开源项目/mem0/mem0-provider工厂与多后端适配架构
    note: 本文总结 Go 语言里多提供商统一接入的通用适配器模式，对方展示 Python 记忆层如何用工厂模式装配 LLM、向量库、图库与重排器。
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - Go 适配器模式实战 — AI API 网关多提供商统一接入核心实现
---

# Go 适配器模式实战 — AI API 网关多提供商统一接入

> 来源项目：AI API 网关，通过适配器模式将 40+ 上游 AI 提供商（OpenAI、Claude、Gemini、AWS Bedrock等）统一到一套 OpenAI 兼容 API 后面。

## 问题场景

每个 AI 提供商都有自己的：
- API 端点格式
- 认证方式（Bearer Token / AK-SK 签名 / OAuth）
- 请求体结构
- 响应格式（普通 JSON / SSE 流 / 异步任务轮询）

如果在业务逻辑中对每个提供商写 `if-else`，代码会迅速膨胀到不可维护。

## 接口设计

### 同步适配器接口

```go
// channel.Adaptor — 所有同步 AI 提供商必须实现的接口
type Adaptor interface {
    Init(info *RelayInfo)
    GetRequestURL(info *RelayInfo) (string, error)
    SetupRequestHeader(c *gin.Context, req *http.Request, info *RelayInfo) error
    ConvertOpenAIRequest(c *gin.Context, info *RelayInfo, request *dto.GeneralOpenAIRequest) (any, error)
    DoRequest(c *gin.Context, info *RelayInfo, body io.Reader) (*http.Response, error)
    DoResponse(c *gin.Context, resp *http.Response, info *RelayInfo) (usage *dto.Usage, err *types.NewAPIError)
    GetModelList() []string
    GetChannelName() string
}
```

**设计要点**：
- 7个方法覆盖完整的请求生命周期：初始化 → 构建URL → 设置Header → 转换请求体 → 发送请求 → 处理响应
- `ConvertOpenAIRequest` 是核心 — 将统一的 OpenAI 格式转换为各提供商的私有格式
- `DoResponse` 同时处理流式和非流式响应，内部自行判断

### 异步任务适配器接口

```go
// channel.TaskAdaptor — 异步任务提供商（视频/图片/音乐生成）
type TaskAdaptor interface {
    ValidateRequestAndSetAction(c *gin.Context, info *RelayInfo) error
    EstimateBilling(c *gin.Context, info *RelayInfo) (map[string]float64, error)
    BuildRequestURL(info *RelayInfo) (string, error)
    BuildRequestHeader(info *RelayInfo) http.Header
    BuildRequestBody(c *gin.Context, info *RelayInfo) (io.Reader, error)
    DoRequest(c *gin.Context, info *RelayInfo, body io.Reader) (*http.Response, error)
    DoResponse(c *gin.Context, resp *http.Response, info *RelayInfo) (*TaskResult, error)
    FetchTask(baseUrl, key string, body io.Reader, proxy string) ([]byte, error)
    ParseTaskResult(respBody []byte) (*TaskStatus, error)
}
```

**设计要点**：
- 异步任务与同步对话分离为两套接口，避免接口膨胀
- `EstimateBilling` + `AdjustBillingOnComplete` 实现预扣费 → 结算的两阶段计费
- `FetchTask` + `ParseTaskResult` 支持任务状态轮询

### 工厂函数注册

```go
func GetAdaptor(apiType int) channel.Adaptor {
    switch apiType {
    case constant.APITypeOpenAI:
        return &openai.Adaptor{}
    case constant.APITypeAnthropic:
        return &claude.Adaptor{}
    case constant.APITypeGemini:
        return &gemini.Adaptor{}
    case constant.APITypeBaidu:
        return &baidu.Adaptor{}
    // ... 40+ 提供商
    }
    return nil
}
```

**设计要点**：
- 简单的 `switch` 工厂函数，新增提供商只需加一行
- OpenAI 兼容的提供商（OpenRouter、Xinference）可复用 `openai.Adaptor{}`

## 格式转换路径

```
客户端请求 (OpenAI 格式)
    │
    ▼
ConvertOpenAIRequest()  ──► 提供商私有格式
    │
    ▼
DoRequest() ──► 上游 API
    │
    ▼
DoResponse() ──► 转换回 OpenAI 格式 ──► 客户端
```

实际转换示例：

| 转换路径 | 处理文件 | 复杂度 |
|----------|----------|--------|
| OpenAI → Claude Messages | `claude_handler.go` | 高（system prompt 特殊处理、工具调用格式差异） |
| OpenAI → Gemini | `gemini_handler.go` | 高（多模态格式差异大） |
| OpenAI → 百度文心 | `baidu/adaptor.go` | 中 |
| OpenAI → OpenAI（兼容商） | 直接透传 | 低 |

## 扩展新提供商的标准步骤

1. 在 `relay/channel/{provider}/` 下创建 `adaptor.go`
2. 实现 `channel.Adaptor` 接口的所有方法
3. 在 `constant/` 中添加 `APIType` 常量
4. 在 `relay_adaptor.go` 中注册工厂映射
5. 如果支持 `StreamOptions`，添加到 `streamSupportedChannels`

## 模式总结

| 要素 | 说明 |
|------|------|
| **目标接口** | `channel.Adaptor` — 统一的请求处理接口 |
| **适配者** | 各 AI 提供商的私有 API |
| **适配器** | `relay/channel/{provider}/adaptor.go` |
| **客户端** | `relay/compatible_handler.go` — 只依赖接口，不关心具体提供商 |
| **优势** | 新增提供商不影响已有代码，业务逻辑与协议转换完全解耦 |

## 适用场景

- 多支付渠道聚合（微信/支付宝/Stripe/PayPal）
- 多云存储统一接口（S3/OSS/COS）
- 多消息推送渠道（短信/邮件/企微/钉钉）
- 任何需要对接多个同类第三方服务的系统
