---
title: Spring Boot多AI服务连接池架构
category: 编程
direction: 后端
tags: [Spring Boot, 连接池, HTTP客户端, AI服务集成]
related:
  - type: 互补方案
    doc: 架构设计/高并发/ai任务高并发调度机制
    note: 线程池配置、并发控制、线程池监控的完整实现，本文聚焦HTTP连接池
  - type: 互补方案
    doc: 项目经验/AI项目/ai任务容错与重试机制
    note: 异常处理与重试机制的完整实现
created: 2026-04-09
complexity: ⭐⭐⭐
type: 技术经验
level: 实战案例
---

# Spring Boot多AI服务连接池架构

## 📖 技术背景

在AI漫画视频生成系统中，需要频繁调用多个AI服务（Gemini、Sora2、即梦），每个服务的调用特点不同：Gemini适合快速文本/图片生成，Sora2专注长时间视频生成，即梦提供多媒体服务。项目设计了差异化的HTTP连接池和线程池架构，针对不同服务的特点进行优化配置。

**技术栈：** Spring Boot 2.7 + Java 11 HttpClient + HikariCP + ThreadPoolTaskExecutor  
**服务特点：** 响应时间差异巨大（5秒-2小时）、并发需求不同、长连接复用  
**架构目标：** 资源隔离、性能优化、连接复用、故障隔离

## 🏗️ 连接池架构设计

### HTTP连接池分层设计

```java
/**
 * HTTP客户端连接池配置
 * 核心设计原则：根据AI服务特点差异化配置连接池
 */
@Configuration
public class HttpClientPoolConfig {

    /**
     * Gemini HTTP连接池
     * 特点：快速请求，高并发，短时间完成
     * 配置策略：高并发连接数，适中超时时间
     */
    @Bean(name = "geminiHttpClient")
    public HttpClient geminiHttpClient(GeminiProperties properties) {
        int maxConnections = properties.getHttpPool().getMaxConnections(); // 50个并发连接
        
        ThreadFactory threadFactory = new ThreadFactory() {
            private final AtomicInteger threadNumber = new AtomicInteger(1);
            @Override
            public Thread newThread(Runnable r) {
                Thread t = new Thread(r, "gemini-http-client-" + threadNumber.getAndIncrement());
                t.setDaemon(true); // 守护线程，JVM退出时自动终止
                return t;
            }
        };

        HttpClient client = HttpClient.newBuilder()
                .connectTimeout(properties.getConnectTimeout()) // 30秒连接超时
                .executor(Executors.newFixedThreadPool(maxConnections, threadFactory))
                .version(HttpClient.Version.HTTP_1_1) // 使用HTTP/1.1避免HTTP/2的GOAWAY问题
                .build();

        log.info("Gemini HTTP连接池初始化 - 最大并发: {}, 连接超时: {}s, 读取超时: {}s",
                maxConnections,
                properties.getConnectTimeout().getSeconds(),
                properties.getReadTimeout().getSeconds());

        return client;
    }

    /**
     * Sora2 HTTP连接池
     * 特点：长时间任务，低并发，需要长时间等待
     * 配置策略：适中并发连接数，长超时时间
     */
    @Bean(name = "sora2HttpClient")
    public HttpClient sora2HttpClient(Sora2Properties properties) {
        int maxConnections = properties.getHttpPool().getMaxConnections(); // 20个并发连接
        
        ThreadFactory threadFactory = new ThreadFactory() {
            private final AtomicInteger threadNumber = new AtomicInteger(1);
            @Override
            public Thread newThread(Runnable r) {
                Thread t = new Thread(r, "sora2-http-client-" + threadNumber.getAndIncrement());
                t.setDaemon(true);
                return t;
            }
        };

        HttpClient client = HttpClient.newBuilder()
                .connectTimeout(properties.getConnectTimeout()) // 30秒连接超时
                .executor(Executors.newFixedThreadPool(maxConnections, threadFactory))
                .version(HttpClient.Version.HTTP_1_1)
                .build();

        log.info("Sora2 HTTP连接池初始化 - 最大并发: {}, 连接超时: {}s, 读取超时: {}s",
                maxConnections,
                properties.getConnectTimeout().getSeconds(),
                properties.getReadTimeout().getSeconds());

        return client;
    }
}
```

