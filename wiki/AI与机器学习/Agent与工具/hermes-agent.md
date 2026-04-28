# Hermes Agent — 自学习型 AI 智能体

**摘要**：Nous Research 开发的自学习型 AI 智能体，内置学习循环，能从经验中积累技能，跨会话持续改进。
**标签**：#AI智能体 #自学习 #NousResearch #开源
**创建日期**：2026-04-15
**最后更新**：2026-04-15
**来源**：

---

## 概述

Hermes Agent 是 Nous Research 开发的开源 AI 智能体，核心特色是**内置闭环学习**——它能从使用经验中积累技能，搜索过往对话记录，并在不同会话中逐步构建更深入的自我认知模型。

## 核心特性

| 特性 | 说明 |
|---|---|
| 闭环学习 | 智能体自主管理记忆，复杂任务后自动创建技能，技能在使用中自我改进 |
| 多平台支持 | Telegram、Discord、Slack、WhatsApp、Signal、CLI，统一网关进程 |
| 多模型切换 | 支持 Nous Portal、OpenRouter（200+ 模型）、MiMo、GLM、Kimi、MiniMax、Hugging Face、OpenAI 等 |
| 定时自动化 | 内置 cron 调度器，支持自然语言定义的定时任务 |
| 子代理并行 | 可生成隔离子代理进行并行工作流，支持 Python RPC 调用 |
| 多终端后端 | local、Docker、SSH、Daytona、Singularity、Modal 六种后端 |
| 研究就绪 | 批量轨迹生成、Atropos RL 环境、轨迹压缩 |

## 技术栈

- **语言**：Python 3.11+
- **安装方式**：`curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash`
- **运行平台**：Linux、macOS、WSL2、Android (Termux)
- **许可证**：MIT

## 关键命令

| 命令 | 功能 |
|---|---|
| `hermes` | 启动交互式 CLI |
| `hermes model` | 选择 LLM 提供商和模型 |
| `hermes tools` | 配置启用的工具 |
| `hermes gateway` | 启动消息网关（Telegram 等） |
| `hermes setup` | 完整设置向导 |

## 相关页面
- [[自学习AI智能体]]
- [[Nous-Research]]
