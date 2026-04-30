---
title: AI漫画视频生成全链路业务设计
category: 项目经验
direction: AI项目
project: AI-Comic-Video
tags:
  - AI工作流
  - 业务流程
  - 数据模型
  - 业务规则
  - 状态管理
scenes:
  - AI视频生成全链路
  - 小说转漫画视频
  - 多步AI工作流编排
pitfalls:
  - AI响应格式不一致
  - 长时间视频生成任务中断恢复
created: 2026-04-09
complexity: ⭐⭐⭐⭐
capabilities:
  - AI视频生成全链路
  - 小说转漫画视频
---
# AI漫画视频生成全链路业务设计

## 📖 业务背景

基于真实生产项目的AI漫画视频生成系统，将小说文本转换为完整的漫画视频。整个业务链路涉及文本处理、AI推理、图片生成、视频合成等9个核心环节，需要处理多AI服务协调、长时间任务管理、状态跟踪等复杂业务场景。

**项目规模：** Spring Boot + H2数据库 + 多AI服务集成
**业务复杂度：** 9步工作流程，15个数据表，3个AI服务商
**关键挑战：** AI服务稳定性、任务状态管理、用户体验优化

## 🔄 核心业务流程

### 完整业务链路设计

```
原始小说 → 剧本转换 → 预设提取 → 推理项目 → 分镜生成 → 动词推理 → 图片生成 → 视频生成 → 剪映导出
    ↓          ↓          ↓          ↓          ↓          ↓          ↓          ↓          ↓
  WorkInfo  WorkInfo  PresetData  Project  Storyboard  Inference  ImageGen  VideoGen   Export
   (文件)    (剧本)    (人物场景)  (创建)    (AI生成)   (AI推理)   (AI图片)   (AI视频)   (本地)
```

### 业务流程分析

#### 阶段1：内容准备（文本处理）
```java
// 业务规则：文本分组处理
public class ContentPreparation {
    // 约束：单组最大8000字符，避免AI上下文溢出
    private static final int MAX_GROUP_SIZE = 8000;
    
    // 业务逻辑：智能分组保持完整性
    private List<String> groupText(String originalText) {
        // 按段落分组，保持语义完整性
        // 处理边界情况：超长段落截断处理
    }
    
    // 并发限制：最多5个分组并发处理
    private static final int MAX_CONCURRENT_GROUPS = 5;
}
```

#### 阶段2：AI推理协调（多服务集成）
```java
// 业务模型：AI服务选择策略
public enum AIServiceType {
    GEMINI(1, "文本生成、图片生成"),
    SORA2(2, "视频生成"), 
    JIMENG(3, "图片生成、视频生成");
    
    // 业务规则：根据任务类型和用户配置选择AI服务
}
```

#### 阶段3：状态流转管理（任务编排）
```java
// 任务状态设计
public enum TaskStatus {
    PENDING("待处理"),
    RUNNING("执行中"), 
    POLLING("轮询中"),  // AI任务特有状态
    COMPLETED("已完成"),
    FAILED("失败");
}
```

## 📊 数据模型设计

### 核心实体关系

```sql
-- 作品表：业务起点
CREATE TABLE work_info (
    work_id BIGINT PRIMARY KEY,
    work_name VARCHAR(255) NOT NULL,
    original_text TEXT,           -- 原始小说文本
    script TEXT,                  -- AI转换后的剧本
    ai_type INTEGER DEFAULT 1,    -- AI服务类型选择
    created_at TIMESTAMP,
    updated_at TIMESTAMP
);

-- 推理项目表：业务核心
CREATE TABLE inference_project (
    id BIGINT PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,     -- UUID项目ID
    project_name VARCHAR(255),
    work_id BIGINT,                      -- 关联作品
    storyboard_id BIGINT,                -- 分镜序号
    script_text TEXT,                    -- 分镜剧本
    dynamic_description TEXT,            -- AI推理的动作描述  
    character_ids VARCHAR(500),          -- 关联人物ID列表
    scene_ids VARCHAR(500),              -- 关联场景ID列表
    image_url VARCHAR(500),              -- 生成的图片路径
    selected_image_url VARCHAR(500),     -- 用户选择的图片
    video_file_path VARCHAR(500),        -- 生成的视频路径
    selected_video_path VARCHAR(500),    -- 用户选择的视频
    FOREIGN KEY (work_id) REFERENCES work_info(work_id) ON DELETE CASCADE
);

-- 视频生成进度表：状态跟踪
CREATE TABLE video_generation_progress (
    id BIGINT PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    storyboard_id BIGINT,
    task_id VARCHAR(100),                -- AI任务ID
    task_status VARCHAR(20),             -- 任务状态
    video_download_url VARCHAR(500),     -- AI返回的下载链接
    video_storage_path VARCHAR(500),     -- 本地存储路径
    progress_percentage INTEGER DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMP,
    updated_at TIMESTAMP
);
```

### 数据关联设计考虑

