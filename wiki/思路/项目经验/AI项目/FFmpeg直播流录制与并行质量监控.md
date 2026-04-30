---
title: FFmpeg直播流录制与并行质量监控
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - FFmpeg
  - 并行执行
  - AtomicBoolean
  - 多画质降级
  - 进程管理
  - 乐观锁
  - CompletableFuture
scenes:
  - 需要录制流媒体的同时实时监控内容质量
  - 录制任务有多个备选画质流，需要按优先级降级重试
  - 分布式环境下录制任务状态更新需要乐观锁保证幂等
pitfalls:
  - 流地址URL中包含"404"数字被误判为HTTP 404错误
  - 乐观锁状态更新失败静默忽略导致僵尸任务
  - FFmpeg进程destroy后仍可能运行需要waitFor确认
  - version过期后重试时仍用旧version导致全部失败
created: 2026-04-12
complexity: ⭐⭐⭐⭐⭐
capabilities:
  - FFmpeg音视频处理与流录制
  - 乐观锁并发控制与原子操作
  - CompletableFuture异步编排
---

# FFmpeg直播流录制与并行质量监控

## 业务背景

对于通过AI审核的直播间，需要录制6分30秒的视频存档。录制期间不能等录完才检查质量——如果主播中途下播或切换到不合格内容，需要立即停止，避免浪费存储空间（每个视频约200-500MB）。

因此设计了**录制与质量检测并行执行**的方案：FFmpeg 录制主线程持续采集视频流，与此同时另一个线程每1分钟截图一次并调用 AI 检测，连续3次失败则通过 `AtomicBoolean` 通知 FFmpeg 进程终止。

## 整体架构

```
TranscribeService.executeRecordWithMultiQuality()
        │
        ├─ 多画质降级循环（sd → hd → or4 → uhd）
        │       │
        │       └─ executeRecordSingleQuality(streamUrl, quality)
        │               │
        │               ├─ [并行] FFmpegRecordService.executeFFmpegRecord(...)
        │               │         → FFmpeg进程录制，监听shouldStop信号
        │               │
        │               └─ [并行] QualityCheckService.continuousQualityCheck(...)
        │                         → 每1分钟截图+AI检测，连续3次失败设置shouldStop=true
        │
        └─ 任一成功 → updateTaskSuccess()
           任一失败 → 判断failReason，决定是否继续下一画质
```

## 多画质降级逻辑

```java
public TranscribeResultVO executeRecordWithMultiQuality(LiveSuccess task) {
    // 从视频流Map中获取所有可用画质（已按画质排序：sd < hd < or4 < uhd）
    Map<String, List<String>> streamsByQuality = parseVideoStreamUrls(task.getVideoStreamUrl());

    // 按画质从低到高尝试（优先保证成功率，画质可降级）
    List<String> qualityOrder = List.of("sd", "hd", "or4", "uhd");

    for (String quality : qualityOrder) {
        List<String> streamUrls = streamsByQuality.get(quality);
        if (streamUrls == null || streamUrls.isEmpty()) continue;

        String streamUrl = streamUrls.get(0);  // 取第一个CDN地址
        log.info("尝试画质: {}，流地址: {}", quality, streamUrl);

        TranscribeResultVO result = executeRecordSingleQuality(task, streamUrl, quality);

        if (result.isSuccess()) {
            updateTaskSuccess(task, result);
            return result;
        }

        // 根据失败原因决定是否继续尝试其他画质
        Integer failReason = result.getFailReason();
        if (failReason != null) {
            // 直播已关闭 或 质量检测判定永久不合格 → 停止，不需要尝试更高画质
            if (failReason == TaskConstants.FAIL_REASON_LIVE_CLOSED
                    || failReason == TaskConstants.FAIL_REASON_QUALITY_FAILED) {
                log.info("失败原因为[{}]，不继续尝试其他画质", failReason);
                updateTaskFailed(task, failReason);
                return result;
            }
            // 404/流无效 → 重新捕获视频流后继续尝试
            if (failReason == TaskConstants.FAIL_REASON_STREAM_INVALID) {
                log.info("流地址无效（404），重新捕获视频流...");
                streamsByQuality = recaptureVideoStreams(task);
                if (streamsByQuality == null || streamsByQuality.isEmpty()) {
                    updateTaskFailed(task, TaskConstants.FAIL_REASON_STREAM_INVALID);
                    return result;
                }
            }
        }
        // 其他错误（录制错误）→ 继续尝试下一画质
    }

    updateTaskFailed(task, TaskConstants.FAIL_REASON_UNKNOWN);
    return TranscribeResultVO.failure("所有画质均录制失败");
}
```

## FFmpeg录制实现

### 命令构建

