# TOS增强客户端设计 — 关键代码实现

**摘要**：TOS增强客户端设计的关键代码实现部分。
**标签**：#TOS #对象存储 #断点续传 #上传优化
**创建日期**：2025-01-16
**来源**：从 [[TOS增强客户端设计]] 拆分

---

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


## 相关页面
- [[TOS增强客户端设计]] — 总览