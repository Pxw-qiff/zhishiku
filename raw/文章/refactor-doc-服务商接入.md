# 服务商接入模块 — 重构蓝图文档

> **文档类型**：feature-module（功能模块）
> **模块范围**：后端服务层 — LLM / 图片生成 / 视频生成 的服务商接入与调度
> **排除范围**：UserSettingsDTO 优化（专项文档）、前端 API 调用链
> **基准文档**：`doc/服务商接入设计.md`
> **生成日期**：2026-04-13

---

## 1. 模块概述

服务商接入模块负责将外部 AI 服务（LLM 文本推理、图片生成、视频生成）以**策略模式**接入系统。
当前系统已有 3 个能力域、22 个服务商实现、3 套工厂、2 个批量调度器。

**核心职责**：
- 服务商注册与发现
- 请求路由（根据 providerName 分发到具体实现）
- 并发控制与限流
- 批量任务编排与实时回调

### 1.1 服务商命名映射（旧项目 → 新项目）

> 新项目中服务商命名统一调整，消除历史遗留前缀（`zobo`、`new`），语义更清晰。

| 旧 providerName | 新 providerName | 旧实现类 | 新实现类 | 说明 |
|-----------------|----------------|---------|---------|------|
| `chuangwei`（LLM） | `yunwu` | `ChuangweiTextAiProvider` | `YunwuTextAiProvider` | 原创维云雾 LLM，更名体现云雾品牌 |
| `newChuangwei`（LLM） | `chuangwei` | `NewChuangweiTextAiProvider` | `ChuangweiTextAiProvider` | 新创维 LLM 成为默认创维 |
| `zobochuangwei`（图片） | `chuangwei` | `ZoboChuangweiImageGenerator` | `ChuangweiImageGenerator` | 去除 zobo 前缀 |
| `zobochuangweisora2`（视频） | `chuangweisora2` | `ZoboChuangweiSora2VideoGenerator` | `ChuangweiSora2VideoGenerator` | 同上 |
| `zobochuangweigrok`（视频） | `chuangweigrok` | `ZoboChuangweiGrokVideoGenerator` | `ChuangweiGrokVideoGenerator` | 同上 |
| `zobochuangweijimeng`（视频） | `chuangweijimeng` | `ZoboChuangweiJimengVideoGenerator` | `ChuangweiJimengVideoGenerator` | 同上 |
| 其他 | **不变** | 不变 | 不变 | doubao / google / jimeng / groknx / flowapi / sora2 / veo / grok / comfyui 等保持原样 |

**目录映射**：`chuangwei/`（图片旧目录）→ `yunwu/`，`zoboChuangwei/`（图片+视频旧目录）→ `chuangwei/`

---

## 2. 旧架构分析

### 2.1 现有目录结构

```
cartoon/src/main/java/com/tw/cartoon/
├── util/
│   ├── ai/
│   │   ├── provider/
│   │   │   ├── TextAiProvider.java              # LLM 策略接口
│   │   │   ├── TextAiProviderFactory.java       # LLM 工厂（静态 Map）
│   │   │   ├── ChuangweiTextAiProvider.java
│   │   │   ├── DoubaoTextAiProvider.java
│   │   │   └── NewChuangweiTextAiProvider.java
│   │   └── ChatCompletionsClient.java           # LLM HTTP 客户端
│   │
│   └── facilitator/
│       ├── image/
│       │   ├── IImageGenerator.java             # 图片生成器接口（184行，含60行 generateBatch default）
│       │   ├── ImageGeneratorFactory.java       # 图片工厂（@Component，6参数构造器）
│       │   ├── ImageBatchExecutor.java          # 图片批量调度器
│       │   ├── ImageGenerationContext.java
│       │   ├── ImageTask.java
│       │   └── impl/
│       │       ├── chuangwei/   → GeminiImageGenerator
│       │       ├── other/       → Groknx / Jimeng / JimengWeb / FlowApi
│       │       └── zoboChuangwei/ → ZoboChuangweiImageGenerator
│       │
│       └── video/
│           ├── IVideoGenerator.java             # 视频生成器接口（297行，含100行 submitBatch default）
│           ├── VideoGeneratorFactory.java       # 视频工厂（@Component，8参数+@Lazy构造器）
│           ├── VideoBatchExecutor.java          # 视频批量调度器
│           ├── VideoGenerationContext.java
│           ├── VideoTask.java
│           ├── YunwuVideoApiClient.java
│           └── impl/
│               ├── other/       → Groknx / Jimeng / JimengWeb / GrokWeb / FlowApi / ComfyUI
│               └── zoboChuangwei/ → Sora2 / Grok / Jimeng
│                   (+ 顶层 Sora2 / Veo / Grok / OpenAiSora2)
│
├── service/impl/
│   ├── DynamicDescriptionService.java           # LLM 推理（硬编码并发 maxWorkers=10）
│   ├── ImageGenerationServiceImpl.java          # 图片生成业务（1055行）
│   ├── ProjectStoryboardServiceImpl.java        # 视频生成流程编排（1115行）
│   └── AsyncVideoGenerationServiceImpl.java     # 异步视频生成（1587行）
```

