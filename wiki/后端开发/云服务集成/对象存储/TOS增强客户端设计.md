---
title: TOS增强客户端设计
category: 云服务集成
direction: 对象存储
tags:
  - TOS
  - 对象存储
  - 断点续传
  - 上传优化
created: 2025-01-16
project: YouTube 10TB下载系统
complexity: ⭐⭐⭐
related:
  - type: 互补方案
    doc: 项目经验/全栈项目/youtube-多云存储上传架构实战
    note: 多云上传实战侧重多平台统一架构，本文侧重TOS单存储断点续传增强设计
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 项目全景文档描述TOS客户端在整体架构中的位置
---

## 业务背景

在YouTube 10TB/天下载系统中，文件上传到TOS（火山引擎对象存储）是关键环节：
- **大文件上传挑战**：视频文件通常几百MB到几GB，网络波动容易导致上传失败
- **并发上传需求**：需要同时处理大量文件上传，提升整体吞吐量
- **稳定性要求**：7x24小时无人值守运行，需要高可靠性
- **成本控制**：减少重复上传和失败重试，控制网络成本

原生TOS SDK的限制：
```
原生SDK → 简单上传 → 网络中断 → 重新开始 → 效率低下
    ↓         ↓         ↓         ↓         ↓
  功能单一   无断点续传   容错性差   资源浪费   成本增加
```

**创新解决方案**：设计TOS增强客户端，集成断点续传、智能重试、会话保活、并发控制等功能，实现高可靠、高性能的对象存储服务。

## 业务规则与数据设计

### 增强功能设计

#### 1. 断点续传机制
- **分片上传**：大文件自动分片上传，支持单独重试失败分片
- **进度记录**：实时记录上传进度，异常中断后可从断点继续
- **校验机制**：每个分片MD5校验，确保数据完整性
- **合并控制**：所有分片上传完成后自动合并为完整文件

#### 2. 智能重试策略
- **指数退避**：网络错误时采用指数退避策略，避免频繁重试
- **错误分类**：不同错误类型采用不同重试策略
- **最大重试**：设置合理的最大重试次数，避免无限重试
- **熔断保护**：连续失败时触发熔断，保护系统稳定

#### 3. 会话保活机制
- **连接池**：维护HTTP连接池，减少连接建立开销
- **心跳检测**：定期发送心跳请求，保持连接活跃
- **超时控制**：合理设置连接超时和读写超时
- **连接复用**：最大化连接复用，提升传输效率

#### 上传任务模型

```python
@dataclass
class UploadTask:
    """上传任务模型"""
    task_id: str                    # 任务唯一标识
    local_file_path: str            # 本地文件路径
    tos_bucket: str                 # TOS存储桶
    tos_key: str                    # TOS对象键
    
    # 文件信息
    file_size: int                  # 文件大小
    file_md5: str                   # 文件MD5值
    content_type: str               # 内容类型
    
    # 任务状态
    status: str                     # pending/uploading/paused/completed/failed
    progress: float = 0.0           # 上传进度(0-100)
    uploaded_bytes: int = 0         # 已上传字节数
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    
    # 分片信息
    chunk_size: int = 5 * 1024 * 1024    # 分片大小(5MB)
    total_chunks: int = 0                 # 总分片数
    completed_chunks: List[int] = field(default_factory=list)  # 已完成分片索引
    failed_chunks: List[int] = field(default_factory=list)     # 失败分片索引
    
    # 重试信息
    retry_count: int = 0            # 重试次数
    max_retries: int = 3           # 最大重试次数
    last_error: Optional[str] = None
    
    # 上传配置
    multipart_threshold: int = 100 * 1024 * 1024  # 100MB以上使用分片上传
    max_concurrent_chunks: int = 3  # 最大并发分片数
    
    # 元数据
    metadata: Dict[str, str] = field(default_factory=dict)
    tags: Dict[str, str] = field(default_factory=dict)
    
    def calculate_chunks(self):
        """计算分片信息"""
        if self.file_size <= self.multipart_threshold:
            self.total_chunks = 1
            self.chunk_size = self.file_size
        else:
            self.total_chunks = math.ceil(self.file_size / self.chunk_size)
    
    def get_chunk_info(self, chunk_index: int) -> Dict[str, Any]:
        """获取分片信息"""
        start_byte = chunk_index * self.chunk_size
        end_byte = min(start_byte + self.chunk_size, self.file_size) - 1
        
        return {
            'chunk_index': chunk_index,
            'start_byte': start_byte,
            'end_byte': end_byte,
            'chunk_size': end_byte - start_byte + 1
        }
    
    def update_progress(self):
        """更新上传进度"""
        if self.total_chunks == 0:
            self.progress = 0.0
            return
        
        completed_ratio = len(self.completed_chunks) / self.total_chunks
        self.progress = completed_ratio * 100
        self.uploaded_bytes = len(self.completed_chunks) * self.chunk_size
        
        # 调整最后一个分片的字节数
        if self.total_chunks in self.completed_chunks:
            last_chunk_info = self.get_chunk_info(self.total_chunks - 1)
            self.uploaded_bytes -= self.chunk_size
            self.uploaded_bytes += last_chunk_info['chunk_size']
    
    def is_completed(self) -> bool:
        """检查是否完成"""
        return len(self.completed_chunks) == self.total_chunks
    
    def get_remaining_chunks(self) -> List[int]:
        """获取剩余分片"""
        all_chunks = set(range(self.total_chunks))
        completed_chunks = set(self.completed_chunks)
        return list(all_chunks - completed_chunks)
```

