---
title: Redis Streams 任务调度系统
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - Redis Streams
  - 任务调度
  - 消费者组
  - 预取缓冲
scenes:
  - 分布式任务队列设计与消费
  - 高并发下载/上传任务流水线
  - Redis Streams 替代 Celery 的轻量级方案
pitfalls:
  - 消费者组消息堆积需定期claim abandoned
  - 预取缓冲区满时阻塞预取线程需超时控制
  - XREADGROUP COUNT 参数过大导致单次拉取耗时
capabilities:
  - Redis Streams 三队列流水线
  - 预取缓冲模型（预取线程+本地队列+执行线程池）
  - 消费者组竞争消费与消息确认
related:
  - type: 同源模式
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 全景文档描述整体架构，本文深入任务调度细节
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-双模式视频下载引擎实战
    note: 下载引擎是任务调度的下游执行器
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-多云存储上传架构实战
    note: 上传处理器是任务调度的下游消费者
created: 2026-04-12
complexity: ⭐⭐⭐
---

# Redis Streams 任务调度系统

## 业务背景

系统需要协调「导入 → 分发 → 下载 → 上传」四阶段流水线，核心挑战：

- **高吞吐**：峰值数千并发下载/上传任务
- **可靠性**：消息不丢失，消费失败可重试
- **解耦**：各阶段独立伸缩，互不阻塞
- **轻量级**：复用已有 Redis，不引入额外 broker

选择 Redis Streams 而非 Celery/RabbitMQ，因为：原生消费者组支持竞争消费 + ACK、持久化消息流、批量拉取减少网络往返、无需额外进程。

## 三队列流水线架构

```
┌──────────┐    ┌──────────────┐    ┌──────────────┐
│ DB 扫描   │──▶│download_queue│──▶│ upload_queue  │
│Dispatcher│    │  (Streams)   │    │  (Streams)    │
└──────────┘    └──────┬───────┘    └──────┬────────┘
                       │                   │
                ┌──────▼───────┐    ┌──────▼────────┐
                │TaskProcessor │    │UploadProcessor│
                │(线程池下载)   │    │(线程池上传)    │
                └──────────────┘    └───────────────┘

简化模式额外队列：
  simple_download_queue → SimpleTaskProcessor → simple_upload_queue → SFTPUploadProcessor
```

## QueueManager 核心实现

`cache/queue_manager.py` 封装了所有 Redis Streams 操作：

### 队列名称与消费者组

```python
# 标准模式队列
DOWNLOAD_QUEUE = "download_queue"
UPLOAD_QUEUE = "upload_queue"
GATHER_QUEUE = "gather_queue"

# 简化模式队列
SIMPLE_DOWNLOAD_QUEUE = "simple_download_queue"
SIMPLE_UPLOAD_QUEUE = "simple_upload_queue"

# 每个队列对应一个消费者组
GROUP_NAME = "worker_group"
```

### 添加任务到队列

```python
def add_to_download_queue(self, video_id, video_url, batch_id=None, priority=0):
    """添加下载任务到队列"""
    task_data = {
        'video_id': str(video_id),
        'video_url': video_url,
        'batch_id': str(batch_id) if batch_id else '',
        'priority': str(priority),
        'created_at': datetime.now().isoformat()
    }
    # XADD 写入 Stream
    message_id = self.redis_client.xadd(self.DOWNLOAD_QUEUE, task_data)
    return message_id
```

**批量添加优化**：使用 pipeline 批量 XADD，减少网络往返。

```python
def batch_add_to_queue(self, queue_name, tasks):
    """批量添加任务，使用 pipeline"""
    pipe = self.redis_client.pipeline()
    for task in tasks:
        pipe.xadd(queue_name, task)
    results = pipe.execute()
    return results
```

### 消费任务

