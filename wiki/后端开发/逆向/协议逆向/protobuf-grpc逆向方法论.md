---
title: Protobuf + gRPC Connect 协议逆向方法论
category: 逆向
direction: 协议逆向
tags:
  - Protobuf
  - gRPC
  - Connect协议
  - Go二进制逆向
  - 协议帧解析
scenes:
  - 闭源gRPC服务的API逆向与调用
  - Go编译二进制中提取Protobuf定义
  - 无SDK情况下手写Protobuf编解码
  - 从请求捕获到纯API构建的渐进式逆向
pitfalls:
  - gzip块误判（二进制中含大量非proto的gzip资源）
  - Connect帧的content-encoding与connect-content-encoding混淆
  - proto定义字段名与运行时实际语义不一致
  - Protobuf varint编码的大数溢出
capabilities:
  - Go二进制Protobuf提取（gzip扫描法）
  - Protobuf手写编解码器（无schema）
  - gRPC Connect协议帧解析与构建
  - 渐进式逆向方法论（捕获→重放→半构建→纯构建）
related:
  - type: 同源模式
    doc: 项目经验/全栈项目/windsurf-云端API逆向实战
    note: 本文是通用方法论提取，对方是 Windsurf 项目的具体实战案例与踩坑记录
created: 2026-04-24
complexity: ⭐⭐⭐⭐
---

# Protobuf + gRPC Connect 协议逆向方法论

> 从闭源 gRPC 服务（Go 编译二进制）中提取完整 Protobuf 定义，手写编解码器，逐步实现纯 API 调用的通用方法。

## 一、适用场景

- 目标服务使用 **gRPC** 或 **Connect 协议**（Protobuf 编码 + HTTP），无公开 API 文档
- 只有编译后的客户端二进制（Go / C++ / Rust），没有 `.proto` 源文件
- 需要绕过官方客户端，直接构造请求调用云端 API
- 典型目标：SaaS 产品的私有 gRPC 接口、IDE 插件的云端推理 API

---

## 二、Go 二进制 Protobuf 提取

### 原理

Go 的 `protoc-gen-go` 编译器将 **FileDescriptorProto**（`.proto` 文件的序列化描述）以 **gzip 压缩**形式嵌入二进制：

```go
// 编译器自动生成
var file_api_server_proto_rawDescGZIP []byte = {
    0x1f, 0x8b, ...  // gzip magic bytes
}
```

搜索二进制中的 gzip magic bytes (`1f 8b 08`) → 解压 → 用 `FileDescriptorProto` 反序列化，即可还原完整 proto 定义。

### 提取脚本

```python
#!/usr/bin/env python3
"""从 Go 二进制中提取 Protobuf FileDescriptorProto"""
import sys, gzip, io
from google.protobuf import descriptor_pb2

def find_gzip_blocks(data):
    """搜索所有 gzip 压缩块"""
    positions = []
    start = 0
    while True:
        pos = data.find(b'\x1f\x8b\x08', start)
        if pos == -1: break
        positions.append(pos)
        start = pos + 1
    return positions

def try_decompress(data, offset, max_size=1024*1024):
    """尝试从指定偏移解压 gzip 数据"""
    for try_len in [4096, 16384, 65536, 262144, max_size]:
        chunk = data[offset:offset + try_len]
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(chunk)) as f:
                return f.read()
        except Exception:
            continue
    return None

def parse_descriptor(raw_bytes):
    """尝试解析为 FileDescriptorProto"""
    try:
        fd = descriptor_pb2.FileDescriptorProto()
        fd.ParseFromString(raw_bytes)
        if fd.name or fd.message_type or fd.service:
            return fd
    except Exception:
        pass
    return None

# 主流程
with open(sys.argv[1], 'rb') as f:
    data = f.read()

keyword = sys.argv[2] if len(sys.argv) > 2 else None
positions = find_gzip_blocks(data)
print(f"找到 {len(positions)} 个 gzip 块")

for pos in positions:
    raw = try_decompress(data, pos)
    if not raw: continue
    fd = parse_descriptor(raw)
    if not fd: continue
    if keyword and keyword.lower() not in str(fd).lower(): continue
    print(f"\n✅ {fd.name} (偏移: 0x{pos:x})")
    for msg in fd.message_type:
        print(f"  message {msg.name}: {len(msg.field)} fields")
    for svc in fd.service:
        print(f"  service {svc.name}: {len(svc.method)} methods")
```

```bash
# 用法
python extract_proto.py target_binary.exe              # 提取全部
python extract_proto.py target_binary.exe ChatMessage   # 搜索特定消息
```

### 关键注意事项

- **误判过滤**：二进制中可能有上千个 gzip 块（图标、字体等），必须用 `ParseFromString` + 有效性检查过滤
- **跨文件引用**：部分消息只有 `type_name` 引用而无完整定义，需在其他 gzip 块中搜索
- **字段编号跳跃**：Proto3 允许不连续编号（废弃/预留字段），按 `field.number` 排序即可
- **嵌套枚举**：搜索枚举名可能搜不到，需搜枚举值名（如 `CHAT_MESSAGE_SOURCE_USER`）

