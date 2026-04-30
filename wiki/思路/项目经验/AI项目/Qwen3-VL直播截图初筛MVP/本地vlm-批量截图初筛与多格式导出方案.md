---
title: 本地VLM批量截图初筛与多格式导出方案
category: 项目经验
direction: AI项目
project: Qwen3-VL直播截图初筛MVP
tags:
  - 批量处理
  - 串行推理
  - FastAPI上传
  - CSV导出
  - 结果汇总
scenes:
  - 在原项目中，需要一次上传或扫描一批直播截图，批量给出初筛结论和复核清单
  - 适用于本地AI批处理、标注前置筛查、样例集统一验收的项目
  - 用产品语言描述：一次丢一批图进去，系统跑完给我总表、明细和可疑结果
pitfalls:
  - CPU推理并发导致吞吐不稳
  - 批量响应过大时不适合直接返回所有明细
  - 临时目录和上传文件不清理会污染后续批次
related:
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/qwen3-vl-直播截图初筛mvp实战
    note: 对方说明系统全景，本文细化批量入口、串行执行和导出交付
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/直播审核-最小json协议与7字段映射
    note: 对方定义单图审核标准结果，本文负责把结果聚合成批次统计和导出文件
capabilities:
  - CPU推理串行批处理
  - 多格式结果导出
  - 批量上传临时目录清理
created: 2026-04-17
complexity: ⭐⭐
---

## 业务背景

单张截图能跑通，只能证明模型链路没问题；**批量截图能稳定处理并导出结果，才能真正进入人工复核和标注交付阶段。**

这个项目的批量设计，服务的是很典型的业务场景：

- 一次拿到一个文件夹的截图
- 或者前端一次上传多张图
- 或者直接跑项目内置样例图
- 最后得到一份“这批图里哪些正常、哪些可疑、哪些异常”的汇总文件

项目文档一开始就把这件事说得很清楚：这个 MVP 的目标不是平台化任务调度，而是能拿着一批截图，**稳定跑出可展示、可解释、可导出的结果**。

所以代码里围绕批量链路做的设计，重点不是高吞吐，而是：

- 普通 PC 上也能跑
- API 不要被大响应拖死
- 输出文件适合人工查看和二次处理
- 每批处理完不要留下脏临时目录

## 业务规则与数据设计

### 1. 批量入口有 3 种

当前代码已经实现了 3 类批量入口：

| 入口 | 使用场景 | 对应接口 |
| ---- | ---- | ---- |
| 多文件上传 | 前端页面或接口直接上传一批截图 | `/api/batch/` |
| 本地目录扫描 | 服务器本地已有图片目录 | `/api/batch/directory` |
| 项目样例跑批 | 用 `成功案例/失败案例` 快速演示 | `/api/batch/samples` |

这 3 种入口对应的其实是 3 类业务现场：

- 人工临时丢一批图来测
- 服务器本地已有抽帧结果
- 做项目演示和回归测试

### 2. 批量接口的真实业务约束

`batch.py` 里把约束写得很直接：

| 约束 | 目的 |
| ---- | ---- |
| 最多 100 张 | 避免一次请求把普通 PC 顶死 |
| 单图最大 10MB | 避免图片过大导致上传和预处理成本过高 |
| 非图片直接跳过 | 不让整批任务因为一张错误文件中断 |
| 默认 `include_details=false` | 避免响应体过大 |
| 默认 `max_workers=1` | 避免 CPU 推理并发不稳 |

这里能看出项目的优先级非常明确：**宁可牺牲一点交互爽感，也要确保整批任务稳稳落地。**

### 3. 批量结果结构

#### 请求对象：`BatchRequest`

业务上需要的输入很少：

- `image_paths`
- `prompt_version`
- `export_json`
- `export_csv`
- `output_dir`

这里没有复杂的任务优先级、重试预算、任务暂停恢复之类字段，说明项目刻意维持了 MVP 的收敛边界。

#### 响应对象：`BatchResponse`

这个对象更像“交付结果单”：

| 字段 | 业务含义 |
| ---- | ---- |
| `request_id` | 这次批量请求的唯一标识 |
| `total_count` / `success_count` / `failed_count` | 这批处理是否完整 |
| `quality_distribution` | 这批图里正常/可疑/异常各多少 |
| `total_duration` / `avg_duration` | 这一批耗时如何 |
| `output_files` | 哪些结果文件已经落盘 |
| `results` | 可选的详细结果列表 |

