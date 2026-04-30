---
title: PDF-10TB 断点续传下载与OBS分片上传
category: 项目经验
direction: AI项目
project: PDF-10TB
tags:
  - 断点续传
  - Range请求
  - 华为云OBS
  - 分片上传
  - MD5校验
  - 文件清理
scenes:
  - 大文件下载断点续传
  - 不稳定网络环境下载恢复
  - 大文件上传对象存储
  - 上传后自动清理本地文件
pitfalls:
  - Range请求服务器不支持
  - 分片上传中断残留清理
  - 文件大小校验失败
related:
  - type: 同源模式
    doc: 项目经验/AI项目/youtube-TOS分片上传断点续传
    note: 都是分片上传，本文用华为云OBS，对方用火山云TOS
capabilities:
  - HTTP Range断点续传
  - 进度回调实时监控
  - MD5完整性校验
  - OBS分片上传
  - 延迟文件清理
created: 2025-06-13
complexity: ⭐⭐⭐
---

# PDF-10TB 断点续传下载与OBS分片上传

## 业务背景

### 下载场景
- PDF文件大小从几KB到几百MB不等
- 网络不稳定，下载可能中断
- 需要从中断位置继续下载，避免重头开始

### 上传场景
- 下载完成的文件需上传至华为云OBS
- 大文件（>5MB）需要分片上传
- 上传成功后需清理本地文件释放磁盘

## 断点续传下载

### 核心原理

HTTP协议的`Range`头允许请求文件的部分内容：

```
请求头: Range: bytes=1000-
响应头: Content-Range: bytes 1000-9999/10000
响应码: 206 Partial Content
```

### 实现代码

```python
def download_file(self, task_id: str, url: str, local_path: str,
                  progress_callback: Optional[Callable] = None) -> Dict:
    """下载文件，支持断点续传"""
    result = {
        'task_id': task_id,
        'success': False,
        'file_size': 0,
        'file_md5': None,
        'error_message': None
    }
    
    try:
        # 1. 检查本地已下载大小
        downloaded_size = 0
        if os.path.exists(local_path):
            downloaded_size = os.path.getsize(local_path)
            logger.info(f"检测到已下载 {downloaded_size} 字节，尝试断点续传")
        
        # 2. 构建请求头
        headers = {
            'User-Agent': 'Mozilla/5.0...',
            'Accept': '*/*'
        }
        
        # 设置Range头实现断点续传
        if downloaded_size > 0:
            headers['Range'] = f'bytes={downloaded_size}-'
        
        # 3. 发送请求
        response = self.session.get(
            url,
            headers=headers,
            stream=True,  # 流式下载
            timeout=settings.network.timeout
        )
        
        # 4. 处理响应
        if response.status_code == 416:
            # Range Not Satisfiable - 文件已下载完成
            logger.info(f"文件已完整下载: {local_path}")
            result['success'] = True
            result['file_size'] = downloaded_size
            return result
        
        response.raise_for_status()
        
        # 5. 确定写入模式
        if response.status_code == 206:
            # 206 = 部分内容，支持断点续传
            mode = 'ab'  # 追加模式
            logger.info("服务器支持断点续传，追加写入")
        else:
            # 200 = 完整内容，需要重新下载
            mode = 'wb'  # 覆盖模式
            downloaded_size = 0
            logger.info("服务器不支持断点续传，重新下载")
        
        # 6. 获取总大小
        content_length = response.headers.get('Content-Length')
        if content_length:
            total_size = downloaded_size + int(content_length)
        else:
            total_size = 0  # 未知大小
        
        # 7. 流式写入
        with open(local_path, mode) as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded_size += len(chunk)
                    
                    # 进度回调
                    if progress_callback and total_size > 0:
                        progress = (downloaded_size / total_size) * 100
                        progress_callback(task_id, progress, downloaded_size)
        
        # 8. 完成
        result['success'] = True
        result['file_size'] = downloaded_size
        
    except Exception as e:
        result['error_message'] = str(e)
        logger.error(f"下载失败: {task_id} - {e}")
    
    return result
```

