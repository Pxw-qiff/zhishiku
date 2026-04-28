---
name: refactor-doc-writer
description: Generates comprehensive development blueprint documents by extracting and analyzing legacy module architecture, evaluating optimization opportunities, inventorying APIs/features/flows, and producing new project blueprints with user-confirmed file structures. The output document serves as the sole reference for building a brand-new project. Load when extracting knowledge from an old project to plan and build a new project.
---

# Refactor Doc Writer

Extract knowledge from a legacy project module, optimize the architecture, and produce a structured blueprint document. This document is then used as the sole reference to build a brand-new project — no modifications are made to the old project.

## When to Load

Load this skill when:
- Knowledge needs to be extracted from an old project to build a new project
- A legacy module's architecture needs analysis and optimization to design a better new project
- API/feature/flow inventories need to be documented as blueprints for new project development
- Database schema needs to be extracted from an old project, optimized, and documented for new project construction
- An existing manually-written refactoring/migration document needs to be analyzed, optimized, and restructured into the standard blueprint format

## Prerequisites

- Access to the legacy project source code (local filesystem or repository), **OR** an existing document that was previously written for the same purpose
- A clearly identified module or component scope to extract from the legacy project
- (Optional) Access to the new project directory if it already exists; if not, the document will define the structure for creating it

## Instructions

> **⚠️ CRITICAL RULE**: At every phase that requires user decision (marked with 🛑), the agent MUST present the proposal and then **COMPLETELY STOP**. Do NOT continue to the next phase until the user explicitly confirms or provides feedback. Generating the full document in one shot without user checkpoints is FORBIDDEN.

Execute the following phases sequentially. Each phase produces a section in the final blueprint document. The document is the deliverable — it contains everything needed to build the new project from scratch. All outputs are written to a single artifact file named `refactor-doc-<module-name>.md`.

---

### Phase 1: Scope Confirmation

1. First, ask the user about the **input mode**:
   > "请问是从旧项目源码提取，还是已经有一份以前写的文档需要优化？"

   - **Mode A: Source Code Extraction**（从源码提取）— the standard workflow, extract from old project source code
   - **Mode B: Document Import & Optimize**（导入已有文档优化）— import an existing document and optimize it

**If Mode A (Source Code Extraction):**

2. Ask the user to identify:
   - **Legacy project path** — the root directory or repository of the old project to extract from
   - **Target module** — the specific module, feature area, or component to extract and analyze
   - **New project path** (optional) — the root directory of the new project, if it already exists; leave blank if the new project has not been created yet
   - **Document type** — one of:
     - `feature-module`（功能模块）— extract an entire module with full architecture
     - `single-feature`（单功能）— extract a single feature/function to add into an existing module
     - `database-schema`（数据库表）— extract and optimize database tables
     - `full-stack`（全栈模块）— extract full backend + frontend module
     - `custom`（自定义）
   - **Frontend project path** (if type is `feature-module`, `single-feature`, or `full-stack`) — the root directory of the frontend project that consumes this module's APIs. Ask:
     > "该模块/功能是否有对应的前端项目？如果有，请提供前端项目路径。"

3. **For `single-feature` type only** — additionally ask:
   - **Target document path** (optional) — if a blueprint document already exists (e.g., `refactor-doc-xxx.md`), provide its path. The new feature will be merged into the existing document.
   - **Target module in new project** — ask the user which module/directory in the new project this feature should belong to. Do NOT propose a module structure — the user decides:
     > "这个功能要放到新项目的哪个模块中？请提供模块名或目录路径。"

4. Confirm the scope with the user before proceeding.

**If Mode B (Document Import & Optimize):**

2. Ask the user to provide:
   - **Existing document path** — the path to the previously written document
   - **Legacy project path** (optional) — if the old project source code is still available, provide the path for cross-reference verification
   - **New project path** (optional) — if the new project already exists

