---
title: 直播审核最小JSON协议与7字段映射
category: 项目经验
direction: AI项目
project: Qwen3-VL直播截图初筛MVP
tags:
  - JSON协议
  - 分级重试
  - 结果映射
  - 容错解析
  - 提示词工程
scenes:
  - 在原项目中，需要让本地模型稳定返回可执行审核结果，而不是一次性生成长篇自由描述
  - 适用于任何“AI先判断、程序再补业务字段”的图片审核或内容风控项目
  - 用产品语言描述：模型先给我最关键的结论和重试建议，剩下展示字段由系统自己组装
pitfalls:
  - JSON被markdown围栏包裹
  - is_ok与retry_type逻辑冲突
  - reason关键词漂移导致scene_type误映射
  - Prompt版本定义漂移导致协议口径不一致
related:
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/qwen3-vl-直播截图初筛mvp实战
    note: 对方还原完整业务链路，本文聚焦审核协议、字段映射和解析容错
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/本地vlm-批量截图初筛与多格式导出方案
    note: 本文负责把单张审核结果标准化，对方负责批量聚合与导出交付
  - type: 同源模式
    doc: 项目经验/AI项目/Gemini多模态AI直播审核与分级重试提示词设计
    note: 两篇都服务直播截图审核，本文侧重本地Qwen3-VL协议与字段映射，对方侧重Gemini API提示词策略
  - type: 互补方案
    doc: 项目经验/AI项目/ai-json解析生产级容错机制
    note: 本文聚焦直播审核最小协议和业务兜底，对方沉淀跨项目通用JSON容错策略
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/本地vlm-健康检查与启动自检闭环
    note: 本文解决输出协议稳定性，对方解决 Prompt、模型和目录的整体可用性自检
capabilities:
  - 最小JSON协议设计
  - 业务枚举映射
  - 关键词降级兜底
  - Prompt版本校验与回退
created: 2026-04-17
complexity: ⭐⭐⭐
---

## 业务背景

这套项目最聪明的地方，不是“让模型一次返回很多字段”，而是反过来做减法：**先让模型稳定返回最小审核协议，再由程序扩成前端真正需要的结构化结果。**

从页面和 API 看，系统最终对外暴露的是 7 字段审核结果；但如果回到提示词文件和解析代码，就会发现模型实际只被要求返回：

- `is_ok`
- `retry_type`
- `reason`

这不是为了省字段，而是为了稳住本地模型输出。

如果直接让本地模型一次生成：

- 场景类型
- 质量等级
- 风险标签
- 复核建议
- 置信度

很容易出现这些问题：

- 字段漏掉
- 枚举值不统一
- 同一张图前后两次描述不一致
- JSON 外层混入多余说明文字

所以项目最后形成了一个很适合业务落地的套路：

1. 提示词只要求返回最小结论
2. 解析层只校验 3 个必需字段
3. 业务层按固定规则映射出 7 字段
4. 如果 JSON 失败，按关键词做降级兜底

## 业务规则与数据设计

### 1. 最小审核协议设计

项目里的 prompt 把返回格式收敛成统一 JSON：

```json
{"is_ok": true/false, "retry_type": 0/1/2/3, "reason": "原因"}
```

这 3 个字段分别承担不同责任：

| 字段 | 含义 | 为什么必须保留 |
|------|------|----------------|
| `is_ok` | 当前截图是否符合业务要求 | 决定是直接通过还是进入失败路径 |
| `retry_type` | 失败后要不要重试、多久重试 | 决定后续调度策略，而不是只给“失败” |
| `reason` | 给人看的简短业务解释 | 便于人工复核、标签提取和问题排查 |

### 2. `retry_type` 是真正的业务核心

这个项目里最值钱的不是 `is_ok`，而是 `retry_type`。因为业务不是简单二分类，而是要区分“这次失败是否还有重试价值”。

| retry_type | 业务语义 | 在当前项目里的程序映射 |
|------------|----------|------------------------|
| `0` | 合格，不需要重试 | `quality_level=正常`，`review_suggestion=无需复核`，`confidence=0.95` |
| `1` | 快速重试 | `quality_level=可疑`，`review_suggestion=建议复核`，`confidence=0.6` |
| `2` | 慢速重试 | `quality_level=可疑`，`review_suggestion=建议复核`，`confidence=0.5` |
| `3` | 永久拒绝 | `quality_level=异常`，`review_suggestion=优先复核`，`confidence=0.9` |