**外键级联删除策略：**
```sql
-- 业务规则：删除作品时清理所有关联数据
FOREIGN KEY (work_id) REFERENCES work_info(work_id) ON DELETE CASCADE
```

**数据完整性约束：**
- 项目ID使用UUID避免冲突
- 分镜ID使用有序整数便于排序和插入
- JSON字段存储人物/场景ID列表保持关联灵活性

## 🎯 业务规则与边界条件

### 分镜管理业务规则

#### 分镜插入与重排序
```java
@Transactional(rollbackFor = Exception.class)
public InferenceProject insertStoryboard(InferenceProject newStoryboard, 
                                        Long insertAfterStoryboardId, 
                                        String filePath) {
    // 业务规则1：在指定分镜后插入新分镜
    // 业务规则2：重新编排后续分镜的storyboard_id
    // 业务规则3：同时更新本地文件系统
    
    // 查询需要重排的分镜（ID > insertAfterStoryboardId）
    List<InferenceProject> toReorder = queryStoryboardsAfter(projectId, insertAfterStoryboardId);
    
    // 从后往前更新ID，避免唯一索引冲突
    for (int i = toReorder.size() - 1; i >= 0; i--) {
        InferenceProject project = toReorder.get(i);
        Long newStoryboardId = project.getStoryboardId() + 1;
        updateStoryboardId(project.getId(), newStoryboardId);
    }
    
    // 插入新分镜
    newStoryboard.setStoryboardId(insertAfterStoryboardId + 1);
    save(newStoryboard);
    
    // 同步文件系统
    updateStoryboardFile(projectId, filePath);
}
```

#### 人物场景绑定规则
```java
// 业务约束：人物必须有binname才能生成视频
public Map<String, Object> checkCharactersBinname(String projectId) {
    // 查询项目关联的所有人物
    List<PresetCharacter> characters = getCharactersByProjectId(projectId);
    
    // 检查binname绑定情况
    List<Long> missingBinnameIds = characters.stream()
        .filter(character -> character.getBinname() == null || character.getBinname().trim().isEmpty())
        .map(PresetCharacter::getCharacterId)
        .collect(Collectors.toList());
    
    return Map.of(
        "allHaveBinname", missingBinnameIds.isEmpty(),
        "missingCharacterIds", missingBinnameIds
    );
}
```

### AI服务调用边界条件

#### 并发控制与限流处理
```java
// 边界条件：AI服务并发限制
private static final int MAX_CONCURRENT_AI_REQUESTS = 5;

// 边界条件：单次文本长度限制
private static final int MAX_TEXT_LENGTH = 8000;

// 边界条件：AI限流错误处理
public BatchProcessResult<InferenceProject> inferDynamicDescription(String projectId, 
                                                                   UserSettingsDTO userSettings) {
    try {
        // 分批处理，控制并发
        List<List<InferenceProject>> batches = partitionList(projects, MAX_CONCURRENT_AI_REQUESTS);
        
        for (List<InferenceProject> batch : batches) {
            // 并发处理单批次
            List<CompletableFuture<InferenceProject>> futures = batch.stream()
                .map(project -> CompletableFuture.supplyAsync(() -> {
                    return callAIService(project, userSettings);
                }, dynamicInferenceExecutor))
                .collect(Collectors.toList());
        }
    } catch (RuntimeException e) {
        // 特殊处理：AI限流错误
        if (e.getMessage() != null && e.getMessage().contains("限流")) {
            return handleRateLimitError(projectId);
        }
        throw e;
    }
}
```

### 视频生成依赖检查
```java
// 业务规则：视频生成前置条件检查
public ProjectImageCheckResultDTO checkProjectImages(String projectId) {
    // 检查1：所有人物是否有图片或角色库绑定
    List<PresetCharacter> charactersWithoutImages = characters.stream()
        .filter(character -> !hasImageOrLibrary(character))
        .collect(Collectors.toList());
    
    // 检查2：所有场景是否有图片绑定  
    List<PresetScene> scenesWithoutImages = scenes.stream()
        .filter(scene -> scene.getSceneImageUrl() == null || scene.getSceneImageUrl().trim().isEmpty())
        .collect(Collectors.toList());
    
    // 检查3：前一分镜是否有选中图片（多帧图视频需要）
    boolean previousStoryboardHasImage = checkPreviousStoryboardImage(projectId, storyboardId);
    
    return ProjectImageCheckResultDTO.builder()
        .missingCharacterImages(charactersWithoutImages)
        .missingSceneImages(scenesWithoutImages)
        .allImagesReady(charactersWithoutImages.isEmpty() && scenesWithoutImages.isEmpty())
        .build();
}
```

## 🔧 实际遇到的问题与解决方案

### 问题1：AI响应格式不一致

**问题描述：** 不同AI服务返回格式差异，部分返回JSON，部分返回纯文本