### 2.2 三套工厂风格对比

| 工厂 | 管理方式 | 注册方式 | 服务商数量 | 核心问题 |
|------|---------|---------|-----------|---------|
| `TextAiProviderFactory` | 静态类，非 Spring | `static {}` 手动 `register(new ...)` | 3 | 无法利用 Spring DI |
| `ImageGeneratorFactory` | `@Component` | 构造器注入 Bean + 硬编码 `put()` | 6（7 key） | 新增需改工厂 |
| `VideoGeneratorFactory` | `@Component` | 构造器注入依赖 + 手动 `new` 13 个实例 | 13 | 8参数 + @Lazy + 违反 OCP |

### 2.3 并发控制现状

| 能力域 | 并发声明位置 | 并发控制位置 | 问题 |
|--------|------------|------------|------|
| **图片** | `IImageGenerator` 接口方法 | `IImageGenerator.generateBatch()` default 方法（60行） | 并发逻辑在接口中 |
| **视频** | `IVideoGenerator` 接口方法 | `IVideoGenerator.submitBatch()` default 方法（100行） | 并发逻辑在接口中 |
| **LLM** | `DynamicDescriptionService` 硬编码 | 同文件 `CompletableFuture` + `Thread.sleep` | 未纳入统一策略 |

### 2.4 架构评估

**优势**：
- 策略模式已初步应用（接口 + 工厂）
- `BatchExecutor` 已初步分离调度和回调分发
- `Context` 上下文对象已存在（`ImageGenerationContext`、`VideoGenerationContext`）
- WebSocket 实时推送链路完整（`onTaskComplete` 回调 → 推送）

**技术债务**：

| 债务项 | 严重度 | 根因 |
|--------|-------|------|
| 三套工厂风格不统一 | **High** | 缺少统一注册规范 |
| 并发逻辑在接口 default 方法中（60/100行） | **High** | 编排分离不彻底 |
| VideoGeneratorFactory 8 参数构造器 + @Lazy | **High** | 违反开闭原则 |
| LLM 并发硬编码 `maxWorkers=10`、`maxConcurrent=5` | **Medium** | 未纳入统一并发策略 |
| BatchExecutor 已存在但只是薄包装 | **Medium** | 职责划分不清 |

---

## 3. 优化方案

### 3.1 方案 A：Spring 自动发现统一注册

**目标**：新增服务商只需 `implements 接口 + @Component`，工厂零改动。

**改造方式**：

```java
// ========== 统一工厂模板 ==========

@Component
public class VideoGeneratorFactory {
    private final Map<String, IVideoGenerator> generators;

    // Spring 自动注入所有 IVideoGenerator 实现
    public VideoGeneratorFactory(List<IVideoGenerator> allGenerators) {
        this.generators = allGenerators.stream()
            .collect(Collectors.toMap(
                g -> g.getProviderName().toLowerCase(),
                Function.identity(),
                (existing, replacement) -> existing  // 重名保留先注册的
            ));
        log.info("已注册 {} 个视频生成器: {}", generators.size(), generators.keySet());
    }

    public IVideoGenerator getGenerator(String provider) {
        IVideoGenerator generator = generators.get(provider.toLowerCase());
        if (generator == null) {
            throw new IllegalArgumentException("不支持的视频服务商: " + provider);
        }
        return generator;
    }
}
```