```python
def consume_download_queue(self, consumer_name, count=10, block=1000):
    """从下载队列消费任务"""
    try:
        # 确保消费者组存在
        self._ensure_consumer_group(self.DOWNLOAD_QUEUE)
        
        # XREADGROUP 竞争消费
        messages = self.redis_client.xreadgroup(
            groupname=self.GROUP_NAME,
            consumername=consumer_name,
            streams={self.DOWNLOAD_QUEUE: '>'},  # '>' 表示只读新消息
            count=count,
            block=block  # 阻塞等待毫秒数
        )
        return self._parse_messages(messages)
    except Exception as e:
        logger.error(f"消费下载队列失败: {e}")
        return []
```

### 消息确认与废弃消息接管

```python
def ack_message(self, queue_name, message_id):
    """确认消息已处理"""
    self.redis_client.xack(queue_name, self.GROUP_NAME, message_id)

def claim_abandoned_messages(self, queue_name, consumer_name, min_idle_time=300000):
    """接管超时未确认的消息（默认 5 分钟）"""
    # XAUTOCLAIM 自动接管
    result = self.redis_client.xautoclaim(
        name=queue_name,
        groupname=self.GROUP_NAME,
        consumername=consumer_name,
        min_idle_time=min_idle_time,
        start_id='0-0'
    )
    return result
```

## TaskDispatcher — 数据库扫描到队列

`core/task_dispatcher.py` 定时扫描 DB 中状态为 `DISCOVERED` 的视频，推入 Redis 下载队列。

### 核心循环

```python
class TaskDispatcher:
    def __init__(self):
        self._running = False
        self._stop_event = threading.Event()
        self.scan_interval = settings.DISPATCH_SCAN_INTERVAL  # 默认 30 秒
        self.batch_size = settings.DISPATCH_BATCH_SIZE         # 默认 500
        self.max_queue_length = settings.MAX_QUEUE_LENGTH      # 默认 10000
    
    def _dispatch_loop(self):
        """分发主循环"""
        while not self._stop_event.is_set():
            try:
                # 检查队列容量，避免堆积
                queue_length = self.queue_manager.get_queue_length("download_queue")
                if queue_length >= self.max_queue_length:
                    logger.warning(f"队列已满({queue_length})，跳过本轮扫描")
                    self._stop_event.wait(self.scan_interval)
                    continue
                
                # 扫描 DB 获取待处理视频
                with get_db_session_with_retry() as db:
                    videos = db.query(Video).filter(
                        Video.status == Video.STATUS_DISCOVERED
                    ).limit(self.batch_size).all()
                    
                    for video in videos:
                        # 推入 Redis 队列
                        self.queue_manager.add_to_download_queue(
                            video_id=video.id,
                            video_url=video.video_url,
                            batch_id=video.batch_id
                        )
                        video.status = Video.STATUS_QUEUED
                    db.commit()
                    
            except Exception as e:
                logger.error(f"分发循环异常: {e}")
            
            self._stop_event.wait(self.scan_interval)
```

**关键设计**：
- **队列容量保护**：扫描前检查队列长度，避免无限堆积
- **状态流转原子性**：推入队列 + 更新 DB 状态在同一事务
- **优雅停止**：通过 `_stop_event.wait()` 替代 `time.sleep()`，响应停止信号

## 预取缓冲模型 — 处理器核心架构

下载处理器（`TaskProcessor`）和上传处理器（`UploadProcessor`）都采用相同的三层架构：

```
                    ┌─────────────────────┐
                    │   Redis Streams      │
                    └──────────┬──────────┘
                               │ XREADGROUP (批量拉取)
                    ┌──────────▼──────────┐
                    │   预取线程            │
                    │   (Prefetch Thread)  │
                    └──────────┬──────────┘
                               │ put() 阻塞写入
                    ┌──────────▼──────────┐
                    │   queue.Queue       │
                    │   (maxsize=30)      │
                    │   本地缓冲队列       │
                    └──────────┬──────────┘
                               │ get() 非阻塞读取
                    ┌──────────▼──────────┐
                    │   ThreadPoolExecutor│
                    │   (max_workers=N)   │
                    │   执行线程池         │
                    └─────────────────────┘
```

