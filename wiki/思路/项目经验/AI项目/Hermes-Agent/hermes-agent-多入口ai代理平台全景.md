---
title: Hermes-Agent多入口AI代理平台全景
category: 项目经验
direction: AI项目
project: Hermes-Agent
tags:
  - AI Agent
  - 多入口架构
  - Messaging Gateway
  - ACP
  - 上下文压缩
scenes:
  - 一个 Agent 同时要服务终端、IDE、聊天平台和离线批处理任务
  - 通用 AI 助手需要在不同交互入口下保持一致行为与会话能力
  - 同一套 AI 大脑既要能在命令行里工作，也要能嵌入编辑器和聊天软件
pitfalls:
  - 多入口状态割裂
  - 长会话上下文爆炸
  - 平台适配后行为不一致
  - 工具权限在不同入口下失控
related:
  - type: 上下游
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-gateway多平台会话与授权设计
    note: 本文交代多入口统一内核，对方展开消息网关如何把多平台事件、会话与授权汇入同一 Agent。
  - type: 上下游
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-skills-hub与安全扫描机制
    note: 本文说明 Skills 是统一能力层的一部分，对方展开技能目录、Hub 分发与安全扫描闭环。
  - type: 上下游
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-会话持久化与上下文压缩闭环
    note: 本文说明长对话与跨入口恢复是平台级能力，对方展开压缩、分裂会话和持久化细节。
  - type: 上下游
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-acp编辑器协议桥接
    note: 本文说明 ACP 是其中一个入口，对方展开 IDE 请求如何桥接到核心 Agent。
  - type: 上下游
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-batch-trajectories数据生成链路
    note: 本文说明 Batch Runner 复用统一内核，对方展开批量运行、轨迹落盘和恢复机制。
  - type: 上下游
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-工具集注册与安全门禁
    note: 本文只交代工具系统在整体架构中的位置，对方展开注册表、审批与 MCP 接入细节。
  - type: 互补方案
    doc: AI知识/AI应用开发/CLI代理系统/queryengine-对话循环架构实现
    note: 本文侧重多入口统一内核，对方侧重纯 CLI 对话循环中的工具调用与压缩流程。
  - type: 同源模式
    doc: 项目经验/AI项目/ask-ct-项目全景与双通道通信架构
    note: 本文关注同一 Agent 内核在多入口中的复用，对方关注 VS Code 扩展中控制面与数据面的双通道拆分。
  - type: 互补方案
    doc: 项目经验/开源项目/mem0/mem0-开源记忆层项目全景与模块协作
    note: 本文聚焦统一 Agent 内核如何跨 CLI、IDE、Gateway 复用，对方聚焦可独立嵌入或服务化输出的记忆层如何装配和提供长期记忆能力。
  - type: 互补方案
    doc: 项目经验/开源项目/claw-code/claw-code-自治编码cli项目全景与控制面分层
    note: 本文聚焦统一 Agent 内核如何跨多入口复用，对方聚焦开源 CLI Agent 如何把 REPL、状态命令、MCP、插件和诊断入口收束到单一控制面。
capabilities:
  - 统一Agent内核复用
  - 多入口适配层设计
  - 按入口裁剪工具集与权限
  - 跨入口长会话压缩与恢复
created: 2026-04-20
updated: 2026-04-23
complexity: ⭐⭐⭐⭐
---

## 业务背景

`Hermes-Agent` 解决的不是“做一个能聊天的 CLI 工具”，而是一个更具体、更难收口的问题：

1. **同一套 Agent 能力要被多个入口复用**：
   - 本地命令行里的交互式助手
   - Web Dashboard 里的可视化管理界面
   - Telegram / Discord / Slack / WhatsApp 等消息平台里的聊天代理
   - VS Code / Zed / JetBrains 之类 IDE 里的编辑器原生代理
   - 为训练和评估服务的批量轨迹生成器
2. **不同入口的交互约束完全不同**：
   - CLI 强调实时交互、命令式操作和历史恢复
   - Messaging Gateway 强调会话隔离、授权、媒体附件和长期在线
   - ACP 强调工作区绑定、流式事件、取消和审批桥接
   - Batch Runner 强调并发、可恢复、输出统一的训练数据格式
3. **如果每个入口各自维护一套 Agent 逻辑，最终一定失控**：
   - 工具行为不一致
   - 会话格式不一致
   - 压缩与恢复策略不一致
   - 权限边界在不同入口下逐渐漂移

所以这个项目的关键设计不是“再包一个前端”或“再接一个聊天平台”，而是先把 **Agent 核心对话循环** 做成统一内核，再把 CLI、Gateway、ACP、Batch 等入口全部变成适配层。

## 核心设计决策

### 1. 用 `AIAgent` 充当唯一的对话内核

