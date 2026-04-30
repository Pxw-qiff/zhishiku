---
title: Gemini多模态AI直播审核与分级重试提示词设计
category: 项目经验
direction: AI项目
project: Live-Recording-System
tags:
  - Gemini
  - 多模态AI
  - 结构化提示词
  - 分级重试
  - Base64图片
  - Mock测试
  - 提示词工程
scenes:
  - 需要AI批量判断图片内容是否符合特定业务格式要求
  - 用单次AI响应同时决定是否通过和后续重试策略
  - 本地测试不想消耗真实AI配额
pitfalls:
  - AI返回JSON被markdown围栏包裹导致解析失败
  - 连麦厅多窗口排列被误判为合格的连麦直播
  - 表情符号昵称未在提示词中说明导致AI误判无用户标识
  - 多APIKey轮询不加随机打乱导致第一个Key被打爆
related:
  - type: 同源模式
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/直播审核-最小json协议与7字段映射
    note: 两篇都服务直播截图审核，本文侧重 Gemini API 与提示词策略，对方侧重本地 Qwen3-VL 的最小协议映射与程序兜底
created: 2026-04-12
updated: 2026-04-17
complexity: ⭐⭐⭐⭐
capabilities:
  - Gemini多模态AI审核
---

# Gemini多模态AI直播审核与分级重试提示词设计

## 业务背景

系统每天需要核查数百到数千个直播间截图，判断是否符合"主播大窗+观众连麦小窗"的聊天直播格式。人工筛选成本高、不可持续；传统规则（颜色比例/人脸检测）准确率不足40%，大量误判。

引入 Gemini 多模态 AI 后，将截图以 Base64 编码传入，让 AI 直接"看图判断"。但仅返回 true/false 不够——不同类型的失败有不同的重试价值，因此设计了 `retry_type` 4级分类，让 AI 同时输出"是否通过"和"重试策略"。

## 提示词设计全文

```
你是直播审核专家。判断截图是否符合连麦聊天直播标准，返回JSON。
你的最核心要求是筛选：主屏幕单人且是真人和观众连线的图片

====================
核心标准（按优先级）
====================

【1. 主播位置 - 一票否决】
✅ 合格：主播真人，且是单人在主屏，占比>50%，主窗口最大
❌ 不合格：主屏是PPT/课件/商品/游戏/黑板等，主播在小窗口

【2. 连线模式】
✅ 合格：主屏（主播）+ 角落小窗口（5-15%），小窗口有用户标识
          用户标识包括：昵称文字/头像/用户ID/表情符号名称（如🌟小明）均可
❌ 不合格：左右/上下分屏、无小窗口、小窗口无任何用户标识
❌ 不合格：连麦厅模式（多个等大小的小窗口排列，没有一个明显主窗口）

【3. 内容类型】
✅ 合格：聊天/知识讲解/答疑互动
❌ 不合格：跳舞/唱歌/游戏/商品推销为主

【4. 真人要求】
✅ 合格：真人（遮挡/低头/侧脸/模糊均可，只要能看出是人）
❌ 不合格：AI虚拟人、广告遮挡>30%

====================
判断流程（按序执行）
====================

步骤1：主播是否在主屏单人且>50%？ → 否则直接不合格(retry_type=3)
步骤2：是否有角落小窗口（面积5-15%）且有用户标识？ → 否则不合格
步骤3：内容类型是否为聊天/讲解/答疑？ → 否则不合格(retry_type=3)
步骤4：是否为真人直播？ → 否则不合格(retry_type=3)
步骤5：以上全部通过 → 合格

====================
重试类型
====================

retry_type=0：合格后不用重试（完全符合要求的）
retry_type=1：可快速重试（主播被遮挡、角度不佳、画面模糊、小窗暂时无用户）
retry_type=2：可慢速重试（连线状态不稳定、无法确定连麦是否在进行）
retry_type=3：永久不合格（布局错误、内容类型错、非真人、主播不在主屏）

====================
返回格式（纯JSON，不要任何其他文字）
====================

{"is_ok":true/false,"retry_type":0/1/2/3,"reason":"简短说明（中文，30字以内）"}
```

