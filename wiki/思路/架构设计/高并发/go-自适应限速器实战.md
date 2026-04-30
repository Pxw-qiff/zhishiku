---
title: Go 自适应限速器实战
category: 架构设计
direction: 高并发
tags:
  - 自适应限速
  - 负载评估
  - 滑动窗口
  - 熔断降级
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - Go 自适应限速器实战核心实现
---

# Go 自适应限速器实战

> 来源项目：AI API 网关（Go + Gin），QPS限速之上的高级保护层——根据系统实时负载动态调整限额，高负载时自动降速、低负载时渐进恢复。

## 问题场景

静态限速（如令牌桶QPS限速）只能防止超量请求，但无法感知系统真实负载：
- 上游 AI 提供商响应变慢时，静态限额仍然放行请求，导致请求堆积
- 错误率飙升时，继续放行只会加剧雪崩
- 恢复正常后，限额需要逐级放开，避免流量突增再次压垮

**需求**：在固定限速之上叠加一层**动态系数**，负载越高系数越小，限额自动缩减。

## 架构设计

```
请求进入
   │
   ▼
┌─────────────────────────────────────┐
│        AdaptiveThrottler            │
│                                     │
│  ┌──────────┐  ┌──────────────────┐ │
│  │ 并发计数  │  │  滑动窗口统计     │ │
│  │ (atomic)  │  │ 延迟[] + 错误[]  │ │
│  └──────────┘  └──────────────────┘ │
│           │              │          │
│           ▼              ▼          │
│  ┌──────────────────────────────┐   │
│  │  evaluateLoad() 负载评估     │   │
│  │  3维度 × 4等级 → 限速系数     │   │
│  └──────────────────────────────┘   │
│           │                         │
│           ▼                         │
│  throttleFactor: 1.0 → 0.2         │
└─────────────────────────────────────┘
   │
   ▼
原限额 × throttleFactor = 实际限额
```

## 核心经验

### 1. 四级负载等级与三维度评估

```go
const (
    LoadLevelNormal   = "normal"    // 限速系数 1.0（100%）
    LoadLevelModerate = "moderate"  // 限速系数 0.8（80%）
    LoadLevelHigh     = "high"      // 限速系数 0.5（50%）
    LoadLevelCritical = "critical"  // 限速系数 0.2（20%）
)
```

三个维度独立评估，**取最严重等级**：

| 维度 | Moderate | High | Critical |
|------|----------|------|----------|
| 并发请求数 | ≥100 | ≥200 | ≥500 |
| 平均响应时间 | ≥500ms | ≥1000ms | ≥3000ms |
| 错误率 | ≥1% | ≥5% | ≥10% |

**经验要点**：任一维度触发高等级，整体就升到该等级。这是**保守策略**——安全优先。

### 2. 滑动窗口数据采集

```go
type AdaptiveThrottler struct {
    concurrentRequests int64          // 原子计数：实时并发
    latencyWindow      []latencyRecord // 60秒窗口：延迟记录
    requestWindow      []requestRecord // 60秒窗口：请求结果
    windowMu           sync.Mutex     // 窗口数据锁
}

func (t *AdaptiveThrottler) RecordLatency(latencyMs int64) {
    t.windowMu.Lock()
    t.latencyWindow = append(t.latencyWindow, latencyRecord{latencyMs, now})
    // 清理过期数据
    cutoff := now - 60
    filtered := make([]latencyRecord, 0, len(t.latencyWindow))
    for _, r := range t.latencyWindow {
        if r.timestamp > cutoff { filtered = append(filtered, r) }
    }
    t.latencyWindow = filtered
    t.windowMu.Unlock()
    t.evaluateLoad()  // 每次记录后触发评估
}
```

**经验要点**：
- 并发数用 `atomic` 无锁操作，极低开销
- 延迟和错误率用带时间戳的切片做滑动窗口，写入时顺带清理过期数据
- 每次 `RecordLatency` 触发一次评估，无需额外定时器

### 3. 渐进恢复 + 冷却时间

```go
if newFactor > t.throttleFactor {
    // 尝试恢复（系数变大）
    if now - t.lastThrottleAt < ThrottleRecoveryCooldown {
        return  // 30秒冷却期内不恢复
    }
    // 渐进恢复：每次只恢复一级
    // Critical → High → Moderate → Normal
    if t.currentLevel == LoadLevelCritical && newLevel == LoadLevelNormal {
        newLevel = LoadLevelHigh  // 不能一步跳到 Normal
    }
}
```

**经验要点**：
- **冷却时间**（30秒）：恢复后短时间内不再变化，防止频繁抖动
- **渐进恢复**：Critical 不能直接跳 Normal，必须 Critical→High→Moderate→Normal 逐级过渡
- 降级是即时的（检测到就立即生效），恢复是渐进的——**快降慢升**策略

### 4. 限速系数应用

```go
func (t *AdaptiveThrottler) ApplyThrottleFactor(limit int) int {
    factor := t.GetThrottleFactor()
    if factor >= 1.0 { return limit }
    adjusted := int(float64(limit) * factor)
    if adjusted < 1 { adjusted = 1 }  // 至少保留1
    return adjusted
}
```

**经验要点**：
- 乘法语义：`原限额 × 系数 = 实际限额`，调用方无需关心具体等级
- 保底值1：即使 Critical 20% 也不会完全封死，避免全拒导致无法恢复
- 与原有限速正交：QPS令牌桶先算出基础限额，再乘以自适应系数

### 5. 并发安全设计

```go
type AdaptiveThrottler struct {
    mu       sync.RWMutex  // 保护状态（currentLevel、throttleFactor）
    windowMu sync.Mutex    // 保护滑动窗口数据
}
```

**经验要点**：双锁分离——状态读取频繁用 `RWMutex`，窗口数据写入用独立 `Mutex`，避免写窗口时阻塞状态读取。

## 与静态限速的对比

| 特性 | 静态限速（令牌桶） | 自适应限速 |
|------|-------------------|-----------|
| 触发条件 | 请求数超过固定阈值 | 系统负载超过动态阈值 |
| 调整方式 | 固定拒绝 | 动态缩减限额 |
| 恢复方式 | 令牌桶自动补充 | 冷却+渐进恢复 |
| 适用场景 | 防突发流量 | 防级联故障/雪崩 |
| 集成方式 | 独立中间件 | 叠加在其他限速之上 |

## 适用场景

- API 网关/代理的自适应降级
- 依赖外部服务的系统（上游慢时自动限流）
- 微服务间的级联保护
- 任何需要「感知负载」而非「固定限额」的限流场景
