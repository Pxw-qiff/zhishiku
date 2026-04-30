---
title: YouTube-10TB - 火山云TOS分片上传与断点续传
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - TOS
  - 分片上传
  - 断点续传
  - 会话保活
  - 指数退避
  - 对象池
scenes:
  - 大文件上传到对象存储需要断点续传和会话保活
  - 网络不稳定环境下的高可靠上传
  - 上传到一半断了下次能接着传吗
pitfalls:
  - uploadId过期导致分片上传失败
  - 代理环境变量干扰TOS直连
  - 分片编号错位
  - 会话心跳连续失败
related:
  - type: 上下游
    doc: 项目经验/AI项目/youtube-异步上传队列批量写入
    note: 本文是TOS客户端层实现，对方是上传任务调度层
  - type: 互补方案
    doc: 项目经验/AI项目/youtube-多维资源监控动态并发
    note: 上传并发由动态并发控制器的DynamicSlotManager管理
capabilities:
  - TOS分片上传+断点续传完整方案
  - 会话心跳保活机制
  - 代理隔离上下文管理器
  - 分片级指数退避重试
created: 2025-06-13
complexity: ⭐⭐⭐
---
# YouTube-10TB - 火山云TOS分片上传与断点续传

## 背景与问题

### 业务场景
每天10TB视频需要上传到火山云TOS对象存储。单个视频文件50MB~5GB不等，网络环境通过代理访问YouTube但需要直连TOS。20台服务器并发上传。

### 核心问题
1. **大文件上传中断**：5GB视频上传到80%时网络断开，需要从头重传，浪费4GB流量和时间
2. **上传会话过期**：TOS分片上传的uploadId有有效期，长时间不活动会被清理
3. **代理干扰直连**：系统级代理环境变量(HTTP_PROXY)会拦截TOS请求，导致上传失败
4. **分片失败雪崩**：网络抖动时多个分片同时重试，瞬时流量暴增

## 方案设计

### EnhancedTOSClient 四大能力

```
EnhancedTOSClient
  ├── MultipartProgressManager   # 分片上传进度持久化（断点续传）
  ├── SessionHeartbeat           # uploadId会话保活（心跳线程）
  ├── PartRetryManager           # 分片级指数退避重试
  └── ProxyIsolationContext      # 代理隔离上下文管理器
  
外部依赖：
  └── TOSClientPool              # TOS客户端对象池（连接复用）
```

## 实现过程

### 1. 分片上传+断点续传

通过 `MultipartProgressManager` 将上传进度持久化到JSON文件，中断后可恢复：

```python
class MultipartProgressManager:
    """分片上传进度管理器 - 持久化到JSON文件"""
    
    def save_progress(self, object_key, upload_id, completed_parts, total_parts):
        """保存当前上传进度"""
        progress = {
            'object_key': object_key,
            'upload_id': upload_id,
            'completed_parts': completed_parts,  # [{part_number, etag, size}]
            'total_parts': total_parts,
            'updated_at': datetime.now().isoformat()
        }
        progress_file = self._get_progress_file(object_key)
        with open(progress_file, 'w') as f:
            json.dump(progress, f)
    
    def load_progress(self, object_key):
        """加载已保存的上传进度（断点续传入口）"""
        progress_file = self._get_progress_file(object_key)
        if os.path.exists(progress_file):
            with open(progress_file, 'r') as f:
                return json.load(f)
        return None
    
    def clear_progress(self, object_key):
        """上传完成后清理进度文件"""
        progress_file = self._get_progress_file(object_key)
        if os.path.exists(progress_file):
            os.remove(progress_file)
```

分片上传主流程：

```python
class EnhancedTOSClient:
    def upload_file_multipart(self, file_path, object_key):
        """分片上传（支持断点续传）"""
        file_size = os.path.getsize(file_path)
        chunk_size = Config.TOS_CHUNK_SIZE  # 30MB
        total_parts = math.ceil(file_size / chunk_size)
        
        # 第1步：检查是否有已保存的进度（断点续传）
        saved_progress = self.progress_manager.load_progress(object_key)
        if saved_progress:
            upload_id = saved_progress['upload_id']
            completed_parts = saved_progress['completed_parts']
            # 验证uploadId是否仍然有效
            if self._validate_upload_id(upload_id, object_key):
                logger.info(f"断点续传：已完成 {len(completed_parts)}/{total_parts} 分片")
            else:
                saved_progress = None  # uploadId失效，重新开始
        
        # 第2步：创建新的上传会话（或复用已有）
        if not saved_progress:
            upload_id = self._create_multipart_upload(object_key)
            completed_parts = []
        
        # 第3步：启动会话心跳保活
        heartbeat = SessionHeartbeat(self.client, object_key, upload_id)
        heartbeat.start()
        
        try:
            # 第4步：逐分片上传（跳过已完成的）
            completed_numbers = {p['part_number'] for p in completed_parts}
            
            with open(file_path, 'rb') as f:
                for part_num in range(1, total_parts + 1):
                    if part_num in completed_numbers:
                        f.seek(chunk_size)  # 跳过已完成分片
                        continue
                    
                    chunk_data = f.read(chunk_size)
                    # 使用PartRetryManager上传（带指数退避重试）
                    etag = self.retry_manager.upload_part_with_retry(
                        upload_id, object_key, part_num, chunk_data
                    )
                    completed_parts.append({
                        'part_number': part_num, 'etag': etag
                    })
                    
                    # 每完成一个分片就保存进度
                    self.progress_manager.save_progress(
                        object_key, upload_id, completed_parts, total_parts
                    )
            
            # 第5步：合并分片
            self._complete_multipart_upload(upload_id, object_key, completed_parts)
            self.progress_manager.clear_progress(object_key)
            
        finally:
            heartbeat.stop()
```

