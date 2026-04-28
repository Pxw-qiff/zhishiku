# Redis熔断器与滑动窗口限流实践

**摘要**：> 来源项目：PPT-AI-Bot — 基于Redis的接口限流 + Token黑名单熔断降级
**标签**：#Redis #限流 #熔断器 #降级策略
**创建日期**：2026-04-09

---

# Redis熔断器与滑动窗口限流实践

> 来源项目：PPT-AI-Bot — 基于Redis的接口限流 + Token黑名单熔断降级

---

## 一、滑动窗口限流

### 1.1 核心实现

使用 Redis `INCR + EXPIRE` 的 Pipeline 原子操作实现简易滑动窗口：

```python
async def check_rate_limit(
    key: str,
    max_attempts: int,
    window_seconds: int,
    error_message: str = "操作过于频繁，请稍后再试",
):
    r = await _get_redis()
    current = await r.get(key)
    if current and int(current) >= max_attempts:
        ttl = await r.ttl(key)
        raise HTTPException(429, f"{error_message}（请{ttl}秒后重试）")

    # Pipeline保证原子性
    pipe = r.pipeline()
    pipe.incr(key)
    pipe.expire(key, window_seconds)
    await pipe.execute()
```

### 1.2 按IP限流便捷方法

```python
async def check_rate_limit_by_ip(request: Request, endpoint: str, ...):
    # 优先从 X-Forwarded-For 获取真实IP（反向代理场景）
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
    else:
        ip = request.headers.get("x-real-ip") or request.client.host
    key = f"rate:{endpoint}:ip:{ip}"
    await check_rate_limit(key, max_attempts, window_seconds)
```

### 1.3 典型使用场景

| 场景 | key格式 | 窗口 | 上限 |
|------|---------|------|------|
| 登录接口 | `rate:login:ip:{ip}` | 5分钟 | 10次 |
| 验证码校验 | `rate:verify:phone:{phone}` | 5分钟 | 5次 |
| 短信发送 | `rate:sms:phone:{phone}` | 1小时 | 10次 |

---

## 二、熔断器模式

### 2.1 问题场景

Redis宕机时，每次请求都会等待连接超时（3秒），严重拖慢接口响应。

### 2.2 熔断器实现

```python
_consecutive_failures: int = 0        # 连续失败次数
_last_failure_time: float = 0         # 上次失败时间
_CIRCUIT_BREAKER_THRESHOLD = 3        # 触发阈值
_CIRCUIT_BREAKER_COOLDOWN = 30        # 冷却秒数

def _is_circuit_open() -> bool:
    """熔断器是否处于开启（拒绝）状态"""
    if _consecutive_failures >= _CIRCUIT_BREAKER_THRESHOLD:
        elapsed = time.monotonic() - _last_failure_time
        if elapsed < _CIRCUIT_BREAKER_COOLDOWN:
            return True   # 熔断期内，跳过Redis
        # 冷却结束，允许一次探测请求
    return False

def _record_failure():
    """失败计数+1"""
    global _consecutive_failures, _last_failure_time
    _consecutive_failures += 1
    _last_failure_time = time.monotonic()

def _record_success():
    """成功重置"""
    global _consecutive_failures
    _consecutive_failures = 0
```

### 2.3 三态转换

```
关闭（正常） ──失败3次──→ 开启（熔断）
    ↑                        │
    │                    冷却30秒
    │                        ↓
    └──探测成功──── 半开（探测）
```

### 2.4 降级策略

| 功能 | 降级行为 | 风险 |
|------|----------|------|
| Token黑名单检查 | 直接放行，不检查黑名单 | 已logout的Token可短暂复用 |
| 接口限流 | 直接放行，不限流 | 可能遭受暴力攻击 |

**核心原则：** Redis是辅助安全层，不可用时不能阻塞核心业务。优先保可用性，次保安全性。

---

## 三、Redis连接最佳实践

```python
_redis_client = aioredis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    health_check_interval=30,            # 每30秒健康检查
    retry_on_error=[ConnectionError, TimeoutError],  # 自动重试
    socket_connect_timeout=3,            # 连接超时3秒
    socket_timeout=3,                    # 读写超时3秒
)
```

---

## 四、实践经验

1. **Pipeline原子操作**：INCR + EXPIRE 必须用Pipeline，否则INCR成功但EXPIRE失败会导致key永不过期
2. **真实IP提取**：反向代理后必须从 `X-Forwarded-For` 取IP，否则限的是Nginx的IP
3. **降级放行**：Redis异常的 except 块中不能 re-raise，必须静默处理
4. **熔断器是必须的**：没有熔断器时Redis宕机会导致每个请求多等3秒超时
5. **延迟初始化**：Redis客户端使用全局单例+延迟初始化，启动时Redis不可用不影响服务启动

## 相关页面