---

## 三、Protobuf 手写编解码（无 Schema）

当只需要**读写特定字段**而不是完整消息时，可以不依赖 `.proto` 文件直接操作 wire format。

### Wire Type 速查

| Wire Type | 含义 | 编码方式 |
|-----------|------|----------|
| 0 | Varint | int32, int64, uint32, uint64, bool, enum |
| 1 | 64-bit | fixed64, sfixed64, double |
| 2 | Length-delimited | string, bytes, embedded messages, repeated |
| 5 | 32-bit | fixed32, sfixed32, float |

### 核心编解码函数（JavaScript）

```javascript
// === 解码 ===
function decodeVarint(buf, pos) {
  let result = 0, shift = 0;
  while (pos < buf.length) {
    const b = buf[pos++];
    result |= (b & 0x7f) << shift;
    if (!(b & 0x80)) return { value: result, pos };
    shift += 7;
  }
  throw new Error('Varint 未终止');
}

function decode(buf) {
  const fields = {};
  let pos = 0;
  while (pos < buf.length) {
    const tag = decodeVarint(buf, pos); pos = tag.pos;
    const fieldNum = tag.value >>> 3;
    const wireType = tag.value & 0x07;
    let value;
    if (wireType === 0) {
      const v = decodeVarint(buf, pos); pos = v.pos; value = v.value;
    } else if (wireType === 2) {
      const len = decodeVarint(buf, pos); pos = len.pos;
      value = buf.slice(pos, pos + len.value); pos += len.value;
    } else if (wireType === 1) {
      value = buf.slice(pos, pos + 8); pos += 8;
    } else if (wireType === 5) {
      value = buf.slice(pos, pos + 4); pos += 4;
    }
    if (!fields[fieldNum]) fields[fieldNum] = [];
    fields[fieldNum].push(value);
  }
  return fields;
}

// === 编码 ===
function encodeVarint(value) {
  const bytes = [];
  while (value > 0x7f) {
    bytes.push((value & 0x7f) | 0x80);
    value >>>= 7;
  }
  bytes.push(value & 0x7f);
  return Buffer.from(bytes);
}

function encodeField(fieldNum, wireType, data) {
  const tag = encodeVarint((fieldNum << 3) | wireType);
  if (wireType === 0) return Buffer.concat([tag, encodeVarint(data)]);
  if (wireType === 2) {
    const buf = typeof data === 'string' ? Buffer.from(data, 'utf-8') : data;
    return Buffer.concat([tag, encodeVarint(buf.length), buf]);
  }
  return Buffer.concat([tag, data]);
}

// === 便捷函数 ===
function getString(fields, num) {
  return fields[num]?.[0]?.toString('utf-8');
}
function getVarint(fields, num) {
  const v = fields[num]?.[0];
  return typeof v === 'number' ? v : undefined;
}
```

### 实用技巧

- **读取嵌套消息**：`decode(fields[1][0])` — 对 length-delimited 字段递归解码
- **修改单个字段**：解码 → 替换目标字段数组 → 按字段编号顺序重新编码所有字段
- **repeated 字段**：`fields[3]` 是数组，每个元素是一个值（varint 或 Buffer）
- **大数安全**：JavaScript `>>>` 运算符只能处理 32 位，超大 varint 需用 BigInt

---

## 四、gRPC Connect 协议

### 协议概述

Connect 是 gRPC 的 HTTP 兼容变体（由 Buf 团队开发），使用标准 HTTP POST + Protobuf 编码。与原始 gRPC 相比不需要 HTTP/2，可通过普通 HTTPS 代理调试。

### 请求格式

```http
POST /package.Service/Method HTTP/1.1
Host: api.example.com
Content-Type: application/connect+proto
Connect-Protocol-Version: 1
Connect-Content-Encoding: gzip
Connect-Accept-Encoding: gzip
User-Agent: connect-go/1.18.1 (go1.26.1)
```

**Headers 踩坑**：
- ❌ `content-type: application/proto` → 必须是 `application/connect+proto`
- ❌ `content-encoding: gzip` → 必须用 `connect-content-encoding: gzip`（Connect 专用头）
- ❌ 缺少 `connect-protocol-version: 1` → 协议版本不匹配

### 帧格式

Connect 流式响应由多个帧组成：

```
┌──────────┬──────────────┬──────────────────┐
│ flags(1) │ length(4,BE) │ payload(N bytes) │
└──────────┴──────────────┴──────────────────┘

flags:
  0x00 = 数据帧（payload 为 protobuf，可能 gzip 压缩）
  0x01 = 数据帧 + gzip 压缩
  0x02 = Trailer 帧（JSON 格式的结束标记或错误信息）
```

### 帧解析（JavaScript）

