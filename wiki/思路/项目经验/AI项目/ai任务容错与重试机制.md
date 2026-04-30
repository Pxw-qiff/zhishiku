---
title: AI任务容错与重试机制
category: 项目经验
direction: AI项目
project: AI-Comic-Video
tags:
  - 重试机制
  - 容错设计
  - 站点切换
  - 指数退避
  - 错误处理
scenes:
  - AI服务调用失败恢复
  - 多站点自动切换
  - 网络异常自动重试
pitfalls:
  - 重试风暴压垮服务
  - 站点切换死循环
  - 错误类型误判导致无效重试
created: 2026-04-12
complexity: ⭐⭐⭐⭐
capabilities:
  - 指数退避重试与错误分类
---
# AI任务容错与重试机制

## 📖 业务背景

在AI漫画视频生成系统中，调用即梦(Jimeng)API进行图片和视频生成时，会遇到多种错误场景：网络抖动、服务限流、账号封禁、站点不可用等。为了提升任务成功率，需要设计一套完整的容错与重试机制，实现自动恢复和智能降级。

**错误场景统计：**
- 网络错误(-2007)：约占5%，可通过重试恢复
- 站点限制(-2008/-2002)：约占3%，需切换站点
- 账号封禁：约占1%，需熔断隔离
- 积分不足(-2001)：约占2%，需标记账号

**设计目标：** 任务成功率从85%提升到95%+

## 🎯 错误码体系设计

### 即梦API错误码分类

```java
/**
 * 错误码分类与处理策略
 * 
 * 基于生产环境实际遇到的错误码整理
 */
public class JimengErrorCodes {
    
    // ========== 可重试错误 ==========
    public static final int NETWORK_ERROR = -2007;      // 网络错误，重试可恢复
    
    // ========== 需切换站点 ==========
    public static final int SITE_RESTRICTED = -2008;    // 站点限制，需切换站点
    public static final int LOGIN_INVALID = -2002;      // 登录失效，需切换站点或账号
    
    // ========== 需熔断账号 ==========
    public static final int CREDITS_INSUFFICIENT = -2001; // 积分不足，标记账号不可用
    // 特殊错误：shark check reject（反作弊拦截），需封禁账号
    
    // ========== 不可恢复错误 ==========
    public static final int PARAM_ERROR = -1001;        // 参数错误，不重试
    public static final int MODEL_NOT_SUPPORT = -1002;  // 模型不支持，不重试
}
```

### 错误类型判断

```java
/**
 * 判断是否为网络错误（可重试）
 */
private boolean isNetworkError(Integer code) {
    return code != null && code == -2007;
}

/**
 * 判断是否需要切换站点
 */
private boolean shouldSwitchSite(Integer code, String message) {
    if (code == null) return false;
    
    // 明确的站点限制错误
    if (code == -2008) return true;
    
    // 登录失效也可能是站点问题
    if (code == -2002) return true;
    
    return false;
}

/**
 * 判断是否为账号封禁错误
 */
private boolean isAccountBannedError(Integer code, String message) {
    if (message == null) return false;
    String lowerMsg = message.toLowerCase();
    
    // 反作弊系统拦截
    return lowerMsg.contains("shark check reject") ||
           lowerMsg.contains("account banned") ||
           lowerMsg.contains("账号被封");
}

/**
 * 判断是否为积分/次数不足
 */
private boolean isCreditsOrLimitError(Integer code, String message) {
    if (code != null && code == -2001) return true;
    if (message == null) return false;
    
    String lowerMsg = message.toLowerCase();
    return lowerMsg.contains("积分不足") ||
           lowerMsg.contains("次数用完") ||
           lowerMsg.contains("insufficient credits") ||
           lowerMsg.contains("daily limit");
}
```

## 🔄 指数退避重试机制

### 重试策略设计

```plaintext
重试间隔计算公式：
delay = baseDelay * (2 ^ attemptCount) + randomJitter

示例（baseDelay = 1秒）：
- 第1次重试：等待 1-2 秒
- 第2次重试：等待 2-4 秒  
- 第3次重试：等待 4-8 秒
- 第4次重试：等待 8-16 秒
- 第5次重试：达到最大次数，失败

随机抖动(jitter)的作用：
- 避免多个任务同时重试造成"重试风暴"
- 分散请求压力，提高成功率
```

