---
title: ask-ct Windsurf官方登录与OTT令牌获取
category: 项目经验
direction: AI项目
project: ask-ct
tags:
  - Windsurf
  - 官方登录API
  - OTT令牌
  - protobuf
  - 认证流程
scenes:
  - Firebase登录失败后需要替代的官方认证方案
  - 通过邮箱密码获取可注入Windsurf扩展的apiKey
  - VS Code扩展内实现Windsurf账号的真实登录态切换
pitfalls:
  - Firebase API返回INVALID_LOGIN_CREDENTIALS但官网能登录（两套认证体系）
  - session_token调RegisterUser返回的不是apiKey而是session_token本身
  - GetOneTimeAuthToken需要三个header缺一不可
  - protobuf请求体构造错误导致400
  - auth1_token不能直接调RegisterUser（返回401 unauthenticated）
related:
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-windsurf账号池与智能切号
    note: 本文是登录获取apiKey的上游流程，对方是拿到apiKey后注入切号的下游
  - type: 互补方案
    doc: 项目经验/AI项目/ask-ct-Windsurf认证体系逆向分析
    note: 本文侧重登录流程的API调用实现，对方侧重认证体系的逆向分析方法和经验总结
  - type: 替代方案
    doc: 项目经验/AI项目/ppt-ai-bot-用户认证体系
    note: 两者都涉及认证体系，但Windsurf是逆向分析第三方认证，PPT-AI-Bot是自建JWT认证
capabilities:
  - 三步官方登录获取OTT令牌（password/login → PostAuth → GetOneTimeAuthToken）
  - protobuf请求体构造与varint编码
  - 多认证体系识别与正确通道选择
created: 2026-04-19
complexity: ⭐⭐⭐⭐
---

## 业务背景

ask-ct 的账号模块需要通过邮箱密码登录 Windsurf，获取可注入扩展的 `apiKey`。此前一直使用 Firebase `signInWithPassword` API，但该 API 对部分账号始终返回 `INVALID_LOGIN_CREDENTIALS`，而同样的账号在 Windsurf 官网能正常登录。

**核心矛盾**：Windsurf 官网使用的认证体系与 Firebase 是两套完全独立的系统，Firebase 接口并非 Windsurf 的真实登录通道。

通过 Playwright 抓包分析官网登录流程，发现 Windsurf 使用的是自研的 `_devin-auth` 认证体系，最终通过 `GetOneTimeAuthToken` API 获取 `ott$xxx` 格式的令牌，该令牌可直接注入 Windsurf 扩展完成登录。

## 官方登录完整流程

### 流程概览

```
邮箱密码 → password/login → auth1_token
                                    ↓
                              WindsurfPostAuth → session_token + account_id
                                                    ↓
                                              GetOneTimeAuthToken → ott$xxx (apiKey)
```

### 步骤1：密码登录

**请求**：

```
POST https://windsurf.com/_devin-auth/password/login
Content-Type: application/json
Origin: https://windsurf.com
Referer: https://windsurf.com/account/login
```

**请求体**：

```json
{
  "email": "user@example.com",
  "password": "xxx"
}
```

**响应**：

```json
{
  "token": "auth1_vnpdip2kashw6gn6awfnp6ryizhhywzvg2fkpnkj7nmzj7tdo4gq",
  "user_id": "user-2f1190a1980f48c4acdaaee7ce0fbb62",
  "email": "user@example.com"
}
```

> 前置步骤：可先调 `POST /_devin-auth/connections` 检查邮箱是否存在及是否设置了密码（`auth_method.has_password`），避免无效登录尝试。

### 步骤2：WindsurfPostAuth

**请求**：

```
POST https://windsurf.com/_backend/exa.seat_management_pb.SeatManagementService/WindsurfPostAuth
Content-Type: application/proto
Connect-Protocol-Version: 1
```

**请求体**（protobuf）：

```
field 1 (wire type 2, length-delimited) = auth1_token 字符串
```

构造方式：

```javascript
const protoBody = Buffer.concat([
    Buffer.from([0x0A]),           // field 1, wire type 2
    encodeVarint(token.length),     // varint 编码的长度
    Buffer.from(token, 'utf8')     // auth1_token 原文
]);
```

**varint 编码函数**：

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

**响应**（protobuf，需正则提取）：

```
field 1: devin-session-token$eyJhbGciOi...（JWT格式）
field 2: account-160acebe0dca453bb5eb0ecdd0457c95
field 3: auth1_xxxx（回传）
```

提取方式：

```javascript
const sessionToken = text.match(/devin-session-token\$[a-zA-Z0-9._-]+/)?.[0];
const accountId = text.match(/account-[a-f0-9]+/)?.[0];
```

### 步骤3：GetOneTimeAuthToken（核心 — 获取apiKey）

**请求**：

```
POST https://windsurf.com/_backend/exa.seat_management_pb.SeatManagementService/GetOneTimeAuthToken
Content-Type: application/proto
Connect-Protocol-Version: 1
X-Devin-Session-Token: devin-session-token$xxx
X-Devin-Account-Id: account-xxx
X-Devin-Auth1-Token: auth1_xxx
```

**请求体**（protobuf）：

```
field 1 (wire type 2) = session_token 字符串
```

> ⚠️ 三个 header 缺一不可，缺少任何一个都会导致认证失败。

**响应**（protobuf）：

```
field 1: ott$AFGN3NhaWbEVKIfjF0lEmvL20kQovQbKrV2UXwUrj3c
```

提取方式：

```javascript
const ottToken = text.match(/ott\$[a-zA-Z0-9_-]+/)?.[0];
```

