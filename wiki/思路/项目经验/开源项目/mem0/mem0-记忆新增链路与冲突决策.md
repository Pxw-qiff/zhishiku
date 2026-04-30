---
title: mem0 记忆新增链路与冲突决策
category: 项目经验
direction: 开源项目
project: mem0
tags:
  - LLM抽取
  - 冲突决策
  - 向量存储
  - 审计历史
  - Python
scenes:
  - 在原项目中，系统要把用户对话里的长期事实自动沉淀成 memory，而不是让业务代码自己判断该新增还是覆盖旧值。
  - 任何带用户画像、长期偏好、跨会话状态的 AI 助手、客服、销售、Copilot 都会遇到同类问题。
  - 用产品语言说，就是“用户随口说过的偏好要自动记住，但旧信息变了时系统也要自己改对，不能越记越乱”。
pitfalls:
  - LLM响应JSON解析失败
  - UUID幻觉
  - 误删旧记忆
  - infer直存噪声
capabilities:
  - 事实提取与冲突决策分两轮 LLM 处理
  - 旧记忆临时 ID 映射防止 UUID 幻觉
  - ADD/UPDATE/DELETE 与审计历史同步落盘
created: 2026-04-20
complexity: ⭐⭐⭐⭐
---

## 业务背景

`mem0` 的写入链路解决的是一个非常具体的问题：

- 用户说的话里既有长期有效的事实，也有一次性的临时上下文。
- 新事实可能和旧记忆重复，也可能直接冲突。
- 如果只做简单追加，向量库很快会堆满近义重复项。
- 如果业务侧手写规则判断“该新增还是更新”，规则会随着场景膨胀得不可维护。

所以 `mem0` 的 `Memory.add` 采用的是 **两阶段 LLM 决策**：

1. 先从消息中抽取“值得留下来的事实”。
2. 再拿这些新事实和当前作用域里的旧记忆比对，让 LLM 决定是 `ADD`、`UPDATE`、`DELETE` 还是 `NONE`。

## 业务规则与数据设计

### `add` 的入口约束

`Memory.add` 的关键参数包括：

- `messages`
  - 可以是字符串、字典或消息列表。
- `user_id` / `agent_id` / `run_id`
  - 至少要有一个，否则直接报校验错误。
- `metadata`
  - 作为额外元数据原样合并到写入模板。
- `infer`
  - 默认 `True`，表示启用事实提取与冲突决策。
- `memory_type`
  - 当前只接受 `PROCEDURAL` 对应的值。
- `prompt`
  - 自定义写入提示词。

### 消息标准化规则

`messages` 会被统一整理成 `list[dict]`：

- 传字符串时，会变成：
  - `[{'role': 'user', 'content': messages}]`
- 传单个字典时，会包装成单元素列表。
- 传非字符串、非字典、非列表时，抛 `Mem0ValidationError`。
- 开启视觉模式时，还会走 `parse_vision_messages`。

### 动作结构

第二轮 LLM 期望返回 JSON，对应的动作列表结构大致是：

- `id`
  - 旧记忆的临时 ID，或新增项的占位 ID。
- `text`
  - 最终要写入的记忆文本。
- `event`
  - `ADD` / `UPDATE` / `DELETE` / `NONE`
- `old_memory`
  - 只在 `UPDATE` 里有意义，用来说明替换前的旧值。

## 完整实现流程

```mermaid
graph TD
    A[Memory.add] --> B[_build_filters_and_metadata]
    B --> C[标准化 messages]
    C --> D{infer 是否开启}
    D -->|是| E[_add_to_vector_store]
    D -->|否| F[直接按消息内容写入]
    E --> G[LLM 提取 facts]
    G --> H[对每条 fact 搜索 existing memories]
    H --> I[把 UUID 映射为临时整数 ID]
    I --> J[LLM 决定 ADD/UPDATE/DELETE/NONE]
    J --> K[_create_memory]
    J --> L[_update_memory]
    J --> M[_delete_memory]
    J --> N[仅更新 payload]
    K --> O[vector_store.insert + db.add_history]
    L --> P[vector_store.update + db.add_history]
    M --> Q[vector_store.delete + db.add_history]
```

### 第一步：构造作用域模板

`add` 一上来就会调用 `_build_filters_and_metadata`：

- 生成写入侧的 `base_metadata_template`
- 生成读取旧记忆时的 `effective_query_filters`

这一步的业务意义是：**新记忆必须知道属于谁，旧记忆搜索也必须严格限制在同一作用域里。**

### 第二步：事实提取

当 `infer=True` 时，`_add_to_vector_store` 会先调用 LLM 做事实提取：

- 自定义场景使用 `custom_fact_extraction_prompt`
- 否则走默认 `get_fact_retrieval_messages`
- 调 LLM 时强制 `response_format={"type": "json_object"}`
- 期望结果形如：
  - `{"facts": ["用户喜欢英文回复", "用户正在维护 CRM 项目"]}`

如果响应里包了代码块，系统会先 `remove_code_blocks`；
如果 JSON 仍然不干净，会再尝试 `extract_json`。

### 第三步：为每条新事实找旧记忆

