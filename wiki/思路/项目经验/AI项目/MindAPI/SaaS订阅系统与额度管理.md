---
title: SaaS订阅系统与额度管理
category: 项目经验
direction: AI项目
project: MindAPI
tags:
  - 订阅系统
  - SaaS
  - 乐观锁
  - 额度控制
  - 套餐管理
  - 并发安全
scenes:
  - 订阅套餐设计
  - 额度周期重置
  - 消耗优先级
  - 分组权益升级
pitfalls:
  - 并发扣费超额
  - 订阅过期降级失败
  - 额度重置时机错误
capabilities:
  - 乐观锁防并发超扣
  - 龙虾套餐模型白名单
complexity: ⭐⭐⭐⭐
created: 2026-04-10
---

# SaaS订阅系统与额度管理

## 问题背景

AI API 网关需要支持 SaaS 订阅模式：

1. **订阅套餐**：不同档位的套餐，提供不同的额度和权益
2. **额度管理**：周期性重置额度，防止并发超扣
3. **分组升级**：订阅用户自动升级到高权限分组
4. **龙虾套餐**：特殊套餐，绑定特定模型和渠道

## 数据模型

### 订阅计划 SubscriptionPlan

```go
// model/subscription.go

type SubscriptionPlan struct {
    Id            int     `json:"id" gorm:"primaryKey"`
    Name          string  `json:"name" gorm:"type:varchar(100)"`
    Description   string  `json:"description" gorm:"type:text"`
    
    // 价格
    Price         float64 `json:"price"`
    OriginalPrice float64 `json:"original_price"`
    
    // 时长配置
    Duration      int     `json:"duration"`      // 时长数值
    DurationUnit  string  `json:"duration_unit"` // day/week/month/year
    
    // 额度配置
    Quota         int     `json:"quota"`           // 总额度
    ResetPeriod   string  `json:"reset_period"`    // 重置周期: none/daily/weekly/monthly
    
    // 分组升级
    GroupUpgrade  string  `json:"group_upgrade"`   // 升级到的分组名
    
    // 龙虾套餐配置
    IsLobster     bool    `json:"is_lobster"`      // 是否龙虾套餐
    LobsterModels string  `json:"lobster_models"`  // 允许的模型列表 (JSON)
    LobsterChannels string `json:"lobster_channels"` // 固定渠道列表 (JSON)
    
    Status        int     `json:"status"`
    CreatedTime   int64   `json:"created_time"`
}

const (
    DurationUnitDay   = "day"
    DurationUnitWeek  = "week"
    DurationUnitMonth = "month"
    DurationUnitYear  = "year"
)

const (
    ResetPeriodNone    = "none"    // 不重置
    ResetPeriodDaily   = "daily"   // 每日重置
    ResetPeriodWeekly  = "weekly"  // 每周重置
    ResetPeriodMonthly = "monthly" // 每月重置
)
```

### 用户订阅 UserSubscription

```go
type UserSubscription struct {
    Id              int    `json:"id" gorm:"primaryKey"`
    UserId          int    `json:"user_id" gorm:"index"`
    PlanId          int    `json:"plan_id"`
    
    // 时间范围
    StartTime       int64  `json:"start_time"`
    EndTime         int64  `json:"end_time"`
    
    // 额度管理
    TotalQuota      int    `json:"total_quota"`      // 周期总额度
    UsedQuota       int    `json:"used_quota"`       // 已使用额度
    LastResetTime   int64  `json:"last_reset_time"`  // 上次重置时间
    
    // 乐观锁
    Version         int    `json:"version" gorm:"default:0"`
    
    Status          int    `json:"status"`
    CreatedTime     int64  `json:"created_time"`
}
```

## 核心功能实现

### 1. 额度消耗（乐观锁防超扣）

