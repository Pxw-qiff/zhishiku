---
title: ccr Transformer 双向转换管道与多提供商适配
category: 项目经验
direction: 开源项目
project: claude-code-router
tags:
  - Transformer管道
  - 适配器模式
  - 协议转换
  - 流式SSE
  - 链式编排
  - Anthropic
  - OpenAI
  - Gemini
scenes:
  - Claude Code 发送 Anthropic Messages API 格式请求，但目标提供商是 OpenAI/Gemini/DeepSeek 等非 Anthropic 后端
  - 任何需要在不同 API 协议间双向转换的代理网关
  - 需要在请求/响应管道中插入多个中间处理步骤（如强制推理、工具增强、token 限制）的场景
pitfalls:
  - bypass模式误判导致跳过必要转换
  - 响应Transformer反序执行遗漏
  - 流式SSE解析时content_block边界处理不当
  - OpenAI Responses API与Chat API格式差异导致转换失败
created: 2026-04-23
complexity: ⭐⭐⭐⭐⭐
---

## 业务背景

Claude Code 只能发出 Anthropic Messages API 格式的请求（`/v1/messages`），但 ccr 需要将这些请求路由到各种 LLM 提供商：
- **OpenAI**：Chat Completions API（`/v1/chat/completions`）和 Responses API（`/v1/responses`）
- **Gemini**：Google AI 的 `generateContent` API
- **DeepSeek**：OpenAI 兼容但有 reasoning 特殊处理
- **OpenRouter**：OpenAI 兼容但有自定义 header 和模型名映射
- **Vercel**：OpenAI 兼容但有特殊的 stream_options 和模型路由
- **Vertex AI**：Google Cloud 端点，认证方式不同

这些提供商在**请求格式、响应格式、流式协议、认证方式**上都有差异。ccr 需要一种可扩展的管道机制，在请求发出前转换为提供商格式，在响应返回后还原为 Anthropic 格式——这就是 Transformer 管道。

## 业务规则与数据设计

### Transformer 接口设计

```typescript
interface Transformer {
  // 出站：Anthropic 格式 → 统一格式（由 endpoint transformer 调用）
  transformRequestOut?: (request: any, context?: TransformerContext) => Promise<UnifiedChatRequest>;
  
  // 入站：统一格式 → 提供商格式（由 provider transformer 调用）
  transformRequestIn?: (request: UnifiedChatRequest, provider: LLMProvider, context: TransformerContext) => Promise<any>;
  
  // 出站：提供商格式 → 统一格式（由 provider transformer 调用，反序执行）
  transformResponseOut?: (response: Response, context?: TransformerContext) => Promise<Response>;
  
  // 入站：统一格式 → Anthropic 格式（由 endpoint transformer 调用）
  transformResponseIn?: (response: Response, context?: TransformerContext) => Promise<Response>;
  
  endPoint?: string;    // 绑定的路由端点
  name?: string;        // transformer 名称
  auth?: (request: any, provider: LLMProvider) => Promise<any>;  // bypass 模式下的认证
}
```

### 四阶段管道

| 阶段 | 方法 | 方向 | 执行者 | 说明 |
|------|------|------|--------|------|
| 1 | `transformRequestOut` | Anthropic → Unified | Endpoint Transformer | 将 Anthropic 原始请求转为统一中间格式 |
| 2 | `transformRequestIn` | Unified → Provider | Provider/Model Transformer | 将统一格式转为目标提供商格式 |
| 3 | `transformResponseOut` | Provider → Unified | Provider/Model Transformer（反序） | 将提供商响应转为统一格式 |
| 4 | `transformResponseIn` | Unified → Anthropic | Endpoint Transformer | 将统一格式还原为 Anthropic 响应 |

### Provider Transformer 配置

```json
{
  "Providers": [{
    "name": "openai",
    "transformer": {
      "use": ["OpenAITransformer"],           // provider 级，所有模型共用
      "gpt-4o": { "use": ["ForceReasoningTransformer", ["MaxTokenTransformer", { "maxTokens": 16384 }]] },
      "o3-mini": { "use": ["ReasoningTransformer"] }
    }
  }]
}
```

