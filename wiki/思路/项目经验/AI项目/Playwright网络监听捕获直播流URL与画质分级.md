---
title: Playwright网络监听捕获直播流URL与画质分级
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - Playwright
  - 网络监听
  - 视频流
  - 画质分级
  - m3u8/flv
  - AtomicBoolean
scenes:
  - 需要捕获浏览器内部网络请求中的流媒体地址（无法从DOM获取）
  - 同一直播间有多个画质备用流需要按质量筛选
  - 需要通过网络请求特征判断直播状态（是否在连麦）
pitfalls:
  - 套餐/官网URL被误识别为流地址
  - LD低清画质不过滤导致录制出240p视频
  - 连麦请求出现时机不稳定需要足够的等待窗口
  - 流地址含CDN参数导致相同内容被重复添加
created: 2026-04-12
complexity: ⭐⭐⭐⭐
related:
  - 快速核查模式：连麦信号网络检测替代截图AI
capabilities:
  - Playwright浏览器自动化与反检测
---

# Playwright网络监听捕获直播流URL与画质分级

## 业务背景

抖音直播间的视频流地址（m3u8/flv）不会出现在页面 DOM 中，无法用 CSS 选择器或 `page.evaluate()` 提取。这些流地址是浏览器在后台发起网络请求时自动加载的，必须通过拦截网络请求来捕获。

同一直播间通常有多个画质的流地址（标清/高清/原画/超清），对应不同的清晰度和码率。录制任务需要知道所有可用画质，按画质从低到高降级尝试录制（见 [[FFmpeg直播流录制与并行质量监控]]）。

此外，连麦状态的判断也依赖网络请求的特征URL，而非截图分析——这是快速核查模式的基础（见 [[快速核查模式：连麦信号网络检测替代截图AI]]）。

## 画质分级规则

| 画质标识 | 含义 | 分辨率 | 是否录制 |
|---------|------|--------|---------|
| `_ld` | 低清（Low Definition） | 240p/360p | ❌ 过滤 |
| `_sd` | 标清（Standard Definition） | 480p | ✅ 备选最低 |
| `_hd` | 高清（High Definition） | 720p | ✅ |
| `_or4` | 原画（Original 4:3） | 1080p | ✅ |
| `_uhd` | 超清（Ultra HD） | 1080p+ | ✅ 最高 |

URL 特征：抖音直播流 URL 中包含画质标识，如：
```
https://pull-flv-l26.douyincdn.com/stage/stream-XXX_sd.flv?...
https://pull-hls-l26.douyincdn.com/stage/stream-XXX_hd.m3u8?...
```

## 核心实现

### 注册网络监听器

```java
public Map<String, List<String>> captureVideoStreams(Page page, int timeoutSeconds) {
    // 线程安全的多画质流地址收集容器
    Map<String, List<String>> streamsByQuality = new ConcurrentHashMap<>();
    AtomicBoolean captureComplete = new AtomicBoolean(false);

    // 注册请求监听器（onRequest 在每个请求发出时触发）
    page.onRequest(request -> {
        String url = request.url();

        // 快速过滤：只处理m3u8和flv格式
        if (!url.contains(".m3u8") && !url.contains(".flv")) {
            return;
        }

        // 过滤干扰URL（非直播流的m3u8/flv请求）
        if (isNonStreamUrl(url)) {
            return;
        }

        // 识别画质
        String quality = detectQuality(url);
        if (quality == null) {
            return;  // 未识别画质（可能是其他类型的流，忽略）
        }

        // 过滤低清画质
        if ("ld".equals(quality)) {
            return;
        }

        // 去重后添加（同一CDN节点可能多次触发）
        streamsByQuality.computeIfAbsent(quality, k -> new CopyOnWriteArrayList<>());
        List<String> urls = streamsByQuality.get(quality);
        if (!urls.contains(url)) {
            urls.add(url);
            log.debug("捕获到{}画质流: {}", quality, url.substring(0, Math.min(80, url.length())));
        }
    });

    // 等待流地址出现（最多等待指定秒数）
    long deadline = System.currentTimeMillis() + timeoutSeconds * 1000L;
    while (System.currentTimeMillis() < deadline) {
        if (!streamsByQuality.isEmpty()) {
            // 已有流地址，继续等待2秒收集更多画质（避免只拿到部分）
            try { Thread.sleep(2000); } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            }
            break;
        }
        try { Thread.sleep(500); } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            break;
        }
    }

    return streamsByQuality;
}
```

### 画质识别

```java
private static final Map<String, String> QUALITY_KEYWORDS = Map.of(
    "_sd",  "sd",
    "_hd",  "hd",
    "_or4", "or4",
    "_uhd", "uhd",
    "_ld",  "ld"
);

private String detectQuality(String url) {
    // 从URL路径中提取画质标识（在.m3u8/.flv之前）
    String pathPart = url.contains("?") ? url.substring(0, url.indexOf("?")) : url;

    for (Map.Entry<String, String> entry : QUALITY_KEYWORDS.entrySet()) {
        if (pathPart.contains(entry.getKey() + ".") ||
            pathPart.contains(entry.getKey() + "_")) {
            return entry.getValue();
        }
    }
    return null;
}
```

