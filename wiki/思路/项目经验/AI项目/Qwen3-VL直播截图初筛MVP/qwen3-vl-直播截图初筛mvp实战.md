---
title: Qwen3-VL本地CPU直播截图初筛MVP实战
category: 项目经验
direction: AI项目
project: Qwen3-VL直播截图初筛MVP
tags:
  - Qwen3-VL
  - OpenVINO
  - FastAPI
  - 本地推理
  - 直播截图审核
  - 提示词驱动
scenes:
  - 在大数据标注初筛项目中，用本地 Qwen3-VL 先过滤直播截图里的无效画面，减少人工逐张复核
  - 适用于需要离线图片审核、AI PC 多模态识别、标注前置清洗的 AI 项目
  - 用产品语言描述：先让本地 AI 把一批截图筛一遍，只把可疑和值得看的结果交给人工
pitfalls:
  - CPU推理并发不稳
  - 模型目录缺失导致服务可用性降级
  - 模型输出口径与前端7字段口径不一致
related:
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/直播审核-最小json协议与7字段映射
    note: 本文给出完整业务链路，对方拆开讲最小协议、字段映射与降级解析
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/本地vlm-批量截图初筛与多格式导出方案
    note: 本文说明整体业务闭环，对方细化批量上传、串行处理和结果导出
  - type: 上下游
    doc: 项目经验/AI项目/Qwen3-VL直播截图初筛MVP/本地vlm-健康检查与启动自检闭环
    note: 本文还原业务全景，对方补充启动预检查、健康探针和 Prompt 可观测性设计
capabilities:
  - 本地CPU多模态截图审核
  - Prompt文件版本切换
  - FastAPI最小演示闭环
created: 2026-04-17
complexity: ⭐⭐⭐
---

## 业务背景

这个项目不是做“泛化图像识别 demo”，而是为一个非常具体的业务目标服务：在大数据标注前，先用本地视觉模型把直播截图中过滤价值很低的画面筛掉。

项目文档里给出的背景很明确：视频抽帧后会产生海量截图，人工逐张看成本太高，其中大量是空镜头、无人画面、无效展示、模糊截图。当前 MVP 的目标不是把整条视频处理链都做完，而是先把下面这条最小闭环跑通：

- 输入一张或多张直播截图
- 调用本地视觉模型做理解判断
- 输出结构化结果
- 保存结果，方便人工复核和文章展示

代码也严格体现了这种收敛：

- 不做自动录屏抽帧
- 不做 WebSocket 实时任务编排
- 不做复杂账号体系
- 只做**单图 + 批量 + 目录扫描 + 样例测试 + 导出结果**

这里真正落地的业务对象，已经不是泛泛的“直播画面质量检测”，而是更窄的直播截图初筛规则：

- 主屏必须是单人真人
- 主屏占比要足够大
- 角落小窗要能看出观众连线痕迹
- 内容要偏聊天、答疑、知识讲解
- 跳舞、唱歌、游戏、商品推销、PPT主屏等都要判成不合格或异常

同时它还有一组很现实的部署约束：

- 运行环境是 **CPU**，不是 GPU
- 模型必须放在项目根目录下的 `Qwen3-VL-4B-Instruct-int4-ov`
- 推理参数固定，不能随意改成高成本模式
- 批处理不能激进并发，否则普通 PC 很容易把吞吐打崩

## 业务规则与数据设计

### 1. 业务规则不是“识别内容”，而是“判断是否值得保留”

提示词文件 `live_review_v1.txt` 和 `live_review_v2.txt` 把业务规则写得非常明确，核心不是描述画面，而是判断这张图是否符合连麦聊天直播标准。

业务规则可以还原成 4 个判断面：

| 规则 | 合格条件 | 典型不合格场景 |
| ---- | ---- | ---- |
| 主屏主体 | 主屏有 1 个真人且占比 > 50% | 主屏是 PPT、课件、商品、游戏画面 |
| 连线布局 | 主屏 + 角落小窗，小窗有昵称/头像/ID | 左右分屏、上下分屏、没有小窗、小窗无用户标识 |
| 内容类型 | 聊天、知识讲解、答疑互动 | 跳舞、唱歌、游戏、带货推销 |
| 真人约束 | 遮挡、低头、模糊也可以，只要能确认是真人 | AI 虚拟人、明显无真人、广告遮挡过多 |

