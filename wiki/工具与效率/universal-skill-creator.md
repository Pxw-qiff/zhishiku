# Universal Skill Creator — 跨平台 Skill 创建指南

**摘要**：从单一源文件生成兼容所有主流 AI 编程助手的 Skill 文件。
**标签**：#Skill #跨平台 #AI编程助手
**创建日期**：2026-04-15
**最后更新**：2026-04-15
**来源**：

---

## 用途

编写一份源 SKILL.md，自动派生出所有主流 AI 编程助手的配置文件，实现"写一次，到处用"。

## 支持的平台

| 平台 | 文件位置 | 文件格式 |
|---|---|---|
| Claude Code | `.claude/skills/<name>/SKILL.md` | `.md` |
| Codex / OpenCode / Antigravity | `AGENTS.md` | `.md` |
| Windsurf | `.windsurf/rules/<name>.md` | `.md` |
| Cursor | `.cursor/rules/<name>.mdc` | `.mdc` |
| Trae | `.trae/rules/<name>.md` | `.md` |

## Skill 目录结构

```
<skill-name>/
├── SKILL.md       # 核心指令（≤5000 词）
├── references/    # 详细文档，按需加载
├── scripts/       # 可执行脚本，不加载到上下文
└── assets/        # 模板、配置等静态资源
```

## 编写规则

- 全部使用祈使语气（"执行 X"、"创建 Y"）
- 不使用第二人称（避免"你应该"）
- `description` 字段是关键——Agent 用它决定是否加载该 Skill
- SKILL.md 控制在 5000 词以内，详细内容放 `references/`
- `scripts/` 和 `assets/` 不会加载到上下文，Agent 通过路径引用

## 转换方式

各平台的区别仅在于：frontmatter 格式和文件位置。正文内容完全一致。

- **AGENTS.md**：去掉 YAML frontmatter，用 HTML 注释标记包裹
- **Windsurf**：改用 `trigger` + `description` frontmatter
- **Cursor / Trae**：改用 `description` + `globs` + `alwaysApply` frontmatter

## 验证清单

- name 使用连字符命名，无空格
- description 1-2 句话，第三人称，说明做什么 + 何时加载
- 全文祈使语气，无第二人称
- SKILL.md 不超过 5000 词
- references/scripts/assets 中引用的文件都存在

## 相关页面
- [[refactor-doc-writer]]
- [[minimalist-entrepreneur-skills]] — 极简创业技能包（10 个 Skill 实例）
- [[knowledge-base-retrieval-skill]] — 知识库检索 Skill（跨平台实例）