**三个工厂改造清单**：

| 工厂 | 改造内容 |
|------|---------|
| `TextAiProviderFactory` | 加 `@Component`，删除 `static` 块，构造器改为 `List<TextAiProvider>` 注入 |
| `ImageGeneratorFactory` | 删除 6 参数构造器 + 硬编码 `put()`，改为 `List<IImageGenerator>` 注入 |
| `VideoGeneratorFactory` | 删除 8 参数构造器 + 13 个 `new`，改为 `List<IVideoGenerator>` 注入 |

**循环依赖解决**：

原链路：`VideoGeneratorFactory → GroknxVideoGenerator → IVideoGenerationProgressService → YunwuVideoApiClient → VideoGeneratorFactory`

方案：`GroknxVideoGenerator` 中对 `IVideoGenerationProgressService` 使用 `ObjectProvider<T>` 延迟获取：

```java
@Component
public class GroknxVideoGenerator implements IVideoGenerator {
    private final ObjectProvider<IVideoGenerationProgressService> progressServiceProvider;

    public GroknxVideoGenerator(ObjectProvider<IVideoGenerationProgressService> progressServiceProvider) {
        this.progressServiceProvider = progressServiceProvider;
    }

    // 使用时获取
    private IVideoGenerationProgressService getProgressService() {
        return progressServiceProvider.getObject();
    }
}
```

**别名支持**（ImageGeneratorFactory 中 `gemini` → `chuangwei` 别名映射）：

```java
// 实现类声明别名
public interface IImageGenerator {
    String getProviderName();

    /** 供应商别名列表（可选覆盖） */
    default List<String> getAliases() {
        return Collections.emptyList();
    }
}

// 工厂注册时处理别名
public ImageGeneratorFactory(List<IImageGenerator> allGenerators) {
    for (IImageGenerator g : allGenerators) {
        generators.put(g.getProviderName().toLowerCase(), g);
        for (String alias : g.getAliases()) {
            generators.putIfAbsent(alias.toLowerCase(), g);
        }
    }
}
```

---

### 3.2 方案 B：并发逻辑从接口 default 方法剥离

**目标**：接口只声明能力参数，并发控制逻辑归 BatchExecutor。

**改造步骤**：

**Step 1 — 接口精简**

```java
// IImageGenerator — 删除 generateBatch() default 方法
public interface IImageGenerator {
    List<String> generate(ImageGenerationContext context, UserSettingsDTO userSettings) throws Exception;
    String getProviderName();
    default List<String> getAliases() { return Collections.emptyList(); }

    // 并发声明（保留）
    default int getMaxConcurrency() { return 2; }
    default int getMaxConcurrency(UserSettingsDTO userSettings) { return getMaxConcurrency(); }
    default long getRequestIntervalMs() { return 3000; }
    default boolean supportsBatchAggregation() { return false; }

    // ❌ 删除 generateBatch() default 方法（60行）
}
```

```java
// IVideoGenerator — 删除 submitBatch() default 方法
public interface IVideoGenerator {
    YunwuVideoResponse generate(VideoGenerationContext context, UserSettingsDTO userSettings);
    YunwuVideoResponse queryStatus(String taskId, UserSettingsDTO userSettings);
    String getProviderName();

    // 能力声明（保留）
    default boolean supportsMultiImage() { return false; }
    default int getMaxConcurrency(UserSettingsDTO userSettings) { return 10; }
    default long getRequestIntervalMs(UserSettingsDTO userSettings) { return 3000; }

    // 下载（保留 default）
    default YunwuVideoResponse downloadVideo(String videoUrl, String videoId, String savePath, String accountId) { ... }

    // ❌ 删除 submitBatch() default 方法（100行）
}
```