### 2. 模型返回和页面展示不是一个口径

前端和 API 最终展示的是 7 字段：

- `scene_type`
- `quality_level`
- `risk_tags`
- `reason`
- `review_suggestion`
- `raw_summary`
- `confidence`

但模型真正被要求稳定输出的只有：

```json
{"is_ok": true, "retry_type": 0, "reason": "主屏单人+小窗观众"}
```

这是一个很关键的业务设计：让模型只负责给出最小可执行结论，剩下的展示字段由程序补齐。

### 3. 核心数据结构

#### 单图结果：`LiveStreamAnalysisResult`

这个结构把“业务判断结果”和“运行元数据”放在一起：

| 字段 | 业务含义 |
| ---- | ---- |
| `scene_type` | 给业务方看的画面分类，如正常讲解、商品展示、空镜头、异常画面 |
| `quality_level` | 给筛选动作看的等级，只有正常 / 可疑 / 异常 |
| `risk_tags` | 风险标签，方便后续筛选和人工复核 |
| `reason` | 当前判断的直接原因 |
| `review_suggestion` | 是否要人工复核 |
| `raw_summary` | MVP 阶段直接复用 `reason` |
| `confidence` | 置信度，不是模型原始概率，而是按 `retry_type` 业务映射出来 |
| `raw_ai_output` | 模型原始输出，方便排查格式问题 |
| `is_json_parsed` | 是否按 JSON 成功解析 |
| `is_fallback_parsed` | 是否走了关键词降级解析 |
| `original_size` / `processed_size` | 预处理前后尺寸，方便定位缩放问题 |
| `file_size` | 原图大小，方便定位超大图和异常图 |

#### 批量结果：`BatchAnalysisResult`

这个结构服务的不是单张判断，而是“这一批图的交付”：

| 字段 | 业务含义 |
|------|----------|
| `total_count` | 本批一共处理多少张 |
| `success_count` | 成功拿到结果的数量 |
| `normal_count` / `suspicious_count` / `abnormal_count` | 三档结果分布 |
| `start_time` / `end_time` | 这批什么时候开始、什么时候结束 |
| `total_duration` / `avg_duration` | 这批处理效率如何 |
| `results` | 每张图的详细结果 |
| `input_source` | 这批结果来自上传、目录还是样例 |
| `output_files` | 导出的结果文件路径 |

### 4. 固定运行约束直接写进配置类

项目没有把核心推理参数散落到各处，而是统一放在 `Config` 里：

```python
DEVICE = "CPU"
MIN_PIXELS = 224 * 28 * 28
MAX_PIXELS = 448 * 28 * 28
MAX_NEW_TOKENS = 64
DO_SAMPLE = False
THUMBNAIL_SIZE = (896, 896)
```

这里反映的是一个很现实的取舍：

- 为了在普通 PC 上跑通，明确锁死 CPU 推理
- 为了减少模型发散，关闭采样
- 为了控制输入成本，先把图压到合理尺寸

## 完整实现流程

### 1. 系统入口和模块协作

当前项目的主调用链是：

```mermaid
flowchart TD
    A[用户上传图片/选择目录/调用样例接口] --> B[FastAPI 路由层]
    B --> C[保存上传文件或扫描目录]
    C --> D[AnalysisService / BatchService]
    D --> E[ImageService 预处理]
    D --> F[PromptService 加载提示词]
    D --> G[ModelService 延迟加载模型并推理]
    D --> H[ParserService 提取JSON并降级解析]
    H --> I[LiveStreamAnalysisResult 构造7字段结果]
    I --> J[ExportService 导出JSON/CSV/汇总]
    J --> K[API响应 / 静态页面展示 / 本地文件保存]
```

### 2. 单图链路

单图接口 `/api/analyze/` 的完整过程是：

