---
title: 系统启动恢复与容错机制
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - 启动恢复
  - 子进程隔离
  - 容错
  - 预取缓冲
scenes:
  - 系统崩溃后自动恢复中间状态任务
  - 子进程隔离防C层库崩溃拖垮主进程
  - 7x24小时无人值守长期运行保障
pitfalls:
  - restart模式会丢失已下载未上传的文件需权衡
  - 子进程Queue在Windows上需用spawn启动方式
  - 僵尸子进程未清理导致资源泄露
capabilities:
  - restart/continue双模式启动恢复
  - multiprocessing子进程隔离下载
  - 预取缓冲模型防执行线程空闲
  - 优雅关闭三阶段策略
related:
  - type: 同源模式
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 全景文档描述容错在整体架构中的位置，本文深入恢复与隔离实现
  - type: 互补方案
    doc: 项目经验/全栈项目/youtube-redis-streams任务调度系统
    note: 任务调度文档描述队列层设计，本文侧重消费端的容错保障
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-双模式视频下载引擎实战
    note: 子进程隔离是下载引擎的可选增强，保护主进程不受yt-dlp崩溃影响
created: 2026-04-12
complexity: ⭐⭐⭐
---

# 系统启动恢复与容错机制

## 业务背景

系统需要 7×24 无人值守运行，处理 50 万小时数据。以下场景必须自动处理：

- **进程崩溃重启**：yt-dlp/FFmpeg 底层 C 代码段错误（SIGSEGV）杀死进程
- **服务器意外重启**：断电、内核更新等导致全部任务中断
- **中间状态残留**：视频状态停留在 DOWNLOADING/UPLOADING，永远无法推进
- **Redis 消息堆积**：消费者崩溃后消息留在 PEL 中无人处理

## 启动恢复：restart / continue 双模式

`common/startup_recovery.py` 在应用启动时检测并修复中间状态。

### restart 模式（默认）

```python
def recovery_restart(db: Session):
    """restart模式：重置所有中间状态，从头开始"""
    
    # 1. 将所有中间状态视频重置为 DISCOVERED
    intermediate_statuses = [
        Video.STATUS_QUEUED,
        Video.STATUS_DOWNLOADING,
        Video.STATUS_DOWNLOADED,
        Video.STATUS_UPLOADING
    ]
    
    count = db.query(Video).filter(
        Video.status.in_(intermediate_statuses)
    ).update(
        {Video.status: Video.STATUS_DISCOVERED},
        synchronize_session='fetch'
    )
    db.commit()
    logger.info(f"restart模式: 重置 {count} 条中间状态视频")
    
    # 2. 清空 Redis 队列
    queue_manager = QueueManager()
    for queue_name in [
        QueueManager.DOWNLOAD_QUEUE,
        QueueManager.UPLOAD_QUEUE,
        QueueManager.SIMPLE_DOWNLOAD_QUEUE,
        QueueManager.SIMPLE_UPLOAD_QUEUE
    ]:
        cleared = queue_manager.clear_queue(queue_name)
        logger.info(f"清空队列 {queue_name}: {cleared} 条消息")
    
    # 3. 清理 Redis PEL（Pending Entries List）
    clean_pending_messages(queue_manager)
```

**适用场景**：常规重启、版本更新部署。代价是已下载未上传的文件需要重新下载。

### continue 模式

