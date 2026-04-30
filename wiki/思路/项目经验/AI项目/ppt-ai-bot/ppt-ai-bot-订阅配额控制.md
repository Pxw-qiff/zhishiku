---
title: SaaS订阅计划与多维度用量配额控制
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - 订阅系统
  - SaaS计费
  - 用量配额
  - 权益控制
  - SQLAlchemy
scenes:
  - PPT-AI-Bot要让免费用户每月只能生成5个PPT，付费用户无限
  - 做SaaS产品需要按功能和用量分级收费，不同计划享受不同权益
  - 产品经理说：免费用户不能导出PDF，也不能去掉水印
pitfalls:
  - 跨月重置遗漏导致用量不清零
  - 配额检查每次都访问数据库性能问题
  - 新用户未自动创建订阅导致配额检查崩溃
created: 2026-04-10
complexity: ⭐⭐⭐
capabilities:
  - SQLAlchemy ORM与异步查询
---

# SaaS订阅计划与多维度用量配额控制

> PPT-AI-Bot 的订阅体系：三层计划（free/pro/team）+ 多维度配额（PPT数/页数/AI搜索/模板/导出格式/水印）+ 月度自动重置，构建 SaaS 产品的完整用量控制闭环。

---

## 业务背景

PPT-AI-Bot 是 ToC 的 AI SaaS 产品，需要通过订阅分级来实现商业化：

- **免费用户**：可以体验核心功能，但有明显限制（PPT数/页数/水印/功能限制）
- **专业版用户**：解锁更多配额和高级功能（AI搜索/PDF导出/无水印）
- **团队版用户**：无限配额，团队协作

关键业务约束：
1. 用量是**月度重置**的，不是永久累计
2. 配额检查必须在**创建项目入口**拦截，不能等到生成完再检查
3. 用户注册时必须**自动创建免费订阅**，防止后续检查时找不到订阅记录

---

## 业务规则与数据设计

### 订阅计划表（SubscriptionPlan）

```python
class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    id = Column(String(50), primary_key=True)     # free / pro / team
    name = Column(String(100))                    # 免费版 / 专业版 / 团队版

    # 价格
    price_monthly = Column(Numeric(10, 2))        # 月付价格（元）
    price_yearly  = Column(Numeric(10, 2))        # 年付价格（元）

    # 用量配额
    ppt_quota_monthly     = Column(Integer)       # 每月PPT限额，-1=无限
    max_pages_per_ppt     = Column(Integer)       # 单份PPT最大页数
    ai_image_quota_monthly = Column(Integer)      # AI图片月限额，-1=无限

    # 功能权限
    ai_search_enabled     = Column(Boolean)       # 是否启用AI搜索
    template_access       = Column(String(20))    # basic/all/custom
    export_formats        = Column(String(100))   # 支持导出格式，逗号分隔："pptx,pdf"
    history_retention_days = Column(Integer)      # 历史保留天数，-1=永久
    has_watermark         = Column(Boolean)       # 是否有水印
    template_upload_quota = Column(Integer)       # 每月可上传模板数，-1=无限
```

**设计亮点**：`-1` 表示无限，避免在代码里写 `if plan == 'team': unlimited`，用统一的 `quota == -1` 判断。

### 用户订阅记录表（Subscription）

```python
class Subscription(Base):
    __tablename__ = "subscriptions"

    user_id  = Column(UUID, ForeignKey("users.id"), unique=True)  # 每用户唯一
    plan_id  = Column(String, ForeignKey("subscription_plans.id"))
    status   = Column(String)     # active / cancelled / expired

    # 计费周期
    billing_cycle        = Column(String)   # monthly / yearly
    current_period_start = Column(DateTime)
    current_period_end   = Column(DateTime)
    cancelled_at         = Column(DateTime)

    # 用量计数（月度）
    ppt_used_this_month      = Column(Integer, default=0)
    ai_image_used_this_month = Column(Integer, default=0)
    usage_reset_at           = Column(DateTime)   # 上次重置时间
```

**一对一关系**：`unique=True` 保证每个用户只有一条订阅记录，升级/降级都是原地更新这条记录。

### 三层计划对比（实际配置值）

