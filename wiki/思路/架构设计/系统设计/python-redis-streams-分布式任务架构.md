---
title: Python-Redis-Streams-分布式任务处理架构
category: 架构设计
direction: 系统设计
tags:
  - Redis-Streams
  - 分布式任务
  - 消息队列
  - 任务调度
created: 2026-04-09
complexity: ⭐⭐⭐
related:
  - Redis-Streams-可靠消息队列实现
capabilities:
  - 分布式任务调度与负载均衡
---

# Python-Redis-Streams-分布式任务处理架构

## 背景与问题

在音视频批量处理系统中，需要处理大量的下载、上传任务，面临以下挑战：

- **高并发需求**：需同时处理成千上万个视频任务
- **可靠性要求**：任务不能丢失，失败需要重试
- **水平扩展**：支持多机器分布式处理
- **状态一致性**：任务状态与数据库状态保持同步

传统的轮询数据库方案存在性能瓶颈，RabbitMQ/Kafka等重型消息队列过于复杂。

## 方案设计

### 核心架构

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   任务分发器     │    │   下载处理器     │    │   上传处理器     │
│ TaskDispatcher  │    │ TaskProcessor   │    │ UploadProcessor │
└─────────────────┘    └─────────────────┘    └─────────────────┘
         │                       │                       │
         │ 扫描DB创建任务          │ 消费下载任务           │ 消费上传任务
         ▼                       ▼                       ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Redis Streams 任务队列                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │download_queue│  │upload_queue │  │gather_queue │              │
│  └─────────────┘  └─────────────┘  └─────────────┘              │
└─────────────────────────────────────────────────────────────────┘
         │                       │                       │
         ▼                       ▼                       ▼
┌─────────────────────────────────────────────────────────────────┐
│                       MySQL 状态存储                            │
│     videos表(状态)     tasks表(任务记录)    batches表(批次)      │
└─────────────────────────────────────────────────────────────────┘
```

### 分层职责

1. **任务分发层**：定时扫描数据库，创建任务到队列
2. **任务执行层**：消费队列任务，并发执行业务逻辑
3. **状态持久层**：MySQL存储状态，Redis提供队列能力
4. **监控管理层**：API接口控制启停，查询统计信息

## 关键实现

### 1. 任务分发器设计

```python
class TaskDispatcher:
    def __init__(self):
        self._running = False
        self._thread = None
        self._stop_event = threading.Event()
        self.queue_manager = queue_manager
        
    def start(self):
        """启动分发器"""
        with self._lock:
            if self._running:
                return {'success': False, 'message': '已在运行'}
            
            # 检查Redis连接
            queue_lengths = self.queue_manager.get_all_queue_lengths()
            
            # 创建分发线程
            self._thread = threading.Thread(
                target=self._dispatch_loop,
                daemon=True
            )
            self._thread.start()
            self._running = True
    
    def _dispatch_loop(self):
        """分发主循环"""
        while not self._stop_event.is_set():
            try:
                # 1. 扫描待处理视频
                discovered_videos = self._scan_discovered_videos()
                
                # 2. 创建下载任务
                for video in discovered_videos:
                    self._create_download_task(video)
                
                # 3. 扫描已下载视频，创建上传任务
                completed_videos = self._scan_completed_videos()
                for video in completed_videos:
                    self._create_upload_task(video)
                    
            except Exception as e:
                logger.error(f"分发循环异常: {e}")
            
            time.sleep(self.scan_interval)
```

### 2. Redis Streams队列管理

```python
class QueueManager:
    def __init__(self):
        self.client = redis_client.client
        self.group_name = settings.REDIS_STREAM_GROUP
        
        # 初始化消费者组
        self._init_consumer_groups()
    
    def ensure_stream_group(self, queue_name: str):
        """确保消费者组存在（幂等操作）"""
        try:
            self.client.xgroup_create(
                queue_name, self.group_name, 
                id='0', mkstream=True
            )
        except Exception as e:
            if "BUSYGROUP" not in str(e):
                logger.error(f"创建消费者组失败: {e}")
    
    def add_task_to_queue(self, queue_name: str, task_data: dict):
        """添加任务到队列"""
        task_data['queued_at'] = datetime.now().isoformat()
        
        fields = {
            'task_data': json.dumps(task_data, ensure_ascii=False),
            'task_id': task_data.get('task_id', ''),
            'task_type': task_data.get('task_type', ''),
            'priority': task_data.get('priority', 2)
        }
        
        message_id = self.client.xadd(queue_name, fields)
        return message_id