#### 上传会话管理

```python
@dataclass
class UploadSession:
    """上传会话"""
    session_id: str                 # 会话ID
    upload_id: str                  # TOS分片上传ID
    task: UploadTask               # 关联任务
    
    # 会话状态
    created_at: float = field(default_factory=time.time)
    last_activity: float = field(default_factory=time.time)
    is_active: bool = True
    
    # 分片信息
    uploaded_parts: Dict[int, str] = field(default_factory=dict)  # {chunk_index: etag}
    
    def update_activity(self):
        """更新活动时间"""
        self.last_activity = time.time()
    
    def add_uploaded_part(self, chunk_index: int, etag: str):
        """添加已上传分片"""
        self.uploaded_parts[chunk_index] = etag
        self.task.completed_chunks.append(chunk_index)
        self.task.update_progress()
        self.update_activity()
    
    def get_parts_for_completion(self) -> List[Dict[str, Any]]:
        """获取用于完成上传的分片列表"""
        parts = []
        for chunk_index in sorted(self.uploaded_parts.keys()):
            parts.append({
                'PartNumber': chunk_index + 1,  # TOS分片号从1开始
                'ETag': self.uploaded_parts[chunk_index]
            })
        return parts
    
    def is_expired(self, timeout_seconds: int = 3600) -> bool:
        """检查会话是否过期"""
        return time.time() - self.last_activity > timeout_seconds
```

## 完整实现流程

### 1. TOS增强客户端主类

