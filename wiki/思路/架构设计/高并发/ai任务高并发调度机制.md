---
title: AI任务高并发调度机制
category: 架构设计
direction: 高并发
project: AI-Comic-Video
tags:
  - 线程池
  - 并发控制
  - 资源隔离
  - 任务调度
  - 锁机制
related:
  - Playwright五类专用浏览器池并发架构
  - ai账号池全生命周期管理
  - spring-boot多ai服务连接池架构
scenes:
  - 大规模AI任务并发执行
  - 共享资源竞争控制
  - 任务队列与线程池管理
pitfalls:
  - 账号session并发冲突
  - 线程池资源耗尽
  - 任务残留导致死锁
created: 2026-04-12
complexity: ⭐⭐⭐⭐⭐
capabilities:
  - 线程池配置与拒绝策略
  - 高并发场景下的并发控制与资源隔离
  - 多业务资源隔离与池化管理
---
# AI任务高并发调度机制

## 📖 业务背景

在AI漫画视频生成系统中，图片生成和视频生成任务量巨大（日均10万+次），且每个任务需要绑定一个即梦账号的session_id进行API调用。核心挑战是：**如何在高并发场景下确保同一个session_id不被多个任务同时使用**，同时最大化系统吞吐量。

**并发规模：** 峰值200+并发任务，100+账号池
**核心问题：** session_id是有状态的，同一时刻只能被一个任务使用
**设计目标：** 零冲突、高吞吐、可观测、优雅降级

## 🏗️ 专用线程池矩阵设计

### 线程池分离策略

```java
@Configuration
public class ThreadPoolConfig {
    
    /**
     * 设计原则：按业务场景隔离线程池
     * 
     * 为什么不用一个通用线程池？
     * 1. 任务特性差异大：图片生成30秒 vs 视频生成60分钟
     * 2. 资源竞争隔离：避免长任务阻塞短任务
     * 3. 故障隔离：单个线程池故障不影响其他业务
     * 4. 精细化监控：按业务维度观测队列积压
     */
    
    // ============ 图片生成专用 ============
    @Bean("imageGenerationExecutor")
    public ThreadPoolTaskExecutor imageGenerationExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(100);      // 核心线程数
        executor.setMaxPoolSize(100);       // 最大线程数（不扩容，避免账号不够用）
        executor.setQueueCapacity(3000);    // 队列容量（支撑突发流量）
        executor.setThreadNamePrefix("img-gen-");
        executor.setKeepAliveSeconds(60);
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        executor.initialize();
        return executor;
    }
    
    // ============ 视频生成专用 ============
    @Bean("videoGenerationExecutor")
    public ThreadPoolTaskExecutor videoGenerationExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(100);      // 视频任务耗时长，需要足够线程
        executor.setMaxPoolSize(100);
        executor.setQueueCapacity(3000);
        executor.setThreadNamePrefix("video-gen-");
        executor.setKeepAliveSeconds(60);
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        executor.initialize();
        return executor;
    }
    
    // ============ 视频下载专用 ============
    @Bean("videoDownloadExecutor")
    public ThreadPoolTaskExecutor videoDownloadExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(15);       // 下载任务IO密集，适度并发
        executor.setMaxPoolSize(30);
        executor.setQueueCapacity(500);
        executor.setThreadNamePrefix("video-dl-");
        executor.setKeepAliveSeconds(60);
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        executor.initialize();
        return executor;
    }
    
    // ============ 视频状态轮询专用 ============
    @Bean("videoStatusQueryExecutor")
    public ThreadPoolTaskExecutor videoStatusQueryExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(20);       // 轮询任务轻量，少量线程即可
        executor.setMaxPoolSize(40);
        executor.setQueueCapacity(1000);
        executor.setThreadNamePrefix("video-status-");
        executor.setKeepAliveSeconds(60);
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        executor.initialize();
        return executor;
    }
    
    // ============ 批量视频生成专用 ============
    @Bean("batchVideoGenerationExecutor")
    public ThreadPoolTaskExecutor batchVideoGenerationExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(50);
        executor.setMaxPoolSize(100);
        executor.setQueueCapacity(2000);
        executor.setThreadNamePrefix("batch-video-");
        executor.setKeepAliveSeconds(60);
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        executor.initialize();
        return executor;
    }
    
    // ============ 定时任务专用 ============
    @Bean("scheduledExecutorService")
    public ScheduledExecutorService scheduledExecutorService() {
        return Executors.newScheduledThreadPool(10, r -> {
            Thread t = new Thread(r, "scheduled-task-" + System.currentTimeMillis());
            t.setDaemon(true);
            return t;
        });
    }
    
    // ============ 动态推理专用 ============
    @Bean("dynamicInferenceExecutor")
    public ThreadPoolTaskExecutor dynamicInferenceExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(10);
        executor.setMaxPoolSize(20);
        executor.setQueueCapacity(500);
        executor.setThreadNamePrefix("dynamic-inf-");
        executor.setKeepAliveSeconds(60);
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        executor.initialize();
        return executor;
    }
}
```

