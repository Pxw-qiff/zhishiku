---
title: mem0 记忆历史审计与变更追踪
category: 项目经验
direction: 开源项目
project: mem0
tags:
  - SQLite
  - 审计日志
  - 历史追踪
  - 变更回放
  - Python
scenes:
  - 在原项目中，LLM 会自动改写记忆，因此系统必须能回答“哪条 memory 在什么时候被谁改成了现在这样”。
  - 任何需要 AI 自动维护用户资料、偏好、知识卡片、画像信息的系统，都需要可回放的条目级审计能力。
  - 用产品语言说，就是“AI 自己改过的数据要能查账，出错时能看到旧值、新值和操作时间线”。
pitfalls:
  - 删除前快照缺失
  - 新旧值不完整
  - 只看当前状态无法追责
  - 会话历史与条目审计混淆
related:
  - type: 互补方案
    doc: 架构设计/系统设计/jsonl-会话持久化与状态恢复
    note: 本文聚焦单条 memory 的 ADD/UPDATE/DELETE 审计时间线，对方聚焦会话级 transcript 的 append-only 持久化与恢复。
capabilities:
  - 条目级审计表记录新旧值与事件类型
  - 向量状态与 SQLite 历史同步落地
  - 通过 history(memory_id) 回放单条记忆时间线
created: 2026-04-20
complexity: ⭐⭐⭐
---

## 业务背景

`mem0` 的 memory 不是人工后台一条条改的，而是 LLM 驱动自动增删改。这会带来一个很现实的问题：

- 如果记忆写错了，怎么知道是哪次写入造成的？
- 如果某条偏好被覆盖了，旧值还能不能找回来？
- 如果业务方质疑“系统怎么把用户偏好改成这样”，后台有没有证据链？

所以 `mem0` 没有把“当前向量库里有什么”当成全部真相，而是另外维护了一套 **SQLite 审计历史**，专门记录每条 memory 的变更时间线。

## 业务规则与数据设计

### history 表关注的是“单条 memory 的生命周期”

`SQLiteManager` 记录的不是整段会话 transcript，而是围绕某一条 `memory_id` 的操作流水。

核心字段包括：

- `id`
  - 历史记录自己的主键。
- `memory_id`
  - 被追踪的记忆主键。
- `old_memory`
  - 变更前的值。
- `new_memory`
  - 变更后的值。
- `event`
  - `ADD` / `UPDATE` / `DELETE`
- `created_at`
  - 这条历史的创建时间。
- `updated_at`
  - 更新时间。
- `is_deleted`
  - 当前动作是否把记忆标记为删除。
- `actor_id`
  - 谁触发了这次操作。
- `role`
  - 参与者角色。

### 审计表和向量库的职责分工

- **向量库**
  - 保存“当前生效状态”。
- **SQLite history**
  - 保存“这个状态是怎么变成现在的”。

两者解决的问题完全不同：

- 没有向量库，系统不能召回当前记忆。
- 没有 history，系统就只能看到结果，看不到过程。

## 完整实现流程

```mermaid
graph TD
    A[Memory.add / update / delete] --> B{事件类型}
    B -->|ADD| C[_create_memory]
    B -->|UPDATE| D[_update_memory]
    B -->|DELETE| E[_delete_memory]
    C --> F[vector_store.insert]
    D --> G[vector_store.update]
    E --> H[vector_store.delete]
    F --> I[db.add_history]
    G --> I
    H --> I
    J[history(memory_id)] --> K[SQLiteManager.get_history]
    K --> L[按时间线返回审计记录]
```

### 写入阶段怎么记历史

#### `ADD`

当 `Memory.add` 经过冲突决策判定为 `ADD` 时：

1. `_create_memory` 生成新的 `memory_id`
2. 把记忆文本嵌入后插入向量库
3. 调用 `self.db.add_history(...)`
4. 记录本次新增事件

