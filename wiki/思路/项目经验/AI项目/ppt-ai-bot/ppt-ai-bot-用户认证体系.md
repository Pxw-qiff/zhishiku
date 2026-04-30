---
title: AI SaaS平台多端用户认证体系
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - JWT
  - Redis黑名单
  - 熔断器
  - 微信OAuth
  - 短信验证码
  - Redis限流
  - Token Rotation
scenes:
  - PPT-AI-Bot需要手机/邮箱/微信三种方式都能登录，共用一套Token体系
  - AI SaaS产品需要多端登录，且防止Token被盗后继续使用
  - 产品经理说：用户退出后Token要立即失效，不能被截获后重复使用
pitfalls:
  - Token重放攻击
  - Redis断连黑名单失效
  - 阿里云SMS签名校验失败
  - SDK同步调用阻塞事件循环
  - 微信OAuth code只能使用一次
created: 2026-04-10
complexity: ⭐⭐⭐⭐
capabilities:
  - JWT认证与Token管理
  - 熔断器模式与降级策略
---

# AI SaaS平台多端用户认证体系

> PPT-AI-Bot 的完整用户认证方案：三种登录方式 + JWT双Token + Redis黑名单 + 熔断降级 + 接口限流，解决 AI SaaS 平台从认证到防滥用的全套问题。

---

## 业务背景

PPT-AI-Bot 面向 ToC 用户，需要满足：
- **多种入口**：手机验证码（快速注册）、邮箱密码（传统方式）、微信扫码（社交登录）
- **Token 安全**：用户退出后旧 Token 必须立即失效；refresh_token 被截获不能反复换取新 token
- **Redis 容错**：Redis 挂了，认证系统不能完全瘫痪
- **接口防刷**：登录/短信等高危接口要防暴力枚举和短信轰炸

这些需求共同构成一套完整的认证体系，涉及 `AuthService`、`SMSService`、`token_blacklist`、`rate_limiter` 四个模块。

---

## 业务规则与数据设计

### 用户表关键字段

```python
class User(Base):
    __tablename__ = "users"

    id             = Column(UUID)                  # 主键
    phone          = Column(String, unique=True)   # 手机号（验证码登录用）
    email          = Column(String, unique=True)   # 邮箱（密码登录用）
    hashed_password = Column(String)               # bcrypt 哈希
    wechat_openid  = Column(String, unique=True)   # 微信 OpenID
    google_id      = Column(String, unique=True)   # Google ID（预留）
    is_active      = Column(Boolean)               # 账号是否启用
    is_admin       = Column(Boolean)               # 是否管理员
```

**设计要点**：三种登录方式的唯一标识（phone/email/wechat_openid）各自独立，互不依赖，允许用户只注册一种。

### Token 设计

| Token 类型 | 有效期 | 用途 |
|-----------|-------|------|
| access_token | 15 分钟 | 请求认证，放 Authorization 头 |
| refresh_token | 7 天 | 刷新 access_token，不用于请求 |

### Redis Key 规范

| 用途 | Key 格式 | TTL |
|-----|---------|-----|
| Token 黑名单 | `token_blacklist:{SHA256(token)}` | 与 token 过期时间一致 |
| 短信验证码 | `sms:code:{phone}` | 300 秒（5分钟） |
| 短信发送间隔 | `sms:interval:{phone}` | 60 秒 |
| 接口限流 | `rate:{endpoint}:ip:{ip}` | 自定义窗口秒数 |

---

## 完整实现流程

### 流程一：手机验证码登录

```
前端发送短信请求 → check_rate_limit（IP限流：5min内10次）
                 → SMSService.send_verification_code
                    ├─ Redis检查发送间隔（60秒防刷）
                    ├─ 生成6位随机码，setex(sms:code:{phone}, 300s)
                    └─ 调用阿里云SMS SDK（放入线程池，避免阻塞）

前端提交验证码 → check_rate_limit（手机号维度限流）
              → AuthService.login_by_phone
                 ├─ SMSService.verify_code → Redis对比 → 成功删除key
                 ├─ 查用户表 → 不存在则自动创建
                 ├─ 新用户：自动创建免费订阅
                 └─ 返回 user 对象

登录成功 → create_tokens(user)
         ├─ access_token（15min）
         └─ refresh_token（7天）
```