```python
def recovery_continue(db: Session):
    """continue模式：保留已下载文件，仅重新推送上传任务"""
    
    queue_manager = QueueManager()
    
    # 1. DOWNLOADING 状态 → 重置为 DISCOVERED（需要重新下载）
    downloading_count = db.query(Video).filter(
        Video.status == Video.STATUS_DOWNLOADING
    ).update({Video.status: Video.STATUS_DISCOVERED})
    
    # 2. DOWNLOADED 状态 → 直接推入上传队列（保留已下载文件）
    downloaded_videos = db.query(Video).filter(
        Video.status == Video.STATUS_DOWNLOADED
    ).all()
    
    for video in downloaded_videos:
        # 验证本地文件是否完整
        if _verify_local_files(video):
            queue_manager.add_to_upload_queue(
                video_id=video.id,
                audio_path=video.audio_path,
                subtitle_path=video.subtitle_path,
                metadata_path=video.metadata_path
            )
            video.status = Video.STATUS_UPLOADING
        else:
            # 文件不完整，回退到 DISCOVERED
            video.status = Video.STATUS_DISCOVERED
    
    # 3. UPLOADING 状态 → 重新推入上传队列
    uploading_videos = db.query(Video).filter(
        Video.status == Video.STATUS_UPLOADING
    ).all()
    
    for video in uploading_videos:
        if _verify_local_files(video):
            queue_manager.add_to_upload_queue(
                video_id=video.id,
                audio_path=video.audio_path,
                subtitle_path=video.subtitle_path,
                metadata_path=video.metadata_path
            )
    
    db.commit()
    logger.info(f"continue模式: 重置下载中 {downloading_count}, "
                f"恢复上传 {len(downloaded_videos) + len(uploading_videos)}")
```

**适用场景**：意外崩溃后恢复，最大化保留已完成的工作。

### 配置选择

```python
# common/config.py
STARTUP_RECOVERY_MODE = "restart"  # restart | continue
STARTUP_RECOVERY_ENABLED = True    # 是否启用启动恢复
```

```python
# api/main.py lifespan 中调用
@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.STARTUP_RECOVERY_ENABLED:
        with get_db_session_with_retry() as db:
            if settings.STARTUP_RECOVERY_MODE == "restart":
                recovery_restart(db)
            else:
                recovery_continue(db)
    yield
    # 关闭时优雅停止处理器...
```

## 子进程隔离下载

`core/subprocess_download.py` 将每次 yt-dlp 下载隔离到独立子进程，防止 C 层崩溃影响主进程。

### 问题场景

```
主进程 (TaskProcessor)
    ├── 线程1: yt-dlp 下载视频A → FFmpeg 解码 → SIGSEGV 段错误
    │   └── 整个主进程被杀死！所有线程全部丢失
    ├── 线程2: 正在下载视频B（被连带杀死）
    └── 线程3: 正在下载视频C（被连带杀死）
```

### 解决方案

```python
def download_in_subprocess(url, video_id, batch_id, timeout=None):
    """在子进程中执行下载，主进程仅等待结果"""
    
    if timeout is None:
        timeout = settings.SUBPROCESS_DOWNLOAD_TIMEOUT  # 默认 1800 秒
    
    result_queue = multiprocessing.Queue()
    
    p = multiprocessing.Process(
        target=_download_worker,
        args=(url, video_id, batch_id, result_queue)
    )
    p.start()
    
    try:
        # 等待子进程完成，超时则强制终止
        p.join(timeout=timeout)
        
        if p.is_alive():
            # 超时，强制终止
            _kill_process_tree(p.pid)
            return {"success": False, "error": "下载超时"}
        
        if p.exitcode != 0:
            # 子进程异常退出（段错误等）
            return {"success": False, "error": f"子进程异常退出: exitcode={p.exitcode}"}
        
        # 从队列获取结果
        if not result_queue.empty():
            return result_queue.get(timeout=5)
        else:
            return {"success": False, "error": "子进程无返回结果"}
    
    finally:
        # 确保子进程被彻底清理
        _cleanup_process(p)


def _download_worker(url, video_id, batch_id, result_queue):
    """子进程中的实际下载函数"""
    try:
        downloader = VideoDownloader()
        result = downloader.download_video(url, video_id, batch_id)
        result_queue.put(result)
    except Exception as e:
        result_queue.put({"success": False, "error": str(e)})
```

### 子进程清理

