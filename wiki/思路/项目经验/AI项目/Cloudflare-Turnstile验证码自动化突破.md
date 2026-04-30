---
title: Cloudflare Turnstile验证码自动化突破
category: 项目经验
direction: AI项目
project: Multi-Platform-Register
tags:
  - Turnstile
  - 验证码自动化
  - iframe操作
  - Cloudflare
  - 反检测
scenes:
  - 自动化注册遇到Cloudflare Turnstile人机验证
  - 需要跨iframe操作验证码复选框
  - 需要检测验证码是否通过并重试
pitfalls:
  - Turnstile iframe选择器因版本更新失效
  - iframe跨域限制导致无法直接操作内部元素
  - 验证通过但token未写入hidden input导致提交失败
  - 点击位置偏移导致验证框未被触发
related:
  - "[[浏览器自动化-反检测实战]]"
  - "[[多平台注册系统-架构设计]]"
created: 2026-04-13
complexity: ⭐⭐⭐
capabilities:
  - Cloudflare Turnstile自动化突破
  - 跨iframe元素操作
  - 验证码完成状态检测
---

# Cloudflare Turnstile 验证码自动化突破

## 背景与问题

Grok（x.ai）和 Windsurf 的注册页面均部署了 **Cloudflare Turnstile** 人机验证。Turnstile 是 Cloudflare 推出的替代 reCAPTCHA 的验证方案，核心特点：

- 验证组件嵌入在**跨域 iframe**中（`challenges.cloudflare.com`），主页面无法直接操作内部DOM
- 验证完成后将 token 写入主页面的 `<input name="cf-turnstile-response">` 隐藏字段
- 验证过程可能是无感知的（静默通过）或需要点击复选框
- 使用 Camoufox 反检测浏览器时，Turnstile 的静默通过率约 60-70%，仍有 30-40% 需要主动点击

**核心难点**：需要在不触发检测的前提下，定位并操作嵌入在跨域 iframe 中的验证元素，并可靠地检测验证是否完成。

## 技术方案

### 整体流程

```
查找Turnstile容器/iframe（4种方法逐级尝试）
    ↓
计算点击坐标（容器左侧30px处 = 复选框位置）
    ↓
模拟人类鼠标移动到目标位置并点击
    ↓
等待验证完成（3种检测方法）
    ↓
未完成则重试（最多3-5次）
    ↓
验证通过 → 继续注册流程
```

### 点击验证框：4种方法逐级降级

两个平台的实现略有差异，但核心策略一致——**4种检测方法从高可靠到低可靠逐级尝试**：

#### Grok 平台实现