注意这里的 `confidence` 不是模型原始概率输出，而是**程序基于业务分级给出来的信心值**。这说明它服务的是交付体验，而不是数学意义上的 calibration。

### 3. `reason` 再映射成 `scene_type` 和 `risk_tags`

程序没有要求模型直接输出 `scene_type` 和 `risk_tags`，而是通过关键词推断：

| 关键词 | 映射出的场景/标签 |
|--------|------------------|
| 跳舞 / 唱歌 | `scene_type=异常画面`，`risk_tags=娱乐内容` |
| 游戏 | `scene_type=异常画面`，`risk_tags=游戏内容` |
| 商品 / 推销 | `scene_type=商品展示`，`risk_tags=商品推销` |
| 空镜头 / 无人 | `scene_type=空镜头`，`risk_tags=主播缺失` |
| 讲解 / 聊天 | `scene_type=正常讲解` |
| 分屏 / 连麦厅 | `risk_tags=布局异常` |
| PPT / 课件 | `risk_tags=课件展示` |

如果 `reason` 里什么关键词都没命中，系统会退回一个保守标签：

```python
return tags if tags else ["其他"]
```

这是一种非常现实的兜底：先保证结果结构完整，再慢慢迭代标签精度。

### 4. 解析层只认 3 个必需字段

`ParserService` 在 JSON 成功解析后，不是全盘信任，而是只验证 3 个字段：

- `is_ok`
- `retry_type`
- `reason`

这能避免“模型多说了很多，但真正能驱动业务的核心字段不完整”这种情况。

### 5. Prompt 版本切换，本质上是在维护协议而不是改文案

这个项目里有 `live_review_v1.txt` 和 `live_review_v2.txt` 两个版本。表面上看是“提示词版本切换”，但从业务角度看，它们承担的是**协议治理**，不是普通文案优化。

`v1` 的特点是：

- 规则非常短
- 直接把 `retry_type=0/1/2/3` 的场景写死
- 更像“最小可用规则表”

`v2` 的特点是：

- 按优先级写出核心标准
- 增加“主播位置一票否决”
- 明确判断流程和示例输出
- 更像“带步骤约束的审核说明书”

这说明 Prompt 版本升级的真实目标不是“让模型说得更像人”，而是：

- 让模型更稳定地遵守最小 JSON 协议
- 让业务规则表达更清楚
- 让失败原因和 `retry_type` 的边界更可控

也正因为 Prompt 已经变成协议资产，所以项目又补了一层治理：

- `PromptService.load_prompt()` 支持版本回退
- `PromptService.validate_prompt()` 会检查关键元素是否完整
- `/api/health/prompts` 会把各版本的存在性、长度、校验结果暴露出来

这一步很重要，因为它把“Prompt 文件在不在”升级成了“当前协议版本是否还可信”。

## 完整实现流程

```mermaid
flowchart TD
    A[Prompt文件约束输出格式] --> B[模型返回原始文本]
    B --> C[extract_json 提取JSON片段]
    C --> D{json.loads 成功?}
    D -->|是| E[校验 is_ok retry_type reason]
    D -->|否| F[关键词降级解析]
    E --> G[normalize_result 修正逻辑冲突]
    F --> G
    G --> H[LiveStreamAnalysisResult.from_ai_result]
    H --> I[映射 quality_level]
    H --> J[推断 scene_type]
    H --> K[提取 risk_tags]
    H --> L[推断 review_suggestion]
    H --> M[补充 confidence 和元信息]
    M --> N[输出7字段结果]
```

流程里真正值得记住的是 4 个层次：

1. **Prompt 约束层**：尽量压缩模型输出形态
2. **JSON 解析层**：尽量把文本变成结构化字典
3. **结果标准化层**：修正逻辑错误和异常值
4. **业务映射层**：把最小协议扩成 UI 友好的结果

## 关键代码实现

