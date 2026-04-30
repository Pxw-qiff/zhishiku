---
title: Claude-Design-Sys-Prompt预览Tweaks编辑模式与落盘协议
category: 项目经验
direction: AI项目
project: Claude-Design-Sys-Prompt
tags:
  - Tweaks
  - 编辑模式
  - postMessage
  - 状态持久化
  - HTML原型
scenes:
  - 在原项目中解决用户从宿主工具栏打开 Tweaks 后，页面内参数面板如何即时生效并把改动写回 HTML 文件
  - 在线原型编辑器、低代码预览器、AI 页面生成器都会遇到相同的编辑模式握手与状态持久化问题
  - 产品经理会说：我改颜色和字号后，页面马上变，刷新后这些修改还得保留
pitfalls:
  - 编辑模式握手顺序错误
  - EDITMODE块JSON非法
  - 多编辑块冲突
  - Tweaks关闭后控件残留
related:
  - type: 上下游
    doc: 项目经验/AI项目/Claude-Design-Sys-Prompt/claude-design-sys-prompt-设计代理协议全景
    note: 本文展开设计工件里的 Tweaks 子协议，对方说明整个设计代理的交付闭环。
  - type: 同源模式
    doc: 项目经验/AI项目/单页编辑模式技术架构
    note: 两者都涉及“编辑模式”，但本文是宿主预览协议，单页编辑模式技术架构是 PPT 业务流程与项目状态管理，不是同一实现对象。
capabilities:
  - 编辑模式消息握手
  - 原型参数热更新
  - 根HTML状态落盘回写
  - 预览内控件显隐控制
created: 2026-04-21
complexity: ⭐⭐⭐⭐
---

## 业务背景

这个项目里，用户并不是只看 Agent 生成的 HTML 页面，还会在宿主工具栏里打开 **Tweaks**，然后直接调：

- 颜色
- 字号
- 间距
- 版式变体
- 功能开关
- 文案选项

真正要解决的问题是：**页面里的调参控件，怎样和宿主编辑模式打通，并且把改动持久化到根 HTML 文件里。**

如果只做本地 `useState` 或普通前端表单，用户能看到页面变化，但一刷新就丢；如果只做文件回写、不做页面内热更新，用户又看不到即时效果。所以这套协议同时要求：

1. **宿主能控制页面是否进入编辑模式**
2. **页面能即时响应切换，显示或隐藏 Tweaks 面板**
3. **用户改值后页面立即变化**
4. **改动还能通过宿主回写到 HTML 文件，刷新后继续生效**

这就是这篇文档的核心现场。

## 业务规则与数据设计

### 规则 1：先监听，再宣告可编辑

源码里把顺序写得非常死：

1. 先在 `window` 上注册 `message` 监听器
2. 处理：
   - `__activate_edit_mode`
   - `__deactivate_edit_mode`
3. 只有监听器活了，才能发：
   - `__edit_mode_available`

这个顺序不是代码洁癖，而是业务稳定性要求。

因为如果先告诉宿主“我支持编辑模式”，宿主马上把激活消息发过来，而页面自己的监听器还没挂上，这个激活消息就会丢掉。最终表象就是：

- 工具栏里出现了 Tweaks 开关
- 用户也点开了
- 但页面里什么都没显示

这类问题最难排查，因为页面本身没有报错，只是握手时序错了。

### 规则 2：状态改动不是本地变量，而是“部分键合并”

用户每次改一个值后，页面要给宿主发：

```javascript
window.parent.postMessage({
  type: '__edit_mode_set_keys',
  edits: { fontSize: 18 }
}, '*');
```

这里的业务语义是：

- 不是整块配置全量覆盖
- 而是 **按键局部提交**
- 宿主拿到后与已有配置做 merge
- 然后回写文件

这样做的好处有两个：

1. 页面里的 Tweaks UI 可以逐项更新，不需要维护一个巨大配置对象一次性提交
2. 宿主回写时更稳，减少因为某个未展示字段被误覆盖导致的配置丢失

### 规则 3：持久化基准必须放在根 HTML 的唯一编辑块里

源码要求把默认配置包在这类注释标记中：

```javascript
const tweakDefaults = /*EDITMODE-BEGIN*/{
  "primaryColor": "#D97757",
  "fontSize": 16,
  "dark": false
}/*EDITMODE-END*/;
```

这里最关键的不是变量名，而是下面 4 个硬约束：

1. `EDITMODE-BEGIN` / `EDITMODE-END` 中间必须是 **合法 JSON**
2. 键和值都要用双引号，不能写 JS 对象字面量风格的单引号和尾逗号
3. 整个根 HTML 文件里只能有 **一个** 这样的编辑块
4. 这个块必须放在 **inline script** 里，宿主才知道去哪里读写

所以宿主真正解析的不是你的 React state，而是这段 JSON。

### 规则 4：Tweaks 面板必须是“可见时存在，不可见时完全退出视觉层”

代码里的建议非常明确：

- 面板可以做成右下角小浮窗
- 表面要叫 **Tweaks**，与宿主工具栏开关一致
- 当 Tweaks 关闭时，控件要完全隐藏
- 页面本身应该仍然像一个最终设计稿，而不是半成品编辑器