### 流程二：微信 OAuth 登录

```
前端拿到微信授权 code → AuthService.login_by_wechat(code)
  ├─ 第一步：code → access_token + openid
  │   GET api.weixin.qq.com/sns/oauth2/access_token
  ├─ 第二步：access_token + openid → 用户信息（nickname/headimgurl）
  │   GET api.weixin.qq.com/sns/userinfo
  ├─ 第三步：按 wechat_openid 查用户
  │   ├─ 不存在 → 创建用户 + 创建免费订阅
  │   └─ 已存在 → 更新 nickname/avatar_url（微信资料可能变化）
  └─ 返回 user 对象 → create_tokens
```

### 流程三：Token 刷新（Rotation 机制）

```
客户端发送 refresh_token → AuthService.refresh_access_token
  ├─ 1. 检查黑名单：is_token_blacklisted(refresh_token)
  │      └─ 已在黑名单 → 拒绝（可能是重放攻击）
  ├─ 2. 验证签名和有效期
  ├─ 3. 验证 payload.type == "refresh"
  ├─ 4. 查用户是否仍活跃
  ├─ 5. 旧 refresh_token 加入黑名单（TTL=7天）← Rotation 核心
  └─ 6. 颁发全新的 access_token + refresh_token 对
```

**Rotation 的意义**：refresh_token 用一次就换，即使被截获，攻击者用了一次后，合法用户再用时就会发现 token 已在黑名单从而感知被攻击。

### 流程四：退出登录

```
AuthService.logout(access_token, refresh_token)
  ├─ access_token  → blacklist_token(ttl=15min)
  └─ refresh_token → blacklist_token(ttl=7天)
```

---

## 关键代码实现

### Redis 黑名单 + 熔断器

```python
# token_blacklist.py

# 熔断器状态
_consecutive_failures: int = 0
_last_failure_time: float = 0
_CIRCUIT_BREAKER_THRESHOLD = 3   # 连续失败3次触发熔断
_CIRCUIT_BREAKER_COOLDOWN = 30   # 熔断后冷却30秒

def _is_circuit_open() -> bool:
    """检查熔断器是否开启"""
    if _consecutive_failures >= _CIRCUIT_BREAKER_THRESHOLD:
        elapsed = time.monotonic() - _last_failure_time
        if elapsed < _CIRCUIT_BREAKER_COOLDOWN:
            return True   # 仍在冷却期，跳过Redis
        # 冷却结束，允许一次探测请求
    return False

async def is_token_blacklisted(token: str) -> bool:
    """熔断器开启时直接放行（降级策略：宁可放行也不阻塞所有用户）"""
    if _is_circuit_open():
        return False   # Redis挂了，放行所有请求

    try:
        r = await _get_redis()
        key = _token_key(token)   # SHA256哈希，不存储原始token
        result = await r.exists(key) > 0
        _record_success()
        return result
    except (ConnectionError, TimeoutError) as e:
        _record_failure()
        _reset_redis()   # 重置连接，下次重新建立
        return False     # 降级放行
```

**熔断器状态机**：
```
正常 → [连续失败3次] → 熔断（跳过Redis）
熔断 → [冷却30秒后]  → 半开（允许1次探测）
半开 → [探测成功]    → 正常
半开 → [探测失败]    → 重置计时，继续熔断
```

### Token 存储使用 SHA256 哈希

```python
def _token_key(token: str) -> str:
    """避免在Redis中存储原始JWT token"""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return f"token_blacklist:{token_hash}"
```

原因：JWT token 本身包含用户信息，直接存入 Redis 若 Redis 被攻击会泄露信息。

### 接口限流器（原子性滑动窗口）

```python
async def check_rate_limit(key, max_attempts, window_seconds, error_message):
    r = await _get_redis()
    current = await r.get(key)
    if current and int(current) >= max_attempts:
        ttl = await r.ttl(key)
        raise HTTPException(429, f"{error_message}（请{ttl}秒后重试）")

    # pipeline 保证 INCR + EXPIRE 的原子性
    pipe = r.pipeline()
    pipe.incr(key)
    pipe.expire(key, window_seconds)
    await pipe.execute()

    # Redis不可用时降级放行，不阻塞正常业务
    except Exception as e:
        logger.error(f"限流检查失败（已降级放行）: {e}")
```

