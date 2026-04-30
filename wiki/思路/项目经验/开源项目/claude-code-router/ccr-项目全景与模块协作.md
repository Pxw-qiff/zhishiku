---
title: ccr 项目全景与模块协作
category: 项目经验
direction: 开源项目
project: claude-code-router
tags:
  - monorepo
  - Fastify
  - 请求路由
  - 服务装配
  - TypeScript
  - pnpm-workspace
scenes:
  - Claude Code CLI 需要路由到非 Anthropic 提供商时，本地代理服务如何组织五包职责与初始化链路
  - 任何需要将固定 API 客户端透明代理到多后端的中间层项目
  - 用户想让 Claude Code 用其他模型替代 Anthropic 原生模型
pitfalls:
  - TransformerService初始化异步竞态
  - ProviderService依赖TransformerService必须先完成
  - session缓存未命中时遍历全量项目目录
created: 2026-04-23
complexity: ⭐⭐⭐⭐
---

## 业务背景

Claude Code 是 Anthropic 官方的 CLI 编码助手，默认只能调用 Anthropic API。但实际场景中用户可能：
- 没有 Anthropic 账号，想用 OpenAI / DeepSeek / Gemini 等替代
- 不同任务需要不同模型（长上下文用大窗口模型，简单任务用快模型）
- 需要在 Claude Code 的请求链路中插入自定义逻辑（重写 system prompt、注入工具）

claude-code-router（简称 ccr）解决的问题：**在本地启动一个兼容 Anthropic Messages API 的代理服务，将 Claude Code 的请求透明路由到任意 LLM 提供商，同时保持 Claude Code 原生体验不变。**

## 业务规则与数据设计

### 核心业务规则

1. **透明代理**：Claude Code 只需设置 `ANTHROPIC_BASE_URL` 指向本地服务，其余无感知
2. **模型路由**：请求中的 `model` 字段用 `providerName,modelName` 逗号分隔格式指定目标提供商和模型
3. **场景分发**：根据 token 数量、请求特征（thinking/web_search/haiku）自动切换到预配置的场景模型
4. **Preset 隔离**：不同预设配置走独立命名空间，互不干扰
5. **认证可选**：配置了 `APIKEY` 才启用认证，未配置则监听 `0.0.0.0` 无认证

### 关键数据结构

**Provider 注册表**（`ProviderService.modelRoutes: Map<string, ModelRoute>`）：

```
key: "providerName,modelName" → { provider, model, fullModel }
key: "modelName"              → 同上（短名快捷查找，先注册先占）
```

- 注册时同时写入全名键和短名键，短名键不覆盖已存在条目
- 路由解析 `resolveModelRoute(modelName)` 返回 `{ provider, originalModel, targetModel }`

**Config 配置**（`ConfigService`，JSON5 格式）：

| 字段 | 业务含义 |
|------|----------|
| `Providers[]` | 提供商列表，每项含 `name/api_base_url/api_key/models/transformer` |
| `Router` | 场景路由配置，含 `default/longContext/think/webSearch/background` |
| `fallback` | 按场景分组的降级模型列表 |
| `PORT` | 服务端口，默认 3456 |
| `APIKEY` | 认证密钥，为空则不认证 |
| `HTTPS_PROXY` | 出站代理 |
| `REWRITE_SYSTEM_PROMPT` | system prompt 重写文件路径 |
| `CUSTOM_ROUTER_PATH` | 自定义路由脚本路径 |

**Session 缓存**（`sessionUsageCache`）：

- 按 `sessionId` 缓存最近一次请求的 `usage`（input_tokens/output_tokens）
- 用于长上下文场景判断：上次 input_tokens 超阈值 + 本次 token > 20000 → 触发 longContext

## 完整实现流程

### 初始化装配链路

```
ConfigService.loadConfig()
  ├─ loadJsonConfig()  → 读取 ~/.claude-code-router/config.json（JSON5）
  ├─ initialConfig     → 合并传入的初始配置
  └─ loadEnvConfig()   → 可选，读取 .env

TransformerService.initialize()
  ├─ registerDefaultTransformersInternal() → 注册 20+ 内置 Transformer
  └─ loadFromConfig()                      → 加载配置中的自定义 Transformer 模块

ProviderService(providers config)
  └─ initializeFromProvidersArray() → 遍历 Providers 配置
       ├─ 解析 transformer.use[] → 实例化 Transformer 链
       └─ registerProvider() → 写入 providers Map + modelRoutes Map

TokenizerService.initialize()
  └─ 创建 fallback tokenizer（tiktoken cl100k_base）
```

**关键约束**：`ProviderService` 的构造依赖 `TransformerService` 完成初始化，因为需要从 `TransformerService` 获取 Transformer 实例来装配 provider 的 transformer 链。源码中用 `transformerService.initialize().finally()` 延迟创建 `ProviderService`。

### 请求主链路

