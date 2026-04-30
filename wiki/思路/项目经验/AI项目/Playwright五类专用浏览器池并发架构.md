---
title: Playwright五类专用浏览器池并发架构
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - Playwright
  - 浏览器池
  - BlockingQueue
  - InitializingBean
  - 反检测
  - 并发控制
  - 资源隔离
related:
  - ai任务高并发调度机制
  - 异步任务调度与并发控制模式
scenes:
  - 多类业务任务需要并发使用浏览器且互不干扰
  - 不同任务对反检测强度和代理IP的需求不同
  - 需要精确控制浏览器实例的生命周期避免泄漏
pitfalls:
  - Playwright实例非线程安全必须每个浏览器独立Playwright实例
  - 池大小设为0时初始化逻辑需要特判否则空指针
  - 借用浏览器超时后必须归还否则池永久缩小导致死锁
created: 2026-04-12
complexity: ⭐⭐⭐⭐
capabilities:
  - Playwright浏览器自动化与反检测
  - 浏览器实例池化与生命周期管理
  - 高并发场景下的并发控制与资源隔离
---

# Playwright五类专用浏览器池并发架构

## 业务背景

系统同时运行五类需要浏览器的任务：搜索直播间、核查直播间、录制质量检测、失败重试核查、快速核查。如果共用一个浏览器池，会产生两个问题：

1. **资源争抢**：核查任务（需要代理+强反检测）和搜索任务（不需代理，轻量级）抢同一批浏览器，导致核查任务等待
2. **策略冲突**：不同任务需要不同的浏览器配置（是否注入反检测脚本、是否绑定代理、是否启用资源拦截）

因此设计了五个独立的专用浏览器池，每类任务只使用自己的池。

## 五类浏览器池对比

| 池名称 | 配置参数 | 反检测 | 代理 | 资源拦截 | 用途 |
|--------|---------|--------|------|---------|------|
| CheckBrowserPool | `checkConcurrency` | ✅ 强 | ✅ Clash代理 | ❌ | 核查直播间截图+AI |
| FastCheckBrowserPool | `fastCheckConcurrency` | ✅ 强 | ✅ Clash代理 | ✅ 激进 | 快速连麦信号检测 |
| QualityCheckBrowserPool | `qualityCheckConcurrency` | ✅ 中 | ❌ | ❌ | 录制中截图质检 |
| RetryTaskBrowserPool | `retryTaskConcurrency` | ✅ 中 | ❌ | ❌ | 失败任务重试核查 |
| SearchBrowserPool | `searchConcurrency` | ❌ 无 | ❌ | ❌ | 抖音关键词搜索 |

## 核心数据结构

每个池维护两个核心容器：

```java
// 可用浏览器队列（阻塞队列，线程安全）
private BlockingQueue<CheckBrowserWrapper> availableBrowsers;

// 全量浏览器列表（用于统一销毁）
private List<CheckBrowserWrapper> allBrowsers;

// 业务线程池（与浏览器池大小绑定）
private ThreadPoolExecutor threadPool;
```

`CheckBrowserWrapper` 封装了单个浏览器实例的状态：

```java
public class CheckBrowserWrapper {
    private final String browserId;         // 唯一标识（如 check-browser-0）
    private final Playwright playwright;    // 独立Playwright实例
    private final Browser browser;          // Edge浏览器实例
    private volatile boolean inUse;         // 是否正在使用
    private volatile long lastUsedTime;     // 最后使用时间（用于健康检查）
}
```

## 生命周期管理

### 启动时预创建（InitializingBean）

