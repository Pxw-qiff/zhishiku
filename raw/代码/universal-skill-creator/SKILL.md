---
name: universal-skill-creator
description: Guide for authoring skills compatible with Claude Code, Codex, OpenCode, Windsurf, Cursor, Trae, and Antigravity. Load when creating, reviewing, or converting skills for cross-agent use.
---

# Universal Skill Creator

Create skills that work across all major AI coding agents from a single source of truth.

## Supported Agents & File Formats

| Agent | File | Frontmatter Fields | Extension |
|-------|------|--------------------|-----------|
| Claude Code | `.claude/skills/<name>/SKILL.md` | `name`, `description` | `.md` |
| Codex | `AGENTS.md` (project root) | none (pure markdown) | `.md` |
| OpenCode | `AGENTS.md` (project root) | none (pure markdown) | `.md` |
| Windsurf | `.windsurf/rules/<name>.md` | `trigger`, `description` | `.md` |
| Cursor | `.cursor/rules/<name>.mdc` | `description`, `globs`, `alwaysApply` | `.mdc` |
| Trae | `.trae/rules/<name>.md` | `description`, `globs`, `alwaysApply` | `.md` |
| Antigravity | `AGENTS.md` (project root) | none (pure markdown) | `.md` |

## Step 1: Author the Source SKILL.md

Use Anthropic's SKILL.md as the single source of truth. All other formats derive from it.

### Required Directory Structure

```
<skill-name>/
├── SKILL.md              # Core instructions (≤5000 words)
├── references/            # Detailed docs, loaded on demand
│   └── *.md
├── scripts/               # Executable helpers, not loaded to context
│   └── *.py / *.sh
└── assets/                # Templates, configs, not loaded to context
    └── *.json / *.yaml
```

### SKILL.md Template

```markdown
---
name: <skill-name>
description: <1-2 sentences. Third person. Describe WHAT it does and WHEN to load it.>
---

# <Title>

## When to Load

Load this skill when:
- <trigger condition 1>
- <trigger condition 2>

## Prerequisites

- <dependency or tool required>

## Instructions

### <Phase 1 Title>

1. <imperative step>
2. <imperative step>

### <Phase 2 Title>

1. <imperative step>
2. <imperative step>

## Constraints

- <constraint 1>
- <constraint 2>

## Bundled Resources

- `references/<file>` — <what it contains>
- `scripts/<file>` — <what it does>
```

### Writing Rules

1. **Imperative voice only** — "Execute X", "Create Y", "Read the file at Z"
2. **Never second person** — avoid "You should", "If you want", "When you need"
3. **description field is critical** — agents use it to decide whether to load the skill; make it precise and action-oriented
4. **Keep SKILL.md ≤ 5000 words** — move detailed API docs, schemas, long examples to `references/`
5. **Scripts are not loaded to context** — reference them by path, the agent executes them via shell
6. **Assets are not loaded to context** — they are output templates or static resources

## Step 2: Generate Per-Agent Rule Files

From the source SKILL.md, generate platform-specific files. The body content stays identical; only the frontmatter and file location change.

### Claude Code (no conversion needed)

Copy the `<skill-name>/` directory to `.claude/skills/<skill-name>/`.

### AGENTS.md (Codex / OpenCode / Antigravity)

Strip the YAML frontmatter. Wrap the body in HTML comment markers for idempotent updates:

```markdown
<!-- SKILL:<skill-name> START -->
## <skill-name>

> <description>

<body content without frontmatter>
<!-- SKILL:<skill-name> END -->
```

Append to or update `AGENTS.md` in the project root. If the file does not exist, create it with a header:

```markdown
# AGENTS.md

> Skill instructions for AI coding agents.
```

### Windsurf

Create `.windsurf/rules/<skill-name>.md`:

```markdown
---
trigger: always
description: <description from source>
---

<body content without frontmatter>
```

`trigger` options: `always` (every conversation), `glob:<pattern>` (file match), `manual` (agent decides). Default to `always` unless the skill is file-type-specific.

### Cursor

Create `.cursor/rules/<skill-name>.mdc`:

```markdown
---
description: <description from source>
globs:
alwaysApply: true
---

<body content without frontmatter>
```

Set `globs` to a file pattern (e.g., `**/*.py`) if the skill is language-specific. Leave empty + `alwaysApply: true` for general skills.

### Trae

Create `.trae/rules/<skill-name>.md`:

```markdown
---
description: <description from source>
globs:
alwaysApply: true
---

<body content without frontmatter>
```

Format is identical to Cursor except the file extension is `.md` instead of `.mdc`.

## Step 3: Validate the Skill

Checklist before distribution:

- [ ] `name` is hyphen-case, no spaces
- [ ] `description` is 1-2 sentences, third person, states what + when
- [ ] Body uses imperative voice throughout
- [ ] No second-person pronouns ("you", "your")
- [ ] SKILL.md is under 5000 words
- [ ] All referenced files in `references/`, `scripts/`, `assets/` exist
- [ ] Frontmatter converted correctly for each target platform
- [ ] AGENTS.md markers use the correct skill name

## Step 4: Automate Distribution (Optional)

To automate the conversion, create a PowerShell script `sync-skill.ps1` that:

1. Reads `SKILL.md` from a source directory
2. Parses YAML frontmatter to extract `name`, `description`, and body
3. For each target agent:
   - Generates the correct frontmatter
   - Writes to the correct file path with the correct extension
4. Copies `references/`, `scripts/`, `assets/` to `.claude/skills/<name>/`
5. Updates `AGENTS.md` idempotently using HTML comment markers

### Frontmatter Conversion Map

```
Source (SKILL.md)          Target Agent          Generated Frontmatter
─────────────────          ────────────          ─────────────────────
name: X                    Claude Code           name: X
description: Y                                   description: Y

name: X                    Windsurf              trigger: always
description: Y                                   description: Y

name: X                    Cursor                description: Y
description: Y                                   globs:
                                                  alwaysApply: true

name: X                    Trae                  description: Y
description: Y                                   globs:
                                                  alwaysApply: true

name: X                    AGENTS.md             (no frontmatter)
description: Y                                   ## X > Y then body
```

## Common Patterns

### Language-Specific Skill

Set `globs` in Cursor/Trae to restrict activation:

```yaml
# Cursor .mdc
globs: "**/*.py"
alwaysApply: false
```

```yaml
# Windsurf .md
trigger: glob:**/*.py
```

### Always-On Skill (Coding Standards, Conventions)

```yaml
# All platforms: use always-on triggers
# Windsurf: trigger: always
# Cursor/Trae: alwaysApply: true
# AGENTS.md: always loaded by default
```

### Manual/On-Demand Skill

Only Claude Code natively supports progressive disclosure. For other agents, set `alwaysApply: false` and leave `globs` empty — the agent loads it based on `description` match.
