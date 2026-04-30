---
title: ask-ct长轮询任务投递与可靠消息补偿
category: 项目经验
direction: AI项目
project: ask-ct
tags:
  - HTTP长轮询
  - 消息投递
  - Express
  - SQLite事务
  - 可靠性
scenes:
  - AI执行器通过curl持续领取任务
  - 本地消息队列避免重复消费与消息丢失
  - 客户端断线后恢复未送达任务
pitfalls:
  - 已读标记过早导致消息被吞
  - 客户端断开后仍尝试写响应
  - 多轮询并发下消息领取竞态
related:
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-项目全景与双通道通信架构
    note: 对方解释 ask-ct 的整体双通道设计，本文专门展开数据面任务投递与长轮询可靠性
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-SQLite单机一致性与消息事务补偿
    note: 本文聚焦长轮询协议和消息生命周期，对方专门展开底层文件锁、reload 与事务细节
capabilities:
  - 长轮询 at-least-once 投递补偿
  - 客户端断线检测与消息回滚
  - 动态轮询间隔退避
created: 2026-04-18
complexity: ⭐⭐⭐⭐
---

## 业务背景

`ask-ct` 里的任务执行者不是插件本身，而是一个外部 AI 执行器。这个执行器的运行方式非常简单：

- 它拿到插件生成的提示词；
- 按固定命令不断 `curl` 本地接口；
- 收到任务就执行；
- 收到等待就继续轮询；
- 收到结束就停掉整条对话。

这个场景和一般的“服务端异步任务轮询”不同，它有几个特殊限制：

1. **执行器是外部进程**，插件不能直接调用它。
2. **执行器可能随时断线**，例如用户中断、终端关闭、AI agent 重启、网络波动。
3. **插件是单机本地工具**，不希望再引入 Redis、MQ、远程任务中心。
4. **一条任务丢了就是真的丢了**，因为上游只有本地消息表这一份任务源。

因此项目要解决的核心不是“怎么轮询”，而是：

> **怎么在本地长轮询模型下，把任务尽量可靠地送到外部执行器。**

## 协议设计

## 固定轮询命令

对话创建后，`ConversationService.generatePrompt()` 会把固定命令写进提示词：

```bash
curl -s http://localhost:{port}/api/conversations/{conversationId}/poll?timeout=3600
```

并且在提示词里明确约束：

1. 命令不能改
2. 必须阻塞等待完整响应
3. 不能后台挂起后再反复查状态

这不是单纯的“提示词强调”，而是协议的一部分。因为服务端就是按长连接阻塞等待来设计的。

## 响应结构

长轮询接口返回固定结构：

```json
{
  "type": "task|waiting|end|error",
  "should_continue": true,
  "user_instruction": "...",
  "image_paths": []
}
```

业务语义如下：

### `task`

- 表示取到了任务
- 执行器应立刻执行 `user_instruction`
- 执行完成后继续下一轮轮询

### `waiting`

- 表示当前暂无任务
- 不是异常
- 执行器保持继续轮询即可

### `end`

- 表示对话结束
- `should_continue=false`
- 执行器应停止这条对话的轮询

### `error`

- 服务端异常兜底
- 仍然保留 `should_continue=true`
- 防止一次内部异常把执行器整条链路打死

## 为什么不能用简单“查未读 → 标已读”

如果消息投递只写成下面这种顺序：

```text
查到第一条未读消息
↓
更新 is_read = 1
↓
把消息返回给客户端
```

看上去没问题，但存在一个致命时间窗：

```text
消息已被标记已读
↓
客户端在收到响应前断线
↓
服务端这次响应没送达
↓
消息已经不再是未读
↓
下一轮也不会再被取到
```

这就会造成 **消息永久丢失**。

对于 `ask-ct` 来说，这种问题非常真实，因为客户端是外部执行器，它不是受控浏览器页面，而是更容易断的本地 agent / 终端进程。

## 当前实现的核心思路

项目没有追求 exactly-once，而是明确落在 **at-least-once** 语义：

- 消息可能重复送达一次
- 但不能因为断线被静默吞掉

这是更符合本地单机工具成本的选择。

## 关键模块分工

## 1. `PollServerManager.startExpressServer()`

它会启动本地 Express 服务，并注册：

- `/api/health`
- `/api/conversations/:conversationId/poll`

在 `poll` 路由里做三件关键事：

1. 校验 `messageService` 已初始化
2. 监听 `req.close` / `res.close`
3. 把 `aborted` 回调传给 `messageService.pollMessages()`

也就是说，**断线检测不在数据库层，也不在前端层，而是在 HTTP 边界层完成。**

## 2. `MessageService.pollMessages()`

这里是真正的长轮询主循环：

- 记录开始时间
- 循环检测超时
- 每次尝试原子领取一条未读消息
- 若无消息，按动态间隔 sleep
- 若客户端断线，立即退出
- 若取到消息后才断线，则回滚已读状态

## 3. `DatabaseService.getAndMarkFirstUnreadMessage()`

数据库层负责最关键的原子动作：

```text
BEGIN IMMEDIATE TRANSACTION
↓
SELECT 第一条未读消息
↓
UPDATE 该消息为已读
↓
COMMIT
```

这样可以保证：

- 多个轮询请求不会同时领到同一条消息
- “查询 + 标记已读”不会被拆成两个竞态动作

## 4. `DatabaseService.markMessageUnread()`

这是补偿机制的关键接口：

- 不参与常规投递流程
- 只在“消息已领取但响应未送达”时触发
- 失败只记日志，不污染主轮询链路

## 完整投递链路

## 链路1：发送消息