3. Read the existing document in full. Analyze its content and produce a **Document Quality Assessment**:
   - **Content coverage** — which sections are present vs. missing compared to the standard blueprint template
   - **Information completeness** — are APIs fully documented (request/response types, flows)? Are features complete with step-by-step flows?
   - **Architecture analysis quality** — is there a clear assessment of the old architecture? Are optimization proposals present and well-reasoned?
   - **Frontend coverage** (if applicable) — are frontend call chains documented?
   - **Database coverage** (if applicable) — are table schemas documented with optimization proposals?
   - **Structural gaps** — list all missing or incomplete sections
   - **Content issues** — vague descriptions, missing types, incomplete flows, inconsistencies

4. Present the Document Quality Assessment to the user. Ask:
   > "以下是对现有文档的质量评估。我将保留已有内容中有价值的部分，补充缺失的章节，并按标准模板优化重组。是否同意这个方向？有没有需要特别保留或调整的部分？"

5. **🛑 STOP HERE.** Wait for user confirmation.

6. After user confirms, proceed as follows:
   - **Skip Phase 2** if the existing document already contains sufficient architecture analysis AND no legacy source code path is provided
   - **Skip Phase 4** for sections that are already well-documented in the existing document (reuse that content)
   - **Always execute Phase 3** (Optimization Proposal) — even if the document has optimization suggestions, re-evaluate and improve them
   - **Always execute Phase 5** (File Structure Decision) — confirm or improve the file structure with the user
   - **Always execute Phase 6** (Blueprint Generation) — produce the final document in the standard template format, merging existing content with new/improved content

   If legacy source code IS available, use it to cross-reference and verify the existing document's accuracy, fill gaps, and correct any outdated information.

---

### Phase 2: Legacy Architecture Analysis

1. Read the legacy module's directory structure. Record all relevant source files, configuration files, and resource files.

2. Produce a **Legacy Architecture Map** containing:
   - **Directory tree** — full file listing of the module
   - **Layer identification** — categorize each file into its architectural layer:
     - Controller / API layer
     - Service / Business logic layer
     - Repository / Data access layer
     - Model / Entity / DTO layer
     - Configuration layer
     - Utility / Helper layer
   - **Dependency graph** — identify internal module dependencies and external library dependencies
   - **Technology stack** — frameworks, libraries, and language versions used

3. **Frontend API Call Chain Analysis** (when frontend path is provided, applies to `feature-module`, `single-feature`, and `full-stack` types):

   > **❗ MANDATORY**: Before performing frontend analysis, read `references/frontend-guidelines.md` in full. Frontend state management and API call patterns must follow the rules defined in that document.
   > **❗ SCOPE LIMIT**: Only analyze how the frontend CALLS backend APIs and PROCESSES the returned data. Do NOT design or document frontend UI (pages, components, layout, responsive design).

   - Identify the frontend technology stack (state management library, HTTP client)
   - Identify how API calls are organized (api service files, request wrappers, interceptors)
   - For each backend API, map which frontend api file/function calls it
   - Identify the data flow pattern:
     - How the frontend calls each backend API (HTTP client, interceptors, request wrappers)
     - How the frontend processes and transforms the API response data (field mapping, type conversion, error extraction)
     - How the frontend stores/manages the received data (Pinia store, state management)
   - Produce a **Frontend API Consumption Map**: a table linking each backend API to the frontend api function and store that consumes it

4. Produce an **Architecture Assessment** containing:
   - **Strengths** — what works well in the current design
   - **Weaknesses** — anti-patterns, coupling issues, code smells, scalability concerns
   - **Technical debt** — identified debt items with severity ratings (High / Medium / Low)
   - **Frontend API coupling issues** (if applicable) — inconsistent DTO structures, over-fetching, under-fetching, missing error handling in API call layer

5. Present the Architecture Assessment to the user for review. Ask:
   > "以下是旧模块的架构分析（含前端调用链），是否需要补充或修正？"

---

