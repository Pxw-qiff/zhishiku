---
title: Apifox 文档站 API 批量抓取（基于 .md 端点 + llms.txt）
category: 逆向
direction: 爬虫
tech: 通用爬虫
tags:
  - Apifox
  - llms.txt
  - 文档采集
  - OpenAPI
  - Python
scenes:
  - 需要把第三方 SaaS 提供的 API 文档完整搬运到本地做对接参考
  - 需要批量获取某分组下全部接口的 OpenAPI 规范用于代码生成
  - AI 编程时需要把外部 API 文档喂给模型做上下文
pitfalls:
  - 直接爬 HTML 渲染页拿不到完整内容（站点是 SSR/CSR 混合）
  - llms.txt 只列文档清单不含正文，需配合 .md 端点逐个拉
  - llms-full.txt 在 apifox 上不存在，会 404
  - 大型站点导航被前端虚拟列表截断，DOM 一次拿不全所有 slug
  - PowerShell 控制台默认 GBK 显示 UTF-8 文件会乱码（文件本身是对的）
related:
  - type: 同源模式
    doc: 逆向/爬虫/通用爬虫/playwright-SSR页面数据提取与API逆向
    note: 两者都属于"文档站/SSR 站点的数据提取"，本文走站点提供的 .md 官方导出端点（零逆向），对方走 Playwright 拦截 SSR 内嵌数据（需逆向）
capabilities:
  - Apifox 文档站 .md 端点批量导出
  - llms.txt 标准协议读取与解析
  - 文档站导航 slug 全量提取（DOM evaluate）
  - 多接口 OpenAPI 文档聚合为单 markdown
created: 2026-04-24
complexity: ⭐⭐
---

# Apifox 文档站 API 批量抓取

> 目标：把 Apifox 在线分享文档站（`*.apifox.cn` / `*.apifox.com`）下某个分组的**全部接口** + **说明文档**一次性搬运到本地 markdown，零逆向、保真度 100%。

## 适用范围

- 任何使用 Apifox **在线分享**功能发布的文档站，URL 形如：
  - `https://{tenant}.apifox.cn/doc-{id}` — 普通说明文档
  - `https://{tenant}.apifox.cn/api-{id}` — 接口文档（含 OpenAPI 规范）
- 已在公开页面（无需登录）即可查看的文档

## 核心原理

Apifox 为每篇文档/接口都暴露了三个等价端点：

| 端点 | 内容 | 用途 |
|------|------|------|
| `/{slug}` | HTML 渲染页（人类阅读） | 浏览器查看 |
| `/{slug}.md` | **原始 Markdown / OpenAPI YAML** | 🌟 批量抓取 |
| `/llms.txt` | 全站文档清单（按导航分组） | 发现所有 slug |

`{slug}` 形如 `doc-5818889` 或 `api-216574019`。
接口类页面 `.md` 输出是完整的 **OpenAPI 3.0 YAML**（含 path、parameters、requestBody schema、responses schema、x-apifox-* 扩展），可直接喂给代码生成器。

## 抓取流程（4 步）

### 1. 用 llms.txt 探查全站清单

```text
https://{tenant}.apifox.cn/llms.txt
```

返回内容形如：

```text
- {分组路径} [{标题}](https://{tenant}.apifox.cn/{slug}.md):
- 快手可灵(官方格式) [简介](https://gpt-best.apifox.cn/doc-5818889.md):
- 快手可灵(官方格式) [对接教程](https://gpt-best.apifox.cn/doc-5540151.md):
...
```

> ⚠️ 不要尝试 `llms-full.txt`，apifox 没实现，会 404。

### 2. 局部抓取时用浏览器 DOM 取 slug

`llms.txt` 仅含「文档」类（`doc-*`），**不包含接口类**（`api-*`）。
所以**接口列表必须从导航 DOM 提取**：

```javascript
// Playwright / DevTools 控制台执行
() => Array.from(document.querySelectorAll('a'))
  .map(a => ({ h: a.getAttribute('href'), t: a.textContent.trim() }))
  .filter(x => x.h && (x.h.includes('api-') || x.h.includes('doc-')))
```