这个结构非常适合前端和人工复核，因为它同时满足：

- 看整体概览
- 看输出文件
- 有需要时再看明细

### 4. 导出文件结构

服务层实际实现了 4 类结果文件：

| 文件 | 用途 |
| ---- | ---- |
| `batch_xxx.json` | 整批详细结果，适合程序消费 |
| `batch_xxx.csv` | 人工快速查看、Excel 打开 |
| `batch_xxx_summary.json` | 只看统计信息 |
| `analysis_report_xxx.md` | Markdown 形式的展示报告 |

其中 API 默认批量导出的是：

- 详细 JSON
- CSV
- 汇总 JSON

Markdown 报告能力已经实现，但默认不在批量接口里显式暴露，更多像是服务层的补充交付能力。

## 完整实现流程

```mermaid
flowchart TD
    A[批量上传 / 目录扫描 / 样例集] --> B[校验文件数量与单图大小]
    B --> C[上传模式写入临时目录]
    C --> D[BatchService.process_batch]
    D --> E[_validate_image_paths 过滤无效路径]
    E --> F{max_workers == 1?}
    F -->|是| G[_process_sequential 串行处理]
    F -->|否| H[_process_concurrent 并发处理]
    G --> I[复用单图 AnalysisService]
    H --> I
    I --> J[统计 success_count 和质量分布]
    J --> K[ExportService 导出 JSON/CSV/summary]
    K --> L[构造 BatchResponse]
    L --> M{include_details?}
    M -->|否| N[results 置空，减小响应体]
    M -->|是| O[返回完整明细]
    N --> P[清理临时目录]
    O --> P
```

### 1. 上传批量模式

`/api/batch/` 的主要步骤是：

1. 收到多文件上传请求
2. 校验是否为空、是否超过 100 张
3. 为本批创建临时目录
4. 循环保存每张图到临时目录
5. 跳过不是图片或超过 10MB 的文件
6. 调用 `BatchService.process_batch()`
7. 根据 `include_details` 决定是否裁剪响应
8. 最终删除整个临时目录

### 2. 目录扫描模式

`/api/batch/directory` 更像离线批处理入口：

- 校验目录存在且确实是目录
- 按是否递归决定用 `*` 还是 `**/*`
- 只收集图片扩展名
- 再复用统一的 `process_batch()` 逻辑

这意味着项目没有把“上传模式”和“离线目录模式”拆成两套实现，而是统一收敛到了一个批处理服务层。

### 3. 样例模式

`/api/batch/samples` 专门做演示和测试：

- `sample_type=success` 只跑成功案例目录
- `sample_type=failure` 只跑失败案例目录
- `sample_type=all` 两边都跑

这个设计很适合参赛项目，因为它能快速生成：

- 正常案例展示
- 失败案例展示
- 一整批对比结果

## 关键代码实现

### 1. API 层先做“便宜”的校验，再进入批处理

```python
if not files:
    raise HTTPException(status_code=400, detail="没有上传任何文件")

if len(files) > 100:
    raise HTTPException(status_code=400, detail=f"批量文件数量过多: {len(files)}，限制100张")

for i, file in enumerate(files):
    # 先过滤非图片和大文件，避免整批失败
    if not file.content_type or not file.content_type.startswith("image/"):
        continue
    if file.size and file.size > 10 * 1024 * 1024:
        continue
```

这段逻辑的业务价值在于：**允许整批任务部分成功，而不是因为一张坏图把整批打断。**

### 2. 服务层默认走串行，不跟 CPU 硬碰硬

```python
if max_workers == 1:
    results = self._process_sequential(valid_paths, prompt_version, batch_id)
else:
    results = self._process_concurrent(valid_paths, prompt_version, batch_id, max_workers)
```

虽然项目保留了并发实现，但默认行为非常保守。这个决定结合注释一起看，信息很明确：

- 不是不会写并发
- 是当前业务部署环境不值得默认并发

### 3. 批量结果会把失败图片保留为 `None`，再统一统计

