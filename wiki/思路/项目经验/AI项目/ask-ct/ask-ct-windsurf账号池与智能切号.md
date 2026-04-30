---
title: ask-ct Windsurf账号池与智能切号
category: 项目经验
direction: AI项目
project: ask-ct
tags:
  - Windsurf
  - 账号池
  - 智能切号
  - 配额查询
  - VS Code Extension
scenes:
  - VS Code 扩展内多账号统一管理
  - 日周额度驱动的自动切号
  - 本地账号池与真实登录态同步
pitfalls:
  - 只切本地激活状态但没有真正登录目标账号
  - Firebase Token 串号导致账号错配
  - 多窗口设置不同步导致切号行为漂移
  - 筛选条件变化后轮次记忆未重置
related:
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-项目全景与双通道通信架构
    note: 本文展开账号池模块在 ask-ct 中的真实职责与落地链路，对方负责全景架构位置说明
  - type: 替代方案
    doc: 项目经验/AI项目/ai账号池全生命周期管理
    note: 两者都讨论账号池，但 ask-ct 更强调 VS Code 扩展内落地、Windsurf 官方接口探测和真实登录态切换
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-Windsurf官方登录与OTT令牌获取
    note: 对方是登录获取apiKey的上游流程，本文是拿到apiKey后注入切号的下游
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-Windsurf认证体系逆向分析
    note: 对方是逆向分析认证体系的上游，本文是拿到apiKey后注入切号的下游
capabilities:
  - 多账号池本地持久化与多窗口同步
  - 官方接口额度探测与令牌刷新
  - 真实登录态切换而非仅本地状态切换
  - 后端定时智能切号调度
created: 2026-04-18
complexity: ⭐⭐⭐⭐⭐
---

## 业务背景

`ask-ct` 里的账号模块不是“保存几组邮箱密码”这么简单，它要解决的是一个更接近生产运营的问题：

1. 用户会同时维护多组 Windsurf 账号。
2. 不同账号有不同的计划类型、日额度、周额度、限速状态。
3. 用户希望在 VS Code 内部完成：
   - 批量导入
   - 批量查额度
   - 一键切号
   - 定时查询
   - 按阈值自动切号
4. 最关键的是：**切号必须真的把 Windsurf 的登录态切过去**，而不是只在插件里记一个“当前账号”。

这就决定了 `AccountService` 的定位不是一个简单的本地列表服务，而是一个完整的 **Windsurf 账号池调度器**。

## 账号数据模型

账号结构里保存的不只是邮箱和密码，还包含切号决策所需的业务字段：

```ts
interface Account {
  id: string;
  email: string;
  password: string;
  dailyQuota: number | null;
  weeklyQuota: number | null;
  planType: string | null;
  planEndUnix?: number | null;
  lastQueryTime: number | null;
  status: 'active' | 'invalid' | 'unknown';
  loginCount: number;
  isRateLimited?: boolean;
  quotaExhaustedType?: 'none' | 'daily' | 'weekly';
  quotaExhaustedTime?: number | null;
}
```

这些字段背后的业务意义分别是：

- `dailyQuota / weeklyQuota`：自动切号判断基线。
- `planType`：支持 `All / Pro / Trial / Free` 类型筛选。
- `planEndUnix`：给前端展示订阅剩余时间。
- `status`：记录账号是否异常。
- `loginCount`：统计账号被切换/登录的次数。
- `isRateLimited`：把被限速账号和正常账号分开处理。
- `quotaExhaustedType`：把“手动标记已耗尽”的账号从切号候选中排除。

## 为什么账号池不用 SQLite，而是单独 JSON 持久化

项目把账号和设置拆成两个 JSON 文件，放在全局 AppData 目录：

- `windsurf-accounts.json`
- `settings.json`

这样做的原因有三点：

### 1. 账号数据和对话消息不是一类数据

对话与消息要支撑长轮询领取，适合进 SQLite；账号池更像“用户配置 + 运营状态”，结构调整频繁，用 JSON 更灵活。

### 2. 多窗口共享是硬需求

如果放在工作区局部状态里，不同窗口会各存一份：

- 当前激活账号不同步
- 默认筛选不同步
- 自动切号开关不同步

所以 `AccountService` 和 `DatabaseService` 一样，都把数据放到全局 AppData 路径下。

### 3. 设置对象天然适合整体覆盖保存

比如 `settings.json` 保存：

- `proxyAddress`
- `activeAccountId`
- `defaultPlanTypeFilter`
- `defaultRateLimitFilter`
- `smartAutoSwitchEnabled`
- `autoSwitchEnabled`
- `autoSwitchRoundFilterKey`
- `autoSwitchRoundUsedIds`

