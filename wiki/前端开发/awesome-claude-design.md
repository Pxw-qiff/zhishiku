# Awesome Claude Design — DESIGN.md 设计系统灵感集合

**摘要**：68 个即用型 DESIGN.md 设计系统模板，涵盖知名品牌的视觉语言定义，上传到 Claude Design 即可一键生成完整的设计系统（色彩 token、字体、组件、UI 套件）。
**标签**：#Claude #设计系统 #DESIGN.md #UI #前端
**创建日期**：2026-04-28
**来源**：https://github.com/VoltAgent/awesome-claude-design

---

## 概述

Awesome Claude Design 提供 68 个 `DESIGN.md` 文件，覆盖 Claude、Vercel、Stripe、Apple、Nike 等知名品牌的设计语言。上传任意一个到 Claude Design，即可在几分钟内生成：

- `README.md` — 品牌上下文、语气、视觉基础
- `colors_and_type.css` — CSS 变量、字体比例、工具类
- `preview/` — 颜色、字体、间距、组件、品牌预览卡
- 完整 UI 套件（`index.html` + 组件），应用设计系统到真实页面
- `SKILL.md` — 可移植的技能文件，未来项目复用

GitHub 1.7k+ stars，MIT 许可。

## 什么是 DESIGN.md

`DESIGN.md` 是一个纯文本 Markdown 文件，以 AI agent 可执行的格式描述品牌视觉语言。概念由 Google Stitch 首创，由 getdesign.md 构建为可对比的集合。

核心理念：**将 token、规则和设计理由放在同一个文件中**。Figma 导出告诉你用什么但跳过了为什么；品牌指南 PDF 面向人类但对 agent 太松散。`DESIGN.md` 居于中间——足够具体让 agent 做出下一个决策，又携带了理由使其在遇到未覆盖的场景时仍能保持设计系统一致性。

| 文件 | 读取者 | 定义内容 |
|------|--------|---------|
| `AGENTS.md` | 编码 Agent | 如何构建项目 |
| `DESIGN.md` | 设计 Agent（Claude Design、Stitch 等） | 项目应有的外观和感觉 |

## 使用方式

1. 从集合中选择一个设计系统灵感，下载其 `DESIGN.md`
2. 打开 Claude Design（claude.ai/design），两种方式导入：
   - **从设计系统开始**：创建新设计系统 → 上传 DESIGN.md
   - **从原型开始**：创建新原型 → 在聊天中附加 DESIGN.md → 输入"Create a design system from this DESIGN.md"

## DESIGN.md 的 9 个标准节

| # | 章节 | Claude 读取用途 |
|---|------|----------------|
| 1 | 视觉主题与氛围 | 设定基调、密度和情绪 |
| 2 | 色彩角色 | 生成 CSS 变量（语义名 + hex） |
| 3 | 排版规则 | 构建字体比例，选择 Google Fonts 替代 |
| 4 | 组件样式 | 生成按钮、输入、卡片、导航及状态 |
| 5 | 布局原则 | 间距比例、网格、留白节奏 |
| 6 | 深度与层级 | 阴影 token 和表面层级 |
| 7 | 应做与禁忌 | 生成新页面时的护栏 |
| 8 | 响应式行为 | 断点、触摸目标、折叠行为 |
| 9 | Agent 提示指南 | 嵌入生成的 SKILL.md 中的可复用提示 |

## 收录品牌（68 个）

按类别分布：

- **AI & LLM 平台**（12）：Claude、Cohere、ElevenLabs、Mistral AI、Ollama、Replicate、RunwayML 等
- **开发工具 & IDE**（7）：Cursor、Expo、Lovable、Raycast、Vercel、Warp 等
- **后端 & DevOps**（8）：ClickHouse、HashiCorp、MongoDB、PostHog、Sentry、Supabase 等
- **生产力 & SaaS**（7）：Cal.com、Linear、Notion、Resend、Zapier 等
- **设计 & 创意工具**（6）：Figma、Framer、Miro、Webflow 等
- **金融科技 & 加密**（7）：Stripe、Coinbase、Mastercard、Revolut、Wise 等
- **电商 & 零售**（4）：Airbnb、Nike、Shopify 等
- **媒体 & 消费科技**（11）：Apple、NVIDIA、Spotify、SpaceX、Uber 等
- **汽车**（6）：BMW、Bugatti、Ferrari、Lamborghini、Tesla 等

## 使用技巧

- **在新项目中启动**：Claude Design 将设计系统锚定到创建它的项目，混合品牌会搅乱 token
- **持续请求页面**：系统搭建后，"做一个定价页"或"加一个空状态"会自动保持品牌一致
- **请求变体**：亮色/暗色、紧凑/宽松、营销/应用变体，Claude 能从基础 token 干净分支
- **导出 SKILL.md**：保存到技能文件夹，未来任何 Claude 项目可直接复用该美学风格

## 许可证

仓库本身 MIT 许可。DESIGN.md 文件是基于公开可观察的设计模式创建的灵感起点，非官方设计系统，与所列公司无关联或背书。

## 相关页面

- [[ai-design-skills]] — AI 设计技能合集（Impeccable、Taste Skill 等）
- [[vitalsync-dashboard-design]] — VitalSync SaaS 仪表盘设计参考
