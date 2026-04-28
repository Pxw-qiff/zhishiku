# claude-mem — Claude Code 持久化记忆系统

**摘要**：claude-mem 是为 Claude Code 构建的跨会话持久化记忆系统，通过生命周期钩子自动捕获工具使用观察，生成语义摘要并注入后续会话上下文。
**标签**：#Claude-Code #持久化记忆 #上下文管理 #MCP #会话管理
**创建日期**：2026-04-28
**来源**：https://github.com/thedotmack/claude-mem

---

## 概述

Claude Code 会话是无状态的——会话结束后，关于项目的所有上下文（决策、修复的 bug、学到的模式）全部丢失。claude-mem 通过自动捕获会话中的工具使用观察、生成语义摘要、并在新会话启动时注入历史上下文，实现了跨会话的知识连续性。

- **作者**：Alex Newman (@thedotmack)
- **协议**：AGPL-3.0
- **技术栈**：TypeScript / Node.js / Bun
- **最新版本**：v12.4.7（2026-04-26）
- **支持 IDE**：Claude Code、Gemini CLI、OpenCode

## 核心架构

### 六大组件

| 组件 | 职责 |
|------|------|
| **生命周期钩子** | 5 个钩子 + 智能安装脚本，贯穿会话全生命周期 |
| **Worker Service** | HTTP API（端口 37777），处理观察存储、检索和搜索 |
| **SQLite 数据库** | 主存储，支持 FTS5 全文检索 |
| **ChromaDB 向量数据库** | 混合语义 + 关键词搜索 |
| **MCP Server** | 4 个 MCP 工具，供 AI 主动查询记忆 |
| **Web Viewer** | `http://localhost:37777` 实时记忆流可视化 |

### 生命周期钩子

```
SessionStart → 注入历史上下文
UserPromptSubmit → 用户提交提示时触发
PostToolUse → 每次工具调用后捕获观察
Stop → Claude 停止生成时触发
SessionEnd → 生成摘要并持久化
```

### 渐进式披露搜索（Progressive Disclosure）

三层工作流，实现约 10 倍 token 节省：

1. **`search`** — 返回紧凑索引（~50-100 tokens/条）
2. **`timeline`** — 获取结果周围的时间线上下文
3. **`get_observations`** — 仅对过滤后的 ID 获取完整详情（~500-1000 tokens/条）

## 安装与使用

### 安装

```bash
npx claude-mem install
```

其他安装方式：
- **Gemini CLI**：`npx claude-mem install --ide gemini-cli`
- **OpenCode**：`npx claude-mem install --ide opencode`
- **插件市场**：`/plugin marketplace add thedotmack/claude-mem`

> ⚠️ `npm install -g claude-mem` 仅安装 SDK，不会注册钩子和 Worker Service。始终使用 `npx claude-mem install`。

### 系统要求

- Node.js >= 18.0.0
- Bun（自动安装）
- uv（Python 包管理器，用于向量搜索，自动安装）

### 配置

设置文件：`~/.claude-mem/settings.json`（自动创建）

```json
{ "CLAUDE_MEM_MODE": "code--zh" }
```

支持语言模式：`code`（英文默认）、`code--zh`（简体中文）、`code--ja`（日语）等。

### 使用

安装后重启 Claude Code 即可，**完全自动运行**，无需手动干预。新会话自动获得历史上下文。

## 附加能力（Skills）

| Skill | 功能 |
|-------|------|
| `mem-search` | 搜索持久化跨会话记忆数据库 |
| `do` | 使用子代理执行分阶段实施计划 |
| `knowledge-agent` | 从观察中构建和查询 AI 知识库 |
| `make-plan` | 创建详细实施计划 |
| `smart-explore` | 基于 tree-sitter AST 的 token 优化代码搜索 |
| `version-bump` | 自动语义版本控制和发布工作流 |
| `timeline-report` | 生成项目开发历史叙事报告 |

## 隐私控制

使用 `<private>` 标签排除敏感内容，被标记的内容不会被记忆系统捕获。

## 与上下文压缩策略的关系

claude-mem 解决的是**跨会话**的上下文持久化问题，而 [[llm-上下文窗口压缩策略]] 解决的是**单会话内**的上下文窗口管理。两者互补：
- 单会话内：压缩策略控制上下文窗口大小
- 跨会话：claude-mem 保留关键知识供后续会话使用

## 相关页面
- [[llm-上下文窗口压缩策略]] — 单会话内的上下文压缩方案
- [[hermes-agent]] — 另一个 AI 智能体增强项目（Nous Research）