这类配置整体读写比拆 SQL 表更轻量。

## 批量导入不是简单 split，还要兼容历史格式

`AccountService` 在文件头就明确支持多种账号导入格式：

- `账号 密码`
- `账号----密码`
- `账号|密码`

这说明它不是只服务一个稳定输入源，而是要兼容不同来源的账号文本。

导入后还会补齐默认字段并归一化旧数据，例如：

- `isRateLimited` 缺失时补 `false`
- `quotaExhaustedType` 缺失时补 `none`
- `quotaExhaustedTime` 与耗尽类型不一致时自动修正

所以账号池不只是“读文件”，而是包含了 **历史数据兼容层**。

## 多窗口同步设计

账号池和设置文件都实现了自己的热重载：

- `reloadIfNeeded()`：检测 `windsurf-accounts.json` 是否被其他窗口改过
- `reloadSettingsIfNeeded()`：检测 `settings.json` 是否被其他窗口改过

检测机制非常朴素，但足够有效：

1. 每次加载后记录 `mtimeMs`
2. 下次读取前再查文件时间戳
3. 如果文件更新时间更晚，就整文件重新读入

这解决的是 VS Code 扩展非常真实的场景：

- 用户可能开着多个窗口
- 一个窗口批量查额度
- 另一个窗口立即切号
- 如果没有 reload 检测，内存态会彼此覆盖

## 额度查询不是直接调一个 REST JSON 接口

`ask-ct` 的额度查询链路非常“贴近真实客户端”，它不是拿一个公开 JSON API 就完事，而是分两步：

1. 先拿到 Firebase `idToken`
2. 再调用 Windsurf 官方接口获取额度和 `apiKey`

## 第一步：获取可用 `idToken`

`getOrLoginIdToken()` 的逻辑是：

### 1. 优先用缓存 token

缓存命中时，不是直接信任，而是先解析 JWT 中的：

- `email`
- `uid`

然后比对“请求账号邮箱”和“token 内邮箱”是否一致。

这是一个非常关键的防串号设计。因为多个账号并行查询时，如果缓存映射或旧 token 被误用，会出现：

- A 账号发起查询
- 实际拿到 B 账号 token
- 后续额度、切号、登录态全都串掉

项目在这里直接把“token 邮箱不匹配”视为硬错误，并清空缓存重登。

### 2. 缓存失效时重新登录 Firebase

登录流程支持：

- **优先代理**
- **失败回退直连**

请求里还带了兼容 Windsurf / Firebase Web 端行为的请求头，例如：

- `X-Client-Version`
- `Referer: https://windsurf.com/`
- `x-firebase-gmpid`

这说明项目不是只关心“能不能登上”，而是尽量模拟真实 Web 客户端环境，减少接口拒绝概率。

## 第二步：调用 Windsurf 官方接口拿额度

额度查询走的是 `GetPlanStatus`，并且不是 JSON，而是 **protobuf / connect+proto**。

核心处理包括：

### 1. 先构造 protobuf 请求体

把 `idToken` 编码成字段后，再拼成 Connect Unary envelope。

### 2. 优先走 `application/connect+proto`

如果失败，再回退到：

- `application/proto`

这相当于兼容了不同版本接口或不同网关响应习惯。

### 3. 优先代理，失败回退直连

代理模式用 HTTP CONNECT 建立 TLS 隧道，再发 HTTPS 请求；失败后再尝试官方直连。

### 4. 手工解析 protobuf 响应

它不是依赖现成 SDK，而是自己解析字段：

- `f14 / f15`：日、周剩余额度百分比
- `f1` 内部字段：计划类型
- `f3`：订阅到期时间戳

最终转成前端更容易消费的结构：

```ts
{
  planType,
  dailyQuota: daily / 100,
  weeklyQuota: weekly / 100,
  planEndUnix
}
```

## RegisterUser 不是“附属步骤”，而是切号前置条件

项目还会调用 Windsurf 官方 `RegisterUser` 接口，获取：

- `apiKey`
- `name`
- `apiServerUrl`

这些字段中最重要的是 `apiKey`，因为它才是后面真正注入 Windsurf 扩展、完成切号的核心凭据。

并且这里也做了缓存：

- 如果某账号的 `idToken` 没变，且已缓存 `apiKey`
- 就直接复用，不必每次重新调 `RegisterUser`

这样可以显著减少切号时的额外请求。

## 登录账号的完整链路

`loginAccount(accountId)` 的主流程非常完整：