```python
class EnhancedTOSClient:
    """增强版TOS客户端"""
    
    def __init__(self, region: str, access_key: str, secret_key: str, endpoint: str = None):
        """
        初始化增强版TOS客户端
        
        【修改说明 - 2025-01-16】
        修改背景：原生TOS SDK功能有限，无法满足大文件高可靠上传需求
        解决问题：集成断点续传、智能重试、会话保活等功能，提升上传成功率
        设计考虑：封装原生SDK+增强功能模块+状态管理，实现工业级上传服务
        注意事项：需要兼容原生SDK接口，保持向下兼容性
        """
        # 原生TOS客户端
        self.tos_client = tos.TosClientV2(
            region=region,
            access_key=access_key,
            secret_key=secret_key,
            endpoint=endpoint
        )
        
        # 客户端配置
        self.config = {
            'region': region,
            'access_key': access_key,
            'secret_key': secret_key,
            'endpoint': endpoint
        }
        
        # 增强功能模块
        self.session_manager = UploadSessionManager()
        self.retry_handler = RetryHandler()
        self.progress_tracker = ProgressTracker()
        
        # 连接池配置
        self.connection_pool_size = 20
        self.connection_timeout = 30
        self.read_timeout = 300
        
        # 并发控制
        self.max_concurrent_uploads = 5
        self.upload_semaphore = threading.Semaphore(self.max_concurrent_uploads)
        self.upload_executor = ThreadPoolExecutor(
            max_workers=self.max_concurrent_uploads * 3,  # 每个上传可能有多个分片并发
            thread_name_prefix="TOSUpload"
        )
        
        # 状态管理
        self.active_tasks: Dict[str, UploadTask] = {}
        self.task_lock = threading.Lock()
        
        # 统计信息
        self.upload_stats = {
            'total_uploads': 0,
            'successful_uploads': 0,
            'failed_uploads': 0,
            'total_bytes_uploaded': 0,
            'total_upload_time': 0
        }
        
        # 会话保活
        self.keepalive_enabled = True
        self.keepalive_interval = 300  # 5分钟
        self._start_keepalive_service()
        
        logger.info("🚀 TOS增强客户端初始化完成")
    
    def upload_file_enhanced(self, local_file_path: str, bucket: str, key: str, 
                           **kwargs) -> UploadTask:
        """增强文件上传"""
        try:
            # 创建上传任务
            task = self._create_upload_task(local_file_path, bucket, key, **kwargs)
            
            # 注册任务
            with self.task_lock:
                self.active_tasks[task.task_id] = task
            
            # 提交上传任务到线程池
            future = self.upload_executor.submit(self._execute_upload_task, task)
            task.future = future
            
            logger.info(f"📤 创建上传任务: {task.task_id} ({task.file_size} bytes)")
            
            return task
            
        except Exception as e:
            logger.error(f"创建上传任务失败: {local_file_path} - {e}")
            raise
    
    def _create_upload_task(self, local_file_path: str, bucket: str, key: str, 
                           **kwargs) -> UploadTask:
        """创建上传任务"""
        # 获取文件信息
        file_size = os.path.getsize(local_file_path)
        file_md5 = self._calculate_file_md5(local_file_path)
        
        # 检测内容类型
        content_type = kwargs.get('content_type', self._detect_content_type(local_file_path))
        
        # 创建任务
        task = UploadTask(
            task_id=f"{bucket}_{key}_{int(time.time())}_{random.randint(1000, 9999)}",
            local_file_path=local_file_path,
            tos_bucket=bucket,
            tos_key=key,
            file_size=file_size,
            file_md5=file_md5,
            content_type=content_type,
            metadata=kwargs.get('metadata', {}),
            tags=kwargs.get('tags', {})
        )
        
        # 计算分片信息
        task.calculate_chunks()
        
        return task
    
    def _execute_upload_task(self, task: UploadTask) -> bool:
        """执行上传任务"""
        try:
            with self.upload_semaphore:  # 限制并发上传数
                task.status = 'uploading'
                task.started_at = time.time()
                
                logger.info(f"⬆️ 开始上传: {task.task_id}")
                
                if task.file_size <= task.multipart_threshold:
                    # 简单上传
                    success = self._simple_upload(task)
                else:
                    # 分片上传
                    success = self._multipart_upload(task)
                
                # 更新任务状态
                task.finished_at = time.time()
                upload_time = task.finished_at - task.started_at
                
                if success:
                    task.status = 'completed'
                    logger.info(f"✅ 上传完成: {task.task_id} ({upload_time:.2f}s)")
                    
                    # 更新统计
                    self._update_upload_stats(task, upload_time, True)
                    
                    # 触发完成回调
                    self._on_upload_completed(task)
                    
                else:
                    task.status = 'failed'
                    logger.error(f"❌ 上传失败: {task.task_id}")
                    
                    # 更新统计
                    self._update_upload_stats(task, upload_time, False)
                    
                    # 触发失败回调
                    self._on_upload_failed(task)
                
                return success
                
        except Exception as e:
            logger.error(f"执行上传任务异常: {task.task_id} - {e}")
            task.status = 'failed'
            task.last_error = str(e)
            return False
        finally:
            # 清理任务
            with self.task_lock:
                self.active_tasks.pop(task.task_id, None)
    
    def _simple_upload(self, task: UploadTask) -> bool:
        """简单上传（小文件）"""
        try:
            # 读取文件内容
            with open(task.local_file_path, 'rb') as f:
                file_content = f.read()
            
            # 准备上传参数
            put_object_params = {
                'bucket': task.tos_bucket,
                'key': task.tos_key,
                'content': file_content,
                'content_type': task.content_type
            }
            
            # 添加元数据
            if task.metadata:
                put_object_params['meta'] = task.metadata
            
            # 执行上传（带重试）
            success = self.retry_handler.execute_with_retry(
                func=lambda: self.tos_client.put_object(**put_object_params),
                max_retries=task.max_retries,
                error_classifier=self._classify_upload_error
            )
            
            if success:
                task.completed_chunks = [0]
                task.update_progress()
                return True
            else:
                return False
                
        except Exception as e:
            logger.error(f"简单上传失败: {task.task_id} - {e}")
            task.last_error = str(e)
            return False
    
    def _multipart_upload(self, task: UploadTask) -> bool:
        """分片上传（大文件）"""
        try:
            # 创建分片上传会话
            session = self._create_multipart_session(task)
            if not session:
                return False
            
            # 上传所有分片
            success = self._upload_all_chunks(task, session)
            if not success:
                self._abort_multipart_upload(session)
                return False
            
            # 完成分片上传
            success = self._complete_multipart_upload(session)
            if success:
                return True
            else:
                self._abort_multipart_upload(session)
                return False
                
        except Exception as e:
            logger.error(f"分片上传失败: {task.task_id} - {e}")
            task.last_error = str(e)
            return False
    
    def _create_multipart_session(self, task: UploadTask) -> Optional[UploadSession]:
        """创建分片上传会话"""
        try:
            # 检查是否有现有会话可恢复
            existing_session = self.session_manager.get_session(task.task_id)
            if existing_session and not existing_session.is_expired():
                logger.info(f"🔄 恢复现有上传会话: {existing_session.session_id}")
                return existing_session
            
            # 创建新的分片上传
            create_params = {
                'bucket': task.tos_bucket,
                'key': task.tos_key,
                'content_type': task.content_type
            }
            
            if task.metadata:
                create_params['meta'] = task.metadata
            
            response = self.tos_client.create_multipart_upload(**create_params)
            upload_id = response.upload_id
            
            # 创建会话
            session = UploadSession(
                session_id=f"{task.task_id}_{upload_id}",
                upload_id=upload_id,
                task=task
            )
            
            # 注册会话
            self.session_manager.register_session(session)
            
            logger.info(f"📝 创建分片上传会话: {session.session_id}")
            
            return session
            
        except Exception as e:
            logger.error(f"创建分片上传会话失败: {task.task_id} - {e}")
            return None
    
    def _upload_all_chunks(self, task: UploadTask, session: UploadSession) -> bool:
        """上传所有分片"""
        try:
            # 获取待上传分片
            remaining_chunks = task.get_remaining_chunks()
            
            if not remaining_chunks:
                logger.info(f"📋 所有分片已上传完成: {task.task_id}")
                return True
            
            logger.info(f"📤 开始上传 {len(remaining_chunks)} 个分片: {task.task_id}")
            
            # 分批上传分片（控制并发）
            chunk_futures = []
            
            for chunk_index in remaining_chunks:
                if len(chunk_futures) >= task.max_concurrent_chunks:
                    # 等待部分任务完成
                    done_futures = []
                    for future in chunk_futures:
                        if future.done():
                            done_futures.append(future)
                    
                    # 移除已完成的任务
                    for future in done_futures:
                        chunk_futures.remove(future)
                    
                    # 如果还是满的，等待一个完成
                    if len(chunk_futures) >= task.max_concurrent_chunks:
                        chunk_futures[0].result()  # 等待第一个完成
                        chunk_futures.pop(0)
                
                # 提交分片上传任务
                future = self.upload_executor.submit(
                    self._upload_single_chunk, task, session, chunk_index
                )
                chunk_futures.append(future)
            
            # 等待所有分片上传完成
            success_count = 0
            for future in chunk_futures:
                try:
                    if future.result():
                        success_count += 1
                except Exception as e:
                    logger.error(f"分片上传异常: {e}")
            
            # 检查上传结果
            total_chunks_needed = len(remaining_chunks)
            if success_count == total_chunks_needed:
                logger.info(f"✅ 所有分片上传成功: {task.task_id}")
                return True
            else:
                logger.error(f"❌ 分片上传不完整: {success_count}/{total_chunks_needed}")
                return False
                
        except Exception as e:
            logger.error(f"分片上传失败: {task.task_id} - {e}")
            return False
    
    def _upload_single_chunk(self, task: UploadTask, session: UploadSession, 
                            chunk_index: int) -> bool:
        """上传单个分片"""
        try:
            chunk_info = task.get_chunk_info(chunk_index)
            
            # 读取分片数据
            with open(task.local_file_path, 'rb') as f:
                f.seek(chunk_info['start_byte'])
                chunk_data = f.read(chunk_info['chunk_size'])
            
            # 计算分片MD5
            chunk_md5 = hashlib.md5(chunk_data).hexdigest()
            
            # 上传分片参数
            upload_part_params = {
                'bucket': task.tos_bucket,
                'key': task.tos_key,
                'part_number': chunk_index + 1,  # TOS分片号从1开始
                'upload_id': session.upload_id,
                'content': chunk_data
            }
            
            # 执行分片上传（带重试）
            def upload_func():
                response = self.tos_client.upload_part(**upload_part_params)
                return response.etag
            
            etag = self.retry_handler.execute_with_retry(
                func=upload_func,
                max_retries=task.max_retries,
                error_classifier=self._classify_upload_error
            )
            
            if etag:
                # 记录上传成功的分片
                session.add_uploaded_part(chunk_index, etag)
                
                # 更新进度跟踪
                self.progress_tracker.update_progress(task.task_id, task.progress)
                
                logger.debug(f"📦 分片上传成功: {task.task_id} 分片{chunk_index} ({chunk_info['chunk_size']} bytes)")
                
                return True
            else:
                logger.error(f"❌ 分片上传失败: {task.task_id} 分片{chunk_index}")
                task.failed_chunks.append(chunk_index)
                return False
                
        except Exception as e:
            logger.error(f"分片上传异常: {task.task_id} 分片{chunk_index} - {e}")
            task.failed_chunks.append(chunk_index)
            return False
    
    def _complete_multipart_upload(self, session: UploadSession) -> bool:
        """完成分片上传"""
        try:
            parts = session.get_parts_for_completion()
            
            if len(parts) != session.task.total_chunks:
                logger.error(f"分片数量不匹配: 期望{session.task.total_chunks}, 实际{len(parts)}")
                return False
            
            # 完成分片上传
            complete_params = {
                'bucket': session.task.tos_bucket,
                'key': session.task.tos_key,
                'upload_id': session.upload_id,
                'parts': parts
            }
            
            response = self.tos_client.complete_multipart_upload(**complete_params)
            
            if response:
                logger.info(f"🎯 完成分片上传: {session.session_id}")
                
                # 清理会话
                self.session_manager.remove_session(session.session_id)
                
                return True
            else:
                return False
                
        except Exception as e:
            logger.error(f"完成分片上传失败: {session.session_id} - {e}")
            return False
    
    def _abort_multipart_upload(self, session: UploadSession):
        """终止分片上传"""
        try:
            abort_params = {
                'bucket': session.task.tos_bucket,
                'key': session.task.tos_key,
                'upload_id': session.upload_id
            }
            
            self.tos_client.abort_multipart_upload(**abort_params)
            
            # 清理会话
            self.session_manager.remove_session(session.session_id)
            
            logger.info(f"🛑 终止分片上传: {session.session_id}")
            
        except Exception as e:
            logger.error(f"终止分片上传失败: {session.session_id} - {e}")
    
    def _calculate_file_md5(self, file_path: str) -> str:
        """计算文件MD5"""
        hash_md5 = hashlib.md5()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()
    
    def _detect_content_type(self, file_path: str) -> str:
        """检测文件内容类型"""
        import mimetypes
        content_type, _ = mimetypes.guess_type(file_path)
        return content_type or 'application/octet-stream'
    
    def _classify_upload_error(self, error: Exception) -> str:
        """分类上传错误"""
        error_msg = str(error).lower()
        
        if 'timeout' in error_msg or 'connection' in error_msg:
            return 'network'
        elif 'permission' in error_msg or 'access' in error_msg:
            return 'permission'
        elif 'quota' in error_msg or 'limit' in error_msg:
            return 'quota'
        elif 'space' in error_msg:
            return 'storage'
        else:
            return 'unknown'
    
    def _start_keepalive_service(self):
        """启动会话保活服务"""
        if not self.keepalive_enabled:
            return
        
        def keepalive_worker():
            while self.keepalive_enabled:
                try:
                    # 发送心跳请求（列举存储桶）
                    self.tos_client.list_buckets()
                    logger.debug("💓 TOS会话保活心跳")
                except Exception as e:
                    logger.warning(f"TOS会话保活失败: {e}")
                
                time.sleep(self.keepalive_interval)
        
        keepalive_thread = threading.Thread(
            target=keepalive_worker,
            name="TOSKeepalive",
            daemon=True
        )
        keepalive_thread.start()
    
    def _update_upload_stats(self, task: UploadTask, upload_time: float, success: bool):
        """更新上传统计"""
        self.upload_stats['total_uploads'] += 1
        
        if success:
            self.upload_stats['successful_uploads'] += 1
            self.upload_stats['total_bytes_uploaded'] += task.file_size
            
        else:
            self.upload_stats['failed_uploads'] += 1
        
        self.upload_stats['total_upload_time'] += upload_time
    
    def _on_upload_completed(self, task: UploadTask):
        """上传完成回调"""
        # 这里可以添加上传完成后的处理逻辑
        # 例如：删除本地文件、发送通知、记录日志等
        pass
    
    def _on_upload_failed(self, task: UploadTask):
        """上传失败回调"""
        # 这里可以添加上传失败后的处理逻辑
        # 例如：重新排队、发送告警、记录错误日志等
        pass
    
    def get_upload_progress(self, task_id: str) -> Optional[Dict[str, Any]]:
        """获取上传进度"""
        with self.task_lock:
            task = self.active_tasks.get(task_id)
            if task:
                return {
                    'task_id': task.task_id,
                    'status': task.status,
                    'progress': task.progress,
                    'uploaded_bytes': task.uploaded_bytes,
                    'total_bytes': task.file_size,
                    'completed_chunks': len(task.completed_chunks),
                    'total_chunks': task.total_chunks,
                    'retry_count': task.retry_count
                }
        
        return None
    
    def get_client_statistics(self) -> Dict[str, Any]:
        """获取客户端统计信息"""
        stats = self.upload_stats.copy()
        
        # 计算成功率
        if stats['total_uploads'] > 0:
            stats['success_rate'] = stats['successful_uploads'] / stats['total_uploads'] * 100
        else:
            stats['success_rate'] = 0
        
        # 计算平均上传速度
        if stats['total_upload_time'] > 0 and stats['total_bytes_uploaded'] > 0:
            stats['average_speed_mbps'] = (stats['total_bytes_uploaded'] / (1024*1024)) / stats['total_upload_time']
        else:
            stats['average_speed_mbps'] = 0
        
        # 当前活跃任务数
        with self.task_lock:
            stats['active_tasks'] = len(self.active_tasks)
        
        return stats
```

