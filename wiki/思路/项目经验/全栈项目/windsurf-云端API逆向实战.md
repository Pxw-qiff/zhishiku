---
title: Windsurf 云端 API 逆向实战
category: 项目经验
direction: 全栈项目
project: ask-ct
tags:
  - Protobuf
  - gRPC
  - Connect协议
  - 云端API逆向
  - 账号池
  - OpenAI网关
scenes:
  - 逆向闭源IDE的云端AI推理接口
  - 将私有gRPC服务转换为OpenAI兼容API
  - 多账号池化调用AI模型接口
pitfalls:
  - CDP捕获的metadata不完整（332B vs 3116B）
  - session_token时效性导致请求过期
  - Connect帧headers不兼容导致415错误
  - proto定义字段名与运行时语义不一致（num_tokens实际是kind）
  - 大量"看似必需"字段其实可选
capabilities:
  - 渐进式API逆向（捕获→重放→半构建→纯构建）
  - JWT动态获取与缓存机制
  - 逐字段排除法确定最小必需字段集
related:
  - type: 泛化提取
    doc: 逆向/协议逆向/protobuf-grpc逆向方法论
    note: 本文是 Windsurf 项目的具体实战案例，通用方法论已提取为独立文档
created: 2026-04-24
complexity: ⭐⭐⭐⭐⭐
---

# Windsurf 云端 API 逆向实战

> ask-ct 项目核心能力：逆向 Windsurf IDE 的云端 AI 推理接口，实现 OpenAI 兼容的 API 网关。
>
> 通用方法论见 [[protobuf-grpc逆向方法论]]

## 一、项目背景

### 目标

将 Windsurf IDE 的私有云端 AI 接口（gRPC Connect 协议）转换为标准 OpenAI/Anthropic 兼容 API，支持多账号池化调用。

### 技术栈

- **协议**：gRPC Connect（Protobuf + HTTP/1.1）
- **云端**：`server.self-serve.windsurf.com`
- **客户端**：Windsurf Language Server（Go 编译，~140MB）
- **网关**：Node.js Express → OpenAI/Anthropic 兼容端点
- **账号池**：57+ 账号自动切换，配额管理，failover 重试

### 核心挑战

Windsurf 的 AI API 完全私有，没有任何公开文档：
- 请求使用 Protobuf 编码，非 JSON
- 认证依赖 Language Server 运行时生成的 `user_jwt` 和复杂 `Metadata`
- 协议帧格式是 Connect 变体，非标准 gRPC

---

## 二、逆向历程（四个阶段）

### Phase 1：捕获重放（耗时约 3 天）

**方法**：启动 headless LS → 指向本地 HTTP 代理 → 捕获完整请求 → 修改用户消息 → 重发。

**关键发现**：
- 云端**无 nonce、无时间戳绑定**，请求可在 session_token 有效期内无限重放
- Headers 必须精确匹配 Connect 协议要求
- 请求体完整保留所有字段才能通过校验

**成果**：验证了云端 API 可被第三方调用，建立了可工作的捕获-重放原型。

**痛点**：依赖 140MB LS 进程，启动慢（15s+），per-account 捕获管理复杂。

### Phase 2：Protobuf Schema 提取（耗时约 1 天）

**方法**：用 gzip 扫描法从 LS 二进制中提取所有 FileDescriptorProto。

**成果**：
- **31 个 `.proto` 文件**，覆盖全部消息结构
- **17 个服务、876 个方法**的完整定义
- 核心消息全字段映射：`GetChatMessageRequest`（26 字段）、`Metadata`（32 字段）、`ChatMessagePrompt`（19 字段）

**关键交叉验证**：提取的 proto 定义与之前通过字节分析猜测的字段映射准确率 > 95%。唯一例外：`ChatMessagePrompt.f4` proto 定义为 `num_tokens`，但运行时实际承载 `kind` 语义（值为 23/99/100）。

### Phase 3：半构建模式（耗时约 1 天）

**方法**：metadata 仍从 LS 捕获，但请求体其他字段（prompt、tools、model 等）完全从 proto 定义构建。

**关键实验 —— 逐字段排除法**：
- 将捕获请求的 26 个字段逐个置空，观察云端返回的错误类型
- 发现大量"看似必需"的字段实际可选：
  - f8 (configuration) → 可选
  - f9 (experiment_config, 4617B) → 可选
  - f12 (tool_choice) → 可选
  - f13/f15/f20 → 可选
  - f31 (settings, 762B 配置块) → **完全可选**
- **最终确认的唯一必需常量：f7 = 5 (request_type)**

### Phase 4：纯 API 模式（耗时约 0.5 天）✅

**关键突破 —— GetUserJwt API 发现**：

通过分析 proto 定义，发现 `auth_pb.AuthService` 中有 `GetUserJwt` 方法。测试发现：