- `use`：provider 级 transformer 链，所有模型共用
- `{modelName}.use`：模型级 transformer 链，仅特定模型使用
- 数组格式 `["TransformerName", {options}]`：传入构造参数

### Bypass 直通模式

当 provider 只使用一个 transformer 且与当前 endpoint transformer 相同时，跳过所有转换步骤，直接透传请求。此时仅调用 `transformer.auth()` 处理认证差异。

```typescript
function shouldBypassTransformers(provider, transformer, body): boolean {
  return (
    provider.transformer?.use?.length === 1 &&
    provider.transformer.use[0].name === transformer.name &&
    (!provider.transformer?.[body.model]?.use.length ||
      (provider.transformer?.[body.model]?.use.length === 1 &&
        provider.transformer?.[body.model]?.use[0].name === transformer.name))
  );
}
```

### 20+ 内置 Transformer 清单

| Transformer | 类型 | 功能 |
|-------------|------|------|
| `AnthropicTransformer` | Endpoint | Anthropic Messages API ↔ Unified，处理 system/tool_use/tool_result/image 转换 |
| `OpenAIResponsesTransformer` | Endpoint | OpenAI Responses API ↔ Unified，处理 input/output 结构差异 |
| `OpenAITransformer` | Middleware | OpenAI Chat Completions 的薄包装，委托给 AnthropicTransformer |
| `GeminiTransformer` | Middleware | Gemini `generateContent` 格式适配 |
| `VertexGeminiTransformer` | Middleware | Vertex AI Gemini 端点适配（Google Cloud 认证） |
| `VertexClaudeTransformer` | Middleware | Vertex AI Claude 端点适配 |
| `DeepseekTransformer` | Middleware | DeepSeek reasoning 特殊处理 |
| `OpenrouterTransformer` | Middleware | OpenRouter 自定义 header 和模型映射 |
| `GroqTransformer` | Middleware | Groq 特定参数处理 |
| `CerebrasTransformer` | Middleware | Cerebras 适配 |
| `VercelTransformer` | Middleware | Vercel AI Gateway 适配 |
| `TooluseTransformer` | Middleware | 工具调用格式转换 |
| `EnhanceToolTransformer` | Middleware | 工具增强（注入额外工具定义） |
| `ReasoningTransformer` | Middleware | reasoning 参数适配（OpenAI effort ↔ Anthropic budget） |
| `ForceReasoningTransformer` | Middleware | 强制开启 reasoning |
| `MaxTokenTransformer` | Middleware | 设置 max_tokens 上限 |
| `MaxCompletionTokens` | Middleware | OpenAI max_completion_tokens 参数转换 |
| `SamplingTransformer` | Middleware | 采样参数调整 |
| `StreamOptionsTransformer` | Middleware | 流式选项设置 |
| `CustomParamsTransformer` | Middleware | 自定义参数注入 |
| `CleancacheTransformer` | Middleware | 清除 cache_control 标记 |

## 完整实现流程

### 请求转换管道

```
processRequestTransformers(body, provider, transformer, headers, context)
  │
  ├─ 1. 判断 bypass
  │     provider 只有一个 transformer 且匹配 → bypass = true
  │     bypass 时删除 content-length header，保留原始 headers
  │
  ├─ 2. Endpoint Transformer: transformRequestOut
  │     AnthropicTransformer.transformRequestOut(request)
  │     ├─ system → role: "system" message
  │     ├─ tool_result → role: "tool" message + tool_call_id
  │     ├─ image source (base64/url) → image_url 格式
  │     └─ tool_use → tool_calls 数组
  │
  ├─ 3. Provider Transformer 链: transformRequestIn（顺序执行）
  │     for (const t of provider.transformer.use) {
  │       requestBody = await t.transformRequestIn(requestBody, provider, context);
  │     }
  │     例：OpenAITransformer → 将 Unified 格式转为 OpenAI Chat Completions 格式
  │
  └─ 4. Model Transformer 链: transformRequestIn（顺序执行）
        for (const t of provider.transformer[model].use) {
          requestBody = await t.transformRequestIn(requestBody, provider, context);
        }
        例：ForceReasoningTransformer → 注入 reasoning 参数
```

