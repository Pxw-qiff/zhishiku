---
title: AI账号池全生命周期管理
category: 项目经验
direction: AI项目
project: AI-Comic-Video
tags:
  - 账号池管理
  - 资源调度
  - 熔断恢复
  - 并发控制
  - 状态机
scenes:
  - 多账号AI服务调用
  - 账号资源池化管理
  - 账号健康状态监控
pitfalls:
  - 账号session_id并发冲突
  - 账号状态不一致
  - 批量导入内存溢出
created: 2026-04-12
complexity: ⭐⭐⭐⭐
capabilities:
  - 高并发场景下的并发控制与资源隔离
---
# AI账号池全生命周期管理

## 📖 业务背景

在AI漫画视频生成系统中，使用即梦(Jimeng)作为图片和视频生成的核心AI服务。由于单账号存在并发限制和每日配额限制，需要管理多个账号形成资源池，实现账号的批量导入、状态管理、智能选取、熔断恢复等全生命周期管理。

**业务规模：** 支持100+账号池，日均10万+次AI调用
**核心挑战：** 账号并发冲突、状态一致性、配额管理、故障自动恢复
**设计目标：** 账号资源最大化利用、故障自动隔离、运维零干预

## 🏗️ 账号数据模型设计

### 核心实体结构

```java
@Data
@TableName("jimeng_accounts")
public class JimengAccounts {
    @TableId(type = IdType.ASSIGN_UUID)
    private String id;
    
    // === 账号基础信息 ===
    private String jimengAccount;      // 账号展示名
    private String jimengPassword;     // 密码（导入时保存）
    private String sessionId;          // 登录态ID（核心认证凭据）
    
    // === 账号分类 ===
    private Integer jimengAccountType; // 0-国内账号，1-国外账号
    private Integer siteType;          // 站点：0-cn，1-us，2-hk，3-jp，4-sg
    private Integer accountCategory;   // 0-未知，1-积分账号，2-次数账号
    
    // === 状态管理 ===
    private Integer accountStatus;           // 0-active，1-inactive，2-banned
    private Integer imageGenerationStatus;   // 生图状态：0-不可用，1-可用，2-速率限制
    private Integer videoGenerationStatus;   // 生视频状态：0-不可用，1-可用，2-速率限制
    
    // === 配额与计数 ===
    private Integer imageCount;              // 当日图片生成次数
    private Integer videoCount;              // 当日视频生成次数
    private Integer totalCredit;             // 账号积分余额（-1未查询，0无积分，>0有积分）
    private LocalDateTime quotaResetTime;    // 额度重置时间（次日00:30）
    private LocalDate lastClaimDate;         // 最后领取积分日期
    
    // === 失效时间追踪 ===
    private LocalDateTime imageUnavailableTime;  // 生图失效时间
    private LocalDateTime videoUnavailableTime;  // 生视频失效时间
    
    // === 并发控制 ===
    private Integer version;  // 乐观锁版本号
}
```

### 状态流转设计

```
                    ┌──────────────────────────────────────────┐
                    │              账号状态机                    │
                    └──────────────────────────────────────────┘
                    
    ┌─────────┐     导入成功      ┌─────────┐     封禁检测      ┌─────────┐
    │ 未导入   │ ───────────────→ │ active  │ ───────────────→ │ banned  │
    └─────────┘                   └────┬────┘                   └─────────┘
                                       │                              │
                                       │ 登录失效/积分不足             │ 手动恢复
                                       ▼                              │
                                  ┌─────────┐                         │
                                  │inactive │ ←───────────────────────┘
                                  └─────────┘
                                       │
                                       │ 批量恢复/重新登录
                                       ▼
                                  ┌─────────┐
                                  │ active  │
                                  └─────────┘

    生图/生视频状态独立管理：
    ┌─────────┐  限流错误   ┌─────────┐  恢复时间到   ┌─────────┐
    │  可用(1) │ ─────────→ │限制(2)  │ ───────────→ │  可用(1) │
    └─────────┘             └─────────┘              └─────────┘
         │                                                │
         │ 积分不足/-2001                                  │
         ▼                                                │
    ┌─────────┐              批量恢复                      │
    │不可用(0) │ ←─────────────────────────────────────────┘
    └─────────┘
```

## 🔄 批量导入机制

### 导入流程设计