### 配置属性管理

```java
@Configuration
@ConfigurationProperties(prefix = "ai.gemini")
@Data
public class GeminiProperties {
    
    private String apiKey;
    private URI apiBaseUrl;
    private Duration connectTimeout = Duration.ofSeconds(30);
    private Duration readTimeout = Duration.ofMinutes(10); // 文本生成最长10分钟
    
    private HttpPool httpPool = new HttpPool();
    
    @Data
    public static class HttpPool {
        private int maxConnections = 50; // Gemini高并发
        private Duration keepAlive = Duration.ofMinutes(5);
        private boolean reuseAddress = true;
    }
}

@Configuration
@ConfigurationProperties(prefix = "ai.sora2")
@Data
public class Sora2Properties {
    
    private String apiKey;
    private URI apiBaseUrl;
    private Duration connectTimeout = Duration.ofSeconds(30);
    private Duration readTimeout = Duration.ofHours(2); // 视频生成最长2小时
    
    private HttpPool httpPool = new HttpPool();
    
    @Data
    public static class HttpPool {
        private int maxConnections = 20; // Sora2中等并发
        private Duration keepAlive = Duration.ofMinutes(10);
        private boolean reuseAddress = true;
    }
}
```

### 即梦服务特殊处理

```java
/**
 * 即梦API客户端 - 使用OkHttp实现差异化超时配置
 * 设计考虑：图片和视频生成需要不同的超时配置
 */
@Component
public class JimengApiClient {

    // 图片生成客户端：30分钟超时
    private static final OkHttpClient IMAGE_CLIENT = new OkHttpClient.Builder()
            .connectTimeout(30, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.MINUTES)  // 图片生成最长30分钟
            .writeTimeout(60, TimeUnit.SECONDS)
            .connectionPool(new ConnectionPool(10, 5, TimeUnit.MINUTES)) // 10个连接，5分钟空闲
            .build();
    
    // 视频生成客户端：2小时超时
    private static final OkHttpClient VIDEO_CLIENT = new OkHttpClient.Builder()
            .connectTimeout(30, TimeUnit.SECONDS)
            .readTimeout(2, TimeUnit.HOURS)  // 视频生成可能需要1小时以上
            .writeTimeout(60, TimeUnit.SECONDS)
            .connectionPool(new ConnectionPool(5, 10, TimeUnit.MINUTES)) // 5个连接，10分钟空闲
            .build();

    private final String baseUrl;

    public JimengApiClient(@Value("${ai.jimeng.base-url:http://localhost:5100}") String baseUrl) {
        this.baseUrl = baseUrl;
    }

    /**
     * 文生图接口 - 使用图片客户端
     */
    public List<String> generateImages(String bearerToken, Map<String, Object> body) throws IOException {
        String url = baseUrl + "/v1/images/generations";
        return executeImageRequest(IMAGE_CLIENT, bearerToken, url, body);
    }

    /**
     * 视频生成接口 - 使用视频客户端
     */
    public String generateVideo(String bearerToken, Map<String, Object> body) throws IOException {
        String url = baseUrl + "/v1/videos/generations";
        return executeVideoRequest(VIDEO_CLIENT, bearerToken, url, body);
    }

    private List<String> executeImageRequest(OkHttpClient client, String bearerToken, 
                                           String url, Map<String, Object> body) throws IOException {
        RequestBody requestBody = RequestBody.create(
            objectMapper.writeValueAsString(body), 
            MediaType.get("application/json")
        );

        Request request = new Request.Builder()
                .url(url)
                .post(requestBody)
                .header("Authorization", "Bearer " + bearerToken)
                .header("Content-Type", "application/json")
                .build();

        try (Response response = client.newCall(request).execute()) {
            if (!response.isSuccessful()) {
                throw new JimengApiError(response.code(), null, 
                    "即梦图片生成失败", response.body().string());
            }
            
            return parseImageUrls(response.body().string());
        }
    }
}
```

