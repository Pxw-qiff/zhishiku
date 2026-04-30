---
title: 两阶段令牌桶 QPS 限速实战
category: 架构设计
direction: 高并发
tags:
  - 限流
  - 令牌桶
  - QPS限速
  - Redis
created: 2026-04-09
complexity: ⭐⭐⭐
related:
  - Redis熔断器与滑动窗口限流实践
capabilities:
  - 限流策略与熔断降级
  - Redis数据结构与缓存策略
---

# 两阶段令牌桶 QPS 限速实战

> 来源项目：AI API 网关的 QPS 限速中间件，支持 Redis 和内存两种模式，采用两阶段令牌桶策略平衡用户体验和系统保护。

## 问题场景

传统的严格 QPS 限速（如 10 req/s）存在一个体验问题：用户刚开始批量请求时，即使离系统瓶颈很远，也会被频繁拒绝。

**实际需求**：允许短暂的突发请求（如页面初始化时并发加载多个模型），但持续高频请求仍需严格限速。

## 两阶段设计

```
┌─────────────────────────────────────────┐
│  阶段1: 突发期（前2秒）                    │
│  允许 3倍 QPS（如 QPS=10，实际允许 30/s）    │
├─────────────────────────────────────────┤
│  阶段2: 严格期（2秒之后）                   │
│  严格按配置的 QPS 限速                      │
├─────────────────────────────────────────┤
│  空闲恢复（5秒无请求后重置）                 │
│  下次请求重新进入突发期                      │
└─────────────────────────────────────────┘
```

## 核心实现

### 内存模式 — 令牌桶

```go
const (
    burstDuration  = 2 * time.Second  // 突发允许时长
    burstMultiple  = 3                // 突发期间 QPS 倍数
    recoveryPeriod = 5 * time.Second  // 空闲多久后重置突发状态
)

type qpsMemoryLimiterEntry struct {
    tokens         float64
    baseRate       float64    // 配置的 QPS 值
    lastTime       time.Time
    burstStartTime time.Time
    inBurst        bool       // 是否在突发期
    mu             sync.Mutex
}

func (e *qpsMemoryLimiterEntry) allow() bool {
    e.mu.Lock()
    defer e.mu.Unlock()

    now := time.Now()
    elapsed := now.Sub(e.lastTime).Seconds()
    e.lastTime = now

    // 空闲超过恢复期，重置突发状态
    if elapsed > recoveryPeriod.Seconds() {
        e.inBurst = false
    }

    // 进入突发期
    if !e.inBurst {
        e.inBurst = true
        e.burstStartTime = now
    }

    // 计算当前允许的速率
    rate := e.baseRate
    if e.inBurst && now.Sub(e.burstStartTime) < burstDuration {
        rate = e.baseRate * burstMultiple  // 突发期3倍速率
    }

    // 令牌桶补充
    e.tokens += elapsed * rate
    if e.tokens > rate {
        e.tokens = rate  // 令牌上限 = 当前速率
    }

    // 尝试消费一个令牌
    if e.tokens >= 1 {
        e.tokens--
        return true
    }
    return false
}
```

### Redis 模式 — Lua 脚本原子操作

```go
func qpsRedisLimiter(c *gin.Context, userId int, group string, qpsLimit int, ...) {
    key := fmt.Sprintf("qps:%s:%d", group, userId)

    // Redis Lua 脚本实现令牌桶：
    // 1. 获取上次时间和当前令牌数
    // 2. 计算应补充的令牌（考虑两阶段速率）
    // 3. 尝试消费一个令牌
    // 4. 原子更新状态
    // 所有操作在一个 Lua 脚本中完成，保证原子性
}
```

### 限速优先级

```
套餐 QPSLimit > 0  →  使用套餐限速（独立生效，不依赖全局开关）
     ↓ 否则
分组 QPS 配置     →  使用分组限速（需要全局开关启用）
     ↓ 否则
不限速
```

## 为什么选择两阶段而非固定令牌桶

| 方案 | 首次响应 | 持续保护 | 用户体验 |
|------|----------|----------|----------|
| 固定令牌桶 | ❌ 可能被拒 | ✅ 稳定 | 一般 |
| 滑动窗口 | ❌ 可能被拒 | ✅ 稳定 | 一般 |
| 两阶段令牌桶 | ✅ 3倍容忍 | ✅ 2秒后严格 | **好** |
| 无限制 | ✅ 畅通 | ❌ 无保护 | 危险 |

## 双模式降级策略

```go
func QPSLimit() func(c *gin.Context) {
    return func(c *gin.Context) {
        if common.RedisEnabled {
            qpsRedisLimiter(c, userId, group, qpsLimit, ...)
        } else {
            qpsMemoryLimiter(c, userId, group, qpsLimit, ...)
        }
    }
}
```

**经验要点**：
- Redis 可用时用 Redis（支持分布式多实例共享限速状态）
- Redis 不可用时自动降级到内存模式（单实例限速，总比不限好）
- 两种模式实现相同的两阶段逻辑，行为一致

## 关键细节

1. **令牌上限 = 当前速率**：防止长时间空闲后积攒大量令牌，导致突然的请求洪峰
2. **key 设计**：`qps:{group}:{userId}`，按用户+分组隔离，避免一个用户影响同组其他人
3. **sync.Map 存储**：内存模式使用 `sync.Map` 存储限速器实例，天然支持并发读写
4. **错误处理**：限速器内部错误不应影响业务请求，出错时放行并记录日志

## 适用场景

- API 网关的调用频率限制
- 微服务间的流量控制
- 面向用户的接口防刷
- 任何需要平衡突发流量和持续保护的场景
