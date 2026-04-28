# TOS增强客户端设计 — 完整实现流程

**摘要**：TOS增强客户端设计的完整实现流程部分。
**标签**：#TOS #对象存储 #断点续传 #上传优化
**创建日期**：2025-01-16
**来源**：从 [[TOS增强客户端设计]] 拆分

---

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


## 相关页面
- [[TOS增强客户端设计]] — 总览