### Phase 3: Optimization Proposal 🛑

> **核心原则**：所有优化方案必须以 **解耦（Decoupling）、长期可维护（Long-term Maintainability）、可扩展（Extensibility）** 为首要目标。不要只解决当前问题，要设计能适应未来变化的架构。

1. Based on the Architecture Assessment, propose an **Optimization Plan**:

   - **Architecture pattern** — recommend a target architecture (e.g., Clean Architecture, Hexagonal, DDD, layered MVC, modular monolith). Selection criteria must prioritize:
     - Layers/modules can be replaced independently without affecting others
     - New features can be added without modifying existing code (Open-Closed Principle)
     - External dependencies (database, third-party APIs, frameworks) are isolated behind interfaces

   - **Decoupling design** — this is the MOST IMPORTANT aspect of the optimization:
     - **Interface-first**: every cross-layer or cross-module dependency must go through an interface/abstraction, not concrete implementations
     - **Dependency Injection**: all dependencies injected via constructor/DI container, no `new` inside business logic
     - **Event-driven communication**: for cross-module side effects, prefer events/messages over direct method calls
     - **Anti-corruption layers**: when integrating with external services/APIs, wrap them behind adapter interfaces so switching providers requires zero business logic changes

   - **Extensibility design** — every optimization must answer "how to extend this in the future":
     - **Strategy pattern** for multi-provider/multi-implementation scenarios (e.g., adding a new AI provider, a new payment method, a new export format)
     - **Plugin/SPI mechanism** for features that are likely to have new variants added over time
     - **Configuration-driven behavior** where possible — new variants added by config, not code changes
     - **Generic abstractions** — identify common patterns across features and extract reusable base classes/interfaces

   - **Long-term maintainability** — design for the developer who joins 6 months from now:
     - **Single Responsibility**: each class/module has exactly one reason to change
     - **Clear boundaries**: module boundaries are explicit, no circular dependencies
     - **Consistent patterns**: the same type of problem is solved the same way everywhere
     - **Self-documenting structure**: directory/package names clearly communicate purpose

   - **Structural changes** — specific directory and package restructuring based on the above principles
   - **Naming conventions** — proposed naming standards for the new project

   For `single-feature` type: focus optimization on the specific feature's design, but still apply decoupling and extensibility principles. Ask:
   - Can this feature's implementation be swapped out without affecting callers?
   - If a similar feature is needed in the future, can it be added without duplicating code?
   - Are external dependencies (APIs, storage) isolated behind interfaces?

2. For each optimization item, provide:
   - **Current state** — how it looks in the legacy code (with file path references)
   - **Proposed state** — how it should look in the new project
   - **Rationale** — why this change improves the codebase
   - **Extensibility scenario** — give one concrete example of a future change that this optimization makes easy (e.g., "adding a new AI image provider only requires implementing the interface and adding config, zero changes to existing code")
   - **Impact level** — High / Medium / Low

3. Present the Optimization Plan to the user. Ask:
   > "以下是优化方案（以解耦、可扩展、长期可维护为核心原则），请确认是否同意，或指出需要调整的部分。"

4. **🛑 STOP HERE.** Do NOT proceed to Phase 4 until the user explicitly approves or requests changes. If the user requests changes, revise the plan and present again. Repeat until approved.

---

### Phase 4: API / Feature / Flow Extraction

1. **API Inventory** — for each API endpoint in the legacy module, extract:
   - HTTP method and path
   - Request parameters (query, path, body) with types
   - Response structure with types
   - Authentication / authorization requirements
   - Business logic summary (1-3 sentences)
   - Related service methods called
   - Error handling behavior

