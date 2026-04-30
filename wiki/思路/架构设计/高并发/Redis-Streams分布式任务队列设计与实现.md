---
title: Redis Streams分布式任务队列设计与实现
tags:
- 架构设计
- Redis
- 分布式
- 任务队列
- 高并发
category: 架构设计
difficulty: 高级
date_created: 2026-04-09
date_modified: 2026-04-09
status: 完成
source: 音视频抓取系统实战项目
author: AI项目经验提取
description: 基于Redis Streams实现的分布式任务队列完整方案，包含消费者组、消息确认、超时接管、批量优化等核心机制
keywords:
- Redis Streams
- 消费者组
- 任务队列
- 分布式系统
- 消息确认
- 超时接管
- 批量ACK
related:
- Redis分级重试队列与Lua原子去重
capabilities:
- Redis数据结构与缓存策略
created: '2026-04-12'
---
# Redis Streams分布式任务队列设计与实现

## 业务背景

音视频抓取系统需要处理大量并发任务：
- **下载任务**：YouTube视频下载，每小时数千个视频
- **上传任务**：多云存储并发上传（Wasabi/TOS/OSS）
- **分布式需求**：多机器部署，负载均衡，断点续传
- **可靠性要求**：任务不丢失，失败重试，超时接管

传统消息队列方案的问题：
- RabbitMQ：部署复杂，资源占用大
- MySQL任务表：高并发下锁竞争严重
- Redis List：无法实现消费者组，消息可能丢失

**选择Redis Streams的原因**：
1. 原生支持消费者组（Consumer Group）
2. 消息持久化，支持消息确认机制
3. 内置超时接管（XAUTOCLAIM）
4. 高性能，支持批量操作
5. 运维简单，基于现有Redis实例

## 核心架构设计

### 队列结构设计

```python
# 队列配置
DOWNLOAD_QUEUE = "download_queue"    # 下载任务队列
UPLOAD_QUEUE = "upload_queue"        # 上传任务队列
GATHER_QUEUE = "gather_queue"        # 链接抓取队列
REDIS_STREAM_GROUP = "worker_group"  # 统一消费者组名
```

### 消息格式标准

```python
# Redis Stream消息字段
{
    'task_data': json.dumps({
        'db_task_id': 12345,           # 数据库任务ID
        'video_id': 67890,             # 视频ID
        'video_url': 'https://...',    # 视频URL
        'batch_id': 100,               # 批次ID
        'machine_id': '192.168.1.100', # 机器ID绑定
        'action': 'download_video',     # 任务类型
        'priority': 2,                  # 优先级
        'retry_count': 0               # 重试次数
    }),
    'task_id': '67890',                # 任务标识
    'task_type': 'video_download',     # 任务类型
    'priority': 2,                     # 优先级字段
    'queued_at': '2026-04-09T13:55:00' # 入队时间
}
```

## 核心实现方案

### 1. 队列管理器设计

```python
class QueueManager:
    def __init__(self):
        self.client = redis_client.client
        self.group_name = settings.REDIS_STREAM_GROUP
        self.download_queue = settings.DOWNLOAD_QUEUE
        self.upload_queue = settings.UPLOAD_QUEUE
        self._init_consumer_groups()
    
    def ensure_stream_group(self, queue_name: str):
        """确保消费者组存在（幂等创建）"""
        try:
            # mkstream=True：自动创建stream
            self.client.xgroup_create(queue_name, self.group_name, 
                                    id='0', mkstream=True)
            logger.info(f"创建消费者组成功: {queue_name}")
        except Exception as e:
            if "BUSYGROUP" in str(e):
                logger.debug(f"消费者组已存在: {queue_name}")
            else:
                logger.error(f"创建消费者组失败: {e}")
```

**关键设计点**：
- **幂等创建**：BUSYGROUP错误仅记录调试日志，不抛异常
- **自动建流**：mkstream=True避免NOSTREAM错误
- **统一组名**：所有队列使用同一消费者组，简化管理