项目把核心能力集中在 `run_agent.py` 的 `AIAgent` 中，由它统一负责：

- 系统提示组装
- 模型调用
- 工具调用循环
- 上下文压缩
- 会话持久化
- Memory 刷新
- 最终消息返回

入口层不再重新实现这些逻辑，而是把自己的输入整理成 `AIAgent.run_conversation()` 能消费的形状。

### 2. 把“入口差异”收敛到适配层

不同入口只保留自己的差异职责：

- **CLI**：命令解析、交互式显示、手动 `/compress`
- **Gateway**：平台事件标准化、会话键生成、用户授权、媒体附件
- **ACP**：IDE 协议适配、工作区 `cwd` 绑定、审批桥接、流式事件回传
- **Batch Runner**：任务读取、工具集采样、并发执行、trajectory 落盘
- **Web Dashboard**：把配置和会话管理做成浏览器端入口

这种拆法让系统里只有一条“真正会思考和调用工具”的链路。

### 3. 把长对话、记忆和恢复做成平台能力而不是入口能力

Hermes 的另一个关键判断是：

- 长对话爆上下文
- 会话重启恢复
- 换模型后窗口缩小
- 多入口状态一致性

这些都不是 CLI 专属问题，也不是 Gateway 专属问题，而是平台级问题。

所以压缩器、会话数据库、JSONL transcript、`MEMORY.md` / `USER.md` 这些都放在统一后端里，让不同入口共享同一套机制。

## 系统分层

### 入口层

入口层对应真实使用场景：

- `cli.py` / `hermes_cli/*`
- `gateway/run.py` 与 `gateway/platforms/*`
- `acp_adapter/*`
- `batch_runner.py`
- `hermes_cli/web_server.py`

### 核心编排层

这一层由几个关键模块组成：

- `run_agent.py`：`AIAgent` 对话主循环
- `prompt_builder.py`：系统提示、上下文文件、技能索引拼装
- `agent/context_compressor.py`：压缩策略和摘要生成
- `model_tools.py`：把模型返回的 `tool_calls` 转成真实工具执行
- `runtime_provider.py`：运行时模型/供应商选择

### 执行与状态层

- `tools/registry.py`：工具注册表和 toolsets 过滤
- `tools/*`：文件、终端、浏览器、视觉、skills、memory、delegate 等工具
- `tools/mcp_tool.py`：MCP 工具发现与注册
- `hermes_state.py`：SQLite 会话库与 JSONL transcript 持久化
- `gateway/session.py`：Gateway 侧会话映射与会话键
- `gateway/pairing.py`：DM 配对授权状态

## 多入口是如何汇入同一条核心链路的

### CLI

CLI 直接调用 `HermesCLI.process_input()`，再进入 `AIAgent.run_conversation()`。

CLI 负责的是：

- 把用户输入包装成标准消息
- 处理 `/compress`、`--continue`、`--resume`
- 把对话结果格式化显示到终端

但它不会自行定义另一套会话/压缩/工具逻辑。

### Messaging Gateway

Gateway 从不同平台接收原始事件，再统一成 `MessageEvent`，接着在 `GatewayRunner._handle_message()` 中：

1. 做授权检查
2. 识别斜杠命令
3. 构建会话键
4. 拉取并清理历史
5. 创建 `AIAgent`
6. 调用 `run_conversation()`
7. 通过平台适配器把结果发回用户

### ACP / IDE

ACP 入口的难点是，IDE 发来的不是“普通聊天消息”，而是包含：

- 当前工作区目录
- 会话 ID
- 取消信号
- 工具审批响应
- 需要流式回推到编辑器 UI 的事件

`acp_adapter` 负责把这些协议事件翻译成 `AIAgent` 可执行的任务，再把 Agent 运行期间产生的消息、思考块、工具活动回推给 IDE。

### Batch Runner

Batch Runner 不和真人持续互动，它拿的是 JSONL 任务集。

但它仍然复用同一套 Agent 内核，只是把：

- 输入改成批量 prompt
- 会话改成隔离任务实例
- 输出改成 `trajectory` / ShareGPT 兼容数据

## 统一数据与状态模型

Hermes 的统一内核能成立，一个关键前提是数据格式被统一了。

### 会话状态

会话主要落在两层：

- `~/.hermes/state.db`
- `~/.hermes/sessions/` 下的 JSONL transcript

SQLite 负责结构化查询和恢复：

- `sessions` 表保存会话元信息
- `messages` 表保存消息、工具调用、工具结果
- `messages_fts` 提供全文检索

JSONL 负责保留原始对话和工具链路，便于恢复和搜索。

### 记忆状态

记忆不是无限历史，而是两份受控的短事实：

- `MEMORY.md`
- `USER.md`