```java
@Transactional(rollbackFor = Exception.class)
public Map<String, Object> batchImportAccounts(String rawText, String operator) {
    // 1. 解析原始文本（支持多种格式）
    List<ParsedAccount> parsedAccounts = parseImportText(rawText);
    
    // 2. 唯一性校验（session_id去重）
    Set<String> existingSessionIds = getExistingSessionIds();
    List<ParsedAccount> newAccounts = parsedAccounts.stream()
        .filter(acc -> !existingSessionIds.contains(acc.getSessionId()))
        .collect(Collectors.toList());
    
    // 3. 分批保存（防止内存溢出）
    int batchSize = 100;
    int totalSaved = 0;
    for (int i = 0; i < newAccounts.size(); i += batchSize) {
        List<ParsedAccount> batch = newAccounts.subList(i, 
            Math.min(i + batchSize, newAccounts.size()));
        List<JimengAccounts> entities = convertToEntities(batch, operator);
        saveBatch(entities);
        totalSaved += batch.size();
        log.info("[批量导入] 已保存 {}/{} 条", totalSaved, newAccounts.size());
    }
    
    return Map.of(
        "total", parsedAccounts.size(),
        "newCount", totalSaved,
        "duplicateCount", parsedAccounts.size() - totalSaved
    );
}
```

### 多格式文本解析

```java
/**
 * 支持的导入格式：
 * 1. 纯session_id（每行一个）
 * 2. 账号----密码----session_id
 * 3. 账号\t密码\tsession_id（Tab分隔）
 */
private List<ParsedAccount> parseImportText(String rawText) {
    List<ParsedAccount> result = new ArrayList<>();
    String[] lines = rawText.split("\n");
    
    for (String line : lines) {
        String trimmed = line.trim();
        if (trimmed.isEmpty()) continue;
        
        ParsedAccount account = new ParsedAccount();
        
        if (trimmed.contains("----")) {
            // 格式：账号----密码----session_id
            String[] parts = trimmed.split("----");
            if (parts.length >= 3) {
                account.setAccount(parts[0].trim());
                account.setPassword(parts[1].trim());
                account.setSessionId(parts[2].trim());
            }
        } else if (trimmed.contains("\t")) {
            // 格式：Tab分隔
            String[] parts = trimmed.split("\t");
            if (parts.length >= 3) {
                account.setAccount(parts[0].trim());
                account.setPassword(parts[1].trim());
                account.setSessionId(parts[2].trim());
            }
        } else {
            // 格式：纯session_id
            account.setSessionId(trimmed);
        }
        
        if (account.getSessionId() != null && !account.getSessionId().isEmpty()) {
            result.add(account);
        }
    }
    
    return result;
}
```

### 实体转换与初始化

```java
private JimengAccounts convertToEntity(ParsedAccount parsed, String operator) {
    JimengAccounts entity = new JimengAccounts();
    
    // 基础信息
    entity.setJimengAccount(parsed.getAccount());
    entity.setJimengPassword(parsed.getPassword());
    entity.setSessionId(parsed.getSessionId());
    
    // 默认状态：活跃、可用
    entity.setAccountStatus(0);           // active
    entity.setImageGenerationStatus(1);   // 可用
    entity.setVideoGenerationStatus(1);   // 可用
    
    // 默认分类
    entity.setJimengAccountType(0);       // 国内账号
    entity.setSiteType(0);                // cn站点
    entity.setAccountCategory(0);         // 未知类型
    
    // 计数初始化
    entity.setImageCount(0);
    entity.setVideoCount(0);
    entity.setTotalCredit(-1);            // -1表示未查询
    
    // 额度重置时间：次日00:30
    entity.setQuotaResetTime(LocalDateTime.now()
        .plusDays(1)
        .withHour(0).withMinute(30).withSecond(0));
    
    // 审计字段
    entity.setCreateTime(LocalDateTime.now());
    entity.setCreateBy(operator);
    entity.setIsDeleted(0);
    entity.setVersion(0);
    
    return entity;
}
```

## 🔒 账号状态熔断机制

> **错误码分类体系（封禁识别、登录失效、积分不足等）的完整实现** → 参见 [[ai任务容错与重试机制]]
>
> 核心错误码对照：`shark check reject` → 账号封禁，`-2002` → 登录失效，`-2001` → 积分不足

### 状态标记与熔断