```
POST /exa.auth_pb.AuthService/GetUserJwt
Host: server.self-serve.windsurf.com
Content-Type: application/connect+proto

请求体: { metadata: { ide_name, extension_version, api_key(session_token), locale, ide_version, extension_name } }
响应: { user_jwt: "eyJ..." }  ← 1568B JWT，有效期 ~15 分钟
```

**意义**：`user_jwt`（之前以为是 LS 内部运行时状态）实际可通过独立 API 获取，仅需 6 个可硬编码的基础字段。这彻底消除了对 LS 进程的依赖。

**实现**：
- `fetchUserJwt(sessionToken)`：调用 GetUserJwt API + JWT 缓存 + 并发去重
- `_buildPureMetadata(sessionToken, jwt)`：从零构建 Metadata（11 个字段）
- `_buildPureRequestBody(opts)`：完整请求体构建
- `chat()` 改造：纯 API 模式优先 + LS 捕获自动回退

---

## 三、失败尝试与教训

### 尝试 1：CDP 直接捕获 metadata → 构造请求

**失败原因**：CDP 拦截到的 metadata 只有 332B（前端可见字段），LS 实际发出 3116B。缺少 6 个关键字段：

| 字段 | 名称 | 大小 | CDP 可见 |
|------|------|------|----------|
| f5 | os | 158B | ❌ |
| f8 | hardware | 174B | ❌ |
| f16 | ls_timestamp | 12B | ❌ |
| f21 | user_jwt | 1592B | ❌ |
| f27 | id | 64B | ❌ |
| f31 | settings | 764B | ❌ |

**教训**：客户端可能在拦截点之后补充大量认证字段，不能假设拦截到的就是完整请求。

### 尝试 2：手动模拟缺失字段

**失败原因**：模拟 `os`/`hardware` 后 metadata 从 332B 增到 791B，仍返回 `internal error`。因为 `user_jwt`(f21) 无法离线伪造。

**教训**：不要试图逐个伪造缺失字段，应该寻找获取它们的**正规途径**（API 调用）。

### 尝试 3：Content-Type 踩坑

多次因 headers 不正确返回 415：
- ❌ `application/proto` → 必须是 `application/connect+proto`
- ❌ `content-encoding: gzip` → 必须用 `connect-content-encoding: gzip`

**教训**：Connect 协议有自己的 header 命名空间，不能假设与标准 HTTP 通用。

---

## 四、核心协议结构

### GetChatMessageRequest 最小必需字段

```text
f1:  Metadata        → 纯构建（11 个字段，含 GetUserJwt 获取的 JWT）
f2:  string prompt    → 系统提示词
f3:  repeated prompts → 消息列表（含 kind=100 标记）
f7:  varint 5         → request_type（唯一必需常量）
f10: repeated tools   → 工具定义（可为空）
f16: string           → cascade_id（UUID，每次新生成）
f21: string           → chat_model_uid（如 swe-1-6）
f22: string           → execution_id（UUID，每次新生成）
```

### GetChatMessageResponse 流式响应

```text
f3:  delta_text       → 文本增量
f6:  delta_tool_calls → 工具调用增量
f9:  delta_thinking   → 思考链增量
f5:  stop_reason      → 停止原因
```

### 认证链路

```text
session_token（CDP 获取，长期有效）
    ↓ GetUserJwt API
user_jwt（~15 分钟有效，带缓存 + 自动续期）
    ↓ 写入 Metadata.f21
完整 Metadata → GetChatMessageRequest.f1
```

---

## 五、性能对比

| 指标 | Phase 1 捕获重放 | Phase 4 纯 API |
|------|-----------------|----------------|
| 首次请求延迟 | 5-35s (LS 启动+捕获) | ~200ms (GetUserJwt) |
| 后续请求延迟 | ~0ms (缓存命中) | ~0ms (JWT 缓存) |
| 进程资源占用 | LS 子进程+代理+管道 | 无额外进程 |
| 稳定性 | 受 LS 端口/进程冲突影响 | 仅依赖 HTTPS |
| 维护复杂度 | per-account capture 管理 | 仅需 session_token |

---

## 六、关键经验总结

1. **先跑通再优化**：捕获重放虽然笨重，但第一天就验证了可行性，为后续优化建立了信心基线
2. **二进制不是黑盒**：Go 编译的二进制天然嵌入完整 proto 定义，是逆向 gRPC 服务的金矿
3. **逐字段排除法**：不要假设任何字段必需，系统性地逐个移除并观察行为
4. **寻找正规途径**：`user_jwt` 看似只有 LS 内部能生成，实际有公开 API 可获取。关键是仔细阅读提取的 proto 服务定义
5. **保持回退路径**：纯 API 模式实现时保留了 LS 捕获回退，确保新方案失败时不影响可用性
6. **交叉验证**：每个推测都用实际请求验证——proto 定义说 `num_tokens` 但实际传的是 `kind`，文档不等于实现