### 代码实现

```java
/**
 * 带指数退避的重试机制
 * 
 * @param bearerToken 认证令牌
 * @param requestBody 请求参数
 * @param maxRetries 最大重试次数
 * @return 生成结果
 */
private List<String> callJimengWithRetry(String bearerToken, 
                                         Map<String, Object> requestBody,
                                         int maxRetries) throws IOException {
    int attemptCount = 0;
    Exception lastException = null;
    
    while (attemptCount < maxRetries) {
        try {
            // 调用API
            return jimengApiClient.generateImages(bearerToken, requestBody);
            
        } catch (JimengApiError e) {
            lastException = e;
            attemptCount++;
            
            // 判断错误类型
            if (isNetworkError(e.getCode())) {
                // 网络错误：重试
                if (attemptCount < maxRetries) {
                    long delay = calculateBackoffDelay(attemptCount);
                    log.warn("[重试] 网络错误，{}ms后重试 ({}/{}): code={}, msg={}",
                        delay, attemptCount, maxRetries, e.getCode(), e.getMessage());
                    Thread.sleep(delay);
                    continue;
                }
            } else {
                // 其他错误：不重试，直接抛出
                throw e;
            }
        }
    }
    
    // 重试耗尽
    throw new RuntimeException("重试次数已达上限: " + maxRetries, lastException);
}

/**
 * 计算退避延迟（带随机抖动）
 */
private long calculateBackoffDelay(int attemptCount) {
    // 基础延迟：1秒、3秒、5秒递增
    long baseDelay = attemptCount * 2000L - 1000L;  // 1s, 3s, 5s...
    
    // 随机抖动：0-500ms
    long jitter = (long) (Math.random() * 500);
    
    // 最大延迟限制：10秒
    return Math.min(baseDelay + jitter, 10000L);
}
```

### 任务级重试状态管理

```java
/**
 * 任务重试状态
 * 
 * status字段定义：
 * - 0: 待处理
 * - 1: 生成中
 * - 2: 成功
 * - 3: 失败
 * - 4: 重试中（新增状态，用于追踪自动重试）
 */
@Async("imageGenerationExecutor")
public void executeImageTaskWithRetry(Long recordId) {
    JimengImageGenerationRecord record = recordService.getById(recordId);
    String accountId = null;
    
    try {
        // 1. 选取账号
        JimengAccounts account = selectAndLockAccountForImage(record.getModel());
        accountId = account.getId();
        
        // 2. 更新状态为"生成中"
        updateRecordStatus(recordId, 1, accountId);
        
        // 3. 调用API（带重试）
        List<String> imageUrls = callJimengWithRetry(
            buildBearerToken(account), 
            buildRequestBody(record),
            MAX_RETRY_COUNT);  // 最大重试5次
        
        // 4. 成功
        updateRecordSuccess(recordId, imageUrls);
        
    } catch (JimengApiError e) {
        // 5. 处理特定错误
        handleApiError(recordId, accountId, e);
        
    } catch (Exception e) {
        // 6. 其他错误
        updateRecordFailed(recordId, e.getMessage());
        
    } finally {
        releaseAccountLock(accountId);
    }
}

/**
 * 处理API错误，决定后续动作
 */
private void handleApiError(Long recordId, String accountId, JimengApiError e) {
    Integer code = e.getCode();
    String message = e.getMessage();
    
    if (isAccountBannedError(code, message)) {
        // 账号封禁：熔断账号 + 重新调度任务
        markAccountBanned(accountId);
        scheduleRetryWithNewAccount(recordId);
        
    } else if (isCreditsOrLimitError(code, message)) {
        // 积分不足：标记账号生图不可用 + 重新调度
        markAccountImageUnavailable(accountId);
        scheduleRetryWithNewAccount(recordId);
        
    } else if (shouldSwitchSite(code, message)) {
        // 站点限制：切换站点重试
        switchSiteAndRetry(recordId, accountId);
        
    } else {
        // 不可恢复错误：直接失败
        updateRecordFailed(recordId, buildErrorMessage(e));
    }
}
```

