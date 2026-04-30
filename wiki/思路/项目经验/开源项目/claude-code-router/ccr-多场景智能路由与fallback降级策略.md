---
title: ccr 多场景智能路由与 Fallback 降级策略
category: 项目经验
direction: 开源项目
project: claude-code-router
tags:
  - 智能路由
  - token计数
  - 场景分发
  - fallback降级
  - LRU缓存
  - 自定义路由
scenes:
  - Claude Code 在不同任务类型（简单问答/深度推理/长上下文/Web搜索/后台Haiku）下自动选择最优模型
  - 任何需要根据请求特征动态选择后端服务的 API 网关场景
  - 主模型不可用时需要按场景逐个尝试备选模型的容错需求
pitfalls:
  - token计数与实际消耗偏差导致场景误判
  - session缓存过期后重复遍历项目目录
  - 自定义路由脚本异常导致路由失败回退默认
  - fallback链中所有模型都失败时无兜底响应
created: 2026-04-23
complexity: ⭐⭐⭐⭐
---

## 业务背景

Claude Code 在不同使用场景下对模型的需求差异很大：
- **简单问答**：用快模型（如 haiku）即可，成本低、延迟小
- **深度推理**：需要 thinking 能力，用支持 extended thinking 的模型
- **长上下文**：对话 token 数超过阈值时，需要大窗口模型
- **Web 搜索**：请求中包含 `web_search` 工具时，需要支持搜索的模型
- **后台任务**：Claude Code 内部的 haiku 调用用于轻量判断，可用更便宜的模型

手动切换模型不现实——用户不会在每次请求前判断场景。ccr 需要在请求到达时**自动识别场景并路由到对应模型**，同时主模型失败时**按场景降级到备选模型**。

## 业务规则与数据设计

### 场景类型定义

```typescript
type RouterScenarioType = 'default' | 'background' | 'think' | 'longContext' | 'webSearch';
```

### 路由配置结构（config.json 中的 `Router` 字段）

| 字段 | 业务含义 | 示例 |
|------|----------|------|
| `default` | 默认场景模型 | `openai,gpt-4o` |
| `background` | haiku 后台任务替代模型 | `deepseek,deepseek-chat` |
| `think` | 支持 extended thinking 的模型 | `anthropic,claude-sonnet-4-20250514` |
| `longContext` | 长上下文模型 | `google,gemini-2.5-pro` |
| `webSearch` | 支持 web search 的模型 | `openrouter,perplexity-sonar` |
| `longContextThreshold` | 触发长上下文的 token 阈值 | `60000`（默认） |

### Fallback 配置结构

```json
{
  "fallback": {
    "default": ["openai,gpt-4o-mini", "deepseek,deepseek-chat"],
    "think": ["anthropic,claude-sonnet-4-20250514"],
    "longContext": ["google,gemini-2.5-pro"]
  }
}
```

### Session→Project 映射缓存

```typescript
// LRU 缓存，max 1000 条
const sessionProjectCache = new LRUCache<string, string>({ max: 1000 });
// 空字符串 = 已搜索但未找到，null 值不缓存
```

### Session Usage 缓存

```typescript
// 按 sessionId 缓存最近一次请求的 usage
sessionUsageCache.put(sessionId, { input_tokens, output_tokens });
```

## 完整实现流程

### 路由决策链路（`router()` → `getUseModel()`）

```
router(req, res, context)
  │
  ├─ 1. 从 metadata.user_id 提取 sessionId
  │     "xxx_session_yyy" → sessionId = "yyy"
  │
  ├─ 2. 可选：重写 system prompt
  │     REWRITE_SYSTEM_PROMPT 配置时，替换 system[1].text 中 <env> 之前的内容
  │
  ├─ 3. 计算 token 数
  │     ├─ 优先使用 TokenizerService（按 provider+model 选择 tokenizer）
  │     └─ 降级使用 tiktoken cl100k_base
  │
  ├─ 4. 尝试自定义路由
  │     CUSTOM_ROUTER_PATH → require() 加载 → 调用 customRouter(req, config, {event})
  │     返回 model 字符串则使用，否则继续内置路由
  │
  └─ 5. 内置路由 getUseModel()
        │
        ├─ 5a. 逗号格式直通
        │     body.model 包含 "," → 解析为 provider,model
        │     在 providers 中查找匹配 → 命中则直接返回
        │
        ├─ 5b. 长上下文判断
        │     条件1: tokenCount > longContextThreshold (默认60000)
        │     条件2: lastUsage.input_tokens > 阈值 AND tokenCount > 20000
        │     任一满足 + Router.longContext 存在 → 返回 longContext 模型
        │
        ├─ 5c. SubAgent 模型注入
        │     system[1].text 以 "<CCR-SUBAGENT-MODEL>" 开头
        │     → 正则提取模型名，从 system prompt 中移除标记
        │     → 返回指定模型（Claude Code 的 sub-agent 机制）
        │
        ├─ 5d. Haiku 后台任务
        │     body.model 包含 "claude" + "haiku" + Router.background 存在
        │     → 返回 background 模型
        │
        ├─ 5e. Web 搜索场景
        │     tools 中存在 type 以 "web_search" 开头的工具
        │     + Router.webSearch 存在 → 返回 webSearch 模型
        │     ⚠️ 优先级高于 think
        │
        ├─ 5f. Thinking 场景
        │     body.thinking 存在 + Router.think 存在
        │     → 返回 think 模型
        │
        └─ 5g. 默认
              → 返回 Router.default
```

**场景优先级**：逗号直通 > 长上下文 > SubAgent > Haiku后台 > Web搜索 > Thinking > 默认