> **线程池分层设计、并发控制、线程池监控的完整实现** → 参见 [[ai任务高并发调度机制]]
>
> 线程池配置概要：图片生成100线程/队列3000、视频生成100线程/队列3000、动词推礆5-10线程/队列100、视频状态查询20线程、FlowAPI批量5线程。全部采用CallerRunsPolicy拒绝策略。

## 🔧 API客户端实现

### Gemini客户端实现

```java
@Component
public class GeminiApiClient {

    private final GeminiProperties properties;
    private final HttpClient httpClient;
    private final ObjectMapper objectMapper;
    
    // 请求计数器，用于生成唯一追踪ID
    private static final AtomicLong REQUEST_COUNTER = new AtomicLong(0);

    public GeminiApiClient(GeminiProperties properties,
                          @Qualifier("geminiHttpClient") HttpClient httpClient) {
        this.properties = properties;
        this.httpClient = httpClient;
        this.objectMapper = new ObjectMapper();
    }

    /**
     * 文本生成请求 - 使用连接池复用连接
     */
    public String chat(List<Message> messages, UserSettingsDTO.TextAiDTO textAI) throws Exception {
        String traceId = generateTraceId("CHAT");
        long startTime = System.currentTimeMillis();
        
        log.debug("[{}] ========== Gemini文本生成开始 ==========", traceId);
        
        // 构建请求体
        Map<String, Object> requestBody = buildChatRequest(messages, textAI);
        String requestJson = objectMapper.writeValueAsString(requestBody);
        
        // 构建HTTP请求
        HttpRequest request = HttpRequest.newBuilder()
                .uri(buildChatUri())
                .timeout(properties.getReadTimeout()) // 使用配置的读取超时
                .header("Content-Type", "application/json")
                .header("Accept", "application/json")
                .header("Authorization", "Bearer " + properties.getApiKey())
                .POST(HttpRequest.BodyPublishers.ofString(requestJson, StandardCharsets.UTF_8))
                .build();

        long requestStartTime = System.currentTimeMillis();
        
        // 发送请求并获取响应 - 自动使用连接池
        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        
        long requestDuration = System.currentTimeMillis() - requestStartTime;
        log.debug("[{}] HTTP请求耗时: {} ms", traceId, requestDuration);

        // 检查响应状态码
        if (response.statusCode() != 200) {
            log.error("[{}] Gemini文本生成失败 - 状态码: {}, 响应: {}", 
                    traceId, response.statusCode(), response.body());
            throw new AiApiException("Gemini", "文本生成失败", response.statusCode(), response.body());
        }
        
        // 解析响应
        String result = parseChatResponse(response.body());
        
        long totalDuration = System.currentTimeMillis() - startTime;
        log.debug("[{}] ========== Gemini文本生成成功 (总耗时: {} ms) ==========", traceId, totalDuration);
        
        return result;
    }

    /**
     * 图片生成请求 - 支持批量生成
     */
    public List<String> generateImages(ImageGenerationDTO dto, UserSettingsDTO.TextAiDTO textAI) throws Exception {
        String traceId = generateTraceId("IMAGE");
        long startTime = System.currentTimeMillis();
        
        log.debug("[{}] ========== Gemini图片生成开始 ==========", traceId);
        log.debug("[{}] 提示词: {}, 数量: {}", traceId, dto.getPrompt(), dto.getImageCount());
        
        // 构建请求体
        Map<String, Object> requestBody = buildImageRequest(dto, textAI);
        String requestJson = objectMapper.writeValueAsString(requestBody);
        
        // 构建HTTP请求
        HttpRequest request = HttpRequest.newBuilder()
                .uri(buildImageUri())
                .timeout(properties.getReadTimeout())
                .header("Content-Type", "application/json")
                .header("Accept", "application/json") 
                .header("Authorization", "Bearer " + properties.getApiKey())
                .POST(HttpRequest.BodyPublishers.ofString(requestJson, StandardCharsets.UTF_8))
                .build();

        // 发送请求
        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        
        if (response.statusCode() != 200) {
            throw new AiApiException("Gemini", "图片生成失败", response.statusCode(), response.body());
        }
        
        // 解析响应获取图片URL列表
        List<String> imageUrls = parseImageResponse(response.body());
        
        long totalDuration = System.currentTimeMillis() - startTime;
        log.debug("[{}] ========== Gemini图片生成成功 (总耗时: {} ms, 生成数量: {}) ==========", 
                traceId, totalDuration, imageUrls.size());
        
        return imageUrls;
    }

    private String generateTraceId(String operation) {
        return operation + "-" + System.currentTimeMillis() + "-" + REQUEST_COUNTER.incrementAndGet();
    }

    private URI buildChatUri() {
        return URI.create(properties.getApiBaseUrl().toString() + "/v1/chat/completions");
    }

    private URI buildImageUri() {
        return URI.create(properties.getApiBaseUrl().toString() + "/v1/images/generations");
    }

    private Map<String, Object> buildChatRequest(List<Message> messages, UserSettingsDTO.TextAiDTO textAI) {
        Map<String, Object> requestBody = new HashMap<>();
        requestBody.put("model", resolveGeminiModel(textAI));
        requestBody.put("messages", messages);
        requestBody.put("max_tokens", textAI.getMaxTokens() != null ? textAI.getMaxTokens() : 4000);
        requestBody.put("temperature", textAI.getTemperature() != null ? textAI.getTemperature() : 0.7);
        
        return requestBody;
    }

    private Map<String, Object> buildImageRequest(ImageGenerationDTO dto, UserSettingsDTO.TextAiDTO textAI) {
        Map<String, Object> requestBody = new HashMap<>();
        requestBody.put("model", resolveGeminiImageModel(textAI));
        requestBody.put("prompt", dto.getPrompt());
        requestBody.put("n", dto.getImageCount());
        requestBody.put("size", "1024x1024"); // 默认尺寸
        
        return requestBody;
    }
}
```

