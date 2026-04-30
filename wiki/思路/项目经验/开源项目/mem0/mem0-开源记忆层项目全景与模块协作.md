---
title: mem0 开源记忆层项目全景与模块协作
category: 项目经验
direction: 开源项目
project: mem0
tags:
  - Python
  - 记忆系统
  - 工厂模式
  - 向量检索
  - 图存储
  - FastAPI
scenes:
  - 在原项目中，mem0 要把“长期记忆”从聊天主流程里拆出来，让 AI 应用不用手写向量入库、事实抽取和历史追踪。
  - 任何需要用户画像、长期偏好、连续会话状态的 AI 助手、Agent 平台、Copilot 系统都会遇到同类问题。
  - 用产品语言说，就是“用户下次再来时，AI 不要失忆，也不要把整段聊天记录全塞回模型”。
pitfalls:
  - 长期记忆和聊天历史混用
  - provider配置耦合
  - 可选模块初始化遗漏
  - SDK与API边界不清
related:
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-多入口ai代理平台全景
    note: 本文聚焦独立记忆层本身如何装配与对外提供能力，对方聚焦多入口 Agent 平台如何消费统一的会话、工具与记忆能力。
capabilities:
  - 独立记忆层与主聊天链路解耦
  - Provider 工厂驱动的可插拔后端装配
  - SDK、REST API、OpenMemory 三层边界拆分
created: 2026-04-20
complexity: ⭐⭐⭐⭐
---

## 业务背景

`mem0` 解决的不是“把聊天记录存下来”这么简单，而是一个更具体的业务问题：

1. AI 应用需要跨轮次记住用户偏好、身份事实、工作上下文。
2. 这些内容不能和原始聊天 transcript 混在一起，否则召回会越来越脏。
3. 业务方不想自己拼一套“事实提取 + 向量写库 + 更新冲突处理 + 删除审计”的底座。
4. 同一套记忆能力还要能被 Python SDK、TypeScript SDK、REST API、OpenMemory 服务统一复用。

所以 `mem0` 的定位不是“又一个向量库封装”，而是把 **长期记忆** 做成独立基础设施：

- 写入侧负责从自然语言里抽取可持久化事实。
- 读取侧负责按作用域召回与当前问题最相关的记忆。
- 底层负责把 LLM、Embedder、Vector Store、Graph Store、Reranker、SQLite 审计历史拼成一条稳定链路。

## 业务规则与数据设计

### 核心运行对象

`Memory` 是 OSS 版的主入口，它围绕 `MemoryConfig` 装配出整套运行时对象：

- `llm`
  - 负责事实提取、冲突决策、更新方案生成。
- `embedding_model`
  - 负责把查询和记忆文本转成向量。
- `vector_store`
  - 负责真正存储 memory item，并提供 `search/get/list/update/delete` 等能力。
- `graph`
  - 可选模块，负责补充实体关系检索。
- `reranker`
  - 可选模块，只在语义搜索后对候选结果重排。
- `db`
  - `SQLiteManager`，记录单条记忆的审计时间线。

### 记忆项的业务字段

从 `get` / `get_all` / `search` 的返回结构可以还原出单条记忆的核心字段：

- `id`
  - memory 的唯一标识。
- `memory`
  - 真实可读的记忆文本。
- `hash`
  - 当前记忆内容的哈希，用于标识内容版本。
- `created_at`
  - 首次创建时间。
- `updated_at`
  - 最近一次修改时间。
- `user_id` / `agent_id` / `run_id`
  - 作用域隔离主键，会被提升到顶层返回。
- `actor_id` / `role`
  - 参与者维度信息，也会被提升到顶层。
- `metadata`
  - 其余自定义元数据。

### 三层边界

`mem0` 不是只有一个 Python 类，而是三层边界分开的：

1. **Python OSS / TypeScript OSS**
   - 直接实例化 `Memory`。
   - 应用自己决定配置哪个 LLM、向量库、图库、重排器。
2. **REST API / OpenMemory**
   - 把 `Memory` 封装成 HTTP 服务。
   - 让非 Python 进程也能通过统一接口调用记忆能力。
3. **Platform 层参数扩展**
   - 例如 `app_id`、`includes`、`excludes`、`custom_categories` 这类字段更多出现在服务层 API，而不是 OSS `Memory` 的核心隔离键里。

## 完整实现流程

```mermaid
graph TD
    A[应用创建 MemoryConfig] --> B[Memory.from_config]
    B --> C[_process_config]
    C --> D[EmbedderFactory.create]
    C --> E[VectorStoreFactory.create]
    C --> F[LlmFactory.create]
    C --> G[SQLiteManager]
    C --> H[RerankerFactory.create 可选]
    C --> I[GraphStoreFactory.create 可选]

    J[add] --> K[_build_filters_and_metadata]
    K --> L[_add_to_vector_store]
    K --> M[_add_to_graph 可选]

    N[search] --> O[embedding_model.embed]
    O --> P[vector_store.search]
    P --> Q[reranker.rerank 可选]
    P --> R[graph.search 可选]

    S[get_all] --> T[vector_store.list]
    S --> U[graph.get_all 可选]

    V[get] --> W[vector_store.get]
    X[history] --> Y[SQLiteManager.get_history]
```