### 2. 批量入队优化

```python
def add_tasks_batch(self, queue_name: str, tasks: List[Dict]) -> List[str]:
    """批量添加任务到队列（pipeline优化）"""
    if not tasks:
        return []
    
    message_ids = []
    try:
        pipe = self.client.pipeline()
        
        for task_data in tasks:
            task_data['queued_at'] = datetime.now().isoformat()
            fields = {
                'task_data': json.dumps(task_data, ensure_ascii=False),
                'task_id': task_data.get('task_id', ''),
                'task_type': task_data.get('task_type', ''),
                'priority': task_data.get('priority', 2)
            }
            pipe.xadd(queue_name, fields)
        
        results = pipe.execute()
        
        for msg_id in results:
            if msg_id:
                msg_id_str = msg_id.decode() if isinstance(msg_id, bytes) else str(msg_id)
                message_ids.append(msg_id_str)
        
        logger.info(f"批量入队成功: queue={queue_name}, count={len(message_ids)}")
        return message_ids
        
    except Exception as e:
        logger.error(f"批量入队失败: {e}")
        return message_ids
```

**性能提升**：
- **Pipeline批处理**：减少网络往返次数
- **批量执行**：500个任务从500次Redis调用降至1次
- **错误隔离**：部分失败不影响整体

### 3. 消息确认与删除机制

```python
def ack_message(self, queue_name: str, message_id: str) -> bool:
    """确认消息处理完成并删除（关键：防止队列膨胀）"""
    try:
        # 步骤1：从pending列表移除
        ack_result = self.client.xack(queue_name, self.group_name, message_id)
        
        # 步骤2：从Stream中删除（确保XLEN正确）
        del_result = self.client.xdel(queue_name, message_id)
        
        logger.debug(f"消息确认并删除: msg_id={message_id}, ack={ack_result}, del={del_result}")
        return bool(ack_result)
    except Exception as e:
        logger.error(f"消息确认失败: {e}")
        return False

def ack_messages_batch(self, queue_name: str, message_ids: List[str]) -> int:
    """批量确认消息（pipeline优化）"""
    if not message_ids:
        return 0
    
    try:
        pipe = self.client.pipeline()
        
        # 批量XACK
        for msg_id in message_ids:
            pipe.xack(queue_name, self.group_name, msg_id)
        
        # 批量XDEL
        for msg_id in message_ids:
            pipe.xdel(queue_name, msg_id)
        
        results = pipe.execute()
        
        # 前半部分是XACK结果
        ack_results = results[:len(message_ids)]
        success_count = sum(1 for r in ack_results if r)
        
        return success_count
        
    except Exception as e:
        logger.error(f"批量确认失败: {e}")
        # 降级到单条处理
        return sum(1 for msg_id in message_ids if self.ack_message(queue_name, msg_id))
```

**关键问题解决**：
- **队列膨胀**：XACK仅移除pending，XDEL才删除消息体
- **XLEN错误**：只XACK会导致XLEN持续增长，影响队列长度判断
- **批量优化**：200次/秒降至20次/秒（减少90%网络往返）

### 4. 超时接管机制

