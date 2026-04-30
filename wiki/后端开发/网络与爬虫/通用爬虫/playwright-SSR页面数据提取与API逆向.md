---
title: Playwright SSR页面数据提取与API逆向
category: 逆向
direction: 爬虫
tech: 通用爬虫
tags:
  - Playwright
  - SSR
  - route拦截
  - API逆向
  - protobuf
scenes:
  - 服务端渲染页面中内嵌了目标数据但不知道API来源
  - 需要逆向分析第三方服务的完整认证链路
  - 从浏览器网络请求中还原后端API调用序列
pitfalls:
  - 只看DevTools XHR/Fetch遗漏了SSR页面加载时的服务端API调用
  - 过滤条件太激进导致关键API请求被过滤掉
  - protobuf响应直接按field编号硬编码解析导致字段错位
  - 同一API对不同类型token返回不同结构被误判为API异常
related:
  - type: 同源模式
    doc: 项目经验/AI项目/ask-ct-Windsurf认证体系逆向分析
    note: 本文是通用方法论提取，对方是Windsurf认证逆向的具体实战案例
  - type: 同源模式
    doc: 项目经验/AI项目/Playwright网络监听捕获直播流URL与画质分级
    note: 两者都用Playwright网络监听，但本文侧重route拦截器捕获SSR页面请求，对方侧重onRequest捕获流媒体URL
  - type: 同源模式
    doc: 项目经验/AI项目/浏览器自动化-反检测实战
    note: 两者都用Playwright，但本文侧重网络请求拦截与API逆向，对方侧重反检测和人类行为模拟
  - type: 互补方案
    doc: 逆向/JS逆向
    note: JS逆向侧重接口加密还原，本文侧重请求链路还原与数据来源定位
  - type: 互补方案
    doc: 逆向/爬虫/通用爬虫/apifox-文档站API批量抓取
    note: 两者都属于文档站/SSR 站点的数据提取，对方走站点提供的 .md 官方导出端点（零逆向、优先尝试），本文走 Playwright 拦截 SSR 内嵌数据（无导出端点时的兜底）
capabilities:
  - SSR页面内嵌数据识别与API来源反推
  - Playwright route拦截器全量请求捕获与过滤策略
  - protobuf无schema正则提取法
  - 多步token交换链追踪方法论
created: 2026-04-19
complexity: ⭐⭐⭐
---

## 核心问题

当你在一个网页上看到了目标数据（如token、用户信息、配置），但不知道它是从哪个API获取的——尤其是**服务端渲染（SSR）页面**，数据在HTML中内嵌而非客户端JS动态获取。此时需要从"看到数据"反推到"数据从哪来"。

## SSR vs CSR 数据来源识别

### 识别信号

| 特征 | SSR（服务端渲染） | CSR（客户端渲染） |
|------|-----------------|-----------------|
| 数据出现时机 | 页面HTML加载即包含 | 页面加载后JS异步获取 |
| DevTools Network | 看不到对应的XHR/Fetch | 能看到AJAX请求 |
| 页面源码 | `查看源代码` 能搜到数据 | `查看源代码` 找不到 |
| 典型框架 | Next.js RSC、Nuxt、Remix | React SPA、Vue SPA |

**关键判断**：如果在 DevTools Network 的 XHR/Fetch 中找不到返回目标数据的请求，但页面上确实有数据，大概率是SSR内嵌。

### SSR内嵌数据的两种形式

1. **`<script>` 标签内嵌JSON**：Next.js 常用 `__NEXT_DATA__` 或 RSC payload
2. **服务端直接调用API后渲染**：页面加载时服务端已经调用了后端API，结果嵌入HTML

对于第2种，**需要捕获页面加载时服务端发起的API调用**——这正是 Playwright route 拦截器的用武之地。

## Playwright route 拦截器捕获全量请求

### 为什么不用 DevTools Network

DevTools Network 只能看到浏览器端发出的请求。SSR页面的数据是服务端获取后直接渲染的，浏览器端看不到这个API调用过程。

### route 拦截器原理

```javascript
// 拦截所有请求，记录后放行
await page.route('**/*', async (route) => {
    const request = route.request();
    capturedRequests.push({
        url: request.url(),
        method: request.method(),
        headers: request.headers(),
        body: request.postData(),
        resourceType: request.resourceType()
    });
    await route.continue();
});
```

`page.route()` 在浏览器层面拦截，**包括页面导航本身触发的服务端请求**。当页面加载时，Next.js 服务端会发起API调用获取数据再渲染HTML——这些服务端请求虽然不在浏览器Network中显示，但 route 拦截器可以捕获到页面加载后浏览器发出的所有后续请求。

> **注意**：对于纯SSR场景（数据在服务端获取并嵌入HTML），route拦截器捕获的是浏览器端请求。若要捕获服务端请求，需要用 `page.goto()` 前后对比页面内容，或分析HTML源码中的内嵌数据再反推API。

### 完整捕获流程

