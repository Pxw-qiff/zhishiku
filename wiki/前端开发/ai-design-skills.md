# AI 设计技能（Design Skills）合集

**摘要**：整理主流 AI 编程工具（Claude Code 等）的设计 Skill，用于提升 AI 生成前端 UI 的质量。
**标签**：#前端设计 #Claude-Code #AI编程 #Design-Skill
**创建日期**：2026-04-17
**最后更新**：2026-04-17
**来源**：网络搜索整理

---

## 概述

Design Skill 是一种可安装到 AI 编程工具（如 Claude Code、Cursor、Windsurf 等）的提示词框架，相当于给 AI 安装"专业设计师大脑插件"。它们通过 `SKILL.md` 文件或项目配置文件的形式工作，让 AI 在生成代码时遵循专业设计原则，避免产出同质化的紫色渐变、默认 Inter 字体等"AI味"UI。

---

## 1. Impeccable

- **作者**：Paul Bakaus（pbakaus）
- **仓库**：github.com/pbakaus/impeccable
- **官网**：impeccable.style（中文站：impeccable.cn）
- **价格**：免费
- **定位**：目前公认**最佳的综合设计 Skill**

基于 Anthropic 官方 `frontend-design` skill 增强，覆盖 **7 个设计维度**的深度参考知识。内置 17 个设计命令（如 `/polish`、`/audit`），每次 AI 写代码时自动加载。

**核心价值**：
- 解决 AI 默认生成同质化设计（紫色渐变、Inter 字体、嵌套卡片）的问题
- 教会 AI 真正的设计词汇和原则
- 跨工具兼容：Claude Code、Cursor、Codex CLI、Copilot 等

---

## 2. Taste Skill

- **作者**：Leonxlnx
- **仓库**：github.com/Leonxlnx/taste-skill
- **价格**：免费
- **定位**：追求 Awwwards 级别前端设计的可调参数 Skill

覆盖布局、字体排版、配色、间距和动效五大维度。最大特色是提供**可调参数**：设计方差、动效强度等，可根据项目需求微调 AI 的设计输出风格。

---

## 3. Motion AI Kit

- **作者**：motion.dev 官方
- **官网**：motion.dev/docs/ai-kit
- **价格**：$299（付费）
- **定位**：专注于**动效与性能优化**

让 LLM 成为动画专家，提供准确的 Motion 动画库 API 知识（支持 JavaScript、React、Vue），防止 AI 幻觉生成错误的动画代码。

**包含功能**：
- CSS spring 动画生成
- 动画性能审计
- 过渡效果可视化

---

## 4. Better Icons

- **仓库**：GitHub star666/BetterIcons
- **价格**：免费
- **定位**：专注 SVG 图标生成优化

帮助 AI 生成更专业的 SVG 图标，支持 Claude Code、OpenCode、Windsurf、VS Code (Copilot) 等平台。

---

## 5. design.md（项目设计规范）

- **定位**：项目级别的设计规范文件，不是独立 Skill

在项目根目录放置 `design.md`，为 AI 提供项目特定的设计系统参数（配色、字体、间距、组件风格等）。与 Skill 互补使用：

| 类型 | 范围 | 作用 |
|------|------|------|
| Skill（如 Impeccable） | 全局/跨项目 | 教 AI "如何设计"（原则与最佳实践） |
| design.md | 单个项目 | 告诉 AI "这个项目的设计规范是什么"（具体参数） |

---

## 推荐组合

- **日常项目**：Impeccable + design.md
- **追求极致品质**：Impeccable + Taste Skill + design.md
- **需要动效**：Impeccable + Motion AI Kit + design.md

## 相关页面

- [[设计师与AI的共处之道]]
- [[从AI生成UI中提取设计经验]]
- [[awesome-claude-design]] — 68 个品牌 DESIGN.md 模板，Claude Design 一键生成设计系统
- [[minimalist-entrepreneur-skills]] — 极简创业技能包（另一类 Skill 应用）
- [[knowledge-base-retrieval-skill]] — 知识库检索 Skill（另一类跨平台 Skill 应用）
