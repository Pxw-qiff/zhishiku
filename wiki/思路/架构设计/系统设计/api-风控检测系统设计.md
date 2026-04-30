---
title: API风控检测系统设计
category: 架构设计
direction: 系统设计
tags:
  - 风控系统
  - 行为分析
  - 异常检测
  - 滑动窗口
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 滑动窗口行为分析
  - 多维度异常检测算法
  - 实时风控评分机制
  - 可配置规则引擎
---

# API 风控检测系统设计

> 来源项目：AI API 网关（Go + Gin），需要检测和记录用户异常使用行为（机器人请求、Token盗刷、共享账号），但不自动封禁。

## 设计原则

**仅检测+记录，不自动拦截。** 风控检测结果入库供管理员审查，由人工决策是否处理。避免误封误判带来的客诉风险。

## 架构设计

```
API 请求
   │
   ├──► RecordRequest(userId, ip)     ← 请求进入时记录
   │          │
   │          ▼
   │    UserBehaviorTracker（内存）
   │    ┌─────────────────────────┐
   │    │ requestTimes[userId][]  │ ← 时间戳(ms)
   │    │ userIPs[userId][]       │ ← IP记录
   │    │ tokenUsage[userId][]    │ ← Token消耗
   │    └─────────────────────────┘
   │
   ├──► RunAbuseDetection()           ← 请求进入时检测
   │    ├── DetectFixedInterval()     → 机器人特征
   │    ├── DetectIPSwitch()          → 共享账号
   │    └── DetectHighFrequency()     → 暴力请求
   │
   └──► RunTokenSurgeDetection()      ← 计费完成后检测
        └── DetectTokenSurge()        → Token盗刷
                │
                ▼
        SaveAbuseRecords() → 去重 → abuse_records 表
```

## 核心经验

### 1. 四维行为检测矩阵

| 检测类型 | 检测目标 | 算法 | 阈值 |
|---------|---------|------|------|
| 固定间隔 | 机器人/脚本 | 请求间隔标准差 | std_dev < 100ms² 且均值 < 1s |
| IP切换 | 共享账号/代理池 | 窗口内唯一IP计数 | 5分钟内 ≥5个不同IP |
| Token激增 | 盗刷/滥用 | 近1分钟 vs 基线倍数 | 超过基线5倍 |
| 高频请求 | DDoS/压测 | 窗口内请求计数 | 1分钟内 ≥100次 |

### 2. 固定间隔检测——标准差识别机器人

```go
func DetectFixedInterval(userId int) *model.AbuseRecord {
    // 计算相邻请求的时间间隔
    intervals := make([]float64, 0)
    for i := 1; i < len(times); i++ {
        intervals = append(intervals, float64(times[i]-times[i-1]))
    }
    // 计算方差（标准差的平方）
    variance := Σ(interval - mean)² / n
    
    // 方差极小 = 间隔极其固定 = 机器人特征
    if variance < threshold && mean < 1000ms {
        // severity 分级：方差越小越严重
    }
}
```

**经验要点**：
- 人类请求间隔随机性大（标准差高），脚本请求间隔固定（标准差低）
- 额外约束 `mean < 1s`——间隔长的定时任务不算异常
- 最少10个样本才检测，避免少量数据误判

### 3. Token激增检测——基线对比法

```go
func DetectTokenSurge(userId int) *model.AbuseRecord {
    // 近1分钟消耗
    recentTotal := sum(tokens in last 60s)
    // 基线：前4分钟每分钟平均
    baseline := max(sum(tokens in 60s~300s) / 4, MinBaseline)
    
    // 激增判定：近期 > 基线 × 5
    if recentTotal > baseline * 5 {
        ratio := recentTotal / baseline
        // severity 按倍数分级：5x=Low, 10x=Medium, 20x=High
    }
}
```

**经验要点**：
- **动态基线**：用用户自己的历史数据作对比，不是统一阈值——大客户正常消耗量大不会被误判
- **最低基线保护**（1000 tokens）：新用户或低频用户少量使用不触发
- Token激增在**计费完成后**检测（而非请求进入时），因为此时才知道实际消耗

### 4. 内存行为追踪器

```go
type UserBehaviorTracker struct {
    mu           sync.RWMutex
    requestTimes map[int][]int64     // 2分钟窗口
    userIPs      map[int][]ipRecord  // 5分钟窗口
    tokenUsage   map[int][]tokenRecord // 5分钟窗口
}
```

**经验要点**：
- 纯内存存储，不依赖 Redis——风控数据不需要跨实例共享（分布式部署各实例独立检测）
- 每次写入时顺带清理过期数据（`cutoff` 过滤），无需定时GC
- `RWMutex` 读写分离：检测时只需读锁，记录时才需写锁

### 5. 三级严重度判定

每种检测都输出三级严重度：

```go
severity := model.AbuseSeverityLow
if metricValue >= threshold * 2 { severity = Medium }
if metricValue >= threshold * 3 { severity = High }
```

**经验要点**：倍数递进——超阈值=Low、2倍=Medium、3倍=High，简单直观，便于管理员分级处理。

### 6. 去重入库

```go
func SaveAbuseRecords(records []*model.AbuseRecord) {
    for _, record := range records {
        // 5分钟内同用户同类型去重
        count, _ := model.CountRecentAbuseRecords(
            record.UserId, record.AbuseType, 300)
        if count > 0 { continue }
        model.CreateAbuseRecord(record)
    }
}
```

**经验要点**：机器人请求每秒都会触发检测，不去重会产生海量记录。5分钟去重窗口平衡了及时性和存储开销。

## 踩坑总结

| 坑 | 原因 | 解法 |
|----|------|------|
| 大客户被误判为高频 | 统一阈值不适用 | Token激增用动态基线对比 |
| 定时任务被判为机器人 | 间隔固定但间隔长 | 增加 mean < 1s 条件 |
| 风控记录爆炸增长 | 每次请求都入库 | 5分钟去重窗口 |
| 新用户少量消耗触发激增 | 基线为0时倍数无穷大 | 最低基线保护(1000 tokens) |

## 适用场景

- API 网关/SaaS 平台的用户行为监控
- 反爬虫/反机器人检测
- Token/额度消耗异常预警
- 共享账号检测
