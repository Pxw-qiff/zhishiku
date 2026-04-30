---
type: tech
category: 编程
direction: 后端
tech: Java
keywords: FFmpeg,视频录制,质量检测,多画质重试,流媒体处理
complexity: ⭐⭐⭐⭐
updated: 2024-12-19
title: FFmpeg视频处理集成
created: '2026-04-09'
tags:
- FFmpeg
- 视频处理
---
# FFmpeg视频处理集成

## 🎯 核心价值

基于FFmpeg的企业级视频流处理系统，实现直播流录制、多画质重试、质量检测、并发控制的完整视频处理解决方案。

## 🏗️ 视频处理架构

### 录制流程设计

```
视频流捕获 → 画质选择 → FFmpeg录制 → 质量检测 → 结果处理
     ↓           ↓           ↓           ↓           ↓
  实时抓取    多画质重试   进程管理    并发检查    状态更新
   URL        sd→hd→uhd   可中断    AI+技术检测   成功/失败
```

### 三层质量保证机制

```
┌─────────────────────────────────────────┐
│              技术质量检查                │
│  视频文件大小 / 分辨率 / 帧率 / 时长     │
└─────────────────────────────────────────┘
                    ↓
┌─────────────────────────────────────────┐
│              内容质量检查                │
│      AI检测 / 连麦状态 / 截图分析       │
└─────────────────────────────────────────┘
                    ↓
┌─────────────────────────────────────────┐
│              并发质量控制                │
│    录制中实时检查 / 连续失败中断机制    │
└─────────────────────────────────────────┘
```

## 🔧 核心技术实现

### 1. FFmpeg录制服务

```java
@Service
public class FFmpegRecordService {
    
    @Autowired
    private SystemConfig systemConfig;
    
    /**
     * 执行FFmpeg录制（支持中断）
     * 核心特性：
     * - 支持外部中断信号
     * - 进程超时控制
     * - 详细的录制状态记录
     * - 文件完整性验证
     */
    public RecordResult executeFFmpegRecordWithInterrupt(String streamUrl, File outputFile, 
                                                        int durationSeconds, AtomicBoolean shouldStop) {
        log.info("========== 开始FFmpeg录制 ==========");
        log.info("流地址: {}", streamUrl);
        log.info("输出文件: {}", outputFile.getAbsolutePath());
        log.info("录制时长: {} 秒", durationSeconds);
        
        Process process = null;
        long startTime = System.currentTimeMillis();
        
        try {
            // 1. 构建FFmpeg命令
            List<String> command = buildFFmpegCommand(streamUrl, outputFile, durationSeconds);
            log.info("FFmpeg命令: {}", String.join(" ", command));
            
            // 2. 启动FFmpeg进程
            ProcessBuilder processBuilder = new ProcessBuilder(command);
            processBuilder.redirectErrorStream(true);
            process = processBuilder.start();
            
            log.info("✅ FFmpeg进程已启动，PID可能为: {}", process.pid());
            
            // 3. 监控录制过程（支持中断）
            RecordResult result = monitorRecordingProcess(process, outputFile, 
                                                        durationSeconds, shouldStop, startTime);
            
            return result;
            
        } catch (Exception e) {
            log.error("❌ FFmpeg录制异常", e);
            
            if (process != null && process.isAlive()) {
                log.info("强制终止FFmpeg进程...");
                process.destroyForcibly();
            }
            
            return RecordResult.builder()
                .success(false)
                .message("录制异常: " + e.getMessage())
                .actualDuration(System.currentTimeMillis() - startTime)
                .build();
        }
    }
    
    /**
     * 构建FFmpeg命令参数
     */
    private List<String> buildFFmpegCommand(String streamUrl, File outputFile, int durationSeconds) {
        List<String> command = new ArrayList<>();
        command.add("ffmpeg");
        
        // 输入参数
        command.add("-i");
        command.add(streamUrl);
        
        // 录制时长
        command.add("-t");
        command.add(String.valueOf(durationSeconds));
        
        // 视频编码参数（保持原始质量）
        command.add("-c:v");
        command.add("libx264");
        command.add("-preset");
        command.add("medium");          // 平衡编码速度和质量
        command.add("-crf");
        command.add("23");              // 视频质量参数
        
        // 音频编码参数
        command.add("-c:a");
        command.add("aac");
        command.add("-b:a");
        command.add("128k");
        
        // 输出格式和参数
        command.add("-f");
        command.add("mp4");
        command.add("-movflags");
        command.add("faststart");       // 优化web播放
        
        // 覆盖输出文件
        command.add("-y");
        
        // 输出文件路径
        command.add(outputFile.getAbsolutePath());
        
        return command;
    }
}
```

