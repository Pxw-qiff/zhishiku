---
title: Claude-Design-Sys-Prompt单文件HTML原型的多脚本React-Babel装配规范
category: 项目经验
direction: AI项目
project: Claude-Design-Sys-Prompt
tags:
  - React
  - Babel
  - 单文件HTML
  - 组件装配
  - 原型工程化
scenes:
  - 在原项目中解决单个 HTML 原型为了避免文件过大而拆成多个 React/Babel 脚本后，如何仍然稳定运行与共享组件
  - 浏览器沙箱原型、交互 demo、低代码单文件交付都会遇到同类的前端装配与作用域冲突问题
  - 产品经理会说：可以拆文件提升可维护性，但我不接受一拆就打不开或者某个组件突然找不到
pitfalls:
  - styles全局重名
  - Babel脚本作用域隔离
  - CDN版本漂移
  - type-module导入失效
related:
  - type: 上下游
    doc: 项目经验/AI项目/Claude-Design-Sys-Prompt/claude-design-sys-prompt-设计代理协议全景
    note: 本文聚焦单 HTML 原型的脚本装配规则，对方给整体设计工件交付框架。
  - type: 上下游
    doc: 项目经验/AI项目/Claude-Design-Sys-Prompt/claude-design-sys-prompt-预览tweaks编辑模式与落盘协议
    note: Tweaks 面板通常也运行在同一个 HTML 工件里，脚本拆分方式会直接影响编辑模式是否稳定。
capabilities:
  - 多Babel脚本组件共享
  - 全局样式命名隔离
  - 单HTML原型工程化拆分
  - 运行时依赖固定版本控制
created: 2026-04-21
complexity: ⭐⭐⭐⭐
---

## 业务背景

这份源码一边要求 HTML 工件要方便交付，一边又明确要求：

- 不要把大文件写到 1000 行以上
- 复杂原型应该拆成多个较小文件
- 组件、辅助脚本、样式可以拆出去再导入

这就带来一个很现实的工程问题：**单 HTML 原型一旦开始拆分 React / Babel 脚本，浏览器运行模型和常规打包项目完全不同。**

它没有：

- Vite
- Webpack
- ESModule 编译链
- npm 依赖管理
- TypeScript 构建产物

它有的是：

- 直接在浏览器里加载 UMD React
- 用 Babel standalone 现场转 JSX
- 多个 `<script type="text/babel">` 文件
- 单 HTML 页面作为最终交付物

这时最容易出现的不是业务逻辑问题，而是**装配级问题**：

- 组件能写，但跨文件拿不到
- `styles` 对象互相覆盖
- CDN 版本变了，行为漂移
- 脚本导入方式和运行环境不兼容

所以源码专门把这类问题收口成一套“单文件原型的浏览器装配规范”。

## 业务规则与数据设计

### 规则 1：React / Babel 版本必须固定到指定 CDN 与完整 integrity

源码要求必须用固定版本：

```html
<script src="https://unpkg.com/react@18.3.1/umd/react.development.js" integrity="..." crossorigin="anonymous"></script>
<script src="https://unpkg.com/react-dom@18.3.1/umd/react-dom.development.js" integrity="..." crossorigin="anonymous"></script>
<script src="https://unpkg.com/@babel/standalone@7.29.0/babel.min.js" integrity="..." crossorigin="anonymous"></script>
```

这不是形式要求，而是为了控制两类风险：

1. **版本漂移**
   - 你今天写出来能跑，明天 CDN 指向新版本后行为变了
2. **依赖不一致**
   - 多个原型文件由不同人或不同轮 AI 修改，最终混用了不同版本的运行时

固定版本后，页面行为才是可复现的。

### 规则 2：多 Babel 脚本默认不共享作用域

源码直接点明：

- 每个 `<script type="text/babel">` 转译后都有自己的作用域
- 不能假设在 `components.jsx` 里定义的 `Terminal`，在另一个脚本里天然可见

所以如果需要共享组件，就要显式导出到 `window`：

```javascript
Object.assign(window, {
  Terminal,
  Line,
  Spacer,
});
```

这条规则非常关键，因为它定义了这个环境里的“模块系统替代品”：**不是 import/export，而是全局窗口挂载。**

### 规则 3：全局样式对象必须做组件级命名隔离

源码把这一点写成非协商项：

- 不能在多个文件里都写 `const styles = {}`
- 每个全局样式对象必须带组件语义，例如：
  - `terminalStyles`
  - `toolbarStyles`
  - `deckStyles`

原因很现实：

- 多个脚本文件组合时，过于通用的全局变量名最容易冲突
- 冲突之后不是样式错一点，而是整个渲染逻辑可能直接引用到错误对象

这类问题在单 HTML 原型里比在打包项目里更隐蔽，因为没有构建期检查兜底。

### 规则 4：导入辅助脚本时不要轻易用 `type="module"`

源码明确说：

- 可以用脚本标签导入 helper 或组件脚本
- **避免**在导入脚本时使用 `type="module"`

背后的业务考虑是：当前宿主环境和内联 JSX 运行方式，是围绕 UMD React + Babel standalone 设计的。如果改成 module 语义，常见后果是：

- 加载顺序和全局变量暴露方式变了
- 浏览器对路径、作用域和时机的要求变严
- 宿主原本依赖的全局访问方式失效

### 规则 5：大文件要拆，但交付仍以“一个主 HTML”收口

这个项目允许拆分多个脚本文件，但核心交付模型仍然是：