```javascript
function parseConnectFrames(buffer) {
  const frames = [];
  let pos = 0;
  while (pos + 5 <= buffer.length) {
    const flags = buffer[pos];
    const len = buffer.readUInt32BE(pos + 1);
    if (pos + 5 + len > buffer.length) break;
    const payload = buffer.slice(pos + 5, pos + 5 + len);
    pos += 5 + len;

    if (flags & 0x02) {
      // Trailer 帧
      const text = payload.toString('utf-8');
      frames.push({ type: 'trailer', text });
    } else {
      // 数据帧：检查是否 gzip
      let data = payload;
      if (data[0] === 0x1f && data[1] === 0x8b) {
        data = zlib.gunzipSync(data);
      }
      frames.push({ type: 'data', data });
    }
  }
  return frames;
}

// 构建请求帧（gzip 压缩）
function buildConnectFrame(protoBody) {
  const compressed = zlib.gzipSync(protoBody);
  const frame = Buffer.alloc(5 + compressed.length);
  frame[0] = 0x01;  // flags: gzip
  frame.writeUInt32BE(compressed.length, 1);
  compressed.copy(frame, 5);
  return frame;
}
```

---

## 五、渐进式逆向方法论

从零逆向一个闭源 gRPC 服务的推荐路径，每个阶段都能独立产出价值：

### Phase 1：捕获重放

```
目标：验证"能不能调通"
方法：代理捕获真实请求 → 原样重发 → 确认云端接受
产出：确认协议格式、headers 要求、认证机制
关键问题：session 有效期多长？是否有 nonce/时间戳绑定？
```

- 启动本地 HTTP 代理 → 修改客户端指向代理 → 捕获完整请求（headers + body）
- 验证重放窗口：立即重放 vs 延迟重放 → 确认是否有防重放机制
- **结论模板**："请求可在 N 分钟内重放，无 nonce，仅依赖 session_token 时效"

### Phase 2：字段修改

```
目标：识别"哪些字段可改"
方法：解码捕获请求 → 逐字段替换 → 观察云端反应
产出：可控字段清单、必需字段清单
关键问题：哪些字段是签名/校验的输入？改了会报错？
```

- 解码 Protobuf（用手写编解码器）→ 替换用户内容字段 → 重新编码发送
- 逐个字段置空/修改，观察服务端返回的错误（`internal_error` / `failed_precondition` / `unauthenticated`）
- 记录字段必需性矩阵

### Phase 3：Schema 提取

```
目标：获得完整消息结构
方法：从二进制中提取 proto 定义 / 从流量分析推断
产出：完整字段名、类型、编号映射表
关键问题：哪些字段是运行时生成的？哪些可以硬编码？
```

- 使用 gzip 扫描法提取 FileDescriptorProto（见第二节）
- 交叉验证：提取的定义 vs 实际捕获字节 → 确认字段映射正确

### Phase 4：纯 API 构建

```
目标：完全脱离原始客户端
方法：从零构建每个字段 → 逐步减少对捕获的依赖
产出：独立的 API 客户端，无需运行原始客户端
关键技巧：逐字段排除法——把捕获的字段逐个替换为自建值，
         观察哪个导致失败 → 定位必需字段的最小集合
```

- 先混合模式：认证字段从捕获复用 + 业务字段自建
- 逐步替换认证字段：发现认证 token 的获取 API → 独立获取
- 最终确认**最小必需字段集**：大量"看似必需"的字段实际可选

### 方法论总结

```
探测 → 捕获 → 重放验证 → 字段修改 → Schema提取 → 字段排除 → 纯构建
  ↑                                                           │
  └────────── 每个阶段失败时回退上一步并补充信息 ──────────────┘
```

**核心原则**：
1. **先跑通再优化**：重放能跑通就先跑，别急着从零构建
2. **逐字段排除法**：把捕获请求的字段逐个置空，缩小"真正必需"的范围
3. **交叉验证**：每个发现都用实际请求验证，不信任文档/定义中的"必填"标注
4. **保持回退路径**：每个优化阶段都保留回退到上一阶段的能力

---

## 六、工具链推荐

| 工具 | 用途 | 备注 |
|------|------|------|
| Python + `protobuf` 包 | Go 二进制 proto 提取 | `pip install protobuf` |
| Node.js `zlib` | Connect 帧的 gzip 压解 | 内置模块 |
| mitmproxy / 自写 HTTP 代理 | 请求捕获 | Connect 走 HTTP/1.1，普通代理即可 |
| Chrome CDP | 浏览器/Electron 应用的网络拦截 | `Network.requestWillBeSent` |
| HxD / 010 Editor | 二进制手动分析 | 定位 gzip magic bytes |
| `strings` 命令 | 快速确认目标字符串存在 | `strings binary \| grep keyword` |

---

## 七、常见问题速查

| 问题 | 原因 | 解决 |
|------|------|------|
| 415 Unsupported Media Type | Content-Type 错误 | 用 `application/connect+proto` |
| 400 Bad Request | Connect 帧格式错误 | 检查 5 字节帧头 (flags + length) |
| `unauthenticated` | session/token 过期或缺失 | 刷新认证信息 |
| `failed_precondition` | 必需字段缺失 | 用逐字段排除法定位缺失项 |
| `internal error` | 字段类型/编码错误 | 对比捕获请求的原始字节确认编码 |
| gzip 解压失败 | 数据不是 gzip 或被截断 | 检查帧长度、确认 flags 位 |
| varint 溢出 | 大数超过 JS 32 位安全范围 | 改用 BigInt 或分段处理 |