### 项目级配置覆盖

```
getProjectSpecificRouter(req, configService)
  ├─ sessionId 存在 → searchProjectBySession(sessionId)
  │   ├─ 找到项目 → 读取 {project}/{sessionId}.json 的 Router 字段
  │   └─ 未找到 session 配置 → 读取 {project}/config.json 的 Router 字段
  └─ 未找到 → 返回 undefined（使用全局 Router）
```

**覆盖层级**：session 配置 > 项目配置 > 全局配置

### Fallback 降级链路

```
handleFallback(req, reply, fastify, transformer, error)
  │
  ├─ 获取 scenarioType（default/background/think/longContext/webSearch）
  ├─ 查找 fallback[scenarioType] 列表
  │
  └─ 逐个尝试 fallbackList 中的模型
       ├─ 解析 "providerName,modelName"
       ├─ 获取 provider 实例（不存在则跳过）
       ├─ 完整执行 processRequestTransformers → sendRequestToProvider → processResponseTransformers
       ├─ 成功 → 返回响应
       └─ 失败 → continue 到下一个 fallback 模型
```

## 关键代码实现

### Token 计数（`router.ts`）

```typescript
// 优先使用 TokenizerService（支持按 provider/model 选择 tokenizer）
if (context.tokenizerService) {
  const tokenizerConfig = context.tokenizerService?.getTokenizerConfigForModel(
    providerName, modelName
  );
  const result = await context.tokenizerService.countTokens(
    { messages, system, tools }, tokenizerConfig
  );
  tokenCount = result.tokenCount;
} else {
  // 降级：tiktoken cl100k_base
  tokenCount = calculateTokenCount(messages, system, tools);
}
```

### 长上下文判断的双条件设计

```typescript
const longContextThreshold = Router?.longContextThreshold || 60000;
// 条件1：本次 token 直接超阈值
const tokenCountThreshold = tokenCount > longContextThreshold;
// 条件2：上次已超阈值 + 本次也超过 20000（避免短对话误触发）
const lastUsageThreshold =
  lastUsage?.input_tokens > longContextThreshold && tokenCount > 20000;

if ((lastUsageThreshold || tokenCountThreshold) && Router?.longContext) {
  return { model: Router.longContext, scenarioType: 'longContext' };
}
```

### 自定义路由扩展点

```typescript
const customRouterPath = configService.get("CUSTOM_ROUTER_PATH");
if (customRouterPath) {
  try {
    const customRouter = require(customRouterPath);
    req.tokenCount = tokenCount; // 传递 token 计数给自定义路由
    model = await customRouter(req, configService.getAll(), { event });
  } catch (e: any) {
    req.log.error(`failed to load custom router: ${e.message}`);
  }
}
// 自定义路由返回 null/undefined → 继续内置路由
```

### Session→Project 并发查找

```typescript
const checkPromises = folderNames.map(async (folderName) => {
  const sessionFilePath = join(CLAUDE_PROJECTS_DIR, folderName, `${sessionId}.jsonl`);
  try {
    const fileStat = await stat(sessionFilePath);
    return fileStat.isFile() ? folderName : null;
  } catch { return null; }
});
const results = await Promise.all(checkPromises);
// 返回第一个匹配
```

## 遇到的问题与解决过程

### Token 计数偏差导致场景误判

**问题**：tiktoken 的 `cl100k_base` 编码对非 OpenAI 模型（如 Gemini、DeepSeek）的 token 计数有偏差，可能导致长上下文场景误触发或未触发。

**解决**：引入 `TokenizerService`，支持三种 tokenizer 后端：
- `tiktoken`：OpenAI 系模型（默认）
- `huggingface`：开源模型的本地 tokenizer
- `api`：闭源模型的 API 计数端点

按 `provider.tokenizer` 配置选择，未配置则降级到 tiktoken。

### Session 缓存未命中时的全量遍历

**问题**：`~/.claude/projects/` 下可能有数十个项目目录，每次未命中都遍历所有目录的文件系统。

**解决**：LRU 缓存 + 并发检查 + 空结果缓存。空字符串表示"已搜索但未找到"，避免同一 session 重复遍历。max 1000 条限制内存占用。

### 自定义路由脚本异常

**问题**：用户提供的 `CUSTOM_ROUTER_PATH` 脚本可能抛异常，导致整个路由失败。

**解决**：try-catch 包裹，异常时 `req.log.error` 记录，`model` 保持 `undefined`，后续走内置路由 `getUseModel()` 作为兜底。

## 可复用经验

1. **场景优先级设计**：逗号直通 > 长上下文 > SubAgent > Haiku > Web搜索 > Thinking > 默认——优先级从高到低，高优先级场景一旦命中就不检查低优先级
2. **双条件长上下文判断**：`本次超阈值 OR (上次超阈值 AND 本次>20000)`，避免短对话误触发，同时覆盖渐进式长对话场景
3. **三级配置覆盖**：session → project → global，越细粒度优先级越高
4. **Fallback 按场景分组**：不同场景的降级链独立配置，避免 think 场景降级到不支持 thinking 的模型
5. **自定义路由扩展点**：`require()` 动态加载 + 传递 tokenCount + 异常兜底，用户可完全接管路由逻辑
6. **LRU 缓存 + 空结果缓存**：对"已搜索但不存在"的结果也缓存，用空字符串区分"未搜索"和"搜索后不存在"

## 适用场景

- API 网关需要根据请求特征（token 数、工具类型、模型名）动态路由到不同后端
- 需要按场景配置独立的降级链路
- 需要支持用户自定义路由逻辑的扩展点设计
- 需要缓存查找结果避免重复计算的场景