1. 校验上传文件类型必须是图片
2. 校验单图大小不超过 10MB
3. 把上传文件先保存到 `data/input`
4. 进入 `AnalysisService.analyze_image`
5. 如果模型未加载，则先调用 `ModelService.load_model()`
6. 用 `ImageService` 做 RGB 转换和缩放
7. 用 `PromptService` 按版本号读取提示词
8. 调用 OpenVINO 模型推理
9. 用 `ParserService` 解析 `is_ok/retry_type/reason`
10. 用 `LiveStreamAnalysisResult.from_ai_result()` 映射成 7 字段
11. 需要保存时把结果写入 `data/output`
12. 返回 API 响应，并清理上传临时文件

### 3. 批量链路

批量接口 `/api/batch/` 的处理方式和单图不一样，重点是**先稳住机器，再谈吞吐**：

1. 先把上传的多张图保存到一个批次临时目录
2. 跳过类型不对或超过 10MB 的图
3. 限制单次批量最多 100 张
4. 进入 `BatchService.process_batch()`
5. 先做路径有效性检查
6. 默认 `max_workers=1`，走串行处理
7. 每张图内部仍然复用单图链路
8. 统计成功数、质量分布、总耗时、平均耗时
9. 导出 JSON、CSV 和汇总 JSON
10. API 默认不返回全部明细，防止响应过大
11. 最后清理整批上传目录

### 4. 关键模块分工

| 模块 | 职责 |
|------|------|
| `main.py` | 注册 API、挂载静态页、全局异常处理、应用生命周期管理 |
| `ModelService` | 模型和处理器加载、推理调用、返回原始文本和推理元数据 |
| `ImageService` | 图片格式校验、RGB 转换、缩放、临时文件清理 |
| `PromptService` | 提示词文件读取、版本切换、加载失败回退 |
| `ParserService` | JSON 提取、字段校验、降级解析、结果标准化 |
| `AnalysisService` | 串起单图完整业务链路 |
| `BatchService` | 串起批量扫描、统计、导出 |
| `ExportService` | 写出 JSON、CSV、汇总 JSON、Markdown 报告 |

## 关键代码实现

### 1. 单图服务层把业务链路串起来

下面这段代码是项目最核心的“现场还原点”，因为它直接展示了业务处理顺序：

```python
# 先验证输入，再保证模型可用，最后再走图片、提示词、推理、解析
if not image_path.exists():
    raise FileNotFoundError(f"图片文件不存在: {image_path}")

if not self.model_service.is_ready():
    self.logger.info("🔧 模型未加载，开始加载...")
    if not self.model_service.load_model():
        raise RuntimeError("模型加载失败")

processed_path, image_metadata = self.image_service.preprocess_image(
    image_path, save_temp=save_temp
)
prompt_content = self.prompt_service.load_prompt(prompt_version)

messages = [
    {
        "role": "user",
        "content": [
            {"type": "text", "text": prompt_content},
            {"type": "image", "image": str(processed_path)},
        ],
    }
]

raw_output, inference_metadata = self.model_service.generate_response(
    messages, image_path
)
parsed_data, json_success, fallback_used = self.parser_service.parse_ai_result(raw_output)
normalized_data = self.parser_service.normalize_result(parsed_data)
```

这段代码透露了 3 个关键业务决策：

- **模型延迟加载**：避免服务启动就把模型顶满内存
- **提示词文件外置**：允许 `v1/v2` 切换，而不是把规则写死在代码里
- **解析和映射分层**：先拿最小结果，再补业务展示字段

### 2. 应用启动时不抢着加载模型

`lifespan` 里没有直接预加载模型，只在启动时检查模型目录是否可用：

```python
if Config.is_model_available():
    logger.info("💾 模型文件就绪，将在首次请求时加载")
else:
    logger.error("❌ 模型文件不可用，部分功能将受限")
```

这不是偷懒，而是有明确取舍：

- 开发调试时，先让 API 和静态页起来
- 真正有请求时再承担模型加载成本
- 如果模型目录没准备好，健康检查还能给出降级状态

### 3. 健康检查不是装饰，而是上线前验收点

