---
title: AI模型动态配置系统（数据库优先级+缓存+指数退避重试）
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - AI模型配置
  - 动态配置
  - 指数退避重试
  - SystemConfig
  - 优先级链
  - 配置缓存
scenes:
  - PPT-AI-Bot运营时要快速切换GPT-4o到其他模型，不能停服重启
  - 任何AI产品需要在不改代码的情况下调整模型/APIKey/BaseURL
  - 产品经理说：AI接口偶尔超时，能不能自动重试而不是直接报错
pitfalls:
  - 缓存60秒内配置变更不及时生效
  - AI调用日志在生产环境磁盘撑满
  - 用户选择的模型未正确传递给AIModelService
  - 重试非幂等操作导致重复副作用
created: 2026-04-10
complexity: ⭐⭐⭐
capabilities:
  - PPT-AI-Bot运营时要快速切换GPT-4o到其他模型
  - 任何AI产品需要在不改代码的情况下调整模型/APIKey/B
---

# AI模型动态配置系统（数据库优先级+缓存+指数退避重试）

> PPT-AI-Bot 中的 `AIModelService` 实现：管理员可通过后台在线修改 AI 模型/BaseURL/APIKey，配置变更立即生效（60秒内）；AI 调用遇到限流或服务瞬态错误时自动指数退避重试，无需人工干预。

---

## 业务背景

PPT-AI-Bot 上线后面临两类运维诉求：

1. **灵活切换模型**：开发阶段用 GPT-4o，上线后可能需要切换到更便宜的模型，或者接入其他兼容 OpenAI 协议的服务（如 Claude、本地 LLM），不能每次都改代码+重启服务。

2. **容忍 API 瞬态错误**：OpenAI API 偶尔返回 429（限流）、502/503（服务过载），这类错误通常几秒后自动恢复，直接报错给用户体验很差，应该自动重试。

解决方案是 `AIModelService`：统一封装所有 AI 调用，内置动态配置读取和重试机制。

---

## 配置优先级链设计

```
AI调用时的模型决策优先级（从高到低）：

1. 调用方直接传入 model 参数         ← 最高优先级，用于特殊调用（如模板分析强制用视觉模型）
2. user_model（用户在前端选择的模型）  ← 由 OrchestrationService 注入
3. 数据库 SystemConfig.ai_default_model  ← 管理员后台配置
4. .env DEFAULT_AI_MODEL              ← 兜底默认值
```

同样的优先级链适用于 `base_url` 和 `api_key`：数据库配置覆盖 .env，但调用方传入参数最优先。

---

## 数据存储设计

### SystemConfig 表（键值对）

AI 模型配置存在通用的 `SystemConfig` 表中，不单独建表：

| config_key | 含义 | 示例值 |
|-----------|------|-------|
| `ai_default_model` | 默认模型名 | `gpt-4o` |
| `ai_base_url` | API 地址 | `https://api.openai.com/v1` |
| `ai_api_key` | API 密钥 | `sk-xxx...` |
| `ai_available_models` | 可用模型列表 | `[{"model_id":"gpt-4o","display_name":"GPT-4o"}]` |

**设计选择**：用通用键值对而非专用表，是因为系统还有其他配置（轮播图目录等），统一管理更简洁。

---

## 关键实现

### 数据库配置读取（带类级别缓存）

```python
class AIModelService:
    # 类级别缓存（所有实例共享，避免每次实例化都查库）
    _config_cache: dict = {}
    _cache_ttl: float = 0

    async def _get_db_config(self) -> dict:
        """从数据库读取配置，带60秒缓存"""
        now = time.time()
        # 缓存命中：直接返回
        if self._config_cache and now < self._cache_ttl:
            return self._config_cache

        try:
            async with async_session_factory() as db:
                model   = await get_config_value(db, "ai_default_model")
                base_url = await get_config_value(db, "ai_base_url")
                api_key  = await get_config_value(db, "ai_api_key")

            config = {}
            if model:    config["model"]    = model
            if base_url: config["base_url"] = base_url
            if api_key:  config["api_key"]  = api_key

            # 更新类级别缓存（60秒有效）
            AIModelService._config_cache = config
            AIModelService._cache_ttl = now + 60
            return config
        except Exception as e:
            logger.debug(f"读取数据库AI配置失败（使用.env默认值）: {e}")
            return {}   # 数据库不可用时降级到.env
```

**类级别缓存的意义**：每次 AI 调用都创建新的 `AIModelService` 实例，但缓存存在类变量上，所有实例共享同一份缓存，避免每次都查库。

### 优先级链组装

```python
async def chat(self, messages, model=None, temperature=None, ...):
    db_config = await self._get_db_config()

    # 优先级链：参数 > 用户选择 > 数据库 > .env
    effective_model   = model or self.user_model or db_config.get("model") or settings.DEFAULT_AI_MODEL
    effective_base_url = db_config.get("base_url") or self.base_url
    effective_api_key  = db_config.get("api_key") or self.api_key
```

### 指数退避重试（可重试状态码白名单）

