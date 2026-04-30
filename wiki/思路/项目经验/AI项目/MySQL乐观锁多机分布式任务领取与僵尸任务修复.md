---
title: MySQL乐观锁多机分布式任务领取与僵尸任务修复
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - MyBatis-Plus
  - 乐观锁
  - "@Version"
  - 分布式任务
  - 僵尸任务
  - 状态更新
scenes:
  - 多台机器并发从数据库领取任务需要防止重复处理
  - 任务处理完成后状态更新失败需要保证最终一致性
  - 分布式部署下需要追踪每个任务由哪台机器处理
pitfalls:
  - 乐观锁更新失败静默忽略（只打warn日志）导致任务永远停留在进行中
  - 重试时未刷新version导致所有重试都失败
  - updateById不检查返回值以为成功实则失败
created: 2026-04-12
complexity: ⭐⭐⭐
related:
  - type: 同源模式
    doc: 架构设计/系统设计/sqlite-乐观锁多机任务分发
    note: 本文侧重MySQL+MyBatis-Plus企业级实现，对方侧重SQLite轻量级实现
capabilities:
  - MyBatis-Plus批量操作与分页
  - 乐观锁并发控制与原子操作
---

# MySQL乐观锁多机分布式任务领取与僵尸任务修复

## 业务背景

多台服务器同时运行，每台服务器上有多个线程，都会定时从 `live_success` 表扫描 `task_status=0`（待录制）的任务。如果不加协调，同一个直播间可能被两台服务器同时录制——浪费存储空间，还可能导致文件名冲突。

**解决方案**：使用 MySQL 乐观锁，每台机器领取任务时执行 `UPDATE WHERE status=0 AND version=N`，只有一台机器能成功（返回影响行数=1），其他机器失败（返回0）自动放弃该任务。

与 Audio-Check 项目的 SQLite 乐观锁实现的区别：本项目使用 MySQL 8.0 + MyBatis-Plus `@Version` 注解，实现语言为 Java，并发模型为多线程+多进程混合，且引入了 `machine_id` 字段追踪执行机器。

## 数据结构

### live_success 表关键字段

```sql
CREATE TABLE live_success (
    id          BIGINT PRIMARY KEY,
    task_status TINYINT DEFAULT 0 COMMENT '0-待录制 1-录制中 2-失败 3-完成 5-待AI核查',
    machine_id  VARCHAR(64) COMMENT '执行机器标识',
    version     INT DEFAULT 0 COMMENT '乐观锁版本号（MyBatis-Plus @Version）',
    update_time DATETIME COMMENT '最后更新时间',
    ...
);
```

### LiveSuccess 实体

```java
@TableName("live_success")
public class LiveSuccess {
    @TableId(value = "id", type = IdType.ASSIGN_ID)
    private Long id;

    private Integer taskStatus;   // 任务状态

    @TableField("machine_id")
    private String machineId;     // 执行机器标识

    @Version                      // MyBatis-Plus乐观锁注解
    private Integer version;      // 版本号（每次更新自动+1）
}
```

## 任务领取流程

### 1. 查询待领取任务（单条，降低冲突概率）

```java
// 每次只查1条（而非批量查询），减少多台机器同时争抢同一批任务的概率
List<LiveSuccess> tasks = liveSuccessMapper.selectPendingTasks(1);
if (tasks.isEmpty()) {
    Thread.sleep(60_000);  // 无任务等待1分钟
    continue;
}
LiveSuccess task = tasks.get(0);
```

对应 Mapper XML（带索引的查询，避免全表扫描）：

```xml
<select id="selectPendingTasks" resultType="LiveSuccess">
    SELECT * FROM live_success
    WHERE task_status = 0
      AND retry_status = 0
    ORDER BY create_time ASC
    LIMIT #{limit}
</select>
```

### 2. 乐观锁领取（UPDATE WHERE version=N）

