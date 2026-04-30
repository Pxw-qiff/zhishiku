---
title: stable-whisper 强制音频对齐 SRT 生成
category: 项目经验
direction: AI项目
project: Grok2API
tags:
  - stable-whisper
  - difflib
  - WebSocket
  - FastAPI
  - 音频对齐
  - 运行时依赖安装
  - 嵌入式部署
  - ThreadPoolExecutor
scenes:
  - 用户提供已知文案脚本和 TTS 合成音频，需要生成每行文案精确起止时间的 SRT 字幕，model.align() 全文对齐在 10 分钟以上的音频上后半段时间戳严重偏移甚至坍缩
  - 适用于已知文稿内容、需要将文字精确对齐到音频时间轴的字幕生成场景；桌面软件打包发布、不能预置超大 AI 依赖的嵌入式部署场景
  - 「我们知道这段音频讲的是什么内容，只需要帮我标出每句话从第几秒开始、到第几秒结束，生成字幕文件」
pitfalls:
  - model.align() 长音频时间戳坍缩
  - stable-ts 运行时安装后 importlib 缓存未刷新导致 ImportError
  - ffmpeg 中文路径 Errno 22
  - 英文文案撇号引号被误清理
  - 英文单词前导空格丢失导致字符位置累积偏移
created: 2026-04-13
complexity: ⭐⭐⭐⭐
---

## 业务背景

grok2api 是一个集成了多种 AI 能力的 Grok 反向代理服务，以 Electron 桌面软件形式发行。其中音频对齐功能解决的具体问题是：用户已有推文/小说文案脚本，以及对应的 TTS 合成音频，需要生成精确时间轴的 SRT 字幕文件，供剪映、PR 等剪辑软件导入使用。

**业务约束**：
- 文案内容已知，不需要识别内容，只需定位每句话在音频中的时间段（强制对齐，非纯 ASR）
- 桌面软件打包发行：torch（~315MB）+ stable-ts（含 llvmlite ~101MB）等依赖体积过大，不能预置在安装包中
- Windows 桌面环境：ffmpeg 安装在固定目录，Python 嵌入式环境不继承系统 PATH
- 音频时长一般 3～30 分钟，文案 20～200 行

---

## 业务规则与数据设计

### 对齐策略选择

放弃 `model.align()` 全文强制对齐，改用三步流程：

| 步骤 | 方法 | 原因 |
|------|------|------|
| 分段转录 | `model.transcribe()` | 分段处理，每段有可靠局部时间戳 |
| 精化时间戳 | `model.refine()` | 提升单词级时间戳精度，失败时跳过不中断 |
| 字符级映射 | `difflib.SequenceMatcher` | 将原始文案映射到转录字符时间线 |

### 文案预处理规则

| 操作 | 触发条件 | 说明 |
|------|---------|------|
| 符号清理 | `language == "zh"` | 只保留：中文字符、英文字母数字、中英文逗号/冒号 |
| 逗号拆分 | `language == "zh"` | 在逗号处拆分为独立字幕行，提升分段精度 |
| 关闭清理+拆分 | `language != "zh"` | 保留撇号、引号等标点，防止 Whisper 转录文本与原文差异过大 |

### 任务数据结构

```python
@dataclass
class AlignTask:
    task_id: str          # 12位 hex 任务 ID
    audio_path: str       # 临时音频路径（系统临时目录，纯英文，避免 ffmpeg 中文路径问题）
    lines: list[str]      # 预处理后的文案行列表
    output_srt: str       # SRT 输出路径
    language: str         # 语言代码（zh/en/ja 等）
    model_name: str       # Whisper 模型（tiny/base/small/medium/large-v2/large-v3）
    device: str           # cpu / cuda
    status: TaskStatus    # queued / running / completed / failed
    percent: int          # 进度 0-100
    subtitle_count: int   # 最终生成字幕条数
    total_time: float     # 总耗时（秒）
```

---

## 完整实现流程

