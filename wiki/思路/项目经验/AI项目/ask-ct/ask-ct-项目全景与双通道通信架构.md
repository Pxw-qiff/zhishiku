---
title: ask-ct项目全景与双通道通信架构
category: 项目经验
direction: AI项目
project: ask-ct
tags:
  - VS Code Extension
  - WebView
  - 长轮询
  - SQLite
  - 本地协同
scenes:
  - VS Code扩展内任务协同
  - 本地AI执行器长轮询领任务
  - WebView控制面与本地服务协作
pitfalls:
  - 面板关闭误停轮询服务
  - requestId响应错配
  - 前端资源路径回退失效
related:
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-长轮询任务投递与可靠消息补偿
    note: 本文交代整体双通道架构，对方展开数据面长轮询、消息领取与断开回滚
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-windsurf账号池与智能切号
    note: 本文说明账号模块在整体系统中的位置，对方展开Windsurf账号池、配额查询与切号落地
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-卡密授权与设备绑定门禁
    note: 本文描述授权门禁在主链路中的位置，对方展开卡密验证、设备绑定与中间件拦截
  - type: 上下游
    doc: 项目经验/AI项目/ask-ct-SQLite单机一致性与消息事务补偿
    note: 本文给出本地存储与消息基础设施总览，对方展开多窗口一致性、文件锁与事务补偿
  - type: 同源模式
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-acp编辑器协议桥接
    note: 本文侧重 VS Code 扩展里的双通道协同，对方侧重 ACP 协议下的工作区绑定、审批桥接和流式事件回推。
  - type: 同源模式
    doc: 项目经验/AI项目/Hermes-Agent/hermes-agent-多入口ai代理平台全景
    note: 本文聚焦 VS Code 扩展里的控制面与数据面双通道，对方从 CLI、Gateway、ACP、Batch 统一内核角度总结多入口 Agent 平台设计。
capabilities:
  - 控制面与数据面双通道解耦
  - VS Code WebView请求响应封装
  - 面板生命周期与后台服务解耦
created: 2026-04-18
updated: 2026-04-20
complexity: ⭐⭐⭐⭐
---

## 业务背景

`ask-ct` 不是一个普通的聊天面板插件，它解决的是一个更具体的问题：

1. **用户需要在 VS Code 内维护多个独立对话上下文**，每个对话都代表一条持续执行的任务链路。
2. **真正执行任务的 AI 并不运行在插件内部**，而是作为外部执行器，持续等待任务下发。
3. **插件既要做控制台，又要做任务投递器**：
   - 一边给用户提供对话、消息、账号、授权、文件选择等管理能力；
   - 一边把任务可靠地送到本地 AI 执行器；
   - 还要在 VS Code 生命周期、多窗口、本地持久化这些约束下持续工作。

这个场景下，如果全部通信都走一种通道，会出现两个问题：

- 如果全走 `vscode.postMessage`，外部执行器无法直接消费任务。
- 如果全走 HTTP，WebView 内部的管理操作会被拆散成大量本地接口，状态同步和鉴权链会很乱。

所以项目最终选择了 **双通道架构**：

- **控制面**：WebView ↔ Extension，走 `vscode.postMessage`
- **数据面**：外部执行器 ↔ 本地 PollServer，走 HTTP 长轮询

这套划分，是整个项目最核心的架构决策。

## 系统中的参与角色

### 1. VS Code 扩展宿主

运行在 `src/` 下的 TypeScript 代码里，负责：

- 初始化本地数据库
- 注册命令
- 打开 WebView 面板
- 启动本地长轮询服务
- 管理账号池与授权状态

### 2. WebView 前端

运行在 `frontend/` 中，负责：

- 展示对话列表、聊天视图、账号管理、设置页
- 把用户操作统一转换成 `api_call`
- 用 `requestId` 把异步请求与响应配对
- 接收 `port_update`、`license_required`、`add_file_paths` 等扩展侧事件

### 3. PollServerManager

这是数据面的核心：

- 在本机启动一个 Express 服务
- 暴露 `GET /api/conversations/:conversationId/poll`
- 给外部 AI 执行器投递任务、等待、结束三种消息
- 在客户端断线时做消息回滚补偿

### 4. 外部 AI 执行器

外部执行器不嵌在扩展进程里，它只需要遵守固定协议：

```bash
curl -s http://localhost:{port}/api/conversations/{conversationId}/poll?timeout=3600
```

插件创建对话时，会把这条命令写进提示词里，要求执行器按固定方式轮询。

### 5. Windsurf 账号模块

插件内部还承担一个辅助但很重要的职能：

- 管理多组 Windsurf 账号
- 查询日/周额度
- 一键切号 / 智能切号
- 通过 patch 机制把新账号的 `apiKey` 真正注入 Windsurf 扩展

### 6. 授权门禁模块

除了授权相关 API，其他 WebView 调用默认都要经过卡密校验：

- 本地只保存 `secretKey`
- 有效性与设备绑定都以远程校验为准
- 校验失败时，扩展直接向前端返回 `license_required`

## 为什么要拆成双通道