### 初始化装配主线

初始化时 `Memory` 会顺序完成这些动作：

1. 处理 `MemoryConfig`。
2. 用 `EmbedderFactory.create` 创建嵌入模型。
3. 用 `VectorStoreFactory.create` 创建向量存储。
4. 用 `LlmFactory.create` 创建 LLM。
5. 创建 `SQLiteManager` 作为 history DB。
6. 如果配置了 `reranker`，再创建 `self.reranker`。
7. 如果配置了 `graph_store.config`，再创建 `self.graph`，并把 `enable_graph` 置为 `True`。
8. 另外会单独创建一套 telemetry 向量存储，专门记录迁移/初始化事件，而不是和业务记忆共用同一个 collection。

### 运行期主链路

- 写入时：`add` 负责抽取事实、检索旧记忆、决定增删改、写向量库、记审计历史。
- 读取时：`search` 负责语义召回，`get_all` 负责按作用域列举，`get` 负责按 ID 精确取值。
- 追溯时：`history` 只查 SQLite 审计库，不重新去向量库拼历史。

## 关键代码实现

```python
class Memory:
    def __init__(self, config: MemoryConfig):
        self.config = config
        self.embedding_model = EmbedderFactory.create(...)
        self.vector_store = VectorStoreFactory.create(...)
        self.llm = LlmFactory.create(...)
        self.db = SQLiteManager(config.history_db_path)

        # 可选组件：只有配置了才初始化
        self.reranker = RerankerFactory.create(...) if config.reranker else None
        self.graph = None
        self.enable_graph = False
        if self.config.graph_store.config:
            self.graph = GraphStoreFactory.create(...)
            self.enable_graph = True
```

这段初始化有两个关键业务判断：

- `reranker` 不应该成为主链路必填项，因为很多业务只要向量召回即可。
- `graph_store` 只在需要关系检索时启用，否则写入和读取都走纯向量路径，避免给所有项目强加复杂度。

## 遇到的问题与解决过程

### 1. 长期记忆和聊天历史很容易被做成一层

很多系统直接把历史对话丢给模型，副作用很明显：

- 上下文越来越长。
- 相同事实在不同轮次出现多次。
- 用户偏好、会话状态、临时输出混在一起，召回质量越来越差。

`mem0` 的做法是把“长期记忆”抽成单独层，只保留能沉淀的事实；原始对话是否保留、怎么压缩，是应用层自己的问题。

### 2. provider 配置不是独立配置块那么简单

`_process_config` 暗含一个很实际的约束：某些向量库配置依赖嵌入维度。如果图相关配置存在、而向量存储缺少维度信息，系统会尝试从 embedder 配置补全 `embedding_model_dims`。

这说明 `llm/embedder/vector_store/graph_store` 虽然被拆成多个 provider，但并不是彼此完全独立的“盲插槽”。

### 3. graph 和 reranker 不能强制所有项目都配

这是开源记忆层最容易做过头的地方：

- 如果把 graph 变成默认必需项，轻量项目接入门槛会很高。
- 如果把 reranker 变成默认主链路，很多低成本场景会被迫承担额外推理成本。

`mem0` 的实际做法是把这两者都变成可选增强层，未配置时直接跳过分支，而不是报错阻塞整个记忆系统。

### 4. SDK 和 API 的边界如果不拆开，会把应用绑死在某种语言里

`mem0` 通过 Python OSS、TypeScript OSS、REST API/OpenMemory 分层，把“核心记忆能力”和“接入协议”拆开：

- 想嵌入应用时，用 SDK。
- 想做独立服务时，用 REST/OpenMemory。
- 想换语言时，不需要重写整套记忆逻辑。

## 可复用经验

### 1. 长期记忆应当是独立基础设施，而不是聊天链路里的附属函数

只要业务里存在“用户回来后 AI 还要记得之前事实”的需求，就应该把长期记忆从 transcript 管理里拆出去。

### 2. 可插拔架构里，真正难的是组件协同边界，不是工厂本身

工厂模式只是创建对象的外壳，真正要设计清楚的是：

- 哪些组件是主链路必需项。
- 哪些组件是增强项。
- 哪些配置之间存在隐式耦合。

### 3. 记忆层最好天然支持两种接入方式

同一套核心逻辑既能 SDK 内嵌，又能作为服务暴露，后续复用空间会大很多。

## 适用场景

- 需要用户长期偏好记忆的 AI Copilot
- 需要跨轮次跟进上下文的客服/销售助手
- 需要独立“记忆层”供多个 Agent 复用的平台型系统
- 想把记忆能力封装成 SDK + API 双形态输出的开源基础设施