**解决方案：**
```java
// 统一AI响应解析策略
public String parseAIResponse(String rawResponse) {
    String cleanedResult = rawResponse.trim();
    
    try {
        // 尝试解析JSON格式
        JsonNode jsonNode = objectMapper.readTree(cleanedResult);
        if (jsonNode.has("script")) {
            return jsonNode.get("script").asText();
        }
        if (jsonNode.has("content")) {
            return jsonNode.get("content").asText();
        }
    } catch (Exception e) {
        // JSON解析失败，使用原始文本
        log.debug("AI响应非JSON格式，使用原始文本");
    }
    
    return cleanedResult;
}
```

### 问题2：长时间任务中断恢复

**问题描述：** 视频生成可能需要20分钟以上，用户关闭页面后无法获取结果

**解决方案：**
```java
// WebSocket + 任务持久化机制
@Async("asyncVideoGenerateExecutor")
public void generateMultiFrameVideosAsync(String projectId, UserSettingsDTO userSettings, 
                                        String taskId, boolean isRegenerate) {
    try {
        // 1. 保存任务开始状态
        saveTaskStatus(taskId, "STARTED", projectId);
        
        // 2. 执行长时间任务
        List<VideoGenerationProgress> results = processVideoGeneration(projectId, userSettings);
        
        // 3. 实时推送进度
        webSocketService.sendProgress(projectId, taskId, progress);
        
        // 4. 保存最终结果
        saveTaskStatus(taskId, "COMPLETED", projectId);
        
    } catch (Exception e) {
        // 5. 错误状态持久化
        saveTaskStatus(taskId, "FAILED", projectId, e.getMessage());
        webSocketService.sendError(projectId, taskId, e.getMessage());
    }
}
```

### 问题3：文件路径跨平台兼容性

**问题描述：** Windows和Mac文件路径分隔符不同，导致文件访问失败

**解决方案：**
```java
// 跨平台路径处理
public class PathUtil {
    public static String getDefaultDbPath() {
        String os = System.getProperty("os.name").toLowerCase();
        if (os.contains("win")) {
            return "C:/创维文漫/db/cartoon";
        } else {
            return System.getProperty("user.home") + "/创维文漫/db/cartoon";
        }
    }
    
    public static String buildProjectPath(String basePath, String projectName) {
        // 使用 File.separator 确保跨平台兼容
        return basePath + File.separator + projectName;
    }
    
    public static void ensureParentDirectoryExists(String filePath) {
        File file = new File(filePath);
        File parentDir = file.getParentFile();
        if (parentDir != null && !parentDir.exists()) {
            parentDir.mkdirs();
        }
    }
}
```

### 问题4：SCENE编号重排序

**问题描述：** AI生成的剧本SCENE编号不连续，影响后续分镜处理

**解决方案：**
```java
// SCENE编号标准化处理
private String standardizeSceneNumbers(List<String> groupResults) {
    StringBuilder mergedScript = new StringBuilder();
    int currentSceneNumber = 1;
    Pattern scenePattern = Pattern.compile("### SCENE (\\d+)", Pattern.CASE_INSENSITIVE);
    
    for (String groupResult : groupResults) {
        // 重新编号SCENE
        Matcher matcher = scenePattern.matcher(groupResult);
        StringBuffer sb = new StringBuffer();
        while (matcher.find()) {
            matcher.appendReplacement(sb, "### SCENE " + currentSceneNumber);
            currentSceneNumber++;
        }
        matcher.appendTail(sb);
        
        // 合并到总结果
        if (mergedScript.length() > 0) {
            mergedScript.append("\n\n");
        }
        mergedScript.append(sb.toString());
    }
    
    return mergedScript.toString();
}
```

## 📈 业务价值与效果

### 业务指标
- **处理效率：** 单部小说（5-10万字）→完整视频，处理时间 2-4小时
- **成功率：** AI服务稳定性优化后，整体流程成功率达到85%以上  
- **用户体验：** WebSocket实时进度推送，任务中断恢复机制
- **扩展性：** 支持多AI服务商，可根据成本和质量需求灵活切换

### 架构优势
- **业务清晰：** 9步流程分工明确，每步都有明确的输入输出
- **数据完整：** 完整的状态跟踪，支持断点续传和错误恢复
- **扩展友好：** 插件化AI服务，新增服务商只需实现统一接口

## 🎯 最佳实践总结

### 业务设计原则
1. **状态驱动：** 每个环节都有明确的状态定义和流转规则
2. **异步优先：** 长时间任务全部异步处理，避免阻塞用户操作
3. **容错设计：** 每个AI调用都有重试机制和降级方案
4. **用户体验：** 实时进度反馈，支持任务暂停和恢复

### 数据模型设计
1. **关联清晰：** 外键级联删除，保证数据一致性
2. **扩展灵活：** JSON字段存储变长关联，适应业务变化  
3. **索引合理：** 基于查询模式设计索引，优化性能

### 错误处理策略
1. **分层处理：** API层、服务层、AI层各自处理对应错误
2. **用户友好：** 将技术错误转换为用户可理解的提示
3. **可恢复：** 关键节点保存状态，支持从失败点重新开始

这套业务设计已在生产环境稳定运行，可直接用于类似的AI内容生成项目。