| 维度 | free | pro | team |
|------|------|-----|------|
| PPT月限额 | 5 | 50 | -1（无限） |
| 单份最大页数 | 15 | 50 | 100 |
| AI搜索 | 否 | 是 | 是 |
| 导出格式 | pptx | pptx,pdf | pptx,pdf |
| 水印 | 有 | 无 | 无 |
| 模板上传配额 | 3 | 20 | -1 |
| 历史保留 | 7天 | 90天 | -1（永久） |

---

## 完整实现流程

### 注册时自动创建免费订阅

```
用户注册（任意方式）→ AuthService 创建 User → flush()
                   → SubscriptionService.create_free_subscription(user_id)
                      ├─ plan_id = "free"
                      ├─ status = "active"
                      ├─ current_period_end = now + 1个月
                      └─ usage_reset_at = now
                   → commit()
```

这是防御性设计：即使后续检查时 `get_user_subscription` 找不到记录，也会调用 `create_free_subscription` 补建，保证不崩溃。

### 创建项目时的配额门控

```
POST /projects → check_subscription_quota（FastAPI依赖项）
                 └─ SubscriptionService.check_ppt_quota(user_id)
                     ├─ get_user_subscription → 找不到则自动创建
                     ├─ get plan → 查 SubscriptionPlan 表
                     ├─ quota == -1 → 直接通过（无限计划）
                     ├─ _reset_monthly_usage_if_needed → 跨月自动重置
                     └─ ppt_used_this_month < ppt_quota_monthly → 通过/拒绝

通过 → 创建项目
拒绝 → 403 "PPT生成次数已达本月上限，请升级计划"
```

### 导出时的格式权限检查

```
POST /projects/{id}/export → format != "pptx"（PDF等高级格式）
                           → SubscriptionService.check_export_format(user_id, format)
                              └─ plan.export_formats.split(',') → [fmt.strip(), ...]
                              └─ format in allowed → 通过/拒绝

拒绝 → 403 "当前计划不支持 PDF 格式导出，请升级计划"
```

### 月度用量自动重置

```python
async def _reset_monthly_usage_if_needed(self, sub: Subscription):
    """按 usage_reset_at + 1个月 判断是否跨月"""
    now = datetime.utcnow()
    if sub.usage_reset_at and now > sub.usage_reset_at + relativedelta(months=1):
        sub.ppt_used_this_month = 0
        sub.ai_image_used_this_month = 0
        sub.usage_reset_at = now
        await self.db.commit()
        logger.info(f"月度用量重置: subscription_id={sub.id}")
```

**设计细节**：不用 `now.month != reset_at.month` 判断，因为跨年时会误判（12月和1月月份不同但可能才过了几天）。用 `relativedelta(months=1)` 精确计算一个月后的时间点。

---

## 关键代码实现

### 多维度配额检查 Service

```python
class SubscriptionService:

    async def check_ppt_quota(self, user_id: str) -> bool:
        """检查PPT生成额度"""
        sub = await self.get_user_subscription(user_id)
        plan = await self.db.get(SubscriptionPlan, sub.plan_id)
        if plan.ppt_quota_monthly == -1:
            return True          # 无限计划直接通过
        await self._reset_monthly_usage_if_needed(sub)
        return sub.ppt_used_this_month < plan.ppt_quota_monthly

    async def check_page_limit(self, user_id: str, page_count: int) -> bool:
        """检查单份PPT页数是否超限"""
        plan = await self.get_user_plan(user_id)
        return page_count <= plan.max_pages_per_ppt

    async def check_ai_search(self, user_id: str) -> bool:
        """检查AI搜索权限"""
        plan = await self.get_user_plan(user_id)
        return plan.ai_search_enabled if plan else False

    async def check_template_upload_quota(self, user_id: str, current_count: int) -> bool:
        """检查模板上传配额"""
        plan = await self.get_user_plan(user_id)
        quota = getattr(plan, 'template_upload_quota', 3)
        if quota == -1:
            return True
        return current_count < quota

    async def check_export_format(self, user_id: str, fmt: str) -> bool:
        """检查导出格式权限"""
        plan = await self.get_user_plan(user_id)
        allowed = [f.strip() for f in (plan.export_formats or 'pptx').split(',')]
        return fmt in allowed
```