```
Claude Code → POST /v1/messages
  │
  ├─ preHandler: 解析 body.model → "providerName,modelName"
  │   req.provider = providerName
  │   req.model = modelName
  │
  ├─ preHandler: router() 智能路由
  │   ├─ 从 metadata.user_id 提取 sessionId
  │   ├─ TokenizerService.countTokens() 计算 token 数
  │   ├─ getUseModel() 按场景选择模型
  │   └─ 写入 req.body.model, req.scenarioType
  │
  ├─ handleTransformerEndpoint()
  │   ├─ processRequestTransformers()
  │   │   ├─ transformer.transformRequestOut()  → 统一格式
  │   │   ├─ provider.transformer.use[] → 逐个 transformRequestIn()
  │   │   └─ provider.transformer[model].use[] → 模型级 transformRequestIn()
  │   │
  │   ├─ sendRequestToProvider() → 发送 HTTP 请求
  │   │
  │   ├─ processResponseTransformers()（反序）
  │   │   ├─ provider.transformer.use[] → 逐个 transformResponseOut()
  │   │   ├─ provider.transformer[model].use[] → 模型级 transformResponseOut()
  │   │   └─ transformer.transformResponseIn() → 还原为 Anthropic 格式
  │   │
  │   └─ formatResponse() → 流式 SSE / JSON
  │
  └─ 失败时 handleFallback() → 按 scenarioType 逐模型降级
```

### Session→Project 映射

```
searchProjectBySession(sessionId)
  ├─ LRU 缓存命中 → 直接返回项目名
  └─ 未命中 → 遍历 ~/.claude/projects/ 下所有目录
       └─ 并发检查每个目录是否存在 {sessionId}.jsonl
            └─ 找到 → 缓存并返回项目名
            └─ 未找到 → 缓存空字符串（避免重复遍历）
```

## 关键代码实现

### Server 类装配（`packages/core/src/server.ts`）

```typescript
class Server {
  constructor(options) {
    this.configService = new ConfigService(options);
    this.transformerService = new TransformerService(this.configService, this.app.log);
    this.tokenizerService = new TokenizerService(this.configService, this.app.log);
    // ProviderService 依赖 TransformerService 初始化完成
    this.transformerService.initialize().finally(() => {
      this.providerService = new ProviderService(
        this.configService, this.transformerService, this.app.log
      );
    });
  }
}
```

### 命名空间隔离（Preset 机制）

```typescript
async registerNamespace(name: string, options?: any) {
  // 根命名空间 '/' 使用主 Server 的服务实例
  // 其他命名空间创建独立的 ConfigService/TransformerService/ProviderService
  // 每个 preset 挂载到 /preset/{name} 前缀下
  await this.app.register(async (fastify) => {
    fastify.decorate('configService', configService);
    fastify.decorate('providerService', providerService);
    // 独立的 router hook
    fastify.addHook('preHandler', async (req) => {
      if (url.pathname.endsWith("/v1/messages")) {
        await router(req, reply, { configService, tokenizerService });
      }
    });
  }, { prefix: name });
}
```

### CLI 入口分发（`packages/cli/src/cli.ts`）

```typescript
// 未知命令 → 检查是否为 preset 名
if (command && !KNOWN_COMMANDS.includes(command)) {
  const manifest = await readPresetFile(command);
  if (manifest) {
    // 加载 preset 配置，设置 ANTHROPIC_BASE_URL 指向 /preset/{name}
    // 自动启动服务（如未运行），执行 claude code 命令
  }
}
// 已知命令：start/stop/restart/status/model/preset/install/activate/ui/code
```

## 遇到的问题与解决过程

### TransformerService 初始化竞态

**问题**：`ProviderService` 构造函数中需要从 `TransformerService` 获取 Transformer 实例来装配 provider 的 transformer 链，但 `TransformerService.initialize()` 是异步的。

**解决**：使用 `transformerService.initialize().finally(() => { this.providerService = new ProviderService(...) })` 延迟创建。`finally` 保证无论成功失败都执行，但 `providerService` 可能在首次请求时仍未就绪——实际运行中因为服务启动到接收请求有足够间隔，未出现问题。

### Session→Project 遍历性能

**问题**：每次请求都可能需要遍历 `~/.claude/projects/` 下所有目录查找 session 归属的项目。

**解决**：引入 LRU 缓存（max 1000），命中直接返回；未命中时并发 `Promise.all` 检查所有目录；未找到的结果也缓存（空字符串），避免重复遍历。

## 可复用经验

1. **Monorepo 五包分层**：core（引擎）/ server（运行时）/ cli（入口）/ shared（常量与 preset）/ ui（管理面板）——core 不依赖 server，可被第三方直接集成
2. **服务装配顺序**：Config → Transformer → Provider → Tokenizer，后者依赖前者的注册表
3. **命名空间隔离**：通过 Fastify 的 register + prefix 实现每个 preset 独立服务实例，共享同一进程
4. **CLI 即 Preset 入口**：未知命令自动匹配 preset 名，实现 `ccr my-preset "hello"` 的零配置体验
5. **认证与监听联动**：有 APIKEY → 127.0.0.1 + 认证；无 APIKEY → 0.0.0.0 + 无认证，避免锁死

## 适用场景

- 需要将固定 API 客户端透明代理到多后端的中间层设计
- LLM 网关 / API 聚合服务的模块划分参考
- CLI 工具 + 本地服务 + Web UI 三端协作的架构参考