### 进度跟踪器

```python
@dataclass
class ProgressInfo:
    """进度信息"""
    task_id: str
    total_size: int
    downloaded_size: int
    progress_percent: float
    start_time: float
    last_update_time: float
    estimated_remaining_time: float = 0.0

class ProgressTracker:
    """进度跟踪器 - 支持多任务并行监控"""
    
    def __init__(self):
        self.progress_data: Dict[str, ProgressInfo] = {}
        self._lock = threading.Lock()
    
    def start_tracking(self, task_id: str, total_size: int):
        """开始跟踪任务进度"""
        with self._lock:
            self.progress_data[task_id] = ProgressInfo(
                task_id=task_id,
                total_size=total_size,
                downloaded_size=0,
                progress_percent=0.0,
                start_time=time.time(),
                last_update_time=time.time()
            )
            # 同步到Redis
            self._sync_to_redis(self.progress_data[task_id])
    
    def update_progress(self, task_id: str, downloaded_size: int):
        """更新下载进度"""
        with self._lock:
            if task_id not in self.progress_data:
                return
            
            info = self.progress_data[task_id]
            info.downloaded_size = downloaded_size
            info.last_update_time = time.time()
            
            # 计算进度百分比
            if info.total_size > 0:
                info.progress_percent = (downloaded_size / info.total_size) * 100
            
            # 估算剩余时间
            elapsed = info.last_update_time - info.start_time
            if elapsed > 0 and info.progress_percent > 0:
                total_estimated = elapsed * (100 / info.progress_percent)
                info.estimated_remaining_time = total_estimated - elapsed
            
            self._sync_to_redis(info)
    
    def _sync_to_redis(self, info: ProgressInfo):
        """同步进度到Redis"""
        key = f"pdf:progress:{info.task_id}"
        redis_client.hset(key, info.to_dict())
        redis_client.expire(key, 3600)  # 1小时过期
```

### MD5完整性校验

```python
def _calculate_md5(self, file_path: str) -> str:
    """计算文件MD5值"""
    hash_md5 = hashlib.md5()
    with open(file_path, 'rb') as f:
        # 分块读取，避免大文件内存溢出
        for chunk in iter(lambda: f.read(8192), b''):
            hash_md5.update(chunk)
    return hash_md5.hexdigest()

def _verify_download(self, local_path: str, expected_size: int = None) -> bool:
    """验证下载文件完整性"""
    if not os.path.exists(local_path):
        return False
    
    actual_size = os.path.getsize(local_path)
    
    # 大小校验
    if expected_size and actual_size != expected_size:
        logger.error(f"文件大小不匹配: 期望{expected_size}, 实际{actual_size}")
        return False
    
    # PDF签名校验
    with open(local_path, 'rb') as f:
        header = f.read(4)
        if header != b'%PDF':
            logger.error("文件不是有效的PDF格式")
            return False
    
    return True
```

## OBS分片上传

### 配置参数

```python
# OBS配置
obs_config = {
    'access_key_id': 'xxx',
    'secret_access_key': 'xxx',
    'server': 'obs.cn-north-4.myhuaweicloud.com',
    'bucket_name': 'pdf-storage-bucket',
    'multipart_threshold': 5 * 1024 * 1024,  # 5MB以上使用分片上传
    'chunk_size': 5 * 1024 * 1024,            # 分片大小5MB
    'max_concurrency': 4                       # 并发上传分片数
}
```

### 上传逻辑