**Step 2 — BatchExecutor 承接并发控制**

```java
@Component
public class ImageBatchExecutor {

    private final ImageGeneratorFactory factory;

    public BatchResult executeBatch(String provider, List<ImageTask> tasks,
                                    UserSettingsDTO userSettings, ProgressCallback callback) {
        IImageGenerator generator = factory.getGenerator(provider);
        int totalTasks = tasks.size();
        BatchResult result = new BatchResult();

        if (generator.supportsBatchAggregation()) {
            // 批量聚合分支（FlowApi 等）
            return executeBatchAggregation(generator, tasks, userSettings, callback);
        }

        // ===== 通用并发控制（从 IImageGenerator.generateBatch 搬入） =====
        int maxConcurrency = generator.getMaxConcurrency(userSettings);
        long intervalMs = generator.getRequestIntervalMs();
        Semaphore semaphore = new Semaphore(maxConcurrency);
        ExecutorService executor = Executors.newFixedThreadPool(maxConcurrency);
        AtomicInteger currentSuccess = new AtomicInteger(0);
        Map<Long, List<String>> results = new ConcurrentHashMap<>();

        for (ImageTask task : tasks) {
            executor.submit(() -> {
                try {
                    semaphore.acquire();
                    if (intervalMs > 0) Thread.sleep(intervalMs);

                    List<String> imagePaths = generator.generate(task.toContext(), userSettings);
                    results.put(task.getStoryboardId(), imagePaths);

                    int success = currentSuccess.incrementAndGet();
                    result.recordSuccess();
                    if (callback != null) {
                        callback.onSuccess(task, imagePaths, success, totalTasks);
                    }
                } catch (Exception e) {
                    result.recordFailure(task.getStoryboardId());
                    if (callback != null) callback.onFailure(task, e);
                } finally {
                    semaphore.release();
                }
            });
        }
        // ... 等待完成 + shutdown
        return result;
    }

    /** 批量聚合模式（FlowApi 等服务商覆盖） */
    private BatchResult executeBatchAggregation(IImageGenerator generator, List<ImageTask> tasks,
                                                 UserSettingsDTO userSettings, ProgressCallback callback) {
        // FlowApi 特有的分组 + 批量 API 调用逻辑
        // ...
    }
}
```

`VideoBatchExecutor` 同理改造。

---

### 3.3 方案 C：统一并发策略

**目标**：LLM / 图片 / 视频三个能力域的并发声明方式一致。

**Step 1 — 提取公共接口**

```java
/**
 * 并发能力声明接口
 * 所有服务商实现类通过此接口声明自身的并发策略
 */
public interface ConcurrencyCapable {

    /** 最大并发数（默认保守值 2） */
    default int getMaxConcurrency() { return 2; }

    /** 最大并发数（支持运行时从 userSettings 动态获取） */
    default int getMaxConcurrency(UserSettingsDTO userSettings) { return getMaxConcurrency(); }

    /** 请求间隔毫秒（默认 3000ms，无限流服务商覆盖为 0） */
    default long getRequestIntervalMs() { return 3000; }

    /** 请求间隔毫秒（支持运行时从 userSettings 读取用户配置） */
    default long getRequestIntervalMs(UserSettingsDTO userSettings) { return getRequestIntervalMs(); }

    /** 是否支持批量聚合模式（默认 false） */
    default boolean supportsBatchAggregation() { return false; }
}
```

**Step 2 — 三个接口继承**

```java
public interface IImageGenerator extends ConcurrencyCapable { ... }
public interface IVideoGenerator extends ConcurrencyCapable { ... }
public interface TextAiProvider extends ConcurrencyCapable { ... }
```

**Step 3 — DynamicDescriptionService 使用 Provider 声明**

```java
// Before（硬编码）
int maxWorkers = 10;
int maxConcurrent = 5;

// After（从 Provider 读取）
TextAiProvider provider = textAiProviderFactory.getProvider(textAI.getCurrentProvider());
int maxConcurrency = provider.getMaxConcurrency(userSettings);
long intervalMs = provider.getRequestIntervalMs(userSettings);
```

