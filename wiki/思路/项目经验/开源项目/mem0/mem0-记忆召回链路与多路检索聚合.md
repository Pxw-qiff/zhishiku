---
title: mem0 记忆召回链路与多路检索聚合
category: 项目经验
direction: 开源项目
project: mem0
tags:
  - 语义检索
  - 向量存储
  - 图存储
  - rerank
  - Python
scenes:
  - 在原项目中，系统要在回答当前问题前，从正确作用域里召回最相关的长期记忆，而不是把全部历史对话重新塞回模型。
  - 任何带长期上下文、个性化回复、用户偏好召回的 AI 助手、Copilot、RAG 应用都会遇到同类问题。
  - 用产品语言说，就是“AI 先把和你现在问题最相关的旧信息找出来，再回答，不要把没用的旧话都翻出来”。
pitfalls:
  - 作用域过滤漏传
  - rerank失败回退
  - top_k噪声过高
  - 图关系未启用仍假定存在
related:
  - type: 互补方案
    doc: 项目经验/AI项目/搜索代理与资料检索系统
    note: 本文聚焦应用内部长期记忆的召回与聚合，对方聚焦面向互联网资料搜索的多引擎检索与内容提取。
capabilities:
  - 读取接口按 ID、按作用域、按语义三路拆分
  - 向量召回与图关系补充并行聚合
  - reranker 可选增强且失败可回退原始结果
created: 2026-04-20
complexity: ⭐⭐⭐
---

## 业务背景

`mem0` 的读取链路不是只有一个 `search`，而是按业务语义拆成三条：

- `get(memory_id)`
  - 已经知道主键，只想精确取单条。
- `get_all(...)`
  - 想看某个用户/助手/运行范围下当前有哪些记忆。
- `search(...)`
  - 想围绕当前问题做语义召回。

这样拆的原因很实际：

- 后台管理、调试工具、审计页经常需要“按作用域列全量”，不是语义搜索。
- 线上问答真正依赖的是语义召回，而不是遍历所有记忆。
- 单条查看场景又不能为了拿一个 ID 去走 embedding 和 rerank。

## 业务规则与数据设计

### 三个读取接口的边界

#### `get(memory_id)`

- 只接收 `memory_id`
- 直接调用 `self.vector_store.get(vector_id=memory_id)`
- 不做 embedding
- 不做图检索
- 不做 rerank

#### `get_all(user_id=None, agent_id=None, run_id=None, filters=None, limit=100)`

- 至少需要 `user_id`、`agent_id`、`run_id` 之一
- 主要用于“按作用域列举”
- 底层调用 `self.vector_store.list(filters=filters, limit=limit)`
- 如果启用了 graph，会并发追加 `self.graph.get_all(...)` 的结果到 `relations`
- 不做语义搜索，也不做 rerank

#### `search(query, user_id=None, agent_id=None, run_id=None, filters=None, limit=100, threshold=None, rerank=True)`

- 先把 `query` 做 embedding
- 再调用 `self.vector_store.search(...)`
- graph 启用时并发执行 `self.graph.search(...)`
- `rerank=True` 且配置了 `self.reranker` 时，才会做重排

### 返回结构的业务含义

从源码摘要可以看出，读取结果会尽量把常用隔离字段提升到顶层：

- `id`
- `memory`
- `hash`
- `created_at`
- `updated_at`
- `user_id`
- `agent_id`
- `run_id`
- `actor_id`
- `role`
- `metadata`

如果启用了 graph：

- 结果中还会带 `relations`
- 它不是主结果的重排依据，而是补充“和当前作用域或查询相关的实体关系”

## 完整实现流程

```mermaid
graph TD
    A[读取请求] --> B{接口类型}
    B -->|get| C[vector_store.get]
    B -->|get_all| D[_build_filters_and_metadata]
    D --> E[vector_store.list]
    D --> F[graph.get_all 可选]
    B -->|search| G[_build_filters_and_metadata]
    G --> H[embedding_model.embed]
    H --> I[vector_store.search]
    I --> J[reranker.rerank 可选]
    G --> K[graph.search 可选]
    C --> L[统一整理返回字段]
    E --> L
    J --> L
    K --> L
```

### `get`：主键直取

这是最轻的一条读取链路。

业务上它解决的问题非常明确：

- 详情页打开一条具体记忆
- 更新前先拿旧值
- 审计回放时需要对照当前快照

它不做任何相似度逻辑，因为这类场景“目标对象已经确定”。

### `get_all`：作用域内纯列举