## 提示词设计关键决策

### 为什么使用4级 retry_type 而不是简单的 true/false

| 方案 | 问题 |
|------|------|
| 只返回 true/false | 所有失败一律等5分钟重试，浪费资源（永久不合格的直播间会被无限重试） |
| 返回 true/false + 原因文字 | 原因文字不标准，代码很难根据原因文字做分支判断 |
| 4级 retry_type | AI直接给出标准化重试策略，代码只需对整数做switch，业务意图清晰 |

### 一票否决规则的设计

提示词第1条"主播位置"设为**一票否决**，直接返回 `retry_type=3`（永久拒绝），不需要继续判断。这是因为：
- 主播不在主屏的直播间（如大屏幕PPT讲课）即使重试也不会变成连麦直播
- 提前结束判断节省AI思考步骤，返回更准确

### 表情符号昵称必须显式说明

早期版本未说明表情符号，AI遇到角落小窗里的 `🌟小明` 时，因为"看不到明确的文字昵称"而判断"无用户标识 → 不合格"。修复：在提示词中明确：`用户标识包括：昵称文字/头像/用户ID/表情符号名称（如🌟小明）均可`。

## 调用实现

### API双模式（官方 vs 中转）

```java
public CheckResult checkLiveContent(String screenshotPath) {
    // 读取截图并转Base64
    byte[] imageBytes = Files.readAllBytes(Path.of(screenshotPath));
    String base64Image = Base64.getEncoder().encodeToString(imageBytes);

    // 构造请求体
    GeminiRequest request = GeminiRequest.builder()
        .model(geminiConfig.getModel())     // gemini-2.0-flash-exp
        .contents(List.of(
            Content.builder()
                .parts(List.of(
                    Part.imageBase64(base64Image, "image/jpeg"),
                    Part.text(PROMPT)
                ))
                .build()
        ))
        .build();

    // 选择API端点
    String endpoint;
    if (StringUtils.hasText(geminiConfig.getApiEndpoint())) {
        // 中转API：使用自定义端点
        endpoint = geminiConfig.getApiEndpoint() + "/v1beta/models/"
            + geminiConfig.getModel() + ":generateContent";
    } else {
        // 官方API
        endpoint = "https://generativelanguage.googleapis.com/v1beta/models/"
            + geminiConfig.getModel() + ":generateContent?key=" + selectApiKey();
    }

    return callGeminiWithRetry(endpoint, request);
}
```

### 多APIKey轮询

```java
private String selectApiKey() {
    List<String> apiKeys = geminiConfig.getApiKeys();
    if (apiKeys == null || apiKeys.isEmpty()) {
        throw new RuntimeException("未配置Gemini API Key");
    }
    // 随机选择，避免总是打第一个Key
    return apiKeys.get(ThreadLocalRandom.current().nextInt(apiKeys.size()));
}
```

### 指数退避重试

```java
private CheckResult callGeminiWithRetry(String endpoint, GeminiRequest request) {
    int maxRetries = 3;
    long[] delays = {2000, 4000, 8000};  // 指数退避

    for (int i = 0; i < maxRetries; i++) {
        try {
            String responseBody = HttpRequest.post(endpoint)
                .header("Content-Type", "application/json")
                .body(JSONUtil.toJsonStr(request))
                .setConnectionTimeout(10000)
                .setReadTimeout(30000)
                .keepAlive(false)
                .execute().body();

            return parseGeminiResponse(responseBody);

        } catch (Exception e) {
            if (i < maxRetries - 1) {
                log.warn("Gemini调用失败，{}ms后重试（第{}/{}次）", delays[i], i + 1, maxRetries);
                Thread.sleep(delays[i]);
            } else {
                throw new RuntimeException("Gemini调用失败（重试" + maxRetries + "次）", e);
            }
        }
    }
    throw new RuntimeException("不可达代码");
}
```

### JSON响应解析（处理markdown围栏包裹）

