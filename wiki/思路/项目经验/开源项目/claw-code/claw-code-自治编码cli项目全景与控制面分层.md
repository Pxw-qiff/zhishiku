---
title: claw-code 自治编码CLI项目全景与控制面分层
category: 项目经验
direction: 开源项目
project: claw-code
tags:
  - Rust
  - CLI Agent
  - 多入口架构
  - 控制面分层
  - MCP
  - 插件系统
scenes:
  - 一个自治编码工具既要服务交互式 REPL，也要服务 one-shot prompt、脚本自动化和状态查询命令。
  - 产品侧希望把 doctor、sandbox、agents、mcp、skills、plugin、session 恢复等能力都收进同一个二进制，而不是拆成多套小工具。
  - 开源 CLI Agent 项目需要一套稳定的“能力面”对外承诺，同时允许底层 provider、工具、权限和状态面持续演进。
pitfalls:
  - 命令面与真实运行时装配脱节
  - 多入口能力不一致
  - 编辑器入口被误以为已具备完整守护进程
  - provider与工具能力面漂移
related:
  - type: 互补方案
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-多入口ai代理平台全景
    note: 本文聚焦开源 CLI Agent 如何把 REPL、one-shot、状态命令、MCP 与插件收束到单一控制面，对方聚焦统一 Agent 内核如何服务 CLI、Gateway、ACP 与 Batch 等多入口。
  - type: 互补方案
    doc: AI知识/AI应用开发/CLI代理系统/queryengine-对话循环架构实现
    note: 本文从产品能力面和命令装配面还原 claw-code，全景覆盖命令入口、crate 分工和运行时控制面；对方聚焦 CLI 对话循环、工具调用和上下文管理这条主链路。
  - type: 上下游
    doc: 项目经验/开源项目/claw-code/claw-code-worker-boot-信任门可观测与提示恢复
    note: 本文先交代整体控制面与运行时分层，对方继续展开 worker 启动状态机、文件观测面和提示恢复闭环。
  - type: 上下游
    doc: 项目经验/开源项目/claw-code/claw-code-mock-parity-harness-脚本化闭环回归
    note: 本文说明能力面如何对外承诺稳定接口，对方继续展开如何用 mock 服务和脚本化场景验证这些承诺没有漂移。
capabilities:
  - 单二进制承载多入口自治编码控制面
  - 命令面、运行时面与 crate 装配面的分层设计
  - provider、工具、MCP、插件与诊断面统一暴露
created: 2026-04-23
complexity: ⭐⭐⭐⭐
---

## 业务背景

`claw-code` 解决的不是“把一个聊天接口包成命令行”这么简单，而是更接近一个**自治编码控制台**的问题：

1. 用户既可能直接进入 REPL，也可能只想执行一次 `prompt`。
2. 同一个工具还要暴露 `status`、`sandbox`、`doctor`、`agents`、`mcp`、`skills`、`plugin` 等诊断和运维入口。
3. 这些入口背后不能各自维护一套状态，否则 provider、权限、session、MCP 和工具行为会很快漂移。
4. 项目还需要对脚本自动化保持友好，所以大量命令都要能输出 JSON，而不是只打印给人看的文本。

从 `rust/README.md` 和 `USAGE.md` 可以看出，`claw-code` 不是把“对话”当作唯一主线，而是把整个 CLI 看成一个产品能力面：

- `prompt` / REPL 负责主要交互。
- `doctor` / `status` / `sandbox` / `state` 负责诊断和运行时观测。
- `agents` / `mcp` / `skills` / `plugin` 负责能力发现和扩展面。
- `init` / `resume` / `session` 负责项目接入与恢复。

这意味着它的核心挑战不是单条 prompt 怎么发给模型，而是**如何让所有入口共享同一套运行时内核与产品契约**。

## 业务规则与数据设计

### 1. 命令面不是附属功能，而是产品能力目录

根据 `rust/README.md` 当前暴露的代表性命令面，`claw-code` 至少稳定承诺了这些入口：

- `prompt <text>`
  - one-shot 入口，适合脚本和单次任务。
- 直接启动 `claw`
  - 进入交互式 REPL，承载 slash command、流式输出和多轮对话。
- `status` / `sandbox` / `doctor` / `state`
  - 不是“附带命令”，而是用于运行前预检、运行中诊断和外部编排观测。
- `agents` / `mcp` / `skills` / `plugin`
  - 不是核心循环外的边角料，而是工具发现、能力扩展和外部集成的入口。
- `init`
  - 面向仓库初始化，负责 `.claw`、`.claw.json`、`CLAUDE.md` 等项目侧接入动作。

这里最重要的业务约束是：**所有入口都必须落到同一套配置、provider 选择、权限模式和 session 管理上**。

### 2. crate 不是按技术名拆，而是按能力边界拆

`rust/README.md` 里的 workspace layout 能还原出 `claw-code` 的能力分层：

- `api`
  - provider client、流式传输、鉴权、请求预检。
- `commands`
  - slash command 注册、解析、help 渲染。
- `runtime`
  - 配置加载、session、权限、MCP 生命周期、system prompt、usage 跟踪。
- `rusty-claude-cli`
  - 真正对外的 `claw` 二进制入口，负责 REPL、one-shot prompt、子命令参数解析和流式渲染。
- `tools`
  - 内建工具和运行时工具发现面。
- `plugins`
  - 插件元数据、安装/启用/停用/更新与 hook 集成。
- `mock-anthropic-service` / `compat-harness`
  - 前者负责真实 CLI 闭环回归，后者负责与上游 manifest 对齐。

这套拆法的重点不是“代码按模块分目录”，而是保证：

- UI/交互入口不直接绑死 provider 实现。
- provider、工具、权限与 session 逻辑不会因为新增命令而复制。
- 扩展面可以通过插件和 MCP 接进来，而不改动核心命令面。

