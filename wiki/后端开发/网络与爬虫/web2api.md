# Web2API — 网页 AI 转标准 API 桥接服务

**摘要**：将网页端 AI 服务（Claude Web 等）通过浏览器自动化包装成 OpenAI / Anthropic 兼容 API，支持流式输出、图片输入、工具调用，让现有 SDK 和客户端（Cursor 等）无需改动即可调用。
**标签**：#API代理 #Claude #OpenAI兼容 #浏览器自动化 #反向代理
**创建日期**：2026-04-28
**来源**：https://github.com/caiwuu/web2api

---

## 概述

Web2API 是一个桥接服务，通过真实浏览器环境（fingerprint-chromium）操作网页端 AI，将其响应转换为标准 API 格式。选择浏览器自动化而非直接封装网络包，是因为登录态、前端协议、风控和会话复用都依赖真实浏览器环境。

GitHub 520+ stars，Python 实现，MIT 许可。

## 核心功能

- 支持图片输入（OpenAI `image_url` 和 Anthropic `image` base64 格式）
- 流式/非流式输出
- Tagged tool protocol 工具调用
- OpenAI / Anthropic 双协议兼容
- 可视化配置页（代理组、账号池、指纹、时区等）
- 账号池与代理组管理

## 部署方式

### Docker（推荐）

```bash
mkdir web2api && cd web2api
mkdir -p docker-data && curl -sL -o docker-data/config.yaml \
  https://raw.githubusercontent.com/caiwuu/web2api/master/docker/config.container.yaml

docker run -d --name web2api --restart unless-stopped --shm-size=1g \
  -p 9000:9000 -v "$(pwd)/docker-data:/data" ghcr.io/caiwuu/web2api:latest
```

启动后：API `http://127.0.0.1:9000`，配置页 `http://127.0.0.1:9000/config`。

### 源码启动

环境要求：Python 3.12+、uv、fingerprint-chromium、可用代理、Claude sessionKey。

```bash
git clone https://github.com/caiwuu/web2api.git && cd web2api
uv sync
uv run python main.py
```

Linux 无显示器建议用 Xvfb 虚拟屏幕（兼容性比 headless 更稳）。

## API 路由

| 协议 | 端点 |
|------|------|
| OpenAI | `GET /openai/{provider}/v1/models` |
| OpenAI | `POST /openai/{provider}/v1/chat/completions` |
| Anthropic | `GET /anthropic/{provider}/v1/models` |
| Anthropic | `POST /anthropic/{provider}/v1/messages` |

`{provider}` 对应配置中的账号 type（如 `claude`）。

## 项目结构

| 目录/文件 | 职责 |
|----------|------|
| `main.py` | 服务入口 |
| `core/app.py` | 应用组装 |
| `core/api/` | OpenAI / Anthropic 兼容接口 |
| `core/plugin/` | 站点插件 |
| `core/runtime/` | 浏览器、tab、会话调度 |

## 会话机制

项目将会话 ID 以不可见零宽字符附在 assistant 回复末尾，用于下一轮复用会话。使用 OpenAI SDK / Cursor 通常无需关注，但自行保存聊天记录时不要清洗零宽字符。

## 安全注意

- 不要提交 `db.sqlite3`、代理账号密码、sessionKey、抓包数据到公开仓库
- 不要在同一代理组下堆积同类型账号，建议分散到不同 IP 降低风控风险

## 同类项目

| 项目 | 目标平台 | 语言 | 特点 |
|------|---------|------|------|
| **caiwuu/web2api**（本页） | Claude Web | Python | 双协议、账号池、可视化配置 |
| **IzumiShiroB/Web2API** | DeepSeek、豆包 | Python | Playwright 自动化，仅 Windows，GUI 启动器 |
| **Mag1cFall/Gemini-Web2API** | Google Gemini Web | Go | OpenAI 兼容，专注 Gemini |

## 相关页面

- [[claude-desktop-zh-cn]] — Claude Desktop 简体中文语言包
