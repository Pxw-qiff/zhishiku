---
title: "NousResearch/hermes-agent: The agent that grows with you"
source: "https://github.com/NousResearch/hermes-agent"
author:
published:
created: 2026-04-15
description: "The agent that grows with you. Contribute to NousResearch/hermes-agent development by creating an account on GitHub."
tags:
  - "clippings"
---
[![爱马仕代理人](https://github.com/NousResearch/hermes-agent/raw/main/assets/banner.png)](https://github.com/NousResearch/hermes-agent/blob/main/assets/banner.png)

## 赫尔墨斯代理人☤

**[Nous Research](https://nousresearch.com/) 开发的这款自学习型 AI 智能体 ，** 是唯一一款内置学习循环的智能体——它能从经验中积累技能，在使用过程中不断改进，持续学习并巩固知识，还能搜索过往对话记录，并在不同会话中逐步构建更深入的自我认知模型。它可以运行在 5 美元的 VPS、GPU 集群或几乎零成本的无服务器基础设施上。它不依赖于你的笔记本电脑——即使它在云端虚拟机上运行，你也可以通过 Telegram 与它互动。

您可以选择任何您想要的型号——Nous [Portal](https://portal.nousresearch.com/) 、 [OpenRouter](https://openrouter.ai/) （200 多种型号）、 [小米 MiMo](https://platform.xiaomimimo.com/) 、 [z.ai/GLM](https://z.ai/) 、 [Kimi/Moonshot](https://platform.moonshot.ai/) 、 [MiniMax](https://www.minimax.io/) 、 [Hugging Face](https://huggingface.co/) 、OpenAI，或者您自己的终端。切换自如 `hermes model` ——无需更改代码，无厂商锁定。

| **真正的终端接口** | 完整的 TUI，支持多行编辑、斜杠命令自动完成、对话历史记录、中断和重定向以及流媒体工具输出。 |
| --- | --- |
| **住在你那里** | Telegram、Discord、Slack、WhatsApp、Signal 和 CLI——全部通过一个统一的网关进程即可实现。语音备忘录转录，跨平台对话无缝衔接。 |
| **闭环学习** | Agent-curated memory with periodic nudges. Autonomous skill creation after complex tasks. Skills self-improve during use. FTS5 session search with LLM summarization for cross-session recall. [Honcho](https://github.com/plastic-labs/honcho) dialectic user modeling. Compatible with the [agentskills.io](https://agentskills.io/) open standard. |
| **Scheduled automations** | Built-in cron scheduler with delivery to any platform. Daily reports, nightly backups, weekly audits — all in natural language, running unattended. |
| **Delegates and parallelizes** | Spawn isolated subagents for parallel workstreams. Write Python scripts that call tools via RPC, collapsing multi-step pipelines into zero-context-cost turns. |
| **Runs anywhere, not just your laptop** | Six terminal backends — local, Docker, SSH, Daytona, Singularity, and Modal. Daytona and Modal offer serverless persistence — your agent's environment hibernates when idle and wakes on demand, costing nearly nothing between sessions. Run it on a $5 VPS or a GPU cluster. |
| **Research-ready** | Batch trajectory generation, Atropos RL environments, trajectory compression for training the next generation of tool-calling models. |

---

## Quick Install

```
curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash
```

Works on Linux, macOS, WSL2, and Android via Termux. The installer handles the platform-specific setup for you.

> **Android / Termux:** The tested manual path is documented in the [Termux guide](https://hermes-agent.nousresearch.com/docs/getting-started/termux). On Termux, Hermes installs a curated `.[termux]` extra because the full `.[all]` extra currently pulls Android-incompatible voice dependencies.
> 
> **Windows:** Native Windows is not supported. Please install [WSL2](https://learn.microsoft.com/en-us/windows/wsl/install) and run the command above.

After installation:

```
source ~/.bashrc    # reload shell (or: source ~/.zshrc)
hermes              # start chatting!
```

---

## Getting Started

```
hermes              # Interactive CLI — start a conversation
hermes model        # Choose your LLM provider and model
hermes tools        # Configure which tools are enabled
hermes config set   # Set individual config values
hermes gateway      # Start the messaging gateway (Telegram, Discord, etc.)
hermes setup        # Run the full setup wizard (configures everything at once)
hermes claw migrate # Migrate from OpenClaw (if coming from OpenClaw)
hermes update       # Update to the latest version
hermes doctor       # Diagnose any issues
```

📖 **[Full documentation →](https://hermes-agent.nousresearch.com/docs/)**

## CLI vs Messaging Quick Reference

Hermes has two entry points: start the terminal UI with `hermes`, or run the gateway and talk to it from Telegram, Discord, Slack, WhatsApp, Signal, or Email. Once you're in a conversation, many slash commands are shared across both interfaces.

| Action | CLI | Messaging platforms |
| --- | --- | --- |
| Start chatting | `hermes` | Run `hermes gateway setup` + `hermes gateway start`, then send the bot a message |
| Start fresh conversation | `/new` or `/reset` | `/new` or `/reset` |
| Change model | `/model [provider:model]` | `/model [provider:model]` |
| Set a personality | `/personality [name]` | `/personality [name]` |
| Retry or undo the last turn | `/retry`, `/undo` | `/retry`, `/undo` |
| Compress context / check usage | `/compress`, `/usage`, `/insights [--days N]` | `/compress`, `/usage`, `/insights [days]` |
| Browse skills | `/skills` or `/<skill-name>` | `/skills` or `/<skill-name>` |
| Interrupt current work | `Ctrl+C` or send a new message | `/stop` or send a new message |
| Platform-specific status | `/platforms` | `/status`, `/sethome` |

For the full command lists, see the [CLI guide](https://hermes-agent.nousresearch.com/docs/user-guide/cli) and the [Messaging Gateway guide](https://hermes-agent.nousresearch.com/docs/user-guide/messaging).

---

## Documentation

All documentation lives at **[hermes-agent.nousresearch.com/docs](https://hermes-agent.nousresearch.com/docs/)**:

| Section | What's Covered |
| --- | --- |
| [Quickstart](https://hermes-agent.nousresearch.com/docs/getting-started/quickstart) | Install → setup → first conversation in 2 minutes |
| [CLI Usage](https://hermes-agent.nousresearch.com/docs/user-guide/cli) | Commands, keybindings, personalities, sessions |
| [Configuration](https://hermes-agent.nousresearch.com/docs/user-guide/configuration) | Config file, providers, models, all options |
| [Messaging Gateway](https://hermes-agent.nousresearch.com/docs/user-guide/messaging) | Telegram, Discord, Slack, WhatsApp, Signal, Home Assistant |
| [Security](https://hermes-agent.nousresearch.com/docs/user-guide/security) | Command approval, DM pairing, container isolation |
| [Tools & Toolsets](https://hermes-agent.nousresearch.com/docs/user-guide/features/tools) | 40+ tools, toolset system, terminal backends |
| [技能系统](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills) | 程序性记忆、技能中心、技能创造 |
| [记忆](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory) | 持久内存、用户配置文件、最佳实践 |
| [MCP集成](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp) | 连接任何 MCP 服务器以扩展功能 |
| [定时任务](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron) | 平台交付的计划任务 |
| [上下文文件](https://hermes-agent.nousresearch.com/docs/user-guide/features/context-files) | 项目背景影响着每一次对话 |
| [建筑学](https://hermes-agent.nousresearch.com/docs/developer-guide/architecture) | 项目结构、代理循环、关键类 |
| [贡献](https://hermes-agent.nousresearch.com/docs/developer-guide/contributing) | 开发环境、PR流程、代码风格 |
| [CLI 参考](https://hermes-agent.nousresearch.com/docs/reference/cli-commands) | 所有命令和标志 |
| [环境变量](https://hermes-agent.nousresearch.com/docs/reference/environment-variables) | 完整的环境变量引用 |

---

## 从 OpenClaw 迁移

如果您之前使用过 OpenClaw，Hermes 可以自动导入您的设置、记忆、技能和 API 密钥。

**首次设置时：** 设置向导（ `hermes setup` ）会自动检测 `~/.openclaw` 并提供迁移选项，然后再开始配置。

**安装后任何时间：**

```
hermes claw migrate              # Interactive migration (full preset)
hermes claw migrate --dry-run    # Preview what would be migrated
hermes claw migrate --preset user-data   # Migrate without secrets
hermes claw migrate --overwrite  # Overwrite existing conflicts
```

导入的内容：

- **SOUL.md** — 角色文件
- **内存** — MEMORY.md 和 USER.md 条目
- **技能** — 用户创建的技能 → `~/.hermes/skills/openclaw-imports/`
- **命令允许列表** — 审批模式
- **消息传递设置** — 平台配置、允许的用户、工作目录
- **API 密钥** — 已列入允许列表的密钥（Telegram、OpenRouter、OpenAI、Anthropic、ElevenLabs）
- **TTS资源** ——工作区音频文件
- **工作区说明** — AGENTS.md（含 `--workspace-target` ）

查看 `hermes claw migrate --help` 所有选项，或使用该 `openclaw-migration` 技能进行交互式代理引导的迁移，并可进行试运行预览。

---

## 贡献

我们欢迎大家贡献代码！请参阅 [贡献指南](https://hermes-agent.nousresearch.com/docs/developer-guide/contributing) ，了解开发环境设置、代码风格和 PR 流程。

贡献者快速入门指南：

```
git clone https://github.com/NousResearch/hermes-agent.git
cd hermes-agent
curl -LsSf https://astral.sh/uv/install.sh | sh
uv venv venv --python 3.11
source venv/bin/activate
uv pip install -e ".[all,dev]"
python -m pytest tests/ -q
```

> **强化学习训练（可选）：** 用于强化学习/Tinker-Atropos 集成：
> 
> ```
> git submodule update --init tinker-atropos
> uv pip install -e "./tinker-atropos"
> ```

---

## 社区

- 💬 [Discord](https://discord.gg/NousResearch)
- 📚 [技能中心](https://agentskills.io/)
- 🐛 [问题](https://github.com/NousResearch/hermes-agent/issues)
- 💡 [讨论](https://github.com/NousResearch/hermes-agent/discussions)
- 🔌 [HermesClaw](https://github.com/AaronWong1999/hermesclaw) — 社区微信桥：在同一个微信账号上运行 Hermes Agent 和 OpenClaw。

---

## 执照

MIT — 请参阅 [LICENSE](https://github.com/NousResearch/hermes-agent/blob/main/LICENSE) 。

由 [Nous Research](https://nousresearch.com/) 开发。