```python
for i, image_path in enumerate(image_paths, 1):
    try:
        result = self.analysis_service.analyze_image(
            image_path=image_path,
            prompt_version=prompt_version,
            save_temp=False
        )
        results.append(result)
    except Exception as e:
        self.logger.error(f"❌ [{i}/{len(image_paths)}] 处理失败 {image_path.name}: {e}")
        results.append(None)
```

这样做的效果是：

- 某一张失败不影响剩余图片
- 最终统计时直接按 `None` 过滤
- 可以得到真实的成功数、失败数、质量分布

### 4. CSV 导出考虑了人工打开体验

```python
with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(csv_rows)
```

这里特意用了 `utf-8-sig`，目的很实际：**让结果文件在常见办公软件里直接打开不乱码。**

### 5. Markdown 报告只展示前 50 条，避免文件过长

```python
for i, result in enumerate(batch_result.results[:50], 1):
    report += f"| {i} | {image_name} | {result.scene_type} | {result.quality_level} | {result.review_suggestion} | {result.confidence:.2f} |\n"

if len(batch_result.results) > 50:
    report += "\n*注：仅显示前50个结果，完整结果请查看JSON文件*\n"
```

这说明项目在导出层也遵循同样的思路：

- 报告负责展示
- JSON 负责完整交付

## 遇到的问题与解决过程

### 1. CPU 推理一并发，批处理体验反而更差

**现象**：服务层明明实现了线程池版本，但 API 却一直把 `max_workers` 固定为 1。

**根因**：普通 PC 上跑 OpenVINO 本地视觉模型时，多线程不一定带来线性加速，反而可能出现：

- 内存占用上升
- 单张图耗时抖动更大
- 整批处理不稳定

**解决方案**：MVP 阶段把并发实现保留为扩展位，但默认只走串行。对当前业务来说，稳定跑完一批图，比理论吞吐更重要。

### 2. 批量响应体太大，不适合总是把明细直接塞回 API

**现象**：如果一批图很多，把所有 `results` 都塞进响应，会让接口很重。

**解决方案**：

- `include_details` 默认是 `False`
- 响应主要返回统计和导出文件路径
- 真正的详细结果落到 JSON/CSV 文件里

这是一种很典型的“API 返回摘要、文件返回明细”的交付思路。

### 3. 上传批次必须清理临时目录，否则后续批次会被污染

**现象**：批量上传模式会把文件先落到 `tempfile.mkdtemp()` 建出的临时目录里。如果不清理，很容易出现：

- 旧文件残留
- 磁盘被吃满
- 下次排查时分不清哪个批次的文件属于谁

**解决方案**：在 `finally` 里统一 `shutil.rmtree(temp_dir)`，确保无论成功失败都清理。

### 4. 导出文件要同时照顾程序和人工

**现象**：只导出 JSON 虽然机器方便，但人工很难快速扫；只导出 CSV 又会丢掉结构细节。

**解决方案**：并行导出：

- JSON 给程序和详细排查
- CSV 给人工快速过滤
- 汇总 JSON 给系统状态展示
- Markdown 报告给演示和文档截图

## 可复用经验

### 1. 本地 AI 批处理要优先设计“可交付”，不是只设计“可运行”

一批结果真正要服务的是：

- 人工复核
- 标注平台
- 演示汇报
- 问题排查

所以结果导出格式最好天然分层。

### 2. 对本地 CPU 模型，批处理默认串行往往比默认并发更靠谱

除非你已经做过充分压测，否则对普通 PC 上的本地视觉模型：

- 先串行
- 再观测
- 最后再做并发实验

### 3. 批量接口不要迷恋“全量返回”，把摘要和明细拆开更稳

一个很实用的模式就是当前项目的做法：

- API 回统计
- 文件回明细
- 页面看概览

这样前后端、人工、脚本三类消费方都能接受。

## 适用场景

这套方案适合：

- 本地 AI 截图审核
- 抽帧图片统一初筛
- 样例集批量验收
- 标注前置筛选
- 参赛项目或 PoC 的结果导出交付

如果你的业务已经进入多机分布式任务调度、队列消费、断点恢复、实时进度推送，那就需要更重的任务系统；但对“本地模型 + 一批图片 + 结果交付”这种场景，这套方案已经足够完整。
