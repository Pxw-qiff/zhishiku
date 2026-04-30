---
title: mem0 多租户作用域过滤与元数据边界设计
category: 项目经验
direction: 开源项目
project: mem0
tags:
  - 多租户
  - 过滤器
  - 元数据
  - 会话隔离
  - Python
scenes:
  - 在原项目中，同一套记忆服务要同时承载多个用户、多个助手、多个运行实例，且读取和写入都不能串数据。
  - 任何做多租户 AI 助手、企业内部 Agent 平台、同用户多 Copilot 产品的系统都会遇到类似问题。
  - 用产品语言说，就是“同一个人用不同助手时，AI 记忆要分开；同一个助手在不同运行上下文里，也不能串台”。
pitfalls:
  - 把metadata误当租户主键
  - app_id层级写错
  - includes与excludes边界误判
  - 过滤条件不对称
capabilities:
  - 写入模板与查询过滤器双轨构建
  - OSS 核心字段与 Platform 扩展字段分层
  - 多租户作用域隔离最小主键约束
created: 2026-04-20
complexity: ⭐⭐⭐
---

## 业务背景

`mem0` 不是单用户单线程工具，它默认面对的是共享记忆底座：

- 同一套服务会服务多个用户。
- 一个用户下可能有多个助手。
- 一个助手下面还可能细分不同运行实例。

如果这个边界设计不清楚，最严重的问题不是“查得不准”，而是：

- A 用户看到 B 用户的记忆。
- 同一用户的不同助手互相污染。
- 某次临时运行写进去的事实，被长期助手错误继承。

所以 `mem0` 在 OSS 核心里，把作用域问题收敛到 `_build_filters_and_metadata` 上，让“写入属于谁”和“读取查谁的数据”始终走同一套规则。

## 业务规则与数据设计

### OSS 核心隔离字段

在 Python OSS `Memory` 里，真正进入 `_build_filters_and_metadata`、同时参与写入模板和查询过滤器的核心字段是：

- `user_id`
- `agent_id`
- `run_id`
- `metadata`
- `input_filters`

此外还有一个查询侧字段：

- `actor_id`
  - 只会进入 `effective_query_filters`
  - 不会进入写入模板

### 双轨输出

`_build_filters_and_metadata` 实际会产出两份东西：

#### `base_metadata_template`

用于写入时附着到 memory item 上，典型内容包括：

- `user_id`
- `agent_id`
- `run_id`
- 用户传入的 `metadata`

#### `effective_query_filters`

用于读取和旧记忆检索，典型内容包括：

- `user_id`
- `agent_id`
- `run_id`
- `actor_id`
- 额外输入的 `filters`

这意味着 `mem0` 不是简单把 metadata 原样存起来，而是明确区分：

- 哪些字段是**租户/会话边界**
- 哪些字段只是**附加描述信息**

### 哪些字段不属于 OSS 核心隔离主键

根据源码边界，下面这些字段更偏向 Platform / REST API 层，而不是 OSS `Memory` 的核心过滤主键：

- `app_id`
  - 主要出现在 Platform API / `MemoryClient` 这层
  - 不是 Python OSS `_build_filters_and_metadata` 的直接参数
- `includes`
- `excludes`
- `custom_categories`

其中：

- `includes` / `excludes` 更偏向“提取哪些偏好”或“排除哪些偏好”的上层 API 语义
- `custom_categories` 更偏向记忆组织或服务层能力增强
- 它们不应该被误写成 OSS 内部最核心的租户隔离键

## 完整实现流程

```mermaid
graph TD
    A[add/search/get_all] --> B[_build_filters_and_metadata]
    B --> C[base_metadata_template]
    B --> D[effective_query_filters]
    C --> E[写入 memory payload]
    D --> F[旧记忆搜索]
    D --> G[search/get_all 读取过滤]
    H[Platform 层参数] --> I[app_id/includes/excludes/custom_categories]
    I --> J[服务层扩展能力]
```

### 规则 1：至少要给一个作用域主键

无论是写入还是读取，`user_id`、`agent_id`、`run_id` 至少要给一个。

这是 `mem0` 的最小安全约束。没有这个约束，系统就无法判断你到底在谁的命名空间里操作记忆。

### 规则 2：写入和读取必须共享同一套作用域定义

`add` 里既要用 `_build_filters_and_metadata` 构建写入元数据，又要立刻拿同一组过滤条件去搜索旧记忆。