```python
class OBSClient:
    def __init__(self):
        self.client = ObsClient(
            access_key_id=settings.obs.access_key_id,
            secret_access_key=settings.obs.secret_access_key,
            server=settings.obs.server
        )
        self._lock = threading.Lock()  # OBS客户端线程安全锁
    
    def upload_file(self, local_path: str, obs_path: str,
                    progress_callback: Optional[Callable] = None) -> Dict:
        """上传文件（自动选择简单上传或分片上传）"""
        file_size = os.path.getsize(local_path)
        
        if file_size >= settings.obs.multipart_threshold:
            return self.upload_multipart(local_path, obs_path, progress_callback)
        else:
            return self.upload_simple(local_path, obs_path, progress_callback)
    
    def upload_simple(self, local_path: str, obs_path: str,
                      progress_callback: Optional[Callable] = None) -> Dict:
        """简单上传（小文件）"""
        result = {'success': False, 'obs_path': obs_path}
        
        try:
            with self._lock:
                resp = self.client.putFile(
                    settings.obs.bucket_name,
                    obs_path,
                    local_path
                )
            
            if resp.status < 300:
                result['success'] = True
                result['etag'] = resp.body.etag
            else:
                result['error'] = f"上传失败: {resp.status}"
                
        except Exception as e:
            result['error'] = str(e)
        
        return result
    
    def upload_multipart(self, local_path: str, obs_path: str,
                         progress_callback: Optional[Callable] = None) -> Dict:
        """分片上传（大文件）"""
        result = {'success': False, 'obs_path': obs_path}
        upload_id = None
        
        try:
            file_size = os.path.getsize(local_path)
            chunk_size = settings.obs.chunk_size
            
            # 1. 初始化分片上传
            with self._lock:
                init_resp = self.client.initiateMultipartUpload(
                    settings.obs.bucket_name,
                    obs_path
                )
            
            if init_resp.status >= 300:
                result['error'] = f"初始化分片上传失败: {init_resp.status}"
                return result
            
            upload_id = init_resp.body.uploadId
            logger.info(f"初始化分片上传成功, uploadId: {upload_id}")
            
            # 2. 上传分片
            parts = []
            uploaded_bytes = 0
            
            with open(local_path, 'rb') as f:
                part_number = 1
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    
                    with self._lock:
                        part_resp = self.client.uploadPart(
                            settings.obs.bucket_name,
                            obs_path,
                            part_number,
                            upload_id,
                            chunk
                        )
                    
                    if part_resp.status >= 300:
                        raise Exception(f"分片{part_number}上传失败: {part_resp.status}")
                    
                    parts.append({
                        'partNum': part_number,
                        'etag': part_resp.body.etag
                    })
                    
                    uploaded_bytes += len(chunk)
                    part_number += 1
                    
                    # 进度回调
                    if progress_callback:
                        progress = (uploaded_bytes / file_size) * 100
                        progress_callback(uploaded_bytes, file_size)
                    
                    logger.debug(f"分片{part_number-1}上传完成, 进度: {progress:.1f}%")
            
            # 3. 合并分片
            with self._lock:
                complete_resp = self.client.completeMultipartUpload(
                    settings.obs.bucket_name,
                    obs_path,
                    upload_id,
                    CompleteMultipartUploadRequest(parts)
                )
            
            if complete_resp.status < 300:
                result['success'] = True
                result['etag'] = complete_resp.body.etag
                logger.info(f"分片上传完成: {obs_path}")
            else:
                result['error'] = f"合并分片失败: {complete_resp.status}"
                
        except Exception as e:
            result['error'] = str(e)
            logger.error(f"分片上传异常: {e}")
            
            # 取消分片上传，清理残留
            if upload_id:
                try:
                    self.client.abortMultipartUpload(
                        settings.obs.bucket_name,
                        obs_path,
                        upload_id
                    )
                    logger.info(f"已取消分片上传并清理: {upload_id}")
                except Exception as abort_error:
                    logger.error(f"取消分片上传失败: {abort_error}")
        
        return result
```

### 上传验证