2. **Frontend API Call Chain Analysis** (when frontend path is provided, applies to `feature-module`, `single-feature`, and `full-stack` types) — for each API endpoint, extract how the frontend calls it:

   > **❗ SCOPE**: Only document the API call mechanism and data processing. Do NOT design or document UI components, pages, or layout.

   - **API Call Layer**: which frontend api service file initiates the HTTP request, the function name, how parameters are assembled
   - **Data Processing Layer**: how the response data is transformed/mapped before use (field renaming, type conversion, default values, error extraction)
   - **State Management Layer**: where the processed data is stored (Pinia store action/state), how it is cached or invalidated
   - **Call Flow Diagram**: produce a Mermaid sequence diagram for each API showing:
     ```
     Frontend API Service → Backend Controller → Service → Repository → DB
                              ↓ response
     DB → Repository → Service → Controller → Frontend API Service → Pinia Store
     ```

3. **Feature Inventory** — for each business feature, extract:
   - Feature name and description
   - Entry points (API, scheduled task, event listener, etc.)
   - Processing flow (step-by-step)
   - Side effects (database writes, external API calls, file operations, message publishing)
   - Edge cases and validation rules
   - **Frontend trigger** (if applicable) — which user action or page lifecycle event triggers this feature

4. **Flow Diagrams** — for complex features, produce Mermaid sequence diagrams or flowcharts documenting the execution path. Include frontend interactions when frontend is in scope.

5. **Database Schema Analysis** — behavior depends on refactoring type:

   For `feature-module` / `full-stack` types (if applicable):
   - Table definitions with column types, constraints, and indexes
   - Entity relationships (foreign keys, join tables)
   - Migration considerations (data transformation rules, backward compatibility)

   For `database-schema` type — perform a **Database Optimization Assessment**:
   - **Current Schema Audit**: extract all table definitions, column types, constraints, indexes, and relationships from the legacy project
   - **Normalization Analysis**: identify normalization violations (redundant data, transitive dependencies, multi-valued columns)
   - **Performance Analysis**: identify missing indexes, unused indexes, slow query patterns, N+1 query risks
   - **Naming Convention Audit**: inconsistent table/column naming, reserved word conflicts, abbreviation inconsistencies
   - **Data Type Assessment**: oversized columns, inappropriate types (e.g., VARCHAR for booleans), precision issues
   - **Constraint Gaps**: missing NOT NULL constraints, missing foreign keys, missing unique constraints, orphan data risks
   - **Schema Optimization Proposal**: for each table, produce:
     - **Current DDL** — the existing CREATE TABLE statement
     - **Proposed DDL** — the optimized CREATE TABLE statement
     - **Change Summary** — what changed and why
     - **Data Migration SQL** — transformation queries needed to migrate data from old to new schema
     - **Risk Assessment** — backward compatibility concerns, data loss risks

6. Present the extracted inventory to the user. Ask:
   > "以下是提取的 API、功能清单和前端调用链分析，是否有遗漏或需要排除的项目？"

---

### Phase 5: New Project File Structure Decision 🛑

**For `single-feature` type — SKIP directory structure proposal.** Instead:

1. The user has already specified the target module in Phase 1. Confirm the feature placement:
   > "确认：功能 [{feature_name}] 将放入模块 [{user_specified_module}] 中。文件将按照该模块现有结构组织。是否正确？"
2. **🛑 STOP HERE.** Wait for user confirmation before proceeding.

**For all other types** (`feature-module`, `database-schema`, `full-stack`, `custom`):

