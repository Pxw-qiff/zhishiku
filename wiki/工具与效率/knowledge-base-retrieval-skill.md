# 知识库检索 Skill — 开发时自动复用已有经验

**摘要**：跨平台 AI 编程助手 Skill，在开发/调试/架构设计时自动检索个人知识库（wiki/），复用已验证的经验和方案。
**标签**：#Skill #知识库 #跨平台 #AI编程助手 #经验复用
**创建日期**：2026-04-28
**最后更新**：2026-04-28
**来源**：自研

---

## 用途

让 AI 编程助手在日常开发中主动感知知识库的存在，遇到技术问题时自动走分层索引检索已有经验，而不是从零生成方案。解决"知识库存了不用"的问题。

## 核心行为

### 触发场景

| 场景 | 说明 |
|------|------|
| 开发新功能 | 检索已有的类似实现经验 |
| 调试/排查 | 检索历史踩坑记录 |
| 架构设计 | 检索已有方案做对比选型 |
| 技术提问 | 检索相关知识点 |
| 代码审查 | 对照已有最佳实践 |

### 检索流程

1. **语义映射**：将业务语言转换为技术关键词（如"下载太慢了" → 并发控制、代理轮换）
2. **分层索引**：`wiki/索引.md` → 领域索引 → 具体文档（最多 3 篇）
3. **经验整合**：直接复用 / 部分参考 / 无匹配时基于通用知识回答

### 输出规范

- 引用知识库时使用 `[[文档名]]` 链接
- 复杂问题展示检索路径
- 任务完成后提示知识反哺机会

## 安装位置

| 平台 | 文件 |
|------|------|
| Claude Code | `.claude/skills/knowledge-base-retrieval/SKILL.md` |
| Codex / OpenCode | `AGENTS.md` |
| Windsurf | `.windsurf/rules/knowledge-base-retrieval.md` |
| Cursor | `.cursor/rules/knowledge-base-retrieval.mdc` |
| Trae | `.trae/rules/knowledge-base-retrieval.md` |

## 与 CLAUDE.md 的关系

| 层级 | 文件 | 职责 |
|------|------|------|
| 全局规范 | `CLAUDE.md` | 知识库的完整操作规范（录入、查询、维护、红线） |
| Skill | 本 Skill | 仅关注"开发时自动检索"这一行为，是 CLAUDE.md 查询规范的轻量化提取 |

CLAUDE.md 适用于在知识库项目内工作时；本 Skill 可复制到任何其他项目，让 AI 在其他项目开发时也能检索知识库。

## 相关页面

- [[universal-skill-creator]] — 跨平台 Skill 创建指南
- [[ai-design-skills]] — AI 设计技能合集（另一类 Skill 应用）
- [[minimalist-entrepreneur-skills]] — 极简创业技能包（Skill 实例参考）