```python
def get_object_info(self, obs_path: str) -> Dict:
    """获取OBS对象信息"""
    try:
        with self._lock:
            resp = self.client.getObjectMetadata(
                settings.obs.bucket_name,
                obs_path
            )
        
        if resp.status < 300:
            return {
                'exists': True,
                'size': int(resp.body.contentLength),
                'etag': resp.body.etag,
                'last_modified': resp.body.lastModified
            }
        else:
            return {'exists': False}
            
    except Exception as e:
        logger.error(f"获取对象信息失败: {e}")
        return {'exists': False, 'error': str(e)}

def _verify_upload(self, obs_path: str, expected_size: int) -> bool:
    """验证上传结果"""
    obj_info = self.obs_client.get_object_info(obs_path)
    
    if not obj_info['exists']:
        logger.error(f"上传验证失败: 对象不存在 - {obs_path}")
        return False
    
    if obj_info['size'] != expected_size:
        logger.error(f"上传验证失败: 大小不匹配 - 期望{expected_size}, 实际{obj_info['size']}")
        return False
    
    return True
```

## 延迟文件清理

```python
class FileCleaner:
    """文件清理器 - 支持延迟清理"""
    
    def __init__(self):
        self.cleanup_tasks = []  # 待清理队列
        self._lock = threading.Lock()
        self._running = True
        
        # 启动清理线程
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_worker,
            daemon=True
        )
        self._cleanup_thread.start()
    
    def schedule_cleanup(self, file_path: str, delay: int = 60):
        """安排延迟清理（默认60秒后清理）"""
        cleanup_time = time.time() + delay
        
        with self._lock:
            self.cleanup_tasks.append({
                'file_path': file_path,
                'cleanup_time': cleanup_time
            })
        
        logger.debug(f"安排清理文件: {file_path}, 延迟{delay}秒")
    
    def _cleanup_worker(self):
        """清理工作线程"""
        while self._running:
            try:
                current_time = time.time()
                ready_tasks = []
                
                with self._lock:
                    remaining = []
                    for task in self.cleanup_tasks:
                        if task['cleanup_time'] <= current_time:
                            ready_tasks.append(task)
                        else:
                            remaining.append(task)
                    self.cleanup_tasks = remaining
                
                # 执行清理
                for task in ready_tasks:
                    self._delete_file(task['file_path'])
                
                time.sleep(10)  # 每10秒检查一次
                
            except Exception as e:
                logger.error(f"清理线程异常: {e}")
                time.sleep(30)
    
    def _delete_file(self, file_path: str):
        """删除文件"""
        try:
            if os.path.exists(file_path):
                file_size = os.path.getsize(file_path)
                os.remove(file_path)
                logger.info(f"文件清理成功: {file_path}, 释放{file_size}字节")
        except Exception as e:
            logger.error(f"文件清理失败: {file_path} - {e}")
```

## 遇到的问题与解决

### 1. Range请求服务器不支持

**现象**：设置了Range头但返回200而非206

**解决**：检查响应码决定写入模式
```python
if response.status_code == 206:
    mode = 'ab'  # 追加
else:
    mode = 'wb'  # 覆盖
    downloaded_size = 0  # 重置计数
```

### 2. 分片上传中断残留

**现象**：上传中断后，OBS中残留未合并的分片，占用空间

**解决**：异常时调用`abortMultipartUpload`清理
```python
except Exception as e:
    if upload_id:
        self.client.abortMultipartUpload(bucket, obs_path, upload_id)
    raise
```

### 3. 大文件MD5计算内存溢出

**现象**：计算100MB以上文件的MD5时内存暴涨

**解决**：分块读取计算
```python
for chunk in iter(lambda: f.read(8192), b''):
    hash_md5.update(chunk)
```

## 适用场景

1. **大文件下载**：网络不稳定环境下的文件下载
2. **对象存储上传**：华为云OBS、阿里云OSS、AWS S3等
3. **文件迁移系统**：需要下载+上传+清理的流水线

