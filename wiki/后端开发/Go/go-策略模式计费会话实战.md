# Go 策略模式计费会话实战

**摘要**：> 来源项目：AI API 网关（Go + Gin），需要同时支持钱包余额和订阅套餐两种计费方式，且要求预扣费→结算→退款全生命周期原子安全。
**标签**：#策略模式 #计费系统 #接口抽象 #预扣费
**创建日期**：2026-04-09

---

# Go 策略模式计费会话实战

> 来源项目：AI API 网关（Go + Gin），需要同时支持钱包余额和订阅套餐两种计费方式，且要求预扣费→结算→退款全生命周期原子安全。

## 问题场景

每次 API 请求需要：
1. 预估消耗并**预扣费**（悲观锁住额度）
2. 请求完成后按实际消耗**结算**（多退少补）
3. 请求失败时**退款**（归还预扣额度）

**核心难点**：钱包和订阅的扣费/退费逻辑完全不同，但上层调用需要统一接口，且必须保证资金安全。

## 架构设计

```
┌─────────────────────────────────────────────────┐
│             BillingSession                      │
│  preConsume() ──→ Settle() / Refund()           │
│  ┌─────────────────────────────────────────┐    │
│  │     FundingSource (接口)                 │    │
│  │  ┌──────────────┐  ┌──────────────────┐ │    │
│  │  │ WalletFunding │  │SubscriptionFunding│ │    │
│  │  │  (用户余额)   │  │  (订阅套餐额度)   │ │    │
│  │  └──────────────┘  └──────────────────┘ │    │
│  └─────────────────────────────────────────┘    │
└─────────────────────────────────────────────────┘
         │                     │
    DecreaseUserQuota    PreConsumeUserSubscription
    IncreaseUserQuota    RefundSubscriptionPreConsume
```

## 核心经验

### 1. FundingSource 接口——策略模式核心

```go
type FundingSource interface {
    Source() string              // "wallet" 或 "subscription"
    PreConsume(amount int) error // 预扣费
    Settle(delta int) error     // 结算差额（正数补扣，负数退还）
    Refund() error              // 退还所有预扣费
}
```

**经验要点**：
- 四个方法覆盖计费全生命周期，上层完全不关心具体实现
- `Settle(delta)` 用差额语义而非绝对值，避免上层重复计算
- 接口足够精简，新增计费方式（如积分、代金券）只需实现4个方法

### 2. BillingSession——有状态的生命周期管理

```go
type BillingSession struct {
    funding          FundingSource
    preConsumedQuota int    // 实际预扣额度
    tokenConsumed    int    // 令牌额度扣减量
    fundingSettled   bool   // 资金来源已提交
    settled          bool   // 全部结算完成
    refunded         bool   // 已退款
    mu               sync.Mutex
}
```

**经验要点**：
- 用**状态标记**防止重复操作：`settled`/`refunded`/`fundingSettled` 三重保护
- `Mutex` 保护并发安全——Settle 和 Refund 可能被不同 goroutine 调用
- `fundingSettled` 解决半提交问题：资金已结算但令牌调整失败时，Refund 不会误退资金

### 3. 预扣费原子回滚

```go
func (s *BillingSession) preConsume(c *gin.Context, quota int) *types.NewAPIError {
    // 1) 预扣令牌额度
    if err := PreConsumeTokenQuota(s.relayInfo, effectiveQuota); err != nil {
        return err  // 令牌预扣失败，直接返回
    }
    s.tokenConsumed = effectiveQuota

    // 2) 预扣资金来源
    if err := s.funding.PreConsume(effectiveQuota); err != nil {
        // 资金预扣失败，回滚令牌额度
        if s.tokenConsumed > 0 {
            model.IncreaseTokenQuota(...)
            s.tokenConsumed = 0
        }
        return err
    }
    return nil
}
```

**经验要点**：两步预扣按顺序执行，第二步失败时回滚第一步，实现**手动两阶段提交**。

### 4. 工厂函数——偏好回退策略

```go
func NewBillingSession(...) (*BillingSession, *types.NewAPIError) {
    switch pref {
    case "subscription_only":
        return trySubscription()
    case "wallet_only":
        return tryWallet()
    case "subscription_first":
        session, err := trySubscription()
        if err != nil && err.Code == InsufficientQuota {
            return tryWallet()  // 订阅不足时回退到钱包
        }
        return session, err
    case "wallet_first":
        // 镜像逻辑：钱包不足回退到订阅
    }
}
```

**经验要点**：
- 用闭包 `tryWallet`/`trySubscription` 封装创建逻辑，避免代码重复
- 回退时只对 `InsufficientQuota` 错误回退，其他错误直接传播
- 套餐令牌强制 `subscription_only`，普通令牌强制 `wallet_only`——**计费隔离**

### 5. 退款的幂等与异步

```go
func (s *BillingSession) Refund(c *gin.Context) {
    s.mu.Lock()
    if s.settled || s.refunded || !s.needsRefundLocked() {
        s.mu.Unlock()
        return  // 幂等：已结算/已退款/无需退款
    }
    s.refunded = true
    s.mu.Unlock()

    // 复制值到闭包，异步执行
    gopool.Go(func() {
        funding.Refund()
        model.IncreaseTokenQuota(...)
    })
}
```

**经验要点**：
- 先标记 `refunded=true` 再释放锁，保证幂等
- 闭包复制必要字段，避免引用 BillingSession 造成竞态
- 异步退款不阻塞主请求，提高响应速度

### 6. 钱包 vs 订阅的退款差异

```go
// 钱包退款：不能重试（非幂等的 IncreaseUserQuota 会多退额度）
func (w *WalletFunding) Refund() error {
    return model.IncreaseUserQuota(w.userId, w.consumed, false)
}

// 订阅退款：可以重试（requestId 提供幂等保护）
func (s *SubscriptionFunding) Refund() error {
    return refundWithRetry(func() error {
        return model.RefundSubscriptionPreConsume(s.requestId)
    })
}
```

**经验要点**：是否可重试取决于底层操作是否幂等——`quota += N` 不幂等，`requestId` 去重幂等。

## 设计模式总结

| 模式 | 应用点 | 效果 |
|------|--------|------|
| 策略模式 | `FundingSource` 接口 | 计费方式可插拔 |
| 工厂方法 | `NewBillingSession` | 封装偏好→策略的映射 |
| 状态机 | settled/refunded/fundingSettled | 防止非法状态转换 |
| 两阶段提交 | preConsume 的手动回滚 | 原子性保证 |

## 适用场景

- SaaS 多计费方式（余额/订阅/积分/代金券）
- 任何需要预扣→结算→退款生命周期的交易系统
- 支付渠道策略切换（微信/支付宝/银行卡）

## 相关页面