### 1. 先做三级提取，再决定要不要降级

```python
# 第一级：提取 ```json ... ```
match = re.search(r'```json\s*(.*?)\s*```', text, re.DOTALL | re.IGNORECASE)
if match:
    return match.group(1).strip()

# 第二级：提取普通 ``` ... ```
match = re.search(r'```\s*(.*?)\s*```', text, re.DOTALL)
if match:
    return match.group(1).strip()

# 第三级：直接抓取裸 JSON 对象
json_pattern = r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
match = re.search(json_pattern, text)
if match:
    return match.group(0)
```

这里的思路很清楚：**先尽可能挽救结构化输出，再考虑降级。**

### 2. 成功解析后只验证真正关键的字段

```python
required_fields = ["is_ok", "retry_type", "reason"]

for field in required_fields:
    if field not in data:
        return False

if not isinstance(data["is_ok"], bool):
    return False

if not isinstance(data["retry_type"], int) or data["retry_type"] not in [0, 1, 2, 3]:
    return False

if not isinstance(data["reason"], str) or not data["reason"].strip():
    return False
```

这说明项目不是追求“模型把所有业务字段都说全”，而是追求“只要最小协议完整，后续业务就能继续跑”。

### 3. 逻辑冲突要在标准化层强制修正

```python
normalized = {
    "is_ok": bool(data.get("is_ok", False)),
    "retry_type": int(data.get("retry_type", 1)),
    "reason": str(data.get("reason", "未知原因")).strip(),
}

if normalized["retry_type"] not in [0, 1, 2, 3]:
    normalized["retry_type"] = 1

# 业务一致性修正：通过就不能再保留重试类型
if normalized["is_ok"] and normalized["retry_type"] != 0:
    normalized["retry_type"] = 0
```

这一段很重要，因为它反映了一个业务底线：

- `is_ok=True` 就意味着通过
- 通过和重试在业务语义上不能同时成立

### 4. 由业务层把最小协议扩成 7 字段

```python
quality_mapping = {0: "正常", 1: "可疑", 2: "可疑", 3: "异常"}
confidence_mapping = {0: 0.95, 1: 0.6, 2: 0.5, 3: 0.9}

scene_type = cls._infer_scene_type(reason, parsed_data.get("is_ok", False))
review_suggestion = cls._infer_review_suggestion(retry_type, reason)

return cls(
    scene_type=scene_type,
    quality_level=quality_mapping.get(retry_type, "可疑"),
    risk_tags=cls._extract_risk_tags(reason),
    reason=reason,
    review_suggestion=review_suggestion,
    raw_summary=reason,
    confidence=confidence_mapping.get(retry_type, 0.5),
)
```

这段映射代码背后其实是一种“程序兜业务”的思想：

- 模型只给最小决定
- 程序负责把决定翻译成业务字段
- 这样前端、导出、人工复核都能拿到统一口径

### 5. Prompt 校验把“版本号”变成可观测的协议状态

```python
validation_result["stats"] = {
    "character_count": len(prompt_content),
    "line_count": len(prompt_content.splitlines()),
    "contains_json_example": "JSON" in prompt_content or "json" in prompt_content,
    "contains_retry_types": all(f"retry_type={i}" in prompt_content for i in [0,1,2,3])
}
```

这段代码的价值，不在于给 Prompt 打分，而在于提前发现协议是不是开始漂移：

- 是否还保留 JSON 输出要求
- 是否完整覆盖 `retry_type=0/1/2/3`
- 是否长到可能影响 4B 本地模型稳定性

再配合 `/api/health/prompts` 暴露每个版本的 `validation` 结果，排查 Prompt 相关问题就不必再靠人工打开文件逐段比对。

## 遇到的问题与解决过程

### 1. AI 输出经常被 Markdown 围栏包裹

**现象**：明明 prompt 要求返回纯 JSON，但模型还是可能回：

````text
```json
{"is_ok": false, "retry_type": 1, "reason": "画面模糊"}
```
````

**根因**：模型在“结构化输出”场景下仍然保留了聊天式格式习惯。

**解决方案**：先做三层 JSON 提取，再进入 `json.loads()`。这一步做完后，大部分格式波动都能吃掉。