它们在会话开始时注入系统提示，在压缩前又会通过 `flush_memories` 刷回磁盘，避免长对话里已经确认的用户偏好或环境事实丢失。

### 工具状态

工具定义不跟入口绑定，而是通过 `toolsets` 做裁剪：

- CLI 可暴露更完整的本地工具
- ACP 暴露更适合编辑器工作流的 `hermes-acp` 工具集
- Gateway 可按平台场景限制危险能力
- Batch 可按分发规则随机采样工具集

## 真实主流程

把所有入口摊平后，核心流程其实只有一条：

1. **入口接收请求**
   - CLI 读用户输入
   - Gateway 收平台消息
   - ACP 收 IDE 请求
   - Batch 读一行任务
2. **入口补足自己的上下文**
   - 会话 ID
   - 平台来源
   - `cwd`
   - 工具集
   - 历史消息
3. **创建或恢复 `AIAgent`**
4. **`AIAgent.run_conversation()` 开始执行**
   - 组装 prompt
   - 注入 memory / history / skills 索引
   - 调用模型
   - 解析 `tool_calls`
   - 经 `model_tools.handle_function_call()` 分发到注册表
   - 把工具结果回填消息历史
   - 继续下一轮模型调用
5. **触发压缩和持久化**
   - 预检压缩
   - Gateway hygiene 压缩
   - 会话写库 / transcript 写盘
6. **将结果返回入口**
   - 终端展示
   - 消息平台发送
   - IDE 流式更新
   - trajectory 文件落盘

## 为什么 Hermes 不是“很多小功能拼出来的”

这个项目最值钱的地方，是它没有把 CLI、IDE、聊天机器人、数据生成器各做一套，而是先把内核抽出来，再把入口往内核上挂。

这带来几个直接收益：

- **工具行为一致**：所有入口最终都经过同一个注册表和审批门禁
- **压缩行为一致**：不会出现 CLI 能恢复、Gateway 一加载就爆 token 的分裂状态
- **会话可迁移**：同一套消息格式和数据库模型能在不同入口间复用
- **新入口扩展成本低**：新增入口更多是在做协议翻译，而不是重写 Agent 核心

## 关键模块协作关系

### `run_agent.py`

平台大脑。负责统一编排对话生命周期。

### `prompt_builder.py`

负责把系统提示、上下文文件、记忆、skills 索引拼成模型能消费的 prompt。

### `model_tools.py` + `tools/registry.py`

前者负责把模型的工具调用意图转成执行请求，后者负责从工具名路由到真实 handler，并根据 toolsets 做裁剪。

### `agent/context_compressor.py`

处理历史过长、模型窗口不足、历史恢复后预检超限这些问题。

### `hermes_state.py`

承接会话持久化、查询和恢复，是跨入口一致性的基础。

### `gateway/*` 与 `acp_adapter/*`

它们不是第二套 Agent，而是把外部协议翻译成统一调用的一层外壳。

## 这个项目里最容易踩错的点

### 1. 把入口差异写进核心循环

如果在 `AIAgent` 内部堆满 “如果是 Telegram”“如果是 IDE” 这类分支，核心会很快腐烂。

Hermes 的做法是让入口先整理好上下文，再把统一格式输入内核。

### 2. 让不同入口各管各的历史

长对话系统最怕的是：

- CLI 一套持久化
- Gateway 一套缓存
- IDE 一套会话对象

这样压缩、恢复、搜索、迁移都会失真。

Hermes 通过统一的 SQLite + JSONL + compressor 规避了这个问题。

### 3. 把工具能力直接暴露给所有入口

Gateway、ACP、CLI 面对的用户和运行环境完全不同。

Hermes 用 `toolsets`、审批模式和桥接层，把“统一工具定义”和“入口级安全裁剪”分开处理。

### 4. 只考虑交互，不考虑研究数据

很多 Agent 项目只想着给用户用，但 Hermes 同时考虑了 trajectory 数据生成。这样会强迫整个系统把消息、工具结果和状态写成可回放、可分析的结构，而不是只有 UI 上看得懂。

## 可复用经验

### 1. 先统一对话内核，再做多入口扩展

只要项目目标是“同一 Agent 服务多个入口”，就应该先收敛：

- prompt 生成
- 工具调用
- 压缩
- 持久化
- 安全门禁

这些核心能力只保留一份。

### 2. 把入口实现成协议适配层而不是业务分叉层

入口只做协议翻译和环境补全，真正业务链路不在入口重复实现。

### 3. 会话与记忆必须平台化

只要 Agent 需要跨入口复用，就不要让历史、压缩和恢复只属于某一个入口。

### 4. 研究与生产共用同一套消息模型

如果后续需要做评估、回放、训练数据，最好一开始就让消息、工具结果和状态具备可落盘、可回放的结构。