```java
// 尝试将任务状态从0改为1（进行中），同时记录当前机器
int updated = liveSuccessMapper.tryClaimTask(
    task.getId(),
    TaskConstants.TASK_STATUS_IN_PROGRESS,  // 新状态=1
    getMachineId(),                          // 当前机器标识
    task.getVersion()                        // 旧version
);

if (updated == 0) {
    // 领取失败（其他机器已领走），放弃，继续找下一条
    log.debug("任务{}已被其他机器领取，跳过", task.getId());
    continue;
}

// 领取成功，执行录制任务
executeRecordTask(task);
```

对应 Mapper XML（核心SQL）：

```xml
<update id="tryClaimTask">
    UPDATE live_success
    SET task_status = #{newStatus},
        machine_id  = #{machineId},
        version     = version + 1,
        update_time = NOW()
    WHERE id      = #{id}
      AND version = #{version}
      AND task_status = 0
</update>
```

### 3. 机器标识生成

```java
private static String machineId;

public static String getMachineId() {
    if (machineId == null) {
        synchronized (TranscribeService.class) {
            if (machineId == null) {
                try {
                    // hostname + 进程ID + 启动时间戳（保证多进程唯一）
                    String hostname = InetAddress.getLocalHost().getHostName();
                    long pid = ProcessHandle.current().pid();
                    machineId = hostname + "-" + pid;
                } catch (Exception e) {
                    machineId = "unknown-" + System.currentTimeMillis();
                }
            }
        }
    }
    return machineId;
}
```

## 任务状态更新（含乐观锁重试）

### 问题根因：更新失败静默忽略（BUG-015）

**错误的原始代码**：

```java
// 错误：更新失败时只打印warn日志，不重试，不抛异常
int updated = liveSuccessMapper.updateRecordSuccess(
    task.getId(), TaskConstants.TASK_STATUS_DONE, ..., task.getVersion());

if (updated == 0) {
    log.warn("任务状态更新失败（版本冲突）: {}", task.getId());
    // 没有重试！没有抛异常！
    // 结果：task_status 永远停留在 1（录制中），任务永远不会再被领取
}
return;  // 误以为成功，继续下一个任务
```

**僵尸任务的形成链**：
```
机器A领取任务（task_status=1, version=1）
           ↓
机器A录制完成，调用 updateRecordSuccess(version=1)
           ↓
但此时 version 已变为2（可能是监控/运维脚本更新了某字段）
           ↓
UPDATE 影响0行（version不匹配）→ 只打warn，不重试
           ↓
task_status 永远停留在1（录制中），无法被重新领取
           ↓
僵尸任务形成，直到人工干预
```

### 修复：3次重试 + 每次刷新最新 version

```java
protected void updateTaskSuccess(LiveSuccess task, String videoPath,
        Long fileSize, Integer duration) {
    int maxRetries = 3;

    for (int retry = 0; retry < maxRetries; retry++) {
        // 关键：每次重试都重新查询最新version（不能复用旧version）
        LiveSuccess latestTask = liveSuccessMapper.selectById(task.getId());
        if (latestTask == null) {
            throw new RuntimeException("任务不存在，可能已被删除: " + task.getId());
        }

        int updated = liveSuccessMapper.updateRecordSuccess(
            task.getId(),
            TaskConstants.TASK_STATUS_DONE,
            videoPath, fileSize, duration,
            latestTask.getVersion()   // 使用最新version
        );

        if (updated > 0) {
            log.info("任务状态更新成功（成功录制）: {}", task.getId());
            return;
        }

        log.warn("乐观锁冲突，第{}/{}次重试（taskId={}）", retry + 1, maxRetries, task.getId());
        try {
            Thread.sleep(100L * (retry + 1));  // 递增等待：100ms, 200ms, 300ms
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new RuntimeException("重试被中断", e);
        }
    }

    // 重试耗尽：必须抛异常，让上层感知并告警
    throw new RuntimeException(
        "任务状态更新失败，乐观锁重试3次均未成功（taskId=" + task.getId() + "）");
}
```

### 失败状态更新（保留 ai_reason 不覆盖）

