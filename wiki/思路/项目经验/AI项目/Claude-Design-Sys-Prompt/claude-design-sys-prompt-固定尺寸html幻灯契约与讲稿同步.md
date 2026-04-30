---
title: Claude-Design-Sys-Prompt固定尺寸HTML幻灯契约与讲稿同步
category: 项目经验
direction: AI项目
project: Claude-Design-Sys-Prompt
tags:
  - HTML幻灯
  - deck_stage
  - speaker-notes
  - 固定尺寸画布
  - postMessage
scenes:
  - 在原项目中解决 AI 生成的 HTML 幻灯、演示稿和视频型内容如何在任意预览窗口保持 16:9 画布、翻页可用、讲稿同步
  - 浏览器内汇报生成、AI deck 工具、演示稿交付平台都会遇到固定尺寸舞台和讲稿联动问题
  - 产品经理会说：窗口变小也别乱，翻页要顺，讲稿要跟着页码走，打印还得正常
pitfalls:
  - 控件放进缩放容器
  - slideIndexChanged缺失
  - 手写deck壳漏协议
  - 刷新丢当前页
related:
  - type: 上下游
    doc: 项目经验/AI项目/Claude-Design-Sys-Prompt/claude-design-sys-prompt-设计代理协议全景
    note: 本文聚焦固定尺寸 deck 子协议，对方给整个设计工件的交付全景。
  - type: 上下游
    doc: 项目经验/AI项目/Claude-Design-Sys-Prompt/claude-design-sys-prompt-预览批注命中源码的运行时元素定位协议
    note: deck 自动打的 `data-screen-label` 会直接影响批注上下文与源码命中。
capabilities:
  - 固定尺寸舞台缩放
  - 幻灯翻页与位置持久化
  - 讲稿与页码同步
  - deck宿主依赖契约复用
created: 2026-04-21
complexity: ⭐⭐⭐⭐
---

## 业务背景

在这个项目里，设计代理输出的不只是普通网页，还包括：

- Slide deck
- Presentation
- Video-style HTML artifact
- 固定尺寸展示内容

这类内容和普通网页最大的差别是：**它不是依赖浏览器自然流式布局，而是要维持一块固定画布。**

例如：

- 幻灯默认是 `1920×1080`
- 比例是 `16:9`
- 用户可能在全屏里看，也可能在很小的 IDE 预览窗里看
- 页面要能翻页
- 页面要能保留上次看到哪一页
- 页面可能还要带 speaker notes
- 最终可能要打印成 PDF 或导出 PPTX

如果把它当普通网页做响应式布局，最直接的后果就是：

- 小窗下比例失真
- 控件缩到点不到
- 页码状态不同步
- 讲稿跟不上当前页
- 导出与预览结果不一致

所以源码把 deck 视为一种 **有严格宿主契约的固定尺寸工件**。

## 业务规则与数据设计

### 规则 1：固定尺寸内容必须自己实现舞台缩放

源码明确要求：

- 固定尺寸画布默认 `1920×1080`
- 外层要有全视口 stage
- 通过 `transform: scale()` 缩放内容以适应当前窗口
- 缩放后采用 letterbox 方式居中
- 背景通常为黑色或统一舞台底色

这里的业务含义是：

- 内容内部的坐标、版式、字号，始终按照固定尺寸设计
- 不因预览窗口变化而重排内容语义
- 外层只负责“缩放整个舞台”，不负责“重做布局”

### 规则 2：翻页控件必须放在缩放元素之外

源码把这点单独拎出来强调：

- `prev / next` 控件必须放在缩放容器外部
- 否则在小屏下，按钮会跟着一起缩小
- 用户看到按钮了，但实际点击区域太小，操作体验极差

这是 deck 场景里非常典型的交互坑。

普通前端容易把所有内容都包进同一个缩放层里，视觉上似乎没问题，但交互层已经坏了。

### 规则 3：Deck 不要手写壳子，优先复用 `deck_stage.js`

源码明确要求：

- deck 场景不要手搓基础壳子
- 要优先复制 `deck_stage.js`
- 每一页作为 `<deck-stage>` 的直接子 `section`

原因不是偷懒，而是这个 starter 已经带好了宿主依赖的行为：

- 缩放
- 键盘 / 点击翻页
- 页码 overlay
- `localStorage` 持久化当前位置
- print-to-PDF
- 自动给 slide 打 `data-screen-label`
- 自动给 slide 打 `data-om-validate`
- 向父窗口发送 `{slideIndexChanged: N}`

这意味着 `deck_stage.js` 不只是一个 UI 组件，而是 **宿主协议的实现载体**。

### 规则 4：speaker notes 是显式启用功能，不允许默认乱加

源码要求：

- 只有用户明确要求时，才加 speaker notes
- notes 通过：

```html
<script type="application/json" id="speaker-notes">
[
  "Slide 0 notes",
  "Slide 1 notes"
]
</script>
```

- 页面初始化和每次翻页，都要向父窗口发送当前 slide index

这里有两个关键业务约束：

1. **notes 是演讲稿，不是页面补字区**
   - 不该默认塞一堆内容进去
2. **notes 依赖 slide index 同步**
   - 如果页码消息不发，讲稿系统就不知道现在应该显示哪一段

### 规则 5：播放位置必须持久化