```python
async def click_turnstile_button_in_iframe(self) -> bool:
    """点击 Turnstile 验证框 - 增强版（4种检测方法）"""
    await self.page.bring_to_front()
    await HumanBehavior.human_sleep(2, 2)
    
    # 方法1: 查找 Turnstile 容器并点击
    turnstile_selectors = [
        'div[style*="height: 64px"]',                    # 按固定高度匹配容器
        '.cf-turnstile',                                   # 标准class
        '[data-sitekey]',                                  # 含sitekey属性的元素
        'div:has(input[name="cf-turnstile-response"])'    # 含hidden input的父级
    ]
    
    for selector in turnstile_selectors:
        try:
            container = await self.page.wait_for_selector(selector, timeout=6000)
            if container:
                box = await container.bounding_box()
                if box:
                    # 关键：点击容器左侧30px处（复选框位置）
                    click_x = box['x'] + 30
                    click_y = box['y'] + box['height'] / 2
                    await HumanBehavior.move_mouse(self.page, click_x, click_y, steps=20)
                    await HumanBehavior.human_sleep(0.3, 0.3)
                    await self.page.mouse.click(click_x, click_y)
                    await HumanBehavior.human_sleep(3, 3)
                    return True
        except Exception:
            continue
    
    # 方法2: 直接查找并点击 Turnstile iframe
    try:
        iframe = await self.page.wait_for_selector(
            'iframe[src*="challenges.cloudflare.com"], '
            'iframe[title*="Turnstile"], '
            'iframe[title*="challenge"]',
            timeout=6000
        )
        if iframe:
            box = await iframe.bounding_box()
            if box:
                click_x = box['x'] + 30
                click_y = box['y'] + box['height'] / 2
                await HumanBehavior.move_mouse(self.page, click_x, click_y, steps=20)
                await self.page.mouse.click(click_x, click_y)
                await HumanBehavior.human_sleep(3, 3)
                return True
    except Exception:
        pass
    
    # 方法3: 使用 frame_locator 操作 iframe 内部元素
    try:
        turnstile_frame = self.page.frame_locator(
            'iframe[src*="challenges.cloudflare.com"]'
        )
        button_selectors = [
            'input[type="checkbox"]',
            '.ctp-checkbox-label',
            'label',
            'div[role="checkbox"]'
        ]
        for selector in button_selectors:
            button = turnstile_frame.locator(selector)
            if await button.count() > 0:
                await button.click()
                await HumanBehavior.human_sleep(3, 3)
                return True
    except Exception:
        pass
    
    # 方法4: 遍历所有 frames 查找 Cloudflare frame
    frames = self.page.frames
    for frame in frames:
        if 'challenges.cloudflare.com' in frame.url or 'turnstile' in frame.url.lower():
            try:
                checkbox = await frame.query_selector(
                    'input[type="checkbox"], .ctp-checkbox-label, label'
                )
                if checkbox:
                    await checkbox.click()
                    await HumanBehavior.human_sleep(3, 3)
                    return True
            except Exception:
                pass
    
    return False
```

#### Windsurf 平台差异

Windsurf 的方法1不同——通过 JS 评估定位 `cf-turnstile-response` 隐藏输入框，向上遍历DOM找到可见的容器：

```python
async def click_turnstile_checkbox(self) -> bool:
    # 方法1（Windsurf特有）: 从hidden input向上找可见容器
    turnstile_rect = await self.page.evaluate('''
        () => {
            const hiddenInput = document.querySelector('input[name="cf-turnstile-response"]');
            if (hiddenInput) {
                let parent = hiddenInput.parentElement;
                while (parent && parent.tagName !== 'BODY') {
                    const rect = parent.getBoundingClientRect();
                    if (rect.width > 50 && rect.height > 50) {
                        return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
                    }
                    parent = parent.parentElement;
                }
            }
            return null;
        }
    ''')
    
    if turnstile_rect:
        click_x = turnstile_rect['x'] + 30
        click_y = turnstile_rect['y'] + turnstile_rect['height'] / 2
        await HumanBehavior.move_mouse(self.page, click_x, click_y, steps=20)
        await self.page.mouse.click(click_x, click_y)
        return True
    
    # 方法2-4 与 Grok 相同...
```

**为什么 Windsurf 需要这种方式**：Windsurf 注册页的 Turnstile 容器没有 `.cf-turnstile` class，也没有 `data-sitekey` 属性，CSS选择器无法直接定位。但 `input[name="cf-turnstile-response"]` 一定存在，从它向上找父级容器是最可靠的。

### 点击坐标的关键细节

```python
click_x = box['x'] + 30          # 距离容器左边缘30px = 复选框中心
click_y = box['y'] + box['height'] / 2  # 垂直居中
```

**为什么是左侧 30px**：Turnstile 验证框的布局是 `[□ 复选框] [验证文字]`，复选框位于容器最左侧，宽度约 20-24px。点击 `x+30` 能精确命中复选框区域。如果点击容器中心（`width/2`），会点到文字区域，部分版本的 Turnstile 不会触发验证。

### 验证完成状态检测：3种方法