```go
func ConsumeSubscriptionQuota(subscriptionId, userId, quota int) error {
    for retry := 0; retry < 3; retry++ {
        // 1. 查询当前订阅
        sub, err := GetUserSubscription(subscriptionId)
        if err != nil {
            return err
        }
        
        // 2. 检查是否过期
        if sub.EndTime < time.Now().Unix() {
            return errors.New("subscription expired")
        }
        
        // 3. 检查是否需要重置额度
        if needsReset(sub) {
            sub.UsedQuota = 0
            sub.LastResetTime = time.Now().Unix()
        }
        
        // 4. 检查额度是否足够
        remaining := sub.TotalQuota - sub.UsedQuota
        if remaining < quota {
            return errors.New("subscription quota insufficient")
        }
        
        // 5. 乐观锁更新
        result := DB.Model(&UserSubscription{}).
            Where("id = ? AND version = ?", subscriptionId, sub.Version).
            Updates(map[string]interface{}{
                "used_quota":      gorm.Expr("used_quota + ?", quota),
                "last_reset_time": sub.LastResetTime,
                "version":         gorm.Expr("version + 1"),
            })
        
        if result.RowsAffected > 0 {
            return nil // 成功
        }
        
        // 版本冲突，重试
        time.Sleep(time.Millisecond * 10)
    }
    
    return errors.New("concurrent update conflict")
}
```

### 2. 额度重置判断

```go
func needsReset(sub *UserSubscription) bool {
    plan, _ := GetSubscriptionPlan(sub.PlanId)
    if plan == nil || plan.ResetPeriod == ResetPeriodNone {
        return false
    }
    
    now := time.Now()
    lastReset := time.Unix(sub.LastResetTime, 0)
    
    switch plan.ResetPeriod {
    case ResetPeriodDaily:
        // 判断是否跨天
        return now.YearDay() != lastReset.YearDay() || now.Year() != lastReset.Year()
        
    case ResetPeriodWeekly:
        // 判断是否跨周（以周一为起点）
        _, nowWeek := now.ISOWeek()
        _, lastWeek := lastReset.ISOWeek()
        return nowWeek != lastWeek || now.Year() != lastReset.Year()
        
    case ResetPeriodMonthly:
        // 判断是否跨月
        return now.Month() != lastReset.Month() || now.Year() != lastReset.Year()
    }
    
    return false
}
```

### 3. 订阅购买与分组升级

```go
func CreateUserSubscription(userId, planId int, orderId string) (*UserSubscription, error) {
    plan, err := GetSubscriptionPlan(planId)
    if err != nil {
        return nil, err
    }
    
    now := time.Now()
    
    // 计算结束时间
    endTime := calculateEndTime(now, plan.Duration, plan.DurationUnit)
    
    sub := &UserSubscription{
        UserId:        userId,
        PlanId:        planId,
        StartTime:     now.Unix(),
        EndTime:       endTime.Unix(),
        TotalQuota:    plan.Quota,
        UsedQuota:     0,
        LastResetTime: now.Unix(),
        Status:        1,
        CreatedTime:   now.Unix(),
    }
    
    if err := DB.Create(sub).Error; err != nil {
        return nil, err
    }
    
    // 分组升级
    if plan.GroupUpgrade != "" {
        upgradeUserGroup(userId, plan.GroupUpgrade)
    }
    
    return sub, nil
}

func calculateEndTime(start time.Time, duration int, unit string) time.Time {
    switch unit {
    case DurationUnitDay:
        return start.AddDate(0, 0, duration)
    case DurationUnitWeek:
        return start.AddDate(0, 0, duration*7)
    case DurationUnitMonth:
        return start.AddDate(0, duration, 0)
    case DurationUnitYear:
        return start.AddDate(duration, 0, 0)
    }
    return start
}
```

### 4. 订阅过期降级