> ⚠️ 大型站点左侧导航是虚拟滚动列表，初次渲染只展开当前分组。
> 抓取前要先点开目标分组节点（snapshot/click 触发懒加载），否则会丢条目。
> 如果一次返回被工具截断，可分批 evaluate（按分组节点过滤）。

### 3. 用 Python 批量拉 .md

零依赖，标准库即可：

```python
import urllib.request, os, time

BASE = "https://{tenant}.apifox.cn"
ITEMS = [
    ("doc-5818889", "01-简介"),
    ("api-216574019", "06-文生视频"),
    # ... 从步骤 2 收集的列表
]

def fetch(slug: str) -> str:
    req = urllib.request.Request(f"{BASE}/{slug}.md",
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")

for slug, title in ITEMS:
    md = fetch(slug)
    with open(f"parts/{title}.md", "w", encoding="utf-8") as f:
        f.write(md)
    time.sleep(0.3)  # 防限流
```

### 4. 聚合为单文档（可选）

按导航顺序拼接 + 自动生成目录，方便整体喂给 LLM 做对接：

```python
combined = ["# 完整 API 文档\n", "## 目录\n"]
for slug, title in ITEMS:
    combined.append(f"- [{title}](#{title.replace(' ', '-')})")
for slug, title in ITEMS:
    combined.append(f"\n## {title}\n> 源: {BASE}/{slug}\n\n{fetch(slug)}\n---\n")
open("完整文档.md", "w", encoding="utf-8").write("\n".join(combined))
```

## 实战参考

- 项目 `new-api` 抓取「快手可灵 (官方格式)」全部 52 个接口（3 篇文档 + 49 个 API），
  输出位置：`d:\project\new-api\docs\kling_official\`
- 抓取脚本：`fetch.py`，约 100 行，单次执行 ~30s 完成全部。

## 常见踩坑

| 现象 | 原因 | 解决 |
|------|------|------|
| `llms-full.txt` 404 | apifox 未实现完整版 | 改用 `llms.txt` + 单文件 `.md` 拼装 |
| DOM 提取条目数偏少 | 左侧导航虚拟滚动未展开目标分组 | 先点开分组节点再 `evaluate` |
| `findstr` / `Get-Content` 显示乱码 | PowerShell 控制台默认 GBK | 文件实际是 UTF-8，用 `python -c "open(..., encoding='utf-8')"` 校验 |
| 文档分组边界判断不准 | 同一站点会有多分组连续在导航 | 以「下一个一级分组的首个 slug」为终点 |
| 高频请求被限流 | apifox 边缘节点限流 | 加 `time.sleep(0.3)` 即可，无需代理 |

## 与 Playwright 抓 SSR 的对比

| 维度 | 本方法（.md 端点） | Playwright SSR 拦截 |
|------|-------------------|---------------------|
| 是否需要浏览器 | ❌ 仅 HTTP | ✅ 需要 Chromium |
| 是否需要逆向 | ❌ 用站点官方端点 | ✅ 反推 API 来源 |
| 数据保真度 | 🟢 原始 OpenAPI YAML | 🟡 取决于 SSR 内嵌数据 |
| 适用站点 | 仅 Apifox 文档站 | 任意 SSR 站点 |
| 速度 | 🟢 单接口 < 200ms | 🔴 单页加载 1~3s |

> 优先级：**能用 `.md` 端点就别上 Playwright**。仅当目标站点不提供导出端点时才走 SSR 拦截方案。

## 通用化思路

`{slug}.md` + `llms.txt` 是 Apifox 实现的「文档站 LLM 友好导出」约定，
其他文档平台（GitBook、Mintlify、Docusaurus 等）也在跟进类似约定（搜索 `llms.txt` 标准）。
遇到新文档站时优先尝试：

1. `https://站点/llms.txt`
2. `https://站点/任意页URL.md`
3. `https://站点/任意页URL/raw.md`

三个端点之一命中即可走本文同款流程。
