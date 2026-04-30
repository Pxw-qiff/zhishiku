---
title: ask-ct Windsurf认证体系逆向分析
category: 项目经验
direction: AI项目
project: ask-ct
tags:
  - 逆向分析
  - Playwright抓包
  - protobuf
  - 认证体系
  - 多通道登录
scenes:
  - 第三方服务登录失败需要逆向分析官方认证流程
  - 识别同一产品中并存的多个认证体系并选择正确通道
  - 从浏览器网络请求中还原完整的API调用链
pitfalls:
  - 误把Firebase当唯一认证通道导致部分账号无法登录
  - protobuf响应直接按field编号硬编码解析导致字段错位
  - 只看前端代码忽略服务端渲染内嵌的数据来源
  - 用错误类型的token调API导致返回数据结构不同
  - 只抓登录请求遗漏了关键的token交换步骤
related:
  - type: 互补方案
    doc: 项目经验/AI项目/ask-ct-Windsurf官方登录与OTT令牌获取
    note: 本文侧重逆向分析方法论和认证体系识别经验，对方侧重登录流程的具体API实现
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-windsurf账号池与智能切号
    note: 本文是逆向分析认证体系的上游，对方是拿到apiKey后注入切号的下游
  - type: 同源模式
    doc: 项目经验/AI项目/浏览器自动化-反检测实战
    note: 两者都使用Playwright进行浏览器自动化，但本文侧重网络请求拦截抓包，对方侧重反检测和人类行为模拟
  - type: 同源模式
    doc: 项目经验/AI项目/Cloudflare-Turnstile验证码自动化突破
    note: 两者都涉及逆向分析第三方认证机制，但本文是API级别逆向，对方是验证码级别逆向
  - type: 替代方案
    doc: 项目经验/AI项目/ppt-ai-bot-用户认证体系
    note: 两者都涉及认证体系，但本文是逆向分析第三方认证，对方是自建JWT认证体系
  - type: 泛化提取
    doc: 逆向/爬虫/通用爬虫/playwright-SSR页面数据提取与API逆向
    note: 本文中的SSR数据识别、route拦截器抓包、protobuf正则提取、token交换链追踪等通用经验已提取为独立方法论文档
capabilities:
  - Playwright路由拦截器捕获服务端渲染内嵌数据
  - 多认证体系并存时的识别与通道选择方法论
  - protobuf无schema解析与字段推断
  - 逐步排除法定位关键API
created: 2026-04-19
complexity: ⭐⭐⭐⭐
---

## 业务背景

ask-ct 通过 Firebase `signInWithPassword` API 为 Windsurf 账号登录，但部分账号返回 `INVALID_LOGIN_CREDENTIALS`，而同样账号在 Windsurf 官网能正常登录。这触发了对 Windsurf 认证体系的逆向分析需求——**必须搞清楚官网到底用了什么认证通道，以及如何获取可注入扩展的 apiKey**。

## 逆向分析方法论

### 第一步：Playwright 抓包还原登录链路

**核心工具**：Playwright `page.route()` 拦截器，捕获所有非静态资源的请求和响应。

```javascript
await page.route('**/*', async (route) => {
    const request = route.request();
    const url = request.url();
    // 过滤掉静态资源和分析追踪
    if (!url.includes('google') && !url.includes('analytics') &&
        !url.includes('.js') && !url.includes('.css')) {
        capturedRequests.push({
            url, method: request.method(),
            headers: request.headers(),
            body: request.postData()
        });
    }
    await route.continue();
});
```

**关键发现**：

1. 登录流程不是一步到位，而是多步 token 交换链
2. 每一步的输出是下一步的输入，中间令牌类型不同
3. 最终的 apiKey 不在登录响应中，而是在一个独立的"获取令牌"API中

### 第二步：识别多认证体系并存

Windsurf 至少存在两套独立的认证体系：

| 体系 | 入口 | 令牌格式 | apiKey获取方式 | 状态 |
|------|------|---------|--------------|------|
| Firebase | `identitytoolkit.googleapis.com` | `idToken`(JWT) | RegisterUser → `devin-synthetic-apikey$xxx` | 部分账号失败 |
| 官方 _devin-auth | `windsurf.com/_devin-auth` | `auth1_token` + `session_token` | GetOneTimeAuthToken → `ott$xxx` | 全部可用 |

**识别信号**：

- 官网登录请求 URL 不含 `firebase` 或 `googleapis`
- 官网请求体只有 `email/password`，没有 Firebase 特有的 `clientType`/`returnSecureToken`
- 官网返回的令牌格式是 `auth1_xxx` 而非 JWT

**方法论**：当第三方服务的"标准"API失败时，**必须检查该服务是否有自研的替代认证通道**。不要假设第三方SDK就是唯一入口。

### 第三步：定位关键API — 逐步排除法

在 `/editor/show-auth-token` 页面看到了 `ott$xxx` 格式的apiKey，但不知道是哪个请求返回的。排查过程：

1. **先看页面源码**：token 是服务端渲染内嵌的，不是客户端JS动态获取
2. **用 Playwright route 拦截器重新加载页面**：捕获所有请求
3. **过滤掉无关请求**（Google Analytics、静态资源、Next.js RSC预取）
4. **锁定关键请求**：`GetOneTimeAuthToken` — 这是唯一一个返回 `ott$` 前缀数据的API

**排除法要点**：