```go
func CheckAndDowngradeExpiredSubscriptions() {
    // 查询所有过期但未处理的订阅
    var subs []UserSubscription
    DB.Where("end_time < ? AND status = ?", time.Now().Unix(), 1).Find(&subs)
    
    for _, sub := range subs {
        // 标记订阅为过期
        DB.Model(&sub).Update("status", 0)
        
        // 检查用户是否还有其他有效订阅
        hasActive := HasActiveSubscription(sub.UserId)
        if !hasActive {
            // 降级用户分组
            downgradeUserGroup(sub.UserId)
        }
    }
}

func downgradeUserGroup(userId int) {
    // 获取用户当前分组
    user, _ := GetUserById(userId)
    if user == nil {
        return
    }
    
    // 检查是否还有其他有效订阅提供的分组
    activeSubs := GetUserActiveSubscriptions(userId)
    
    highestGroup := "default" // 默认分组
    for _, sub := range activeSubs {
        plan, _ := GetSubscriptionPlan(sub.PlanId)
        if plan != nil && plan.GroupUpgrade != "" {
            if getGroupPriority(plan.GroupUpgrade) > getGroupPriority(highestGroup) {
                highestGroup = plan.GroupUpgrade
            }
        }
    }
    
    // 更新用户分组
    DB.Model(user).Update("group", highestGroup)
}
```

## 龙虾套餐

龙虾套餐是特殊的订阅类型，具有以下特性：

1. **模型白名单**：只能使用指定的模型列表
2. **固定渠道**：请求只路由到指定渠道
3. **独立额度**：与普通额度隔离

```go
// 检查龙虾套餐权限
func CheckLobsterAccess(userId int, modelName string) (bool, []int) {
    subs := GetUserActiveSubscriptions(userId)
    
    for _, sub := range subs {
        plan, _ := GetSubscriptionPlan(sub.PlanId)
        if plan == nil || !plan.IsLobster {
            continue
        }
        
        // 检查模型是否在白名单中
        allowedModels := parseJSONArray(plan.LobsterModels)
        if !contains(allowedModels, modelName) {
            continue
        }
        
        // 检查额度是否足够
        if sub.TotalQuota-sub.UsedQuota <= 0 {
            continue
        }
        
        // 返回固定渠道列表
        channels := parseIntArray(plan.LobsterChannels)
        return true, channels
    }
    
    return false, nil
}
```

## 缓存策略

订阅计划使用缓存减少数据库查询：

```go
var (
    subscriptionPlanCache = make(map[int]*SubscriptionPlan)
    subscriptionPlanLock  sync.RWMutex
)

func GetSubscriptionPlanCached(planId int) (*SubscriptionPlan, error) {
    subscriptionPlanLock.RLock()
    if plan, ok := subscriptionPlanCache[planId]; ok {
        subscriptionPlanLock.RUnlock()
        return plan, nil
    }
    subscriptionPlanLock.RUnlock()
    
    // 从数据库加载
    plan, err := GetSubscriptionPlan(planId)
    if err != nil {
        return nil, err
    }
    
    subscriptionPlanLock.Lock()
    subscriptionPlanCache[planId] = plan
    subscriptionPlanLock.Unlock()
    
    return plan, nil
}

func InvalidateSubscriptionPlanCache(planId int) {
    subscriptionPlanLock.Lock()
    delete(subscriptionPlanCache, planId)
    subscriptionPlanLock.Unlock()
}
```

## 常见陷阱

### 1. 并发超扣

**问题**：多请求并发消耗额度时超扣

**解决**：使用乐观锁（version 字段）+ 数据库原子操作

### 2. 额度重置时机

**问题**：跨时区用户的重置时机不一致

**解决**：使用服务器时区统一判断，或记录用户时区偏移

### 3. 订阅续费叠加

**问题**：用户在订阅未过期时续费，时间应该叠加还是覆盖

**解决**：

```go
func RenewSubscription(sub *UserSubscription, plan *SubscriptionPlan) {
    now := time.Now()
    
    // 如果当前订阅未过期，从当前结束时间开始计算
    startTime := now
    if sub.EndTime > now.Unix() {
        startTime = time.Unix(sub.EndTime, 0)
    }
    
    newEndTime := calculateEndTime(startTime, plan.Duration, plan.DurationUnit)
    
    // 更新订阅
    DB.Model(sub).Updates(map[string]interface{}{
        "end_time":   newEndTime.Unix(),
        "total_quota": plan.Quota, // 重置额度
        "used_quota":  0,
    })
}
```

## 相关文档

- [[MindAPI-项目全景与核心架构]]
- [[统一计费会话生命周期管理]]
- [[渠道选择与智能负载均衡]]
