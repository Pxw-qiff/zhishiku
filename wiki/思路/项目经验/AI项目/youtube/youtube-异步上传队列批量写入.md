---
title: YouTube-10TB - 异步上传队列与MySQL批量写入
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - PriorityQueue
  - 生产者-消费者
  - 批量插入
  - 槽位控制
  - 指数退避
  - 流水线
scenes:
  - 下载与上传解耦的流水线架构
  - 高吞吐场景下MySQL批量插入优化
  - 下载完要等上传太慢了能不能下载完就继续下一个
pitfalls:
  - 上传队列积压阻塞下载
  - MySQL批量插入超时
  - Redis同步失败不应影响上传
  - 队列满时等待超时
related:
  - type: 上下游
    doc: 项目经验/AI项目/youtube-TOS分片上传断点续传
    note: 本文是上传任务调度层，对方是TOS客户端层
  - type: 互补方案
    doc: 项目经验/AI项目/youtube-多维资源监控动态并发
    note: 上传并发由DynamicSlotManager控制
  - type: 上下游
    doc: 项目经验/AI项目/youtube-搜索缓存下载三层解耦
    note: 下载完成后触发本模块的异步上传
capabilities:
  - 优先级队列异步上传流水线
  - MySQL批量插入缓冲区+定时器双触发
  - 槽位控制并发上传
created: 2025-06-13
complexity: ⭐⭐⭐
---
# YouTube-10TB - 异步上传队列与MySQL批量写入

## 背景与问题

### 业务场景
视频下载完成后需要上传到TOS对象存储，同时将元数据写入MySQL数据库、标记Redis去重集合。如果同步处理，下载线程会阻塞在上传等待中。

### 核心问题
1. **下载被上传阻塞**：5GB视频上传需要2-5分钟，下载线程在此期间完全空闲
2. **MySQL逐条插入慢**：每下载一个视频就INSERT一条，频繁数据库交互
3. **上传失败丢数据**：上传中断后没有重试，视频元数据也未写入

## 方案设计

### 流水线架构

```
下载线程(生产者) → PriorityQueue(5000容量) → 消费者线程 → ThreadPool(20线程)
                                                   │
                                                   ├→ TOS上传（槽位控制）
                                                   ├→ MySQL批量缓冲区（50条/10秒 双触发flush）
                                                   └→ Redis标记已上传
```

## 实现过程

### 1. OSSUploadService 核心架构

```python
class OSSUploadService:
    """异步上传服务 - 生产者-消费者模式"""
    
    def __init__(self):
        # 优先级队列：重试任务(优先级高)排在新任务前面
        self.upload_queue = PriorityQueue(maxsize=Config.VIDEO_UPLOAD_QUEUE_SIZE)  # 5000
        
        # 上传线程池
        self.upload_executor = ThreadPoolExecutor(
            max_workers=Config.VIDEO_UPLOAD_MAX_THREADS,  # 20
            thread_name_prefix="Upload"
        )
        
        # MySQL批量缓冲区
        self.mysql_batch_buffer = []
        self.mysql_batch_lock = threading.Lock()
        self.mysql_batch_size = Config.BATCH_UPLOAD_SIZE  # 50条
        self.mysql_flush_interval = 10  # 10秒定时flush
        
        # 消费者线程
        self._consumer_thread = threading.Thread(
            target=self._consume_upload_queue, daemon=True
        )
        self._consumer_thread.start()
        
        # MySQL定时flush线程
        self._mysql_batch_worker_thread = threading.Thread(
            target=self._mysql_batch_worker, daemon=True
        )
        self._mysql_batch_worker_thread.start()
```

### 2. 生产者：下载完成后入队

```python
def submit_upload_task(self, file_path, object_key, video_metadata, priority=10):
    """下载完成后将上传任务提交到队列（非阻塞）"""
    task = {
        'file_path': file_path,
        'object_key': object_key,
        'metadata': video_metadata,
        'retry_count': 0,
        'created_at': time.time()
    }
    
    try:
        # priority越小优先级越高，重试任务priority=1
        self.upload_queue.put((priority, task), timeout=30)
    except queue.Full:
        logger.warning(f"上传队列已满({self.upload_queue.qsize()})，等待超时")
        # 降级处理：同步上传
        self._process_upload_task(task)
```

### 3. 消费者：从队列取任务提交线程池

```python
def _consume_upload_queue(self):
    """消费者线程 - 持续从队列取任务"""
    while self._running:
        try:
            priority, task = self.upload_queue.get(timeout=5)
            # 提交到线程池执行
            self.upload_executor.submit(self._process_upload_task, task)
        except queue.Empty:
            continue  # 队列空，继续等待
```

### 4. 上传任务处理（带槽位控制）