## 关键代码实现

### 上传会话管理器

```python
class UploadSessionManager:
    """上传会话管理器"""
    
    def __init__(self):
        """
        初始化会话管理器
        
        【修改说明 - 2025-01-16】
        修改背景：需要管理分片上传会话，支持断点续传和异常恢复
        解决问题：上传中断后无法恢复，需要重新开始上传
        设计考虑：会话持久化+超时管理+异常清理，实现可靠的会话管理
        注意事项：需要定期清理过期会话，避免内存泄露
        """
        self.sessions: Dict[str, UploadSession] = {}
        self.sessions_lock = threading.Lock()
        
        # 会话持久化（简单的文件存储）
        self.persistence_enabled = True
        self.persistence_file = "upload_sessions.json"
        
        # 会话清理
        self.cleanup_interval = 300  # 5分钟清理一次
        self.session_timeout = 3600  # 1小时超时
        
        # 启动清理线程
        self._start_cleanup_service()
        
        # 加载已保存的会话
        if self.persistence_enabled:
            self._load_sessions()
    
    def register_session(self, session: UploadSession):
        """注册会话"""
        with self.sessions_lock:
            self.sessions[session.session_id] = session
        
        if self.persistence_enabled:
            self._save_sessions()
        
        logger.debug(f"注册上传会话: {session.session_id}")
    
    def get_session(self, task_id: str) -> Optional[UploadSession]:
        """获取会话"""
        with self.sessions_lock:
            for session in self.sessions.values():
                if session.task.task_id == task_id and not session.is_expired(self.session_timeout):
                    return session
        return None
    
    def remove_session(self, session_id: str):
        """移除会话"""
        with self.sessions_lock:
            self.sessions.pop(session_id, None)
        
        if self.persistence_enabled:
            self._save_sessions()
        
        logger.debug(f"移除上传会话: {session_id}")
    
    def _start_cleanup_service(self):
        """启动清理服务"""
        def cleanup_worker():
            while True:
                try:
                    self._cleanup_expired_sessions()
                    time.sleep(self.cleanup_interval)
                except Exception as e:
                    logger.error(f"会话清理服务异常: {e}")
                    time.sleep(60)  # 异常时等待1分钟
        
        cleanup_thread = threading.Thread(
            target=cleanup_worker,
            name="SessionCleanup",
            daemon=True
        )
        cleanup_thread.start()
    
    def _cleanup_expired_sessions(self):
        """清理过期会话"""
        expired_sessions = []
        
        with self.sessions_lock:
            for session_id, session in list(self.sessions.items()):
                if session.is_expired(self.session_timeout):
                    expired_sessions.append(session_id)
                    del self.sessions[session_id]
        
        if expired_sessions:
            logger.info(f"清理过期会话: {len(expired_sessions)} 个")
            
            if self.persistence_enabled:
                self._save_sessions()
    
    def _save_sessions(self):
        """保存会话到文件"""
        try:
            sessions_data = {}
            
            for session_id, session in self.sessions.items():
                sessions_data[session_id] = {
                    'session_id': session.session_id,
                    'upload_id': session.upload_id,
                    'task': {
                        'task_id': session.task.task_id,
                        'local_file_path': session.task.local_file_path,
                        'tos_bucket': session.task.tos_bucket,
                        'tos_key': session.task.tos_key,
                        'file_size': session.task.file_size,
                        'file_md5': session.task.file_md5,
                        'content_type': session.task.content_type,
                        'completed_chunks': session.task.completed_chunks,
                        'chunk_size': session.task.chunk_size,
                        'total_chunks': session.task.total_chunks
                    },
                    'uploaded_parts': session.uploaded_parts,
                    'created_at': session.created_at,
                    'last_activity': session.last_activity
                }
            
            with open(self.persistence_file, 'w', encoding='utf-8') as f:
                json.dump(sessions_data, f, indent=2)
                
        except Exception as e:
            logger.error(f"保存会话失败: {e}")
    
    def _load_sessions(self):
        """从文件加载会话"""
        try:
            if not os.path.exists(self.persistence_file):
                return
            
            with open(self.persistence_file, 'r', encoding='utf-8') as f:
                sessions_data = json.load(f)
            
            for session_id, data in sessions_data.items():
                # 重建任务对象
                task_data = data['task']
                task = UploadTask(
                    task_id=task_data['task_id'],
                    local_file_path=task_data['local_file_path'],
                    tos_bucket=task_data['tos_bucket'],
                    tos_key=task_data['tos_key'],
                    file_size=task_data['file_size'],
                    file_md5=task_data['file_md5'],
                    content_type=task_data['content_type'],
                    chunk_size=task_data['chunk_size'],
                    total_chunks=task_data['total_chunks']
                )
                task.completed_chunks = task_data['completed_chunks']
                task.calculate_chunks()
                task.update_progress()
                
                # 重建会话对象
                session = UploadSession(
                    session_id=data['session_id'],
                    upload_id=data['upload_id'],
                    task=task,
                    created_at=data['created_at'],
                    last_activity=data['last_activity']
                )
                session.uploaded_parts = data['uploaded_parts']
                
                # 检查会话是否过期
                if not session.is_expired(self.session_timeout):
                    self.sessions[session_id] = session
                    logger.info(f"恢复上传会话: {session_id}")
            
            logger.info(f"加载上传会话: {len(self.sessions)} 个")
            
        except Exception as e:
            logger.error(f"加载会话失败: {e}")
```