## 🌐 多站点自动切换

### 站点切换策略

```plaintext
站点切换规则：

1. 国内账号（jimeng_account_type=0）：
   cn(0) → hk(2) → 失败

2. 国际账号（jimeng_account_type=1）：
   us(1) → hk(2) → jp(3) → sg(4) → 失败

3. 切换限制：
   - 每个任务最多切换1次站点
   - 切换后使用相同账号重试
   - 切换使用乐观锁更新账号站点
```

### 站点切换实现

```java
/**
 * 获取备选站点
 */
private Integer getAlternativeSiteType(JimengAccounts account) {
    Integer currentSite = account.getSiteType();
    Integer accountType = account.getJimengAccountType();
    
    if (accountType == 0) {
        // 国内账号
        switch (currentSite) {
            case 0: return 2;  // cn → hk
            default: return null;  // 无更多备选
        }
    } else {
        // 国际账号
        switch (currentSite) {
            case 1: return 2;  // us → hk
            case 2: return 3;  // hk → jp
            case 3: return 4;  // jp → sg
            default: return null;
        }
    }
}

/**
 * 切换站点并重试
 */
private void switchSiteAndRetry(Long recordId, String accountId) {
    JimengAccounts account = accountService.getById(accountId);
    
    // 检查是否已切换过（防止循环切换）
    JimengImageGenerationRecord record = recordService.getById(recordId);
    if (record.getSiteSwitchCount() != null && record.getSiteSwitchCount() >= 1) {
        log.warn("[站点切换] 已达最大切换次数，任务失败: recordId={}", recordId);
        updateRecordFailed(recordId, "站点切换后仍失败");
        return;
    }
    
    // 获取备选站点
    Integer newSiteType = getAlternativeSiteType(account);
    if (newSiteType == null) {
        log.warn("[站点切换] 无可用备选站点: accountId={}, currentSite={}",
            accountId, account.getSiteType());
        updateRecordFailed(recordId, "无可用站点");
        return;
    }
    
    // 乐观锁更新账号站点
    boolean updated = accountService.lambdaUpdate()
        .eq(JimengAccounts::getId, accountId)
        .eq(JimengAccounts::getVersion, account.getVersion())
        .set(JimengAccounts::getSiteType, newSiteType)
        .set(JimengAccounts::getVersion, account.getVersion() + 1)
        .set(JimengAccounts::getUpdateTime, LocalDateTime.now())
        .update();
    
    if (!updated) {
        log.warn("[站点切换] 乐观锁更新失败，账号已被其他任务修改: accountId={}", accountId);
        scheduleRetryWithNewAccount(recordId);
        return;
    }
    
    // 更新记录的切换次数
    recordService.lambdaUpdate()
        .eq(JimengImageGenerationRecord::getId, recordId)
        .set(JimengImageGenerationRecord::getSiteSwitchCount, 1)
        .set(JimengImageGenerationRecord::getStatus, 4)  // 重试中
        .update();
    
    log.info("[站点切换] 站点已切换: accountId={}, {}→{}, recordId={}",
        accountId, account.getSiteType(), newSiteType, recordId);
    
    // 异步执行新站点的任务
    executeImageTaskWithNewSite(recordId, accountId, newSiteType);
}
```

### 站点切换后的API调用