```python
def _kill_process_tree(pid):
    """杀死进程及其所有子进程（FFmpeg等）"""
    try:
        import psutil
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        
        # 先发 SIGTERM
        for child in children:
            child.terminate()
        parent.terminate()
        
        # 等待 5 秒后强制 SIGKILL
        gone, alive = psutil.wait_procs(children + [parent], timeout=5)
        for p in alive:
            p.kill()
    except psutil.NoSuchProcess:
        pass

def _cleanup_process(p):
    """彻底清理子进程资源"""
    if p.is_alive():
        p.terminate()
        p.join(timeout=5)
        if p.is_alive():
            p.kill()
    p.close()
```

### 配置与回退

```python
# common/config.py
SUBPROCESS_DOWNLOAD_ENABLED = True    # 是否启用子进程隔离
SUBPROCESS_DOWNLOAD_TIMEOUT = 1800    # 子进程超时（秒）
SUBPROCESS_DOWNLOAD_MAX_RETRIES = 2   # 子进程级别重试次数
```

```python
# core/task_processor.py 中的选择逻辑
def _process_single_task(self, task_data):
    if settings.SUBPROCESS_DOWNLOAD_ENABLED:
        result = download_in_subprocess(
            url=task_data['video_url'],
            video_id=task_data['video_id'],
            batch_id=task_data.get('batch_id')
        )
    else:
        # 直接在当前进程下载（风险较高但性能更好）
        downloader = VideoDownloader()
        result = downloader.download_video(...)
```

## 优雅关闭策略

系统关闭遵循三阶段策略，确保数据不丢失：

```python
# api/main.py lifespan 关闭部分
async def _shutdown():
    """优雅关闭"""
    
    # 第一阶段：停止接收新任务
    logger.info("阶段1: 停止任务分发器")
    if task_dispatcher and task_dispatcher.is_running():
        task_dispatcher.stop()
    
    # 第二阶段：等待当前任务完成
    logger.info("阶段2: 等待处理器完成当前任务")
    if task_processor and task_processor.is_running():
        task_processor.stop(wait=True, timeout=60)
    
    if upload_processor and upload_processor.is_running():
        upload_processor.stop(wait=True, timeout=60)
    
    # 第三阶段：清理资源
    logger.info("阶段3: 关闭Redis连接")
    queue_manager = QueueManager()
    queue_manager.close()
```

**关闭顺序要点**：
1. 先停 Dispatcher（不再向队列推任务）
2. 再停 TaskProcessor（等待当前下载完成）
3. 最后停 UploadProcessor（等待当前上传完成）
4. 关闭 Redis 连接

## 预取缓冲的容错作用

预取缓冲模型除了提升吞吐外，还有容错价值：

```
Redis 短暂不可用（网络抖动 1-2 秒）
    ↓
预取线程获取失败，抛出异常，等待重试
    ↓
本地缓冲队列仍有 20+ 条任务
    ↓
执行线程池不受影响，继续处理缓冲区任务
    ↓
Redis 恢复后，预取线程自动重连并继续拉取
```

**关键参数**：`DOWNLOAD_BUFFER_SIZE=30` 保证约 30 个任务的容错窗口。

## 实战经验总结

1. **restart vs continue 的选择**：日常部署用 restart（干净状态），意外崩溃用 continue（保留进度）
2. **子进程隔离的代价**：每次下载额外开销约 200ms 进程创建时间，对于分钟级的下载任务可接受
3. **Windows 兼容性**：Windows 上 multiprocessing 默认使用 spawn，需确保所有参数可序列化
4. **僵尸进程防护**：`_kill_process_tree` 必须递归杀死所有子进程（FFmpeg 会启动子进程）
5. **优雅关闭 timeout**：设为 60 秒，超时后强制停止，避免关闭过程无限等待
6. **PEL 清理**：restart 模式下必须清理 Redis PEL，否则旧消息会被 XAUTOCLAIM 重新消费