```java
/**
 * 标记账号为封禁状态
 * 触发条件：检测到shark check reject等封禁错误
 */
public void markAccountBanned(String accountId) {
    JimengAccounts account = getById(accountId);
    if (account == null) return;
    
    account.setAccountStatus(2);  // banned
    account.setImageGenerationStatus(0);  // 生图不可用
    account.setVideoGenerationStatus(0);  // 生视频不可用
    account.setUpdateTime(LocalDateTime.now());
    
    updateById(account);
    log.warn("[账号熔断] 账号已标记为封禁: id={}, session前缀={}",
        accountId, account.getSessionId().substring(0, 10));
}

/**
 * 标记账号为停用状态
 * 触发条件：登录失效(-2002)
 */
public void markAccountInactive(String accountId) {
    JimengAccounts account = getById(accountId);
    if (account == null) return;
    
    account.setAccountStatus(1);  // inactive
    account.setUpdateTime(LocalDateTime.now());
    
    updateById(account);
    log.warn("[账号熔断] 账号已标记为停用: id={}", accountId);
}

/**
 * 标记生图功能不可用
 * 触发条件：积分不足(-2001)或明确的限额错误
 */
public void markAccountImageUnavailable(String accountId) {
    JimengAccounts account = getById(accountId);
    if (account == null) return;
    
    account.setImageGenerationStatus(0);  // 不可用
    account.setImageUnavailableTime(LocalDateTime.now());
    account.setUpdateTime(LocalDateTime.now());
    
    updateById(account);
    log.warn("[账号熔断] 账号生图已标记为不可用: id={}", accountId);
}
```

### 批量恢复机制

```java
/**
 * 批量恢复账号状态
 * 使用场景：运维手动恢复、定时任务自动恢复
 */
@Transactional(rollbackFor = Exception.class)
public int batchRecoverAccounts(List<String> accountIds, String operator) {
    if (accountIds == null || accountIds.isEmpty()) {
        return 0;
    }
    
    int recovered = 0;
    for (String accountId : accountIds) {
        JimengAccounts account = getById(accountId);
        if (account == null) continue;
        
        // 恢复账号状态
        account.setAccountStatus(0);           // active
        account.setImageGenerationStatus(1);   // 生图可用
        account.setVideoGenerationStatus(1);   // 生视频可用
        account.setImageUnavailableTime(null);
        account.setVideoUnavailableTime(null);
        account.setUpdateTime(LocalDateTime.now());
        account.setUpdateBy(operator);
        
        updateById(account);
        recovered++;
    }
    
    log.info("[账号恢复] 已恢复 {} 个账号", recovered);
    return recovered;
}
```

## 📊 积分自动查询与分类

### 每日积分查询

```java
/**
 * 查询并更新账号积分
 * 控制逻辑：每日最多查询一次（通过lastClaimDate控制）
 */
public void checkAndUpdateAccountPoints(String accountId) {
    JimengAccounts account = getById(accountId);
    if (account == null) return;
    
    LocalDate today = LocalDate.now();
    
    // 今日已查询则跳过
    if (account.getLastClaimDate() != null && 
        !account.getLastClaimDate().isBefore(today)) {
        log.debug("[积分查询] 今日已查询，跳过: accountId={}", accountId);
        return;
    }
    
    try {
        // 调用即梦API查询积分
        String bearerToken = buildBearerToken(account);
        int credits = jimengApiClient.queryCredits(bearerToken);
        
        // 更新积分和分类
        account.setTotalCredit(credits);
        account.setLastClaimDate(today);
        
        // 自动分类：有积分→积分账号(1)，无积分→次数账号(2)
        if (credits > 0) {
            account.setAccountCategory(1);  // 积分账号
        } else {
            account.setAccountCategory(2);  // 次数账号
        }
        
        account.setUpdateTime(LocalDateTime.now());
        updateById(account);
        
        log.info("[积分查询] 账号积分已更新: accountId={}, credits={}, category={}",
            accountId, credits, account.getAccountCategory());
            
    } catch (Exception e) {
        log.warn("[积分查询] 查询失败: accountId={}, error={}", 
            accountId, e.getMessage());
    }
}
```

### 账号分类策略

```java
/**
 * 账号分类说明：
 * - accountCategory=0：未知（新导入账号）
 * - accountCategory=1：积分账号（totalCredit>0，通过消耗积分生成）
 * - accountCategory=2：次数账号（totalCredit=0，通过每日免费次数生成）
 * 
 * 业务价值：
 * - 积分账号优先用于批量任务（配额更充足）
 * - 次数账号用于日常零散任务（避免浪费免费额度）
 */
public List<JimengAccounts> selectAccountsByCategory(Integer category, int limit) {
    return lambdaQuery()
        .eq(JimengAccounts::getAccountStatus, 0)        // active
        .eq(JimengAccounts::getAccountCategory, category)
        .eq(JimengAccounts::getIsDeleted, 0)
        .orderByDesc(JimengAccounts::getTotalCredit)    // 积分多的优先
        .last("LIMIT " + limit)
        .list();
}
```