### 线程池矩阵全景

| 线程池名称 | 核心/最大 | 队列容量 | 业务场景 | 任务耗时 |
|-----------|----------|---------|---------|---------|
| imageGenerationExecutor | 100/100 | 3000 | 图片生成 | 10-60秒 |
| videoGenerationExecutor | 100/100 | 3000 | 视频生成 | 5-60分钟 |
| videoDownloadExecutor | 15/30 | 500 | 视频下载 | 10-60秒 |
| videoStatusQueryExecutor | 20/40 | 1000 | 状态轮询 | 1-5秒 |
| batchVideoGenerationExecutor | 50/100 | 2000 | 批量视频 | 5-60分钟 |
| scheduledExecutorService | 10 | - | 定时任务 | 不定 |
| dynamicInferenceExecutor | 10/20 | 500 | 动态推理 | 5-30秒 |

### 拒绝策略选择

```java
/**
 * 为什么选择 CallerRunsPolicy？
 * 
 * 1. 不丢弃任务：AI生成任务不可丢失，用户已付费/等待
 * 2. 自动限流：当线程池满时，提交线程被阻塞，自然降低提交速度
 * 3. 反压机制：上游感知到下游压力，自动调节
 * 
 * 其他策略的问题：
 * - AbortPolicy：直接抛异常，需要额外处理
 * - DiscardPolicy：静默丢弃，任务丢失无感知
 * - DiscardOldestPolicy：丢弃旧任务，可能丢失重要任务
 */
executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
```

## 🔒 三层并发控制机制

### 问题场景

```
时刻T1: 任务A 选中账号X，准备调用API
时刻T2: 任务B 选中账号X（任务A还没更新DB状态）
时刻T3: 任务A、B 同时用账号X的session_id调用API
结果: API返回session冲突错误，两个任务都失败
```

### 解决方案：三层防护

```
┌─────────────────────────────────────────────────────────────────┐
│                      三层并发控制架构                             │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   第一层：JVM级同步锁（synchronized）                             │
│   ┌─────────────────────────────────────────────────────────┐   │
│   │  synchronized(accountSelectionLock) {                   │   │
│   │      // 账号选取 + 内存锁定 原子操作                       │   │
│   │  }                                                      │   │
│   └─────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│   第二层：内存锁定集合（ConcurrentHashMap）                        │
│   ┌─────────────────────────────────────────────────────────┐   │
│   │  lockedAccountIds.add(accountId)  // 选中后立即锁定       │   │
│   │  // 任务完成后: lockedAccountIds.remove(accountId)       │   │
│   └─────────────────────────────────────────────────────────┘   │
│                              ↓                                  │
│   第三层：数据库状态排除（SQL查询条件）                            │
│   ┌─────────────────────────────────────────────────────────┐   │
│   │  WHERE account_status = 0                               │   │
│   │    AND image_generation_status = 1                      │   │
│   │    AND id NOT IN (正在生成中的记录关联账号)                │   │
│   └─────────────────────────────────────────────────────────┘   │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### 代码实现

```java
@Service
public class JimengImageServiceImpl implements IJimengImageService {
    
    // 第二层：内存锁定集合
    private final Set<String> lockedAccountIds = ConcurrentHashMap.newKeySet();
    
    // 第一层：JVM同步锁对象
    private final Object accountSelectionLock = new Object();
    
    /**
     * 原子化账号选取与锁定
     * 
     * 关键点：选取和锁定必须是原子操作，否则会出现竞态条件
     */
    private JimengAccounts selectAndLockAccountForImage(String model) {
        synchronized (accountSelectionLock) {  // 第一层：同步锁
            // 构建排除集合：内存锁定 + 数据库正在生成中的账号
            Set<String> excludeIds = new HashSet<>(lockedAccountIds);  // 第二层
            excludeIds.addAll(getGeneratingAccountIds());              // 第三层
            
            // 选取账号（已排除不可用的）
            JimengAccounts account = selectAvailableAccountForImage(model, excludeIds);
            
            if (account != null) {
                // 立即加入内存锁定集合
                lockedAccountIds.add(account.getId());
                log.debug("[账号锁定] 账号已锁定: id={}, 当前锁定数={}",
                    account.getId(), lockedAccountIds.size());
            }
            
            return account;
        }
    }
    
