---
title: 多渠道支付集成与订阅激活流程
category: 项目经验
direction: AI项目
project: PPT-AI-Bot
tags:
  - 微信支付
  - 支付宝
  - Stripe
  - 支付回调
  - 幂等处理
  - 订阅激活
  - SaaS计费
scenes:
  - PPT-AI-Bot需要用户付费升级，同时支持微信/支付宝/Stripe三种渠道
  - 任何SaaS产品需要国内+海外支付同时支持
  - 产品经理说：支付成功后权益要立刻生效，不能用户付了钱还没法用
pitfalls:
  - 重复回调导致重复激活订阅
  - 计费周期解析依赖字符串匹配脆弱
  - 支付回调签名验证绕过风险
  - 微信支付回调字段和支付宝回调字段结构不同
created: 2026-04-10
complexity: ⭐⭐⭐⭐
capabilities:
  - PPT-AI-Bot需要用户付费升级，同时支持微信/支付宝/
  - 任何SaaS产品需要国内+海外支付同时支持
---

# 多渠道支付集成与订阅激活流程

> PPT-AI-Bot 的支付方案：统一 `PaymentService` 抽象三种支付渠道（微信支付Native/支付宝PC/Stripe），支付回调幂等处理，成功后自动激活订阅权益，构建完整的 SaaS 订阅付费闭环。

---

## 业务背景

PPT-AI-Bot 面向国内+海外用户，需要同时支持三种支付方式：

- **微信支付 Native**：国内用户扫码支付（PC端主流）
- **支付宝 PC支付**：国内用户PC端跳转支付
- **Stripe**：海外用户信用卡支付

业务约束：
1. 支付成功后订阅权益必须**立即生效**，不能延迟
2. 支付回调可能**重复触发**（第三方平台保证至少一次投递），必须幂等处理
3. 支付失败/超时**不影响已有订阅**，不能降级已有计划
4. 三种渠道的回调数据结构**各不相同**，需要统一适配

---

## 数据设计

### 支付订单表（Payment）

```python
class Payment(Base):
    __tablename__ = "payments"

    id             = Column(UUID, primary_key=True)
    user_id        = Column(UUID, ForeignKey("users.id"))
    order_no       = Column(String, unique=True)      # 内部订单号，格式：SUB_20240101120000_abc12345
    payment_method = Column(String)                   # wechat / alipay / stripe
    amount         = Column(Numeric(10, 2))           # 支付金额（元）
    status         = Column(String, default="pending") # pending / paid / failed / refunded
    product_type   = Column(String)                   # subscription（当前只有订阅类型）
    product_id     = Column(String)                   # 计划ID：free / pro / team
    product_description = Column(String)              # "专业版 - 月付" / "团队版 - 年付"
    paid_at        = Column(DateTime)                 # 支付成功时间
    third_party_response = Column(JSON)               # 完整回调原始数据（调试用）
```

**设计要点**：
- `order_no` 唯一索引是**幂等处理的基础**，重复回调时查同一个订单
- `product_description` 字符串中含"年付"/"月付"用于判断计费周期（此设计有缺陷，见问题记录）
- `third_party_response` 保存原始回调用于对账和排查

### 订单号生成格式

```
SUB_{YYYYMMDDHHMMSS}_{uuid4前8位}
示例：SUB_20240315143022_a3f9b21c
```

前缀 `SUB_` 标识订阅类型，时间戳便于排序，随机后缀防碰撞。

---

## 完整实现流程

### 创单流程

```
POST /payment/orders
  body: { plan_id, billing_cycle, payment_method }

  ├─ 1. 查 SubscriptionPlan 确认计划存在
  ├─ 2. 按 billing_cycle 选价格（monthly → price_monthly，yearly → price_yearly）
  ├─ 3. 生成 order_no，创建 Payment 记录（status=pending）
  ├─ 4. 按 payment_method 路由 → _create_third_party_order
  │      ├─ wechat  → WechatPayClient.create_native_order → 返回 qr_code_url
  │      ├─ alipay  → AlipayClient.create_page_pay → 返回 pay_url（跳转链接）
  │      └─ stripe  → StripeClient.create_payment_intent → 返回 client_secret
  └─ 5. 返回前端 { order_no, amount, pay_params }
```