## 控制面：`postMessage`

适合处理以下动作：

- 创建/删除/结束对话
- 发送消息
- 批量删除消息
- 账号导入、额度查询、切号
- 卡密激活、换卡、状态查询
- 文件选择、对话导出

这类动作有两个特点：

1. 都是 **用户在 WebView 中主动发起**；
2. 都需要 **统一的请求-响应配对、异常提示、授权拦截**。

所以 `WebViewCommunication.handleApiCall()` 成为唯一入口，前端统一通过 `WebViewAPI.call()` 发送：

```json
{
  "type": "api_call",
  "api": "createConversation",
  "params": {...},
  "requestId": "..."
}
```

扩展侧返回：

```json
{
  "type": "api_response",
  "requestId": "...",
  "success": true,
  "data": {...}
}
```

这个协议的意义不只是“好看”，而是保证：

- 前端 Promise 不会串响应
- 卡密拦截能统一返回
- 所有 UI 交互都能复用一套错误处理逻辑

## 数据面：HTTP 长轮询

外部执行器并不在 WebView 内部，它不能直接消费 `postMessage`。项目把“任务投递”单独拆成数据面，暴露给本地执行器：

- `type=task`：有新任务，继续执行
- `type=waiting`：暂时没任务，继续轮询
- `type=end`：对话结束，停止轮询
- `type=error`：服务端异常兜底

这样设计后，外部执行器不需要理解插件内部状态，也不需要接入 VS Code API，只需要持续轮询一个 HTTP 地址。

## 核心模块分工

## 1. `extension.ts`

扩展激活时完成几件关键事情：

1. 初始化 `DatabaseService`
2. 创建 `ConversationPanelProvider`
3. 注册侧边栏视图
4. 注册三个命令：
   - `ask-ct.openPanel`
   - `ask-ct.addFileToChat`
   - `ask-ct.autoSwitchAccount`
5. 创建右下角状态栏按钮“一键换号”
6. 扩展激活后自动打开面板

也就是说，用户打开 VS Code 后，不需要自己再搭后端服务，插件会主动把完整运行环境装起来。

## 2. `WebViewProvider.ts`

它是整个 UI 宿主：

- 创建 `WebviewPanel`
- 允许脚本运行
- 允许 `dist/frontend` 和 `frontend` 双路径加载资源
- 初始化 `ConversationService`、`MessageService`、`WebViewCommunication`
- 启动单例 `PollServerManager`
- 把最终端口回传给前端

这里有一个重要细节：

> **面板关闭时不会停止 Poll 服务，只有扩展卸载才会停止。**

这是为了解决真实使用中的问题：

- 用户可能只是临时关闭界面
- 但外部执行器仍在长轮询
- 如果面板关闭时把服务一起停掉，任务链会被硬中断

所以项目把服务生命周期提升到扩展级别，而不是面板级别。

## 3. `WebViewCommunication.ts`

它承担三层职责：

### 第一层：协议转换

把前端的 `api_call` 转成具体 service 调用。

### 第二层：统一授权拦截

所有非白名单 API 先经过 `LicenseMiddleware.verify()`。

### 第三层：统一错误返回

service 抛错后统一封装为 `api_response.success=false`。

这让 UI 层不需要直接知道后端服务对象，只要知道一个 `api` 名称即可。

## 4. `ConversationService`

这是控制面对话主链路的业务层，负责：

- 创建/删除/结束/批量停止对话
- 生成提示词
- 生成外部执行器固定轮询命令
- 自动新建 Windsurf 对话
- 自动切换模型
- 自动粘贴提示词并在 Windows 下模拟回车发送

这意味着“创建对话”并不是只往数据库插一条记录，而是会联动：

- 数据库
- Poll 端口
- Windsurf 对话窗口
- 模型选择
- 剪贴板
- 发送动作

## 5. `MessageService`

负责：

- 发送任务消息
- 获取对话消息
- 批量删除消息
- 承接长轮询逻辑 `pollMessages()`

它和 `DatabaseService` 的组合，本质上形成了一个本地单机消息投递层。

## 6. `AccountService`

负责：

- 账号导入、删除、清空
- 日/周额度查询
- 代理优先、直连回退
- 登录与切号
- 智能切号定时任务
- 多窗口共享账号列表与设置文件

它不是普通“账号列表 CRUD”，而是完整的账号池调度模块。

## 7. `LicenseService + LicenseMiddleware`

负责：

- 卡密激活
- 设备绑定
- 定时验证缓存
- 白名单 API 放行
- 业务 API 拦截

这使插件具备了“本地运行，但授权由远端控制”的能力。

## 本地数据设计

## 1. 对话与消息表

项目把任务上下文拆成三张核心表：