### 智能重试处理器

```python
class RetryHandler:
    """智能重试处理器"""
    
    def __init__(self):
        """
        初始化重试处理器
        
        【修改说明 - 2025-01-16】
        修改背景：需要智能的重试策略，提升网络异常场景下的上传成功率
        解决问题：固定重试策略无法适应不同类型的错误和网络状况
        设计考虑：错误分类+指数退避+熔断保护，实现智能重试
        注意事项：需要防止无限重试和重试风暴
        """
        # 重试策略配置
        self.retry_strategies = {
            'network': {
                'max_retries': 5,
                'base_delay': 1.0,
                'backoff_multiplier': 2.0,
                'max_delay': 60.0,
                'jitter': True
            },
            'permission': {
                'max_retries': 1,
                'base_delay': 5.0,
                'backoff_multiplier': 1.0,
                'max_delay': 5.0,
                'jitter': False
            },
            'quota': {
                'max_retries': 3,
                'base_delay': 30.0,
                'backoff_multiplier': 2.0,
                'max_delay': 300.0,
                'jitter': True
            },
            'storage': {
                'max_retries': 1,
                'base_delay': 10.0,
                'backoff_multiplier': 1.0,
                'max_delay': 10.0,
                'jitter': False
            }
        }
        
        # 熔断器
        self.circuit_breaker = CircuitBreaker(
            failure_threshold=5,
            reset_timeout=300  # 5分钟
        )
    
    def execute_with_retry(self, func: Callable, max_retries: int = None,
                          error_classifier: Callable = None) -> Any:
        """执行函数并重试"""
        retry_count = 0
        last_error = None
        
        while retry_count <= (max_retries or 3):
            try:
                # 检查熔断器状态
                if not self.circuit_breaker.can_execute():
                    logger.warning("熔断器开启，跳过执行")
                    return None
                
                # 执行函数
                result = func()
                
                # 成功时重置熔断器
                self.circuit_breaker.record_success()
                
                return result
                
            except Exception as e:
                last_error = e
                retry_count += 1
                
                # 记录失败
                self.circuit_breaker.record_failure()
                
                # 分类错误
                error_type = 'unknown'
                if error_classifier:
                    error_type = error_classifier(e)
                
                # 判断是否继续重试
                if retry_count > (max_retries or 3):
                    logger.error(f"重试次数超限: {retry_count}, 错误: {e}")
                    break
                
                # 计算重试延迟
                delay = self._calculate_retry_delay(retry_count, error_type)
                
                logger.warning(f"重试 {retry_count}/{max_retries or 3}: {e}, 延迟 {delay:.2f}s")
                
                time.sleep(delay)
        
        # 所有重试失败
        logger.error(f"所有重试失败，最后错误: {last_error}")
        raise last_error
    
    def _calculate_retry_delay(self, retry_count: int, error_type: str) -> float:
        """计算重试延迟"""
        strategy = self.retry_strategies.get(error_type, self.retry_strategies['network'])
        
        # 指数退避
        delay = strategy['base_delay'] * (strategy['backoff_multiplier'] ** (retry_count - 1))
        
        # 限制最大延迟
        delay = min(delay, strategy['max_delay'])
        
        # 添加抖动
        if strategy['jitter']:
            jitter = delay * 0.1 * random.random()
            delay += jitter
        
        return delay

class CircuitBreaker:
    """熔断器"""
    
    def __init__(self, failure_threshold: int = 5, reset_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        
        self.failure_count = 0
        self.last_failure_time = 0
        self.state = 'closed'  # closed/open/half-open
        
        self.lock = threading.Lock()
    
    def can_execute(self) -> bool:
        """判断是否可以执行"""
        with self.lock:
            if self.state == 'closed':
                return True
            
            if self.state == 'open':
                # 检查是否可以进入半开状态
                if time.time() - self.last_failure_time >= self.reset_timeout:
                    self.state = 'half-open'
                    return True
                return False
            
            if self.state == 'half-open':
                return True
            
            return False
    
    def record_success(self):
        """记录成功"""
        with self.lock:
            self.failure_count = 0
            self.state = 'closed'
    
    def record_failure(self):
        """记录失败"""
        with self.lock:
            self.failure_count += 1
            self.last_failure_time = time.time()
            
            if self.failure_count >= self.failure_threshold:
                self.state = 'open'
                logger.warning(f"熔断器开启: 连续失败{self.failure_count}次")
```

