---
title: Redis分级重试队列与Lua原子去重
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - Redis
  - 生产者消费者
  - Lua脚本
  - 任务队列
  - 分级重试
  - 原子操作
related:
  - Redis Streams分布式任务队列设计与实现
scenes:
  - 不同失败原因的任务需要不同的重试频率和等待时间
  - 多个消费者线程并发消费同一Redis队列需要防止重复入队
  - 任务量波动大时生产者需要动态控制每次查询量
pitfalls:
  - SISMEMBER和SADD非原子操作导致并发竞争下重复入队
  - 去重Set不设expire无限增长最终撑爆Redis内存
  - 生产者先于消费者启动导致任务入队后无人消费
  - 队列积压时生产者继续查询造成雪崩效应
created: 2026-04-12
complexity: ⭐⭐⭐⭐
capabilities:
  - Redis数据结构与缓存策略
  - Redis Lua脚本原子操作
---

# Redis分级重试队列与Lua原子去重

## 业务背景

直播间审核失败后，不同的失败原因对应不同的重试价值：
- `retry_type=1`（主播暂时遮挡/画面模糊）：5分钟后快速重试，很快可能恢复
- `retry_type=2`（连线状态不稳定/无法判断）：10分钟后慢速重试
- `retry_type=3`（内容类型错误/布局错误）：永不重试

如果用简单的定时任务重新扫描数据库，存在两个问题：
1. **重复消费**：多个线程同时扫描到同一条记录，各自处理一次
2. **无差异化**：所有失败类型等相同时间，浪费资源或错过最佳重试窗口

因此设计了基于 Redis List（队列）+ Set（去重）的生产者-消费者重试系统，每种重试类型有独立的队列和独立的线程池。

## Redis 数据结构设计

```
队列（List，RPUSH入队，LPOP出队）:
  live:retry:success:fast     → live_success表的快速重试任务（task_status=2，5分钟内）
  live:retry:failed:fast      → live_failed表的快速重试任务（retry_type=1）
  live:retry:failed:slow      → live_failed表的慢速重试任务（retry_type=2）

去重Set（防止同一任务重复入队）:
  live:retry:success:fast:set → 已入队的success任务ID集合
  live:retry:failed:fast:set  → 已入队的failed快速任务ID集合
  live:retry:failed:slow:set  → 已入队的failed慢速任务ID集合

TTL: 所有Set过期时间30分钟（防无限增长）
```

## Lua原子脚本（防并发重复入队）

**为什么不能用Java两步操作**：`SISMEMBER`（检查是否已存在）和 `SADD`（加入Set）如果分两步执行，两个线程可能同时通过 `SISMEMBER` 判断"不存在"，然后各自执行 `SADD + RPUSH`，导致同一任务入队两次。

**解决方案**：将三步操作封装为 Lua 脚本，在 Redis 单线程中原子执行：

```lua
-- 参数：KEYS[1]=Set key, KEYS[2]=List key, ARGV[1]=任务ID, ARGV[2]=Set过期秒数
local setKey = KEYS[1]
local listKey = KEYS[2]
local taskId = ARGV[1]
local expireSeconds = tonumber(ARGV[2])

-- 步骤1：检查是否已存在（SISMEMBER）
local exists = redis.call('SISMEMBER', setKey, taskId)
if exists == 1 then
    return 0  -- 已存在，跳过
end

-- 步骤2：加入去重Set（SADD）
redis.call('SADD', setKey, taskId)

-- 步骤3：设置/刷新Set过期时间（防无限增长）
redis.call('EXPIRE', setKey, expireSeconds)

-- 步骤4：入队（RPUSH）
redis.call('RPUSH', listKey, taskId)

return 1  -- 成功入队
```

Java调用方式：

```java
private static final String ENQUEUE_SCRIPT =
    "local exists = redis.call('SISMEMBER', KEYS[1], ARGV[1])\n" +
    "if exists == 1 then return 0 end\n" +
    "redis.call('SADD', KEYS[1], ARGV[1])\n" +
    "redis.call('EXPIRE', KEYS[1], ARGV[2])\n" +
    "redis.call('RPUSH', KEYS[2], ARGV[1])\n" +
    "return 1";

public boolean enqueueIfAbsent(String setKey, String listKey, String taskId) {
    Long result = stringRedisTemplate.execute(
        new DefaultRedisScript<>(ENQUEUE_SCRIPT, Long.class),
        List.of(setKey, listKey),          // KEYS
        taskId, String.valueOf(1800)        // ARGV: taskId, 30分钟过期
    );
    return Long.valueOf(1L).equals(result);
}
```

## 生产者：定时查询 + 动态控制查询量