- 一个主 HTML
- 其它脚本作为被引入的实现块
- 用户最终打开的还是统一入口

所以它追求的不是传统前端工程化，而是 **在单文件交付约束下做有限工程化**。

## 完整实现流程

```mermaid
graph TD
    A[确定原型复杂度较高] --> B[引入固定版本React/Babel]
    B --> C[把页面拆成多个小脚本文件]
    C --> D[为每个脚本设计独立命名空间]
    D --> E[共享组件显式挂到window]
    E --> F[主HTML按顺序导入脚本]
    F --> G[主入口渲染页面]
    G --> H[后续Tweaks/批注/预览协议继续工作]
```

### 1. 先固定运行时，再考虑拆分文件

在这类浏览器沙箱里，先确定 React / Babel 版本，比先写组件更重要。因为一旦运行时不稳定，后面所有问题都会被误判成业务代码错。

### 2. 拆分文件的第一原则是“边界清晰，不靠隐式共享”

一个合理的拆分方式通常是：

- `components.jsx`：可复用组件
- `tweaks.jsx`：Tweaks 面板
- `app.jsx`：主装配入口
- `helpers.js`：无 JSX 的工具逻辑

但拆分之后不能期待浏览器自动形成模块图，而要明确：

- 哪些东西需要挂 `window`
- 哪些只是文件内私有实现
- 哪些变量必须做命名隔离

### 3. 全局命名冲突要在设计阶段避免，不要等运行时撞上

在常规工程项目里，模块系统会帮你挡掉一部分命名冲突；但这里没有这种保护。源码直接要求不要用 `const styles` 这种极易重复的名字，本质上是在把“命名设计”前移成工程规则。

### 4. 主 HTML 负责最终装配顺序

因为这里没有 bundler，脚本顺序就是运行顺序。主 HTML 需要保证：

- React / ReactDOM / Babel 先到位
- 公共组件脚本先于依赖它们的入口脚本
- 最终渲染脚本放在最后

这个顺序一错，页面表现往往是“某个组件未定义”或“看起来像随机白屏”。

## 关键代码实现

### 固定版本的运行时引入

```html
<script src="https://unpkg.com/react@18.3.1/umd/react.development.js" integrity="sha384-hD6/rw4ppMLGNu3tX5cjIb+uRZ7UkRJ6BPkLpg4hAu/6onKUg4lLsHAs9EBPT82L" crossorigin="anonymous"></script>
<script src="https://unpkg.com/react-dom@18.3.1/umd/react-dom.development.js" integrity="sha384-u6aeetuaXnQ38mYT8rp6sbXaQe3NL9t+IBXmnYxwkUI2Hw4bsp2Wvmx4yRQF1uAm" crossorigin="anonymous"></script>
<script src="https://unpkg.com/@babel/standalone@7.29.0/babel.min.js" integrity="sha384-m08KidiNqLdpJqLq95G/LEi8Qvjl/xUYll3QILypMoQ65QorJ9Lvtp2RXYGBFj1y" crossorigin="anonymous"></script>
```

### 共享组件的窗口挂载

```javascript
function Terminal(props) {
  return <div>{props.children}</div>;
}

const terminalStyles = {
  shell: {
    borderRadius: 12,
  },
};

Object.assign(window, {
  Terminal,
  terminalStyles,
});
```

### 主入口中使用共享组件

```javascript
const { Terminal, terminalStyles } = window;

function App() {
  return <Terminal style={terminalStyles.shell}>Hello</Terminal>;
}
```

## 遇到的问题与解决过程

## 1. 多个文件都写 `const styles = {}`

**现象：** 某个组件突然拿到了另一个文件的样式对象，或者运行时报重复定义和引用错乱。

**根因：** 全局作用域变量命名太泛，多个脚本装配时撞名。

**解决方案：** 强制每个样式对象使用组件语义前缀，避免通用名。

## 2. 以为多个 Babel 脚本天然共享组件

**现象：** 在第二个脚本里直接使用第一个脚本定义的组件，结果运行时报未定义。

**根因：** 每个 `text/babel` 脚本拥有独立作用域。

**解决方案：** 把需要跨文件复用的组件和常量显式挂到 `window`，把它当作这个环境下的共享出口。

## 3. 省略版本号或 integrity

**现象：** 页面今天能跑，隔一段时间后出现行为不一致或难以复现的问题。

**根因：** 运行时依赖没有锁版本，外部资源发生变化后页面行为漂移。

**解决方案：** 使用源码要求的固定版本和完整 integrity，保证每次交付的运行时一致。

## 4. 把辅助脚本改成 `type="module"`

**现象：** 原本依赖全局对象的脚本突然访问不到 React、共享组件或宿主注入对象。

**根因：** module 语义和当前单 HTML + Babel 装配方式不匹配。

**解决方案：** 保持脚本标签与当前宿主运行模型一致，不擅自切换到另一套加载语义。

## 可复用经验

1. **单 HTML 原型的工程化重点是装配稳定，不是追求现代构建链完整性。**
2. **浏览器直转 JSX 场景里，跨文件共享要显式，不要依赖隐式作用域。**
3. **命名空间隔离比局部样式技巧更重要，因为它决定系统能否持续扩展。**
4. **固定依赖版本是原型可复现性的前提。**

## 适用场景

- 需要离线或单文件交付的 React 原型
- 浏览器沙箱中的交互 demo
- 无构建链的内嵌 HTML 工件系统
- 由 AI 持续修改、需要保持结构清晰的前端原型项目