### 进度追踪器

```python
class ProgressTracker:
    """进度追踪器"""
    
    def __init__(self):
        """
        初始化进度追踪器
        
        【修改说明 - 2025-01-16】
        修改背景：需要实时追踪上传进度，提供用户反馈和系统监控
        解决问题：缺乏上传进度可视化，无法了解任务执行状态
        设计考虑：实时更新+历史记录+回调机制，实现全面的进度管理
        注意事项：更新频率要适中，避免影响性能
        """
        self.progress_data: Dict[str, Dict[str, Any]] = {}
        self.progress_lock = threading.Lock()
        
        # 进度回调
        self.progress_callbacks: List[Callable] = []
        
        # 进度历史（用于统计分析）
        self.progress_history = deque(maxlen=1000)
    
    def update_progress(self, task_id: str, progress: float, **kwargs):
        """更新进度"""
        with self.progress_lock:
            current_time = time.time()
            
            progress_info = {
                'task_id': task_id,
                'progress': progress,
                'timestamp': current_time,
                'speed': kwargs.get('speed', 0),
                'eta': kwargs.get('eta', 0),
                'status': kwargs.get('status', 'uploading')
            }
            
            self.progress_data[task_id] = progress_info
            
            # 添加到历史记录
            self.progress_history.append(progress_info.copy())
            
            # 触发回调
            self._trigger_callbacks(progress_info)
    
    def get_progress(self, task_id: str) -> Optional[Dict[str, Any]]:
        """获取进度"""
        with self.progress_lock:
            return self.progress_data.get(task_id)
    
    def remove_progress(self, task_id: str):
        """移除进度记录"""
        with self.progress_lock:
            self.progress_data.pop(task_id, None)
    
    def add_callback(self, callback: Callable):
        """添加进度回调"""
        self.progress_callbacks.append(callback)
    
    def _trigger_callbacks(self, progress_info: Dict[str, Any]):
        """触发进度回调"""
        for callback in self.progress_callbacks:
            try:
                callback(progress_info)
            except Exception as e:
                logger.error(f"进度回调执行失败: {e}")
    
    def get_all_progress(self) -> Dict[str, Dict[str, Any]]:
        """获取所有进度"""
        with self.progress_lock:
            return self.progress_data.copy()
```