```python
def claim_abandoned_messages(self, queue_name: str, consumer_name: str, 
                           min_idle_time: int = 60000, 
                           filter_machine_id: str = None) -> List[Dict]:
    """接管超时未处理的消息"""
    try:
        # 自动接管空闲超过min_idle_time的消息
        messages = self.client.xautoclaim(
            queue_name,
            self.group_name, 
            consumer_name,
            min_idle_time,        # 60秒超时
            start_id='0-0',
            count=10              # 每次最多接管10条
        )
        
        claimed_messages = []
        if messages and len(messages) >= 2:
            for msg_id, fields in messages[1]:
                if not fields:
                    continue
                
                parsed_message = {
                    'message_id': msg_id.decode() if isinstance(msg_id, bytes) else msg_id,
                    'fields': {k.decode(): v.decode() for k, v in fields.items()},
                    'stream_name': queue_name
                }
                
                # 解析task_data JSON
                if 'task_data' in parsed_message['fields']:
                    try:
                        parsed_message['task_data'] = json.loads(
                            parsed_message['fields']['task_data']
                        )
                    except Exception as e:
                        logger.error(f"接管消息解析失败: {e}")
                        # 解析失败直接确认，避免重复堆积
                        self.ack_message(queue_name, parsed_message['message_id'])
                        continue
                
                # 机器ID过滤（上传任务专用）
                if filter_machine_id:
                    task_machine_id = parsed_message.get('task_data', {}).get('machine_id')
                    if task_machine_id and task_machine_id != filter_machine_id:
                        continue  # 跳过非本机任务
                
                # 检查任务状态，避免重复处理已完成任务
                db_task_id = parsed_message.get('task_data', {}).get('db_task_id')
                if db_task_id and self._is_task_completed(db_task_id):
                    self.ack_message(queue_name, parsed_message['message_id'])
                    continue
                
                claimed_messages.append(parsed_message)
        
        if claimed_messages:
            logger.info(f"接管超时消息: count={len(claimed_messages)}")
        
        return claimed_messages
        
    except Exception as e:
        logger.error(f"接管超时消息失败: {e}")
        return []
```

**超时处理策略**：
- **自动接管**：XAUTOCLAIM自动转移超时消息的所有权
- **机器绑定**：上传任务只接管本机文件，避免跨机器错误
- **状态检查**：避免接管已完成的死任务
- **解析保护**：JSON解析失败立即确认消息

## 任务处理器集成

### 预取缓冲区模型

```python
class TaskProcessor:
    def __init__(self):
        self.consumer_name = f"task_processor_{uuid.uuid4().hex[:8]}"
        self.buffer_size = getattr(settings, 'DOWNLOAD_BUFFER_SIZE', 30)
        self.prefetch_count = getattr(settings, 'DOWNLOAD_PREFETCH_COUNT', 40)
        self.prefetch_threshold = getattr(settings, 'DOWNLOAD_PREFETCH_THRESHOLD', 15)
        
        # 本地任务缓冲队列
        self._task_buffer: queue.Queue = queue.Queue(maxsize=self.buffer_size)
        self._pending_acks: queue.Queue = queue.Queue()
    
    def _prefetch_loop(self):
        """预取线程：维护本地任务储备"""
        while not self._stop_event.is_set():
            current_buffer_size = self._task_buffer.qsize()
            
            # 低于阈值时触发预取
            if current_buffer_size < self.prefetch_threshold:
                fetch_count = self.prefetch_count - current_buffer_size
                
                # 从Redis获取消息
                messages = self._consume_tasks(batch_size=fetch_count)
                
                # 批量查询数据库任务信息（避免N+1查询）
                if messages:
                    self._batch_enrich_task_info(messages)
                
                # 填充本地缓冲
                for message in messages:
                    try:
                        self._task_buffer.put(message, block=False)
                    except queue.Full:
                        # 缓冲区满，停止填充
                        break
            
            time.sleep(1)  # 1秒检查间隔
    
    def _consumer_loop(self):
        """消费线程：处理本地缓冲中的任务"""
        while not self._stop_event.is_set():
            try:
                # 从本地缓冲获取任务（非阻塞）
                message = self._task_buffer.get(block=True, timeout=1.0)
                
                # 提交给线程池执行
                self._submit_task(message)
                
            except queue.Empty:
                # 缓冲区空，等待预取线程填充
                continue
```

**缓冲区优势**：
- **避免空闲**：工作线程始终有任务储备
- **批量优化**：预取线程批量查询数据库
- **网络解耦**：Redis网络延迟不影响任务处理
- **背压控制**：缓冲区满时自动限流

### 批量数据库查询优化