```python
def _process_upload_task(self, task):
    """处理单个上传任务"""
    file_path = task['file_path']
    object_key = task['object_key']
    slot_acquired = False
    
    try:
        # 获取上传槽位（DynamicSlotManager控制并发）
        slot_acquired = self.dynamic_controller.acquire_upload_slot(timeout=None)
        
        # 执行TOS上传
        success = self.tos_client.upload_file(file_path, object_key)
        
        if success:
            # 上传成功：写入MySQL缓冲区 + 标记Redis
            self._add_to_mysql_batch(task['metadata'])
            redis_manager.mark_url_uploaded(task['metadata']['url'])
            
            # 清理本地文件
            if os.path.exists(file_path):
                os.remove(file_path)
        else:
            self._handle_upload_failure(task)
            
    except Exception as e:
        logger.error(f"上传异常: {e}")
        self._handle_upload_failure(task)
    finally:
        if slot_acquired:
            self.dynamic_controller.release_upload_slot()  # 必定释放
```

### 5. MySQL批量插入缓冲区

```python
def _add_to_mysql_batch(self, metadata):
    """添加到MySQL批量缓冲区"""
    with self.mysql_batch_lock:
        self.mysql_batch_buffer.append(metadata)
        
        # 触发条件1：缓冲区满
        if len(self.mysql_batch_buffer) >= self.mysql_batch_size:
            self._flush_mysql_batch()

def _mysql_batch_worker(self):
    """MySQL定时flush线程"""
    while self._running:
        time.sleep(self.mysql_flush_interval)  # 每10秒检查一次
        
        # 触发条件2：定时flush
        with self.mysql_batch_lock:
            if self.mysql_batch_buffer:
                self._flush_mysql_batch()

def _flush_mysql_batch(self):
    """执行批量INSERT"""
    if not self.mysql_batch_buffer:
        return
    
    batch = self.mysql_batch_buffer.copy()
    self.mysql_batch_buffer.clear()
    
    try:
        # 批量INSERT（一次SQL插入50条）
        mysql_manager.batch_insert_video_data(batch)
        logger.info(f"MySQL批量插入成功: {len(batch)} 条")
    except Exception as e:
        logger.error(f"MySQL批量插入失败: {e}")
        # 失败的数据重新放回缓冲区
        with self.mysql_batch_lock:
            self.mysql_batch_buffer.extend(batch)
```

### 6. 上传失败处理（指数退避重试）

```python
def _handle_upload_failure(self, task):
    """上传失败：指数退避重入队"""
    task['retry_count'] += 1
    max_retries = 3
    
    if task['retry_count'] > max_retries:
        logger.error(f"上传失败超过{max_retries}次，放弃: {task['object_key']}")
        # 清理本地文件
        file_path = task['file_path']
        if os.path.exists(file_path):
            os.remove(file_path)
        return
    
    # 指数退避延迟
    delay = 2 ** task['retry_count']  # 2, 4, 8秒
    time.sleep(delay)
    
    # 以高优先级重新入队（priority=1，排在新任务前面）
    try:
        self.upload_queue.put((1, task), timeout=10)
    except queue.Full:
        logger.error("重试入队失败，队列已满")
```

## 遇到的问题与解决

### 问题1：队列满时下载线程阻塞
**现象**：上传速度慢于下载速度时，PriorityQueue(5000)很快填满，下载线程在put()时阻塞。
**解决**：put(timeout=30)设置超时，超时后降级为同步上传。同时，磁盘并发控制器在磁盘满时降低下载并发，间接减慢入队速度。

### 问题2：MySQL批量插入失败后数据丢失
**现象**：50条批量INSERT因某条数据格式异常导致整批失败。
**解决**：失败的batch重新放回缓冲区，下次flush时重试。如果连续3次失败，改为逐条INSERT找出问题数据。

### 问题3：Redis标记失败不应影响上传结果
**现象**：上传成功后 `mark_url_uploaded` 因Redis连接超时失败，导致同一视频被重复上传。
**解决**：Redis标记放在try-except中独立处理，即使失败也不影响MySQL写入和本地文件清理。下次下载时通过MySQL二次去重兜底。

## 可复用经验

### 适用场景
- **下载→上传流水线**：任何"获取→处理→存储"的三阶段流水线
- **高吞吐数据库写入**：日志收集、数据采集、消息消费等大量INSERT场景
- **失败重试编排**：需要优先重试失败任务的异步处理系统

### 设计要点
1. **优先级队列**：重试任务priority=1排在新任务priority=10前面，避免饿死
2. **双触发flush**：条数满(50条) OR 定时(10秒)，两个条件满足其一即flush
3. **try-finally释放槽位**：无论成功失败都必须释放，否则死锁
4. **失败数据回填缓冲区**：批量INSERT失败不丢数据，重新加入缓冲区等下次flush
5. **降级策略**：队列满时同步处理，不丢弃任务
