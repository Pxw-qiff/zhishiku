# TOS增强客户端设计 — 业务规则与数据设计

**摘要**：TOS增强客户端设计的业务规则与数据设计部分。
**标签**：#TOS #对象存储 #断点续传 #上传优化
**创建日期**：2025-01-16
**来源**：从 [[TOS增强客户端设计]] 拆分

---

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


## 相关页面
- [[TOS增强客户端设计]] — 总览