## 🎯 智能账号选取

### 账号选取核心逻辑

```java
/**
 * 选取可用账号（生图场景）
 * 
 * 筛选条件：
 * 1. 账号状态为active
 * 2. 生图状态为可用
 * 3. 支持指定模型的站点
 * 4. 不在内存锁定集合中
 * 5. 不是当前正在生成的账号
 */
public JimengAccounts selectAvailableAccountForImage(String model, 
                                                     Set<String> excludeAccountIds) {
    // 1. 根据模型查找支持的站点类型
    List<Integer> supportedSiteTypes = findSiteTypesByModel(model);
    
    // 2. 构建查询条件
    LambdaQueryWrapper<JimengAccounts> wrapper = new LambdaQueryWrapper<>();
    wrapper.eq(JimengAccounts::getAccountStatus, 0)           // active
           .eq(JimengAccounts::getImageGenerationStatus, 1)   // 生图可用
           .eq(JimengAccounts::getIsDeleted, 0)
           .in(JimengAccounts::getSiteType, supportedSiteTypes);
    
    // 3. 排除已锁定和当前使用中的账号
    if (excludeAccountIds != null && !excludeAccountIds.isEmpty()) {
        wrapper.notIn(JimengAccounts::getId, excludeAccountIds);
    }
    
    // 4. 优先级排序：积分多的优先、使用次数少的优先
    wrapper.orderByDesc(JimengAccounts::getTotalCredit)
           .orderByAsc(JimengAccounts::getImageCount);
    
    // 5. 取第一个
    wrapper.last("LIMIT 1");
    
    return getOne(wrapper);
}
```

### 模型-站点映射

```java
/**
 * 模型到站点的映射关系
 * 
 * 业务规则：
 * - jimeng-3.1：仅支持国内站(cn)
 * - veo3：仅支持亚洲站(hk/jp/sg)
 * - 其他模型：支持所有站点
 */
public List<Integer> findSiteTypesByModel(String model) {
    if (model == null) {
        return Arrays.asList(0, 1, 2, 3, 4);  // 全部站点
    }
    
    switch (model.toLowerCase()) {
        case "jimeng-3.1":
            return Collections.singletonList(0);  // 仅cn
        case "veo3":
            return Arrays.asList(2, 3, 4);        // hk, jp, sg
        default:
            return Arrays.asList(0, 1, 2, 3, 4);  // 全部
    }
}

/**
 * 站点类型编码说明
 */
public String getSitePrefix(Integer siteType) {
    switch (siteType) {
        case 0: return "cn";
        case 1: return "us";
        case 2: return "hk";
        case 3: return "jp";
        case 4: return "sg";
        default: return "cn";
    }
}
```

## 📈 业务价值与效果

### 运维效率提升

| 指标 | 优化前 | 优化后 |
|------|--------|--------|
| 账号导入效率 | 手动逐个添加 | 批量导入100+账号/分钟 |
| 故障账号发现 | 人工巡检 | 自动熔断+告警 |
| 账号恢复操作 | 逐个修改状态 | 批量一键恢复 |
| 积分监控 | 无 | 每日自动查询分类 |

### 系统稳定性

- **故障隔离：** 单账号故障不影响整体服务
- **自动恢复：** 临时限流账号自动恢复可用
- **资源最大化：** 基于积分/次数的智能调度

## 🎯 最佳实践总结

### 账号池管理原则

1. **唯一性约束：** session_id全局唯一，导入时严格去重
2. **状态分离：** 账号状态与功能状态独立管理（封禁≠生图不可用）
3. **分批处理：** 批量操作必须分批，避免内存溢出和长事务
4. **审计追踪：** 所有状态变更记录操作人和时间

### 熔断策略

1. **快速失败：** 检测到封禁错误立即熔断，避免无效重试
2. **渐进恢复：** 限流账号设置冷却时间后自动恢复
3. **人工兜底：** 批量恢复接口支持运维手动干预

### 选取优化

1. **模型适配：** 根据模型要求筛选支持的站点
2. **负载均衡：** 优先选择使用次数少的账号
3. **容量优先：** 积分充足的账号优先用于批量任务