```java
private CheckResult parseGeminiResponse(String responseBody) {
    // 提取AI生成的文本内容
    String textContent = extractTextFromGeminiResponse(responseBody);

    // 去除markdown围栏包裹（AI有时返回 ```json ... ``` 格式）
    String cleanJson = textContent.trim();
    if (cleanJson.startsWith("```")) {
        cleanJson = cleanJson.replaceAll("```json\\s*", "").replaceAll("```\\s*", "").trim();
    }

    // 解析JSON
    JSONObject json = JSONUtil.parseObj(cleanJson);
    return CheckResult.builder()
        .ok(json.getBool("is_ok", false))
        .retryType(json.getInt("retry_type", 3))
        .reason(json.getStr("reason", "解析失败"))
        .build();
}
```

## Mock测试模式

开发和测试时不消耗真实 API 配额，通过配置切换到 Mock 模式：

```yaml
gemini:
  mock-enabled: true
  mock-mode: RANDOM  # ALL_PASS / ALL_FAIL / RANDOM
  mock-pass-rate: 0.3  # RANDOM模式下30%通过率
```

```java
if (geminiConfig.isMockEnabled()) {
    return switch (geminiConfig.getMockMode()) {
        case "ALL_PASS" -> CheckResult.pass("Mock: 全部通过");
        case "ALL_FAIL" -> CheckResult.fail(3, "Mock: 全部永久拒绝");
        case "RANDOM" -> {
            double rate = geminiConfig.getMockPassRate();
            if (Math.random() < rate) {
                yield CheckResult.pass("Mock: 随机通过");
            } else {
                // 随机返回不同的失败类型
                int retryType = switch (ThreadLocalRandom.current().nextInt(3)) {
                    case 0 -> 1;   // 快速重试
                    case 1 -> 2;   // 慢速重试
                    default -> 3;  // 永久拒绝
                };
                yield CheckResult.fail(retryType, "Mock: 随机失败");
            }
        }
        default -> CheckResult.fail(3, "Mock: 未知模式");
    };
}
```

## 踩坑记录

### 坑1：连麦厅多窗口被误判为合格

**现象**：抖音"连麦厅"功能会显示多个用户的等大小小窗口（每个窗口10%左右，排成3x3格子），AI误判为"多个角落小窗口，有用户标识 → 合格"。

**修复**：提示词增加明确的排除条件：
```
❌ 不合格：连麦厅模式（多个等大小的小窗口排列，没有一个明显主窗口）
```

---

### 坑2：AI返回的JSON被markdown代码块包裹

**现象**：提示词要求"返回纯JSON，不要任何其他文字"，但偶发性 AI 仍然返回：
```
```json
{"is_ok":true,"retry_type":0,"reason":"符合要求"}
```
```
导致 `JSONUtil.parseObj()` 抛出解析异常。

**修复**：解析前先检测并剥离 ` ```json ` 和 ` ``` ` 标记（见上方解析代码）。

---

### 坑3：多APIKey不加随机导致第一个Key限速

**现象**：配置了3个API Key，但都在用第一个（按顺序取第0个），第一个Key被限速（429错误），另外两个Key几乎从未使用。

**修复**：改为 `ThreadLocalRandom.nextInt(apiKeys.size())` 随机选择，三个Key负载均衡。

## 复用价值

1. **结构化提示词设计**：让AI返回包含"决策结果+后续策略建议"的标准化JSON，而不仅仅是判断结论。这样代码可以直接用AI返回值驱动下游逻辑，不需要二次分析AI的文字原因。

2. **一票否决规则优先判断**：在多条件判断的提示词中，把最重要的"一票否决"条件放在最前面，明确说明"不满足则直接给出 retry_type=3，不继续判断"，减少AI"纠结"导致的判断不稳定。

3. **Mock模式标准化**：AI服务务必提供Mock模式（ALL_PASS/ALL_FAIL/RANDOM），让本地开发和自动化测试完全脱离真实API调用，三种模式可以覆盖不同测试场景。