    /**
     * 获取数据库中正在生成的记录关联的账号ID
     * 这是第三层防护的数据来源
     */
    private Set<String> getGeneratingAccountIds() {
        // 查询状态为"生成中"的记录
        List<JimengImageGenerationRecord> generatingRecords = recordService.lambdaQuery()
            .eq(JimengImageGenerationRecord::getStatus, 1)  // 生成中
            .select(JimengImageGenerationRecord::getAccountId)
            .list();
        
        return generatingRecords.stream()
            .map(JimengImageGenerationRecord::getAccountId)
            .filter(Objects::nonNull)
            .collect(Collectors.toSet());
    }
    
    /**
     * 任务完成后释放账号锁定
     * 
     * 重要：必须在finally块中调用，确保异常情况也能释放
     */
    private void releaseAccountLock(String accountId) {
        if (accountId != null) {
            boolean removed = lockedAccountIds.remove(accountId);
            log.debug("[账号释放] 账号锁定已释放: id={}, removed={}, 剩余锁定数={}",
                accountId, removed, lockedAccountIds.size());
        }
    }
}
```

### 任务执行流程

```java
/**
 * 图片生成任务执行（带三层并发控制）
 */
@Async("imageGenerationExecutor")
public void executeImageTask(Long recordId) {
    String accountId = null;
    
    try {
        // 1. 选取并锁定账号（原子操作）
        JimengAccounts account = selectAndLockAccountForImage(model);
        if (account == null) {
            throw new RuntimeException("无可用账号");
        }
        accountId = account.getId();
        
        // 2. 更新记录状态为"生成中"
        updateRecordStatus(recordId, 1, accountId);
        
        // 3. 调用AI API
        List<String> imageUrls = jimengApiClient.generateImages(
            buildBearerToken(account), requestBody);
        
        // 4. 更新记录为"成功"
        updateRecordSuccess(recordId, imageUrls);
        
    } catch (Exception e) {
        // 5. 更新记录为"失败"
        updateRecordFailed(recordId, e.getMessage());
        
    } finally {
        // 6. 必须释放账号锁定
        releaseAccountLock(accountId);
    }
}
```

## 🧹 残留任务自动清理

### 问题场景

```
1. 任务A获取账号X，加入lockedAccountIds
2. 任务A执行过程中服务重启/异常退出
3. lockedAccountIds被清空（内存丢失）
4. 但数据库中任务A的记录仍为"生成中"状态
5. 后续任务查询"正在生成中的账号"时仍会排除账号X
6. 账号X变成"幽灵锁定"状态，永远无法被选中
```

### 解决方案：超时自动清理

```java
/**
 * 清理超时的生成中记录
 * 
 * 触发时机：
 * 1. 服务启动时执行一次
 * 2. 每次选取账号前检查
 * 
 * 清理逻辑：
 * - 状态为"生成中"且更新时间超过10分钟的记录
 * - 重置为"待处理"状态，允许重新调度
 */
@PostConstruct
public void cleanupStaleGeneratingRecords() {
    LocalDateTime threshold = LocalDateTime.now().minusMinutes(10);
    
    int cleaned = recordService.lambdaUpdate()
        .eq(JimengImageGenerationRecord::getStatus, 1)           // 生成中
        .lt(JimengImageGenerationRecord::getUpdateTime, threshold) // 超时
        .set(JimengImageGenerationRecord::getStatus, 0)          // 重置为待处理
        .set(JimengImageGenerationRecord::getAccountId, null)    // 清空账号绑定
        .set(JimengImageGenerationRecord::getUpdateTime, LocalDateTime.now())
        .update();
    
    if (cleaned > 0) {
        log.warn("[残留清理] 已清理 {} 条超时的生成中记录", cleaned);
    }
}

/**
 * 选取账号时的额外检查
 */
private Set<String> getGeneratingAccountIds() {
    LocalDateTime threshold = LocalDateTime.now().minusMinutes(10);
    
    // 只查询10分钟内的"生成中"记录
    // 超过10分钟的认为是残留记录，不纳入排除范围
    List<JimengImageGenerationRecord> generatingRecords = recordService.lambdaQuery()
        .eq(JimengImageGenerationRecord::getStatus, 1)
        .gt(JimengImageGenerationRecord::getUpdateTime, threshold)  // 10分钟内
        .select(JimengImageGenerationRecord::getAccountId)
        .list();
    
    return generatingRecords.stream()
        .map(JimengImageGenerationRecord::getAccountId)
        .filter(Objects::nonNull)
        .collect(Collectors.toSet());
}
```

## 📊 并发监控与观测

### 线程池监控

```java
@Component
@Slf4j
public class ThreadPoolMonitor {
    