### 作为 FastAPI 依赖项注入

```python
# dependencies.py
async def check_subscription_quota(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """检查订阅配额的依赖项，注入到创建项目接口"""
    sub_service = SubscriptionService(db)
    if not await sub_service.check_ppt_quota(str(user.id)):
        raise HTTPException(
            status_code=403,
            detail="PPT生成次数已达本月上限，请升级订阅计划",
        )
    return user

# 在路由中使用
@router.post("")
async def create_project(
    request: ProjectCreateRequest,
    user: User = Depends(check_subscription_quota),  # 配额检查
    db: AsyncSession = Depends(get_db),
):
```

### 获取用量统计（供前端 UI 控制）

```python
async def get_usage_stats(self, user_id: str) -> dict:
    """返回完整的用量和计划特性，前端用来决定显示/隐藏功能"""
    return {
        "plan_name": plan.name,
        "ppt_used": sub.ppt_used_this_month,
        "ppt_quota": plan.ppt_quota_monthly,    # -1表示无限
        "max_pages": plan.max_pages_per_ppt,
        "status": sub.status,
        # 计划特性：前端根据这些字段控制按钮的显隐
        "ai_search_enabled": plan.ai_search_enabled,
        "export_formats": plan.export_formats,  # "pptx,pdf"
        "has_watermark": plan.has_watermark,
        "history_retention_days": plan.history_retention_days,
        "template_upload_quota": plan.template_upload_quota,
    }
```

---

## 遇到的问题与解决过程

### 问题1：新用户创建项目时找不到订阅记录报 500

**场景**：早期版本注册时没有自动创建订阅，导致用户注册完直接创建项目时，`get_user_subscription` 返回 None，后续 `.plan_id` 访问报 `AttributeError`。

**解决**：
1. 注册时强制调用 `create_free_subscription`
2. `get_user_subscription` 内部兜底：找不到记录时自动创建免费订阅并返回

```python
async def get_user_subscription(self, user_id: str) -> Subscription:
    sub = result.scalar_one_or_none()
    if not sub:
        sub = await self.create_free_subscription(user_id)  # 自动补建
    return sub
```

### 问题2：月度重置用 month 字段比较跨年时出错

**场景**：用户12月份生成了PPT，1月份配额没有重置（因为12月→1月，月份数字减小，旧逻辑 `new_month > old_month` 判断失效）。

**解决**：改用 `now > usage_reset_at + relativedelta(months=1)` 精确时间比较，与月份数字无关。

### 问题3：配额检查和用量计数不在同一个事务导致并发超额

**场景**：并发创建项目时，两个请求同时通过了 `check_ppt_quota`（都看到 `used < quota`），然后各自 +1，导致超额。

**现状**：这是已知的竞态问题，在并发量低时可接受。严格解法需要数据库行锁（SELECT FOR UPDATE）或 Redis 原子计数，当前版本未实现。

---

## 可复用经验

1. **-1 表示无限**：比 `is_unlimited` 布尔字段更灵活，`quota == -1 → return True` 统一处理，新增配额维度时代码模式一致。

2. **配额检查放 FastAPI 依赖项**：不污染业务代码，路由层声明即可，可复用到多个接口。

3. **注册时自动创建订阅 + Service 层兜底**：双重保险防止"订阅记录不存在"异常，SaaS 产品中这类防御性设计很重要。

4. **用量统计 API 返回计划特性**：前端不需要自己判断用户是哪个计划然后硬编码权益，直接读服务端返回的 `ai_search_enabled`、`has_watermark` 等字段来控制 UI 显隐，权益逻辑集中在后端。

5. **relativedelta 比 timedelta 更适合月度计算**：`timedelta(days=30)` 不等于一个月，`relativedelta(months=1)` 才是正确做法（28/29/30/31天的月份都能正确处理）。

---

## 适用场景

- 任何需要功能分级的 ToC SaaS 产品（AI工具、文档工具、设计工具等）
- 需要按用量计费或限额控制的 API 平台
- 免费版引流 + 付费版转化的 Freemium 商业模式