各 LLM Provider 实现中覆盖默认值：

```java
@Component
public class YunwuTextAiProvider implements TextAiProvider {
    @Override
    public String getProviderName() { return "yunwu"; }

    @Override
    public int getMaxConcurrency() { return 10; }

    @Override
    public long getRequestIntervalMs() { return 0; }  // 无限流
    // ...
}
```

```java
@Component
public class ChuangweiTextAiProvider implements TextAiProvider {
    @Override
    public String getProviderName() { return "chuangwei"; }
    // ...（原 NewChuangweiTextAiProvider，现成为默认创维 LLM）
```

---

## 4. 重构后目录结构

```
chuangwei-houtai\src\main\java\com\chuangwei
│
├── module/
│   ├── provider/
│   │   │
│   │   ├── ConcurrencyCapable.java                 # 【新增】并发能力声明公共接口
│   │   │
│   │   ├── image/
│   │   │   ├── IImageGenerator.java                 # 【精简】删除 generateBatch() default（-60行）
│   │   │   │                                        #        新增 extends ConcurrencyCapable
│   │   │   │                                        #        新增 getAliases() default
│   │   │   ├── ImageGeneratorFactory.java           # 【重构】构造器改为 List<IImageGenerator> 注入
│   │   │   │                                        #        删除 6 参数 + 硬编码 put()
│   │   │   │                                        #        新增别名注册逻辑
│   │   │   ├── ImageBatchExecutor.java              # 【增强】承接原 generateBatch() 并发控制逻辑
│   │   │   │                                        #        新增 executeBatchAggregation() 聚合分支
│   │   │   ├── ImageGenerationContext.java          # 【不变】
│   │   │   ├── ImageTask.java                       # 【不变】
│   │   │   └── impl/
│   │   │       ├── yunwu/
│   │   │       │   └── GeminiImageGenerator.java    # 【改】加 @Component（如尚未有）
│   │   │       ├── other/
│   │   │       │   ├── FlowApiImageGenerator.java   # 【改】加 @Component + supportsBatchAggregation()=true
│   │   │       │   ├── GrokImagenxGenerator.java    # 【改】加 @Component
│   │   │       │   ├── JimengImageGenerator.java    # 【改】加 @Component
│   │   │       │   └── JimengWebImageGenerator.java # 【改】加 @Component
│   │   │       └── chuangwei/
│   │   │           └── ChuangweiImageGenerator.java  # 【改】加 @Component + getAliases()=["gemini"]
│   │   │
│   │   ├── video/
│   │       ├── IVideoGenerator.java                 # 【精简】删除 submitBatch() default（-100行）
│   │       │                                        #        新增 extends ConcurrencyCapable
│   │       ├── VideoGeneratorFactory.java           # 【重构】构造器改为 List<IVideoGenerator> 注入
│   │       │                                        #        删除 8 参数 + @Lazy + 13 个 new
│   │       ├── VideoBatchExecutor.java              # 【增强】承接原 submitBatch() 并发控制逻辑
│   │       ├── VideoGenerationContext.java          # 【不变】
│   │       ├── VideoTask.java                       # 【不变】
│   │       ├── YunwuVideoApiClient.java             # 【不变】
│   │       └── impl/
│   │           ├── AbstractCloudVideoGenerator.java # 【改】加 @Component（如适用）
│   │           ├── other/
│   │           │   ├── ComfyUIVideoGenerator.java   # 【改】加 @Component
│   │           │   ├── FlowApiVideoGenerator.java   # 【改】加 @Component
│   │           │   ├── GrokWebVideoGenerator.java   # 【改】加 @Component
│   │           │   ├── GroknxVideoGenerator.java    # 【改】加 @Component + ObjectProvider 替换 @Lazy
│   │           │   ├── JimengVideoGenerator.java    # 【改】加 @Component
│   │           │   └── JimengWebVideoGenerator.java # 【改】加 @Component
│   │           └── chuangwei/
│   │               ├── ChuangweiGrokVideoGenerator.java   # 【改】加 @Component
│   │               ├── ChuangweiJimengVideoGenerator.java # 【改】加 @Component
│   │               └── ChuangweiSora2VideoGenerator.java  # 【改】加 @Component
│   │
│   │   └── llm/
│   │       ├── TextAiProvider.java                  # 【增强】新增 extends ConcurrencyCapable
│   │       ├── TextAiProviderFactory.java           # 【重构】加 @Component
│   │       │                                        #        删除 static 块 + 静态 Map
│   │       │                                        #        构造器改为 List<TextAiProvider> 注入
│   │       ├── YunwuTextAiProvider.java             # 【改】加 @Component + 覆盖并发声明（原 ChuangweiTextAiProvider）
│   │       ├── DoubaoTextAiProvider.java            # 【改】加 @Component + 覆盖并发声明
│   │       ├── ChuangweiTextAiProvider.java         # 【改】加 @Component + 覆盖并发声明（原 NewChuangweiTextAiProvider）
│   │       └── ChatCompletionsClient.java           # 【不变】
```