```python
async def check_turnstile_completed(self) -> bool:
    result = await self.page.evaluate('''
        () => {
            // 方法1: 检查 hidden input 是否已写入 token
            const turnstileResponse = document.querySelector(
                'input[name="cf-turnstile-response"]'
            );
            if (turnstileResponse && turnstileResponse.value 
                && turnstileResponse.value.length > 10) {
                return { completed: true, method: 'input_value' };
            }
            
            // 方法2: 检查成功状态指示器
            const successIndicators = document.querySelectorAll(
                '.cf-turnstile [data-success="true"], '
                '.cf-turnstile.success, '
                '[data-turnstile-callback-success]'
            );
            if (successIndicators.length > 0) {
                return { completed: true, method: 'success_indicator' };
            }
            
            // 方法3: 检查 iframe 的 data-status 属性
            const iframes = document.querySelectorAll(
                'iframe[src*="challenges.cloudflare.com"]'
            );
            for (const iframe of iframes) {
                try {
                    if (iframe.getAttribute('data-status') === 'solved') {
                        return { completed: true, method: 'iframe_status' };
                    }
                } catch (e) {}
            }
            
            return { completed: false, method: 'none' };
        }
    ''')
    return result.get('completed', False)
```

**3种检测方法的可靠性排序**：
1. **input_value**（最可靠）：token 写入 hidden input 是提交表单的必要条件，检测到即确认通过
2. **success_indicator**：CSS class/属性标记，部分 Turnstile 版本不设置
3. **iframe_status**：iframe 的 `data-status="solved"` 属性，需要 Cloudflare 主动设置

### 点击+验证+重试 编排

```python
async def click_and_verify_turnstile(self, max_attempts=5, verify_timeout=10) -> bool:
    """点击验证框并确认验证是否完成"""
    for attempt in range(1, max_attempts + 1):
        # 1. 尝试点击
        clicked = await self.click_turnstile_checkbox()
        if not clicked:
            await asyncio.sleep(2)
            continue
        
        # 2. 等待验证完成（每秒检测一次）
        for wait_sec in range(verify_timeout):
            await asyncio.sleep(1)
            if await self.check_turnstile_completed():
                return True
        
        # 3. 本次未完成，下一轮重试
    
    return False
```

**参数差异**：
- Grok：`max_attempts=5, verify_timeout=5`（验证较快，5秒内通常完成）
- Windsurf：`max_attempts=5, verify_timeout=10`（验证较慢，需要更长等待）

### Grok 特有：提交后重试机制

Grok 注册在点击 Complete 按钮后，如果页面 18 秒内未跳转，会重新触发 Turnstile 验证并再次提交：

```python
# 第一次等待跳转（18秒）
for i in range(6):
    await asyncio.sleep(3)
    current_url = self.page.url
    if current_url != initial_url or 'accept-tos' in current_url:
        registration_success = True
        break

# 未跳转 → 重新验证 + 再次提交
if not registration_success:
    retry_clicked = await self.click_turnstile_button_in_iframe()
    await asyncio.sleep(3)
    await self.click_complete_signup()
    
    # 第二次等待跳转（18秒）
    for i in range(6):
        await asyncio.sleep(3)
        if self.page.url != initial_url:
            registration_success = True
            break
```

**为什么需要这个机制**：Turnstile token 有时效限制（约30秒），如果填写表单耗时过长，第一次验证的 token 可能已过期。重新点击验证框会获取新 token，再次提交即可成功。

### Windsurf 特有：验证后需要点击 Continue

Windsurf 的 Turnstile 验证通过后不会自动发送验证码，需要额外点击 Continue 按钮：

