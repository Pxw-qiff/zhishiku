---
title: 多云存储上传架构实战
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - 多云存储
  - Wasabi S3
  - SFTP
  - 上传优化
  - 连接池
scenes:
  - 多云存储同时上传与双交付保障
  - SFTP高并发文件传输与连接池管理
  - Wasabi+TOS+OSS统一上传接口设计
pitfalls:
  - S3 Key前缀热点导致限流需随机前缀
  - SFTP连接空闲超时需心跳保活
  - 大文件分片上传中途失败需清理已上传分片
capabilities:
  - 多云统一上传接口（Wasabi/TOS/OSS）
  - SFTP连接池高并发上传
  - S3随机前缀优化分区性能
  - 上传完整性双重校验（本地hash+远端ETag）
related:
  - type: 互补方案
    doc: 云服务集成/对象存储/TOS增强客户端设计
    note: TOS增强客户端侧重单存储断点续传设计，本文侧重多云统一架构实战
  - type: 同源模式
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 全景文档描述上传在整体流程中的位置，本文深入多云上传实现
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-redis-streams任务调度系统
    note: 上传处理器从Redis upload_queue消费任务
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-双模式视频下载引擎实战
    note: 下载完成的文件是上传的输入
created: 2026-04-12
complexity: ⭐⭐⭐
---

# 多云存储上传架构实战

## 业务背景

数据交付要求双交付机制：云存储 + 硬盘备份，同时系统支持多个云存储平台以应对不同客户需求。核心挑战：

- **多平台适配**：Wasabi S3、火山引擎 TOS、阿里云 OSS 接口各异
- **高并发上传**：线程池并发上传，每个文件数 MB~数 GB
- **完整性保证**：上传后必须校验，确保远端文件与本地一致
- **两条交付路径**：标准模式走云存储，简化模式走 SFTP

## 双路径架构

```
标准模式:
  download_video → upload_queue → UploadProcessor → StorageManager
                                                    ├── Wasabi S3
                                                    ├── TOS (火山引擎)
                                                    ├── Aliyun OSS
                                                    └── 本地硬盘备份

简化模式:
  simple_download → simple_upload_queue → SFTPUploadProcessor → SFTPUploadManager
                                                                └── SFTP 远程服务器
```

## StorageManager — 多云统一接口

`core/storage_manager.py` 封装了三种云存储的上传逻辑，对外暴露统一接口。

### 初始化多客户端

```python
class StorageManager:
    def __init__(self):
        # Wasabi S3 客户端
        self.s3_client = boto3.client(
            's3',
            endpoint_url=settings.WASABI_ENDPOINT,
            aws_access_key_id=settings.WASABI_ACCESS_KEY,
            aws_secret_access_key=settings.WASABI_SECRET_KEY,
            region_name=settings.WASABI_REGION
        )
        
        # TOS 客户端（火山引擎）
        if settings.TOS_ENABLED:
            self.tos_client = tos.TosClientV2(
                ak=settings.TOS_ACCESS_KEY,
                sk=settings.TOS_SECRET_KEY,
                endpoint=settings.TOS_ENDPOINT,
                region=settings.TOS_REGION
            )
        
        # Aliyun OSS 客户端
        if settings.ALIYUN_OSS_ENABLED:
            auth = oss2.Auth(settings.OSS_ACCESS_KEY, settings.OSS_SECRET_KEY)
            self.oss_bucket = oss2.Bucket(
                auth, settings.OSS_ENDPOINT, settings.OSS_BUCKET
            )
```

### 统一上传接口

```python
def upload_file(self, local_path: str, remote_key: str, 
                storage_type: str = "wasabi") -> Dict:
    """统一上传接口"""
    
    # 计算本地文件hash用于校验
    local_hash = self._calculate_file_hash(local_path)
    file_size = os.path.getsize(local_path)
    
    result = {"success": False, "storage_type": storage_type}
    
    if storage_type == "wasabi":
        result = self._upload_to_wasabi(local_path, remote_key, file_size)
    elif storage_type == "tos":
        result = self._upload_to_tos(local_path, remote_key, file_size)
    elif storage_type == "oss":
        result = self._upload_to_oss(local_path, remote_key, file_size)
    
    # 上传后校验
    if result["success"]:
        result["integrity_verified"] = self._verify_upload(
            storage_type, remote_key, local_hash, file_size
        )
    
    return result
```

### Wasabi S3 上传（含随机前缀）

```python
def _upload_to_wasabi(self, local_path, remote_key, file_size):
    """上传到Wasabi S3"""
    
    # 随机前缀优化S3分区性能
    prefix = self._generate_random_prefix()
    prefixed_key = f"{prefix}/{remote_key}"
    
    try:
        if file_size > settings.MULTIPART_THRESHOLD:
            # 大文件：分片上传
            self._multipart_upload_s3(local_path, prefixed_key)
        else:
            # 小文件：直接上传
            self.s3_client.upload_file(
                local_path, settings.WASABI_BUCKET, prefixed_key
            )
        
        return {"success": True, "key": prefixed_key}
    except Exception as e:
        logger.error(f"Wasabi上传失败: {remote_key}, error={e}")
        return {"success": False, "error": str(e)}

def _generate_random_prefix(self):
    """生成随机前缀，优化S3分区性能"""
    # S3按Key前缀分区，热点前缀会导致限流
    # 使用6位随机hex前缀打散分区
    return hashlib.md5(str(uuid.uuid4()).encode()).hexdigest()[:6]
```