```
POST /api/align/start（接收音频 + 文案）
    │
    ├─ 解析文案（直接文本 or 上传 TXT 文件）
    ├─ preprocess_lines()：符号清理 + 逗号拆分（language != "zh" 时跳过）
    ├─ 保存音频到系统临时目录（tempfile.gettempdir()/grok2api_align/，纯英文路径）
    ├─ AlignTaskManager.create_task() + submit_task()
    │       └─ loop.run_in_executor(ThreadPoolExecutor) → _run_alignment()
    │
    └─ 返回 { taskId, outputPath }

WS /ws/align/{task_id}（客户端连接后立即收到当前进度快照）
    └─ 持续接收 progress/done 事件，支持 ping/pong 心跳

线程池内 align_text_to_audio() 同步执行：
    │
    ├─ 1. _ensure_align_deps()
    │       └─ 尝试 import stable_whisper，ImportError → subprocess pip install
    │              └─ 安装后 importlib.reload(site) + invalidate_caches() 刷新缓存
    │
    ├─ 2. stable_whisper.load_model(model_name, device)           [进度 5-20%]
    │
    ├─ 3. model.transcribe(audio, language)                       [进度 25-50%]
    │       └─ 替换 sys.stderr 为 TqdmProgressInterceptor，拦截 tqdm 输出解析百分比
    │
    ├─ 4. model.refine(audio, result)                             [进度 55-70%]
    │       └─ 同样拦截 tqdm；出错时 warning 跳过，不中断流程
    │
    ├─ 5. _build_char_timeline(result)                            [进度 75%]
    │       ├─ 遍历 segment.words，每个字符均匀分配词内时间
    │       ├─ 保留英文单词前导空格（防止字符位置累积偏移）
    │       └─ 无 words 时按段级时间戳均匀分布
    │
    ├─ 6. _map_lines_to_timeline(lines, char_entries, aligned_text)  [进度 80%]
    │       ├─ 完全匹配 → 直接位置映射（最佳路径）
    │       ├─ 有差异 → difflib.SequenceMatcher 对齐 + 线性插值补全未匹配位置
    │       └─ 匹配率 < 30% → 退化为比例映射（兜底）
    │
    ├─ 7. adjust_subtitle_gaps(min_gap_ms=200)                    [进度 85%]
    │       └─ 相邻字幕间隔不足时，将上一条结束时间提前，保留最小 50ms 显示时长
    │
    ├─ 8. write_srt() → 输出 SRT 文件                            [进度 90-100%]
    │
    └─ 9. 清理临时音频文件（路径含 "grok2api_align" 时才删除，防误删）

每个阶段完成后 → asyncio.run_coroutine_threadsafe(ws_send, loop) → WebSocket 推送进度
```

---

## 关键代码实现

### 1. 运行时动态安装大依赖

```python
def _ensure_align_deps(progress_callback=None):
    try:
        import stable_whisper  # noqa
        return  # 已安装，直接返回
    except ImportError:
        pass

    if progress_callback:
        progress_callback("installing_deps", "首次使用涉及重型依赖，正在下载安装...", 2)

    # 优先用 requirements_advance.txt 完整还原，万一丢失则保底安装主程序
    req_file = Path(__file__).resolve().parents[3] / "requirements_advance.txt"
    pip_cmd = [sys.executable, "-m", "pip", "install",
               "--no-warn-script-location", "--disable-pip-version-check"]
    if req_file.exists():
        pip_cmd.extend(["-r", str(req_file)])
    else:
        pip_cmd.extend(["stable-ts", "torch", "numba", "tiktoken"])

    result = subprocess.run(pip_cmd, capture_output=True, text=True, timeout=3600)
    if result.returncode != 0:
        raise RuntimeError(f"安装失败: {result.stderr[:500]}")

    # 关键：刷新解释器的模块搜索路径缓存，否则新安装的包在当前进程中不可见
    import importlib, site
    importlib.reload(site)
    importlib.invalidate_caches()
    import stable_whisper  # 验证可以导入
```

> **关键点**：`timeout=3600` 给 CUDA 等大型依赖足够时间。安装后**必须** `importlib.reload(site)` + `invalidate_caches()`，否则 Python 不会搜索新安装路径，即使安装成功也会 ImportError。

### 2. 不用 model.align()，改用分段转录 + 字符级映射