### 2. 会话心跳保活

```python
class SessionHeartbeat:
    """uploadId会话保活 - 后台线程定期发送心跳"""
    
    def __init__(self, client, object_key, upload_id):
        self.client = client
        self.object_key = object_key
        self.upload_id = upload_id
        self.interval = 180  # 每3分钟一次心跳
        self.max_failures = 3  # 连续失败3次停止
        self._running = False
        self._thread = None
    
    def _heartbeat_loop(self):
        """心跳循环 - 用list_parts探活"""
        failures = 0
        while self._running:
            try:
                # 用list_parts代替空操作，验证uploadId仍然有效
                self.client.list_parts(self.object_key, self.upload_id)
                failures = 0  # 成功则重置失败计数
            except Exception as e:
                failures += 1
                if 'NoSuchUpload' in str(e):
                    # uploadId已被TOS清理，无法恢复
                    logger.error(f"uploadId已失效: {self.upload_id}")
                    break
                if failures >= self.max_failures:
                    logger.error(f"心跳连续失败{failures}次，停止保活")
                    break
            
            time.sleep(self.interval)
```

### 3. 分片级指数退避重试

```python
class PartRetryManager:
    """分片上传重试管理器 - 指数退避"""
    
    def upload_part_with_retry(self, upload_id, object_key, part_number, data, max_retries=5):
        """带指数退避的分片上传"""
        for attempt in range(max_retries):
            try:
                result = self.client.upload_part(
                    bucket=self.bucket, key=object_key,
                    upload_id=upload_id, part_number=part_number,
                    content=data
                )
                return result.etag
            except Exception as e:
                if 'NoSuchUpload' in str(e):
                    raise  # uploadId失效不可重试，直接抛出
                
                # 指数退避：2^attempt秒 + 随机抖动
                delay = min(2 ** attempt + random.uniform(0, 1), 60)
                logger.warning(f"分片{part_number}上传失败(第{attempt+1}次)，{delay:.1f}秒后重试")
                time.sleep(delay)
        
        raise Exception(f"分片{part_number}上传失败，已重试{max_retries}次")
```

### 4. 代理隔离上下文管理器

系统设置了HTTP_PROXY用于访问YouTube，但TOS需要直连。通过上下文管理器临时清除代理：

```python
class ProxyIsolationContext:
    """代理隔离 - 上传期间临时移除代理环境变量"""
    
    def __enter__(self):
        # 保存当前代理设置
        self.saved_proxies = {}
        for key in ['HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy']:
            if key in os.environ:
                self.saved_proxies[key] = os.environ.pop(key)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        # 恢复代理设置
        for key, value in self.saved_proxies.items():
            os.environ[key] = value
        return False

# 使用方式
with ProxyIsolationContext():
    tos_client.upload_file_multipart(file_path, object_key)
```

### 5. TOS客户端对象池

避免频繁创建/销毁TOS连接：

```python
class TOSClientPool:
    """TOS客户端对象池 - 复用连接"""
    
    def __init__(self, pool_size=5):
        self._pool = queue.Queue(maxsize=pool_size)
        for _ in range(pool_size):
            client = self._create_client()
            self._pool.put(client)
    
    def borrow(self, timeout=30):
        """借出客户端"""
        return self._pool.get(timeout=timeout)
    
    def return_client(self, client):
        """归还客户端"""
        self._pool.put(client)
```

## 遇到的问题与解决

### 问题1：uploadId过期导致断点续传失败
**现象**：进度文件记录了uploadId，但隔天恢复时TOS返回 `NoSuchUpload` 错误。
**解决**：`load_progress` 后增加 `_validate_upload_id` 验证步骤，用 `list_parts` 探测uploadId是否有效。失效则重新创建上传会话。

### 问题2：代理环境变量影响TOS连接
**现象**：服务器设置了全局 `HTTP_PROXY` 用于YouTube访问，导致TOS请求也走代理，返回SSL错误。
**解决**：使用 `ProxyIsolationContext` 上下文管理器，在上传期间临时清除代理环境变量，上传完成后自动恢复。使用 `with` 语句确保异常时也能恢复。

### 问题3：30MB分片大小选择依据
**现象**：初始使用8MB分片，分片数量太多（5GB文件=640个分片），请求次数多、延迟累积严重。
**解决**：调整为30MB分片（`TOS_CHUNK_SIZE=32428800`），5GB文件=170个分片，请求次数减少74%。30MB是在单分片上传时间(~3秒)和重传代价之间的平衡点。

## 可复用经验

### 适用场景
- **大文件上传到任意对象存储**：AWS S3、阿里云OSS、腾讯云COS都支持分片上传
- **长时间上传任务**：视频转码后上传、数据备份、日志归档
- **混合网络环境**：需要代理访问某些服务但直连另一些服务

### 设计要点
1. **每分片保存进度**：不等全部完成，每片完成即持久化，最大限度减少重传
2. **心跳用list_parts**：比空请求更有意义，还能验证分片一致性
3. **代理隔离用上下文管理器**：`with` 语句保证异常路径也能恢复环境变量
4. **对象池复用连接**：避免频繁TCP握手+TLS握手的开销
5. **指数退避+抖动**：`2^attempt + random` 避免多线程同时重试的"惊群"效应
