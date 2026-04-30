---
title: reCAPTCHA-V2图片验证码破解与真人行为模拟
category: 项目经验
direction: 全栈项目
project: PDF-10TB
tags:
  - Python
  - Playwright
  - 爬虫与反爬
  - 逆向工程
scenes:
  - 采集需要强制登录的海外学术网站获取带有严格人机验证机制的安全资源时。
  - 需要突破高防护等级反扒机制(Cloudflare/reCAPTCHA)的自动化脚本/服务。
  - 面对要求极强图文点选验证的系统，希望利用 AI 和图像服务进行全自动化鼠标拟合点击避免人工过验。
pitfalls:
  - 陷入 Split_33 小图块响应 JSON 中 "objects" 与 "hasObject" 的格式陷阱
  - 请求验证码被识别查杀为机械坐标直点产生无效图块
  - 验证超时失效导致挑战面板消失或验证码未抛出异常直接挂起
created: 2026-04-11
complexity: ⭐⭐⭐
related:
  - type: 互补方案
    doc: 项目经验/全栈项目/java-playwright的cookies获取与实例池化方案
    note: 本文侧重reCAPTCHA验证码破解，对方侧重Playwright实例池化与Cookies管理
capabilities:
  - Playwright浏览器自动化与反检测
---
## 业务背景
在下载 PDF 文件或账号登录中遇到了非常严格的 reCAPTCHA V2 限制机制。如果采用简单暴力的直接请求接口或者快速鼠标定位，Google 服务会敏锐捕捉到并一直弹出复杂的“九宫格”、“十六宫格”以及“碎块更新重补 (split_33)”来拖延死循环，直到导致下载任务触发超时。需要研发一套兼容多种格式识别、支持与打码平台通过 API 通信，还能让鼠标如同人类操作的规避解题系统。

## 业务规则与数据设计
- `3x3` 格式：一次九张图，获取到后找出匹配的图序号并一次点击全部目标提交。
- `4x4` 格式：十六宫格连环阵，往往点完“下一步”还需要来一轮新的。需维护一个验证子循环，不断等待新的拼块挑战出现，通过识别按钮中“下一个”还是“验证”决定是否该跳出。
- `Split_33` 格式：九宫格变体，一点对的图块就单独发一次获取替换图块请求，直到该宫格内图不再含有需要的内容。这是最隐蔽复杂的格式。

## 完整实现流程
使用 Python + Playwright 作为核心主战场：
1. **状态轮询：复选框初探**：探测页面 iframe 中的 `recaptcha-checkbox` 状态，判断是否有 `recaptcha-checkbox-expired` 或已被触发重试。如果异常，则重新触发真人点击唤醒挑战面板。
2. **检测阵列格式**：调用检测工具，判断当前展示在面前的是 33, 44 还是 split33，以制定相对应的策略结构循环。
3. **极品真人化拟人**：引入定制模式（如 standard/careful），内部根据三阶贝塞尔曲线（Cubic Bezier）规划控制点，再给其加微小抖动，确保 `await page.mouse.move(x,y,steps=N)` 执行时是一个随机平滑且具备长短变速停留的不规则人性化轨迹。
4. **Split_33 对抗处理**：由于 Split_33 是点击任意一个图块后单独替换生成，在请求时，要注入网络监控（`page.on("request")`），监听到含有 `recaptcha/api2/payload` 标记的新图块请求就利用拦截获取其新下发的图像 base64，并针对新图块向 API (如 nocaptcha) 提交含 metadata 元数据（pageUrl, type="split_33"）的检验，循环点破它所有的返回 hasObject 为 true 的碎片。

## 关键代码实现
```python
# 真人行为鼠标贝塞尔控制与点击实现
async def click_element_naturally(self, element_handle):
    # 构建坐标点测算...
    bbox = await element_handle.bounding_box()
    target_x = bbox['x'] + bbox['width'] * random.uniform(0.2, 0.8) # 随性且不精准投在偏中点
    target_y = bbox['y'] + bbox['height'] * random.uniform(0.2, 0.8)
    
    # 获取目前鼠标点，生成贝塞尔曲线途径控制组
    curve_points = self._generate_bezier_curve(
        [current_x, current_y],
        [cp1_x, cp1_y],
        [cp2_x, cp2_y],
        [target_x, target_y],
        steps=int(distance / self.speed_factor)
    )

    # 遍历途径点，结合 asyncio.sleep 实现停顿模拟人类找位迟滞
    for point in curve_points:
        await self.page.mouse.move(point[0], point[1])
        await asyncio.sleep(random.uniform(0.001, 0.003))

    # 长短击键模拟时间差（按下延迟与松开发酵）
    await self.page.mouse.down()
    await asyncio.sleep(random.uniform(self.click_delay_min, self.click_delay_max))
    await self.page.mouse.up()
```

```python
# API 检测与返回处理：以 Split_33 陷阱注意为例
async def _parse_solution(self, response_data, question_type):
    # 坑点：部分打码平台在 Split_33 中依然返回的是 objects (例如 [3,6,8]) 数组，而不是文档中的布尔排列
    solution = response_data.get("solution", {})
    if question_type == "split_33" and "hasObject" not in solution:
        if "objects" in solution:
            # 开发人员需警惕，文档可能不准确，发现此处需要做容错重置映射！
            objects = solution["objects"]
            has_obj = [False] * 9
            for idx in objects:
                if idx < 9: has_obj[idx] = True
            return has_obj
    return solution.get("hasObject", [])
```

## 遇到的问题与解决过程
1. **API格式未对齐与挂死问题**：跑测试时直接引发报错卡住。仔细捕获 API 日志后发现，按照传统规范 split_33 应返回包含由 boolean 元素组成的 `hasObject` 的 JSON 节点。但某打码 API 平台文档和实操错位，依旧返回 `objects: [x,y,z]` 集合。通过实现一层动态容错映射转换机制才彻底解脱了报解析 `NoneType` 异常。
2. **验证图块获取不到导致流程瘫痪**：在使用原生 Playwright 试图拦截动态产生的子切片图层时由于未正确挂接到 Python 事件监控引发“`asyncio is not defined`”在闭包块无法抓取网络资源，将监听函数转移并在顶部补充显性 `import asyncio` 绑定修复网络 payload 获取。

## 可复用经验
- 面对复杂的高级防机器检测挑战，一定要使用**基于事件抓包回调（拦截监控 payload 传唤）加 JS 底层 Evaluate 取 Base64**的方式提取动态展示素材。靠元素截图往往不可靠不仅极耗时并且切图坐标受 UI 位移拉伸影响。
- 不管使用什么高级自动化库，一旦检测到鼠标轨迹过于顺滑或者匀速，再正确的答案都会导致 reCAPTCHA 立刻刷新图表让你深陷死局。请牢记基于`贝塞尔参数`散列算法拟合鼠标和 `sleep()` 松缓时间差这两大法宝。

## 适用场景
跨境电商防风控数据批量自动化提取、强安全校验场景的辅助工具研发、黑灰产安全防御对抗知识补充。
