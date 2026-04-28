---
title: "fathah/hermes-desktop: Desktop Companion for Hermes Agent"
source: "https://github.com/fathah/hermes-desktop?tab=readme-ov-file"
author:
published:
created: 2026-04-15
description: "Desktop Companion for Hermes Agent. Contribute to fathah/hermes-desktop development by creating an account on GitHub."
tags:
  - "clippings"
---
[![HERMES DESKTOP](https://private-user-images.githubusercontent.com/48355244/573190631-80585955-3bae-4aee-af90-a1e61757ccb8.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzMxOTA2MzEtODA1ODU5NTUtM2JhZS00YWVlLWFmOTAtYTFlNjE3NTdjY2I4LnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWQzYTBhYWFkMGJhMGZmZTdlZjJjYTkwYzQ3MDI5NzYyNTQ5YjUwMTc3M2ZlNDc3MTY1MTQwMmJiN2FkOGM0OTcmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.Njx177mKY6ijh9d5ybFGecRneWkFq4gU-LC2G-_xVO8)](https://private-user-images.githubusercontent.com/48355244/573190631-80585955-3bae-4aee-af90-a1e61757ccb8.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzMxOTA2MzEtODA1ODU5NTUtM2JhZS00YWVlLWFmOTAtYTFlNjE3NTdjY2I4LnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWQzYTBhYWFkMGJhMGZmZTdlZjJjYTkwYzQ3MDI5NzYyNTQ5YjUwMTc3M2ZlNDc3MTY1MTQwMmJiN2FkOGM0OTcmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.Njx177mKY6ijh9d5ybFGecRneWkFq4gU-LC2G-_xVO8)  

> **该项目正在积极开发中。** 功能可能会变化，有些东西可能会损坏。如果你遇到问题或有想法，就 [开启问题](https://github.com/fathah/hermes-desktop/issues) 。欢迎大家的贡献！

Hermes Desktop 是一款原生桌面应用，用于安装、配置并与 [Hermes Agent 聊天——Hermes Agent](https://github.com/NousResearch/hermes-agent) 是一款具备工具使用、多平台消息和封闭学习循环的自我提升型 AI 助手。

应用不再手动管理CLI，而是在一个地方完成安装、提供商设置和日常使用流程。它使用官方的Hermes安装脚本，存储在 ，并为你提供聊天、会话、个人资料、内存、技能、工具、日程、消息网关等图形界面。 `~/.hermes`

## 安装

[从发布](https://github.com/fathah/hermes-desktop/releases/) 页面下载最新版本。

| 纲领 | 档案 |
| --- | --- |
| macOS | `.dmg` |
| Linux | `.AppImage` 或`.deb` |

> **macOS用户：** 该应用没有代码签名或公证。macOS会在首次启动时阻止它。安装后请执行以下操作：
> 
> ```
> xattr -cr "/Applications/Hermes Agent.app"
> ```
> 
> 或者右键点击应用→ **打开** →确认对话框中的 **打开** 。

## 特色

- Hermes Agent **的引导性首次运行安装** ，支持进度跟踪和依赖性解决
- **多服务提供商支持** — OpenRouter、Anthropic、OpenAI、Google（Gemini）、xAI（Grok）、Nous Portal、Qwen、MiniMax、Hugging Face、Groq 以及本地兼容 OpenAI 的终端（LM Studio、Ollama、vLLM 和 llama.cpp）
- 带 SSE 流式的 **流式聊天界面** 、工具进度指示器、Markdown 渲染和语法高亮
- **代币使用跟踪** ——实时提示/完成代币计数和聊天页脚显示费用，还有斜杠命令 `/usage`
- **22个斜杠命令** ——， ， ， ， `/new` `/clear` `/fast` `/web` `/image` `/browse` `/code` `/shell` `/usage` `/help` `/tools` `/skills` `/model` `/memory` `/persona` `/version` `/compact` `/compress` `/undo` `/retry` `/debug` `/status`
- **会话管理** ——全文搜索（SQLite FTS5）、日期分组历史、简易及跨对话搜索
- **配置文件切换** ——创建、删除和切换具有隔离配置的 Hermes 独立环境
- **14个工具集** ——网页、浏览器、终端、文件、代码执行、视觉、图像生成、TTS、技能、内存、会话搜索、澄清、委派、MoA和任务规划
- **内存系统** ——查看/编辑内存条目、用户配置文件内存、容量跟踪和可发现内存提供者（Honcho、Hindsight、Mem0、RetainDB、Supermemory、ByteRover）
- **Persona 编辑器** ——编辑并重置经纪人的 SOUL.md 个性
- **保存模型** ——跨供应商模型配置的CRUD管理
- **计划任务** ——cron工作生成器（分钟、按小时、按日、按周、自定义Cron），包含15个交付目标
- **16个消息网关** ——Telegram、Discord、Slack、WhatsApp、Signal、Matrix、Mattermost、电子邮件（IMAP/SMTP）、短信（Twilio/Vonage）、iMessage（BlueBubbles）、DingTalk、Feishu/Lark、WeCom、微信（iLink机器人）、Webhooks、Home Assistant
- **Hermes Office （Claw3d）** — 带有开发服务器和适配器管理的可视化3D接口
- **备份、导入和调试转储** ——完整数据备份/恢复和设置中的系统诊断
- **日志查看器** ——直接从设置界面查看网关和代理日志
- **自动更新器** ——通过electron更新器检查并安装更新
- **i18N Ready** — 国际化框架，英文本地覆盖所有屏幕，供社区翻译使用
- **测试套件** — SSE 解析器、IPC 处理程序、预加载 API 表面、安装工具和常量验证，使用 Vitest

## 预览

| **办公室**   [![Office](https://private-user-images.githubusercontent.com/48355244/573531484-214bfa60-48ec-4449-be40-370628205147.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzE0ODQtMjE0YmZhNjAtNDhlYy00NDQ5LWJlNDAtMzcwNjI4MjA1MTQ3LnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPTlhMWE4ZmMwY2EyNzY0YjY5ODUyNTI4OTg1NzhiNDRmZGU3MGExODUxZTRmNzI1NjkwYmQ4MGI0ZTBjODM0YWMmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.h68yaodWupceU5Lalee_PTu-_lDxzZ8gvyvXvzCsfFQ)](https://private-user-images.githubusercontent.com/48355244/573531484-214bfa60-48ec-4449-be40-370628205147.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzE0ODQtMjE0YmZhNjAtNDhlYy00NDQ5LWJlNDAtMzcwNjI4MjA1MTQ3LnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPTlhMWE4ZmMwY2EyNzY0YjY5ODUyNTI4OTg1NzhiNDRmZGU3MGExODUxZTRmNzI1NjkwYmQ4MGI0ZTBjODM0YWMmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.h68yaodWupceU5Lalee_PTu-_lDxzZ8gvyvXvzCsfFQ) | **聊天**   [![Chat](https://private-user-images.githubusercontent.com/48355244/573532856-ca84a56c-4d14-4775-96bb-c725069988be.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzI4NTYtY2E4NGE1NmMtNGQxNC00Nzc1LTk2YmItYzcyNTA2OTk4OGJlLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPTA4YzE3OWRlMzc0NGEwOGI0MzQ2MjE1MWMyYmE0ZGRjYTU3YTNhZDlhMWU3ZjYwMTM1ZTVjZmFmODRmN2NhOWUmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.jPCkNkNExdhsACCdLm2SM6X7eD8c--Qd6kgVtfmV2hI)](https://private-user-images.githubusercontent.com/48355244/573532856-ca84a56c-4d14-4775-96bb-c725069988be.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzI4NTYtY2E4NGE1NmMtNGQxNC00Nzc1LTk2YmItYzcyNTA2OTk4OGJlLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPTA4YzE3OWRlMzc0NGEwOGI0MzQ2MjE1MWMyYmE0ZGRjYTU3YTNhZDlhMWU3ZjYwMTM1ZTVjZmFmODRmN2NhOWUmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.jPCkNkNExdhsACCdLm2SM6X7eD8c--Qd6kgVtfmV2hI) |
| --- | --- |
| **简介**   [![Profiles](https://private-user-images.githubusercontent.com/48355244/573532873-bd812e4a-bbdc-4141-b3a8-1ab5b0e561d4.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzI4NzMtYmQ4MTJlNGEtYmJkYy00MTQxLWIzYTgtMWFiNWIwZTU2MWQ0LnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWFmODhlMDAzYjcwOGE2M2ExYzIxMDFkOTMzYjdjNGFlNzFkNjk2MWU0MmNkMTFkMjg4MGQ1YmViZTNiZDM0MmQmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.t5-u80FQ9rCyZrJtXPhuhEXn34_s9wxjLX4cgxVMxwA)](https://private-user-images.githubusercontent.com/48355244/573532873-bd812e4a-bbdc-4141-b3a8-1ab5b0e561d4.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzI4NzMtYmQ4MTJlNGEtYmJkYy00MTQxLWIzYTgtMWFiNWIwZTU2MWQ0LnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWFmODhlMDAzYjcwOGE2M2ExYzIxMDFkOTMzYjdjNGFlNzFkNjk2MWU0MmNkMTFkMjg4MGQ1YmViZTNiZDM0MmQmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.t5-u80FQ9rCyZrJtXPhuhEXn34_s9wxjLX4cgxVMxwA) | **工具**   [![Tools](https://private-user-images.githubusercontent.com/48355244/573532893-ad051fbe-055d-40d2-b6dd-959c522412d2.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzI4OTMtYWQwNTFmYmUtMDU1ZC00MGQyLWI2ZGQtOTU5YzUyMjQxMmQyLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWU5MGU5ZTg1YzE5YmYyZjdiYTA5M2QwMjhhZGFlMDZkYzk1NmEzYzM3ZmI5ZWQ5MzIwM2JmYTVlY2RkMDNiZDImWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.84kR1LplHzXZCAba0esuStrY3LgrKk2k5hh4s1v7sUQ)](https://private-user-images.githubusercontent.com/48355244/573532893-ad051fbe-055d-40d2-b6dd-959c522412d2.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzI4OTMtYWQwNTFmYmUtMDU1ZC00MGQyLWI2ZGQtOTU5YzUyMjQxMmQyLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWU5MGU5ZTg1YzE5YmYyZjdiYTA5M2QwMjhhZGFlMDZkYzk1NmEzYzM3ZmI5ZWQ5MzIwM2JmYTVlY2RkMDNiZDImWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.84kR1LplHzXZCAba0esuStrY3LgrKk2k5hh4s1v7sUQ) |
| **背景设定**   [![Settings](https://private-user-images.githubusercontent.com/48355244/573533033-b3f7e0d8-b087-4935-b57c-f8db30491f2e.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzMwMzMtYjNmN2UwZDgtYjA4Ny00OTM1LWI1N2MtZjhkYjMwNDkxZjJlLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWQ2MDZkMzk0MDdiMTYzNWY5YWQ0YmI3N2QzODZlMmVjMzVmYmE1MWYyNWYzZmJhNzc0M2VmNTRhYWNhNmQyZjQmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.5Xuw1MpLyuqKAxZzdZzh508X8nW_Jb1NZevcdD6uQSY)](https://private-user-images.githubusercontent.com/48355244/573533033-b3f7e0d8-b087-4935-b57c-f8db30491f2e.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzMwMzMtYjNmN2UwZDgtYjA4Ny00OTM1LWI1N2MtZjhkYjMwNDkxZjJlLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWQ2MDZkMzk0MDdiMTYzNWY5YWQ0YmI3N2QzODZlMmVjMzVmYmE1MWYyNWYzZmJhNzc0M2VmNTRhYWNhNmQyZjQmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.5Xuw1MpLyuqKAxZzdZzh508X8nW_Jb1NZevcdD6uQSY) | **技能**   [![Skills](https://private-user-images.githubusercontent.com/48355244/573533216-508c3501-52eb-419d-8cfd-06268875ff62.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzMyMTYtNTA4YzM1MDEtNTJlYi00MTlkLThjZmQtMDYyNjg4NzVmZjYyLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWIzZWEyOGM3ZmM0NzA1MDhiMjQ2OTc4NzFhZDY5YWFmZDE2MDIyMzg0OTgyNTYyZTE3ZDY1ODYyNmVkYmFkMzMmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.ZlV0RuOu4C9QXU9Uy6kVA6FDUYZH5BoVj64WfQDLaTI)](https://private-user-images.githubusercontent.com/48355244/573533216-508c3501-52eb-419d-8cfd-06268875ff62.png?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3NzYyNTQ2NTUsIm5iZiI6MTc3NjI1NDM1NSwicGF0aCI6Ii80ODM1NTI0NC81NzM1MzMyMTYtNTA4YzM1MDEtNTJlYi00MTlkLThjZmQtMDYyNjg4NzVmZjYyLnBuZz9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjA0MTUlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYwNDE1VDExNTkxNVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPWIzZWEyOGM3ZmM0NzA1MDhiMjQ2OTc4NzFhZDY5YWFmZDE2MDIyMzg0OTgyNTYyZTE3ZDY1ODYyNmVkYmFkMzMmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT1pbWFnZSUyRnBuZyJ9.ZlV0RuOu4C9QXU9Uy6kVA6FDUYZH5BoVj64WfQDLaTI) |

## 工作原理

首次发布时，应用：

1. 检查Hermes是否已经安装在 。 `~/.hermes`
2. 如果没安装，运行带有依赖解析的官方Hermes安装程序（Git、uv、Python 3.11+）。
3. 提示API提供者或本地模型端点。
4. 通过Hermes配置文件保存提供者配置和API密钥。
5. 设置完成后启动主工作区。

聊天请求通过本地API服务器（）进行SSE流式传输。桌面应用实时解析流，实时渲染工具进度、降价内容和令牌使用情况。 `http://127.0.0.1:8642`

## 屏幕

| 屏幕 | 描述 |
| --- | --- |
| **聊天** | 带斜杠命令、工具进度和令牌追踪的流式对话界面 |
| **录音** | 浏览、搜索并恢复以往的对话 |
| **代理人** | 创建、删除和切换Hermes配置文件 |
| **技能** | 浏览、安装和管理捆绑和已安装的技能 |
| **模型** | 管理每个提供者保存的模型配置 |
| **记忆** | 查看/编辑内存条目、用户配置文件及配置内存提供者 |
| **灵魂乐** | 编辑活跃资料的人物形象（SOUL.md） |
| **工具** | 启用或禁用单个工具集 |
| **赛程表** | 创建和管理带有交付目标的 cron 作业 |
| **门户** | 配置和控制消息平台集成 |
| **办公室** | Claw3d 可视化界面的设置与管理 |
| **背景设定** | 提供商配置、凭证池、备份/导入、日志查看器、网络设置、主题 |

## 支持的供应商

### LLM 提供者

| 提供者 | 注释 |
| --- | --- |
| **OpenRouter** | 通过单一API支持200+型号（推荐） |
| **人为** | 直接 Claude 访问 |
| **OpenAI** | 直接访问GPT |
| **谷歌（双子座）** | 谷歌人工智能工作室 |
| **xAI（格罗克）** | Grok 模型 |
| **诺斯传送门** | 免费套餐 |
| **Qwen** | QwenAI模型 |
| **迷你极限** | 全球和中国端点 |
| **拥抱脸** | 通过高频推断的20+开放模型 |
| **格罗克** | 快速推断（语音/短期时效） |
| **本地/自定义** | 任何兼容 OpenAI 的端点 |

本地预设包含了LM Studio、Ollama、vLLM和llama.cpp。

### 消息平台

Telegram、Discord、Slack、WhatsApp、Signal、Matrix/Element、Mattermost、电子邮件（IMAP/SMTP）、短信（Twilio 和 Vonage）、iMessage（BlueBubbles）、DingTalk、Feishu/Lark、WeCom、微信（iLink 机器人）、Webhooks 和 Home Assistant。

### 工具集成

Exa Search、Parallel API、Tavily、Firecrawl、FAL.ai（图片生成）、Honcho、Browserbase、权重与偏见以及 Tinker。

## 发展

### 前提条件

- Node.js和NPM
- Hermes 安装程序的类 Unix shell 环境
- 首次安装时下载Hermes的网络访问权限

### 安装依赖

```
npm install
```

### 应用正在开发中启动

```
npm run dev
```

### 运行检验

```
npm run lint
npm run typecheck
```

### 运行测试

```
npm run test
npm run test:watch
```

### Build the desktop app

```
npm run build
```

Platform packaging:

```
npm run build:mac
npm run build:win
npm run build:linux
```

## First-Time Setup

When the app opens for the first time, it will either detect an existing Hermes installation or offer to install it for you.

Supported setup paths in the UI:

- `OpenRouter`
- `Anthropic`
- `OpenAI`
- `Local LLM` via an OpenAI-compatible base URL

Local presets are included for:

- LM Studio
- Ollama
- vLLM
- llama.cpp

Hermes files are managed in:

- `~/.hermes`
- `~/.hermes/.env`
- `~/.hermes/config.yaml`
- `~/.hermes/hermes-agent`
- `~/.hermes/profiles/` — named profile directories
- `~/.hermes/state.db` — session history database
- `~/.hermes/cron/jobs.json` — scheduled tasks

## Tech Stack

- **Electron** 39 — cross-platform desktop shell
- **React** 19 — UI framework
- **TypeScript** 5.9 — type safety across main and renderer processes
- **Tailwind CSS** 4 — utility-first styling
- **Vite** 7 + electron-vite — fast dev server and build tooling
- **better-sqlite3** — local session storage with FTS5 full-text search
- **i18next** — internationalization framework
- **Vitest** — test runner

## Notes

- The desktop app depends on the upstream Hermes Agent project for agent behavior and tool execution.
- The built-in installer runs the official Hermes install script with, then completes provider configuration in the GUI.`--skip-setup`
- Local model providers do not require an API key, but the compatible server must already be running.
- Alternative npm registry routes are supported for environments with restricted network access.

## Contributing

Contributions are welcome! Check out the [Contributing Guide](https://github.com/fathah/hermes-desktop/blob/main/CONTRIBUTING.md) to get started. If you're not sure where to begin, take a look at the [open issues](https://github.com/NousResearch/hermes-desktop/issues). Found a bug or have a feature request? [File an issue](https://github.com/NousResearch/hermes-desktop/issues/new).