### 3. 状态类命令被明确设计为机器可读表面

`USAGE.md` 明确说明 `doctor`、`status`、`sandbox`、`version` 支持 `--output-format json`。

这说明 `claw-code` 的目标用户不只是“人手敲命令”，还包括：

- shell 脚本
- CI / 本地自动化包装器
- 外部 orchestrator
- IDE 或别的前端壳层

也就是说，它的 CLI 不是“给人看的文本界面”，而是**兼具 TUI/CLI 与本地控制 API 的边界层**。

### 4. ACP 入口被保留，但实现边界被刻意说清

`rust/README.md` 特别强调：

- `claw acp` 当前只是本地 discoverability/status surface。
- `claw acp serve` 现在仍然只是状态别名。
- 截至文档所述时间点，项目还没有真正 shipping 一个 ACP/Zed daemon entrypoint。

这点很重要，因为很多 CLI Agent 项目最容易把“路线图上的能力”包装成“已经具备的能力”。

`claw-code` 这里做了一个很产品化的约束：

- **入口可以先保留**，方便用户发现未来能力面。
- **但必须明确当前只是状态面，不是完整运行时守护进程**。

这类边界提示本身就是产品现场的一部分。

## 完整实现流程

```mermaid
graph TD
    A[用户进入 claw] --> B{入口类型}
    B -->|无参数| C[进入交互式 REPL]
    B -->|prompt| D[执行 one-shot prompt]
    B -->|doctor/status/sandbox/state| E[执行诊断或状态命令]
    B -->|agents/mcp/skills/plugin| F[执行能力发现与扩展命令]
    B -->|init/resume| G[执行仓库接入与会话恢复]

    C --> H[rusty-claude-cli]
    D --> H
    E --> H
    F --> H
    G --> H

    H --> I[runtime]
    I --> J[config/session/permissions]
    I --> K[MCP lifecycle]
    I --> L[system prompt/usage]
    H --> M[commands]
    H --> N[tools]
    H --> O[plugins]
    I --> P[api provider clients]
```

## 关键代码实现

### 1. provider 与命令面解耦

从 `rust/README.md` 的 crate 责任拆分可以看到，对外的 `claw` 命令不直接承载 provider 细节，而是把鉴权、SSE streaming、请求预检放到 `api` crate，把配置和 session 等状态面放到 `runtime`。

这意味着新增或切换模型提供商时，用户仍然通过同一个 CLI 入口使用能力，而不是为不同 provider 再造一套命令。

### 2. 命令面与 slash command 同时演进

`rust/README.md` 里列出的 slash command 包括：

- `/status`
- `/sandbox`
- `/doctor`
- `/mcp`
- `/agents`
- `/skills`
- `/plugin`
- `/subagent`

这说明很多能力被做成了**双表面**：

- 一套顶层命令，适合脚本和快速调用。
- 一套 REPL 内命令，适合多轮交互中的即时操作。

如果这两套表面不共享同一运行时模型，最终就会出现“REPL 里可用、顶层命令不可用”或“JSON 输出和文本输出语义不一致”的问题。

`claw-code` 的做法是把它们都收束到统一命令与运行时层，而不是平行维护。

## 遇到的问题与解决过程

### 1. CLI Agent 最容易把入口做散

很多工具会经历这样一个过程：

- 先做一个能聊天的 REPL。
- 后来再加状态命令。
- 再后来再补插件、MCP、session、诊断。
- 最后每条命令都像一个独立小程序。

`claw-code` 没有把这些入口看成后加功能，而是直接把“多入口能力面”当成产品现实，因此从 workspace 层就按 `api / runtime / tools / plugins / commands / cli` 拆边界。

### 2. 编辑器协议入口最容易被误解为已经完成

项目保留了 `acp [serve]` 入口，但文档明确说明：

- 现在还没有真正的 ACP/Zed daemon。
- `serve` 只是状态别名。

这比“先不放入口”更接近真实产品环境，因为：

- 用户可以提前发现能力面。
- 维护者又不会因为入口存在而假装功能已经落地。

### 3. 诊断命令如果只输出人类文本，自动化就接不住

`doctor`、`status`、`sandbox`、`version` 被要求支持 JSON 输出，这不是简单格式问题，而是控制面设计问题：

- 文本输出服务人类阅读。
- JSON 输出服务脚本与外部控制层。
- 两者必须语义一致，否则自动化系统会通过字符串匹配猜状态，后续极难维护。

## 可复用经验

### 1. 自治编码 CLI 应优先设计“能力面”，再设计“聊天面”

如果先只做 prompt，再不断往上堆诊断、插件、MCP、session，最终容易形成多套平行逻辑。

更稳的办法是先把 CLI 当成本地控制面：

- 哪些能力要顶层命令可见。
- 哪些能力要在 REPL 内可复用。
- 哪些能力要支持 JSON 输出。
- 哪些状态要允许外部编排器读取。

### 2. crate 边界最好按产品职责拆，不要只按技术细节拆

`api`、`runtime`、`tools`、`plugins`、`commands`、`cli` 这类拆法的优势是：

- 入口扩展时不容易复制状态逻辑。
- provider 变更时不会冲击命令面。
- 插件和 MCP 这种扩展面能自然挂接。

### 3. 尚未交付的入口也可以暴露，但要把“当前实现边界”说清楚

这比完全隐藏入口更利于用户理解路线图，也能减少误解成本。

## 总结

`claw-code` 的全景价值不在于“它支持很多命令”，而在于它把这些命令、slash command、provider、session、MCP、插件和诊断面放进了同一套 CLI Agent 控制面里。对外看是一个二进制，对内其实是一组严格分层的自治编码运行时组件。