**原子性的重要性**：若 INCR 和 EXPIRE 分开执行，INCR 后服务崩溃，key 永不过期，导致用户永久被封。

### 阿里云 SMS 线程池调用

```python
async def _send_via_aliyun(self, phone: str, code: str):
    """同步SDK放入线程池，避免阻塞AsyncIO事件循环"""
    def _sync_send():
        # 阿里云SDK是同步的
        client = Dysmsapi20170525Client(config)
        template_param = json.dumps({"code": code}, separators=(',', ':'))
        response = client.send_sms_with_options(request, runtime)
        return response.body

    body = await asyncio.to_thread(_sync_send)  # 放入线程池执行
    if body.code != "OK":
        raise ValueError(f"短信发送失败: {body.message}")
```

---

## 遇到的问题与解决过程

### 问题1：阿里云 SMS 签名校验失败

**场景**：配置好 AccessKeyId/Secret 后，本地调用报 `SignatureDoesNotMatch` 错误。

**排查过程**：
1. 对比阿里云控制台密钥，发现配置读取时有首尾空格
2. 在日志中加入脱敏诊断输出 `ak_id[:6]*** (len={len(ak_id)})`
3. 发现 `.env` 中密钥值后有空格，`.strip()` 后解决

**解决**：SDK 调用前强制 `ak_id = settings.SMS_ACCESS_KEY_ID.strip()`，并在日志打印密钥长度帮助排查。

### 问题2：同步 SDK 阻塞 FastAPI 事件循环

**场景**：直接调用阿里云 SDK（同步库），导致在高并发时所有请求都等待 SMS 接口响应。

**根因**：FastAPI 运行在 AsyncIO 事件循环上，同步调用会占用整个 loop，其他协程无法执行。

**解决**：使用 `await asyncio.to_thread(_sync_send)` 将同步调用放入线程池，事件循环不被阻塞。

### 问题3：Redis 连接中断导致所有用户无法登录

**场景**：Redis 服务器重启时，所有请求因黑名单查询失败而被拒绝，系统完全不可用。

**根因**：初版直接抛出异常，上层没有兜底。

**解决**：引入熔断器模式——Redis 连续失败3次后进入30秒冷却期，冷却期内跳过黑名单查询（降级放行）。这是一种安全降级：短暂无法吊销 token，但系统可用性优先。

---

## 可复用经验

1. **熔断器适用场景**：任何依赖外部服务（Redis/第三方API）且失败不应阻塞主流程的场景，都应加熔断降级。关键参数：失败阈值（3次）、冷却时间（30秒）、降级策略（放行 vs 拒绝）。

2. **Token Rotation 是 refresh_token 安全的必要手段**：单纯延长 refresh_token 有效期会带来安全风险。Rotation 把每次刷新变成有状态操作，一旦 token 被重用就能检测到。

3. **同步 SDK 接入异步框架**：三方库是同步的，用 `asyncio.to_thread()` 包装即可。不要用 `loop.run_in_executor(None, func)`（更底层但等价），`to_thread` 语义更清晰。

4. **限流 key 设计**：`rate:{endpoint}:ip:{ip}` 格式兼顾了端点区分和 IP 维度，可以对不同接口设置不同阈值；IP 提取需要支持 `X-Forwarded-For`（反向代理场景）。

5. **Redis key 安全**：黑名单用 SHA256 哈希存储，不存原始 JWT，防止 Redis 数据泄露时 token 被提取。

---

## 适用场景

- ToC SaaS 产品需要多种登录方式，且需要严格的 Token 生命周期管理
- 任何使用 Redis 做认证状态的系统，都需要考虑 Redis 不可用时的降级策略
- 接入三方同步 SDK（支付、短信、云服务）到 FastAPI/asyncio 服务时
- 需要手机号短信验证码功能，且要防短信轰炸