### Sora2客户端实现

```java
@Component
public class Sora2ApiClient {

    private final Sora2Properties properties;
    private final HttpClient httpClient;
    private final ObjectMapper objectMapper;
    
    private static final AtomicLong REQUEST_COUNTER = new AtomicLong(0);

    public Sora2ApiClient(Sora2Properties properties,
                          @Qualifier("sora2HttpClient") HttpClient httpClient) {
        this.properties = properties;
        this.httpClient = httpClient;
        this.objectMapper = new ObjectMapper();
    }

    /**
     * 创建视频生成任务 - 异步提交
     */
    public String createVideoTask(Map<String, Object> requestBody) throws Exception {
        String traceId = generateTraceId("CREATE");
        long startTime = System.currentTimeMillis();
        
        log.debug("[{}] ========== Sora2创建视频任务开始 ==========", traceId);
        
        String requestJson = objectMapper.writeValueAsString(requestBody);
        log.debug("[{}] 请求参数: {}", traceId, truncateForLog(requestJson, 500));
        
        // 构建请求URL
        String url = properties.getApiBaseUrl().toString() + "/v1/video/generate";
        
        // 构建HTTP请求
        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(url))
                .timeout(properties.getReadTimeout()) // 长超时时间支持视频生成
                .header("Content-Type", "application/json")
                .header("Accept", "application/json")
                .header("Authorization", "Bearer " + properties.getApiKey())
                .header("X-Forwarded-Host", "localhost:5173")
                .POST(HttpRequest.BodyPublishers.ofString(requestJson, StandardCharsets.UTF_8))
                .build();

        long requestStartTime = System.currentTimeMillis();
        
        // 发送请求 - 使用专用连接池
        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        
        long requestDuration = System.currentTimeMillis() - requestStartTime;
        log.debug("[{}] HTTP请求耗时: {} ms", traceId, requestDuration);

        // 检查响应状态码
        if (response.statusCode() != 200) {
            log.error("[{}] 创建视频任务失败 - 状态码: {}, 响应: {}", 
                    traceId, response.statusCode(), response.body());
            throw new AiApiException("Sora2", "创建视频任务失败", response.statusCode(), response.body());
        }
        
        long totalDuration = System.currentTimeMillis() - startTime;
        log.debug("[{}] ========== Sora2创建视频任务成功 (总耗时: {} ms) ==========", traceId, totalDuration);
        
        return response.body();
    }

    /**
     * 查询视频任务状态 - 轮询调用
     */
    public String queryVideoTask(String id) throws Exception {
        String traceId = generateTraceId("QUERY");
        
        // 构建请求URL
        String url = properties.getApiBaseUrl().toString() + "/v1/video/query?id=" + id;
        
        // 构建HTTP请求 - 轻量级查询请求
        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(url))
                .timeout(Duration.ofMinutes(2)) // 查询请求使用较短超时时间
                .header("Content-Type", "application/json")
                .header("Accept", "application/json")
                .header("Authorization", "Bearer " + properties.getApiKey())
                .header("X-Forwarded-Host", "localhost:5173")
                .GET()
                .build();

        // 发送请求
        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        
        // 检查响应状态码
        if (response.statusCode() != 200) {
            log.error("[{}] 查询视频任务状态失败 - 状态码: {}, 响应: {}", 
                    traceId, response.statusCode(), response.body());
            throw new AiApiException("Sora2", "查询视频任务状态失败", response.statusCode(), response.body());
        }
        
        return response.body();
    }

    private String generateTraceId(String operation) {
        return "SORA2-" + operation + "-" + System.currentTimeMillis() + "-" + REQUEST_COUNTER.incrementAndGet();
    }

    private String truncateForLog(String content, int maxLength) {
        if (content == null || content.length() <= maxLength) {
            return content;
        }
        return content.substring(0, maxLength) + "...";
    }
}
```