```java
@Scheduled(fixedDelay = 5 * 60 * 1000)  // 每5分钟执行一次
public void produceSuccessRetryTasks() {
    // 1. 检查消费者是否已启动（防止生产者先于消费者启动）
    if (!consumerStarted) {
        log.warn("消费者未启动，跳过生产");
        return;
    }

    // 2. 查询当前队列大小（节流控制）
    Long currentSize = stringRedisTemplate.opsForList()
        .size(SUCCESS_FAST_RETRY_QUEUE_KEY);
    if (currentSize == null) currentSize = 0L;

    // 3. 积压过多时跳过（防雪崩）
    if (currentSize > 200) {
        log.warn("重试队列积压过多（{}），跳过本次生产", currentSize);
        return;
    }

    // 4. 动态查询量：队列越空，查的越多（最多100条）
    int queryLimit = (int) Math.min(100, 300 - currentSize);

    // 5. 查询数据库中符合重试条件的任务
    List<LiveSuccess> tasks = liveSuccessMapper.selectRetryTasks(
        TaskConstants.TASK_STATUS_FAILED,  // task_status=2（失败）
        queryLimit
    );

    if (tasks.isEmpty()) return;

    // 6. 逐条尝试入队（Lua脚本原子去重）
    int enqueueCount = 0;
    for (LiveSuccess task : tasks) {
        boolean enqueued = enqueueIfAbsent(
            SUCCESS_FAST_RETRY_SET_KEY,
            SUCCESS_FAST_RETRY_QUEUE_KEY,
            String.valueOf(task.getId())
        );
        if (enqueued) enqueueCount++;
    }

    log.info("生产者：查询{}条任务，成功入队{}条（已去重）", tasks.size(), enqueueCount);
}
```

## 消费者：持续循环消费

```java
@PostConstruct
public void startConsumers() {
    // 启动快速重试消费者
    for (int i = 0; i < systemConfig.getRetryFastConcurrency(); i++) {
        retryFastThreadPool.submit(() -> consumeRetryQueue(
            SUCCESS_FAST_RETRY_QUEUE_KEY, "success-fast"
        ));
    }

    // 启动慢速重试消费者
    for (int i = 0; i < systemConfig.getRetrySlowConcurrency(); i++) {
        retrySlowThreadPool.submit(() -> consumeRetryQueue(
            FAILED_SLOW_RETRY_QUEUE_KEY, "failed-slow"
        ));
    }

    consumerStarted = true;  // 标记消费者已启动
    log.info("重试消费者启动完成");
}

private void consumeRetryQueue(String queueKey, String queueName) {
    log.info("消费者[{}]启动", queueName);
    while (!shutdown) {
        try {
            // BLPOP阻塞弹出（超时2秒，防止线程永久阻塞）
            List<String> result = stringRedisTemplate.opsForList()
                .leftPop(queueKey, 2, TimeUnit.SECONDS);  // 阻塞等待2秒

            if (result == null || result.isEmpty()) {
                continue;  // 超时无任务，继续等待
            }

            String taskId = result.get(0);
            processRetryTask(Long.parseLong(taskId), queueName);

        } catch (Exception e) {
            log.error("消费者[{}]异常", queueName, e);
            try { Thread.sleep(1000); } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                break;
            }
        }
    }
    log.info("消费者[{}]退出", queueName);
}
```

## 三条队列的差异化策略

| 队列 | 数据来源 | 重试间隔 | 消费线程数 | 最大重试次数 |
|------|---------|---------|-----------|------------|
| success:fast | live_success（task_status=2） | 5分钟 | 3 | 5次 |
| failed:fast | live_failed（retry_type=1） | 5分钟 | 2 | 3次 |
| failed:slow | live_failed（retry_type=2） | 10分钟 | 1 | 2次 |

超过最大重试次数后：
- success表：`task_status` 更新为不可重试（如状态6）
- failed表：`retry_type` 更新为3（永久拒绝）

## 踩坑记录

### 坑1：SISMEMBER + SADD + RPUSH 非原子导致并发重复入队

**场景**：两个生产者线程同时扫描到同一批任务（如定时任务在多台机器同时触发），各自通过 `SISMEMBER` 判断某 taskId 不在 Set 中，然后都执行 `SADD` + `RPUSH`，该任务被入队两次，消费者处理两次。

**修复**：用上述 Lua 脚本将三步合并为原子操作，Redis 保证 Lua 脚本执行期间不会被其他命令插入。

---

### 坑2：去重 Set 不设 expire 导致内存持续增长

**现象**：系统运行7天后 Redis 内存占用从 200MB 增长到 1.5GB，排查发现 `live:retry:*:set` 类型的 Key 无过期时间，历史所有处理过的任务ID全部留在其中。

**修复**：每次 Lua 脚本执行 `SADD` 后都执行 `EXPIRE`（30分钟），同时使用 `EXPIRE` 而非 `EXPIREAT` 以避免不同机器时钟不同步的问题。

---

### 坑3：生产者先于消费者启动，任务入队后无人消费

**现象**：Spring Boot 启动时 `@Scheduled` 比 `@PostConstruct` 先触发（极少数情况），导致任务入队时消费者线程池尚未创建，任务在队列中等待，但消费者线程没有在 running 状态，只有下次定时任务再次触发时（5分钟后）才有消费者处理。

**修复**：生产者方法增加 `if (!consumerStarted) return` 前置检查。`consumerStarted` 在 `@PostConstruct` 的消费者启动完成后设为 `true`。

## 复用价值

1. **Redis List + Set 组合去重入队模式**：List 做先进先出队列，Set 做幂等去重，这是 Redis 实现幂等任务队列的标准组合。去重 Set 必须设 TTL 兜底，防止内存无限增长。

2. **Lua 脚本原子化多步 Redis 操作**：任何"先查再改"的 Redis 操作（Check-Then-Act）在并发场景下都有竞态条件，必须用 Lua 脚本原子化。Lua 在 Redis 中执行时保证原子性（单线程，执行期间不会切换到其他命令）。

3. **动态生产速率控制**：生产者每次生产前先检查队列当前大小，根据积压量动态调整本次查询量（`min(100, capacity - currentSize)`），防止队列积压时生产者仍大量入队造成的"雪崩"效应。