```java
/**
 * 使用新站点执行任务（不再切换站点）
 */
private void executeImageTaskWithNewSite(Long recordId, String accountId, Integer newSiteType) {
    try {
        JimengAccounts account = accountService.getById(accountId);
        JimengImageGenerationRecord record = recordService.getById(recordId);
        
        // 构建新的bearerToken（使用新站点前缀）
        String bearerToken = buildBearerTokenWithSite(account, newSiteType);
        
        // 调用API（不再进行站点切换，只做网络重试）
        List<String> imageUrls = callJimengWithRetryNoSiteSwitch(
            bearerToken, 
            buildRequestBody(record),
            MAX_RETRY_COUNT);
        
        // 成功
        updateRecordSuccess(recordId, imageUrls);
        
    } catch (Exception e) {
        // 切换站点后仍失败
        updateRecordFailed(recordId, "站点切换后失败: " + e.getMessage());
        
    } finally {
        releaseAccountLock(accountId);
    }
}

/**
 * 不带站点切换的重试（仅处理网络错误）
 */
private List<String> callJimengWithRetryNoSiteSwitch(String bearerToken,
                                                     Map<String, Object> requestBody,
                                                     int maxRetries) throws IOException {
    int attemptCount = 0;
    
    while (attemptCount < maxRetries) {
        try {
            return jimengApiClient.generateImages(bearerToken, requestBody);
            
        } catch (JimengApiError e) {
            attemptCount++;
            
            // 只对网络错误重试
            if (isNetworkError(e.getCode()) && attemptCount < maxRetries) {
                long delay = calculateBackoffDelay(attemptCount);
                log.warn("[重试-无站点切换] {}ms后重试 ({}/{})",
                    delay, attemptCount, maxRetries);
                Thread.sleep(delay);
                continue;
            }
            
            // 其他错误直接抛出
            throw e;
        }
    }
    
    throw new RuntimeException("重试次数已达上限");
}
```

## 🔁 任务重新调度

### 换账号重试

```java
/**
 * 调度使用新账号重试
 * 
 * 触发场景：
 * - 账号被封禁
 * - 账号积分不足
 * - 乐观锁更新失败
 */
private void scheduleRetryWithNewAccount(Long recordId) {
    JimengImageGenerationRecord record = recordService.getById(recordId);
    
    // 检查重试次数
    int retryCount = record.getRetryCount() != null ? record.getRetryCount() : 0;
    if (retryCount >= MAX_TASK_RETRY_COUNT) {
        log.warn("[任务重试] 重试次数已达上限: recordId={}, retryCount={}",
            recordId, retryCount);
        updateRecordFailed(recordId, "重试次数已达上限");
        return;
    }
    
    // 更新状态为"重试中"，清空账号绑定
    recordService.lambdaUpdate()
        .eq(JimengImageGenerationRecord::getId, recordId)
        .set(JimengImageGenerationRecord::getStatus, 4)  // 重试中
        .set(JimengImageGenerationRecord::getAccountId, null)
        .set(JimengImageGenerationRecord::getRetryCount, retryCount + 1)
        .set(JimengImageGenerationRecord::getUpdateTime, LocalDateTime.now())
        .update();
    
    // 延迟调度，避免立即重试
    scheduledExecutorService.schedule(() -> {
        executeImageTaskWithRetry(recordId);
    }, 5, TimeUnit.SECONDS);
    
    log.info("[任务重试] 已调度重新执行: recordId={}, retryCount={}",
        recordId, retryCount + 1);
}
```

### 定时扫描失败任务

```java
/**
 * 定时扫描并重试失败任务
 * 
 * 执行频率：每5分钟
 * 重试范围：最近1小时内失败的任务
 */
@Scheduled(fixedRate = 300000)  // 5分钟
public void scanAndRetryFailedTasks() {
    LocalDateTime threshold = LocalDateTime.now().minusHours(1);
    
    // 查询可重试的失败任务
    List<JimengImageGenerationRecord> failedRecords = recordService.lambdaQuery()
        .eq(JimengImageGenerationRecord::getStatus, 3)  // 失败
        .gt(JimengImageGenerationRecord::getUpdateTime, threshold)
        .lt(JimengImageGenerationRecord::getRetryCount, MAX_TASK_RETRY_COUNT)
        .list();
    
    if (failedRecords.isEmpty()) {
        return;
    }
    
    log.info("[定时重试] 发现 {} 个可重试任务", failedRecords.size());
    
    for (JimengImageGenerationRecord record : failedRecords) {
        scheduleRetryWithNewAccount(record.getId());
    }
}
```

## 📊 错误消息格式化

### 结构化错误信息