> **受影响的上层服务**（不属于本模块，但在其他模块蓝图中需同步调整）：
> - `DynamicDescriptionService` — 需删除硬编码 `maxWorkers=10`，改为读取 `TextAiProvider.getMaxConcurrency()`
> - `ImageGenerationServiceImpl` / `ProjectStoryboardServiceImpl` / `AsyncVideoGenerationServiceImpl` — 已通过 BatchExecutor 间接调用，服务商内部重构对它们透明

### 文件变更统计

| 变更类型 | 文件数 | 说明 |
|---------|-------|------|
| **新增** | 1 | `ConcurrencyCapable.java` |
| **重构（大改）** | 3 | 三个工厂类（删除旧构造器，改为 List 注入） |
| **增强** | 2 | 两个 BatchExecutor（承接并发逻辑） |
| **精简** | 2 | 两个接口（删除 default 批量方法） |
| **小改** | 23 | 22 个实现类加 `@Component` + 1 个 Service 删硬编码 |
| **不变** | 7+ | Context / Task / Client / 上层 Service 等 |

> **注意**：目录结构本身不变（不新增/删除/移动目录），变更集中在文件内部重构。

---

## 5. 服务商实现类完整清单

### 5.1 LLM（TextAiProvider）

| 实现类 | providerName | 用途 |
|--------|-------------|------|
| `YunwuTextAiProvider` | `yunwu` | 云雾 LLM（原 chuangwei） |
| `DoubaoTextAiProvider` | `doubao` | 豆包 LLM |
| `ChuangweiTextAiProvider` | `chuangwei` | 创维 LLM（原 newChuangwei，现默认） |

### 5.2 图片生成（IImageGenerator）

| 实现类 | providerName | 别名 | 特殊能力 |
|--------|-------------|------|---------|
| `GeminiImageGenerator` | `google` | — | — |
| `JimengImageGenerator` | `jimeng` | — | — |
| `JimengWebImageGenerator` | `jimengweb` | — | Playwright 浏览器自动化 |
| `GrokImagenxGenerator` | `groknx` | — | 动态并发（运行时 Token 数） |
| `FlowApiImageGenerator` | `flowapi` | — | `supportsBatchAggregation()=true` |
| `ChuangweiImageGenerator` | `chuangwei` | `gemini` | — |

### 5.3 视频生成（IVideoGenerator）

| 实现类 | providerName | 特殊能力 |
|--------|-------------|---------|
| `Sora2VideoGenerator` | `sora2` | — |
| `VeoVideoGenerator` | `veo` | — |
| `GrokVideoGenerator` | `grok` | — |
| `GrokWebVideoGenerator` | `grokweb` | Playwright 浏览器自动化 |
| `GroknxVideoGenerator` | `groknx` | 依赖 ProgressService（循环依赖源） |
| `JimengVideoGenerator` | `jimeng` | — |
| `JimengWebVideoGenerator` | `jimengweb` | 依赖 ProgressService + AppSetting |
| `OpenAiSora2VideoGenerator` | `openaisora2` | — |
| `FlowApiVideoGenerator` | `flowapi` | 批量聚合 |
| `ComfyUIVideoGenerator` | `comfyui` | 本地 ComfyUI 工作流 |
| `ChuangweiSora2VideoGenerator` | `chuangweisora2` | — |
| `ChuangweiGrokVideoGenerator` | `chuangweigrok` | `supportsMultiImage()=true` |
| `ChuangweiJimengVideoGenerator` | `chuangweijimeng` | — |