```java
@Component
@DependsOn("startupHealthCheckService")  // 确保在健康检查通过后再创建浏览器
public class CheckBrowserPool implements InitializingBean, DisposableBean {

    @Override
    public void afterPropertiesSet() throws Exception {
        poolSize = systemConfig.getCheckConcurrency();

        // 关键：池大小=0时跳过所有初始化（通过配置关闭此类功能）
        if (poolSize <= 0) {
            log.info("核查浏览器池大小为{}，不创建浏览器实例", poolSize);
            threadPool = null;
            return;
        }

        availableBrowsers = new ArrayBlockingQueue<>(poolSize);
        allBrowsers = new ArrayList<>(poolSize);

        // 预创建所有浏览器实例
        for (int i = 0; i < poolSize; i++) {
            CheckBrowserWrapper wrapper = createBrowser(i);
            if (wrapper == null) {
                throw new RuntimeException("浏览器池初始化失败：无法创建实例 " + i);
            }
            availableBrowsers.offer(wrapper);
            allBrowsers.add(wrapper);
        }

        // 创建绑定的业务线程池
        threadPool = new ThreadPoolExecutor(
            poolSize, poolSize,           // 核心=最大=池大小（避免创建多余线程）
            60L, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(systemConfig.getQueueCapacity()),
            new ThreadFactory() { /* 命名线程：check-worker-N */ },
            new ThreadPoolExecutor.CallerRunsPolicy()  // 队列满时调用者执行
        );
    }
}
```

### 关闭时统一销毁（DisposableBean）

```java
@Override
public void destroy() throws Exception {
    // 关闭线程池
    if (threadPool != null) {
        threadPool.shutdown();
        threadPool.awaitTermination(30, TimeUnit.SECONDS);
    }

    // 关闭所有浏览器实例
    for (CheckBrowserWrapper wrapper : allBrowsers) {
        try {
            wrapper.getBrowser().close();
            wrapper.getPlaywright().close();
        } catch (Exception e) {
            log.warn("关闭浏览器实例 {} 时出错（可忽略）", wrapper.getBrowserId(), e);
        }
    }
}
```

## 借用/归还机制

### 借用（阻塞等待）

```java
public CheckBrowserWrapper borrowBrowser(long timeout, TimeUnit unit) {
    if (!initialized || shutdown || threadPool == null) {
        return null;
    }
    try {
        // poll()：等待指定时间，超时返回null（不抛异常）
        CheckBrowserWrapper wrapper = availableBrowsers.poll(timeout, unit);
        if (wrapper != null) {
            wrapper.setInUse(true);
            wrapper.setLastUsedTime(System.currentTimeMillis());
            activeBrowserCount.incrementAndGet();
        }
        return wrapper;
    } catch (InterruptedException e) {
        Thread.currentThread().interrupt();
        return null;
    }
}
```

### 归还（必须在finally块中执行）

```java
public void returnBrowser(CheckBrowserWrapper wrapper) {
    if (wrapper == null) return;
    wrapper.setInUse(false);
    activeBrowserCount.decrementAndGet();
    // offer()：非阻塞，立即返回
    availableBrowsers.offer(wrapper);
}
```

调用方的标准写法：

```java
CheckBrowserWrapper browserWrapper = null;
try {
    browserWrapper = checkBrowserPool.borrowBrowser(5, TimeUnit.MINUTES);
    if (browserWrapper == null) {
        // 超时，放弃此任务
        continue;
    }
    // 使用浏览器处理任务
    doWork(browserWrapper);
} finally {
    // 确保归还，即使任务异常也不泄漏浏览器
    if (browserWrapper != null) {
        checkBrowserPool.returnBrowser(browserWrapper);
    }
}
```

## 创建单个浏览器实例

### 关键：每个浏览器必须独立的 Playwright 实例

```java
private CheckBrowserWrapper createBrowser(int index) {
    // 重要：不共享Playwright实例，Playwright非线程安全
    Playwright playwright = Playwright.create();

    BrowserType.LaunchOptions options = new BrowserType.LaunchOptions()
        .setHeadless(true)
        .setArgs(List.of(
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-blink-features=AutomationControlled",  // 隐藏自动化标识
            "--disable-dev-shm-usage",
            "--window-size=1920,1080"
        ));

    // 核查池：绑定Clash代理
    if (needsProxy()) {
        QingGuoProxyDTO proxy = qingGuoProxyService.getProxy();
        options.setProxy(new Proxy()
            .setServer(proxy.getHost() + ":" + proxy.getPort())
            .setUsername(proxy.getUsername())
            .setPassword(proxy.getPassword()));
    }

    Browser browser = playwright.chromium().launch(options);

    return CheckBrowserWrapper.builder()
        .browserId("check-browser-" + index)
        .playwright(playwright)
        .browser(browser)
        .inUse(false)
        .build();
}
```

## 反检测脚本注入（AntiDetectionScripts）