### 2. 录制过程监控

```java
public class FFmpegRecordService {
    
    /**
     * 监控录制进程（支持外部中断）
     */
    private RecordResult monitorRecordingProcess(Process process, File outputFile,
                                               int expectedDuration, AtomicBoolean shouldStop,
                                               long startTime) {
        log.info("开始监控FFmpeg录制进程...");
        
        // 读取FFmpeg输出（用于调试）
        CompletableFuture<Void> outputReader = CompletableFuture.runAsync(() -> {
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(process.getInputStream()))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    // 只记录关键信息，避免日志过多
                    if (line.contains("frame=") || line.contains("time=") || 
                        line.contains("error") || line.contains("Error")) {
                        log.debug("FFmpeg: {}", line);
                    }
                }
            } catch (IOException e) {
                log.debug("FFmpeg输出读取结束: {}", e.getMessage());
            }
        });
        
        try {
            // 定期检查是否需要中断
            int checkIntervalMs = 1000;  // 每秒检查一次
            int maxWaitTime = (expectedDuration + 30) * 1000;  // 超时时间
            int waitedTime = 0;
            
            while (process.isAlive() && waitedTime < maxWaitTime) {
                // 检查外部中断信号
                if (shouldStop.get()) {
                    log.info("⚠️ 收到外部中断信号，停止录制");
                    process.destroyForcibly();
                    
                    return RecordResult.builder()
                        .success(false)
                        .message("录制被外部中断")
                        .actualDuration(System.currentTimeMillis() - startTime)
                        .interruptedByQualityCheck(true)
                        .build();
                }
                
                Thread.sleep(checkIntervalMs);
                waitedTime += checkIntervalMs;
                
                // 定期输出进度
                if (waitedTime % 10000 == 0) {  // 每10秒输出一次
                    int elapsedSeconds = waitedTime / 1000;
                    log.info("录制进行中... 已录制: {}秒 / 目标: {}秒", elapsedSeconds, expectedDuration);
                }
            }
            
            // 进程结束，检查结果
            int exitCode = process.waitFor();
            long actualDuration = System.currentTimeMillis() - startTime;
            
            log.info("FFmpeg进程结束，退出码: {}, 实际耗时: {}ms", exitCode, actualDuration);
            
            // 验证录制结果
            return validateRecordResult(outputFile, exitCode, actualDuration, expectedDuration);
            
        } catch (InterruptedException e) {
            log.warn("录制监控被中断");
            Thread.currentThread().interrupt();
            
            if (process.isAlive()) {
                process.destroyForcibly();
            }
            
            return RecordResult.builder()
                .success(false)
                .message("录制监控被中断")
                .actualDuration(System.currentTimeMillis() - startTime)
                .build();
                
        } finally {
            outputReader.cancel(true);
        }
    }
}
```

### 3. 多画质重试机制

