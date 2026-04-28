# FastAPI依赖注入与JWT认证体系

**摘要**：> 来源项目：PPT-AI-Bot — 完整的用户认证体系，含JWT双Token、Redis黑名单、熔断降级
**标签**：#FastAPI #JWT #依赖注入 #Token黑名单
**创建日期**：2026-04-09

---

# FastAPI依赖注入与JWT认证体系

> 来源项目：PPT-AI-Bot — 完整的用户认证体系，含JWT双Token、Redis黑名单、熔断降级

---

## 一、依赖注入层级设计

FastAPI的 `Depends()` 机制实现分层认证，从基础到高级逐级组合：

```python
# 第1层：获取数据库会话
async def get_db():
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()

# 第2层：获取当前用户（强制认证）
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    token = credentials.credentials
    # 检查Token黑名单
    if await is_token_blacklisted(token):
        raise HTTPException(401, "令牌已失效")
    payload = verify_token(token)
    user = await db.get(User, payload.get("sub"))
    if not user or not user.is_active:
        raise HTTPException(401, "用户不存在或已禁用")
    return user

# 第3层：管理员权限
async def get_current_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "需要管理员权限")
    return user

# 第4层：订阅额度检查
async def check_subscription_quota(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    sub_service = SubscriptionService(db)
    if not await sub_service.check_ppt_quota(user.id):
        raise HTTPException(402, "本月PPT额度已用完")
    return user
```

### 可选认证

对于同时支持游客/登录用户的接口，使用 `auto_error=False`：

```python
security_optional = HTTPBearer(auto_error=False)

async def get_current_user_optional(
    credentials = Depends(security_optional),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    if not credentials:
        return None
    # ... 正常验证逻辑，失败返回None而非抛异常
```

---

## 二、JWT双Token机制

| Token类型 | 有效期 | 用途 |
|-----------|--------|------|
| access_token | 30分钟 | 接口认证，短期有效 |
| refresh_token | 7天 | 刷新access_token，长期有效 |

**刷新流程：**
1. access_token过期 → 前端拦截401响应
2. 使用refresh_token调用 `/auth/token/refresh`
3. 后端签发新的双Token，旧refresh_token加入黑名单（Rotation）
4. 前端用新Token重放原请求

---

## 三、Token黑名单（Redis）

### 3.1 核心设计

- **存储**：Redis SET，key为Token的SHA256哈希（不存原始Token）
- **TTL**：与Token本身过期时间一致，过期自动清除
- **场景**：logout、Token Rotation

```python
def _token_key(token: str) -> str:
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return f"token_blacklist:{token_hash}"

async def blacklist_token(token: str, ttl_seconds: int = None):
    r = await _get_redis()
    await r.setex(_token_key(token), ttl_seconds, "1")

async def is_token_blacklisted(token: str) -> bool:
    r = await _get_redis()
    return await r.exists(_token_key(token)) > 0
```

### 3.2 熔断器模式

Redis不可用时不能阻塞所有请求，引入熔断器降级放行：

```python
_consecutive_failures: int = 0
_CIRCUIT_BREAKER_THRESHOLD = 3      # 连续失败3次开启熔断
_CIRCUIT_BREAKER_COOLDOWN = 30      # 熔断冷却30秒

def _is_circuit_open() -> bool:
    if _consecutive_failures >= _CIRCUIT_BREAKER_THRESHOLD:
        elapsed = time.monotonic() - _last_failure_time
        if elapsed < _CIRCUIT_BREAKER_COOLDOWN:
            return True  # 熔断期内，跳过Redis查询
        # 冷却结束，允许一次探测
    return False
```

**降级策略：** 熔断期间跳过黑名单检查，放行所有Token。牺牲部分安全性换取系统可用性。

---

## 四、自定义异常体系

统一继承 `HTTPException`，每个异常自带状态码和错误码：

```python
class AppException(HTTPException):
    def __init__(self, status_code, detail, error_code="APP_ERROR"):
        super().__init__(status_code=status_code, detail=detail)
        self.error_code = error_code

class NotFoundError(AppException):      # 404
class AuthorizationError(AppException): # 403
class QuotaExceededError(AppException): # 402
class ExternalServiceError(AppException): # 502
```

---

## 五、实践经验

1. **依赖链可复用**：`get_current_user` 作为基础依赖，管理员/额度检查在其上叠加
2. **可选认证**：`auto_error=False` 让同一接口兼容游客和登录用户
3. **Token哈希存储**：黑名单不存原始Token，避免Redis泄露导致Token可直接使用
4. **熔断器必须有**：Redis宕机不应导致全站不可用，降级放行比全站403好
5. **Refresh Token Rotation**：每次刷新后旧Token立即失效，降低Token泄露风险

## 相关页面