**随机前缀原理**：S3 按 Key 前缀进行分区存储，如果大量文件使用相同前缀（如 `batch_001/audio/`），所有请求会落到同一分区导致限流。随机前缀将文件打散到不同分区。

### 分片上传

```python
def _multipart_upload_s3(self, local_path, remote_key):
    """S3分片上传大文件"""
    config = TransferConfig(
        multipart_threshold=settings.MULTIPART_THRESHOLD,  # 100MB
        multipart_chunksize=settings.MULTIPART_CHUNK_SIZE, # 50MB
        max_concurrency=settings.UPLOAD_CONCURRENCY,       # 4
    )
    
    self.s3_client.upload_file(
        local_path,
        settings.WASABI_BUCKET,
        remote_key,
        Config=config,
        Callback=UploadProgressCallback(local_path)
    )
```

### 上传完整性校验

```python
def _verify_upload(self, storage_type, remote_key, local_hash, file_size):
    """校验上传文件完整性"""
    
    if storage_type == "wasabi":
        # 获取S3对象的ETag（MD5或分片MD5）
        response = self.s3_client.head_object(
            Bucket=settings.WASABI_BUCKET,
            Key=remote_key
        )
        remote_size = response['ContentLength']
        remote_etag = response['ETag'].strip('"')
        
        # 文件大小校验
        if remote_size != file_size:
            logger.error(f"大小不匹配: local={file_size}, remote={remote_size}")
            return False
        
        # ETag校验（非分片上传时ETag=MD5）
        if '-' not in remote_etag:  # 分片上传的ETag包含'-'
            if remote_etag != local_hash:
                logger.error(f"Hash不匹配: local={local_hash}, remote={remote_etag}")
                return False
        
        return True
    
    # TOS/OSS 类似逻辑...
```

## UploadProcessor — 队列消费上传

`core/upload_processor.py` 从 Redis upload_queue 消费任务，调用 StorageManager 上传。

### 单任务处理

```python
def _process_single_upload(self, task_data):
    """处理单个上传任务"""
    video_id = task_data['video_id']
    
    files_to_upload = [
        ("audio", task_data.get('audio_path')),
        ("subtitle", task_data.get('subtitle_path')),
        ("metadata", task_data.get('metadata_path')),
    ]
    
    all_success = True
    
    for file_type, local_path in files_to_upload:
        if not local_path or not os.path.exists(local_path):
            logger.error(f"文件不存在: {local_path}")
            all_success = False
            continue
        
        # 构造远端Key
        batch_code = task_data.get('batch_code', 'default')
        filename = os.path.basename(local_path)
        remote_key = f"{batch_code}/{file_type}/{filename}"
        
        # 上传到主存储（Wasabi）
        result = self.storage_manager.upload_file(
            local_path, remote_key, storage_type="wasabi"
        )
        
        if not result["success"]:
            all_success = False
            continue
        
        # 本地硬盘备份
        self._create_local_backup(local_path, batch_code, file_type)
    
    # 更新视频状态
    if all_success:
        self._update_video_status(video_id, Video.STATUS_COMPLETED)
        # ACK Redis消息
        self.queue_manager.ack_message("upload_queue", task_data['message_id'])
    else:
        self._update_video_status(video_id, Video.STATUS_FAILED)
```

### 本地备份

```python
def _create_local_backup(self, local_path, batch_code, file_type):
    """创建本地硬盘备份"""
    backup_dir = os.path.join(
        settings.LOCAL_BACKUP_DIR, batch_code, file_type
    )
    os.makedirs(backup_dir, exist_ok=True)
    
    backup_path = os.path.join(backup_dir, os.path.basename(local_path))
    shutil.copy2(local_path, backup_path)
```

## SFTPUploadManager — 连接池并发上传

`core/sftp_upload_manager.py` 管理 SFTP 连接池，支持高并发文件传输。

### 连接池设计

```python
class SFTPConnectionPool:
    """SFTP连接池"""
    
    def __init__(self, host, port, username, password, max_connections=10):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.max_connections = max_connections
        self._pool = queue.Queue(maxsize=max_connections)
        self._lock = threading.Lock()
        self._created = 0
    
    def get_connection(self, timeout=30):
        """获取连接（从池中取或新建）"""
        try:
            conn = self._pool.get(timeout=timeout)
            # 检查连接是否仍有效
            if self._is_alive(conn):
                return conn
            else:
                conn.close()
                return self._create_connection()
        except queue.Empty:
            if self._created < self.max_connections:
                return self._create_connection()
            raise TimeoutError("连接池耗尽")
    
    def return_connection(self, conn):
        """归还连接到池"""
        try:
            self._pool.put_nowait(conn)
        except queue.Full:
            conn.close()
    
    def _create_connection(self):
        """创建新SFTP连接"""
        transport = paramiko.Transport((self.host, self.port))
        transport.connect(username=self.username, password=self.password)
        sftp = paramiko.SFTPClient.from_transport(transport)
        
        with self._lock:
            self._created += 1
        
        return sftp
    
    def _is_alive(self, conn):
        """检查连接是否存活"""
        try:
            conn.stat('.')
            return True
        except:
            return False
```