```java
@Service
public class VideoStreamCaptureService {
    
    /**
     * 多画质录制重试逻辑
     * 按画质从低到高尝试：sd → hd → uhd
     * 智能失败判断，避免无效重试
     */
    public TranscribeResultVO recordWithMultiQualityRetry(LiveSuccess task) {
        log.info("========== 开始多画质录制重试 ==========");
        log.info("任务ID: {}, 主播: {}", task.getId(), task.getStreamerName());
        
        // 1. 重新捕获视频流（获取所有画质）
        log.info("重新捕获直播间视频流...");
        VideoStreamCaptureResult captureResult = captureVideoStreams(task.getLiveRoomUrl());
        
        if (!captureResult.isSuccess()) {
            log.error("❌ 重新捕获视频流失败: {}", captureResult.getFailureReason());
            return TranscribeResultVO.builder()
                .success(false)
                .taskId(task.getId().toString())
                .failureReason("捕获视频流失败: " + captureResult.getFailureReason())
                .build();
        }
        
        Map<String, String> qualityUrls = captureResult.getQualityUrls();
        log.info("✅ 捕获到 {} 种画质的视频流", qualityUrls.size());
        
        // 2. 按画质优先级尝试录制（从低到高）
        String[] qualityPriority = {"sd", "hd", "uhd"};
        
        for (String quality : qualityPriority) {
            String streamUrl = qualityUrls.get(quality);
            
            if (streamUrl == null) {
                log.info("⚠️ {}画质流不存在，跳过", quality.toUpperCase());
                continue;
            }
            
            log.info("========== 尝试{}画质录制 ==========", quality.toUpperCase());
            log.info("流地址: {}", streamUrl);
            
            // 更新任务的视频流地址
            task.setVideoStreamUrl(streamUrl);
            
            // 3. 执行录制
            TranscribeResultVO result = executeRecordTask(task);
            
            if (result.getSuccess()) {
                log.info("✅ {}画质录制成功", quality.toUpperCase());
                return result;
                
            } else {
                log.warn("❌ {}画质录制失败: {}", quality.toUpperCase(), result.getFailureReason());
                
                // 4. 智能判断是否继续尝试其他画质
                if (shouldStopRetrying(result.getFailureReason())) {
                    log.info("检测到不适合继续重试的失败原因，停止尝试其他画质");
                    return result;
                }
                
                log.info("失败原因可能是画质问题，继续尝试下一个画质...");
            }
        }
        
        // 5. 所有画质都失败
        log.error("❌ 所有画质录制都失败");
        return TranscribeResultVO.builder()
            .success(false)
            .taskId(task.getId().toString())
            .failureReason("所有画质录制都失败")
            .build();
    }
    
    /**
     * 智能判断是否应该停止重试
     * 某些失败原因无需尝试其他画质
     */
    private boolean shouldStopRetrying(String failureReason) {
        if (failureReason == null) {
            return false;
        }
        
        String reason = failureReason.toLowerCase();
        
        // 以下情况无需重试其他画质
        return reason.contains("直播已关闭") ||           // 直播已结束
               reason.contains("连麦检测") ||             // 连麦状态问题  
               reason.contains("ai质量检测不合格") ||      // 内容质量问题
               reason.contains("网络连接") ||             // 网络问题
               reason.contains("权限") ||                 // 访问权限问题
               reason.contains("404") ||                 // 流地址无效
               reason.contains("403");                   // 访问被禁止
    }
}
```

### 4. 视频质量检测

```java
@Service  
public class VideoQualityCheckService {
    
    /**
     * 完整的视频质量检测
     * 包含技术指标检测和AI内容检测
     */
    public QualityCheckResult performFullQualityCheck(File videoFile) {
        log.info("========== 开始完整视频质量检测 ==========");
        log.info("视频文件: {}", videoFile.getAbsolutePath());
        
        try {
            // 1. 技术质量检测
            TechnicalQualityResult techResult = checkTechnicalQuality(videoFile);
            
            if (!techResult.isQualified()) {
                log.warn("❌ 技术质量检测不合格: {}", techResult.getFailureReason());
                return QualityCheckResult.failed(techResult.getFailureReason());
            }
            
            log.info("✅ 技术质量检测通过");
            
            // 2. AI内容质量检测（如果启用）
            if (systemConfig.isAiQualityCheckEnabled()) {
                AIQualityResult aiResult = performAIQualityCheck(videoFile);
                
                if (!aiResult.isQualified()) {
                    log.warn("❌ AI内容质量检测不合格: {}", aiResult.getFailureReason());
                    return QualityCheckResult.failed("AI质量检测不合格: " + aiResult.getFailureReason());
                }
                
                log.info("✅ AI内容质量检测通过");
            }
            
            log.info("✅ 完整质量检测通过");
            return QualityCheckResult.success("质量检测通过");
            
        } catch (Exception e) {
            log.error("❌ 质量检测异常", e);
            return QualityCheckResult.failed("质量检测异常: " + e.getMessage());
        }
    }
    
    /**
     * 技术质量检测
     * 检测文件大小、分辨率、帧率、时长等技术指标
     */
    private TechnicalQualityResult checkTechnicalQuality(File videoFile) {
        log.info("---------- 技术质量检测 ----------");
        
        try {
            // 1. 文件大小检测
            long fileSizeBytes = videoFile.length();
            double fileSizeMB = fileSizeBytes / (1024.0 * 1024.0);
            
            log.info("视频文件大小: {:.2f} MB", fileSizeMB);
            
            if (fileSizeMB < systemConfig.getMinVideoFileSizeMB()) {
                return TechnicalQualityResult.failed(
                    String.format("文件过小: %.2fMB < %.2fMB", fileSizeMB, systemConfig.getMinVideoFileSizeMB())
                );
            }
            
            // 2. 使用FFprobe检测视频详细信息
            VideoInfo videoInfo = analyzeVideoWithFFprobe(videoFile);
            
            if (videoInfo == null) {
                return TechnicalQualityResult.failed("无法解析视频信息");
            }
            
            log.info("视频分辨率: {}x{}", videoInfo.getWidth(), videoInfo.getHeight());
            log.info("视频帧率: {:.2f} FPS", videoInfo.getFrameRate());
            log.info("视频时长: {:.2f} 秒", videoInfo.getDurationSeconds());
            
            // 3. 分辨率检测（如果启用）
            if (systemConfig.isVideoQualityCheckEnabled()) {
                if (!isResolutionQualified(videoInfo)) {
                    return TechnicalQualityResult.failed(
                        String.format("分辨率不合格: %dx%d < %s", 
                                videoInfo.getWidth(), videoInfo.getHeight(), 
                                systemConfig.getMinVideoQuality())
                    );
                }
            }
            
            // 4. 帧率检测（如果启用）
            if (systemConfig.isVideoFpsCheckEnabled()) {
                if (videoInfo.getFrameRate() < systemConfig.getMinVideoFps()) {
                    return TechnicalQualityResult.failed(
                        String.format("帧率过低: %.2f < %d", 
                                videoInfo.getFrameRate(), systemConfig.getMinVideoFps())
                    );
                }
            }
            
            log.info("✅ 所有技术指标检测通过");
            return TechnicalQualityResult.success();
            
        } catch (Exception e) {
            log.error("技术质量检测异常", e);
            return TechnicalQualityResult.failed("技术检测异常: " + e.getMessage());
        }
    }
    
    /**
     * 使用FFprobe分析视频信息
     */
    private VideoInfo analyzeVideoWithFFprobe(File videoFile) {
        try {
            // 构建FFprobe命令
            List<String> command = Arrays.asList(
                "ffprobe",
                "-v", "quiet",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                videoFile.getAbsolutePath()
            );
            
            ProcessBuilder processBuilder = new ProcessBuilder(command);
            processBuilder.redirectErrorStream(true);
            Process process = processBuilder.start();
            
            // 读取输出
            StringBuilder output = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(process.getInputStream()))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    output.append(line);
                }
            }
            
            int exitCode = process.waitFor();
            if (exitCode != 0) {
                log.error("FFprobe执行失败，退出码: {}", exitCode);
                return null;
            }
            
            // 解析JSON输出
            return parseVideoInfo(output.toString());
            
        } catch (Exception e) {
            log.error("FFprobe分析视频失败", e);
            return null;
        }
    }
}
```