前端根据 `payment_method` 决定如何处理 `pay_params`：
- 微信：渲染二维码（qrcode.js）
- 支付宝：表单提交跳转
- Stripe：前端 JS SDK 弹出支付表单

### 回调处理流程（核心）

```
POST /payment/callback/{method}   ← 由第三方平台主动调用

  ├─ 1. 签名验证（各渠道自己实现，防伪造回调）
  ├─ 2. 提取 order_no
  │      ├─ 微信：callback_data["out_trade_no"]
  │      ├─ 支付宝：callback_data["out_trade_no"]
  │      └─ Stripe：callback_data["metadata"]["order_no"]
  ├─ 3. 查 Payment 记录
  ├─ 4. 幂等检查：status == "paid" → 直接返回 True（已处理过）
  ├─ 5. 更新 Payment：status="paid"，paid_at=now，third_party_response=raw_data
  ├─ 6. 激活订阅：SubscriptionService.activate_or_upgrade(user_id, plan_id, billing_cycle)
  └─ 7. commit → 返回成功响应
```

---

## 关键代码实现

### 统一 PaymentService + 渠道路由

```python
class PaymentService:

    async def create_subscription_order(
        self, user_id, plan_id, billing_cycle, payment_method
    ) -> dict:
        """统一创单入口，按渠道路由到具体实现"""
        plan = await self.db.get(SubscriptionPlan, plan_id)
        amount = plan.price_monthly if billing_cycle == "monthly" else plan.price_yearly

        order_no = f"SUB_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
        payment = Payment(
            user_id=user_id, order_no=order_no,
            payment_method=payment_method, amount=amount,
            product_type="subscription", product_id=plan_id,
            product_description=f"{plan.name} - {'月付' if billing_cycle == 'monthly' else '年付'}",
        )
        self.db.add(payment)
        await self.db.commit()

        # 路由到具体支付渠道
        pay_params = await self._create_third_party_order(
            payment_method, order_no, float(amount), payment.product_description
        )
        return {"order_no": order_no, "amount": float(amount), "pay_params": pay_params}

    async def _create_third_party_order(self, method, order_no, amount, desc) -> dict:
        if method == "wechat":
            client = WechatPayClient()
            result = await client.create_native_order(
                out_trade_no=order_no,
                total_fee=int(amount * 100),       # 微信支付单位是分
                description=desc,
                notify_url=f"{settings.BASE_URL}/api/v1/payment/callback/wechat",
            )
            return {"qr_code_url": result.get("code_url", "")}

        elif method == "alipay":
            client = AlipayClient()
            result = await client.create_page_pay(
                out_trade_no=order_no,
                total_amount=str(amount),          # 支付宝单位是元，字符串格式
                subject=desc,
                notify_url=f"{settings.BASE_URL}/api/v1/payment/callback/alipay",
                return_url=f"{settings.FRONTEND_URL}/payment/success",
            )
            return {"pay_url": result}

        elif method == "stripe":
            client = StripeClient()
            intent = await client.create_payment_intent(
                amount=int(amount * 100),          # Stripe单位是分（最小货币单位）
                currency="cny",
                metadata={"order_no": order_no},  # 回调时通过metadata提取order_no
            )
            return {"client_secret": intent.get("client_secret", "")}
```

### 幂等回调处理

```python
async def handle_payment_callback(self, payment_method, callback_data) -> bool:
    # 提取订单号（各渠道字段不同）
    order_no = (
        callback_data.get("out_trade_no")                          # 微信/支付宝
        or callback_data.get("metadata", {}).get("order_no")      # Stripe
    )

    result = await self.db.execute(
        select(Payment).where(Payment.order_no == order_no)
    )
    payment = result.scalar_one_or_none()

    # 幂等：已支付直接返回，不重复处理
    if not payment or payment.status == "paid":
        return True

    # 更新支付状态
    payment.status = "paid"
    payment.paid_at = datetime.utcnow()
    payment.third_party_response = callback_data

    # 激活订阅
    if payment.product_type == "subscription":
        billing_cycle = "yearly" if "年付" in (payment.product_description or "") else "monthly"
        await SubscriptionService(self.db).activate_or_upgrade(
            str(payment.user_id), payment.product_id, billing_cycle
        )

    await self.db.commit()
    logger.info(f"支付回调处理成功: order_no={order_no}, method={payment_method}")
    return True
```