在每个新建 `Page` 上执行，隐藏自动化特征：

```javascript
// 第1层：隐藏 webdriver 标识
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

// 第2层：伪造 Chrome 运行时
window.chrome = { runtime: {}, loadTimes: function(){}, csi: function(){}, app: {} };

// 第3层：Canvas 指纹扰动（随机微小噪点）
const originalGetImageData = CanvasRenderingContext2D.prototype.getImageData;
CanvasRenderingContext2D.prototype.getImageData = function(x, y, w, h) {
    const imageData = originalGetImageData.apply(this, arguments);
    for (let i = 0; i < imageData.data.length; i += 100) {
        imageData.data[i] = imageData.data[i] ^ (Math.random() * 2 | 0);
    }
    return imageData;
};

// 第4层：随机化硬件并发数（防止通过CPU核数识别爬虫）
Object.defineProperty(navigator, 'hardwareConcurrency', {
    get: () => Math.floor(Math.random() * 4) + 4  // 4-8核
});
```

## FastCheckBrowserPool 的差异（激进资源拦截）

FastCheck 池专为速度优化，在每个新建 Page 上额外开启资源拦截：

```java
page.route("**/*", route -> {
    String resourceType = route.request().resourceType();
    // 拦截图片、字体、媒体资源（只需要网络请求，不需要渲染）
    if (List.of("image", "font", "media", "stylesheet").contains(resourceType)) {
        route.abort();
    } else {
        route.resume();
    }
});
```

## 踩坑记录

### 坑1：Playwright 实例非线程安全，必须每个浏览器独立实例

**错误做法**：多个 `Browser` 对象共享一个 `Playwright` 实例：

```java
// 错误！Playwright非线程安全
Playwright sharedPlaywright = Playwright.create();
Browser browser1 = sharedPlaywright.chromium().launch();
Browser browser2 = sharedPlaywright.chromium().launch();
```

**现象**：并发任务触发 `IllegalStateException: Playwright instance already closed` 或随机崩溃。

**正确做法**：每个 `BrowserWrapper` 持有独立的 `Playwright` 实例（内存开销可接受，稳定性保证）。

---

### 坑2：池大小=0时的空指针

配置 `system.checkConcurrency=0` 表示"关闭核查功能"。此时 `availableBrowsers` 和 `threadPool` 均为 null。业务代码调用 `borrowBrowser()` 时必须先检查：

```java
public CheckBrowserWrapper borrowBrowser(long timeout, TimeUnit unit) {
    // 关键判断：池未初始化直接返回null
    if (!initialized || shutdown || threadPool == null) {
        log.warn("浏览器池未初始化或已关闭");
        return null;
    }
    // ...
}
```

---

### 坑3：借用超时后未归还导致池永久缩小

```java
// 错误：超时时直接continue，但borrowBrowser()已返回null，无需归还
// 正确：借用返回null时，不进入finally的归还逻辑（wrapper == null，跳过）
CheckBrowserWrapper wrapper = pool.borrowBrowser(5, TimeUnit.MINUTES);
if (wrapper == null) {
    // 超时，但此时不需要归还（借用未成功）
    continue;
}
// 借用成功后，必须finally归还
try {
    doWork(wrapper);
} finally {
    pool.returnBrowser(wrapper);  // 无论如何归还
}
```

反模式：在业务逻辑抛出异常时忘记归还，导致池中浏览器越来越少，最终所有任务都在等待超时。

## 复用价值

1. **专用池隔离模式**：不同业务场景的有限资源（浏览器/连接/线程）应按场景创建独立池，而不是共用一个大池加标签区分。

2. **`BlockingQueue` 借用/归还模板**：`poll(timeout)` + `offer()` + `finally归还` 三段式是有限资源池的标准实现，适用于任何需要限流的资源管理。

3. **`InitializingBean` + `DisposableBean`**：Spring 管理的重型资源（浏览器、连接池、线程池）的标准生命周期实现方式，比 `@PostConstruct` + `@PreDestroy` 更可靠（`InitializingBean` 在所有属性注入完成后调用）。

4. **配置值=0禁用功能**：通过将池大小配置为0实现"按需启用/关闭某类功能"，不需要额外的 `enabled` 开关，代码路径更清晰。