---

## 6. 核心流程图

### 6.1 服务商注册（优化后）

```
Spring 容器启动
  → 扫描所有 @Component 实现类
  → 注入 List<IImageGenerator> 到 ImageGeneratorFactory
  → 注入 List<IVideoGenerator> 到 VideoGeneratorFactory
  → 注入 List<TextAiProvider> 到 TextAiProviderFactory
  → 各工厂自动构建 Map<providerName, instance>
```

### 6.2 批量图片生成（优化后）

```
ImageBatchExecutor.executeBatch(provider, tasks, settings, callback)
  │
  ├── factory.getGenerator(provider)
  │
  ├── 读取并发声明
  │   ├── generator.getMaxConcurrency(settings)
  │   ├── generator.getRequestIntervalMs()
  │   └── generator.supportsBatchAggregation()
  │
  ├── [聚合模式] supportsBatchAggregation = true
  │   └── executeBatchAggregation() → FlowApi 分组批量调用
  │
  └── [通用模式] supportsBatchAggregation = false
      ├── Semaphore(maxConcurrency)
      ├── ExecutorService(maxConcurrency)
      └── for each task:
          ├── semaphore.acquire()
          ├── Thread.sleep(intervalMs)
          ├── generator.generate(context, settings)
          ├── callback.onSuccess() → WebSocket push
          └── semaphore.release()
```

### 6.3 批量视频创建（优化后）

```
VideoBatchExecutor.executeBatch(provider, tasks, settings, callback)
  │
  ├── factory.getGenerator(provider)
  ├── 读取并发声明（同上）
  │
  └── [通用模式]
      ├── Semaphore + ExecutorService
      └── for each task:
          ├── generator.generate(context, settings)
          ├── callback.onSuccess() → DB save + WebSocket push
          └── callback.onFailure() → DB save failure record
```

### 6.4 LLM 推理（优化后）

```
DynamicDescriptionService.inferDynamicDescription()
  │
  ├── TextAiProviderFactory.getProvider(providerName)
  ├── 读取并发声明
  │   ├── provider.getMaxConcurrency(settings)
  │   └── provider.getRequestIntervalMs(settings)
  │
  ├── 分组（每3个分镜一批）
  └── CompletableFuture.runAsync()
      ├── Semaphore(maxConcurrency)
      ├── provider.buildRequestContext(messages, textAI)
      └── ChatCompletionsClient.call(requestContext)
```

---

## 7. 接口定义（优化后）

### 7.1 ConcurrencyCapable（新增公共接口）

```java
package com.tw.cartoon.util.facilitator;

import com.tw.cartoon.dto.UserSettingsDTO;

/**
 * 并发能力声明接口
 * 所有服务商实现类通过此接口声明自身的并发策略，
 * 由 BatchExecutor / DynamicDescriptionService 统一读取并控制并发。
 */
public interface ConcurrencyCapable {
    default int getMaxConcurrency() { return 2; }
    default int getMaxConcurrency(UserSettingsDTO userSettings) { return getMaxConcurrency(); }
    default long getRequestIntervalMs() { return 3000; }
    default long getRequestIntervalMs(UserSettingsDTO userSettings) { return getRequestIntervalMs(); }
    default boolean supportsBatchAggregation() { return false; }
}
```

### 7.2 IImageGenerator（精简后）

```java
public interface IImageGenerator extends ConcurrencyCapable {
    List<String> generate(ImageGenerationContext context, UserSettingsDTO userSettings) throws Exception;
    String getProviderName();
    default List<String> getAliases() { return Collections.emptyList(); }
    // ❌ 已删除 generateBatch() default 方法
}
```