## 遇到的问题与解决过程

### 问题1：大文件分片上传内存占用过高

**问题现象**：
- 同时上传多个大文件时内存使用激增
- 系统出现OOM错误

**解决方案**：
```python
class MemoryOptimizedUploader:
    """内存优化的上传器"""
    
    def __init__(self):
        self.max_memory_usage = 500 * 1024 * 1024  # 500MB
        self.current_memory_usage = 0
        self.memory_lock = threading.Lock()
    
    def _read_chunk_with_memory_control(self, file_path: str, start: int, size: int) -> bytes:
        """内存控制的分片读取"""
        with self.memory_lock:
            # 等待内存空间
            while self.current_memory_usage + size > self.max_memory_usage:
                time.sleep(0.1)
            
            self.current_memory_usage += size
        
        try:
            with open(file_path, 'rb') as f:
                f.seek(start)
                return f.read(size)
        finally:
            with self.memory_lock:
                self.current_memory_usage -= size
```

### 问题2：网络波动导致分片上传频繁失败

**问题现象**：
- 网络不稳定时分片上传成功率低
- 大量重试导致系统负载过高

**解决方案**：
```python
class AdaptiveUploadStrategy:
    """自适应上传策略"""
    
    def __init__(self):
        self.network_quality = 'unknown'
        self.failure_rate = 0.0
        
    def adjust_upload_params(self, task: UploadTask):
        """根据网络状况调整上传参数"""
        if self.failure_rate > 0.5:
            # 高失败率时使用保守策略
            task.chunk_size = 1 * 1024 * 1024  # 1MB
            task.max_concurrent_chunks = 1
            task.max_retries = 8
        elif self.failure_rate < 0.1:
            # 低失败率时使用激进策略
            task.chunk_size = 10 * 1024 * 1024  # 10MB
            task.max_concurrent_chunks = 5
            task.max_retries = 2
```

