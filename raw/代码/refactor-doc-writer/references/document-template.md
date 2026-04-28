# {MODULE_NAME} 新项目开发蓝图

> 生成时间: {GENERATED_AT}
> 旧项目路径（参考来源）: {LEGACY_PROJECT_PATH}
> 新项目路径: {NEW_PROJECT_PATH}
> 文档类型: {REFACTOR_TYPE}

> **说明**: 本文档从旧项目中提取并优化了架构、API、功能流程和数据库设计，作为编写全新项目的完整参考蓝图。开发新项目时应以本文档为准。

---

## 1. 概述

### 1.1 提取范围

- **模块名称**: {MODULE_NAME}
- **旧项目涉及文件数**: {FILE_COUNT}
- **提取 API 数**: {API_COUNT}

### 1.2 新项目目标

{REFACTOR_GOALS}

### 1.3 文档类型

- [ ] 功能模块（feature-module）
- [ ] 数据库表（database-schema）
- [ ] 全栈模块（full-stack）
- [ ] 自定义（custom）

---

## 2. 旧项目架构分析

### 2.1 目录结构

```
{LEGACY_DIRECTORY_TREE}
```

### 2.2 分层架构图

```mermaid
graph TD
    A["Controller 层"] --> B["Service 层"]
    B --> C["Repository 层"]
    C --> D["Database"]
    B --> E["External APIs"]
    A --> F["DTO / VO"]
    C --> G["Entity"]
```

### 2.3 各层文件清单

#### Controller / API 层

| 文件路径 | 职责描述 | 端点数量 |
|---------|---------|---------|
| {FILE_PATH} | {DESCRIPTION} | {COUNT} |

#### Service / 业务逻辑层

| 文件路径 | 职责描述 | 方法数量 |
|---------|---------|---------|
| {FILE_PATH} | {DESCRIPTION} | {COUNT} |

#### Repository / 数据访问层

| 文件路径 | 职责描述 | 查询数量 |
|---------|---------|---------|
| {FILE_PATH} | {DESCRIPTION} | {COUNT} |

#### Model / Entity / DTO 层

| 文件路径 | 类型 | 字段数量 |
|---------|------|---------|
| {FILE_PATH} | Entity / DTO / VO | {COUNT} |

#### 配置层

| 文件路径 | 配置内容 |
|---------|---------|
| {FILE_PATH} | {DESCRIPTION} |

#### 工具 / Helper 层

| 文件路径 | 职责描述 |
|---------|---------|
| {FILE_PATH} | {DESCRIPTION} |

### 2.4 依赖关系

#### 内部依赖

```mermaid
graph LR
    {INTERNAL_DEPENDENCY_GRAPH}
```

#### 外部依赖

| 依赖名称 | 版本 | 用途 |
|---------|------|------|
| {DEPENDENCY} | {VERSION} | {PURPOSE} |

### 2.5 技术栈

| 类别 | 技术 | 版本 |
|------|------|------|
| 语言 | {LANGUAGE} | {VERSION} |
| 框架 | {FRAMEWORK} | {VERSION} |
| 数据库 | {DATABASE} | {VERSION} |
| 构建工具 | {BUILD_TOOL} | {VERSION} |

---

## 3. 架构评估

### 3.1 优势

| 编号 | 优势项 | 说明 |
|------|--------|------|
| S-1 | {STRENGTH} | {EXPLANATION} |

### 3.2 劣势与技术债务

| 编号 | 问题 | 严重程度 | 影响范围 | 具体位置 |
|------|------|---------|---------|---------|
| W-1 | {WEAKNESS} | 🔴 High / 🟡 Medium / 🟢 Low | {IMPACT} | {LOCATION} |

### 3.3 风险评估

| 风险项 | 概率 | 影响 | 缓解措施 |
|--------|------|------|---------|
| {RISK} | High / Medium / Low | {IMPACT} | {MITIGATION} |

---

## 4. 优化方案

### 4.1 目标架构

**推荐架构模式**: {ARCHITECTURE_PATTERN}

**原因**: {RATIONALE}

```mermaid
graph TD
    {TARGET_ARCHITECTURE_DIAGRAM}
```

### 4.2 结构变更清单

| 编号 | 变更项 | 当前状态 | 目标状态 | 影响级别 | 理由 |
|------|--------|---------|---------|---------|------|
| C-1 | {CHANGE} | {CURRENT} | {TARGET} | High / Medium / Low | {RATIONALE} |

### 4.3 设计模式改进

| 编号 | 模式 | 应用位置 | 当前实现 | 改进后 |
|------|------|---------|---------|--------|
| P-1 | {PATTERN} | {LOCATION} | {BEFORE} | {AFTER} |

### 4.4 解耦方案