### 7.3 IVideoGenerator（精简后）

```java
public interface IVideoGenerator extends ConcurrencyCapable {
    YunwuVideoResponse generate(VideoGenerationContext context, UserSettingsDTO userSettings);
    YunwuVideoResponse queryStatus(String taskId, UserSettingsDTO userSettings);
    String getProviderName();
    default boolean supportsMultiImage() { return false; }
    default YunwuVideoResponse downloadVideo(String videoUrl, String videoId, String savePath, String accountId) { ... }
    // ❌ 已删除 submitBatch() default 方法
}
```

### 7.4 TextAiProvider（增强后）

```java
public interface TextAiProvider extends ConcurrencyCapable {
    String getProviderName();
    ChatCompletionsClient.RequestContext buildRequestContext(
        List<ChatCompletionsClient.Message> messages, UserSettingsDTO.TextAiDTO textAI);
    String resolveScriptModel(UserSettingsDTO.TextAiDTO textAI);
    String resolveGoogleImageModel(UserSettingsDTO.TextAiDTO textAI);
    String resolveSoraVideoModel(UserSettingsDTO.TextAiDTO textAI);
    // ConcurrencyCapable 方法由各实现类覆盖
}
```

---

## 8. 迁移计划

### Phase I — 工厂统一 + 并发剥离（低风险）

| 步骤 | 改动文件 | 验证方式 |
|------|---------|---------|
| 1. 所有视频 Generator 加 `@Component` | 13 个 impl 类 | 启动不报错 + 工厂 log 输出已注册列表 |
| 2. VideoGeneratorFactory 改为 `List<IVideoGenerator>` 注入 | 工厂 1 个 | 调用 `getGenerator()` 返回正确实例 |
| 3. GroknxVideoGenerator 循环依赖改 `ObjectProvider` | 1 个 impl | 启动不报循环依赖 |
| 4. ImageGeneratorFactory 改为 `List<IImageGenerator>` 注入 | 工厂 1 个 + 6 个 impl | 同上 |
| 5. TextAiProviderFactory 改为 `@Component` + `List<TextAiProvider>` | 工厂 1 个 + 3 个 impl | 同上 |
| 6. 删除 `IImageGenerator.generateBatch()` default 方法 | 接口 1 个 | ImageBatchExecutor 单测 |
| 7. ImageBatchExecutor 承接并发逻辑 | 调度器 1 个 | 批量生成功能回归测试 |
| 8. 删除 `IVideoGenerator.submitBatch()` default 方法 | 接口 1 个 | VideoBatchExecutor 单测 |
| 9. VideoBatchExecutor 承接并发逻辑 | 调度器 1 个 | 批量视频创建回归测试 |

### Phase II — 统一并发策略（中风险）

| 步骤 | 改动文件 | 验证方式 |
|------|---------|---------|
| 10. 新增 `ConcurrencyCapable` 接口 | 新建 1 个 | 编译通过 |
| 11. 三个接口继承 `ConcurrencyCapable` | 3 个接口 | 编译通过 |
| 12. LLM Provider 实现类覆盖并发声明 | 3 个 impl | 单测 |
| 13. DynamicDescriptionService 读取 Provider 并发声明 | 1 个 Service | LLM 推理回归测试 |
| 14. 删除 DynamicDescriptionService 硬编码 `maxWorkers=10` | 同上 | 同上 |

---

## 9. 新增服务商操作指南（优化后）

新增一个图片生成服务商只需 **1 个文件 + 0 个工厂改动**：

```java
@Component
public class NewProviderImageGenerator implements IImageGenerator {

    @Override
    public String getProviderName() { return "newprovider"; }

    @Override
    public List<String> generate(ImageGenerationContext context, UserSettingsDTO userSettings)
            throws Exception {
        // 实现生成逻辑
    }

    // 可选：覆盖并发声明
    @Override
    public int getMaxConcurrency() { return 5; }

    @Override
    public long getRequestIntervalMs() { return 1000; }
}
```

Spring 自动发现 → 工厂自动注册 → BatchExecutor 自动适配并发策略 → 完成。
