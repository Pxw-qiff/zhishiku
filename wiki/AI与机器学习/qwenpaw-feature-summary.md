# QwenPaw 功能总结

**摘要**：QwenPaw 是一个基于本地工作区的 AI 智能体平台，核心能力围绕技能（Skill）管理、多 Agent 协作、MCP 扩展、定时任务、记忆体系展开。
**标签**：#AI #Agent #多Agent #MCP #技能系统 #QwenPaw
**创建日期**：2026-05-08
**最后更新**：2026-05-08
**来源**：https://gitee.com/xiaolong-14/knowledge-base-system（scripts/qwen/qwenpaw功能总结.md）

---

> QwenPaw 是一个基于本地工作区的 AI 智能体平台，核心能力围绕 **技能（Skill）管理**、**多智能体（Agent）协作**、**MCP 扩展**、**定时任务**、**记忆体系** 等展开。

## 一、技能（Skill）管理

### 1.1 技能工作区

在 **工作区 / 技能** 页面可以查看所有已注册的技能卡片，每张卡片展示：名称、适用频道、更新时间、标签、描述、启用开关。

内置多种开箱即用的技能：

- **bilibili 技术探索**：聚合 B 站 AI、技术、开源相关视频
- **browser_cdp / browser_visible**：基于 Chrome DevTools Protocol 控制本地浏览器
- **channel_message**：主动向指定 session/channel 发消息
- **chat_with_agent**：调用其它 Agent 协作（多 Agent 相互调用的关键能力）
- **cron**：定时/周期任务管理
- **dingtalk_channel**：对接钉钉作为 IM 接入端
- **docx / file_reader**：文档读取
- **gemini_vision**：Google Gemini 多模态识图

### 1.2 技能导入

支持多种导入方式：
1. **从法随配置导入**
2. **同步到剪贴板**
3. **通过 zip 上传**（打包后的 `xxx_skill.zip`）
4. **从 Skills Hub 导入技能**
5. **批量操作 / 创建技能**

> 导入的技能必须符合 **标准 SKILL 格式**，平台会在导入时做格式校验。

### 1.3 创建技能

点击 **创建技能** 打开右侧表单，字段包括：

| 字段 | 说明 |
| --- | --- |
| `Name` | 技能英文标识，例如 `weather_query` |
| `Content` | 技能正文（Markdown 格式），需包含 YAML front-matter + 正文内容 |
| `适用频道` | `all` 或指定频道 |
| `标签` | 可多选 |
| `备注` | 自由填写 |

同时支持 **AI 优化** 按钮，由模型协助完善 SKILL 描述。

### 1.4 SKILL 标准格式

SKILL 文件采用 YAML front-matter + Markdown 正文结构：
- 头部元信息：`name`、`description`、`metadata`（含平台扩展如 `qwenpaw.emoji`、`requires`）
- 正文固定章节：**什么时候用 / 使用前准备 / 执行流程 / 示例 / 技术细节**
- 执行部分以 **调用脚本** 落地，入参/出参 JSON 约定清晰，便于 Agent 自动化调用

```markdown
---
name: gemini_vision
description: 通过 Google Gemini API 识别图片内容。
metadata:
  qwenpaw:
    emoji: "👁️"
    requires: {}
---

# Vision（图片识别）

## 什么时候用
- 用户发送了图片让你识别、描述、分析、提取文字

## 执行流程
### 第 1 步：确认图片路径
### 第 2 步：调用识别脚本
### 第 3 步：处理结果
```

## 二、智能体（Agent）管理

在 **设置 / 智能体管理** 页面可创建和维护多个 Agent，每个 Agent 拥有独立的 **工作区路径、配置、技能集、记忆**。

默认内置：
- **默认智能体**（`default`）：通用助手
- **QA Agent**（`QwenPaw_QA_Agent_0.2`）：官方 Q&A 助手

### Agent 间相互调用

通过 `chat_with_agent` 技能，一个 Agent 可以把任务委托给另一个 Agent：

```json
{
  "to_agent": "QwenPaw_QA_Agent_0.2",
  "text": "[Agent default requesting] 请帮我提供 QwenPaw 的使用教程..."
}
```

### 功能矩阵

| 模块 | 能力概述 |
| --- | --- |
| 模型 | 支持 OpenAI / Anthropic / Gemini / GLM / LandScape 等 |
| 技能 | 内置 cron、PDF/Office 处理、浏览器控制等；支持自定义 |
| MCP | 支持 `stdio` / `streamable_http` / `sse` 三种传输方式 |
| 多智能体 | 每个 Agent 独立工作区、配置、技能、记忆；支持协作 |
| 记忆 | `MEMORY.md`（长期）+ `memory/` 目录（短期）+ 语义搜索 |
| 内置工具 | Shell 命令、文件读写、浏览器控制、截图、Token 统计 |
| 定时任务 | `qwenpaw cron list/add/remove` |
| 插件 | 可注册自定义 Provider 等扩展能力 |
| 安全 | Tool Guard 防护规则、屏蔽危险操作 |

### 快速上手

```bash
pip install qwenpaw
qwenpaw init      # 交互式初始化
qwenpaw app       # 启动
```

## 三、功能全景小结

- **技能体系**：标准 SKILL 格式 + 校验，支持 zip / Skills Hub / 手动创建
- **多 Agent 协作**：独立工作区 + `chat_with_agent` 互调
- **MCP 扩展**：可接入外部工具服务（stdio / SSE / streamable_http）
- **记忆 + 定时任务 + 内置工具**：构建可长期运行的自动化助手
- **安全守护**：Tool Guard 规则拦截危险操作

> 适用场景：个人本地 AI 工作台、私有化多 Agent 编排平台、可扩展的 CLI/桌面助手。

## 相关页面

- [[langchain4j-agents]] — LangChain4j 多 Agent 编排（Java 声明式注解方式）
- [[swarm-多代理协作系统实现]] — Swarm 多代理协作（进程级隔离）
- [[claude-mem]] — Claude Code 持久化记忆系统