```java
protected void updateTaskFailed(LiveSuccess task, Integer failReason) {
    int maxRetries = 3;

    for (int retry = 0; retry < maxRetries; retry++) {
        LiveSuccess latestTask = liveSuccessMapper.selectById(task.getId());
        if (latestTask == null) return;  // 任务已不存在，视为成功

        // 保留原有 ai_reason（不覆盖审核阶段写入的AI判断原因）
        // 只更新录制相关字段
        int updated = liveSuccessMapper.updateRecordFailed(
            task.getId(),
            TaskConstants.TASK_STATUS_FAILED,
            failReason,
            latestTask.getVersion()
        );

        if (updated > 0) {
            log.info("任务状态更新为失败（原因={}）: {}", failReason, task.getId());
            return;
        }

        log.warn("失败状态更新冲突，第{}/{}次重试", retry + 1, maxRetries);
        try { Thread.sleep(100); } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    throw new RuntimeException("任务失败状态更新失败（taskId=" + task.getId() + "）");
}
```

## 主循环设计

```java
@Async
public void startTranscribeTask() {
    while (!shutdown) {
        try {
            // 1. 查询待录制任务
            List<LiveSuccess> tasks = liveSuccessMapper.selectPendingTasks(1);

            if (tasks.isEmpty()) {
                Thread.sleep(60_000);  // 无任务，等待1分钟
                continue;
            }

            LiveSuccess task = tasks.get(0);

            // 2. 乐观锁领取
            int claimed = liveSuccessMapper.tryClaimTask(
                task.getId(), 1, getMachineId(), task.getVersion());

            if (claimed == 0) {
                // 被其他机器抢走，立即重新查询（不等待）
                continue;
            }

            // 3. 执行录制（含多画质降级）
            try {
                executeRecordWithMultiQuality(task);
            } catch (RuntimeException e) {
                // 状态更新本身失败（如乐观锁重试耗尽），需要告警但不能停止主循环
                log.error("录制任务异常（taskId={}）", task.getId(), e);
                // 这里可以发钉钉/企微告警
            }

        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            break;
        } catch (Exception e) {
            log.error("主循环异常", e);
            try { Thread.sleep(5000); } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                break;
            }
        }
    }
}
```

## 踩坑记录

### 坑1：更新失败静默返回，不抛异常

**正确原则**：任何关键状态更新（任务状态/支付状态/库存变更），乐观锁更新返回0时，必须通过重试+最终抛异常让上层感知，绝不能静默返回（只打日志当作成功）。

静默失败的危害：
- 任务状态停在"进行中"（僵尸任务）
- 支付状态未更新（用户已付款但订单未激活）
- 库存未扣减（超卖）

---

### 坑2：重试时复用旧 version

```java
// 错误：每次重试都用初始查询的旧version
for (int retry = 0; retry < 3; retry++) {
    int updated = mapper.update(task.getId(), task.getVersion());  // 永远是旧version
    if (updated > 0) return;
}
// 3次全部失败，因为version从未刷新

// 正确：每次重试都重新查询
for (int retry = 0; retry < 3; retry++) {
    LiveSuccess latest = mapper.selectById(task.getId());
    int updated = mapper.update(task.getId(), latest.getVersion());  // 最新version
    if (updated > 0) return;
}
```

---

### 坑3：MyBatis-Plus updateById 自动使用 @Version 但不检查返回值

```java
// 陷阱：updateById 内部会检查@Version，但调用者如果不检查返回值，
// 同样会静默忽略冲突
liveSuccessMapper.updateById(task);  // 如果version冲突，实际更新了0行，但不抛异常

// 正确：检查返回值
int result = liveSuccessMapper.updateById(task);
if (result == 0) {
    // 处理冲突...
}
```

## 复用价值

1. **乐观锁三段式**：领取时 `UPDATE WHERE version=N`，完成时 `重试+刷新version+失败抛异常`，这是分布式任务系统的标准处理模式，与语言/数据库无关（MySQL/PostgreSQL/SQLite均可套用）。

2. **machineId 追踪**：在任务表记录 `machineId`（hostname+pid），是分布式系统问题排查的基础设施——出现僵尸任务时可以立即知道是哪台机器/哪个进程最后操作了该任务。

3. **单条领取降低竞争**：每次只 `LIMIT 1`，而不是批量查询多条再逐一争抢。批量查询会导致所有机器同时抢同一批任务，大量失败重试；单条查询后失败直接查下一条，冲突概率低得多。