{DECOUPLING_DETAILS}

### 4.5 命名规范

| 类别 | 规范 | 示例 |
|------|------|------|
| Controller | `Xxx Controller` | `ProjectController` |
| Service 接口 | `XxxService` | `ProjectService` |
| Service 实现 | `XxxServiceImpl` | `ProjectServiceImpl` |
| Repository | `XxxRepository` | `ProjectRepository` |
| Entity | `XxxEntity` / `Xxx` | `Project` |
| DTO（请求） | `XxxRequest` / `XxxReq` | `CreateProjectRequest` |
| DTO（响应） | `XxxResponse` / `XxxResp` | `ProjectDetailResponse` |
| VO | `XxxVO` | `ProjectListVO` |

---

## 5. API 清单

### 5.1 端点汇总

| 编号 | 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|------|
| A-1 | {METHOD} | {PATH} | {DESCRIPTION} | {AUTH} |

### 5.2 API 详细信息

#### A-1: {API_NAME}

- **方法**: `{HTTP_METHOD}`
- **路径**: `{API_PATH}`
- **描述**: {DESCRIPTION}
- **认证**: {AUTH_REQUIREMENT}

**请求参数**:

| 参数名 | 位置 | 类型 | 必填 | 说明 |
|--------|------|------|------|------|
| {PARAM} | query / path / body / header | {TYPE} | Yes / No | {DESC} |

**请求体示例**:

```json
{REQUEST_BODY_EXAMPLE}
```

**响应体示例**:

```json
{RESPONSE_BODY_EXAMPLE}
```

**业务逻辑摘要**:

1. {STEP_1}
2. {STEP_2}

**调用的 Service 方法**:

- `{ServiceClass}.{methodName}()`

**错误处理**:

| 状态码 | 错误码 | 说明 |
|--------|--------|------|
| {STATUS} | {CODE} | {MESSAGE} |

---

## 5.5 前端调用链分析

> 仅当重构类型为 `feature-module` 或 `full-stack` 且存在前端项目时填写。

### 5.5.1 前端技术栈

| 类别 | 技术 | 版本 |
|------|------|------|
| 框架 | {FRONTEND_FRAMEWORK} | {VERSION} |
| 状态管理 | {STATE_MANAGEMENT} | {VERSION} |
| HTTP 客户端 | {HTTP_CLIENT} | {VERSION} |
| UI 组件库 | {UI_LIBRARY} | {VERSION} |
| 路由 | {ROUTER} | {VERSION} |

### 5.5.2 前端-后端映射总览

| 前端页面/组件 | 后端 API | 调用方式 | 数据用途 |
|-------------|---------|---------|----------|
| {COMPONENT_PATH} | `{HTTP_METHOD} {API_PATH}` | {API_SERVICE_FUNCTION} | {DATA_PURPOSE} |

### 5.5.3 API 调用全链路详情

#### A-{N}: {API_NAME} 前端调用链

**① API 调用层**

- **调用文件**: `{FRONTEND_API_FILE_PATH}`
- **调用函数**: `{FUNCTION_NAME}({PARAMS})`
- **HTTP 客户端**: {AXIOS / FETCH / 自定义封装}
- **请求拦截器**: {INTERCEPTOR_DESCRIPTION}
- **参数组装逻辑**:
  ```typescript
  {PARAM_ASSEMBLY_CODE}
  ```

**② 数据处理层**

- **响应拦截器处理**: {RESPONSE_INTERCEPTOR_DESCRIPTION}
- **数据转换逻辑**:
  ```typescript
  {DATA_TRANSFORM_CODE}
  ```
- **字段映射**:

  | 后端字段 | 前端字段 | 转换规则 |
  |---------|---------|----------|
  | {BACKEND_FIELD} | {FRONTEND_FIELD} | {TRANSFORM_RULE} |

- **错误处理**: {ERROR_HANDLING_DESCRIPTION}

**③ 状态管理层**

- **Store 文件**: `{STORE_FILE_PATH}`
- **State 字段**: `{STATE_FIELD}`
- **Action/Mutation**:
  ```typescript
  {ACTION_CODE}
  ```
- **数据缓存策略**: {CACHE_STRATEGY}

**④ UI 绑定层**

- **消费组件**: `{COMPONENT_FILE_PATH}`
- **数据绑定方式**: {COMPUTED / DIRECT / WATCH}
- **加载状态处理**: {LOADING_STATE_HANDLING}
- **错误状态处理**: {ERROR_STATE_HANDLING}
- **空数据处理**: {EMPTY_STATE_HANDLING}

**⑤ 全链路流程图**