```sql
CREATE TABLE conversations (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  terminal_name TEXT,
  status TEXT DEFAULT 'active',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL,
  type TEXT NOT NULL,
  content TEXT,
  image_paths TEXT,
  is_read INTEGER DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE terminal_mappings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL UNIQUE,
  terminal_name TEXT NOT NULL,
  process_id TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

这里的业务语义是：

- `conversations`：任务上下文本身
- `messages`：真正投递给执行器的指令队列
- `terminal_mappings`：对话与终端/执行环境的映射

## 2. 账号池文件

账号池没有存在 SQLite 里，而是单独落在全局目录：

- `windsurf-accounts.json`
- `settings.json`

这样做的原因是：

- 账号模块本身与对话消息不是同一类数据
- 账号列表和筛选设置需要方便地跨窗口共享
- 账号 JSON 结构变化频繁，比 SQL 迁移更轻量

## 3. 授权存储

授权本地只保留：

- `secretKey`

不持久化：

- 授权是否有效
- 到期时间的最终判定
- 设备绑定结果

这些都以内存缓存 + 远端校验为准，避免本地可伪造。

## 关键链路还原

## 链路1：插件启动

```text
VS Code 激活扩展
↓
初始化 DatabaseService
↓
创建 ConversationPanelProvider
↓
自动打开 WebView 面板
↓
WebViewProvider 初始化服务
↓
PollServerManager 启动本地 Express
↓
端口通过 port_update 回传给前端
↓
前端加载对话列表/授权状态/设置
```

## 链路2：创建对话

```text
前端 createConversation
↓
WebViewCommunication.handleApiCall
↓
ConversationService.createConversation
↓
数据库创建 conversation + terminal_mapping
↓
生成包含 curl 长轮询命令的提示词
↓
可选：自动打开 Windsurf 新对话
↓
可选：切模型、粘贴提示词、模拟回车
↓
前端进入聊天视图
```

## 链路3：发送任务给执行器

```text
用户在聊天面板输入任务
↓
WebViewAPI.sendMessage
↓
MessageService.sendMessage
↓
DatabaseService.addMessage(type=task)
↓
外部执行器下一轮 poll 时领取消息
```

## 链路4：结束对话

```text
用户点击结束对话
↓
ConversationService.endConversation
↓
更新 conversation.status=closed
↓
追加一条 type=end 消息
↓
执行器 poll 到 end 后 should_continue=false
↓
停止轮询
```

## 为什么这个项目可复制

如果只看表面，这个项目像“多对话聊天面板 + 账号管理”。

但真正可复用的是它的组合方式：

1. **UI 管理能力不和执行器协议耦死**
2. **WebView 生命周期不影响后台服务生命周期**
3. **本地消息投递用 SQLite + 事务补偿，而不是依赖远程 MQ**
4. **账号切换不是只换本地显示，而是把真实登录态打进 Windsurf 扩展**
5. **授权门禁是在 WebView API 入口统一拦截，而不是散落在各个按钮逻辑里**

这套方案尤其适合：

- 需要在编辑器内搭一个“任务控制台”的工具
- 执行器在外部进程或外部 agent 中运行
- 又不想额外部署一套常驻后端服务

## 实际踩坑

## 1. 面板生命周期误伤后台服务

如果把 Poll 服务绑在 WebView 面板生命周期上，用户一关面板，外部执行器就会立刻失联。

项目最终把规则定为：

- 面板关闭：只清理 UI 与 communication
- 扩展卸载：才真正停止 Poll 服务

## 2. 前后端请求响应错配

前端所有调用都走 Promise，如果 `requestId` 缺失或不对应，Promise 就无法归因，UI 会表现成“卡死”或“无响应”。

所以 `api_call/api_response + requestId` 被固定成统一协议，而不是局部约定。

## 3. 前端资源路径在开发态与产物态不一致

生产态走 `dist/frontend`，开发态可能只有 `frontend`。如果只写死一种路径，开发或打包后的其中一个场景会直接白屏。

因此 `WebViewProvider._getHtmlForWebview()` 做了双路径容错：

- 优先 `dist/frontend`
- 不存在则回退 `frontend`

## 4. 账号、设置、数据库都要跨窗口共享

如果继续使用工作区局部存储，不同窗口会各写各的，最终出现：

- 当前激活账号不同步
- 切号筛选不一致
- 对话或消息互相覆盖

所以项目把这些状态都提升到 **全局 AppData 路径**，并配合多窗口 reload 检测与文件锁使用。

## 适用场景

1. **编辑器内任务驾驶舱**：用户在插件里维护任务，而真正执行动作的 agent 在外部运行。
2. **本地私有执行链**：不希望把源码、任务内容直接交给远端 SaaS 管理后台。
3. **单机可靠任务投递**：不想引入 Redis / MQ / 远端调度服务，但仍要求任务别丢。
4. **有账号池与本地授权需求的开发工具**：需要同时管理 AI 账号与插件授权。

## 最佳实践总结

1. **控制面与数据面分开**：用户操作和任务投递不要共用一套通信方式。
2. **统一入口做鉴权与错误处理**：WebView API 必须集中分发。
3. **后台服务不要跟 UI 生命周期硬绑定**：否则运行中的任务会被界面动作误伤。
4. **对“本地工具”也要做一致性设计**：多窗口、断线、资源回退都是真问题。
5. **账号切换要切到真实登录态**：只改本地状态没有业务意义，必须落到目标扩展/客户端的认证链路里。