这说明 Tweaks 的定位不是长期常驻后台系统，而是 **设计迭代时临时打开的可视化调参层**。

## 完整实现流程

```mermaid
graph TD
    A[页面开始加载] --> B[注册window message监听]
    B --> C[处理activate/deactivate消息]
    C --> D[向宿主声明__edit_mode_available]
    D --> E[宿主显示Tweaks开关]
    E --> F[用户开启Tweaks]
    F --> G[页面显示Tweaks面板]
    G --> H[用户修改参数]
    H --> I[页面本地即时生效]
    I --> J[postMessage发送__edit_mode_set_keys]
    J --> K[宿主合并JSON并回写根HTML]
    K --> L[刷新后从编辑块重新加载状态]
```

### 1. 页面初始化时先把握手地基打好

页面一上来先做的不是渲染面板，而是把与宿主之间的消息通道注册好。只要监听器没挂好，就不允许宣布自己支持编辑模式。

### 2. 宿主负责开关，页面负责响应

这个协议里，是否显示 Tweaks 面板，不由页面自己猜，也不由 URL 参数控制，而是由宿主消息决定：

- 收到 `__activate_edit_mode` → 显示面板
- 收到 `__deactivate_edit_mode` → 隐藏面板

这能确保工具栏状态和页面视觉状态一致，不会出现“宿主以为开了，页面还关着”的双状态问题。

### 3. 用户改值时必须双写

一个完整的参数修改动作要做两件事：

1. **本地即时应用**
   - 让用户立刻看到新颜色、新字号、新布局
2. **通过消息把修改交给宿主持久化**
   - 让刷新后仍能保留

少了任意一步都会出问题：

- 只做本地应用 → 刷新丢失
- 只做宿主回写 → 用户看不到即时反馈

### 4. 刷新后重新从编辑块恢复默认态

宿主改写根 HTML 后，下一次页面加载时就不该再读老默认值，而是要从 `EDITMODE` 块里读到已经被合并后的配置。这就是“调参能落盘”的闭环。

## 关键代码实现

### 最小可用握手模板

```html
<script>
const tweakDefaults = /*EDITMODE-BEGIN*/{
  "primaryColor": "#D97757",
  "fontSize": 16,
  "dark": false
}/*EDITMODE-END*/;

let editMode = false;
let state = { ...tweakDefaults };

window.addEventListener('message', (event) => {
  if (event.data?.type === '__activate_edit_mode') {
    editMode = true;
    renderTweaks();
  }

  if (event.data?.type === '__deactivate_edit_mode') {
    editMode = false;
    renderTweaks();
  }
});

window.parent.postMessage({ type: '__edit_mode_available' }, '*');

function updateTweak(key, value) {
  state[key] = value;
  applyState(state);
  window.parent.postMessage({
    type: '__edit_mode_set_keys',
    edits: { [key]: value }
  }, '*');
}
</script>
```

这里的重点不是某个函数名，而是：

- 监听器先于 `__edit_mode_available`
- 更新时发局部键
- 基准配置在唯一 `EDITMODE` 块中

## 遇到的问题与解决过程

## 1. 先发 `__edit_mode_available`，后挂监听器

**现象：** 工具栏开关已经出现，但点击后页面没有 Tweaks 面板。

**根因：** 宿主的激活消息先到，页面还没开始监听。

**解决方案：** 强制把“先监听后宣告”写成固定模板；只要顺序变了，就视为协议违背。

## 2. `EDITMODE` 块写成了 JS 对象，不是 JSON

**现象：** 页面初次加载正常，但 Tweaks 改完后刷新不生效，或者宿主回写失败。

**根因：** 宿主不是执行 JS，而是解析注释块中的 JSON。只要出现：

- 单引号
- 未加引号的键
- 尾逗号
- 注释

就会解析失败。

**解决方案：** 把编辑块严格当 JSON 数据区维护，而不是可随意书写的脚本片段。

## 3. 一个 HTML 里出现多个编辑块

**现象：** 某些字段能保存，某些字段保存后被别的块覆盖，或者宿主找错位置。

**根因：** 宿主只期望根 HTML 有一个可回写区域。多块意味着回写目标不唯一。

**解决方案：** 约束为根 HTML 单块；复杂配置也收敛进同一个 JSON 对象。

## 4. Tweaks 关闭后控件还占视觉空间

**现象：** 用户明明关闭了 Tweaks，截图或演示时右下角还残留调参控件。

**根因：** 面板只是视觉透明了，但没真正移出交付态。

**解决方案：** 关闭时彻底隐藏控件，让最终页面保持“可交付成品”的视觉状态。

## 可复用经验

1. **任何宿主管理的编辑模式，都要先挂监听器再宣告能力。**
2. **页面内调参要做“双写”：本地热更新 + 宿主持久化。**
3. **可回写的数据区必须是唯一、合法、可解析的结构化块。**
4. **编辑器控件是运行时辅助层，不应污染最终交付视觉。**

## 适用场景

- AI 原型生成器的在线调参面板
- 低代码页面预览器里的样式开关
- IDE 内设计稿/原型预览的在页修改能力
- 需要“改一次、刷新后还在”的 HTML 工件系统