### 5. 并发质量检查

```java
@Service
public class RecordQualityCheckService {
    
    /**
     * 录制过程中的并发质量检查
     * 每隔一定时间检查一次，连续失败则中断录制
     */
    public QualityCheckResult executeFullQualityCheck(LiveSuccess task, long recordStartTime, 
                                                    AtomicBoolean shouldStop) {
        log.info("========== 开始录制质量检查 ==========");
        log.info("任务ID: {}, 检查间隔: {}秒", task.getId(), systemConfig.getQualityCheckIntervalSeconds());
        
        int consecutiveFailures = 0;
        int maxFailures = systemConfig.getMaxConsecutiveFailures();
        long checkInterval = systemConfig.getQualityCheckIntervalSeconds() * 1000L;
        
        try {
            // 等待一个检查间隔后开始首次检查
            Thread.sleep(checkInterval);
            
            while (!shouldStop.get()) {
                log.info("---------- 第{}次质量检查 ----------", consecutiveFailures + 1);
                
                // 1. 截图检查
                ScreenshotResult screenshotResult = takeScreenshot(task);
                
                if (!screenshotResult.isSuccess()) {
                    consecutiveFailures++;
                    log.warn("❌ 截图失败 ({}/{}): {}", 
                            consecutiveFailures, maxFailures, screenshotResult.getFailureReason());
                } else {
                    // 2. AI质量检查
                    AICheckResult aiResult = performAICheck(screenshotResult.getScreenshotFile(), task);
                    
                    if (!aiResult.isQualified()) {
                        consecutiveFailures++;
                        log.warn("❌ AI检查不合格 ({}/{}): {}", 
                                consecutiveFailures, maxFailures, aiResult.getFailureReason());
                    } else {
                        // 检查通过，重置连续失败计数
                        if (consecutiveFailures > 0) {
                            log.info("✅ 质量检查通过，重置失败计数 {} → 0", consecutiveFailures);
                            consecutiveFailures = 0;
                        } else {
                            log.info("✅ 质量检查通过");
                        }
                    }
                }
                
                // 3. 判断是否需要中断录制
                if (consecutiveFailures >= maxFailures) {
                    log.error("❌ 连续{}次质量检查失败，中断录制", consecutiveFailures);
                    shouldStop.set(true);  // 通知录制线程停止
                    
                    return QualityCheckResult.failed(
                        String.format("连续%d次质量检查失败", consecutiveFailures)
                    );
                }
                
                // 4. 等待下次检查
                if (!shouldStop.get()) {
                    Thread.sleep(checkInterval);
                }
            }
            
            // 正常结束（录制完成或被外部中断）
            log.info("质量检查结束，连续失败次数: {}", consecutiveFailures);
            
            if (consecutiveFailures > 0) {
                return QualityCheckResult.failed(
                    String.format("录制结束时有%d次连续失败", consecutiveFailures)
                );
            }
            
            return QualityCheckResult.success("质量检查通过");
            
        } catch (InterruptedException e) {
            log.info("质量检查被中断");
            Thread.currentThread().interrupt();
            return QualityCheckResult.failed("质量检查被中断");
            
        } catch (Exception e) {
            log.error("❌ 质量检查异常", e);
            shouldStop.set(true);  // 出现异常时也要中断录制
            return QualityCheckResult.failed("质量检查异常: " + e.getMessage());
        }
    }
}
```