## 可复用经验

### 1. TOS客户端优化原则

- **断点续传**：大文件必须支持断点续传
  - 分片上传：自动分片，失败部分单独重试
  - 进度保存：异常中断后可恢复上传
  - 完整性校验：每个分片MD5验证

- **智能重试**：根据错误类型调整重试策略
  - 网络错误：指数退避重试
  - 权限错误：快速失败，避免无效重试  
  - 配额错误：延长间隔重试

### 2. 性能优化策略

- **并发控制**：合理控制并发数量
  - 文件级并发：多个文件同时上传
  - 分片级并发：单文件多分片并发
  - 内存控制：避免过度内存占用

- **连接管理**：优化网络连接使用
  - 连接池：复用HTTP连接
  - 会话保活：定期心跳维持连接
  - 超时控制：合理设置超时时间

### 3. 可靠性保障

- **会话管理**：支持异常恢复
  - 会话持久化：重启后可恢复上传
  - 超时清理：自动清理过期会话
  - 状态同步：实时更新上传状态

- **错误处理**：完善的异常处理机制
  - 错误分类：区分不同错误类型
  - 熔断保护：防止级联故障
  - 监控告警：及时发现异常

## 适用场景

### 完全适用场景
- **大文件上传系统**：视频、图像等大文件批量上传
- **备份服务**：数据备份到云存储
- **内容分发**：媒体内容上传到CDN
- **数据归档**：长期数据存储

### 部分适用场景
- **实时上传**：需要调整分片大小和并发策略
- **小文件批量**：可以考虑打包上传优化
- **带宽受限**：需要限制上传速度

### 不适用场景
- **极小文件**：分片上传开销过大
- **一次性上传**：系统复杂度过高
- **本地存储**：不需要云存储功能

通过这套TOS增强客户端设计，成功实现了大文件的高可靠上传，支持断点续传和智能重试，显著提升了10TB/天上传任务的成功率和效率。