源码在输出规范里明确要求：

- deck / video 内容的当前位置要持久化
- 刷新后能恢复

这是针对真实设计协作行为做出的规则，因为用户在迭代时非常常见的动作就是：

- 改一点
- 刷新看看
- 再改

如果每次刷新都回到第一页，review 成本会直线上升。

## 完整实现流程

```mermaid
graph TD
    A[确定输出为deck或固定尺寸内容] --> B[复制deck_stage.js]
    B --> C[将每页作为deck-stage直接子section]
    C --> D[外层stage根据窗口做scale]
    D --> E[翻页控件放在缩放层外]
    E --> F[初始化时恢复localStorage中的页码]
    F --> G[每次翻页发送slideIndexChanged]
    G --> H{用户是否要求讲稿?}
    H -->|是| I[挂speaker-notes JSON]
    H -->|否| J[不生成notes]
    I --> K[宿主按页同步讲稿]
    J --> L[继续正常预览/打印/导出]
    K --> L
```

### 1. 先把内容定成固定尺寸画布

一旦确定这是 deck 或演示型内容，设计系统就不应该再按“网页容器宽度变化就自动改版式”的思路处理，而是把一页内容固定在统一画布里。这样才能保证：

- 视觉节奏稳定
- 页与页之间风格统一
- 导出截图、PDF、PPTX 时更接近预期

### 2. 舞台负责缩放，内容负责表达

固定尺寸内容的正确分工是：

- **内容层**：只管 1920×1080 里的布局
- **舞台层**：只管根据窗口大小做 scale 和居中

这和普通响应式网页完全不同。普通网页是在内容层不断重排；这里是舞台层缩放整个画面。

### 3. 翻页、页码、讲稿、打印都挂在同一个 stage 上

`deck_stage.js` 的价值就在于把这些看似分散的能力绑进一个统一容器：

- 当前页状态
- 翻页行为
- 页码显示
- notes 同步
- print 行为
- slide 标签打点

这样后面无论是宿主预览、批注系统，还是导出工具，面对的都是一套稳定结构。

### 4. 讲稿不是页面内容的一部分，而是并行索引内容

speaker notes 用 JSON 数组表达，本质上是：

- 每一页有一段平行的演讲脚本
- 页面本身可以更少文字
- 讲稿由宿主根据 `slideIndexChanged` 外部渲染或同步

这避免了把页面本体塞得很满，又让演讲语境能跟随当前页变化。

## 关键代码实现

### 最小 deck 结构

```html
<script src="deck_stage.js"></script>
<deck-stage>
  <section>
    <h1>Title</h1>
  </section>
  <section>
    <h2>Agenda</h2>
  </section>
</deck-stage>
```

关键点不是标签长什么样，而是：

- 每页必须是直接子 `section`
- stage 负责统一缩放与行为
- 宿主依赖的数据标记由 stage 自动补全

### speaker notes 结构

```html
<script type="application/json" id="speaker-notes">
[
  "先介绍问题背景，再引出本页结论。",
  "这一页解释时间线和关键节点。"
]
</script>
```

### 页码同步契约

```javascript
window.postMessage({ slideIndexChanged: 3 });
```

这类消息要求：

- 初始化时发一次
- 每次翻页时都发一次

否则讲稿系统只会停留在旧页上下文。

## 遇到的问题与解决过程

## 1. 把翻页按钮放进缩放层

**现象：** 页面缩小时，按钮也跟着变小，用户很难点中。

**根因：** 把交互控件和固定画布一起缩放了。

**解决方案：** 让内容画布缩放，控件独立在外层，保持稳定可点区域。

## 2. 忘发 `slideIndexChanged`

**现象：** 讲稿能渲染出来，但翻页后不更新，始终停在旧页讲稿。

**根因：** 页码变化只存在于页面内部状态，没有同步给宿主。

**解决方案：** 在初始化和每次 slide change 时统一发消息；优先用已实现该能力的 starter。

## 3. 自己手写 deck 壳子，漏掉宿主依赖标记

**现象：** 页面看起来能翻页，但批注系统识别不到 slide，导出或校验也不稳定。

**根因：** 自己只做了视觉翻页，没有把 `data-screen-label`、`data-om-validate`、页码同步这些宿主依赖行为补齐。

**解决方案：** 对 deck 场景优先复用 `deck_stage.js`，不要重复造一个只满足视觉、不满足协议的壳子。

## 4. 刷新后总回到第一页

**现象：** 设计 review 时每次改完刷新，演示位置丢失。

**根因：** 没把当前页存到 `localStorage`。

**解决方案：** 把当前位置持久化当作 deck 的必备能力，而不是锦上添花的 UX 优化。

## 可复用经验

1. **固定尺寸内容要把布局与适配分层：内容固定，舞台缩放。**
2. **所有宿主相关能力应尽量收口到统一 stage 组件。**
3. **讲稿同步依赖页码消息，不是靠宿主猜当前页。**
4. **设计迭代场景里，当前位置持久化能显著降低 review 成本。**

## 适用场景

- AI 生成 HTML 演示稿 / 汇报 deck
- 浏览器内可翻页产品宣讲页
- 需要 speaker notes 的演讲支持系统
- 要兼顾预览、打印、导出的固定尺寸展示内容
