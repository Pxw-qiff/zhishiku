---
title: ask-ct 卡密授权与设备绑定门禁
category: 项目经验
direction: AI项目
project: ask-ct
tags:
  - License
  - 设备绑定
  - 中间件
  - MySQL
  - VS Code Extension
scenes:
  - 本地扩展工具商业授权
  - 一机一卡密设备绑定
  - WebView API 统一鉴权拦截
pitfalls:
  - 把验证结果持久化到本地导致可篡改
  - 未授权请求没有统一入口拦截
  - 更换卡密后旧缓存未清理
  - 设备标识不稳定导致误封禁
related:
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-项目全景与双通道通信架构
    note: 对方说明授权模块在整个 ask-ct 架构中的位置，本文专门展开卡密、设备绑定和 API 门禁实现
capabilities:
  - 本地仅存 secretKey 的授权设计
  - 内存缓存 + 远端强校验
  - 一机一卡密设备绑定
  - WebView API 统一门禁中间件
created: 2026-04-18
complexity: ⭐⭐⭐⭐
---

## 业务背景

`ask-ct` 是本地运行的 VS Code 扩展，但它又不是完全离线免费的工具。

项目需要同时满足四个目标：

1. **用户体验不能太差**：已经激活过的用户，不能每点一个按钮都去远端查库。
2. **本地数据不能太可信**：如果把授权状态、到期时间、设备绑定结果全部长期落本地，就很容易被篡改。
3. **要限制共享卡密**：同一张卡密不能在多台设备随便共用。
4. **授权拦截必须统一**：不能把鉴权逻辑散落在每个 API 或每个按钮里。

所以 ask-ct 的授权设计不是“本地存一个到期时间”这么简单，而是采用了：

- **本地只存 secretKey**
- **有效性以内存缓存 + 远端验证为准**
- **所有 WebView API 从统一入口过门禁**

## 模块分工

整个授权链路由四个模块组成：

### 1. `LicenseService`

负责：

- 本地 secretKey 存取
- 激活卡密
- 更换卡密
- 验证卡密
- 维护内存缓存

### 2. `LicenseMiddleware`

负责：

- 判断当前请求是否需要鉴权
- 调用 `LicenseService.verifyLicense()`
- 拦截无效请求并返回统一响应

### 3. `RemoteDBService`

负责：

- 访问远端 MySQL 卡密表
- 查询卡密
- 激活卡密
- 重新验证卡密

### 4. `DeviceService`

负责：

- 生成设备唯一标识
- 优先取稳定硬件标识
- 失败后逐级降级
- 对原始设备信息做 SHA256 哈希

## 本地只存 `secretKey`，不存授权判定结果

`LicenseService` 在本地持久化的数据极简，只保存：

```ts
interface LocalStorageData {
  secretKey: string;
}
```

这意味着本地不会长期保存这些“更敏感也更容易被伪造”的字段：

- 是否有效
- 到期时间最终判定
- 设备绑定结果
- 最近验证是否通过

这些状态都只保留在内存缓存里：

```ts
interface MemoryCache {
  lastVerifyTime: string | null;
  cachedValid: boolean;
  verifiedExpireTime: string | null;
  verifiedDeviceId: string | null;
}
```

这个设计的核心价值是：

- **secretKey 需要持久化，否则重启扩展后用户每次都得重新输入**
- **授权结果不能持久化，否则很容易被改文件直接“永久授权”**

所以项目选择“持久化最少信息”。

## 激活链路：不是写本地成功，而是远端绑定成功

`activateLicense(secretKey)` 的流程是：

```text
实时获取 deviceId
↓
远端查询卡密是否存在
↓
检查禁用/过期/设备绑定状态
↓
调用远端激活事务
↓
重新查询最新 expireTime
↓
本地只保存 secretKey
↓
内存缓存写入 expire/device/verifyTime
```

## 激活前的业务判断

在本地服务层先做了一轮明确判断：

### 1. 卡密不存在

直接返回：

- `卡密不存在`

### 2. 卡密被禁用

直接返回：

- `卡密已被禁用`

### 3. 已激活但已过期

如果状态是 `activated` 且 `expire_time < now`：

- 返回 `卡密已过期`

### 4. 已绑定其他设备

如果远端记录里已有 `device_id`，且和当前设备不一致：

- 返回 `卡密已绑定其他设备`

也就是说，激活并不是“只要 key 对就行”，而是把：

- 状态
- 时间
- 设备

三者一起校验后，才允许进入激活事务。

## 远端激活为什么必须用事务