```python
def _batch_enrich_task_info(self, messages: List[Dict]):
    """批量查询数据库任务信息（避免N+1查询）"""
    if not messages:
        return
    
    # 提取所有task_id
    task_ids = []
    video_ids = []
    for msg in messages:
        task_data = msg.get('task_data', {})
        if task_data.get('db_task_id'):
            task_ids.append(task_data['db_task_id'])
        if task_data.get('video_id'):
            video_ids.append(task_data['video_id'])
    
    try:
        with get_db_session_with_retry() as db:
            # 批量查询任务信息
            tasks_map = {}
            if task_ids:
                tasks = db.query(Task).filter(Task.id.in_(task_ids)).all()
                tasks_map = {task.id: task for task in tasks}
            
            # 批量查询视频信息
            videos_map = {}
            if video_ids:
                videos = db.query(Video).filter(Video.id.in_(video_ids)).all()
                videos_map = {video.id: video for video in videos}
            
            # 将查询结果附加到消息
            for msg in messages:
                task_data = msg.get('task_data', {})
                task_id = task_data.get('db_task_id')
                video_id = task_data.get('video_id')
                
                if task_id in tasks_map:
                    msg['db_task'] = tasks_map[task_id]
                if video_id in videos_map:
                    msg['db_video'] = videos_map[video_id]
                    
    except Exception as e:
        logger.error(f"批量查询任务信息失败: {e}")
```

**查询优化效果**：
- **N+1问题解决**：100个任务从101次查询降至2次
- **内存预加载**：任务处理时直接使用缓存对象
- **事务优化**：单次事务完成所有查询

## 队列长度监控与控制

### 准确的队列长度获取

```python
def get_queue_length(self, queue_name: str) -> int:
    """获取队列长度（含重试机制）"""
    max_retries = 3
    retry_delay = 1.0
    
    for attempt in range(max_retries + 1):
        try:
            # XLEN返回Stream中的消息总数
            return self.client.xlen(queue_name)
        except (ConnectionError, TimeoutError) as e:
            if attempt < max_retries:
                wait_time = retry_delay * (2 ** attempt)
                logger.warning(f"Redis连接异常，{wait_time:.1f}秒后重试: {e}")
                time.sleep(wait_time)
                continue
            else:
                logger.error(f"Redis连接重试失败: {e}")
                return 0
        except Exception as e:
            logger.error(f"获取队列长度失败: {e}")
            return 0
    
    return 0
```

### Pending消息监控

```python
def get_pending_summary(self, queue_name: str, count: int = 50) -> Dict[str, Any]:
    """获取未确认消息摘要"""
    summary = {
        "pending": 0,
        "min_id": None,
        "max_id": None, 
        "consumers": [],
        "messages": []
    }
    
    try:
        # 获取pending统计
        info = self.client.xpending(queue_name, self.group_name)
        
        if isinstance(info, dict):
            summary["pending"] = info.get("pending", 0)
            summary["min_id"] = info.get("min")
            summary["max_id"] = info.get("max")
            
            consumers = info.get("consumers", [])
            for c in consumers:
                name = c.get("name")
                summary["consumers"].append({
                    "name": name.decode() if isinstance(name, bytes) else name,
                    "pending": c.get("pending", 0)
                })
        
        # 获取pending消息详情
        if summary["pending"] > 0:
            messages = self.client.xpending_range(
                queue_name, self.group_name,
                min='-', max='+', count=count
            )
            
            for m in messages:
                msg_id = m.get("message_id")
                consumer = m.get("consumer") 
                summary["messages"].append({
                    "message_id": msg_id.decode() if isinstance(msg_id, bytes) else msg_id,
                    "consumer": consumer.decode() if isinstance(consumer, bytes) else consumer,
                    "idle_ms": m.get("time_since_delivered"),
                    "times_delivered": m.get("times_delivered")
                })
        
        return summary
        
    except Exception as e:
        logger.error(f"获取pending摘要失败: {e}")
        return summary
```

## 任务分发器集成