### 响应转换管道

```
processResponseTransformers(requestBody, response, provider, transformer, bypass, context)
  │
  ├─ 1. Provider Transformer 链: transformResponseOut（反序执行）
  │     for (const t of [...provider.transformer.use].reverse()) {
  │       finalResponse = await t.transformResponseOut(finalResponse, context);
  │     }
  │
  ├─ 2. Model Transformer 链: transformResponseOut（反序执行）
  │     for (const t of [...provider.transformer[model].use].reverse()) {
  │       finalResponse = await t.transformResponseOut(finalResponse, context);
  │     }
  │
  └─ 3. Endpoint Transformer: transformResponseIn
        AnthropicTransformer.transformResponseIn(response)
        ├─ OpenAI Chat 格式 → Anthropic Messages 格式
        ├─ 流式：逐 SSE event 转换
        │   content_block_start / content_block_delta / content_block_stop
        │   → 重建 Anthropic 流式事件结构
        └─ 非流式：整体 JSON 转换
```

### Anthropic ↔ OpenAI 核心格式映射

**请求方向（Anthropic → OpenAI）**：

| Anthropic | OpenAI |
|-----------|--------|
| `system` (string/array) | `messages[0].role = "system"` |
| `tool_use` content block | `tool_calls[].function` |
| `tool_result` content block | `role: "tool"` + `tool_call_id` |
| `image` source (base64) | `image_url.url` (data URI) |
| `thinking` | `reasoning.effort` (low/medium/high) |
| `cache_control` | 删除（OpenAI 不支持） |

**响应方向（OpenAI → Anthropic）**：

| OpenAI | Anthropic |
|--------|-----------|
| `choices[0].message.content` | `content[0].text` |
| `choices[0].message.tool_calls` | `content[].tool_use` |
| `finish_reason: "tool_calls"` | `stop_reason: "tool_use"` |
| `usage.prompt_tokens` | `usage.input_tokens` |
| `usage.completion_tokens` | `usage.output_tokens` |

### 流式 SSE 处理

```
OpenAI 流式 chunk:
  data: {"choices":[{"delta":{"content":"Hello"}}]}

↓ 转换为 Anthropic 流式 event:

  event: content_block_delta
  data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hello"}}
```

ccr 使用自定义的 `SSEParserTransform` 和 `SSESerializerTransform` 流转换器，在 ReadableStream 管道中逐事件解析和重写。

## 关键代码实现

### Provider Transformer 链实例化（`ProviderService`）

```typescript
// 从配置解析 transformer 链
if (Array.isArray(providerConfig.transformer.use)) {
  transformer.use = providerConfig.transformer.use.map((t) => {
    // 数组格式 ["TransformerName", {options}]
    if (Array.isArray(t) && typeof t[0] === 'string') {
      const Constructor = this.transformerService.getTransformer(t[0]);
      return new (Constructor as TransformerConstructor)(t[1]);
    }
    // 字符串格式 "TransformerName"
    if (typeof t === 'string') {
      const instance = this.transformerService.getTransformer(t);
      return typeof instance === 'function' ? new instance() : instance;
    }
  }).filter(t => typeof t !== 'undefined');
}
```

### Bypass 模式认证处理

```typescript
// bypass 时只调用 auth 方法处理认证差异
if (bypass && typeof transformer.auth === "function") {
  const auth = await transformer.auth(requestBody, provider);
  if (auth.body) {
    requestBody = auth.body;
    // 合并认证 headers（如 x-api-key vs Authorization: Bearer）
    let headers = { ...config.headers, ...auth.config?.headers };
    delete headers.host;
    config = { ...config, ...auth.config, headers };
  }
}
```