1. Based on the confirmed optimization plan and extracted features, propose a **New Project File Structure**:

   For `feature-module` type:
   ```
   <module-name>/
   ├── controller/          # API endpoint handlers
   ├── service/             # Business logic interfaces and implementations
   ├── repository/          # Data access layer
   ├── model/
   │   ├── entity/          # Database entities
   │   ├── dto/             # Data transfer objects (request/response)
   │   └── vo/              # View objects (if needed)
   ├── config/              # Module-specific configuration
   ├── exception/           # Custom exceptions
   ├── mapper/              # Object mappers (entity ↔ DTO)
   └── util/                # Module-specific utilities
   ```

   For `feature-module` with frontend — additionally propose the frontend API/Store layer structure only (NOT UI components/pages):

   > **❗ SCOPE**: Only propose the api call and state management file structure. Do NOT propose UI pages or components — that is out of scope for this blueprint.

   ```
   frontend/src/views/<module-name>/
   ├── store.js                     # Module-specific Pinia store (all state + API calls)
   ├── api.js                       # Module-specific API request functions
   └── types.ts                     # TypeScript interfaces matching backend DTOs
   ```

   For `database-schema` type:
   ```
   <module-name>/
   ├── entity/              # JPA/MyBatis entities (optimized)
   ├── repository/          # Data access interfaces
   ├── migration/
   │   ├── schema/          # DDL migration scripts (Flyway/Liquibase)
   │   └── data/            # DML data migration scripts
   ├── dto/                 # Data transfer objects
   └── mapper/              # Entity ↔ DTO mapping
   ```

   For `full-stack` type, combine backend + frontend + database structures.

   For `custom` type, ask the user to describe the desired structure.

2. Present the proposed structure to the user. Ask:
   > "以下是建议的新项目文件结构（含前端/数据库），请确认或提供修改意见。您也可以提供完全自定义的结构。"

3. **🛑 STOP HERE.** Do NOT proceed to Phase 6 until the user explicitly approves the file structure. If the user requests changes, revise and present again.

---

### Phase 6: New Project Blueprint Generation

**Incremental Update Rule**: Before generating, check if `refactor-doc-<module-name>.md` already exists:
- If it **does NOT exist**: create a new document with all sections.
- If it **DOES exist** (especially for `single-feature` type): read the existing document and:
  - If the feature being documented already exists in the document (matched by feature name or API path), **replace** that feature's sections (API entry, feature entry, frontend call chain entry) with the updated content.
  - If the feature is new, **append** it to the relevant sections (add new API entries to Section 5, new feature entries to Section 6, etc.).
  - Do NOT overwrite unrelated sections of the existing document.

1. Produce or update the **New Project Blueprint Document** (`refactor-doc-<module-name>.md`). This document is the complete reference for building the new project from scratch:

   ```markdown
   # <Module Name> 重构文档

   ## 1. 概述
   - 重构范围
   - 重构目标
   - 重构类型

   ## 2. 旧项目架构分析
   - 目录结构
   - 分层架构图
   - 依赖关系
   - 技术栈

   ## 3. 架构评估
   - 优势
   - 劣势与技术债务
   - 问题严重程度

   ## 4. 优化方案
   - 目标架构
   - 结构变更清单
   - 设计模式改进
   - 解耦方案
   - 命名规范

   ## 5. API 清单
   - 端点列表（含请求/响应结构）
   - 每个 API 的业务逻辑摘要

   ## 5.5 前端 API 调用链分析（feature-module / full-stack 适用）
   - 每个 API 的前端调用方式（api 文件、函数、参数组装）
   - 数据处理与转换逻辑（字段映射、类型转换）
   - 状态管理绑定（Pinia Store）
   - 调用链流程图（Mermaid）
   - （不包含 UI 组件/页面设计）

   ## 6. 功能清单
   - 功能列表（含处理流程）
   - 流程图（Mermaid）

   ## 7. 数据库 Schema
   ### 7a. Schema 记录（feature-module / full-stack）
   - 表结构定义
   - 实体关系图
   - 迁移注意事项
   ### 7b. 数据库优化方案（database-schema 类型专用）
   - 现有表审计结果
   - 规范化分析
   - 性能优化建议
   - 优化后 DDL 对比
   - 数据迁移 SQL

   ## 8. 新项目文件结构
   - 目录树（含前端结构，如适用）
   - 每个目录的职责说明

   ## 9. 新旧对照参考表
   - 旧项目功能/文件 → 新项目对应位置
   - 新项目需新建的文件清单
   - 旧项目中不再需要的功能

   ## 10. 新项目开发计划
   - 分阶段开发步骤
   - 优先级排序
   - 风险点与缓解措施
   ```