### 过滤非流URL

```java
private static final List<String> NON_STREAM_PATTERNS = List.of(
    "toutiao.com/api",    // API接口
    "flow.bytedance",     // 流量统计
    "package.bytedance",  // 套餐信息
    "live.douyin.com/webcast",  // WebSocket连接（非流媒体）
    "amemv.com/aweme"     // 短视频内容（非直播流）
);

private boolean isNonStreamUrl(String url) {
    return NON_STREAM_PATTERNS.stream().anyMatch(url::contains);
}
```

## 连麦信号检测

连麦状态通过检测特定的网络请求URL来判断，而不是通过截图分析。抖音在连麦时会发起包含特定路径的请求：

```java
private static final List<String> COLLAB_SIGNAL_PATTERNS = List.of(
    "/webcast/room/multi_guest",   // 连麦嘉宾接口
    "/webcast/im/push/guest",      // 连麦推流
    "/linker/room",                // 连麦房间
    "guest_uid",                   // 嘉宾用户标识参数
    "anchor_uid"                   // 主播连麦标识
);

public boolean detectCollabStream(Page page, int waitSeconds) {
    AtomicBoolean hasCollab = new AtomicBoolean(false);
    CountDownLatch detectedLatch = new CountDownLatch(1);

    page.onRequest(request -> {
        String url = request.url();
        boolean isCollabSignal = COLLAB_SIGNAL_PATTERNS.stream()
            .anyMatch(url::contains);

        if (isCollabSignal) {
            hasCollab.set(true);
            detectedLatch.countDown();  // 检测到立即释放等待
            log.info("检测到连麦信号: {}", url.substring(0, Math.min(100, url.length())));
        }
    });

    try {
        // 等待连麦信号，最多等 waitSeconds 秒
        detectedLatch.await(waitSeconds, TimeUnit.SECONDS);
    } catch (InterruptedException e) {
        Thread.currentThread().interrupt();
    }

    return hasCollab.get();
}
```

## 流地址序列化存储

捕获到的多画质流地址需要存储到数据库（`video_stream_url` 字段）。由于 MySQL 字段类型为 `TEXT`，采用 JSON 格式序列化：

```json
{
  "sd": ["https://pull-flv-l26.douyincdn.com/stream_sd.flv?token=xxx"],
  "hd": [
    "https://pull-flv-l26.douyincdn.com/stream_hd.flv?token=xxx",
    "https://pull-flv-l34.douyincdn.com/stream_hd.flv?token=yyy"
  ],
  "or4": ["https://pull-hls-l26.douyincdn.com/stream_or4.m3u8?token=xxx"]
}
```

序列化/反序列化：

```java
// 序列化：存入数据库
String videoStreamUrlJson = JSONUtil.toJsonStr(streamsByQuality);
task.setVideoStreamUrl(videoStreamUrlJson);

// 反序列化：取出时解析
Map<String, List<String>> streams = JSONUtil.toBean(
    task.getVideoStreamUrl(),
    new TypeReference<Map<String, List<String>>>(){},
    true
);
```

## 踩坑记录

### 坑1：流量套餐页面URL被误识别为流地址

**现象**：抖音直播间会请求 `https://flow.bytedance.com/xxx.m3u8`（流量套餐配置文件），URL 格式与直播流完全相同（`.m3u8` 结尾），被误判为视频流地址，FFmpeg 下载后发现是 JSON 配置文件而非视频流，录制失败。

**修复**：维护非流URL的特征模式列表 `NON_STREAM_PATTERNS`，匹配到则直接跳过。

---

### 坑2：相同流地址被重复添加

**现象**：浏览器在加载直播间时，同一 m3u8 流地址可能被请求多次（页面刷新/重定向），导致同一 URL 被添加多次，Map 中同一 quality 有重复条目。

**修复**：添加前做去重检查：`if (!urls.contains(url)) { urls.add(url); }`

---

### 坑3：只等流地址出现就立即返回，丢失其他画质

**现象**：页面加载时 sd 画质流最先出现，代码检测到后立即返回，hd 和 or4 还未加载，导致 `streamsByQuality` 只有 sd。录制时只能选 sd 画质，没有降级空间。

**修复**：检测到第一个流地址后，再额外等待 2 秒让其他画质的请求继续触发，之后才返回完整 Map。

## 复用价值

1. **Playwright 网络监听替代 DOM 解析**：当目标数据不出现在 DOM 中（如流媒体地址、API 响应）时，`page.onRequest()` 或 `page.onResponse()` 是标准替代方案。适用于任何需要捕获浏览器内部网络交互的场景。

2. **AtomicBoolean + CountDownLatch 事件驱动等待**：当需要等待某个不确定时机出现的信号（连麦请求/某个API响应）时，注册监听器 + CountDownLatch.await(timeout) 比轮询 sleep 更高效、更精准。

3. **等待更长收集完整数据**：异步事件驱动的数据收集，不能在第一个事件触发时就停止——要给后续事件留出足够的缓冲等待时间，否则只能收集到部分数据。