    @Autowired
    @Qualifier("imageGenerationExecutor")
    private ThreadPoolTaskExecutor imageExecutor;
    
    @Autowired
    @Qualifier("videoGenerationExecutor")
    private ThreadPoolTaskExecutor videoExecutor;
    
    /**
     * 定时打印线程池状态
     */
    @Scheduled(fixedRate = 60000)  // 每分钟
    public void logThreadPoolStatus() {
        logExecutorStatus("图片生成", imageExecutor);
        logExecutorStatus("视频生成", videoExecutor);
    }
    
    private void logExecutorStatus(String name, ThreadPoolTaskExecutor executor) {
        ThreadPoolExecutor pool = executor.getThreadPoolExecutor();
        
        log.info("[线程池监控] {} - 活跃线程:{}/{}, 队列积压:{}/{}, 已完成:{}",
            name,
            pool.getActiveCount(),
            pool.getPoolSize(),
            pool.getQueue().size(),
            pool.getQueue().remainingCapacity() + pool.getQueue().size(),
            pool.getCompletedTaskCount());
    }
}
```

### 账号锁定监控

```java
/**
 * 获取当前账号锁定状态（用于监控接口）
 */
public Map<String, Object> getAccountLockStatus() {
    return Map.of(
        "lockedCount", lockedAccountIds.size(),
        "lockedAccountIds", new ArrayList<>(lockedAccountIds),
        "generatingRecordCount", getGeneratingAccountIds().size()
    );
}
```

## 🎯 性能优化实践

### 锁粒度优化

```java
/**
 * 优化前：粗粒度锁
 * 问题：所有模型的账号选取都排队
 */
private final Object accountSelectionLock = new Object();

/**
 * 优化后：按模型分离锁
 * 好处：不同模型的任务可以并行选取账号
 */
private final Map<String, Object> modelLocks = new ConcurrentHashMap<>();

private Object getModelLock(String model) {
    return modelLocks.computeIfAbsent(model, k -> new Object());
}

private JimengAccounts selectAndLockAccountForImage(String model) {
    synchronized (getModelLock(model)) {
        // 只锁定同一模型的账号选取
        // ...
    }
}
```

### 批量任务优化

```java
/**
 * 批量任务预分配账号
 * 
 * 场景：一次性提交100个图片生成任务
 * 优化：一次性分配100个账号，避免100次锁竞争
 */
public List<JimengAccounts> batchSelectAndLockAccounts(String model, int count) {
    synchronized (accountSelectionLock) {
        Set<String> excludeIds = new HashSet<>(lockedAccountIds);
        excludeIds.addAll(getGeneratingAccountIds());
        
        // 批量查询可用账号
        List<JimengAccounts> accounts = selectAvailableAccounts(model, excludeIds, count);
        
        // 批量锁定
        accounts.forEach(acc -> lockedAccountIds.add(acc.getId()));
        
        log.info("[批量锁定] 已锁定 {} 个账号", accounts.size());
        return accounts;
    }
}
```

## 📈 业务效果

### 性能指标

| 指标 | 优化前 | 优化后 |
|------|--------|--------|
| 账号冲突率 | 5-10% | 0% |
| 峰值并发 | 50任务 | 200+任务 |
| 任务延迟P99 | 不可控 | <100ms（排队）|
| 残留任务恢复 | 手动处理 | 自动清理 |

### 系统稳定性

- **零冲突保障：** 三层防护确保session_id不会被并发使用
- **优雅降级：** CallerRunsPolicy在高峰期自动限流
- **快速恢复：** 超时任务自动清理，无需人工干预

## 🎯 最佳实践总结

### 线程池设计原则

1. **业务隔离：** 不同耗时特征的任务使用独立线程池
2. **容量规划：** 核心线程数 ≤ 账号池大小（避免线程空等）
3. **队列缓冲：** 队列容量支撑突发流量，避免任务丢失
4. **拒绝策略：** CallerRunsPolicy实现优雅降级

### 并发控制原则

1. **多层防护：** 单一防护不够，需要多层叠加
2. **原子操作：** 选取和锁定必须是原子的
3. **释放保障：** finally块确保锁释放
4. **超时兜底：** 残留任务自动清理机制

### 监控告警

1. **线程池监控：** 活跃线程、队列积压、完成数
2. **锁定状态：** 当前锁定账号数、锁定时长
3. **异常告警：** 账号无可用、任务超时等