```text
读取账号
↓
获取 Firebase idToken（优先缓存）
↓
调用 RegisterUser 获取 apiKey
↓
调用 GetPlanStatus 查询配额
↓
若查询阶段发现 token 被刷新，则重新 RegisterUser 获取最新 apiKey
↓
写入 Windsurf 认证备份文件
↓
通过 patch 机制把 apiKey 注入 Windsurf 扩展
↓
更新本地账号配额/状态/激活账号ID
```

这里最关键的一点是：

> **“切号成功”的定义不是本地 activeAccountId 改了，而是 Windsurf 真正接收并切换到新认证令牌。**

## Patch 机制：为什么这是 ask-ct 账号池最有价值的部分

很多账号池系统做到这里就停了：

- 查额度
- 排序
- 选出一个账号
- 把这个账号记成“当前账号”

但这样其实没有完成真正业务目标，因为 Windsurf 本身的登录态没变。

`ask-ct` 的做法更深入：

### 1. 自动检查 Windsurf 扩展是否已打补丁

通过读取目标扩展的 `extension.js`，判断是否包含：

- `PATCH_MARKER = handleAuthTokenWithShit`
- `CUSTOM_COMMAND = windsurf.provideAuthTokenToAuthProviderWithShit`

### 2. 未打补丁则自动注入

`applyWindsurfPatch()` 会：

- 定位 Windsurf 扩展文件路径
- 检查目标文件是否可写
- 先备份原文件为 `.backup`
- 尝试克隆原始 `handleAuthToken()` 方法
- 动态生成 `handleAuthTokenWithShit()`
- 再插入一个新的自定义命令注册代码
- 写回后重新读文件校验注入是否成功
- 失败则回滚到原文件

### 3. 需要重启时明确提示

如果补丁已写入但需要窗口重载才能生效，会提示用户：

- 立即重启
- 稍后重启

### 4. 真正执行切号前先登出

项目会先尝试执行现有命令：

- `windsurf.logout`
- `codeium.signOut`

如果存在，就先登出当前账号，降低旧会话污染概率。

### 5. 通过自定义命令注入新的认证信息

payload 包含：

- `apiKey`
- `name`
- `apiServerUrl`

然后调用：

```ts
vscode.commands.executeCommand('windsurf.provideAuthTokenToAuthProviderWithShit', payload)
```

并带最多 3 次重试。

这一步才是真正的“切号落地”。

## 为什么还要写认证备份文件

`loginAccount()` 在 patch 注入之前还会先做一次：

- `writeAuthToWindsurf(apiKey)`

这相当于给 Windsurf 的本地认证状态做一次备份/兼容性写入，避免只依赖一条注入路径。

所以切号链路其实是双保险：

1. 先写认证备份
2. 再执行 patch 注入

## 智能切号不是前端 setInterval，而是后端定时器

`AccountService` 里有两层开关：

- `smartAutoSwitchEnabled`：定时查询总开关
- `autoSwitchEnabled`：自动切号开关

依赖关系是：

- 只有总开关开着，自动切号才能开启
- 关闭总开关时，自动切号会被同步关闭

真正执行定时任务的是后端扩展层：

- `startSmartAutoSwitchScheduler()`
- 每 2 分钟执行一次
- 启动后立即跑一轮
- **不受 WebView 生命周期影响**

这和前端定时器最大的区别是：

- 前端关面板就没了
- 后端定时器还能继续工作

## 定时任务每轮在做什么

`runSmartAutoSwitchTick()` 的流程是：

### 1. 防重入

如果上一轮还没跑完，本轮直接跳过，避免多次切号任务同时执行。

### 2. 读取全局筛选条件

使用：

- `defaultPlanTypeFilter`
- `defaultRateLimitFilter`

这意味着前端看到的筛选逻辑，和后台真正定时查询 / 自动切号的筛选逻辑是一致的。

### 3. 只查询命中筛选的账号

不是全量查所有账号，而是先 `getFilteredAccounts()`，只对当前筛选命中的账号批量查额度，避免浪费请求。

### 4. 若自动切号开着，再做阈值判断

默认阈值是 `0.9`，也就是：

- 当前激活账号的 `min(dailyQuota, weeklyQuota)` 低于 90%
- 才触发自动切号

这里用“日/周额度最小值”而不是单独某一个，是为了避免：

- 日额度看起来够
- 但周额度已经见底
- 最终切过去也很快不可用

## 智能切号候选筛选规则

`autoSwitchAccount()` 并不是随便选一个账号，它有一套比较完整的规则。

## 严格候选

严格模式下，候选必须同时满足：