## 📊 配置参数说明

### FFmpeg录制配置

```yaml
system:
  # 录制基础配置
  record-duration-seconds: 60          # 默认录制时长
  record-video-dir: "data/videos/"     # 视频存储目录
  
  # 质量检查配置
  quality-check-enabled: true          # 是否启用质量检查
  quality-check-interval-seconds: 60   # 检查间隔(秒)
  max-consecutive-failures: 3          # 最大连续失败次数
  
  # 视频质量要求
  min-video-file-size-mb: 10.0        # 最小文件大小(MB)
  video-quality-check-enabled: true    # 是否检查分辨率
  min-video-quality: "720p"            # 最小画质要求
  video-fps-check-enabled: true        # 是否检查帧率
  min-video-fps: 32                    # 最小帧率要求
```

## 🎉 核心优势

### 1. 智能多画质处理
- **渐进式重试**：从低画质到高画质依次尝试
- **智能中断**：根据失败原因判断是否继续重试
- **资源优化**：优先使用低画质减少带宽消耗

### 2. 实时质量监控
- **并发检查**：录制和质量检查同时进行
- **连续失败检测**：避免录制无效内容
- **可中断录制**：支持外部信号中断录制

### 3. 完善的质量保证
- **技术指标检测**：文件大小、分辨率、帧率、时长
- **内容质量检测**：AI检测、连麦状态、截图分析
- **多层次验证**：录制前、录制中、录制后全程检测

### 4. 企业级稳定性
- **进程管理**：完善的FFmpeg进程控制和监控
- **异常处理**：各种异常情况的处理和恢复
- **资源清理**：确保进程和文件资源正确释放

## 💡 最佳实践

### 1. FFmpeg参数优化
```java
// 平衡编码速度和质量
"-preset", "medium"     // 编码速度：ultrafast < fast < medium < slow
"-crf", "23"           // 视频质量：18(高质量) - 28(低质量)

// Web播放优化  
"-movflags", "faststart"  // moov atom移到文件开头，支持流式播放
```

### 2. 录制监控策略
- **超时控制**：录制时长 + 30秒容错时间
- **进度监控**：每10秒输出录制进度
- **中断响应**：每秒检查中断信号

### 3. 质量检查时机
- **首次检查延迟**：录制开始后60秒再进行首次检查
- **检查间隔**：60-120秒间隔，平衡及时性和性能
- **失败阈值**：连续3次失败中断，避免浪费资源

### 4. 多画质选择策略
```java
// 画质优先级：sd → hd → uhd
// 优点：
// 1. 优先保证成功率（低画质稳定性更好）
// 2. 节省带宽和存储空间  
// 3. 降低服务器压力
```

## 🔗 扩展方向

- **GPU加速**：使用NVENC等硬件编码器提升性能
- **自适应码率**：根据网络状况动态调整录制参数
- **分片录制**：支持长视频分片录制和合并
- **实时转码**：录制同时进行多格式转码
- **流媒体推送**：支持录制的同时推送到CDN

---

> **总结**：该FFmpeg视频处理集成系统通过多画质重试、实时质量监控、并发检查等技术，实现了高可靠性、高质量的视频流录制解决方案，有效解决了直播录制中的稳定性和质量控制问题。