### 2. `is_ok` 和 `retry_type` 会互相打架

**现象**：模型可能给出这种不一致结果：

```json
{"is_ok": true, "retry_type": 1, "reason": "符合要求"}
```

**根因**：模型理解了“基本合格”，但又把“不够稳定”写进了重试语义里。

**解决方案**：标准化阶段强行约束：

- 只要 `is_ok=true`
- 就把 `retry_type` 改成 `0`

这样后续所有业务映射才不会混乱。

### 3. `reason` 关键词漂移会直接影响业务字段

**现象**：`scene_type` 和 `risk_tags` 不是模型直接输出的，而是从 `reason` 推出来的。只要 `reason` 换个说法，就可能影响分类。

**根因**：当前项目为了稳输出，把字段生成责任放到了程序侧；代价是关键词表必须跟着业务语义一起维护。

**解决方案**：

- 先保守地映射到有限关键词
- 没命中就回退到 `其他`
- 把真正高频的错判样式再补进关键词表

### 4. Prompt 版本缺失时，协议也会失效

**现象**：如果指定了 `v2`，但文件缺失，系统就拿不到原始规则。

**解决方案**：`PromptService` 做了两层回退：

1. 指定版本失败，回退到 `v1`
2. `v1` 也失败，回退到内置默认 prompt

这样“最小协议”不会因为文件缺失而整体不可用。

### 5. `v2` 的返回格式定义和示例口径不一致

**现象**：`live_review_v2.txt` 在“返回格式”一栏里写的是：

```json
{"is_ok":true/false,"retry_type":0/1/2,"reason":"说明"}
```

但紧接着下面的示例却又明确出现了：

```json
{"is_ok":false,"retry_type":3,"reason":"主屏为课件主播在小窗口"}
```

**根因**：Prompt 在从 `v1` 升级到 `v2` 的过程中，规则说明已经把 `retry_type=3` 作为永久拒绝保留下来，但“返回格式”这一行没有同步改全。

**影响**：

- 模型可能更偏向只输出 `0/1/2`
- 阅读 Prompt 的人会误以为 `3` 已被废弃
- 协议文档、Prompt 文本、示例三者口径开始分裂

**解决方案**：

- 解析层仍然以程序校验为准，明确接受 `0/1/2/3`
- Prompt 校验增加 `contains_retry_types` 检查
- 通过 `/api/health/prompts` 暴露版本校验结果，尽早发现协议定义漂移

## 可复用经验

### 1. 先设计最小协议，再设计展示字段

当 AI 输出要驱动业务流程时，不要先问“页面要显示什么”，而要先问“业务真正需要模型给我什么决定”。

这套项目给出的答案是：

- 模型给最小判断
- 程序补齐扩展字段

### 2. 让 `retry_type` 这样的枚举直接承载业务动作

相比让模型输出一段自然语言“建议重试”，整数枚举更适合系统流转：

- 容易校验
- 容易统计
- 容易在 API、导出、调度系统之间复用

### 3. 容错解析不要只做技术容错，还要做业务容错

技术容错是：

- 去围栏
- 抓 JSON
- 字段补全

业务容错是：

- `is_ok` 和 `retry_type` 不一致时修正
- 关键词没命中时给默认标签
- 版本缺失时回退默认 prompt

业务容错才是真正让系统“还能继续跑”的关键。

### 4. Prompt 一旦定义协议，就要按配置资产治理

只要 Prompt 决定了：

- 返回哪些字段
- `retry_type` 有哪些合法枚举
- 原因文本怎样影响后续映射

它就不再只是“提示词文案”，而是协议的一部分。

这时就应该补齐：

- 版本管理
- 校验逻辑
- 回退策略
- 健康检查可观测性

## 适用场景

这套方案适合：

- 本地多模态审核
- 图片风控初筛
- 截图审核/抽帧审核
- 需要 AI 输出驱动后续流程的业务系统

如果你的模型本身已经具备很稳定的 schema 输出能力，或者后端愿意完全信任模型直接输出所有业务字段，这套“最小协议 + 程序扩展”的方案可以简化；但在本地模型、成本敏感、格式波动大的场景里，它非常实用。