### 预取线程实现

```python
def _prefetch_loop(self):
    """预取线程：持续从 Redis 拉取任务到本地缓冲"""
    while not self._stop_event.is_set():
        try:
            # 当缓冲区低于阈值时触发预取
            if self._task_buffer.qsize() < self.prefetch_threshold:
                messages = self.queue_manager.consume_download_queue(
                    consumer_name=self.consumer_name,
                    count=self.prefetch_count,  # 每次拉取 40 条
                    block=1000
                )
                for msg in messages:
                    # 阻塞写入缓冲区，满则等待
                    self._task_buffer.put(msg, timeout=5)
            else:
                time.sleep(0.1)  # 缓冲区充足，短暂休眠
        except queue.Full:
            time.sleep(0.5)
        except Exception as e:
            logger.error(f"预取异常: {e}")
```

### 消费线程实现

```python
def _consumer_loop(self):
    """消费线程：从缓冲区取任务提交到线程池"""
    while not self._stop_event.is_set():
        try:
            # 非阻塞获取任务
            msg = self._task_buffer.get(timeout=1)
            # 提交到线程池执行
            future = self._executor.submit(self._process_single_task, msg)
            future.add_done_callback(self._on_task_complete)
        except queue.Empty:
            continue
```

### 配置参数

```python
# .env 配置
DOWNLOAD_BUFFER_SIZE=30          # 本地缓冲队列大小
DOWNLOAD_PREFETCH_COUNT=40       # 每次从 Redis 预取的任务数
DOWNLOAD_PREFETCH_THRESHOLD=15   # 触发预取的阈值

UPLOAD_BUFFER_SIZE=30
UPLOAD_PREFETCH_COUNT=40
UPLOAD_PREFETCH_THRESHOLD=15
```

**设计优势**：
- 执行线程不直接竞争 Redis 连接
- 批量拉取减少网络往返（40 条/次 vs 逐条拉取）
- 缓冲区天然起到流控作用，避免执行线程空闲等待

## 消息生命周期

```
1. XADD → 消息进入 Stream（TaskDispatcher）
2. XREADGROUP → 消费者拉取消息（预取线程）
3. 执行下载/上传任务
4. 成功 → XACK 确认消息（从 PEL 移除）
   失败 → 不 ACK，消息留在 PEL
5. XAUTOCLAIM → 超时未 ACK 的消息被其他消费者接管
```

PEL（Pending Entries List）是 Redis Streams 内建的「未确认消息列表」，保证消息不丢失。

## 队列状态监控

```python
def get_all_queue_lengths(self):
    """获取所有队列长度"""
    return {
        'download_queue': self.redis_client.xlen(self.DOWNLOAD_QUEUE),
        'upload_queue': self.redis_client.xlen(self.UPLOAD_QUEUE),
        'simple_download_queue': self.redis_client.xlen(self.SIMPLE_DOWNLOAD_QUEUE),
        'simple_upload_queue': self.redis_client.xlen(self.SIMPLE_UPLOAD_QUEUE),
    }

def get_pending_count(self, queue_name):
    """获取待处理消息数（PEL 长度）"""
    info = self.redis_client.xpending(queue_name, self.GROUP_NAME)
    return info['pending'] if info else 0
```

通过 `GET /api/v1/tasks/dispatch/status` 和 `GET /api/v1/tasks/download/status` 接口暴露给前端监控。

## 实战经验总结

1. **XREADGROUP 的 block 参数**：设为 1000ms（1秒），既避免空转 CPU，又保证响应速度
2. **count 参数调优**：预取线程每次拉取 40 条，平衡批量效率和内存占用
3. **消费者名称唯一性**：使用 `f"task_processor_{uuid.uuid4().hex[:8]}"` 确保多实例不冲突
4. **队列容量保护**：TaskDispatcher 扫描前检查队列长度，超过阈值暂停扫描
5. **优雅关闭顺序**：先停预取线程 → 等待缓冲区耗尽 → 关闭线程池 → 最后断开 Redis