**此 `ott$xxx` 就是可注入 Windsurf 扩展的 apiKey**，与官网 `/editor/show-auth-token` 页面展示的 token 格式完全一致。

## 关键踩坑记录

### 1. Firebase 与官方认证是两套独立体系

| 对比项 | Firebase | 官方 _devin-auth |
|--------|----------|-----------------|
| 登录URL | `identitytoolkit.googleapis.com/v1/accounts:signInWithPassword` | `windsurf.com/_devin-auth/password/login` |
| 请求格式 | JSON（含clientType/returnSecureToken） | JSON（仅email/password） |
| 返回令牌 | `idToken`（JWT，含Firebase声明） | `auth1_token`（自定义格式） |
| 获取apiKey | `idToken` → RegisterUser → `devin-synthetic-apikey$xxx` | `auth1_token` → PostAuth → `session_token` → GetOneTimeAuthToken → `ott$xxx` |
| 可靠性 | 部分账号返回INVALID_LOGIN_CREDENTIALS | 官网正常登录的账号均可成功 |

**结论**：Firebase 接口可能已非 Windsurf 的主要认证通道，官方已切换到自研 `_devin-auth` 体系。

### 2. session_token 不能替代 idToken 调 RegisterUser

用 `session_token` 调用 `register.windsurf.com/.../RegisterUser`，返回的 field 1 是 `devin-session-token$xxx` 而非 `devin-synthetic-apikey$xxx`。RegisterUser 只接受 Firebase idToken，不接受 session_token。

**正确路径**：用 `session_token` 调 `GetOneTimeAuthToken` 获取 `ott$xxx`。

### 3. auth1_token 不能直接调 RegisterUser

用 `auth1_token` 调 RegisterUser 返回 `401 unauthenticated: invalid token`。auth1_token 只能用于 WindsurfPostAuth 换取 session_token。

### 4. GetOneTimeAuthToken 的三个 header 缺一不可

从浏览器抓包看，该请求携带三个关键 header：

```
X-Devin-Session-Token: devin-session-token$xxx
X-Devin-Account-Id: account-xxx
X-Devin-Auth1-Token: auth1_xxx
```

缺少任何一个都会导致认证失败。

### 5. protobuf 请求体构造

Windsurf 的 `_backend` API 使用 protobuf 格式，需要手动构造：

- **wire type 2**（length-delimited）：tag = `(field_number << 3) | 2`
- **varint 长度编码**：超过 127 的长度需要多字节编码
- **field 1** 的 tag 固定为 `0x0A`

## 与 Firebase 方案的对比

| 环节 | Firebase方案（旧） | 官方API方案（新） |
|------|-------------------|-----------------|
| 登录 | Firebase signInWithPassword | `/_devin-auth/password/login` |
| 中间令牌 | idToken | auth1_token → session_token |
| 获取apiKey | RegisterUser（需idToken） | GetOneTimeAuthToken（需session_token） |
| apiKey格式 | `devin-synthetic-apikey$xxx` | `ott$xxx` |
| 可靠性 | 部分账号失败 | 所有官网可登录账号均成功 |
| 请求步骤 | 2步 | 3步 |

两种 apiKey 格式均可注入 Windsurf 扩展，功能等价。

## 实现要点

### Node.js 完整示例

```javascript
// 步骤1: 密码登录
const loginRes = await httpsRequest({
    hostname: 'windsurf.com', path: '/_devin-auth/password/login',
    method: 'POST',
    headers: { 'Content-Type': 'application/json' }
}, JSON.stringify({ email, password }));
const { token: auth1Token } = JSON.parse(loginRes.text);

// 步骤2: PostAuth
const postAuthBody = Buffer.concat([
    Buffer.from([0x0A]), encodeVarint(auth1Token.length), Buffer.from(auth1Token)
]);
const postAuthRes = await httpsRequest({
    hostname: 'windsurf.com',
    path: '/_backend/exa.seat_management_pb.SeatManagementService/WindsurfPostAuth',
    method: 'POST',
    headers: { 'Content-Type': 'application/proto', 'Connect-Protocol-Version': '1' }
}, postAuthBody);
const sessionToken = postAuthRes.text.match(/devin-session-token\$[\w.-]+/)?.[0];
const accountId = postAuthRes.text.match(/account-[a-f0-9]+/)?.[0];

// 步骤3: GetOneTimeAuthToken
const ottBody = Buffer.concat([
    Buffer.from([0x0A]), encodeVarint(sessionToken.length), Buffer.from(sessionToken)
]);
const ottRes = await httpsRequest({
    hostname: 'windsurf.com',
    path: '/_backend/exa.seat_management_pb.SeatManagementService/GetOneTimeAuthToken',
    method: 'POST',
    headers: {
        'Content-Type': 'application/proto', 'Connect-Protocol-Version': '1',
        'X-Devin-Session-Token': sessionToken,
        'X-Devin-Account-Id': accountId,
        'X-Devin-Auth1-Token': auth1Token
    }
}, ottBody);
const apiKey = ottRes.text.match(/ott\$[\w-]+/)?.[0];
```

### 集成到 AccountService.ts 的要点

1. **新增 `officialLogin` 方法**：实现三步官方登录流程
2. **优先级调整**：`firebaseLogin` 失败后回退到 `officialLogin`，或直接优先使用官方方案
3. **apiKey 格式兼容**：`ott$xxx` 与 `devin-synthetic-apikey$xxx` 均可注入 Windsurf 扩展，`injectTokenToWindsurf` 无需修改
4. **token 缓存适配**：缓存结构需同时支持 idToken 和 session_token + auth1_token 两种令牌组合
