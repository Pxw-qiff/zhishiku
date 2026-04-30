---
title: claw-code worker boot 信任门可观测与提示恢复
category: 项目经验
direction: 开源项目
project: claw-code
tags:
  - worker状态机
  - 可观测性
  - trust gate
  - 提示恢复
  - 状态落盘
scenes:
  - 自治编码 worker 启动后，外部编排器需要知道它到底是卡在信任确认、已可接收 prompt，还是已经开始运行。
  - REPL 或 one-shot prompt 背后存在实际 worker 生命周期，系统需要对误投提示、无证据超时和 transport 异常做区分，而不是统一报“启动失败”。
  - 本地 CLI 工具没有额外 HTTP 控制面时，仍然需要给 orchestrator 暴露稳定、低门槛的状态观测接口。
pitfalls:
  - trust prompt 未识别导致卡死
  - prompt 发到了错误目标
  - startup no evidence 无法定位根因
  - 只知道进程存活但不知道是否 ready for prompt
related:
  - type: 上下游
    doc: 项目经验/开源项目/claw-code/claw-code-自治编码cli项目全景与控制面分层
    note: 对方先交代 claw-code 的整体控制面和运行时职责，本文继续展开 worker 启动状态机、状态落盘和异常恢复这条执行面闭环。
  - type: 互补方案
    doc: 架构设计/系统设计/远程控制架构/bridge-远程控制系统设计
    note: 本文聚焦本地 CLI worker 如何通过文件观测面暴露运行状态，对方聚焦远程控制系统如何通过网络通道和会话桥建立外部控制面。
  - type: 互补方案
    doc: AI知识/AI应用开发/CLI代理系统/queryengine-对话循环架构实现
    note: 本文处理对话开始前的 worker 就绪、信任门和提示恢复，对方处理进入主循环后的模型调用、工具执行和上下文管理。
capabilities:
  - 基于文件的本地 worker 可观测面设计
  - 启动状态机与 trust gate 检测
  - prompt misdelivery 分类与恢复策略
created: 2026-04-23
complexity: ⭐⭐⭐⭐
---

## 业务背景

很多 CLI Agent 项目在“启动 worker”这件事上会有一个误区：只要子进程起来了，就默认系统可用了。

但 `claw-code` 在 `runtime/src/worker_boot.rs` 里显然不是这么看待的。它关心的是：

1. worker 是不是还在 `spawning`。
2. 是否出现了需要用户确认的 trust prompt。
3. 是否已经真正进入 `ready_for_prompt`。
4. prompt 有没有发错 pane、发到 shell 或错误任务里。
5. 启动超时时，到底是 transport 死了、worker 崩了、提示没被接受，还是根本没有收集到足够证据。

这说明 `claw-code` 的 worker boot 不是“开个终端然后发提示词”，而是一套**启动控制面状态机**。

## 业务规则与数据设计

### 1. worker 状态不是二元成功/失败，而是完整生命周期

`worker_boot.rs` 定义的 `WorkerStatus` 包含：

- `Spawning`
- `TrustRequired`
- `ReadyForPrompt`
- `Running`
- `Finished`
- `Failed`

这套状态的业务含义很明确：

- `Spawning`
  - 还在建立工作环境，不能贸然发送任务。
- `TrustRequired`
  - 终端里出现了“是否信任该目录”的门槛，系统不能假设它会自动过去。
- `ReadyForPrompt`
  - 这是最关键的就绪信号，意味着外部控制层可以安全地下发 prompt。
- `Running`
  - prompt 已被接受并开始执行。
- `Finished` / `Failed`
  - 任务生命周期已经收敛。

这比“alive / dead”有更强的编排价值。

### 2. 失败原因被拆成可分类对象，而不是统一错误字符串

`WorkerFailureKind` 至少区分了这些失败类型：

- `TrustGate`
- `PromptDelivery`
- `Protocol`
- `Provider`
- `StartupNoEvidence`

并且 `StartupFailureClassification` 还进一步区分：

- `TrustRequired`
- `PromptMisdelivery`
- `PromptAcceptanceTimeout`
- `TransportDead`
- `WorkerCrashed`
- `Unknown`

这意味着 `claw-code` 在做的不是“报错”，而是**把启动失败还原成可操作的诊断分类**。

### 3. worker 事件流是第一等数据，而不是调试日志

`WorkerEventKind` 包括：

- `Spawning`
- `TrustRequired`
- `TrustResolved`
- `ReadyForPrompt`
- `PromptMisdelivery`
- `PromptReplayArmed`
- `Running`
- `Restarted`
- `Finished`
- `Failed`
- `StartupNoEvidence`

`push_event()` 每次推事件时会同时：

- 更新 `worker.updated_at`
- 更新 `worker.status`
- 向 `worker.events` 追加事件
- 调用 `emit_state_file(worker)`

也就是说，对外可观测面不是从日志里二次推断出来的，而是直接由**事件写状态快照**驱动。

### 4. `.claw/worker-state.json` 是本地控制面的关键边界

`emit_state_file(worker)` 的注释写得很直接：

- 当前 worker 状态会写到 `<cwd>/.claw/worker-state.json`
- 外部观察者通过轮询这个文件获知状态
- 不需要给 CLI 二进制再单独暴露 HTTP route

快照至少包含这些字段：

- `worker_id`
- `status`
- `is_ready`
- `trust_gate_cleared`
- `prompt_in_flight`
- `last_event`
- `updated_at`
- `seconds_since_update`