这件事的意义很大：

- 如果写入用一套边界、旧记忆搜索用另一套边界，更新决策一定会错。
- 例如你在 `agent_id=A` 下写入，却去 `user_id=U` 的全局范围里搜索旧记忆，就很可能把另一个助手的记忆误更新掉。

### 规则 3：附加 metadata 不是租户主键

`metadata` 的职责是补充描述，不是替代 `user_id/agent_id/run_id`。

如果业务方把“租户隔离”完全压到自定义 metadata 上：

- 约束不统一
- 不同接口容易忘传
- 检索和写入很难做到一致

所以 `mem0` 把租户边界键单独收口，而不是把所有责任都丢给业务自定义 metadata。

## 关键代码实现

```python
def _build_filters_and_metadata(
    self,
    user_id=None,
    agent_id=None,
    run_id=None,
    metadata=None,
    input_filters=None,
    actor_id=None,
):
    base_metadata_template = {}
    effective_query_filters = dict(input_filters or {})

    # 这些字段既影响写入归属，也影响读取隔离
    if user_id:
        base_metadata_template["user_id"] = user_id
        effective_query_filters["user_id"] = user_id
    if agent_id:
        base_metadata_template["agent_id"] = agent_id
        effective_query_filters["agent_id"] = agent_id
    if run_id:
        base_metadata_template["run_id"] = run_id
        effective_query_filters["run_id"] = run_id

    # actor_id 只参与查询侧过滤
    if actor_id:
        effective_query_filters["actor_id"] = actor_id

    # 自定义 metadata 原样并入写入模板
    if metadata:
        base_metadata_template.update(metadata)

    return effective_query_filters, base_metadata_template
```

这段逻辑最关键的地方不是代码本身，而是它把边界拆成了三层：

- **作用域主键**：`user_id/agent_id/run_id`
- **查询补充条件**：`actor_id/input_filters`
- **附加描述元数据**：`metadata`

## 遇到的问题与解决过程

### 1. 很多人会把 `metadata` 误当成租户隔离主键

这是最常见的接入误区。

如果把类似 `tenant_id` 只塞进 metadata，而不走统一的作用域主键：

- 某些读取接口忘传这个 metadata 条件就会串数据
- 旧记忆搜索和正式读取也容易用不同条件
- 上层服务会越来越依赖“记得把某个自定义 key 带上”

`mem0` 的思路是把作用域主键收敛成显式字段，而不是让租户隔离隐含在 metadata 里。

### 2. 很容易把 `app_id` 写进 OSS 核心文档里

`app_id` 的确是 mem0 体系里常见字段，但它更属于 Platform / REST API 层的扩展会话范围，不应和 Python OSS `_build_filters_and_metadata` 的核心参数混写。

如果不区分这层边界，接入方会误以为 Python OSS `Memory` 原生就以 `app_id` 为隔离主键，结果落地时配置和调用都写偏。

### 3. `includes/excludes/custom_categories` 更像服务层能力，而不是底层隔离键

这些字段容易让人误以为它们属于“查询过滤”。

但从源码边界看，它们更偏向：

- 提取偏好时的约束
- 记忆组织时的上层提示
- API 层扩展能力

而不是 OSS 核心里和 `user_id/agent_id/run_id` 同等级的隔离主键。

### 4. 过滤条件不对称会直接污染更新链路

`add` 不是只写入，它还要先搜索旧记忆再判断更新动作。

这意味着只要作用域过滤不对称，就会出现：

- 新记忆写在 A 范围里
- 旧记忆却从 B 范围里被搜出来
- 最终更新到了错误对象

所以 `_build_filters_and_metadata` 的价值不只是“少写几行代码”，而是强制读写共用同一套边界规则。

## 可复用经验

### 1. 多租户系统要把“归属主键”和“附加 metadata”拆开

只要两者混在一起，迟早会出现查询条件忘传、更新范围错位的问题。

### 2. 同一个 builder 同时服务写入模板和查询过滤器，能显著降低串数据概率

特别适合“写入前要先查旧数据”的场景。

### 3. SDK 核心字段和服务层扩展字段必须分层定义

否则接入方看一眼 API 文档，很容易把并不属于底层主键的字段当成必需隔离条件。

## 适用场景

- 多租户 AI 记忆系统
- 同用户多助手协作平台
- 需要严格作用域隔离的企业 Agent 底座
- 既提供 SDK 又提供服务端 API 的基础设施项目