```python
# ❌ 避免：全文强制对齐在 >10 分钟音频上后半段时间戳坍缩
# result = model.align(audio_file, lines_text, language=language)

# ✅ 分三步走：
result = model.transcribe(audio_file, language=language)  # 分段转录，可靠局部时间戳
model.refine(audio_file, result)                          # 精化单词级时间戳

char_entries, aligned_text = _build_char_timeline(result) # 构建字符级时间线
sentences = _map_lines_to_timeline(lines, char_entries, aligned_text)  # difflib 映射
```

### 3. tqdm 进度拦截（替换 sys.stderr）

```python
class TqdmProgressInterceptor:
    _PERCENT_RE = re.compile(r"(\d{1,3})%\|")  # 匹配 tqdm 进度条中的百分比

    def write(self, text: str):
        self._original.write(text)  # 保持原始输出不丢失
        match = self._PERCENT_RE.search(text)
        if match:
            pct = int(match.group(1))
            if pct != self._last_pct:  # 避免重复回调
                self._last_pct = pct
                self._callback(pct)

# 使用：临时替换 sys.stderr，finally 保证恢复
original_stderr = sys.stderr
sys.stderr = TqdmProgressInterceptor(_on_transcribe_pct, original_stderr)
try:
    result = model.transcribe(audio_file, language=language)
finally:
    sys.stderr = original_stderr  # 必须在 finally 中恢复，防止后续 refine 也被拦截
```

> 进度映射：transcribe 的 tqdm 0-100% → 总进度 25-50%，refine 的 0-100% → 55-70%。

### 4. 跨线程向 asyncio 事件循环推送 WebSocket

```python
# 在同步线程（ThreadPoolExecutor）中安全调度异步 WebSocket 发送
def _progress_callback(self, task_id: str, step: str, message: str, percent: int):
    task = self._tasks.get(task_id)
    task.step = step
    task.message = message
    task.percent = percent
    
    loop = self._get_loop()
    if loop.is_running():
        # run_coroutine_threadsafe：唯一安全的跨线程提交协程方式
        asyncio.run_coroutine_threadsafe(
            self._send_ws_message(task_id, {
                "type": "progress",
                "status": task.status.value,
                "step": step,
                "message": message,
                "percent": percent,
            }),
            loop,
        )
```

> `loop` 引用在 `submit_task()` 中通过 `asyncio.get_event_loop()` 保存，线程中直接复用，不能在线程中再调用 `get_event_loop()`（会返回新 loop）。

### 5. ffmpeg 中文路径修复

```python
# engine.py 模块级别（import 阶段）自动注入 ffmpeg PATH
FFMPEG_BIN_DIR = r"C:\创维文漫\settings\ffmpeg\bin"
if os.path.exists(FFMPEG_BIN_DIR) and FFMPEG_BIN_DIR not in os.environ.get("PATH", ""):
    os.environ["PATH"] = FFMPEG_BIN_DIR + os.pathsep + os.environ.get("PATH", "")
```

```python
# API 层：音频文件强制保存到系统临时目录（纯英文路径）
temp_dir = Path(tempfile.gettempdir()) / "grok2api_align"
audio_path = temp_dir / f"align_audio_{os.getpid()}{audio_ext}"
# 不使用用户传入的 output_dir，防止含中文导致 ffmpeg 报错
```

---

## 遇到的问题与解决过程

### 问题1：model.align() 长音频时间戳坍缩

**现象**：用 `stable_whisper.align()` 对 15 分钟音频做全文强制对齐，第 10 分钟之后的字幕全部坍缩到第 3 分钟附近，大量字幕时间戳重叠。

**根因**：`model.align()` 在超长序列上，音频特征与文本的注意力机制在末端失效，属于 stable-whisper 的已知长序列问题。

**解决**：改为分段 `transcribe()` 获得可靠局部时间戳，再用 `difflib.SequenceMatcher` 将原始文案映射到字符级时间线。匹配率通常 >90%，剩余不匹配字符用线性插值补全，<30% 时退化为比例映射兜底。

---

### 问题2：stable-ts 安装成功但仍 ImportError

**现象**：`subprocess.run(pip install stable-ts)` 返回 returncode=0，但随后 `import stable_whisper` 依然 ImportError。