```text
用户在 WebView 输入任务
↓
WebViewAPI.sendMessage
↓
MessageService.sendMessage
↓
DatabaseService.addMessage(type=task)
↓
消息持久化到 messages 表，is_read=0
```

## 链路2：执行器轮询领取任务

```text
执行器 curl /poll
↓
PollServerManager 路由建立连接
↓
注册 req/res close 事件
↓
MessageService.pollMessages 开始循环
↓
DatabaseService.getAndMarkFirstUnreadMessage 原子领取消息
↓
若客户端仍在线，返回 task
```

## 链路3：客户端断线补偿

```text
执行器在服务端取到消息后断线
↓
req/res close 触发，aborted=true
↓
pollMessages 发现消息未真正送达
↓
DatabaseService.markMessageUnread(messageId)
↓
消息恢复为未读
↓
下次重连还能继续领取
```

## `pollMessages()` 的细节设计

## 1. 先检查断线，再决定是否继续轮询

每次循环一开始就先看 `isAborted()`：

- 如果客户端已断开，就直接返回 `waiting`
- 不再尝试抢占未读消息

这样可以避免“明明连接都没了，还继续领任务”的情况。

## 2. 动态轮询间隔

项目没有把轮询间隔固定死，而是做了渐进退避：

- 初始 `200ms`
- 无消息时逐步上升
- 最大 `1000ms`
- 一旦取到消息，再重置回 `200ms`

这样兼顾了两个目标：

- 新任务出现时响应够快
- 没任务时 CPU 占用不过高

## 3. 取到消息后再次检查断线

这是整个补偿逻辑最关键的一步：

```text
原子领取消息成功
↓
再次检查 isAborted()
↓
若已断线，则回滚为未读
↓
返回 waiting，不返回 task
```

如果没有这一层“二次检查”，消息仍然可能在已读后丢失。

## 4. 异常场景继续兜底

轮询过程中如果数据库或其他内部逻辑异常：

- 先记错误日志
- sleep 1 秒后继续尝试
- 而不是立刻让执行器整条链路失败退出

这种策略更符合外部执行器的长期监听模型。

## 为什么是 at-least-once，而不是 exactly-once

要做到 exactly-once，需要更重的确认机制，例如：

- 服务端生成投递 ID
- 客户端回执 ACK
- 服务端收到 ACK 后再确认删除/已读
- 还要处理 ACK 丢失、重试去重等细节

对于 `ask-ct` 这种本地插件工具来说，这个代价过高。

所以项目选择：

- **先保证不丢**
- **允许偶发重投**

这是更现实的工程折中。

## 为什么要做动态端口

`PollServerManager.start()` 启动服务时：

1. 优先尝试固定端口
2. 如果被占用，再随机挑可用端口
3. 启动成功后，把真实端口回传给 `ConversationService` 和前端

这样解决了两个问题：

- 用户机器上固定端口可能被其他程序占用
- 每个新对话生成提示词时，必须使用最终生效端口，而不是假定端口

这也是为什么 `ConversationService.generatePrompt()` 必须依赖当前动态端口，而不能写死配置值。

## 和一般异步任务轮询系统的区别

和常见“服务端后台轮询上游任务状态”的模式相比，`ask-ct` 的轮询更像是 **本地任务投递协议**：

- 不是去查第三方任务完成没完成
- 而是把本地消息表里的任务送给执行器
- 关注点不是状态同步，而是消息别丢

因此它的关键问题也不同：

- `MindAPI/异步任务轮询与状态同步` 关注 CAS 状态覆盖、超时退款、轮询资源消耗
- `ask-ct` 关注断线回滚、原子领取、单机多窗口一致性、Prompt 协议固定

## 实际踩坑

## 1. 消息先标已读导致永久丢失

这是项目中最关键的真实坑点。

触发条件很常见：

- curl 被 Ctrl+C
- 外部 AI 执行器重启
- 网络隧道异常
- 服务端准备返回时客户端已关闭连接

如果没有回滚逻辑，这条任务会永久消失。

## 2. 客户端断开后仍然 `res.json()`

如果已经断线还继续写响应，Node 侧会出现：

- `Cannot set headers after they are sent`
- 或者写入失败异常

所以路由里在响应前还会检查：

- `aborted`
- `res.writableEnded`

如果连接已无效，就直接放弃写回。

## 3. 多轮询请求并发领取同一条消息

如果领取动作不是事务内完成，就会出现：

- 轮询 A 查到未读消息 X
- 轮询 B 也查到未读消息 X
- 两边都返回同一条消息

项目通过 `BEGIN IMMEDIATE TRANSACTION` + 单条领取彻底把这个窗口关掉。

## 最佳实践总结

1. **长轮询不等于 while(true) 查表**，必须把客户端断线考虑进去。
2. **原子领取和回滚补偿要配套出现**，只有事务没有回滚仍然会丢消息。
3. **本地工具也要定义可靠性语义**，这里明确选择 at-least-once，而不是假装 exactly-once。
4. **外部执行器协议必须固定**，否则排障时很难确定问题在执行器还是服务端。
5. **路由层要感知连接生命周期，数据库层负责一致性，服务层负责补偿逻辑**，三层职责不要混在一起。

## 适用场景

1. **本地 agent 任务投递**：编辑器或桌面工具把任务送给外部执行器。
2. **无需 MQ 的单机消息分发**：任务量不大，但不能接受任务静默丢失。
3. **终端 / curl / 脚本驱动的执行器协同**：执行器只会 HTTP，不接 UI 协议。
4. **需要尽量可靠而非绝对精准一次投递的工具型系统**。