`RemoteDBService.activateLicense()` 用的是：

```sql
SELECT * FROM secret_data WHERE secret_key = ? FOR UPDATE
```

然后在事务里处理以下分支：

### 激活事务分支1：卡密不存在

- 回滚
- 返回失败

### 激活事务分支2：卡密已过期

- 更新状态为 `expired`
- 提交事务
- 返回失败

### 激活事务分支3：卡密被禁用

- 回滚
- 返回失败

### 激活事务分支4：卡密已激活

如果已绑定且设备不匹配：

- 回滚
- 返回失败

如果设备匹配：

- 直接提交
- 返回成功

这使得“同一设备重复激活”是幂等的。

### 激活事务分支5：卡密未激活

按 `duration_hours` 计算有效期，并写入：

- `status = activated`
- `device_id = 当前设备`
- `activated_at = NOW()`
- `expire_time = NOW() + duration_hours`

最后提交事务。

这个事务设计解决的是最经典的问题：

> 同一张卡密在并发激活时，必须保证只有一个最终结果，不允许两个请求把绑定状态互相覆盖。

## 为什么卡密有效期从激活时开始算

远端生成卡密时只保存：

- `secret_key`
- `duration_hours`
- `status = unused`

不会预先写 `expire_time`。

真正激活时才计算：

- `expire_time = NOW() + duration_hours`

这意味着卡密是“**激活后开始计时**”，不是“生成后开始计时”。

对本地工具授权来说，这通常比预失效更合理。

## 更换卡密的真实语义

`changeLicense(newSecretKey)` 的实现很直接：

1. 先 `clearLocalData()`
2. 再 `activateLicense(newSecretKey)`

`clearLocalData()` 会同时清掉：

- 本地存储的旧 `secretKey`
- 内存缓存里的：
  - `lastVerifyTime`
  - `cachedValid`
  - `verifiedExpireTime`
  - `verifiedDeviceId`

这里有个非常重要的语义：

> **换卡是“本地切换到另一张卡”，不是远端解绑旧卡。**

也就是说，项目没有做“把旧卡远端 device_id 清空”的操作，它只是让当前插件实例停止使用旧卡，转而激活新卡。

## 验证链路：优先内存缓存，过期后再打远端

`verifyLicense()` 的判断顺序分成三层。

## 第一层：本地是否有卡密

如果连 `secretKey` 都没有，直接返回：

```json
{
  "valid": false,
  "message": "请先激活卡密",
  "needActivate": true
}
```

## 第二层：内存缓存是否还能信任

缓存有效期是：

- `120 分钟`

若满足：

- `lastVerifyTime` 还在有效期内
- `cachedValid = true`
- `verifiedExpireTime` 存在

就走缓存结果，但这里仍然会做两个实时校验：

### 1. 重新获取当前设备 ID

拿当前 `deviceId` 和缓存中的 `verifiedDeviceId` 比较。

如果不同，直接判定：

- `deviceMismatch = true`
- `卡密已绑定其他设备`

这一步的意义是防止：

- 用户复制本地存储
- 或者把 secretKey 拷到另一台设备
- 再试图复用“上次验证通过”的结果

### 2. 重新检查是否已过期

即使缓存里标记了 `cachedValid=true`，也还要再看 `verifiedExpireTime` 是否已过期。

没过期才返回：

- `验证成功（缓存）`

## 第三层：缓存失效，重新请求远端

如果缓存过期，就执行：

```ts
RemoteDBService.verifyLicense(secretKey, deviceId)
```

远端验证的逻辑包括：

### 远端验证分支1：卡密不存在

返回无效。

### 远端验证分支2：卡密被禁用

返回无效。

### 远端验证分支3：卡密未激活

只要状态是 `unused` 或者没有 `expire_time`：

- 返回 `卡密未激活，请先激活`

### 远端验证分支4：卡密已过期

- 远端顺手把状态更新为 `expired`
- 返回 `卡密已过期`

### 远端验证分支5：卡密绑定了其他设备

- 返回 `卡密已绑定其他设备`

### 远端验证分支6：卡密已激活但还没绑定设备

这里有一个很实用的兼容逻辑：

- 如果状态是 `activated`
- 但 `device_id` 为空
- 就自动把当前设备绑定上去

这个设计能兼容一些老数据或历史异常状态，不会逼用户人工修库。

### 远端验证分支7：验证通过

返回：

- `valid = true`
- `expireTime`
- `status`

并更新本地内存缓存。

## 网络失败时为什么允许“离线模式”