### 队列长度控制

```python
def _scan_and_dispatch(self) -> Dict[str, Any]:
    """扫描数据库并分发任务"""
    # 检查队列长度，防止溢出
    download_queue_length = self.queue_manager.get_queue_length(
        self.queue_manager.download_queue
    )
    
    if download_queue_length >= self.max_queue_length:
        logger.warning(f"下载队列已满: {download_queue_length}/{self.max_queue_length}")
        return {"dispatched": 0, "reason": "queue_full"}
    
    available_slots = self.max_queue_length - download_queue_length
    fetch_limit = min(self.batch_size, available_slots)
    
    with get_db_session_with_retry() as db:
        # 查询待分发视频
        videos = db.query(Video).filter(
            Video.status == Video.STATUS_DISCOVERED
        ).limit(fetch_limit).all()
        
        if not videos:
            return {"dispatched": 0, "reason": "no_videos"}
        
        # 批量创建任务
        tasks_created, redis_messages = self._batch_create_download_tasks(db, videos)
        
        # 批量入队Redis
        message_ids = self.queue_manager.add_download_tasks_batch(redis_messages)
        
        db.commit()
        
        return {
            "dispatched": len(message_ids),
            "queue_length": download_queue_length + len(message_ids)
        }
```

### 批量任务创建

```python
def _batch_create_download_tasks(self, db: Session, videos: List[Video]) -> tuple:
    """批量创建下载任务"""
    tasks_created = []
    redis_messages = []
    
    for video in videos:
        # 创建数据库任务记录
        task = Task(
            task_type=Task.TYPE_VIDEO_DOWNLOAD,
            dedup_key=f"video_download:video:{video.id}",
            payload={
                "video_id": video.id,
                "video_url": video.gather_url,
                "batch_id": video.batch_id,
                "action": "download_video"
            },
            video_id=video.id,
            batch_id=video.batch_id,
            priority=Task.PRIORITY_MEDIUM
        )
        
        db.add(task)
        tasks_created.append(task)
        
        # 更新视频状态
        video.update_status(Video.STATUS_QUEUED)
        
        # 准备Redis消息
        redis_message = {
            "db_task_id": task.id,
            "video_id": video.id,
            "video_url": video.gather_url,
            "batch_id": video.batch_id,
            "machine_id": video.machine_id,
            "task_type": "video_download",
            "action": "download_video",
            "priority": 2
        }
        redis_messages.append(redis_message)
    
    logger.info(f"批量创建任务: {len(tasks_created)}个")
    return tasks_created, redis_messages
```

## 性能指标与监控

### 关键性能数据

| 项目 | 优化前 | 优化后 | 提升倍数 |
|------|--------|--------|----------|
| 任务入队 | 500次/秒 Redis调用 | 1次/秒 pipeline | 500x |
| 任务确认 | 200次/秒 ACK+DEL | 20次/秒 批量 | 10x |
| 数据库查询 | 100任务=101次查询 | 100任务=2次查询 | 50x |
| 队列监控 | 单点故障 | 3次重试+指数退避 | 稳定性+++ |

### 系统容量规划

```python
# 生产环境配置建议
REDIS_STREAM_SETTINGS = {
    # 队列容量控制
    "MAX_QUEUE_LENGTH": 10000,           # 单队列最大长度
    "DISPATCH_BATCH_SIZE": 500,          # 分发批次大小
    
    # 消费者配置  
    "DOWNLOAD_BUFFER_SIZE": 30,          # 本地缓冲大小
    "DOWNLOAD_PREFETCH_COUNT": 40,       # 预取数量
    "DOWNLOAD_PREFETCH_THRESHOLD": 15,   # 预取触发阈值
    
    # 超时控制
    "TASK_LEASE_TIMEOUT": 1800,          # 30分钟任务超时
    "CLAIM_IDLE_TIME": 60000,            # 60秒接管超时
    
    # 批量优化
    "ACK_BATCH_SIZE": 10,                # ACK批次大小
    "ACK_INTERVAL": 2.0,                 # ACK间隔时间
    
    # 重试机制
    "REDIS_MAX_RETRIES": 3,              # Redis重试次数
    "REDIS_RETRY_DELAY": 1.0,            # 重试延迟基数
}
```