```java
public List<String> buildFFmpegCommand(String streamUrl, String outputPath, int durationSeconds) {
    return List.of(
        "ffmpeg",
        "-i", streamUrl,           // 输入流地址
        "-c:v", "copy",            // 视频流复制（不重编码，节省CPU）
        "-c:a", "copy",            // 音频流复制
        "-f", "mp4",               // 输出格式
        "-movflags", "faststart",  // moov放在文件头部（便于在线播放）
        "-t", String.valueOf(durationSeconds),  // 录制时长（390秒=6分30秒）
        "-y",                      // 覆盖已存在的输出文件
        outputPath
    );
}
```

### 执行录制（支持外部中断）

```java
public FFmpegResult executeFFmpegRecordWithInterrupt(
        String streamUrl, String outputPath, int durationSeconds,
        AtomicBoolean shouldStop) throws Exception {

    List<String> command = buildFFmpegCommand(streamUrl, outputPath, durationSeconds);
    ProcessBuilder pb = new ProcessBuilder(command);
    pb.redirectErrorStream(true);   // 合并stderr到stdout（FFmpeg进度输出到stderr）

    Process process = pb.start();
    StringBuilder errorOutput = new StringBuilder();

    // 异步读取输出（防止缓冲区满导致进程阻塞）
    Thread outputReader = new Thread(() -> {
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(process.getInputStream()))) {
            String line;
            while ((line = reader.readLine()) != null) {
                errorOutput.append(line).append("\n");
                // 检测外部中断信号
                if (shouldStop.get()) {
                    process.destroyForcibly();
                    return;
                }
            }
        } catch (Exception ignored) {}
    });
    outputReader.start();

    // 主线程等待进程结束（或超时）
    boolean finished = process.waitFor(durationSeconds + 60L, TimeUnit.SECONDS);

    if (!finished) {
        process.destroyForcibly();
        process.waitFor(2, TimeUnit.SECONDS);  // 等待进程真正退出
        return FFmpegResult.timeout("FFmpeg进程超时");
    }

    int exitCode = process.exitValue();
    String output = errorOutput.toString();

    // 分析退出原因
    return analyzeFFmpegResult(exitCode, output, shouldStop.get(), outputPath);
}
```

### FFmpeg错误输出分析

```java
private FFmpegResult analyzeFFmpegResult(
        int exitCode, String output, boolean wasInterrupted, String outputPath) {

    // 优先判断：是否被外部质检中断
    if (wasInterrupted) {
        return FFmpegResult.interrupted("被质量检查中断");
    }

    // 正常结束（exit=0，文件存在且大小>0）
    if (exitCode == 0) {
        File outputFile = new File(outputPath);
        if (outputFile.exists() && outputFile.length() > 0) {
            return FFmpegResult.success(outputFile.length());
        }
        return FFmpegResult.failure("录制完成但文件为空");
    }

    // ===== 关键：错误类型精确匹配（BUG-014修复点）=====

    // 1. 优先检测：流中断信号（正常结束流程）
    if (output.contains("End of file") || output.contains("Error in the pull function")) {
        return FFmpegResult.streamEnded("直播流已结束");
    }

    // 2. 严格匹配HTTP 404（不能只检测"404"字符）
    // 错误方式：output.contains("404")  ← 会误判含"404"数字的流地址
    // 正确方式：检测HTTP状态码格式
    if (output.contains("HTTP/1.1 404") || output.contains("HTTP/1.0 404")
            || output.contains("404 Not Found")) {
        return FFmpegResult.streamInvalid("视频流地址返回404");
    }

    // 3. HTTP 403禁止访问
    if (output.contains("HTTP/1.1 403") || output.contains("HTTP/1.0 403")
            || output.contains("403 Forbidden")) {
        return FFmpegResult.streamInvalid("视频流地址返回403");
    }

    // 4. 连接拒绝/超时
    if (output.contains("Connection refused") || output.contains("Connection timed out")) {
        return FFmpegResult.networkError("网络连接失败");
    }

    return FFmpegResult.failure("未知FFmpeg错误，exitCode=" + exitCode);
}
```

## 并行质量检测

```java
public void continuousQualityCheck(LiveSuccess task, AtomicBoolean shouldStop) {
    int consecutiveFailures = 0;
    int maxConsecutiveFailures = 3;

    while (!shouldStop.get()) {
        try {
            // 等待1分钟后截图检测
            Thread.sleep(60_000);

            if (shouldStop.get()) break;

            // 截图
            String screenshotPath = qualityScreenshotService
                .captureScreenshot(task.getLiveRoomUrl());

            // AI检测
            GeminiAIService.CheckResult result =
                geminiAIService.checkLiveContent(screenshotPath);

            if (result.isOk()) {
                consecutiveFailures = 0;
                log.info("质量检测通过（第{}次）", ++passCount);
            } else {
                consecutiveFailures++;
                log.warn("质量检测失败（连续{}次），原因: {}", consecutiveFailures, result.getReason());

                // 连续3次失败，中断录制
                if (consecutiveFailures >= maxConsecutiveFailures) {
                    log.warn("质量检测连续{}次失败，中断录制", maxConsecutiveFailures);
                    shouldStop.set(true);
                    // 记录失败原因（后续updateTaskFailed使用）
                    task.setTaskFailReason(
                        result.getRetryType() == 3
                            ? TaskConstants.FAIL_REASON_QUALITY_FAILED  // 永久不合格
                            : TaskConstants.FAIL_REASON_QUALITY_RETRY   // 可重试
                    );
                    break;
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            break;
        } catch (Exception e) {
            log.error("质量检测异常（忽略，继续录制）", e);
            // 单次检测异常不增加失败计数，避免网络抖动导致误判
        }
    }
}
```