```mermaid
sequenceDiagram
    participant User as 用户
    participant UI as {COMPONENT_NAME}
    participant API as {API_SERVICE_NAME}
    participant Backend as {CONTROLLER_NAME}
    participant Service as {SERVICE_NAME}
    participant DB as Database

    User->>UI: {USER_ACTION}
    UI->>API: {API_FUNCTION_CALL}
    API->>Backend: {HTTP_METHOD} {API_PATH}
    Backend->>Service: {SERVICE_METHOD}
    Service->>DB: {DB_OPERATION}
    DB-->>Service: {DB_RESULT}
    Service-->>Backend: {SERVICE_RESULT}
    Backend-->>API: {HTTP_RESPONSE}
    API-->>UI: {PROCESSED_DATA}
    UI-->>User: {UI_UPDATE}
```

### 5.5.4 单功能全链路分析

#### SF-{N}: {SINGLE_FEATURE_NAME}

- **用户操作**: {USER_ACTION_DESCRIPTION}
- **触发组件**: `{TRIGGER_COMPONENT_PATH}`
- **涉及 API**: {API_LIST}
- **完整流程**:

  1. 用户在 `{COMPONENT}` 上 {ACTION}
  2. 组件调用 `{API_FUNCTION}` 发起请求
  3. 后端 `{CONTROLLER_METHOD}` 接收后调用 `{SERVICE_METHOD}`
  4. 服务层 {BUSINESS_LOGIC_SUMMARY}
  5. 后端返回 {RESPONSE_SUMMARY}
  6. 前端 {DATA_PROCESSING_SUMMARY}
  7. UI 更新: {UI_UPDATE_DESCRIPTION}

```mermaid
flowchart TD
    {SINGLE_FEATURE_FLOWCHART}
```

---

## 6. 功能清单

### 6.1 功能汇总

| 编号 | 功能名称 | 入口类型 | 复杂度 |
|------|---------|---------|--------|
| F-1 | {FEATURE} | API / 定时任务 / 事件监听 | High / Medium / Low |

### 6.2 功能详细信息

#### F-1: {FEATURE_NAME}

- **描述**: {DESCRIPTION}
- **入口**: {ENTRY_POINT}
- **复杂度**: {COMPLEXITY}

**处理流程**:

1. {STEP_1}
2. {STEP_2}

**流程图**:

```mermaid
sequenceDiagram
    {SEQUENCE_DIAGRAM}
```

**副作用**:

- 数据库写入: {DB_WRITES}
- 外部 API 调用: {EXTERNAL_CALLS}
- 文件操作: {FILE_OPS}
- 消息发布: {MESSAGE_PUB}

**校验规则**:

| 字段 | 规则 | 错误信息 |
|------|------|---------|
| {FIELD} | {RULE} | {ERROR_MSG} |

**边界情况**:

- {EDGE_CASE_1}
- {EDGE_CASE_2}

---

## 7. 数据库 Schema

> 如不涉及数据库设计，此章节可省略。

### 7.1 表结构定义（现有）

#### {TABLE_NAME}

| 列名 | 类型 | 约束 | 默认值 | 说明 |
|------|------|------|--------|------|
| {COLUMN} | {TYPE} | PK / NOT NULL / UNIQUE / FK | {DEFAULT} | {DESC} |

**索引**:

| 索引名 | 类型 | 列 |
|--------|------|-----|
| {INDEX} | UNIQUE / BTREE / FULLTEXT | {COLUMNS} |

### 7.2 实体关系图

```mermaid
erDiagram
    {ER_DIAGRAM}
```

### 7.3 新项目构建注意事项

| 注意项 | 说明 | 风险 |
|--------|------|------|
| {ITEM} | {DESC} | {RISK} |

### 7.4 数据库优化方案（database-schema 类型专用）

> 仅当重构类型为 `database-schema` 时填写此章节。针对旧项目的表结构进行优化重建。

#### 7.4.1 现有表审计结果

| 表名 | 行数（估算） | 存在问题 | 严重程度 |
|------|------------|---------|----------|
| {TABLE_NAME} | {ROW_COUNT} | {ISSUES} | 🔴 High / 🟡 Medium / 🟢 Low |

#### 7.4.2 规范化分析

| 表名 | 违反范式 | 问题描述 | 优化建议 |
|------|---------|---------|----------|
| {TABLE_NAME} | 1NF / 2NF / 3NF / BCNF | {DESCRIPTION} | {SUGGESTION} |

#### 7.4.3 性能优化建议

| 表名 | 优化类型 | 当前状态 | 优化建议 | 预期效果 |
|------|---------|---------|---------|----------|
| {TABLE_NAME} | 索引 / 分区 / 字段类型 / 查询优化 | {CURRENT} | {SUGGESTION} | {EXPECTED} |

#### 7.4.4 命名规范修正