1. 不是当前账号
2. 不是 `invalid`
3. 不在手动耗尽标记里
4. 命中计划类型筛选
5. 命中限速筛选
6. `dailyQuota` 和 `weeklyQuota` 都是数字
7. 日/周额度都大于 0

### 排序规则

排序优先级是：

1. 计划类型优先：`Pro > Trial > Free`
2. 周额度高优先
3. 日额度高优先
4. 邮箱字典序稳定收敛

这个排序体现的是运营偏好：

- 先用更高等级账号
- 再用周剩余额度更多的
- 再比较日额度

## 轮次记忆

为了避免自动切号总在少数几个账号之间来回跳，系统维护了：

- `autoSwitchRoundFilterKey`
- `autoSwitchRoundUsedIds`

含义是：

- 在同一组筛选条件下，某账号本轮被切过一次，就先不再重复选
- 当本轮候选都切完了，再自动开启下一轮

并且当筛选条件变化时：

- 会自动清空当前轮次记忆
- 防止“上一组筛选”的历史状态污染“新筛选”

## 宽松候选：为什么还要有降级模式

如果严格候选为空，项目不会立刻报“没有账号可用”，而是再尝试宽松候选。

宽松模式只排除：

- 当前账号
- 无效账号
- 手动标记耗尽账号

但**不排除**：

- 未查询额度的账号
- 当前额度为 0 的账号

为什么这样设计？

因为在真实场景里，“严格候选为空”不一定代表真的无账号，只可能说明：

- 所有账号暂时都没查过
- 或额度缓存太旧
- 或这一轮全被排除

这时宽松模式至少还能试一次登录，避免整个自动切号机制僵死。

## 每日恢复机制

项目还做了一个很实用的小机制：

- 每天下午 16:00 精确触发
- 把 `quotaExhaustedType === 'daily'` 的账号恢复为 `none`
- 不动 `weekly`

这个机制的含义很清楚：

- 日额度耗尽的账号，第二天可能恢复
- 周额度耗尽的账号，不应被同样逻辑自动放回候选

所以它不是“全量重置”，而是带业务语义的恢复。

## ask-ct 账号池和常规账号池经验的差异

和一般“账号池全生命周期管理”类方案相比，`ask-ct` 有几个明显差异：

### 1. 它运行在 VS Code 扩展里

不是常驻 Web 服务，不是脚本工具，所以：

- 要处理多窗口共享
- 要处理面板生命周期
- 要兼容本地文件存储

### 2. 它查询的是 Windsurf 官方底层接口

不是普通开放平台 REST API，而是：

- Firebase 登录
- Connect/Proto 配额查询
- RegisterUser 解析 `apiKey`

### 3. 它的“切号”必须切进真实客户端登录态

这是最有区别度的一点。

很多系统做到“选出最佳账号”就结束了，`ask-ct` 还继续把认证令牌打进 Windsurf 扩展里，真正完成会话切换。

## 实际踩坑

## 1. 只改激活账号 ID，没有真正切号

如果只更新：

- `activeAccountId`
- 前端显示状态

但不处理 Windsurf 认证链路，用户看到“已切换”，实际上聊天窗口里还是旧账号。

`ask-ct` 通过 patch + 自定义命令把这个坑补齐了。

## 2. Token 串号

多账号环境里最怕的不是请求失败，而是“成功地用了别人的 token”。

项目专门解析 JWT 邮箱并校验一致性，就是为了解决这个问题。

## 3. 多窗口设置漂移

如果不在读取前做 `reloadSettingsIfNeeded()`，会出现：

- 当前窗口以为默认筛选是 `Pro`
- 另一个窗口已经切成了 `All`
- 定时任务与用户界面看到的候选集不一致

## 4. 筛选条件变了，轮次记忆没清空

这会导致新筛选条件下，系统错误跳过本该参与的账号。

项目通过 `autoSwitchRoundFilterKey` 把“轮次状态”绑定到了筛选条件上。

## 5. 严格候选为空后系统僵死

如果没有宽松候选兜底，账号池很容易进入“看起来都不能用，所以永远不再尝试”的状态。

宽松模式的存在，保证了系统还能自救一次。

## 最佳实践总结

1. **账号池不等于账号列表**，必须把查询、筛选、调度、真实登录态切换连成闭环。
2. **先解决串号，再谈缓存**，多账号场景下错误复用 token 的危害比重新登录更大。
3. **自动切号规则必须可解释**，计划类型、周额度、日额度、轮次记忆都要有明确优先级。
4. **后台调度不要绑在 WebView 前端上**，否则一关面板就失效。
5. **真正有业务价值的切号，是把目标客户端会话切过去，而不是本地状态改过去。**
