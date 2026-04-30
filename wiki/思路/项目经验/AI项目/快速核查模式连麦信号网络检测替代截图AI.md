---
title: 快速核查模式：连麦信号网络检测替代截图AI
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - 快速核查
  - Playwright
  - 连麦检测
  - 性能优化
  - 网络监听
  - 任务分级
  - FastCheckService
scenes:
  - 高吞吐量场景下AI审核配额有限需要前置粗筛
  - 需要在不调用AI的情况下快速过滤明显不符合的直播间
  - 多阶段流水线设计（快速网络过滤→AI精确审核）
pitfalls:
  - 连麦请求比页面视频流先出现导致等视频流时漏掉连麦信号
  - 无连麦信号不等于不合格（需兜底超时判断）
  - task_status=5的任务必须有下游AI核查任务消费否则堆积
  - 不保存失败表导致重复拉取同一直播间
created: 2026-04-12
complexity: ⭐⭐⭐
related:
  - Playwright网络监听捕获直播流URL与画质分级
  - Playwright的Cookies获取与实例池化方案
capabilities:
  - Playwright浏览器自动化与反检测
  - 性能瓶颈分析与优化
---

# 快速核查模式：连麦信号网络检测替代截图AI

## 业务背景

标准核查流程（`CheckService`）对每个直播间需要：截图 → 等待文件写入完成 → 上传 Gemini AI → 等待 AI 响应（5-15秒）。AI 配额有限（免费层每分钟60个请求），当搜索到大量直播间时，标准核查成为吞吐瓶颈。

快速核查模式（`FastCheckService`）的核心思路：**不截图、不调用AI**，只通过监听浏览器网络请求中是否出现"连麦特征URL"来快速判断连麦状态：

- 检测到连麦信号 → 保存为 `task_status=5`（待AI精确核查）
- 15秒内未检测到 → 直接丢弃（认为当前无连麦，不需要录制）

速度对比：标准核查 10-20 秒/个，快速核查 2-15 秒/个（检测到连麦立即返回）。

## 核查结果处理策略对比

| 场景 | 标准核查（CheckService） | 快速核查（FastCheckService） |
|------|------------------------|---------------------------|
| 合格 | 插入 live_success（task_status=0，直接录制） | 插入 live_success（task_status=5，待AI核查） |
| 不合格 | 插入 live_failed（按retry_type） | 直接丢弃，不入库 |
| 不确定 | AI返回retry_type=2（慢速重试） | 超时直接丢弃 |

**不保存失败记录的代价**：同一直播间可能在下次搜索时再次被拉取并处理。通过 Redis 已处理Set（`markAsProcessed`）避免本次批次内重复，跨批次的重复处理属于可接受的代价（快速核查的本质是粗筛，允许一定的重复）。

## 核心实现

### 整体流程

```
Redis Set队列 (dy:live:fast:pending)
        │
        ▼
  [1] 弹出直播间URL + 基础信息
        │
        ▼
  [2] 数据库快速查重（借用浏览器前）
      live_success 中已存在 → markAsProcessed() → continue
        │（未存在）
        ▼
  [3] 从 FastCheckBrowserPool 借用浏览器（超时3分钟）
        │
        ▼
  [4] 打开直播间，同时注册网络请求监听器
        │
        ▼
  [5] 等待连麦信号（最多15秒）
      检测到 → 立即进入步骤6
      超时   → 直接丢弃，归还浏览器
        │（检测到连麦信号）
        ▼
  [6] 同时捕获视频流地址（连麦信号出现后通常也有流地址）
        │
        ▼
  [7] 插入 live_success（task_status=5，待AI核查）
        │
        ▼
  [8] markAsProcessed(url)
        │
        ▼
  [9] 归还浏览器
```

### 核心方法：fastCheckSingleLiveRoom

```java
private void fastCheckSingleLiveRoom(FastCheckBrowserWrapper browserWrapper,
        Map<String, Object> liveRoomInfo) {

    String liveRoomUrl = (String) liveRoomInfo.get("liveRoomUrl");
    Page page = browserWrapper.newPage();

    try {
        // 注册网络监听（必须在navigate之前注册，否则可能漏掉早期请求）
        AtomicBoolean hasCollabSignal = new AtomicBoolean(false);
        AtomicBoolean hasVideoStream = new AtomicBoolean(false);
        List<String> capturedStreamUrls = new CopyOnWriteArrayList<>();

        page.onRequest(request -> {
            String url = request.url();

            // 检测连麦信号
            if (!hasCollabSignal.get() && isCollabSignalUrl(url)) {
                hasCollabSignal.set(true);
                log.info("快速核查-检测到连麦信号: {}", liveRoomUrl);
            }

            // 顺带捕获视频流（如果出现）
            if (isVideoStreamUrl(url)) {
                String quality = detectQuality(url);
                if (quality != null && !"ld".equals(quality)) {
                    capturedStreamUrls.add(url);
                    hasVideoStream.set(true);
                }
            }
        });

        // 导航到直播间
        page.navigate(liveRoomUrl, new Page.NavigateOptions()
            .setWaitUntil(WaitUntilState.DOMCONTENTLOADED)
            .setTimeout(15000));

        // 等待连麦信号，最多15秒
        long deadline = System.currentTimeMillis() + 15_000L;
        while (!hasCollabSignal.get() && System.currentTimeMillis() < deadline) {
            Thread.sleep(300);
        }

        if (!hasCollabSignal.get()) {
            log.debug("快速核查-无连麦信号，丢弃: {}", liveRoomUrl);
            redisQueueService.markAsProcessed(liveRoomUrl);
            return;  // 直接丢弃，不入库
        }

        // 检测到连麦，额外等待500ms收集流地址
        Thread.sleep(500);

        // 保存为待AI核查（task_status=5）
        saveFastCheckResult(liveRoomInfo, capturedStreamUrls);
        redisQueueService.markAsProcessed(liveRoomUrl);

        log.info("快速核查-连麦已保存（待AI核查）: {}", liveRoomUrl);

    } catch (Exception e) {
        log.error("快速核查异常: {}", liveRoomUrl, e);
    } finally {
        page.close();
    }
}
```