| 原始名称 | 修正后名称 | 修正原因 |
|---------|-----------|----------|
| {ORIGINAL} | {CORRECTED} | {REASON} |

#### 7.4.5 优化后表结构对比

##### {TABLE_NAME} 优化前后对比

**当前 DDL**:

```sql
{CURRENT_CREATE_TABLE_SQL}
```

**优化后 DDL**:

```sql
{OPTIMIZED_CREATE_TABLE_SQL}
```

**变更摘要**:

| 变更项 | 变更前 | 变更后 | 原因 |
|--------|--------|--------|------|
| {CHANGE_ITEM} | {BEFORE} | {AFTER} | {REASON} |

#### 7.4.6 新项目建表 SQL

> 新项目直接使用优化后的表结构创建数据库。如需从旧项目导入历史数据，可参考数据转换脚本。

```sql
-- Step 1: 新项目建表（优化后结构）
{CREATE_NEW_TABLE_SQL}

-- Step 2: 历史数据导入（如需从旧项目导入数据）
{DATA_IMPORT_SQL}

-- Step 3: 验证数据完整性
{VALIDATION_SQL}
```

#### 7.4.7 风险评估

| 风险项 | 影响表 | 概率 | 影响 | 缓解措施 |
|--------|--------|------|------|----------|
| {RISK} | {TABLES} | High / Medium / Low | {IMPACT} | {MITIGATION} |

---

## 8. 新项目文件结构

### 8.1 目录树

```
{NEW_DIRECTORY_TREE}
```

### 8.2 目录职责说明

| 目录 | 职责 | 包含内容 |
|------|------|---------|
| {DIR} | {RESPONSIBILITY} | {CONTENTS} |

---

## 9. 新旧对照参考表

> 此表供开发新项目时参考，说明旧项目的哪些功能/文件对应新项目中的哪个位置。

| 编号 | 旧项目参考 | 新项目对应位置 | 操作 | 备注 |
|------|-----------|--------------|------|------|
| R-1 | `{OLD_PATH}` | `{NEW_PATH}` | 重写 / 全新 / 不再需要 / 合并 / 拆分 | {NOTES} |

### 9.1 新项目需创建的文件清单

| 文件路径 | 用途 | 开发优先级 | 旧项目参考来源 |
|---------|------|-----------|---------------|
| {NEW_FILE} | {PURPOSE} | P0 / P1 / P2 | {OLD_REFERENCE} |

### 9.2 旧项目中不再需要的功能

| 旧项目文件/功能 | 不再需要的原因 |
|----------------|---------------|
| {OLD_FILE} | {REASON} |

---

## 10. 新项目开发计划

> 以下为基于本蓝图文档编写新项目的推荐开发步骤。

### Phase 1: 项目初始化

- **预计工时**: {HOURS}
- **任务**:
  - [ ] 创建新项目骨架目录（参考第 8 章文件结构）
  - [ ] 配置依赖项和构建工具
  - [ ] 配置数据库连接和基础框架

### Phase 2: 数据层开发

- **预计工时**: {HOURS}
- **任务**:
  - [ ] 根据优化后的 Schema 创建数据库表（参考第 7 章）
  - [ ] 编写 Entity 定义
  - [ ] 编写 Repository 层
  - [ ] 验证数据访问功能

### Phase 3: 服务层开发

- **预计工时**: {HOURS}
- **任务**:
  - [ ] 定义 Service 接口（参考第 4 章优化方案）
  - [ ] 参考旧项目业务逻辑实现新版本（参考第 5、6 章 API 和功能清单）
  - [ ] 编写单元测试

### Phase 4: API 层开发

- **预计工时**: {HOURS}
- **任务**:
  - [ ] 编写 Controller（参考第 5 章 API 清单）
  - [ ] 定义新项目的 DTO / VO
  - [ ] 配置路由和认证
  - [ ] 编写集成测试

### Phase 5: 前端开发（如适用）

- **预计工时**: {HOURS}
- **任务**:
  - [ ] 编写 API 调用层（参考第 5.5 章前端调用链分析）
  - [ ] 编写状态管理层
  - [ ] 编写页面和组件
  - [ ] 联调测试

### Phase 6: 集成测试与验证

- **预计工时**: {HOURS}
- **任务**:
  - [ ] 端到端测试
  - [ ] 性能测试
  - [ ] 部署验证

### 风险点与缓解措施

| 风险 | 概率 | 影响 | 缓解措施 |
|------|------|------|---------|
| {RISK} | {PROB} | {IMPACT} | {MITIGATION} |

---

## 附录

### A. 术语表

| 术语 | 解释 |
|------|------|
| {TERM} | {DEFINITION} |

### B. 参考资料

- {REFERENCE_1}
- {REFERENCE_2}