## 任务状态更新（含乐观锁重试）

```java
protected void updateTaskSuccess(LiveSuccess task, TranscribeResultVO result) {
    int maxRetries = 3;
    for (int retry = 0; retry < maxRetries; retry++) {
        // 每次重新查询获取最新version（关键：不能复用旧version）
        LiveSuccess latestTask = liveSuccessMapper.selectById(task.getId());
        if (latestTask == null) {
            throw new RuntimeException("任务不存在: " + task.getId());
        }

        int updated = liveSuccessMapper.updateRecordSuccess(
            task.getId(),
            TaskConstants.TASK_STATUS_DONE,
            result.getVideoPath(),
            result.getVideoFileSize(),
            result.getVideoDuration(),
            latestTask.getVersion()     // 使用最新version
        );

        if (updated > 0) {
            log.info("任务状态更新为成功: {}", task.getId());
            return;
        }

        log.warn("乐观锁冲突，第{}/{}次重试...", retry + 1, maxRetries);
        try { Thread.sleep(100); } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
    // 重试耗尽必须抛异常，上层感知（不能静默失败→僵尸任务）
    throw new RuntimeException("任务状态更新失败（乐观锁重试3次）: " + task.getId());
}
```

## 踩坑记录

### 坑1：FFmpeg输出中URL含"404"被误判为HTTP 404（BUG-014）

**现象**：某些直播平台的视频流地址本身包含数字404（如 `stream-404p-hd.m3u8`），FFmpeg 在日志中打印了完整URL，`output.contains("404")` 误判为"流地址无效(404)"，导致跳过该画质继续尝试，实际上流是可用的。

**错误代码**：
```java
if (errorOutput.contains("404")) {  // 错误：会匹配URL中的"404"
    return FFmpegResult.streamInvalid("HTTP 404");
}
```

**正确修复**：严格匹配 HTTP 状态码格式（带 `HTTP/1.x ` 前缀）：
```java
if (output.contains("HTTP/1.1 404") || output.contains("HTTP/1.0 404")
        || output.contains("404 Not Found")) {
    return FFmpegResult.streamInvalid("视频流地址返回404");
}
```

同理，`"403"` 检测也要改为 `"HTTP/1.1 403"` 或 `"403 Forbidden"`。

---

### 坑2：质量检测单次异常不应增加失败计数

**现象**：网络瞬间抖动导致截图超时抛出异常，被计入连续失败次数，3次网络抖动后录制被错误中断。

**修复**：质量检测的 `catch(Exception)` 块中不增加 `consecutiveFailures` 计数，只记录告警日志。只有 AI 明确返回 `is_ok=false` 才算一次失败。

---

### 坑3：乐观锁更新失败静默忽略导致僵尸任务（BUG-015）

**现象**：`updateTaskSuccess()` 方法中调用 `liveSuccessMapper.updateRecordSuccess()` 返回0（表示version已变更，更新失败），但代码只打印了一行 warn 日志，没有重试，没有抛异常。该任务的 `task_status` 永远停留在"进行中"（`status=1`），无法被后续调度再次处理，形成僵尸任务。

**根因**：多台机器同时领取到了同一个任务（乐观锁争抢），其中一台先完成了更新，另一台的更新因version冲突失败。

**修复**：见上方 `updateTaskSuccess()` 实现——3次重试 + 每次刷新最新version + 全部失败则抛异常。

## 复用价值

1. **CompletableFuture + AtomicBoolean 并行任务中断模式**：两个并行任务需要互相通知停止时，用共享的 `AtomicBoolean shouldStop` 作为信号量，比用 Future.cancel() 更可控（对方在合适的时机检查信号，而不是被强制中断）。

2. **FFmpeg错误输出精确匹配规则**：匹配错误关键词时必须包含足够的上下文（如 `HTTP/1.1 404` 而非 `404`），否则URL中的数字会造成误判。通用原则：**从URL/文件路径/用户数据中提取到输出流的内容，不能用来做简单的 contains 匹配**。

3. **乐观锁更新失败必须重试且必须抛异常**：所有使用乐观锁的状态更新，更新返回0时必须：(1) 刷新最新version重试，(2) 超过最大重试次数后抛异常，绝不能静默忽略。静默忽略是分布式系统中僵尸任务的根本来源。
