---
title: 多维度 Token 计费系统设计
category: 架构设计
direction: 系统设计
tags:
  - 计费系统
  - 预扣费
  - Token计价
  - 精度计算
created: 2026-04-09
complexity: ⭐⭐⭐
related:
  - Go 策略模式计费会话实战
capabilities:
  - 多维度 Token 计费系统设计核心实现
---

# 多维度 Token 计费系统设计

> 来源项目：AI API 网关的计费系统，支持按 Token 用量和固定价格两种模式，精确到缓存 Token、音频 Token、图片 Token 等细分维度。

## 计费流程

```
请求到达
    │
    ▼
┌─────────────────┐
│ 1. 预扣费       │  根据预估 Token 数量提前扣除额度
│ (PreConsume)     │  防止用户额度不足时产生消费
└────────┬────────┘
         │
    ▼ 请求上游
         │
┌────────┴────────┐
│ 2. 上游返回     │  获取实际使用的 Token 数量
│ (Usage)          │  包含 prompt/completion/cache 等细分
└────────┬────────┘
         │
┌────────▼────────┐
│ 3. 精确计算     │  按多维度 Token 数 × 各项倍率 × 分组倍率
│ (Calculate)      │  使用 decimal 库避免浮点精度问题
└────────┬────────┘
         │
┌────────▼────────┐
│ 4. 结算         │  实际消费 - 预扣费 = 差额
│ (Settle)         │  多退少补
└────────┬────────┘
         │
┌────────▼────────┐
│ 5. 记录日志     │  完整的消费日志（含所有计费细节）
│ (RecordLog)      │
└─────────────────┘
```

## 两种计价模式

### 按 Token 用量计费

```
最终额度 = (基础Token × 1 + 缓存Token × 缓存倍率 + 图片Token × 图片倍率
         + 缓存创建Token × 创建倍率) ×  模型倍率 × 分组倍率
         + 补全Token × 补全倍率 × 模型倍率 × 分组倍率
         + 工具调用费（Web Search / File Search / Image Generation）
         + 音频输入费（独立定价）
```

### 按固定价格计费

```
最终额度 = 模型固定价格 × 分组倍率
```

## 多维度 Token 分类

AI 提供商返回的 Usage 包含丰富的 Token 分类：

```go
type Usage struct {
    PromptTokens     int           // 输入 Token
    CompletionTokens int           // 输出 Token
    PromptTokensDetails struct {
        CachedTokens        int    // 缓存命中的输入 Token（便宜）
        CachedCreationTokens int   // 缓存创建的 Token（贵，仅 Claude）
        ImageTokens         int    // 图片输入消耗的 Token
        AudioTokens         int    // 音频输入消耗的 Token
    }
}
```

**计费处理关键区别**：

```go
// Claude 的 input_tokens 不包含缓存 Token → 直接用
// OpenAI 的 prompt_tokens 包含缓存 Token → 需要减去后单独计费
if !isClaudeUsageSemantic {
    baseTokens = baseTokens.Sub(dCacheTokens)
}
cachedTokensWithRatio = dCacheTokens.Mul(dCacheRatio)  // 缓存Token × 缓存倍率
```

## 工具调用独立计费

除了 Token 维度，还有基于调用次数的工具费用：

```go
// Web Search 计费：价格 × 调用次数 / 1000 × 分组倍率
dWebSearchQuota = decimal.NewFromFloat(webSearchPrice).
    Mul(decimal.NewFromInt(int64(callCount))).
    Div(decimal.NewFromInt(1000)).
    Mul(dGroupRatio).Mul(dQuotaPerUnit)

// 类似的还有：File Search、Image Generation、Claude Web Search
// 每种工具有独立的定价策略
```

## 预扣费 → 结算机制

### 为什么需要预扣费？

AI 请求可能耗时很长（流式输出几十秒），如果不预扣费：
- 用户额度不足时仍能发起请求 → 产生坏账
- 并发请求可能超额消费

### 流程实现

```go
// 1. 预扣费（请求前）
preConsumedQuota := estimateQuota(promptTokens, modelRatio, groupRatio)
err := model.PreConsumeTokenQuota(tokenId, preConsumedQuota)
// 额度不足直接拒绝

// 2. 结算（请求完成后）
actualQuota := calculateActualQuota(usage)
err = service.SettleBilling(ctx, relayInfo, actualQuota)
// SettleBilling 内部处理：实际消费 vs 预扣费 的差额
// 多扣了 → 退回差额
// 少扣了 → 补扣差额

// 3. 失败退款（请求失败时）
defer func() {
    if newAPIError != nil {
        service.Refund(ctx, relayInfo)  // 退回全部预扣费
    }
}()
```

## 精度计算

**核心原则**：所有金额计算使用 `shopspring/decimal`，不使用 `float64`。

```go
// ❌ 浮点计算（精度丢失）
quota := float64(promptTokens) * modelRatio * groupRatio
// 1000 * 0.1 * 0.3 = 29.999999... → int(30) 或 int(29)？

// ✅ Decimal 精确计算
dPromptTokens := decimal.NewFromInt(int64(promptTokens))
dModelRatio := decimal.NewFromFloat(modelRatio)
dGroupRatio := decimal.NewFromFloat(groupRatio)
quota := dPromptTokens.Mul(dModelRatio).Mul(dGroupRatio).Round(0).IntPart()
```

**经验要点**：
- 所有涉及金额/额度的计算都用 `decimal`
- 最终取整用 `Round(0)` 而非直接 `int()` 转换
- 最小计费单位为 1（`quota == 0 && ratio != 0` 时强制设为 1）

## 异步任务的两阶段计费

视频/图片/音乐生成任务使用不同的计费模式：

```
1. 提交任务 → EstimateBilling（预估费用）→ 预扣费
2. 任务运行中...
3. 提交成功 → AdjustBillingOnSubmit（根据实际参数调整）
4. 任务完成 → AdjustBillingOnComplete（根据最终结果调整）
   - 例如：视频时长比预估短 → 退回差额
   - 例如：生成失败 → 全额退款
```

## 消费日志设计

每次消费记录完整的计费上下文：

```go
model.RecordConsumeLog(ctx, userId, RecordConsumeLogParams{
    ChannelId:        channelId,
    PromptTokens:     promptTokens,
    CompletionTokens: completionTokens,
    ModelName:        modelName,
    TokenName:        tokenName,      // 哪个 API Key
    Quota:            quota,           // 消耗额度
    Group:            group,           // 哪个分组
    IsStream:         isStream,        // 是否流式
    UseTimeSeconds:   useTimeSeconds,  // 耗时
    Other: map[string]any{             // 扩展信息
        "model_ratio":      modelRatio,
        "group_ratio":      groupRatio,
        "completion_ratio":  completionRatio,
        "cache_tokens":      cacheTokens,
        "web_search":        true,       // 是否调用了搜索
        "claude":            true,       // Claude 特有计费语义
    },
})
```

## 设计总结

| 要素 | 方案 | 理由 |
|------|------|------|
| 计算精度 | `shopspring/decimal` | 金融级精度，避免浮点误差 |
| 额度保护 | 预扣费 → 结算 | 防止并发超额消费 |
| 计费维度 | 多维 Token + 工具调用 | 适配不同提供商的计费差异 |
| 提供商差异 | `isClaudeUsageSemantic` | Claude 和 OpenAI 语义不同 |
| 扩展性 | `Other` map 存储 | 新增计费维度不改表结构 |

## 适用场景

- API 按量计费平台
- SaaS 多层级定价系统
- 需要精确计费的代理/转售平台
- 异步任务的预扣费结算场景