如果远端验证报网络错误，系统并不是一刀切判无效。

它会判断：

- 之前内存缓存是否验证通过过
- 且 `verifiedExpireTime` 还没过期

如果满足，就返回：

- `验证成功（离线模式）`

这是一个很实用的工程折中：

- 插件不能因为一次网络抖动把已激活用户全部踢下线
- 但也不能长期离线放行

所以 ask-ct 只允许使用 **近期且仍未过期的可信缓存**。

## 统一门禁：所有 WebView API 从一个入口拦截

授权最重要的不是“能验证”，而是“别漏拦”。

`LicenseMiddleware` 的策略是：

- 默认所有请求都要验证
- 只有白名单动作放行

白名单包括：

- `getLicenseInfo`
- `activateLicense`
- `changeLicense`
- `checkLicenseStatus`
- `port_update`

这个白名单很克制，含义是：

- 只有和“激活自己”直接相关的动作可以在未授权状态下执行
- 其他业务动作默认全拦

## 中间件拦截响应格式

如果请求不合法，中间件不会抛异常给前端自己猜，而是直接返回统一结构：

```json
{
  "type": "license_required",
  "requestId": "...",
  "success": false,
  "error": "卡密已绑定其他设备",
  "needActivate": false,
  "deviceMismatch": true
}
```

这里保留 `requestId` 非常关键，因为前端所有请求都是 Promise 模式，必须让响应能准确归到发起它的那一次调用。

## 设备指纹：为什么要多层降级 + SHA256

`DeviceService.getDeviceId()` 不是取一个固定字段这么简单，而是多层降级：

1. 主板序列号
2. BIOS 序列号
3. CPU ID
4. 硬盘序列号
5. Windows `MachineGuid`
6. MAC 地址
7. 最后才走保底 fallback

并且不直接暴露原值，而是统一做：

- `SHA256`

这样设计有两个作用：

### 1. 尽量稳定

单一硬件字段在某些机器上可能为空或不可读，所以必须准备降级链路。

### 2. 尽量不泄露原始设备信息

项目只需要“唯一性”，并不需要把真实主板号、BIOS 号、MachineGuid 明文保存或上传。

## ask-ct 为什么采用“内存可信、本地不可信”的授权思路

对于本地运行的工具，如果把这些字段长期落本地：

- `cachedValid=true`
- `expireTime=2099`
- `deviceId=xxx`

那就几乎等于把授权判断交给用户自己改文件。

ask-ct 的做法是：

- 本地只存 `secretKey`
- 信任链放在：`远端数据库 + 实时设备 ID + 进程内缓存`

这样即使本地存储被复制，验证时仍然会因为：

- 当前设备不一致
- 缓存丢失
- 需要远端重验

而暴露问题。

## 实际踩坑

## 1. 把验证结果也持久化到本地

这是最容易被“本地授权工具”踩到的坑。

一旦把：

- 有效期
- 设备绑定
- 验证成功标记

一起写到本地，用户只要改文件就能绕过校验。

## 2. 没有统一门禁入口

如果每个 API 自己判断是否需要授权，很快会出现：

- 有的接口校验了
- 有的接口忘了校验
- 白名单规则散得到处都是

ask-ct 通过 `WebViewCommunication -> LicenseMiddleware` 把入口统一掉了。

## 3. 换卡时没清理旧缓存

如果旧 `expireTime`、旧 `verifiedDeviceId` 还留在内存里，新卡激活后前端显示和验证逻辑就会混乱。

所以 `changeLicense()` 是先清本地，再激活新卡。

## 4. 设备标识只依赖单一字段

真实机器环境很复杂：

- 某些主板号拿不到
- 虚拟机里某些字段可能为空
- 不同系统命令不一样

所以设备指纹必须多层降级，不能押宝一个字段。

## 5. 缓存命中时不再做设备比对

如果缓存有效就直接放行，而不重新检查当前设备 ID，secretKey 很容易被拷走后继续短时间共享。

ask-ct 在缓存命中场景下仍然做实时设备比对，这一点很关键。

## 最佳实践总结

1. **本地工具授权的核心不是“存授权”，而是“只存最少必要信息”。**
2. **设备绑定要和远端验证结合，不要只在激活时绑定一次就永远相信本地。**
3. **缓存可以提升体验，但缓存不能成为最终裁决者。**
4. **WebView 类工具的鉴权要统一放在 API 分发入口做。**
5. **换卡流程要有完整的旧状态清理动作，否则最容易出现脏缓存。**