```python
async def click_continue_after_turnstile(self) -> None:
    # 基于 CSS class 的选择器（Windsurf 特有的 bg-sk-aqua 按钮）
    continue_selectors = [
        'button.bg-sk-aqua',
        'button[class*="bg-sk-aqua"]',
        'button[class*="sk-aqua"]',
    ]
    
    for selector in continue_selectors:
        try:
            btn = await self.page.wait_for_selector(selector, timeout=8000)
            if btn:
                await HumanBehavior.human_click(self.page, btn)
                return
        except Exception:
            continue
    
    # 兜底：通过 JS 查找可见的非disabled按钮并点击坐标
    btn = await self.page.evaluate('''
        () => {
            const buttons = document.querySelectorAll('button:not([disabled])');
            for (const btn of buttons) {
                const style = window.getComputedStyle(btn);
                const rect = btn.getBoundingClientRect();
                if (style.display !== 'none' && style.visibility !== 'hidden' 
                    && rect.width > 50 && rect.height > 20) {
                    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
                }
            }
            return null;
        }
    ''')
    if btn:
        await self.page.mouse.click(btn['x'], btn['y'])
```

## 关键踩坑与解决方案

### 1. 点击位置偏移导致验证不触发

**问题**：使用 `element.click()` 或点击容器中心位置，Turnstile 不响应。

**原因**：Turnstile 的复选框在容器左侧约 30px 处，点击中心位置命中的是文字区域。

**解决**：计算容器 bounding box 后，固定点击 `x + 30, y + height/2`。

### 2. iframe 跨域无法直接操作内部DOM

**问题**：`iframe.contentDocument` 因跨域安全策略返回 `null`，无法直接查询iframe内的checkbox。

**解决**：
- 优先使用 `bounding_box()` 获取 iframe 在主页面中的坐标，在主页面层面点击
- 其次使用 Playwright 的 `frame_locator()` API，它内部处理了跨域通信
- 最后遍历 `page.frames` 找到 Cloudflare 的 frame，用 frame 对象的 `query_selector` 操作

### 3. 验证 token 超时导致提交失败

**问题**：Turnstile 验证通过后填写其他表单项耗时过长，提交时 token 已过期。

**解决**：Grok 实现了**提交后检测跳转 → 超时重新验证 → 再次提交**的二阶段重试机制。

### 4. Turnstile 静默通过时点击反而干扰

**问题**：Camoufox 的反检测能力有时让 Turnstile 自动静默通过，此时主动点击反而可能触发更严格的验证。

**解决**：在点击前先调用 `check_turnstile_completed()` 检查是否已自动通过。如果已通过则跳过点击。实际代码中通过 `click_and_verify_turnstile` 的循环在第一次检测时就会发现已完成并直接返回。

## 两平台 Turnstile 对比

| 维度 | Grok (x.ai) | Windsurf |
|------|-------------|----------|
| 容器定位 | CSS选择器直接匹配（`.cf-turnstile`等） | JS从hidden input向上遍历DOM |
| 验证等待 | 5秒 | 10秒 |
| 提交重试 | 有（18秒未跳转重新验证+再次提交） | 无（验证码提交后自动完成） |
| 验证后操作 | 直接提交表单 | 需要额外点击 Continue 按钮 |
| 成功判定 | 页面URL跳转到 `accept-tos` | 页面URL变化或检测到成功文本 |

## 可复用经验

### 4层降级点击策略

处理任何嵌入式验证框都可以复用这套策略：
1. **CSS选择器定位容器** → 计算坐标点击
2. **iframe选择器定位** → 从iframe bounding box计算坐标
3. **frame_locator跨域操作** → 直接操作iframe内部元素
4. **遍历所有frames** → 按URL特征找到目标frame

### token写入检测

对任何基于 hidden input 传递验证结果的方案（reCAPTCHA、hCaptcha等），都可以用检测 `input[name="xxx-response"]` 的 value 长度来判断验证是否完成。

## 适用场景

- **Cloudflare Turnstile 自动化**：任何使用 Turnstile 的网站注册/登录
- **跨域 iframe 操作**：需要与嵌入式第三方组件交互的场景
- **验证码重试机制**：验证可能失败或超时的自动化流程
- **多平台验证适配**：同一种验证方案在不同网站上表现不同的适配