此时的业务重点是：**新增不仅要让它可查，还要让它未来可追溯。**

#### `UPDATE`

当判定为 `UPDATE` 时：

1. 先通过 `memory_id` 找到旧对象
2. 用新文本生成新向量
3. 更新向量库里的当前状态
4. 同时把旧值、新值和事件类型写入 SQLite

这样做的价值是：就算当前向量库里只剩新值，审计库里依然保留“它原来是什么”。

#### `DELETE`

当判定为 `DELETE` 时：

1. 先找到目标 `memory_id`
2. 从向量库移除当前项
3. 仍然调用 `add_history`
4. 在审计记录里把删除前的值保存下来，并标记删除事件

这一步特别关键，因为一旦向量库删掉，**旧值唯一还能回看的地方就是 history**。

## 关键代码实现

```python
class SQLiteManager:
    def add_history(
        self,
        memory_id,
        old_memory=None,
        new_memory=None,
        event=None,
        is_deleted=0,
        actor_id=None,
        role=None,
    ):
        # 把单条 memory 的前后状态写进 SQLite
        ...

    def get_history(self, memory_id):
        # 按时间线取回指定 memory_id 的所有变更记录
        ...
```

```python
def _create_memory(...):
    self.vector_store.insert(...)
    self.db.add_history(
        memory_id=memory_id,
        old_memory=None,
        new_memory=memory_text,
        event="ADD",
    )


def _update_memory(...):
    self.vector_store.update(...)
    self.db.add_history(
        memory_id=memory_id,
        old_memory=previous_text,
        new_memory=new_text,
        event="UPDATE",
    )


def _delete_memory(...):
    self.vector_store.delete(...)
    self.db.add_history(
        memory_id=memory_id,
        old_memory=previous_text,
        new_memory=None,
        event="DELETE",
        is_deleted=1,
    )
```

从业务角度看，这条链路确保的是：

- 当前状态只存一份
- 但历史变更不会因为当前状态变化而丢失

## 遇到的问题与解决过程

### 1. 只存当前状态，出了错根本没法追责

如果系统只保留当前向量记录，一旦记忆被改写：

- 旧值彻底消失
- 无法知道是新增、更新还是删除造成的问题
- 也无法解释“为什么现在是这个值”

`mem0` 通过 SQLite history 把“过程”独立保存下来，解决的是可追责问题，而不是检索问题。

### 2. 删除动作最容易把证据一并删掉

很多系统删数据时只删主存储，不留删除前快照。

这会导致：

- 你知道有东西没了
- 但不知道删掉的到底是什么

`mem0` 在 `DELETE` 里仍然写 history，就是为了把删除前内容保留下来。

### 3. 审计历史和会话 transcript 很容易被混成一套东西

这两类数据的粒度不同：

- transcript 记录的是整段交互过程
- history 记录的是某一条 memory 的状态变化

如果混成一套：

- 查询会很重
- 审计语义不清
- 很难直接回答“这条 memory 的旧值是什么”

### 4. 自动改写场景下，新旧值字段必须完整

因为更新动作是 LLM 驱动的，排查误更新时最需要的是：

- 旧值
- 新值
- 事件类型
- 时间点

少任何一个字段，审计价值都会大幅下降。

## 可复用经验

### 1. AI 自动改写的数据，必须做条目级审计

只看当前状态，不足以支撑排错、合规和回滚分析。

### 2. 审计库不应该和主检索库承担同一职责

主检索库要优化读取性能，审计库要优化过程追溯。把两者混在一起，通常两头都做不好。

### 3. 删除动作也要写历史，而不是只写成功日志

只有这样，系统才能在“对象已经不存在”的情况下，仍然回看它被删前的真实值。

## 适用场景

- LLM 自动维护用户偏好的记忆系统
- 自动化知识卡片/画像更新服务
- 需要审计 AI 改写结果的企业系统
- 需要解释“为什么当前用户画像变成这样”的 AI 产品