这是一个非常实用的本地编排设计：

- REPL/CLI 内部继续走终端交互。
- 外部控制器只要会读文件，就能知道 worker 是否卡住。
- `seconds_since_update` 直接服务“僵死检测”，外部不用自己再算 epoch 差值。

## 完整实现流程

```mermaid
graph TD
    A[创建 Worker] --> B[状态=Spawning]
    B --> C[push_event]
    C --> D[emit_state_file 写入 .claw/worker-state.json]

    D --> E{检测屏幕内容}
    E -->|trust prompt| F[状态=TrustRequired]
    E -->|ready cue| G[状态=ReadyForPrompt]
    E -->|running cue| H[状态=Running]
    E -->|wrong target| I[PromptMisdelivery]

    I --> J[arm replay prompt]
    J --> K[PromptReplayArmed]
    K --> H

    E -->|timeout无证据| L[StartupNoEvidence]
    L --> M[分类为TrustRequired或TransportDead等]
    M --> N[状态=Failed]
```

## 关键代码实现

### 1. 事件推进即状态落盘

`push_event()` 的关键逻辑可以概括成：

```rust
fn push_event(worker: &mut Worker, kind: WorkerEventKind, status: WorkerStatus, ...) {
    worker.updated_at = timestamp;
    worker.status = status;
    worker.events.push(...);
    emit_state_file(worker);
}
```

这里最重要的设计点不是“把事件塞进数组”，而是**每次状态推进都立即刷新外部快照**。

这样做有两个直接收益：

1. 外部系统不必读取完整 event log 才知道当前状态。
2. 观测数据天然和内部状态机同步，不需要再做异步投影。

### 2. 状态文件采用临时文件再 rename

`emit_state_file()` 的写法是：

- 先创建 `.claw/`
- 写 `worker-state.json.tmp`
- 再 `rename` 到 `worker-state.json`

这代表它考虑了观测面的一致性：

- 外部轮询器尽量不会读到半截 JSON。
- 失败时最多保留旧快照，不会把主状态文件写坏。

### 3. trust prompt、ready cue、running cue 都靠显式检测

代码里有专门的检测函数：

- `detect_trust_prompt()`
- `detect_ready_for_prompt()`
- `detect_running_cue()`

而且 `detect_ready_for_prompt()` 还特意排除了 shell prompt，例如：

- 行尾是 `$` / `%` / `#`
- 或者整行本身看起来像 shell 提示符

这说明 `claw-code` 不把“屏幕上有个 `>`”简单当成 ready，而是尽量区分：

- 真正的 agent 输入提示
- 普通 shell prompt

### 4. prompt misdelivery 不是直接失败，而是尝试恢复

从 `WorkerEventKind::PromptMisdelivery` 和 `PromptReplayArmed` 可以看出，系统识别到 prompt 发错目标后，并不是立即把整个 worker 判死，而是：

- 记录观测到的目标类型
- 标记 recovery armed
- 预备 replay prompt

这是一种很接近真实终端环境的问题建模：

- 终端交互天然脆弱，误投是现实问题。
- 一次误投不代表 worker 整体不可用。
- 如果能确定是错 target，就应该优先恢复，而不是要求用户整轮重来。

## 遇到的问题与解决过程

### 1. “进程活着”不代表“可以接 prompt”

如果外部 orchestrator 只知道子进程还活着，就会在两个场景里做错决策：

- trust gate 还没过，就开始发任务。
- 终端仍在 shell prompt，误以为 agent 已 ready。

`claw-code` 的解决方式是显式增加 `ReadyForPrompt` 和 `TrustRequired` 等状态，并把它们投影到状态文件。

### 2. 本地工具不一定适合再开一层 HTTP 控制面

对 CLI 产品来说，再加一个本地守护进程和 HTTP 接口，部署复杂度和安全面都会上升。

`claw-code` 选择文件观测面：

- 成本低
- 跨脚本语言好接
- 对本地编排器足够用
- 不需要让主二进制额外暴露监听端口

### 3. 启动失败如果只有一条字符串，排查基本无效

`StartupNoEvidence` 再加 `StartupFailureClassification` 的做法，本质是在回答：

- 这是信任门没过？
- 还是 prompt 没被接受？
- 还是 transport 死了？
- 还是 worker 直接崩了？

这能显著降低“看似同一种失败，实际根因完全不同”的排查成本。

## 可复用经验

### 1. 本地 Agent 的外部观测面不一定非得是 HTTP

如果控制面只需要读状态、不需要复杂双向调用，直接投影到稳定文件往往更省事。

### 2. worker 启动阶段应该单独建模，而不是混进主对话循环

trust gate、ready handshake、prompt acceptance、误投恢复，本质上都发生在正式执行前。把这部分单独建模，才能避免主循环承担过多异常分支。

### 3. 终端自动化必须考虑误投恢复

真实终端环境里，prompt 发错 pane、打到 shell、打到错误任务都很常见。只做“失败退出”是不够的，最好像 `claw-code` 一样把误投分类成可恢复事件。

## 总结

`claw-code` 的 `worker boot` 价值在于：它把最容易被忽视的“启动前半分钟”做成了清晰的状态机、事件流和文件观测面。这样外部编排器才能知道 worker 到底是未准备好、需要人工信任、已经 ready，还是发生了可恢复的 prompt misdelivery。