`get_all` 的重点不是“猜用户要什么”，而是“把这个范围里有什么都列出来”。

所以它和 `search` 的最大区别是：

- `get_all` 不生成 query embedding
- `get_all` 不查相似度分数
- `get_all` 只按照 `user_id/agent_id/run_id + filters` 列举

这条链路很适合：

- 管理台查看某个用户当前有哪些记忆
- 对接方做数据导出
- 业务排查“为什么这条事实没有被召回”

### `search`：语义召回 + 可选增强

`search` 是线上问答最常用的链路：

1. 先用 `embedding_model.embed()` 把查询转向量
2. 再用 `vector_store.search(query=query, vectors=embeddings, limit=limit, filters=filters)` 查相似记忆
3. 如果配置了 reranker 且 `rerank=True`，再执行二次重排
4. 如果启用了 graph，再并发调用 `graph.search(query, effective_filters, limit)`
5. 最终返回 `results`，并把关系结果挂到 `relations`

这里的关键业务判断是：

- **向量检索负责“像不像”**
- **graph 负责“有没有关系线索”**
- **reranker 负责“在候选里重新排顺序”**

它们不是互相替代，而是三层职责不同的增强组件。

## 关键代码实现

```python
def get(self, memory_id: str):
    memory = self.vector_store.get(vector_id=memory_id)
    return self._format_memory(memory)
```

```python
def get_all(self, user_id=None, agent_id=None, run_id=None, filters=None, limit=100):
    effective_filters, _ = self._build_filters_and_metadata(...)
    memories = self.vector_store.list(filters=effective_filters, limit=limit)

    # graph 是并行补充，不参与 list 本身的主排序
    relations = self.graph.get_all(effective_filters, limit) if self.enable_graph else []
    return {"results": self._format_memories(memories), "relations": relations}
```

```python
def search(self, query, ..., rerank=True):
    effective_filters, _ = self._build_filters_and_metadata(...)
    embeddings = self.embedding_model.embed(query, "search")
    memories = self.vector_store.search(
        query=query,
        vectors=embeddings,
        limit=limit,
        filters=effective_filters,
    )

    if rerank and self.reranker:
        memories = self.reranker.rerank(query, memories, limit)

    relations = self.graph.search(query, effective_filters, limit) if self.enable_graph else []
    return {"results": self._format_memories(memories), "relations": relations}
```

## 遇到的问题与解决过程

### 1. 把 `get_all` 当成搜索接口会让结果越来越脏

很多系统在后台里为了省事，直接“把某个用户所有记忆取出来再让模型自己看”。

这会带来两个问题：

- 记忆多了以后上下文会迅速膨胀
- 和当前问题无关的旧事实也会被塞进提示词

`mem0` 把 `get_all` 和 `search` 明确拆开，就是为了避免“列举接口代替召回接口”。

### 2. reranker 不能成为读取链路单点依赖

重排能提升结果质量，但不应该让整个系统因为没配 reranker 或 rerank 失败就没结果。

`mem0` 的设计是：

- 配了才用
- 失败则回退到原始向量检索结果

这样 reranker 是增强层，不是阻断层。

### 3. graph 结果是补充关系，不是主结果替代品

图检索很容易被误用成“新的主召回源”，但 `mem0` 这里的职责划分更稳：

- 主结果还是 `results`
- 图结果单独放在 `relations`

这样业务方可以自己决定是否把关系结果拼到最终 prompt，而不是被底层强绑死。

### 4. 漏传作用域过滤会直接串数据

这类系统最危险的 bug 不是“分数低一点”，而是“拿到别人的记忆”。

所以 `search/get_all` 都要求至少给出 `user_id/agent_id/run_id` 中的一项，先把租户范围卡住，再谈召回质量。

## 可复用经验

### 1. 读取接口要按业务意图拆分，而不是只暴露一个万能搜索口

- 单条详情：`get`
- 作用域列举：`get_all`
- 线上召回：`search`

这比一个接口上堆一堆开关更稳定。

### 2. 图检索和向量检索最好是“并行补充”关系，而不是强耦合重排

这样可以让图能力保持可选，也更方便不同业务自己决定是否消费关系结果。

### 3. rerank 要设计成增强层

任何额外质量优化模块都不应该成为系统可用性的前提条件。

## 适用场景

- 需要个性化语义召回的 AI 助手
- 需要把长期记忆按用户/助手隔离的 Copilot 平台
- 需要管理台查看作用域内记忆清单的后端系统
- 同时使用向量召回和实体关系补充的轻量 RAG/Memory 系统
