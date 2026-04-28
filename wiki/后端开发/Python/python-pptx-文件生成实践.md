# python-pptx文件生成与SVG渲染实践

**摘要**：> 来源项目：PPT-AI-Bot — AI生成结构化数据后，通过python-pptx转换为PPTX文件，支持SVG页面截图嵌入
**标签**：#python-pptx #PPT生成 #Playwright #SVG渲染
**创建日期**：2026-04-09

---

# python-pptx文件生成与SVG渲染实践

> 来源项目：PPT-AI-Bot — AI生成结构化数据后，通过python-pptx转换为PPTX文件，支持SVG页面截图嵌入

---

## 一、整体流程

```
AI生成结构化页面数据(JSON) → PptxGeneratorService → python-pptx渲染 → 字节流返回
```

### 1.1 基础模板初始化

```python
from pptx import Presentation
from pptx.util import Inches

prs = Presentation()
prs.slide_width = Inches(13.333)   # 16:9 宽屏
prs.slide_height = Inches(7.5)
```

### 1.2 页面数据结构

每页由 `elements` 数组描述，每个元素有 `type` 字段标识类型：

```json
{
  "pageType": "content_text",
  "elements": [
    {"type": "title", "content": "标题文本", "x": 0.5, "y": 0.3, "w": 12, "h": 1},
    {"type": "text_block", "content": "正文内容", "x": 0.5, "y": 1.5, "w": 12, "h": 5},
    {"type": "chart", "chartType": "bar", "data": {...}},
    {"type": "image", "url": "https://...", "x": 8, "y": 2, "w": 4, "h": 3},
    {"type": "table", "headers": [...], "rows": [...]}
  ]
}
```

---

## 二、元素渲染映射

```python
for elem in page.get("elements", []):
    elem_type = elem.get("type")
    if elem_type == "title":
        self._add_title(slide, elem, template)
    elif elem_type == "text_block":
        self._add_text(slide, elem, template)
    elif elem_type == "chart":
        self._add_chart(slide, elem)
    elif elem_type == "image":
        self._add_image(slide, elem)
    elif elem_type == "table":
        self._add_table(slide, elem)
```

**设计原则：** 每种元素类型对应独立的渲染方法，职责单一，便于扩展新类型。

---

## 三、SVG页面渲染（Playwright方案）

当AI生成的页面包含 `svgContent` 字段时，使用Playwright将SVG渲染为图片嵌入PPTX：

### 3.1 浏览器复用

```python
def _init_playwright(self):
    """所有SVG页面共享同一个浏览器实例"""
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    return page, (pw, browser)

def _close_playwright(self, pw_context):
    if pw_context:
        pw, browser = pw_context
        browser.close()
        pw.stop()
```

**关键优化：** 预判是否有SVG页面，有才启动浏览器，所有SVG页面共享同一实例，最后统一关闭。避免每页启动一次浏览器。

### 3.2 SVG截图嵌入

```python
def _add_svg_page(self, slide, svg_content, template, browser_page):
    # 1. 构造HTML，嵌入SVG
    # 2. browser_page.set_content(html)
    # 3. browser_page.screenshot() → 获取PNG字节
    # 4. 将PNG作为全屏图片添加到slide
```

---

## 四、文件输出

```python
buf = io.BytesIO()
prs.save(buf)
buf.seek(0)
return buf.read()  # 返回字节流，可直接作为HTTP响应或存储到文件
```

---

## 五、实践经验

1. **空白布局**：使用 `prs.slide_layouts[6]`（空白布局），完全自定义元素位置，不受预设模板限制
2. **16:9比例**：`Inches(13.333) x Inches(7.5)` 是标准16:9宽屏尺寸
3. **SVG渲染降级**：Playwright不可用时应有降级方案（如跳过SVG或使用静态占位图）
4. **数据防御**：页面数据可能是 `list` 嵌套 `dict`，需要做类型检查容错
5. **图片压缩**：发送给AI分析的模板图片需先压缩（最长边768px、目标72KB），避免Token浪费
6. **try-finally**：Playwright浏览器必须在finally中关闭，防止异常时资源泄露

## 相关页面