```

### 3. 任务处理器并发控制

```python
class TaskProcessor:
    def __init__(self):
        self.max_workers = getattr(settings, 'DOWNLOAD_MAX_CONCURRENT_WORKERS', 5)
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers)
        self._task_buffer = queue.Queue(maxsize=30)  # 预取缓冲区
        
    def _consume_loop(self):
        """消费主循环"""
        while not self._stop_event.is_set():
            try:
                # 1. 从Redis队列批量拉取任务
                messages = self._fetch_messages_batch()
                
                # 2. 将任务放入本地缓冲区
                for msg in messages:
                    self._task_buffer.put(msg, timeout=1)
                
                # 3. 从缓冲区取任务执行
                while not self._task_buffer.empty():
                    task_msg = self._task_buffer.get(timeout=1)
                    
                    # 提交到线程池异步执行
                    future = self._executor.submit(self._process_task, task_msg)
                    self._active_futures[task_msg['id']] = future
                    
            except Exception as e:
                logger.error(f"消费循环异常: {e}")
```

### 4. 状态一致性保证

```python
def _process_task(self, task_msg):
    """处理单个任务（原子操作）"""
    task_id = task_msg.get('db_task_id')
    
    with get_db_session_with_retry() as session:
        try:
            # 1. 锁定任务状态
            task = session.query(Task).filter_by(id=task_id).first()
            if task.status != Task.STATUS_PENDING:
                return  # 已被其他worker处理
            
            task.status = Task.STATUS_PROCESSING
            task.locked_by = self.consumer_name
            task.started_at = datetime.now()
            session.commit()
            
            # 2. 执行业务逻辑
            result = self.video_downloader.download(video_data)
            
            # 3. 更新状态
            if result['success']:
                task.status = Task.STATUS_SUCCEEDED
                video.status = Video.STATUS_DOWNLOAD_COMPLETED
            else:
                task.status = Task.STATUS_FAILED
                task.last_error = result['error']
            
            session.commit()
            
            # 4. ACK确认队列消息
            self.queue_manager.ack_message(task_msg)
            
        except Exception as e:
            session.rollback()
            logger.error(f"任务处理失败: {e}")
```

## 经验总结

### 架构优势
- **轻量级**：基于Redis Streams，无需额外消息队列组件
- **高性能**：批量拉取+本地缓冲，减少网络往返
- **高可靠**：消费者组+ACK机制，保证消息不丢失
- **可扩展**：支持多机器水平扩展，动态调整并发数

### 关键设计决策
- **Redis Streams vs RabbitMQ**：选择轻量级方案，减少运维复杂度
- **预取缓冲区**：解决高并发场景下的任务分配效率问题  
- **状态双写**：MySQL存储状态，Redis提供队列，各司其职
- **幂等处理**：任务重复投递时的幂等性保证

### 性能调优要点
- **批量操作**：批量拉取消息、批量ACK确认
- **连接池**：合理配置数据库连接池和Redis连接池
- **并发控制**：根据服务器资源调整线程池大小
- **监控告警**：队列长度、处理耗时、失败率监控

## 适用场景

### 最适合的场景
- **批量数据处理**：文件下载、数据同步、报表生成
- **任务编排系统**：多步骤任务的流水线处理
- **中小规模**：日处理量在百万级别以内的系统

### 不适合的场景  
- **超大规模**：需要Kafka等专业消息队列的场景
- **实时性要求极高**：毫秒级响应时间要求
- **复杂路由**：需要复杂消息路由和转换的场景

### 可迁移的模式
- **队列管理器**：QueueManager可直接复用到其他项目
- **预取缓冲区模式**：高并发消费的通用模式
- **状态机设计**：任务状态流转的设计思路
- **分层架构**：分发层、执行层、存储层的职责分离