### 监控指标

```python
def get_queue_stats(self) -> Dict[str, Any]:
    """获取队列统计信息"""
    stats = {
        'queue_lengths': {
            'download_queue': self.get_queue_length(self.download_queue),
            'upload_queue': self.get_queue_length(self.upload_queue),
            'gather_queue': self.get_queue_length(self.gather_queue)
        },
        'pending_summary': {
            'download_pending': self.get_pending_summary(self.download_queue),
            'upload_pending': self.get_pending_summary(self.upload_queue)
        },
        'consumer_groups': {}
    }
    
    # 获取消费者组信息
    for queue_name in [self.download_queue, self.upload_queue, self.gather_queue]:
        group_info = self.get_consumer_group_info(queue_name)
        if group_info:
            stats['consumer_groups'][queue_name] = group_info
    
    return stats
```

## 部署与运维经验

### 常见问题处理

**1. NOGROUP错误**
```python
# 问题：Redis重启后消费者组丢失
# 解决：启动时自动重建消费者组
def ensure_stream_group(self, queue_name: str):
    try:
        self.client.xgroup_create(queue_name, self.group_name, id='0', mkstream=True)
    except Exception as e:
        if "BUSYGROUP" not in str(e):
            logger.error(f"创建消费者组失败: {e}")
```

**2. 队列膨胀问题**
```python
# 问题：只用XACK不用XDEL导致队列无限增长
# 解决：ACK后立即DEL
def ack_message(self, queue_name: str, message_id: str) -> bool:
    ack_result = self.client.xack(queue_name, self.group_name, message_id)
    del_result = self.client.xdel(queue_name, message_id)  # 关键：删除消息
    return bool(ack_result)
```

**3. 消息解析错误**
```python
# 问题：接管的消息task_data未解析导致处理失败
# 解决：接管时预解析JSON
if 'task_data' in parsed_message['fields']:
    try:
        parsed_message['task_data'] = json.loads(parsed_message['fields']['task_data'])
    except Exception:
        self.ack_message(queue_name, parsed_message['message_id'])  # 解析失败直接确认
        continue
```

### Redis内存优化

```bash
# Redis配置优化
redis.conf:
maxmemory 8gb
maxmemory-policy allkeys-lru
save 900 1
save 300 10
save 60 10000

# Stream配置
stream-node-max-bytes 4096
stream-node-max-entries 100
```

### 监控告警

```python
# 关键监控指标
ALERT_THRESHOLDS = {
    "queue_length_high": 8000,      # 队列长度告警
    "pending_messages_high": 100,   # 未确认消息告警  
    "consumer_lag_high": 300,       # 消费延迟告警（秒）
    "redis_connection_fails": 5,    # Redis连接失败告警
}
```

## 总结

Redis Streams分布式任务队列方案成功解决了音视频抓取系统的核心挑战：

**业务价值**：
- **高可靠性**：消息不丢失，支持崩溃恢复
- **高性能**：批量操作，500x性能提升
- **易运维**：基于Redis，运维成本低
- **可扩展**：支持多机器水平扩展

**关键技术点**：
- 消费者组保证负载均衡和消息不重复
- 批量ACK+DEL解决性能和队列膨胀问题
- 预取缓冲区避免工作线程空闲
- 超时接管机制保证任务最终执行
- 机器ID绑定支持分布式文件处理

**适用场景**：
- 高并发任务处理系统
- 分布式数据处理管道
- 需要可靠性保证的异步任务
- 基于Redis的轻量级消息队列需求

此方案已在生产环境稳定运行，支撑50万小时音视频数据处理，具备完整的可迁移性和复用价值。