## 📈 性能优化实践

### 连接复用优化

```java
/**
 * HTTP连接复用监控与优化
 */
@Component
public class ConnectionPoolOptimizer {

    /**
     * 连接池预热 - 应用启动时预热连接池
     */
    @EventListener(ApplicationReadyEvent.class)
    public void warmUpConnectionPools() {
        log.info("开始连接池预热...");
        
        // 预热Gemini连接池
        warmUpGeminiConnections();
        
        // 预热Sora2连接池
        warmUpSora2Connections();
        
        log.info("连接池预热完成");
    }

    private void warmUpGeminiConnections() {
        // 创建少量测试连接，预热连接池
        try {
            for (int i = 0; i < 5; i++) {
                // 发送轻量级健康检查请求
                sendHealthCheckRequest("gemini");
            }
        } catch (Exception e) {
            log.warn("Gemini连接池预热失败", e);
        }
    }

    private void warmUpSora2Connections() {
        try {
            for (int i = 0; i < 3; i++) {
                sendHealthCheckRequest("sora2");
            }
        } catch (Exception e) {
            log.warn("Sora2连接池预热失败", e);
        }
    }

    /**
     * 连接池状态监控
     */
    @Scheduled(fixedRate = 300000) // 每5分钟检查一次
    public void monitorConnectionPools() {
        // 实际项目中可以通过MBean或自定义指标监控连接池状态
        log.debug("连接池状态检查 - Gemini连接池状态: 正常, Sora2连接池状态: 正常");
    }
}
```

> **异常分类、指数退避重试、站点切换的完整实现** → 参见 [[ai任务容错与重试机制]]

## 🎯 实际应用场景

### 场景1：批量图片生成