**根因**：Python 解释器在启动时已经初始化了 `sys.path` 和 site-packages 缓存，运行时安装的新包路径不在缓存中。

**解决**：安装完成后依次调用 `importlib.reload(site)` 和 `importlib.invalidate_caches()`，强制刷新解释器的模块搜索路径，再次 `import stable_whisper` 验证。

---

### 问题3：ffmpeg 中文路径 [Errno 22]

**现象**：用户指定的输出目录含中文（如 `D:\小说推文\第3集`），音频文件存入该目录后，stable-ts 内部调用 ffmpeg 读取时抛 `[Errno 22] Invalid argument`。

**根因**：Windows 上 ffmpeg.exe 处理含中文字符的路径时报非法参数错误。

**解决**：API 层将临时音频文件强制保存到 `tempfile.gettempdir() / "grok2api_align"`（纯英文系统临时目录），align 完成后在 `finally` 中清理。清理逻辑检查路径中是否含 `"grok2api_align"` 字符串，防止误删用户文件。

---

### 问题4：英文文案标点被误清理

**现象**：英文文案 "It's a beautiful day, isn't it?" 经 `clean_punctuation()` 后变成 "Its a beautiful day isnt it"，撇号被删除。Whisper 转录出的文本有撇号，原文案没有，导致 difflib 匹配率骤降到 40% 以下，字幕时间戳大幅偏移。

**解决**：API 层检测 `language != "zh"` 时，强制 `clean_symbols=False`、`split_lines=False` 传入 `preprocess_lines()`。中文文案可以安全清理标点（Whisper 中文转录不含标点），英文文案必须保留原始标点。

---

### 问题5：英文单词空格导致字符位置累积偏移

**现象**：英文音频对齐后，每个句子末尾 1～2 个字符的时间戳出现 1～2 秒偏差，且越靠后的句子偏差越大。

**根因**：`_build_char_timeline()` 遍历 `word.word` 时忽略了单词前的前导空格（英文中每个词以 `" beautiful"` 形式存储），导致 `aligned_chars` 字符数量比 `original_full` 少，字符位置累积向前偏移。

**解决**：在 `_build_char_timeline()` 中保留前导空格，将其对应时间设为当前单词开始时刻（零时长的虚拟字符），使 `aligned_chars` 字符数量与原文保持一致。

---

## 可复用经验

1. **stable-whisper 长音频对齐：不要用 model.align()**。改用 transcribe + refine + difflib 字符映射，在 >10 分钟音频上稳定性远优于全文 align。

2. **运行时安装大依赖后必须刷新模块缓存**：`importlib.reload(site)` + `importlib.invalidate_caches()` 缺一不可，否则同进程内无法找到新安装的包。

3. **tqdm 进度拦截**：替换 `sys.stderr` 为自定义 interceptor，解析 `(\d{1,3})%\|` 正则，适合所有内部使用 tqdm 的第三方库（stable-whisper、yt-dlp 等）。`finally` 中恢复 `sys.stderr` 防止污染后续调用。

4. **跨线程 WebSocket 推送**：CPU 密集型任务必须放 `ThreadPoolExecutor`，通过 `asyncio.run_coroutine_threadsafe(coro, loop)` 安全回调 asyncio 事件循环。`loop` 引用在提交任务时保存，不在工作线程中重新获取。

5. **Windows 中文路径防雷**：凡涉及 ffmpeg、curl_cffi 等 C 扩展库处理文件时，中间产物一律存 `tempfile.gettempdir()`（纯英文路径），处理完后手动清理。

6. **多语言文案预处理差异**：中文可以清理标点并按逗号拆分；英文、日文等必须保留原始标点，否则 ASR 转录文本与原文案差异过大，对齐精度急剧下降。

---

## 适用场景

- 已知文稿（小说推文、演讲稿、配音脚本），需要生成精确时间轴 SRT 字幕
- 不依赖纯 ASR 结果，而是将已知文本强制对齐到音频时间轴
- 桌面软件打包发行，需要按需运行时加载重型 AI 依赖，避免安装包过大
- 需要将同步阻塞计算（CPU/GPU 密集）的实时进度推送到 WebSocket 客户端
