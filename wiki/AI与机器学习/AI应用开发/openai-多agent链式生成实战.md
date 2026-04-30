---
title: OpenAI多Agent链式生成实战
category: AI知识
direction: AI应用开发
tags:
  - OpenAI
  - Agent链
  - Prompt管理
  - 流式生成
created: 2026-04-09
complexity: ⭐⭐⭐
---

# OpenAI多Agent链式生成实战

> 来源项目：PPT-AI-Bot — 5个AI Agent链式协作，从自然语言到结构化PPT数据

---

## 一、Agent链路

```
用户消息 → RequirementAgent → SearchAgent → OutlineAgent → ContentAgent → VisualAgent
              (需求分析)       (搜索规划)    (大纲生成)     (内容生成)     (视觉匹配)
```

每个Agent独立调用OpenAI API，前一个Agent的输出作为后一个的输入。

---

## 二、AI模型调用封装

### 2.1 统一调用接口

```python
class AIModelService:
    async def chat(self, messages, model=None, temperature=None,
                   max_tokens=None, response_format=None) -> dict:
        """统一Chat Completion调用，内置指数退避重试"""
```

### 2.2 模型配置优先级（四级）

```
参数传入 > 用户前端选择 > 管理员后台配置(数据库) > .env环境变量
```

```python
effective_model = (
    model                          # 1. 代码中指定
    or self.user_model             # 2. 用户在前端选择的模型
    or db_config.get("model")      # 3. 管理员在后台设置的默认模型
    or settings.DEFAULT_AI_MODEL   # 4. .env 中的 DEFAULT_AI_MODEL
)
```

### 2.3 数据库配置缓存

管理员通过后台修改模型配置后，60秒内生效：

```python
_config_cache: dict = {}
_cache_ttl: float = 0   # 过期时间戳

async def _get_db_config(self) -> dict:
    now = time.time()
    if self._config_cache and now < self._cache_ttl:
        return self._config_cache    # 缓存命中
    # 查数据库...
    AIModelService._cache_ttl = now + 60   # 缓存60秒
```

### 2.4 指数退避重试

对瞬态错误（429/502/503/504）自动重试：

```python
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}

for attempt in range(max_retries):
    try:
        response = await httpx_client.post(url, json=payload)
        if response.status_code in RETRYABLE_STATUS_CODES:
            wait = base_delay * (2 ** attempt)   # 指数退避
            await asyncio.sleep(wait)
            continue
        return response.json()
    except httpx.TimeoutException:
        # 超时也重试
```

---

## 三、Prompt管理

### 3.1 数据库存储

Prompt模板存在数据库 `prompts` 表中，通过 `PromptService` 读取：

```python
class PromptService:
    def __init__(self, db: AsyncSession, cache: aioredis.Redis):
        self.db = db
        self.cache = cache

    async def get_prompt(self, name: str) -> str:
        # 先查Redis缓存 → 再查数据库 → 返回默认值
```

**优势：** 管理员可通过后台热更新Prompt，无需改代码重新部署。

### 3.2 AI响应JSON解析

AI返回的JSON可能被markdown围栏包裹或包含多余内容，需要健壮的解析：

```python
def _safe_parse_json(self, text: str) -> dict:
    content = text.strip()

    # 去除markdown代码围栏 ```json ... ```
    fence_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", content, re.DOTALL)
    if fence_match:
        content = fence_match.group(1).strip()

    # 直接解析
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass

    # Extra data：找第一个完整的JSON对象（括号配对）
    brace_start = content.find("{")
    if brace_start >= 0:
        depth = 0
        for i in range(brace_start, len(content)):
            if content[i] == "{": depth += 1
            elif content[i] == "}": depth -= 1
            if depth == 0:
                return json.loads(content[brace_start:i+1])
```

---

## 四、大纲生成策略

### 4.1 自适应生成

根据页数自动选择策略：

```python
SMALL_OUTLINE_THRESHOLD = 15

if expected_pages <= SMALL_OUTLINE_THRESHOLD:
    # 小型大纲：单次生成
    result = await self._generate_single_pass_outline(...)
else:
    # 大型大纲：分批生成，避免输出截断
    result = await self._generate_batched_outline(...)
```

### 4.2 分块格式化

超长大纲分块并发处理：

```python
CHUNK_LINES = 50            # 每块核心行数
CHUNK_CONTEXT_LINES = 50    # 上下文行数（重叠区域保证连贯）
CHUNK_MAX_CONCURRENCY = 10  # 最大并发数
CHUNK_RETRY_TIMES = 2       # 单块重试次数
```

---

## 五、搜索增强（Search-Augmented Generation）

### 5.1 搜索计划生成

AI先分析需求生成搜索计划（搜索关键词列表），再并发执行搜索：

```python
plan = await self.search_plan_agent.create_plan(requirement)
# plan = {"searchPlan": [{"query": "AI趋势 2024"}, ...]}
```

### 5.2 双搜索引擎

通过配置切换，支持两种搜索方式：

| 引擎 | 优势 | 劣势 |
|------|------|------|
| Tavily API | 稳定、结果质量高 | 需要API Key，有成本 |
| httpx+lxml | 免费、无需API Key | 可能被反爬、结果不稳定 |

---

## 六、实践经验

1. **JSON解析必须健壮**：AI输出格式不100%可靠，需要多层容错（去围栏、括号配对、Extra data）
2. **Prompt存数据库**：支持热更新，运营人员可以直接在后台调优，不用等开发发版
3. **模型可切换**：不同Agent可以用不同模型（如需求分析用便宜模型，内容生成用强模型）
4. **配置缓存**：数据库配置加60秒缓存，避免每次AI调用都查一次数据库
5. **重试策略**：429限流和5xx错误必须重试，指数退避避免雪崩
6. **搜索增强**：先让AI规划搜索词再搜索，比直接用用户原文搜索效果好得多
7. **分批生成**：长内容分批生成+并发处理，避免单次调用输出截断