### AnthropicTransformer 请求转换核心

```typescript
// tool_result → tool message
const toolParts = msg.content.filter(c => c.type === "tool_result" && c.tool_use_id);
toolParts.forEach(tool => {
  messages.push({
    role: "tool",
    content: typeof tool.content === "string" ? tool.content : JSON.stringify(tool.content),
    tool_call_id: tool.tool_use_id,
  });
});

// tool_use → tool_calls
const toolUseParts = msg.content.filter(c => c.type === "tool_use");
if (toolUseParts.length) {
  messages.push({
    role: "assistant",
    content: null,
    tool_calls: toolUseParts.map(t => ({
      id: t.id,
      type: "function",
      function: { name: t.name, arguments: JSON.stringify(t.input) }
    }))
  });
}
```

## 遇到的问题与解决过程

### OpenAI Responses API 与 Chat API 格式差异

**问题**：OpenAI 有两套 API——Chat Completions（`/v1/chat/completions`）和 Responses（`/v1/responses`），两者请求/响应结构完全不同。Responses API 使用 `input/output` 而非 `messages/choices`，流式事件格式也不同。

**解决**：创建独立的 `OpenAIResponsesTransformer`，绑定到 `/v1/responses` 端点。`OpenAITransformer` 作为薄包装委托给 `AnthropicTransformer`（因为 OpenAI Chat API 与 Anthropic 格式差异较小），而 Responses API 需要完全独立的转换逻辑。

### 流式 SSE 中的 content_block 边界

**问题**：Anthropic 流式使用 `content_block_start/delta/stop` 三段式，而 OpenAI 使用 `choices[0].delta` 连续流。转换时需要正确重建 Anthropic 的三段结构，包括 `index`、`content_block.id`、`content_block.name` 等字段。

**解决**：在 `AnthropicTransformer.transformResponseIn` 中，对 OpenAI 流式 chunk 逐个处理：
- 第一个 chunk → 生成 `content_block_start` + `message_start`
- 后续 content delta → 生成 `content_block_delta`
- tool_calls 出现时 → 生成对应的 `content_block_start`（type: tool_use）
- `finish_reason` 出现 → 生成 `content_block_stop` + `message_delta`

### Bypass 模式误判

**问题**：当 provider 配置了多个 transformer 但 model 级只有一个时，bypass 判断逻辑可能错误地跳过必要的转换。

**解决**：bypass 条件要求 provider 级和 model 级都只使用同一个 transformer（且与 endpoint transformer 匹配），任一条件不满足都不 bypass。

## 可复用经验

1. **四阶段管道设计**：`transformRequestOut → transformRequestIn → transformResponseOut → transformResponseIn`，出站/入站各两阶段，endpoint 处理协议差异，provider/model 处理提供商差异
2. **响应管道反序执行**：请求管道顺序执行（先通用后特定），响应管道反序执行（先特定后通用），保证转换的对称性
3. **Bypass 直通优化**：当 provider 只使用一个与 endpoint 相同的 transformer 时，跳过所有转换直接透传，仅处理认证差异——避免不必要的序列化/反序列化
4. **Endpoint Transformer 绑定路由**：每个 endpoint transformer 通过 `endPoint` 字段绑定到特定路由（如 `/v1/messages`、`/v1/responses`），Fastify 自动注册对应 POST 路由
5. **Transformer 可配置实例化**：支持字符串名（无参）和数组格式（带参），`["ForceReasoningTransformer", { "effort": "high" }]`，灵活组合
6. **自定义 Transformer 扩展**：通过 `transformers` 配置项加载外部模块，`require()` 动态实例化，无需修改核心代码

## 适用场景

- API 网关需要在不同协议格式间双向转换
- 需要在请求/响应管道中插入多个中间处理步骤（限流、参数注入、格式适配）
- 多提供商统一接入层的设计参考
- 流式 SSE 协议转换的实现参考
