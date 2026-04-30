---
name: LLM输出解析加固
description: LLM输出JSON不可靠时的统一解析管线设计，消除散落的补丁代码
type: reference
---

# LLM 输出解析加固

## 通用问题

LLM 返回的"JSON"经常不规范：

- 字符串值内含未转义引号 → 解析失败
- 包裹 markdown 代码块（```json） → 需要去标记
- 前后有解释文字 → 需要从混合文本中提取
- 被 max_tokens 截断 → JSON 不完整
- 大数组中一条格式错误 → 整批丢失

## 旧做法的问题

在多个文件里各写一份补丁代码：去 markdown、转义引号、括号匹配、正则补逗号...约 270 行分散在各处，6 个业务类各自维护一套。

**根本原因不是 JSON 格式本身，而是"让 LLM 在自由文本通道里生成 JSON"这个模式。**

## 正确做法——统一解析管线

```
LlmResponseParser（全项目只有这一个解析入口）：
  Layer 1: JSON 提取（去 markdown、括号匹配）——仅降级模式触发
  Layer 2: Schema 校验（用 JSON Schema 验证结构完整性）
  Layer 3: DTO 反序列化
```

### 核心原则

- **业务代码零 JSON 修补逻辑**：所有提取/修复/校验集中在解析器
- **Schema 先行**：所有 LLM 输出先定义 Schema，再写业务代码
- **能力降级**：根据 API 能力自动选择——`JSON_SCHEMA`（原生约束）→ `JSON_OBJECT`（提示词约束）→ `FALLBACK`（纯文本提取）
- **新增业务场景只需加 Schema + DTO**：不需要写任何解析/修复代码

## 适用信号

- 项目中有 N 个地方各自 `extractJson()` / `repairJson()` / `removeMarkdown()`
- LLM 返回格式不稳定导致线上偶发解析异常
- 新增一个 LLM 输出场景需要自己写解析

## 边界

- 如果 LLM API 已经稳定支持 `response_format: json_schema` 且输出可靠，Layer 1 不需要
- 不是所有 LLM API 都支持 structured output，降级通道仍然要有