### 各渠道回调路由（API层）

```python
# 微信支付回调
@router.post("/callback/wechat")
async def wechat_callback(request: Request, db=Depends(get_db)):
    body = await request.body()
    # 微信回调是 XML 格式，需要解析
    callback_data = parse_wechat_callback(body)
    service = PaymentService(db)
    success = await service.handle_payment_callback("wechat", callback_data)
    # 微信要求回调返回特定XML格式
    return Response(
        content="<xml><return_code>SUCCESS</return_code></xml>",
        media_type="application/xml"
    )

# 支付宝回调（表单格式）
@router.post("/callback/alipay")
async def alipay_callback(request: Request, db=Depends(get_db)):
    form = await request.form()
    callback_data = dict(form)
    # 支付宝签名验证
    if not verify_alipay_sign(callback_data):
        return "fail"
    service = PaymentService(db)
    await service.handle_payment_callback("alipay", callback_data)
    return "success"   # 支付宝要求返回字符串 "success"

# Stripe Webhook
@router.post("/callback/stripe")
async def stripe_callback(request: Request, db=Depends(get_db)):
    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    # Stripe 用 Webhook Secret 验签
    event = stripe.Webhook.construct_event(payload, sig, settings.STRIPE_WEBHOOK_SECRET)
    if event["type"] == "payment_intent.succeeded":
        callback_data = event["data"]["object"]
        service = PaymentService(db)
        await service.handle_payment_callback("stripe", callback_data)
    return {"status": "ok"}
```

---

## 遇到的问题与解决过程

### 问题1：计费周期解析依赖字符串"年付"不可靠

**场景**：`billing_cycle` 靠 `product_description` 中是否包含"年付"来判断，如果描述改了（比如改成"按年计费"），判断会出错。

**原因**：最初 `payment` 表没有专门存 `billing_cycle` 字段，用描述字符串来凑合。

**改进方向**（未实施）：在 `Payment` 表增加 `billing_cycle` 字段，创单时直接存入，回调时直接读取，不依赖字符串解析。

### 问题2：三种渠道回调格式完全不同

| 渠道 | 回调格式 | 验签方式 | 成功标识 | 要求响应 |
|------|---------|---------|---------|---------|
| 微信 | XML | RSA/MD5 | result_code=SUCCESS | XML SUCCESS |
| 支付宝 | Form表单 | RSA2 | trade_status=TRADE_SUCCESS | 字符串"success" |
| Stripe | JSON | HMAC | event.type=payment_intent.succeeded | {"status":"ok"} |

**解决**：各渠道各自处理格式和验签，只把提取后的关键信息（order_no）传给统一的 `handle_payment_callback`，不让业务逻辑感知渠道差异。

### 问题3：微信支付金额单位是"分"，支付宝是"元"

**场景**：最初微信支付按元传，导致10元商品被识别为0.10分，支付成功但实际只收了1分钱。

**解决**：在代码中明确注释并转换：
- 微信/Stripe：`int(amount * 100)` → 分
- 支付宝：`str(amount)` → 元字符串

---

## 可复用经验

1. **幂等是支付回调的生命线**：第三方平台保证"至少一次"投递，收到重复回调是正常现象。用 `status == "paid"` 作为幂等开关，先检查后处理，保证订阅只激活一次。

2. **回调签名验证不能省**：不验签意味着任何人可以伪造一个已支付的回调，直接激活订阅。每个渠道都有官方的签名验证方案，必须实现。

3. **统一层处理 + 渠道层适配**：让 `handle_payment_callback` 只接受已适配的标准数据，各渠道 Webhook 端点负责格式转换和验签。扩展新渠道只需新增一个 Webhook 端点。

4. **原始回调数据一定要存**：`third_party_response` 保存完整回调原始数据，对账、退款、异常排查都需要这份数据。不要只存关键字段。

5. **支付和订阅激活必须在同一个事务**：两个操作必须原子完成，否则可能出现"支付成功但订阅未激活"或"订阅激活但支付记录未更新"的半状态。

---

## 适用场景

- 国内 ToC SaaS 产品同时接入微信/支付宝的标准方案
- 需要国内+海外支付的产品（国内用微信/支付宝，海外用 Stripe）
- 任何需要支付后立即触发业务动作（激活会员/发放虚拟商品/开通权限）的系统