```python
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}  # 仅瞬态错误重试

max_retries = 3
for attempt in range(1, max_retries + 1):
    try:
        response = await client.post(url, json=payload, ...)
        response.raise_for_status()
        return parse_response(response)

    except httpx.HTTPStatusError as e:
        status = e.response.status_code
        if status in RETRYABLE_STATUS_CODES and attempt < max_retries:
            delay = 2 ** attempt   # 第1次失败等2秒，第2次等4秒
            logger.warning(f"AI API瞬态错误(第{attempt}/{max_retries}次): status={status}, {delay}秒后重试")
            await asyncio.sleep(delay)
            continue
        raise   # 非瞬态错误或已达最大重试次数，向上抛出

    except (httpx.ConnectTimeout, httpx.ReadTimeout) as e:
        if attempt < max_retries:
            delay = 2 ** attempt
            logger.warning(f"AI API超时(第{attempt}/{max_retries}次): {delay}秒后重试")
            await asyncio.sleep(delay)
            continue
        raise
```

**只对特定状态码重试的原因**：
- `400`（Bad Request）= 请求本身有问题，重试无意义
- `401`（Unauthorized）= API Key 错误，重试无意义
- `429`（Too Many Requests）= 限流，等一会儿可能恢复
- `502/503/504`（服务故障）= 服务器临时问题，等一会儿可能恢复

### AI 调用日志（仅 DEBUG 模式）

```python
def _write_ai_log(self, payload, response_content, usage):
    """仅DEBUG模式写入完整prompt和response，生产环境关闭"""
    if not settings.DEBUG:
        return   # 生产环境不写文件，防止磁盘撑满

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"ai_call_{ts}_{payload.get('model')}.md"
    with open(os.path.join(_AI_LOG_DIR, filename), "w") as f:
        # 写入完整请求体和响应内容（Markdown格式，便于阅读）
        for msg in payload.get("messages", []):
            if isinstance(msg["content"], list):
                f.write(f"[多模态消息]\n")  # 图片base64不写入，防日志过大
            else:
                f.write(f"### {msg['role'].upper()}\n{msg['content']}\n")
        f.write(f"### RESPONSE\n{response_content}\n")
```

### 管理员后台接口（API层）

```python
# 获取当前配置（API Key 脱敏）
GET /admin/ai-model
→ {
    "default_model": "gpt-4o",
    "base_url": "https://api.openai.com/v1",
    "api_key_masked": "sk-a...b3f4",  # 只显示前4后4位
    "source": {
        "default_model": "database",  # "database" 或 "env"
        "base_url": "env",
        "api_key": "database"
    }
  }

# 更新配置（各字段独立可更新）
PUT /admin/ai-model
body: { "default_model": "gpt-4o-mini" }
→ AIModelService._config_cache = {}   # 清空缓存
→ AIModelService._cache_ttl = 0       # 下次调用立即重新读库
```

**注意**：当前实现更新配置后不主动清缓存（缓存在类变量上），需要等60秒缓存自然过期才生效。严格实现应在 `set_config_value` 后清空 `AIModelService._config_cache`。

---

## 遇到的问题与解决过程

### 问题1：生产环境 AI 日志把磁盘撑满

**场景**：开发时开启了 AI 调用日志，上线后每次 AI 调用都写一个 .md 文件，几天后磁盘满了服务崩溃。

**根因**：日志写入逻辑没有区分环境，开发调试用的日志功能直接带到了生产。

**解决**：在 `_write_ai_log` 最开始加 `if not settings.DEBUG: return`，生产环境完全关闭文件写入。

### 问题2：管理员改了模型配置但 60 秒内不生效

**场景**：管理员在后台把模型从 `gpt-4o` 改为 `gpt-4o-mini`，但用户还在用旧模型，等了一分钟后才切换。

**根因**：配置更新后没有主动清除 `AIModelService._config_cache`，缓存等 60 秒自然过期。

**现状**：这是已知的 trade-off，业务上可接受（最多延迟60秒）。如果需要即时生效，更新时调用 `AIModelService._config_cache.clear()` 即可。

### 问题3：用户前端选择的模型没生效

**场景**：前端实现了让用户选择模型的功能，但实际 AI 调用还是用默认模型。

**根因**：`OrchestrationService` 创建 `AIModelService` 后忘记设置 `user_model`。

**解决**：在 `OrchestrationService.__init__` 中：

```python
self.ai_service = AIModelService()
self.ai_service.user_model = user_selected_model  # 必须在创建后立即注入
```

---

## 可复用经验

1. **配置优先级链**：`参数 > 运行时注入 > 数据库 > env` 是一种通用模式，适合需要"开发有默认值，运维可覆盖，业务可定制"的配置场景。

2. **类级别缓存适合跨实例共享**：如果每次请求都创建新实例（如 FastAPI 依赖注入），用类变量做缓存而非实例变量，所有实例共享同一份缓存，减少数据库查询。

3. **重试只应用于幂等操作**：`chat` 接口本身是非幂等的（每次调用消耗 Token），但重试的是"失败的请求"而非"成功的请求"，所以不会造成重复消费。对于真正非幂等的写操作（如支付）不能无脑重试。

4. **脱敏 API Key 的标准做法**：`f"{key[:4]}...{key[-4:]}"` 在日志和 API 响应中都应该这样处理，既能确认配置是否正确，又不泄露完整密钥。

5. **日志文件用环境开关**：调试日志（完整 prompt/response 内容）只在 `DEBUG=true` 时写入文件，生产环境只写结构化日志（token 用量、调用耗时等），不写完整内容。

---

## 适用场景

- 任何 AI 产品需要在不重启服务的情况下切换模型或 API 配置
- 需要支持多个 AI 模型供用户选择的产品（如不同模型对应不同计费档）
- 所有调用第三方 API 且需要容忍瞬态故障的服务
