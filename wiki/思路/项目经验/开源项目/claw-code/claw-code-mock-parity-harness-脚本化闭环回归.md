---
title: claw-code mock parity harness 脚本化闭环回归
category: 项目经验
direction: 开源项目
project: claw-code
tags:
  - parity harness
  - 回归测试
  - 权限提示
  - 插件工具
  - Anthropic mock
scenes:
  - Rust 重写后的 CLI Agent 需要证明自己没有偏离既有工具调用、权限提示和输出协议，而不是只保证“能跑”。
  - 团队需要一个干净环境下可重复执行的端到端测试闭环，覆盖读写文件、grep、bash、plugin、自动压缩和 token 成本上报等场景。
  - 本地 CLI 与模型服务解耦后，测试不能依赖真实云端 API，需要一个可脚本化、可断言请求序列的兼容 mock 服务。
pitfalls:
  - 回归只测 happy path
  - 权限提示链路无人覆盖
  - provider预检新增请求后旧断言全部失真
  - 插件工具和多工具单轮最容易漂移
related:
  - type: 上下游
    doc: 项目经验/开源项目/claw-code/claw-code-自治编码cli项目全景与控制面分层
    note: 对方说明 claw-code 为什么需要对外承诺稳定命令面和工具面，本文继续展开如何用 mock 服务和脚本化场景验证这些能力没有漂移。
  - type: 互补方案
    doc: AI知识/AI应用开发/Agent工具系统/tool-interface-权限管理设计
    note: 本文聚焦真实 CLI 如何把权限提示、批准/拒绝和工具结果纳入端到端回归，对方总结权限模型、规则匹配和安全抽象本身。
  - type: 互补方案
    doc: AI知识/AI应用开发/CLI代理系统/queryengine-对话循环架构实现
    note: 本文验证循环对外表现的协议面是否稳定，对方解释循环内部的模型调用、工具执行与上下文管理机制。
capabilities:
  - 本地兼容 mock 服务驱动的 CLI 端到端回归
  - 脚本化场景清单与测试断言对齐
  - 权限提示、插件工具与多工具单轮的协议级验证
created: 2026-04-23
complexity: ⭐⭐⭐⭐
---

## 业务背景

`claw-code` 的 Rust 版本要解决一个很现实的问题：不是“功能大概一样”就行，而是要证明 CLI 在真实交互上的行为没有偏离原先承诺的协议面。

这类协议面包括：

- 文本流式输出还能不能正常组装。
- `read_file`、`grep_search`、`write_file` 这类工具调用是否还能形成正确的 tool use / tool result 往返。
- 权限模式是否真的拦住该拦的调用，并在需要时给出交互式批准提示。
- 多工具单轮、插件工具、自动压缩、token 成本上报这些容易被忽略的边角链路是否还在。

因此 `claw-code` 在 `rust/README.md` 和 `crates/rusty-claude-cli/tests/mock_parity_harness.rs` 里，专门建立了一套**mock parity harness**。

## 业务规则与数据设计

### 1. parity 不是单测，而是对外协议回归

`mock_parity_harness.rs` 的主测试函数名非常直接：

- `clean_env_cli_reaches_mock_anthropic_service_across_scripted_parity_scenarios`

它说明这套测试关注的是：

- **clean env**
  - 在干净环境下运行，避免开发机环境变量污染结果。
- **CLI reaches mock service**
  - 真正走 `claw` CLI，而不是只测内部函数。
- **scripted parity scenarios**
  - 不是随意写几个断言，而是围绕场景清单做协议级检查。

### 2. 测试场景清单本身就是产品行为目录

代码里列出的 `ScenarioCase` 至少包括：

- `streaming_text`
- `read_file_roundtrip`
- `grep_chunk_assembly`
- `write_file_allowed`
- `write_file_denied`
- `multi_tool_turn_roundtrip`
- `bash_stdout_roundtrip`
- `bash_permission_prompt_approved`
- `bash_permission_prompt_denied`
- `plugin_tool_roundtrip`
- `auto_compact_triggered`
- `token_cost_reporting`

这组场景非常能说明项目关心什么：

- 不只关心模型能回一句文本。
- 重点关心工具调用、权限提示、插件扩展、多轮/单轮工具组织、压缩与成本统计等真实 CLI 行为。

### 3. 每个场景都绑定权限模式和允许工具集合

`ScenarioCase` 里除了场景名，还有这些关键控制项：

- `permission_mode`
- `allowed_tools`
- `stdin`
- `prepare`
- `assert`
- `extra_env`
- `resume_session`

这说明 harness 的目标不是做“统一跑一下”，而是让每个场景都能精确控制：

- 当前权限模式是什么。
- 哪些工具允许暴露给模型。
- 是否模拟用户在批准提示里输入 `y` 或 `n`。
- 测试前是否要准备 fixture 或插件目录。
- 运行后该如何断言返回 JSON、stdout、tool result 与文件副作用。

### 4. mock 服务要能验证请求序列，而不是只返回固定文本

测试在最后不仅检查 CLI 输出，还会汇总 mock 服务收到的请求，确认：

- `/v1/messages` 请求数量是否符合预期。
- 场景顺序是否和脚本化清单一致。
- 新增 `count_tokens` 预检后，如何过滤掉 `/v1/messages/count_tokens`，避免把原始断言全部打坏。

