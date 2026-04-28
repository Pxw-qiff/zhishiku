# 极简创业技能包 — Claude Code 创业方法论插件

**摘要**：Gumroad 创始人 Sahil Lavingia 基于其著作《The Minimalist Entrepreneur》开发的 Claude Code 插件，包含 10 个交互式创业方法论技能，覆盖从社区发现到商业决策审查的全流程。
**标签**：#Claude-Code #Skill插件 #创业方法论 #极简创业 #商业决策
**创建日期**：2026-04-28
**来源**：https://github.com/slavingia/skills

---

## 概述

slavingia/skills 是 Gumroad 创始人 Sahil Lavingia 发布的 Claude Code 插件，将其畅销书《The Minimalist Entrepreneur》的创业方法论封装为 10 个可交互式调用的 Skill。每个 Skill 通过 `SKILL.md` 文件定义系统提示词，让 Claude 扮演"极简创业顾问"角色，引导用户完成从社区发现到商业决策审查的完整创业旅程。

GitHub 8300+ stars，MIT 许可。

## 安装方式

```bash
# Claude Code 内执行
/plugin marketplace add slavingia/skills
/plugin install minimalist-entrepreneur

# 或从本地克隆安装
git clone https://github.com/slavingia/skills.git ~/.claude/plugins/skills
/plugin marketplace add ~/.claude/plugins/skills
/plugin install minimalist-entrepreneur
```

## 10 个技能一览

| 技能 | 命令 | 使用场景 | 详细页面 |
|------|------|----------|----------|
| **Find Community** | `/find-community` | 寻找商业创意起点，发现你所属的社区 | [[me-skill-find-community]] |
| **Validate Idea** | `/validate-idea` | 在写代码前验证想法是否值得投入 | [[me-skill-validate-idea]] |
| **MVP** | `/mvp` | 构建最小可行产品，控制范围 | [[me-skill-mvp]] |
| **Processize** | `/processize` | 先手动交付价值，再考虑写代码 | [[me-skill-processize]] |
| **First Customers** | `/first-customers` | 获取前 100 个客户的策略 | [[me-skill-first-customers]] |
| **Pricing** | `/pricing` | 定价策略，考虑价格变更 | [[me-skill-pricing]] |
| **Marketing Plan** | `/marketing-plan` | 有 PMF 后，通过内容营销扩展 | [[me-skill-marketing-plan]] |
| **Grow Sustainably** | `/grow-sustainably` | 支出、招聘、规模化决策 | [[me-skill-grow-sustainably]] |
| **Company Values** | `/company-values` | 定义企业文化，准备招聘 | [[me-skill-company-values]] |
| **Minimalist Review** | `/minimalist-review` | 对任何商业决策做极简主义审查 | [[me-skill-minimalist-review]] |

## 创业旅程递进路径

10 个技能按书中的创业旅程排列：

1. **社区** → 从你已有的社区出发，而非从产品创意出发
2. **验证** → 通过销售验证想法，而非构建
3. **流程化** → 先手动交付价值，写下"魔法纸"流程
4. **构建** → MVP 只做一件事，能在一个周末内完成
5. **销售** → 按同心圆逐步外扩：亲友 → 社区 → 陌生人
6. **定价** → 从第一天开始收费，免费和 1 元之间有巨大鸿沟
7. **营销** → 先花时间（内容）再花钱（广告），教育→激励→娱乐三层递进
8. **增长** → 利润 = 无限跑道，软件优先于人力，外包优先于全职
9. **文化** → 价值观用故事表达而非口号，先定文化再招人
10. **审查** → 8 条原则检验任何商业决策

## Skill 实现方式

每个 Skill 是一个 `skills/{name}/SKILL.md` 文件，包含：
- YAML frontmatter（name、description）
- 角色设定（"You are a business advisor channeling the philosophy of The Minimalist Entrepreneur"）
- 核心原则、框架步骤、评估标准、反模式警告
- 结构化输出要求

插件清单通过 `.claude-plugin/plugin.json` 注册，Claude Code 自动发现并加载。

## 相关页面

- [[universal-skill-creator]] — 跨平台 Skill 创建指南
- [[ai-design-skills]] — AI 设计技能合集（另一类 Skill 应用）
- [[knowledge-base-retrieval-skill]] — 知识库检索 Skill（跨平台实例）