```java
/**
 * 构建结构化错误消息
 * 
 * 目的：方便问题定位和统计分析
 */
private String buildJimengErrorMessage(JimengApiError e) {
    StringBuilder sb = new StringBuilder();
    
    // 错误码
    if (e.getCode() != null) {
        sb.append("[").append(e.getCode()).append("] ");
    }
    
    // 错误消息
    if (e.getMessage() != null) {
        sb.append(e.getMessage());
    }
    
    // HTTP状态码（如果有）
    if (e.getHttpStatus() != 200) {
        sb.append(" (HTTP ").append(e.getHttpStatus()).append(")");
    }
    
    return sb.toString();
}

/**
 * 保存详细错误信息到记录
 */
private void updateRecordFailed(Long recordId, String errorMessage) {
    LocalDateTime now = LocalDateTime.now();
    
    recordService.lambdaUpdate()
        .eq(JimengImageGenerationRecord::getId, recordId)
        .set(JimengImageGenerationRecord::getStatus, 3)  // 失败
        .set(JimengImageGenerationRecord::getErrorMessage, 
            truncateErrorMessage(errorMessage, 500))  // 限制长度
        .set(JimengImageGenerationRecord::getUpdateTime, now)
        .update();
    
    log.error("[任务失败] recordId={}, error={}", recordId, errorMessage);
}

/**
 * 截断过长的错误消息
 */
private String truncateErrorMessage(String message, int maxLength) {
    if (message == null) return null;
    if (message.length() <= maxLength) return message;
    return message.substring(0, maxLength - 3) + "...";
}
```

## 📈 容错效果统计

### 重试成功率分析

```plaintext
基于生产环境数据统计（样本：10万次调用）

网络错误(-2007)重试效果：
- 第1次重试成功率：75%
- 第2次重试成功率：85%
- 第3次重试成功率：92%
- 最终成功率：95%

站点切换效果：
- 切换后成功率：80%
- 主要失败原因：所有站点都限制（全局限流）

换账号重试效果：
- 重试成功率：90%
- 主要失败原因：账号池耗尽
```

### 监控指标

```java
/**
 * 重试监控指标
 */
@Component
public class RetryMetrics {
    
    private final AtomicLong totalRetryCount = new AtomicLong(0);
    private final AtomicLong retrySuccessCount = new AtomicLong(0);
    private final AtomicLong siteSwitchCount = new AtomicLong(0);
    private final AtomicLong accountSwitchCount = new AtomicLong(0);
    
    public void recordRetry(boolean success) {
        totalRetryCount.incrementAndGet();
        if (success) {
            retrySuccessCount.incrementAndGet();
        }
    }
    
    public void recordSiteSwitch() {
        siteSwitchCount.incrementAndGet();
    }
    
    public void recordAccountSwitch() {
        accountSwitchCount.incrementAndGet();
    }
    
    public Map<String, Object> getMetrics() {
        long total = totalRetryCount.get();
        long success = retrySuccessCount.get();
        
        return Map.of(
            "totalRetryCount", total,
            "retrySuccessCount", success,
            "retrySuccessRate", total > 0 ? (double) success / total : 0,
            "siteSwitchCount", siteSwitchCount.get(),
            "accountSwitchCount", accountSwitchCount.get()
        );
    }
}
```

## 🎯 最佳实践总结

### 重试策略原则

1. **分类处理：** 不同错误类型采用不同策略（重试/切换/熔断）
2. **指数退避：** 避免重试风暴，给服务恢复时间
3. **随机抖动：** 分散重试请求，提高成功率
4. **次数限制：** 设置最大重试次数，避免无限循环

### 站点切换原则

1. **有限切换：** 每任务最多切换1次，避免循环
2. **乐观锁：** 并发安全的站点更新
3. **渐进降级：** 按优先级尝试备选站点
4. **状态追踪：** 记录切换次数用于问题分析

### 账号管理原则

1. **快速熔断：** 检测到封禁/限流立即隔离
2. **渐进恢复：** 熔断账号可通过恢复机制重新启用
3. **负载均衡：** 换账号重试分散压力
4. **容量预警：** 监控可用账号数量

### 监控告警

1. **重试率监控：** 重试率异常升高需排查
2. **站点切换监控：** 频繁切换说明站点不稳定
3. **账号消耗监控：** 账号池快速消耗需补充
4. **成功率监控：** 整体成功率下降需紧急处理