```javascript
const capturedRequests = [];

// 1. 设置拦截器
await page.route('**/*', async (route) => {
    const request = route.request();
    const url = request.url();

    // 过滤静态资源和追踪
    if (shouldCapture(url, request.resourceType())) {
        const response = await route.fetch();
        const body = await response.text();

        capturedRequests.push({
            url,
            method: request.method(),
            headers: request.headers(),
            requestBody: request.postData(),
            responseBody: body,
            status: response.status(),
            contentType: response.headers()['content-type']
        });

        // 放行响应
        await route.fulfill({ response });
    } else {
        await route.continue();
    }
});

// 2. 导航到目标页面
await page.goto('https://target.com/page-with-data');

// 3. 分析捕获的请求
for (const req of capturedRequests) {
    if (req.responseBody.includes('target-data-pattern')) {
        console.log('找到目标数据来源:', req.url);
    }
}
```

### 过滤策略

**应该过滤**（减少噪音）：

| 类型 | URL特征 | 原因 |
|------|---------|------|
| 分析追踪 | `google-analytics`、`analytics`、`sentry` | 与业务无关 |
| 静态资源 | `.js`、`.css`、`.woff`、`.png`、`.ico` | 不含数据 |
| Next.js RSC预取 | `?_rsc=` 参数的GET请求 | 框架内部路由预取 |

**不应过滤**（可能含关键数据）：

| 类型 | URL特征 | 原因 |
|------|---------|------|
| 后端API | `/_backend/`、`/api/`、`/v1/`、`/v2/` | 核心业务API |
| 认证API | `/_auth/`、`/_devin-auth/`、`/login`、`/token` | 认证链路关键 |
| protobuf响应 | `Content-Type: application/proto` | 可能含目标数据 |

> **经验**：过滤条件宁宽勿严。多看几个无关请求的成本远低于遗漏关键请求。

## 从目标数据反推API

### 方法：逐步排除法

当页面上有目标数据但不知道来源时：

1. **先看页面HTML源码**：确认数据是SSR内嵌还是CSR动态获取
2. **用route拦截器重新加载页面**：捕获所有请求和响应
3. **在响应体中搜索目标数据特征**：如 `ott$`、`apiKey`、特定ID格式
4. **排除无关API**：根据API名称和返回内容判断
5. **锁定关键API**：唯一返回目标数据的请求

### 排除法判断规则

| API返回内容 | 判断 | 行动 |
|------------|------|------|
| 返回目标数据 | ✅ 锁定 | 分析请求参数和认证方式 |
| 返回同类型但不同值的数据 | ⚠️ 可能是参数不对 | 调整请求参数重试 |
| 返回用户/配置等无关数据 | ❌ 排除 | 记录但跳过 |
| 返回传入的token本身 | ⚠️ token类型可能不对 | 换一种token类型重试 |

## protobuf 无 schema 解析

当API使用 protobuf 但没有 `.proto` 文件时：

### 请求体构造

从抓包数据推断 protobuf 结构：

- 请求体以 `\n`（0x0A）开头 → **field 1, wire type 2**（length-delimited = 字符串）
- 后面紧跟 **varint 编码的长度** + 字符串内容
- 末尾可能有 `\x10\x01` → field 2 = 1（布尔标志位）

```javascript
// 构造 field 1 = 字符串 的 protobuf 请求体
function buildProtoField1(str) {
    const strBytes = Buffer.from(str, 'utf8');
    return Buffer.concat([
        Buffer.from([0x0A]),           // field 1, wire type 2
        encodeVarint(strBytes.length),
        strBytes
    ]);
}

function encodeVarint(value) {
    const bytes = [];
    while (value > 0x7f) {
        bytes.push((value & 0x7f) | 0x80);
        value >>>= 7;
    }
    bytes.push(value & 0x7f);
    return Buffer.from(bytes);
}
```

### 响应体解析（正则提取法）

**核心经验**：protobuf 中的 string 字段在二进制中以 UTF-8 编码存储，可以直接对响应做 UTF-8 解码后用正则匹配：

```javascript
const text = responseBuffer.toString('utf8');
const token = text.match(/ott\$[\w-]+/)?.[0];
const sessionId = text.match(/session-[a-f0-9]+/)?.[0];
```

**适用场景**：

| 字段类型 | 正则提取 | protobuf解析器 |
|---------|---------|---------------|
| string | ✅ 推荐 | 可用但过度 |
| 嵌套 message | ❌ 不可靠 | ✅ 必须 |
| 数值类型 | ❌ 不可靠 | ✅ 必须 |
| bool | ❌ 不可靠 | ✅ 必须 |

> **原则**：只有 string 类型字段才用正则提取。当字段是嵌套 message 或数值类型时，必须使用真正的 protobuf 解析器。

## 多步 token 交换链追踪

### 识别信号

当认证流程涉及多个API且每个API返回不同类型的令牌时，说明存在**多步token交换链**：

```
step1_output → step2_input → step2_output → step3_input → ...
```

### 追踪方法

1. **从登录入口开始**：记录第一个API的输入（email/password）和输出（token_A）
2. **搜索 token_A 在后续请求中的出现**：作为请求体字段或header
3. **记录每个API的输入token类型和输出token类型**
4. **直到找到最终目标数据**（如 apiKey）

### 令牌用途表模板

| 令牌 | 来源 | 可用于 | 不可用于 |
|------|------|--------|---------|
| token_A | step1 | step2 | step3(401) |
| token_B | step2 | step3、step4 | step1 |
| token_C | step3 | 最终目标 | 不再用于API调用 |

> **教训**：不能跳步使用令牌。每种令牌有严格的使用范围，用错令牌调API要么返回401，要么返回不同结构的数据。