- `GetCurrentUser`：虽然名字暗示能获取用户信息，但返回的是 protobuf 格式的用户详情，不含 apiKey
- `RegisterUser`：用 session_token 调用返回的是 session_token 本身，不是 apiKey — 说明该API只接受 Firebase idToken
- `GetPreapprovalForUser`、`GetUsers`：业务查询API，与认证无关
- **最终锁定**：`GetOneTimeAuthToken` — 请求体含 session_token，响应含 `ott$xxx`

### 第四步：protobuf 无 schema 解析

Windsurf 的 `_backend` API 使用 protobuf 但不提供 `.proto` 文件。解析策略：

**请求体构造**（从抓包数据推断）：

1. 抓包看到请求体以 `\n` (0x0A) 开头 → field 1, wire type 2 (length-delimited)
2. 后面紧跟 varint 编码的长度 + 字符串内容
3. 部分请求体末尾有 `\x10\x01 \x20\x01` → field 2 = 1, field 4 = 1（布尔标志位）

**响应体解析**（正则提取法）：

```javascript
// protobuf 响应中的字符串字段可以直接用正则提取
const sessionToken = text.match(/devin-session-token\$[\w.-]+/)?.[0];
const accountId = text.match(/account-[a-f0-9]+/)?.[0];
const ottToken = text.match(/ott\$[\w-]+/)?.[0];
```

> **经验**：当没有 protobuf schema 时，对于 string 类型的字段，直接对二进制响应做 UTF-8 解码后用正则匹配，比手写 protobuf 解析器更可靠、更快。只有当字段是嵌套 message 或数值类型时才需要真正的 protobuf 解析。

**varint 编码要点**：

- 长度 ≤ 127 时单字节
- 长度 > 127 时多字节，每个字节的最高位表示"还有后续字节"
- 编码函数：

```javascript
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

## 关键经验总结

### 1. "官网能登录但API失败"时必须怀疑认证通道不同

这是最重要的信号。如果用户在官网能正常操作，但通过"标准"API失败，**不要在标准API上死磕**，应该立即：

1. 用 Playwright 复现官网操作
2. 抓包对比官网请求与你的API请求
3. 找出差异（URL、请求体格式、令牌类型）

### 2. 服务端渲染页面的数据来源需要额外追踪

`/editor/show-auth-token` 页面的 `ott$xxx` 是服务端渲染内嵌的，不是客户端JS发起的AJAX请求返回的。这意味着：

- 单纯看 DevTools Network 面板的 XHR/Fetch 是不够的
- 需要用 Playwright route 拦截器捕获**页面加载时的所有请求**（包括服务端发起的API调用）
- 或者直接分析页面 HTML 源码找到内嵌数据，再反推是哪个API返回的

### 3. 同一API对不同类型token返回不同结构

`RegisterUser` 是一个典型案例：

- 用 Firebase `idToken` 调用 → field 1 = `devin-synthetic-apikey$xxx`（apiKey）
- 用 `session_token` 调用 → field 1 = `devin-session-token$xxx`（原样返回token）

**教训**：不能假设同一API对不同认证方式返回相同结构。当API行为不符合预期时，**先确认传入的token类型是否正确**，而不是怀疑API本身有问题。

### 4. 多步token交换链中每步令牌用途不同

Windsurf 认证链中的三种令牌各有严格的使用范围：

| 令牌 | 来源 | 可用于 | 不可用于 |
|------|------|--------|---------|
| `auth1_token` | password/login | WindsurfPostAuth | RegisterUser(401)、GetOneTimeAuthToken |
| `session_token` | WindsurfPostAuth | GetOneTimeAuthToken、GetCurrentUser | RegisterUser(返回自身) |
| `ott$xxx` | GetOneTimeAuthToken | 注入Windsurf扩展 | 不再用于API调用 |

**教训**：逆向分析时必须完整追踪每步令牌的流向，不能跳步使用。

### 5. 抓包时的过滤策略

抓包时需要过滤掉大量无关请求，但**过滤条件不能太激进**：

- ✅ 过滤：Google Analytics、广告追踪、静态资源（js/css/woff/png）
- ✅ 过滤：Next.js RSC 预取请求（`?_rsc=` 参数的GET请求）
- ❌ 不过滤：`_backend` 开头的API请求（这些是核心业务API）
- ❌ 不过滤：`_devin-auth` 开头的认证请求
- ❌ 不过滤：`/api/` 开头的内部API

### 6. 从反混淆源码辅助验证

除了抓包，还可以从 Windsurf 扩展的反混淆代码中验证发现：

- `extension.deobfuscated.js` 中的 `FirebaseAuthService.signInWithEmailPassword` 确认了 Firebase 登录的请求格式
- 但反混淆代码**只包含 Firebase 通道**，不包含 `_devin-auth` 通道 — 说明官方扩展本身也只用 Firebase
- 这解释了为什么扩展的 Firebase 登录会失败：**Firebase 可能已经不再是 Windsurf 的主要认证通道**

## 逆向分析流程模板

当遇到"第三方服务API失败但官网正常"的情况时，按以下流程操作：

```
1. 复现官网操作 → Playwright 自动化 + route 拦截
2. 抓包对比 → 找出官网请求与已知API的差异
3. 识别认证体系 → URL前缀、请求体格式、令牌类型
4. 追踪令牌链 → 每步输出是什么，下一步输入需要什么
5. 定位目标API → 从最终结果（如apiKey）反推是哪个API返回的
6. 构造请求 → protobuf或JSON格式，逐步验证
7. 集成实现 → 将验证通过的流程编码到项目中
```