### 连麦信号URL特征

```java
private static final List<String> COLLAB_SIGNAL_PATTERNS = List.of(
    "/webcast/room/multi_guest",
    "/webcast/im/push/guest",
    "/linker/room",
    "guest_uid=",
    "anchor_uid=",
    "multi_live"
);

private boolean isCollabSignalUrl(String url) {
    return COLLAB_SIGNAL_PATTERNS.stream().anyMatch(url::contains);
}
```

### 下游消费：task_status=5 的 AI 核查任务

快速核查保存的记录 `task_status=5` 需要专门的消费者处理，否则会在数据库中堆积：

```java
// RetryTaskQueueManager 中专门的生产者
@Scheduled(fixedDelay = 2 * 60 * 1000)  // 每2分钟
public void produceWaitingAICheckTasks() {
    List<LiveSuccess> tasks = liveSuccessMapper.selectByTaskStatus(
        TaskConstants.TASK_STATUS_WAITING_AI_CHECK,  // status=5
        50
    );
    for (LiveSuccess task : tasks) {
        enqueueIfAbsent(AI_CHECK_SET_KEY, AI_CHECK_QUEUE_KEY,
            String.valueOf(task.getId()));
    }
}

// 对应消费者：借用 RetryTaskBrowserPool，执行完整AI核查流程
private void processAICheckTask(Long taskId) {
    LiveSuccess task = liveSuccessMapper.selectById(taskId);
    if (task == null || task.getTaskStatus() != 5) return;

    // 执行完整核查（截图 + AI检测）
    checkService.executeAICheck(task);
}
```

## FastCheckBrowserPool 的特殊配置

快速核查池相比标准核查池的差异：

1. **激进资源拦截**：拦截图片/字体/CSS/媒体资源，只保留 XHR/Fetch 请求（目的是不渲染页面，只捕获网络请求）

```java
page.route("**/*", route -> {
    String type = route.request().resourceType();
    if (List.of("image", "font", "stylesheet", "media").contains(type)) {
        route.abort();
    } else {
        route.resume();
    }
});
```

2. **更短的超时**：导航超时15秒（标准核查30秒），减少在无响应页面上的等待

3. **更小的池大小**：`fastCheckConcurrency` 通常设为标准核查的2倍（因为每个任务耗时短）

## 踩坑记录

### 坑1：监听器必须在 navigate 前注册

**现象**：某些直播间加载很快，连麦信号请求在 `navigate()` 调用后立即触发，但监听器是在 `navigate()` 返回后才注册，导致信号被错过。

**修复**：`page.onRequest()` 必须在 `page.navigate()` **之前**调用：

```java
// 错误顺序
page.navigate(url);
page.onRequest(request -> { ... });  // 已经错过了部分请求

// 正确顺序
page.onRequest(request -> { ... });  // 先注册
page.navigate(url);                  // 再导航
```

---

### 坑2：不入库失败记录导致同一直播间被反复处理

**现象**：快速核查设计上不保存"无连麦"的直播间到 `live_failed` 表，导致每次搜索时同一个无连麦的直播间被反复拉到快速核查队列中处理。

**缓解方案**：通过 Redis 已处理Set（30分钟TTL）在短时间内去重，同一直播间在30分钟内不会被重复处理。30分钟后再次处理是可接受的——因为直播状态可能已经改变。

---

### 坑3：task_status=5 堆积无人消费

**现象**：忘记在 `RetryTaskQueueManager` 中添加 `produceWaitingAICheckTasks()` 生产者，导致快速核查保存的所有记录永远停留在 `task_status=5`，既没有录制，也没有被AI核查。

**排查方法**：定期检查 `SELECT COUNT(*) FROM live_success WHERE task_status=5 AND create_time < NOW() - INTERVAL 10 MINUTE`，若数量持续增长则说明消费者未运行。

## 复用价值

1. **两阶段流水线设计（粗筛+精筛）**：高吞吐量系统中，将昂贵的精确检测（AI调用）前置一个廉价的粗筛（网络特征检测），粗筛只需判断"可能合格"就进入下一阶段，大幅减少精确检测的调用量。

2. **task_status 多态值设计**：用不同的状态值区分"新建"、"进行中"、"失败"、"完成"、"等待精确处理"，使同一张表可以支持不同来源的任务，下游按状态分流消费。

3. **检测到信号立即返回 + 超时兜底**：事件等待逻辑的标准模式：注册监听器 → 轮询检查信号 → 检测到立即 break → 超时后按未检测到处理。不要用固定 sleep，要用信号驱动的等待。