健康检查接口会同时检查：

- 模型是否已加载或至少可加载
- 提示词版本是否存在
- 输出目录是否可写
- 关键运行参数是什么

对于这种“本地模型 + 本地文件目录”的系统，这一步很实用，因为很多故障并不是代码错，而是：

- 模型没放对路径
- prompt 文件丢了
- 输出目录没权限

## 遇到的问题与解决过程

### 1. CPU 推理并发不稳，批量处理不能直接开线程池

**现象**：代码里明明写了并发版本 `_process_concurrent()`，但 API 层和默认配置都强制 `max_workers=1`。

**排查过程**：继续往上看 `BatchService.process_batch()` 和批量接口，能发现项目明确写了：

- `max_workers: int = 1  # MVP阶段使用串行处理`
- `MVP阶段使用串行处理，避免CPU推理并发问题`

**根因**：这个项目的部署前提是普通 PC + CPU 推理，不是服务器 GPU。并发推理会让响应时间和系统稳定性一起恶化。

**解决方案**：MVP 阶段先保稳定性：

- API 默认只走串行
- 并发版本保留在服务层，作为后续扩展预留
- 批量结果重点输出统计和文件，不追求高并发吞吐

### 2. 模型输出与页面展示字段不一致

**现象**：页面和 API 文档展示 7 字段，但提示词实际只要求模型返回 3 字段。

**排查过程**：

- 看 prompt 文件，只要求返回 `is_ok/retry_type/reason`
- 看 `LiveStreamAnalysisResult.from_ai_result()`，发现其余字段都是程序推断和映射出来的

**根因**：如果直接让模型一次输出 7 个业务字段，本地模型更容易漂移、漏字段、枚举值不稳定。

**解决方案**：把模型输出压缩成最小协议，再由程序做业务映射。这样做的好处是：

- 提升输出稳定性
- 降低解析复杂度
- 让 UI 和导出层仍然拿到完整业务字段

### 3. 模型目录和提示词文件缺失时，系统不能直接崩

**现象**：本地项目最常见的失败不是接口逻辑，而是文件没准备好。

**排查过程**：

- `Config.validate_config()` 会检查模型目录和默认提示词是否存在
- `PromptService.load_prompt()` 发现当前版本不存在时，会回退到 `v1`
- 如果连 `v1` 都失败，还会回退到内置提示词

**根因**：这是一个参赛 MVP，不是完全受控的生产容器环境，本地文件缺失是高频问题。

**解决方案**：做“逐级可用”而不是“全部就绪才运行”：

- 模型不存在时，健康检查降级
- prompt 缺失时，先回退版本，再回退内置文本
- API 通过错误码把问题抛给调用方

## 可复用经验

### 1. 本地模型项目不要一开始就追求平台化

如果目标是先让业务链路跑通，最小闭环应该像这个项目一样收敛：

- 单图可跑
- 批量可跑
- 结果可存
- 页面可演示

先把“有价值的判断”跑出来，比先做复杂平台更重要。

### 2. 模型只输出最小协议，程序负责业务扩展

这是本项目最值得迁移的一条经验：

- 模型负责判断
- 程序负责枚举映射、标签补全、复核建议、置信度换算

这样系统稳定性会明显高于“让模型一次说完整业务结果”。

### 3. 本地 CPU 推理要优先保稳定，而不是追吞吐

只要运行环境是普通 PC，本地视觉模型批处理就应该默认：

- 串行优先
- 结果导出优先
- 响应体裁剪优先
- 日志和健康检查优先

## 适用场景

这套方案特别适合下面几类项目：

- 需要在 AI PC、本地工作站、无 GPU 环境下做图片审核
- 需要先过滤掉大量低价值图片，再交给人工复核
- 需要快速做一个可演示、可导出、可复现的视觉理解 MVP
- 业务规则明确，但模型输出稳定性比“绝对智能”更重要

如果你的业务已经进入“多机分布式任务调度、实时队列、浏览器采集、自动抽帧”的阶段，这篇方案不够用；那时更适合参考同方向里更重的在线系统文档。
