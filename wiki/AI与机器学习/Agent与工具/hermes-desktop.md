# Hermes Desktop — Hermes Agent 桌面客户端

**摘要**：Hermes Agent 的原生桌面应用，提供图形化安装、配置和聊天界面，支持 macOS 和 Linux。
**标签**：#Hermes #桌面应用 #Electron #AI智能体
**创建日期**：2026-04-15
**最后更新**：2026-04-15
**来源**：

---

## 概述

Hermes Desktop 是 Hermes Agent 的原生桌面伴侣应用，将 CLI 操作封装为图形界面。
不再需要手动管理命令行，安装、配置、日常使用一站式完成。

## 核心特性

| 特性 | 说明 |
|---|---|
| 引导式安装 | 自动检测/安装 Hermes Agent，含依赖解析（Git、uv、Python 3.11+） |
| 多服务提供商 | OpenRouter、Anthropic、OpenAI、Google、xAI、Nous Portal、Qwen、MiniMax、Hugging Face、Groq 及本地模型 |
| 流式聊天 | SSE 流式传输、Markdown 渲染、语法高亮、工具进度指示 |
| Token 追踪 | 实时 prompt/completion 计数，费用显示 |
| 会话管理 | FTS5 全文搜索、日期分组、跨对话搜索 |
| 14 个工具集 | 网页、浏览器、终端、文件、代码执行、视觉、TTS 等 |
| 内存系统 | 查看/编辑内存、多种内存提供者（Honcho、Mem0 等） |
| 16 个消息网关 | Telegram、Discord、Slack、WhatsApp、Signal、钉钉、飞书、企微、微信等 |
| 计划任务 | cron 调度器，15 个交付目标 |
| 配置文件切换 | 隔离环境，独立配置 |

## 技术栈

- **Electron** 39 + **React** 19 + **TypeScript** 5.9
- **Tailwind CSS** 4 + **Vite** 7
- **better-sqlite3** — 本地会话存储 + FTS5 全文搜索

## 安装

从 [GitHub Releases](https://github.com/fathah/hermes-desktop/releases/) 下载：
- macOS：`.dmg`
- Linux：`.AppImage` 或 `.deb`
- **注意**：暂不支持 Windows

## 工作原理

1. 首次启动检测 `~/.hermes` 是否已安装
2. 未安装则运行官方安装脚本
3. 引导配置 API 提供商
4. 聊天请求通过本地 API 服务器 SSE 流式传输

## 相关页面
- [[hermes-agent]]
- [[自学习AI智能体]]
- [[Nous-Research]]