这里很关键的一点是：测试不是简单 mock 一个返回值，而是把**请求计数、路径分类、场景对齐**都纳入断言。

## 完整实现流程

```mermaid
graph TD
    A[启动测试运行时] --> B[拉起 MockAnthropicService]
    B --> C[读取场景 manifest]
    C --> D[构造 ScenarioCase 列表]

    D --> E[为每个场景创建临时 workspace]
    E --> F[prepare 准备 fixture 或 plugin]
    F --> G[以干净环境运行 claw CLI]
    G --> H[CLI 请求本地 mock 服务]
    H --> I[assert 校验 response/stdout/文件副作用]
    I --> J[生成 scenario report]

    J --> K[收集 mock 捕获请求]
    K --> L[校验请求数量、请求顺序、场景与 manifest 对齐]
```

## 关键代码实现

### 1. 测试覆盖了权限批准与拒绝两条交互链路

`bash_permission_prompt_approved` 和 `bash_permission_prompt_denied` 两个场景分别通过：

- `stdin: Some("y\n")`
- `stdin: Some("n\n")`

来模拟真实用户输入。

断言时不仅看最终 `tool_results[0]["is_error"]`，还会检查 stdout 中是否真的出现：

- `Permission approval required`
- `Approve this tool call? [y/N]:`

这非常重要，因为很多系统只会断言“最后结果对不对”，却没验证**中间交互表面是否还存在**。

### 2. 插件工具和多工具单轮被单独拿出来防漂移

`plugin_tool_roundtrip` 断言的不是笼统“插件可用”，而是：

- 返回 JSON 里 `plugin` 是否等于 `parity-plugin@external`
- `tool` 是否还是 `plugin_echo`
- `input.message` 是否保持预期内容

`multi_tool_turn_roundtrip` 也明确断言：

- 同一轮里有两个 tool use
- 顺序分别是 `read_file` 和 `grep_search`
- tool result 也必须是两条

这类场景特别适合做回归，因为它们最容易在“重构成功但顺序变了、格式变了、插件上下文变了”时悄悄失效。

### 3. harness 与 manifest 被强制对齐

测试里会取：

- `case_names`
- `manifest_names`

并直接断言二者一致。

这样做能防止一种常见问题：

- 你在 manifest 里新增了一个需要对齐 PARITY 的场景。
- 但测试代码忘了补。

或者反过来：

- 测试里新增了一个场景。
- 但场景说明清单和差异对照表没同步。

`claw-code` 这里把它们绑死，减少清单和测试分叉。

### 4. provider 预检增加请求后，断言做了显式修正

代码里专门说明：

- 之前假设只有 `/v1/messages`。
- 后来加了 `count_tokens` preflight，请求数会增加。
- 所以测试现在过滤 `captured`，只取 `path == "/v1/messages"` 的请求来保持原始场景断言含义。

这段修正很有价值，因为它说明团队不是把测试改成“只要不挂就行”，而是继续守住：

- 原协议面应该保持什么数量和顺序。
- 新请求只是实现层变化，不应污染原语义断言。

## 遇到的问题与解决过程

### 1. 只测 happy path，最容易把 CLI 真实体验测丢

如果只测 `streaming_text`，你根本不知道：

- 写文件权限会不会误放行。
- `bash` 需要批准时会不会真的弹提示。
- 插件工具还能不能走通。
- 多工具单轮结果有没有保持顺序。

`claw-code` 的做法是把这些最容易漂移的“现实交互面”全部做成显式场景。

### 2. 权限交互不能只断言最终成功/失败

权限系统最关键的不只是“拒绝了没有”，而是：

- 是否在该 ask 的时候出现提示。
- 用户输入 `y/n` 后行为是否符合预期。
- 错误信息是否可读且能区分是权限拒绝还是工具异常。

harness 用 stdout + JSON response 双重断言，把这层表面也固定住了。

### 3. 新增预检请求很容易把旧断言全部击穿

`count_tokens` preflight 就是典型例子。

如果测试只写死“总请求数等于 N”，一加新预检全挂。但如果直接把断言放松成“只要大于 0”又失去价值。

`claw-code` 选择保留强断言，只是在请求集合上先做语义过滤，这样既适应实现演进，又不丢协议校验力度。

## 可复用经验

### 1. CLI Agent 的端到端回归应该围绕“协议面”而不是“函数面”设计

真正重要的是：

- CLI 发了什么请求。
- 用户看到了什么交互提示。
- 工具结果如何回到消息面。
- 副作用有没有按预期发生。

### 2. 权限提示必须进入 parity harness

权限逻辑最容易在重构时悄悄变味。把批准/拒绝两条链路都纳入回归，是高收益做法。

### 3. 脚本化场景清单要和测试清单强绑定

否则 manifest、文档、差异追踪和真实测试很容易各说各话。

### 4. mock 服务最好既能回响应，也能提供请求证据

只会“返回成功”不够，最好还能统计请求数量、路径、顺序和场景名，方便校验真正的协议行为。

## 总结

`claw-code` 的 mock parity harness 不是普通集成测试，而是一套围绕 CLI 对外协议面构建的回归系统。它把权限提示、多工具单轮、插件工具、自动压缩和 token 成本上报这些最容易漂移的现场行为固定成可重复、可计数、可对齐的测试场景。