2. For the **Reference Mapping Table** (Section 9), create a correspondence table showing how legacy project elements map to new project components. This is a reference for developers building the new project — not a migration script:

   | Legacy Reference | New Project Target | Action | Notes |
   |---|---|---|---|
   | `old/path/XxxController.java` | `new/path/XxxController.java` | Rewrite | Redesign API layer with optimized architecture |
   | — | `new/path/XxxService.java` | New | New service extracted from legacy business logic |
   | `old/path/OldUtil.java` | — | Discard | Functionality no longer needed or merged elsewhere |

3. For the **New Project Development Plan** (Section 10), generate ordered steps for building the new project from scratch:
   - Phase 1: Project scaffolding (new module skeleton, dependencies, configuration)
   - Phase 2: Data layer construction (design entities, repositories based on optimized schema)
   - Phase 3: Service layer development (implement business logic with optimized architecture)
   - Phase 4: API layer development (build controllers, DTOs, validation based on extracted API inventory)
   - Phase 5: Frontend API/Store layer development (if applicable, build api services and Pinia stores based on extracted call chain)
   - Phase 6: Integration testing and verification

---

### Phase 7: Document Review

1. Present the completed blueprint document to the user.
2. Ask:
   > "蓝图文档已生成，请审阅。确认后即可依据此文档编写全新项目。如有修改意见请指出。"
3. Incorporate any user feedback and update the document.
4. Emphasize to the user: this document is the complete reference for building the new project. All API definitions, feature flows, architecture decisions, and file structures are documented here — development of the new project should follow this document.

## Constraints

- **🛑 MANDATORY STOPS** — the agent MUST stop and wait for user response at every phase marked with 🛑. Generating the full document without stopping for user input is strictly FORBIDDEN. The three mandatory checkpoints are:
  1. Phase 3: Optimization Plan approval
  2. Phase 5: File structure / module placement decision
  3. Phase 7: Final document review
- **Do not modify the old project** — this skill only reads and extracts from the legacy project; all output goes into the blueprint document
- **The document is the deliverable** — the goal is to produce a document that fully describes how to build the new project, not to perform any code migration
- **Single-feature type has no directory structure** — for `single-feature` type, do NOT propose a new directory structure; the user decides which existing module to place it in
- **Incremental updates** — when a blueprint document already exists and the same feature is being re-extracted, replace that feature's content in the existing document rather than creating a new document
- Never fabricate API endpoints or features — extract only from actual source code analysis
- Keep all analysis grounded in the actual codebase; do not hallucinate file paths or structures
- Maintain both Chinese and English naming in the document (Chinese descriptions, English code references)
- The blueprint document must be self-contained — a developer unfamiliar with the legacy project should be able to build the new project using only this document
- For large modules (>50 files), break the extraction into sub-modules and process iteratively
- **Frontend scope is API calls only** — the blueprint only documents how the frontend calls backend APIs, processes response data, and manages state via Pinia Store. Do NOT design or document frontend UI (pages, components, layout, responsive design, styling)
- **Frontend state management compliance** — API call and state management patterns MUST comply with `references/frontend-guidelines.md`. Specifically:
  - State management: business state centralized in Pinia Store
  - API calls: encapsulated in dedicated api service files
  - Directory: domain-driven high-cohesion (store.js + api.js + types.ts co-located per module)
- Always use Mermaid diagrams for flow visualization — do not use ASCII art

## Bundled Resources

- `references/document-template.md` — Full template for the refactoring document with placeholder sections
- `references/architecture-patterns.md` — Common architecture patterns and their trade-offs for reference during Phase 3
- `references/frontend-guidelines.md` — **Mandatory** Pinia state management and API call organization rules. Must be loaded and followed when documenting frontend API call chains and state management patterns (UI design rules in this file are for reference only, NOT used in blueprint generation)