每条新事实都会执行一次旧记忆搜索：

1. `self.embedding_model.embed(new_mem, "add")`
2. `self.vector_store.search(query=new_mem, vectors=..., limit=5, filters=search_filters)`
3. 把命中的旧记忆整理成 `[{id, text}]`
4. 去重后交给下一轮 LLM 判断

这里的业务目标不是“找到所有相似文本”，而是**给 LLM 一小批最可能冲突的旧记忆**，让它有依据地决定是否覆盖、删除或保留。

### 第四步：临时 ID 映射防 UUID 幻觉

这是 `mem0` 里一个很实用的细节。

旧记忆本来的 ID 往往是 UUID，直接把 UUID 交给 LLM，有很高概率出现：

- 模型拼错字符
- 模型输出根本不存在的 UUID
- 更新动作指向错误对象

所以系统会先把旧记忆改写成临时整数 ID，例如：

- 真实 UUID `8f7...` → 临时 ID `0`
- 真实 UUID `3c2...` → 临时 ID `1`

LLM 在输出动作时只处理 `0/1/2` 这种短 ID，最后再用 `temp_uuid_mapping` 还原回真实 `memory_id`。

## 关键代码实现

```python
def add(self, messages, user_id=None, agent_id=None, run_id=None, metadata=None, infer=True, ...):
    filters, metadata_template = self._build_filters_and_metadata(
        user_id=user_id,
        agent_id=agent_id,
        run_id=run_id,
        metadata=metadata,
    )

    # 统一消息形态，避免后续 prompt 构建分叉
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    elif isinstance(messages, dict):
        messages = [messages]

    return self._add_to_vector_store(messages, filters, metadata_template, infer=infer)
```

```python
def _add_to_vector_store(...):
    # 第一轮：从消息中抽事实
    facts = self.llm.generate_response(...)

    # 第二轮之前：先给每条新事实找旧记忆
    existing_memories = self.vector_store.search(...)

    # 用临时整数 ID 替代 UUID，降低 LLM 输出错 ID 的概率
    temp_uuid_mapping = {"0": real_uuid_0, "1": real_uuid_1}

    memory_actions = self.llm.generate_response(...)
    for action in memory_actions["memory"]:
        if action["event"] == "ADD":
            self._create_memory(...)
        elif action["event"] == "UPDATE":
            self._update_memory(...)
        elif action["event"] == "DELETE":
            self._delete_memory(...)
        elif action["event"] == "NONE":
            # 不改文本，只在必要时补更新作用域元数据
            self.vector_store.update(...)
```

从业务角度看，这条链路的核心不是“把文本塞进向量库”，而是：

- 抽取哪些事实值得记
- 这些事实和旧记忆是什么关系
- 最终对存量记忆库做什么动作

## 遇到的问题与解决过程

### 1. LLM 响应 JSON 很容易不干净

事实提取和冲突决策都依赖结构化 JSON 输出，但真实模型经常会返回：

- Markdown 代码块
- 多余解释文本
- 不完整 JSON

`mem0` 的处理不是一次 `json.loads` 失败就放弃，而是：

1. 先去代码块。
2. 再尝试直接解析。
3. 失败后再用 `extract_json` 兜底。
4. 仍然失败则记空事实或空动作，并记录错误日志。

### 2. UUID 直接给模型会导致更新目标乱飞

这个坑非常真实：只要让 LLM 输出长 UUID，误差就会急剧上升。

`mem0` 选择用临时整数 ID 做中间层，把“模型擅长表达的短标识”和“系统内部真实主键”分开，显著降低了误更新和误删除概率。

### 3. `infer=False` 虽然可控，但会把噪声也直存

关闭推理后，`add` 更像“原样写记忆”而不是“智能更新记忆”。

这样做适合：

- 明确知道写入内容已经是干净事实
- 不想承担两轮 LLM 成本

但不适合直接对用户原始长对话使用，否则会把噪声、临时任务描述、一次性上下文一起写进去。

### 4. `NONE` 不是没意义的空动作

`NONE` 代表“文本本身不用改”，但有些场景仍然要补：

- 最新的 `agent_id`
- 最新的 `run_id`
- 最新的 `updated_at`

这说明 `mem0` 把“内容是否变化”和“记忆当前隶属关系是否需要刷新”拆成了两个判断层次。

## 可复用经验

### 1. 长期记忆写入最好拆成“抽事实”和“做决策”两轮

如果一轮 prompt 同时做抽取、检索、决策，输出结构会更不稳定，也不利于追踪问题出在哪一层。

### 2. 不要让模型直接操作真实主键

凡是主键较长、格式复杂、误差代价高的场景，都适合先建立“模型友好的临时 ID 映射层”。

### 3. 写入动作必须和审计同时落地

`ADD/UPDATE/DELETE` 不是只改向量库，还要立刻写 history，后续才能追溯“是谁把哪条记忆改掉了”。

## 适用场景

- 用户偏好自动沉淀系统
- AI 客服中的客户事实记忆层
- 需要长期用户画像的销售/运营 Copilot
- 想在应用里引入自动记忆，而不想手写冲突规则的 Agent 平台