### SFTPUploadManager 核心

```python
class SFTPUploadManager:
    def __init__(self, host, port, username, password, remote_dir,
                 max_connections=10, max_retries=3):
        self.pool = SFTPConnectionPool(
            host, port, username, password, max_connections
        )
        self.remote_dir = remote_dir
        self.max_retries = max_retries
        
        # 统计
        self.stats = {
            "uploaded": 0,
            "failed": 0,
            "total_bytes": 0,
        }
    
    def upload_file(self, local_path: str, remote_filename: str = None):
        """上传单个文件（带重试）"""
        if remote_filename is None:
            remote_filename = os.path.basename(local_path)
        
        remote_path = f"{self.remote_dir}/{remote_filename}"
        
        for attempt in range(self.max_retries):
            conn = None
            try:
                conn = self.pool.get_connection()
                
                # 确保远端目录存在
                self._ensure_remote_dir(conn, self.remote_dir)
                
                # 上传
                conn.put(local_path, remote_path)
                
                # 校验文件大小
                local_size = os.path.getsize(local_path)
                remote_size = conn.stat(remote_path).st_size
                
                if local_size != remote_size:
                    raise Exception(f"大小不匹配: local={local_size}, remote={remote_size}")
                
                self.stats["uploaded"] += 1
                self.stats["total_bytes"] += local_size
                
                return {"success": True, "remote_path": remote_path}
            
            except Exception as e:
                logger.warning(f"SFTP上传失败(尝试{attempt+1}): {e}")
                if attempt == self.max_retries - 1:
                    self.stats["failed"] += 1
                    return {"success": False, "error": str(e)}
            
            finally:
                if conn:
                    self.pool.return_connection(conn)
```

## SFTPUploadProcessor — 简化模式上传消费者

`core/sftp_upload_processor.py` 从 simple_upload_queue 消费，使用 SFTPUploadManager 上传。

```python
class SFTPUploadProcessor:
    def __init__(self):
        self.sftp_manager = SFTPUploadManager(
            host=settings.SFTP_HOST,
            port=settings.SFTP_PORT,
            username=settings.SFTP_USERNAME,
            password=settings.SFTP_PASSWORD,
            remote_dir=settings.SFTP_REMOTE_DIR,
            max_connections=settings.SFTP_MAX_CONNECTIONS
        )
        self.delete_after_upload = settings.SFTP_DELETE_LOCAL_AFTER_UPLOAD
    
    def _process_single_upload(self, task_data):
        """处理单个SFTP上传任务"""
        video_path = task_data['video_path']
        
        result = self.sftp_manager.upload_file(video_path)
        
        if result["success"]:
            # 可选：上传后删除本地文件
            if self.delete_after_upload:
                os.remove(video_path)
            
            # ACK消息
            self.queue_manager.ack_message(
                "simple_upload_queue", task_data['message_id']
            )
```

## 配置参数

```python
# .env 核心配置

# Wasabi S3
WASABI_ENDPOINT = "https://s3.wasabisys.com"
WASABI_BUCKET = "youtube-data"
WASABI_REGION = "us-east-1"
MULTIPART_THRESHOLD = 104857600    # 100MB
MULTIPART_CHUNK_SIZE = 52428800    # 50MB

# TOS
TOS_ENABLED = True
TOS_ENDPOINT = "https://tos-cn-beijing.volces.com"

# OSS
ALIYUN_OSS_ENABLED = False

# SFTP
SFTP_HOST = "192.168.1.100"
SFTP_PORT = 22
SFTP_MAX_CONNECTIONS = 10
SFTP_DELETE_LOCAL_AFTER_UPLOAD = True

# 上传并发
UPLOAD_MAX_CONCURRENT_WORKERS = 10
```

## 实战经验总结

1. **随机前缀是S3性能关键**：Wasabi/AWS S3 按 Key 前缀分区，不加随机前缀在高并发下会被限流
2. **分片上传阈值**：100MB 以上文件使用分片上传，每片 50MB，并发 4 线程
3. **SFTP 连接保活**：空闲连接通过 `stat('.')` 检测存活，避免使用已断开的连接
4. **双重校验**：上传后校验文件大小 + Hash（ETag），任一不匹配则重新上传
5. **本地备份先行**：先创建本地备份再上传云存储，确保至少有一份数据安全
6. **连接池大小**：SFTP 连接池设为 10，平衡并发量和服务器负载