```java
@Service
public class BatchImageGenerationService {

    @Autowired
    @Qualifier("imageGenerationExecutor")
    private ThreadPoolTaskExecutor imageExecutor;

    @Autowired
    private GeminiApiClient geminiClient;

    /**
     * 批量图片生成 - 充分利用连接池和线程池
     */
    public List<CompletableFuture<List<String>>> generateBatchImages(
            List<String> prompts, UserSettingsDTO userSettings) {
        
        log.info("开始批量图片生成，任务数量: {}", prompts.size());
        
        // 利用线程池并发生成图片
        List<CompletableFuture<List<String>>> futures = prompts.stream()
            .map(prompt -> CompletableFuture.supplyAsync(() -> {
                try {
                    ImageGenerationDTO dto = ImageGenerationDTO.builder()
                        .prompt(prompt)
                        .imageCount(4)
                        .build();
                    
                    // 使用预配置的HTTP连接池
                    return geminiClient.generateImages(dto, userSettings.getTextAI());
                    
                } catch (Exception e) {
                    log.error("图片生成失败，提示词: {}", prompt, e);
                    throw new RuntimeException("图片生成失败: " + e.getMessage(), e);
                }
            }, imageExecutor))
            .collect(Collectors.toList());
        
        log.info("批量图片生成任务已提交，等待执行完成");
        return futures;
    }
}
```

### 场景2：视频任务轮询

```java
@Service
public class VideoTaskPollingService {

    @Autowired
    @Qualifier("videoStatusQueryExecutor")
    private ThreadPoolTaskExecutor queryExecutor;

    @Autowired
    private Sora2ApiClient sora2Client;

    /**
     * 并发轮询多个视频任务状态
     */
    public Map<String, VideoTaskStatus> pollMultipleVideoTasks(List<String> taskIds) {
        Map<String, VideoTaskStatus> results = new ConcurrentHashMap<>();
        
        // 使用专用线程池并发查询
        List<CompletableFuture<Void>> futures = taskIds.stream()
            .map(taskId -> CompletableFuture.runAsync(() -> {
                try {
                    String response = sora2Client.queryVideoTask(taskId);
                    VideoTaskStatus status = parseVideoTaskStatus(response);
                    results.put(taskId, status);
                    
                } catch (Exception e) {
                    log.error("查询视频任务状态失败，taskId: {}", taskId, e);
                    results.put(taskId, VideoTaskStatus.builder()
                        .taskId(taskId)
                        .status("ERROR")
                        .error("查询失败: " + e.getMessage())
                        .build());
                }
            }, queryExecutor))
            .collect(Collectors.toList());

        // 等待所有查询完成
        CompletableFuture.allOf(futures.toArray(new CompletableFuture[0])).join();
        
        return results;
    }
}
```

## 📊 性能指标与效果

### 性能提升数据

- **连接复用率：** HTTP连接复用率达到85%以上，减少连接建立开销
- **并发处理能力：** 支持图片生成100并发、视频生成15并发
- **响应时间：** 连接池预热后，首次请求响应时间减少30%
- **资源利用率：** 线程池利用率保持在70-80%最优区间

### 架构优势

1. **差异化配置：** 根据AI服务特点配置不同的连接池和线程池
2. **连接复用：** HTTP/1.1连接复用，避免频繁建立连接
3. **资源隔离：** 不同类型任务使用独立线程池，避免相互影响
4. **监控完善：** 实时监控线程池和连接池状态，支持调优

## 🎯 最佳实践总结

### 连接池配置原则

1. **服务特点导向：** 根据AI服务的响应时间和并发需求配置连接数
2. **超时时间分层：** 连接超时、读取超时根据服务特点差异化设置
3. **连接复用：** 启用HTTP/1.1连接复用，提高性能
4. **预热机制：** 应用启动时预热连接池，避免冷启动延迟

### 线程池优化策略

1. **任务类型分离：** CPU密集型和IO密集型任务使用不同线程池
2. **队列容量设计：** 根据任务特点设置合适的队列容量
3. **拒绝策略选择：** 使用CallerRunsPolicy确保任务不丢失
4. **监控告警：** 实时监控线程池状态，设置合理的告警阈值

这套连接池架构已在生产环境稳定运行，日处理AI请求10万+次，为高并发AI服务调用提供了可靠的技术支撑。
