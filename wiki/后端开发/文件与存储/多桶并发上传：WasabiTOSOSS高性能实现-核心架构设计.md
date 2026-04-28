# 多桶并发上传：Wasabi/TOS/OSS高性能实现 — 核心架构设计

**摘要**：多桶并发上传：Wasabi/TOS/OSS高性能实现的核心架构设计部分。
**标签**：#编程 #Python #云存储 #并发上传 #Wasabi #TOS #OSS #分片上传
**创建日期**：2026-04-09
**来源**：从 [[多桶并发上传：WasabiTOSOSS高性能实现]] 拆分

---

## 核心架构设计

### 统一存储接口抽象

```python
# core/storage_interface.py
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List, BinaryIO
from dataclasses import dataclass
from enum import Enum
import logging

logger = logging.getLogger(__name__)

class StorageProvider(Enum):
    """存储服务提供商"""
    WASABI = "wasabi"
    TOS = "tos"
    OSS = "oss"

@dataclass
class UploadConfig:
    """上传配置"""
    file_path: str
    remote_key: str
    bucket_name: str
    chunk_size: int = 5 * 1024 * 1024  # 5MB分片
    max_concurrent_uploads: int = 8      # 最大并发上传数
    enable_progress_callback: bool = True
    enable_checksum_validation: bool = True
    metadata: Optional[Dict[str, str]] = None

@dataclass
class UploadResult:
    """上传结果"""
    success: bool
    provider: str
    bucket_name: str
    remote_key: str
    file_size: int = 0
    upload_time: float = 0.0
    upload_speed_mbps: float = 0.0
    etag: Optional[str] = None
    error: Optional[str] = None
    chunks_uploaded: int = 0
    total_chunks: int = 0

class StorageInterface(ABC):
    """存储服务统一接口"""
    
    def __init__(self, provider: StorageProvider, config: Dict[str, Any]):
        self.provider = provider
        self.config = config
        self._client = None
    
    @abstractmethod
    def initialize_client(self) -> bool:
        """初始化客户端连接"""
        pass
    
    @abstractmethod
    def upload_file(self, config: UploadConfig) -> UploadResult:
        """上传文件"""
        pass
    
    @abstractmethod
    def upload_file_multipart(self, config: UploadConfig) -> UploadResult:
        """分片上传文件"""
        pass
    
    @abstractmethod
    def check_file_exists(self, bucket_name: str, remote_key: str) -> bool:
        """检查文件是否存在"""
        pass
    
    @abstractmethod
    def delete_file(self, bucket_name: str, remote_key: str) -> bool:
        """删除文件"""
        pass
    
    @abstractmethod
    def get_file_info(self, bucket_name: str, remote_key: str) -> Optional[Dict[str, Any]]:
        """获取文件信息"""
        pass
    
    def cleanup_resources(self):
        """清理资源"""
        if hasattr(self, '_client') and self._client:
            try:
                if hasattr(self._client, 'close'):
                    self._client.close()
            except Exception as e:
                logger.warning(f"清理{self.provider.value}客户端资源失败: {e}")
```

### Wasabi存储实现

```python
# core/storage_wasabi.py
import boto3
import os
import time
import threading
from botocore.config import Config
from botocore.exceptions import ClientError, NoCredentialsError
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional, Callable
import hashlib

class WasabiStorage(StorageInterface):
    """
    Wasabi存储实现
    
    Wasabi是S3兼容的云存储服务，提供成本效益高的对象存储
    支持标准S3 API，适合大规模数据归档
    """
    
    def __init__(self, config: Dict[str, Any]):
        super().__init__(StorageProvider.WASABI, config)
        
        self.endpoint_url = config.get("endpoint_url", "https://s3.wasabisys.com")
        self.access_key = config.get("access_key")
        self.secret_key = config.get("secret_key")
        self.region = config.get("region", "us-east-1")
        
        # 连接池配置
        self.max_pool_connections = config.get("max_pool_connections", 20)
        self.max_retries = config.get("max_retries", 3)
        self.connect_timeout = config.get("connect_timeout", 60)
        self.read_timeout = config.get("read_timeout", 60)
        
        # 性能优化配置
        self.use_accelerated_endpoint = config.get("use_accelerated_endpoint", False)
        self.enable_tcp_keepalive = config.get("enable_tcp_keepalive", True)
    
    def initialize_client(self) -> bool:
        """初始化Wasabi客户端"""
        try:
            # 配置连接参数
            config = Config(
                region_name=self.region,
                max_pool_connections=self.max_pool_connections,
                retries={
                    'max_attempts': self.max_retries,
                    'mode': 'adaptive'
                },
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
                tcp_keepalive=self.enable_tcp_keepalive
            )
            
            # 创建S3客户端
            self._client = boto3.client(
                's3',
                endpoint_url=self.endpoint_url,
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                config=config
            )
            
            # 测试连接
            self._client.list_buckets()
            logger.info("Wasabi客户端初始化成功")
            
            return True
            
        except NoCredentialsError:
            logger.error("Wasabi凭证配置错误")
            return False
        except Exception as e:
            logger.error(f"Wasabi客户端初始化失败: {e}")
            return False
    
    def upload_file(self, config: UploadConfig) -> UploadResult:
        """简单上传文件（小文件）"""
        start_time = time.time()
        file_size = os.path.getsize(config.file_path)
        
        result = UploadResult(
            success=False,
            provider=self.provider.value,
            bucket_name=config.bucket_name,
            remote_key=config.remote_key,
            file_size=file_size
        )
        
        try:
            # 准备上传参数
            extra_args = {}
            if config.metadata:
                extra_args['Metadata'] = config.metadata
            
            # 上传文件
            self._client.upload_file(
                config.file_path,
                config.bucket_name,
                config.remote_key,
                ExtraArgs=extra_args
            )
            
            # 验证上传结果
            if config.enable_checksum_validation:
                if not self._verify_upload_integrity(config, file_size):
                    result.error = "文件完整性验证失败"
                    return result
            
            upload_time = time.time() - start_time
            result.success = True
            result.upload_time = upload_time
            result.upload_speed_mbps = (file_size / (1024 * 1024)) / upload_time * 8
            
            logger.info(f"Wasabi简单上传成功: {config.remote_key}, "
                       f"大小: {file_size/1024/1024:.1f}MB, "
                       f"用时: {upload_time:.1f}s")
            
        except ClientError as e:
            result.error = f"Wasabi客户端错误: {e}"
            logger.error(result.error)
        except Exception as e:
            result.error = f"Wasabi上传异常: {e}"
            logger.error(result.error)
        
        return result
    
    def upload_file_multipart(self, config: UploadConfig) -> UploadResult:
        """分片并发上传文件（大文件）"""
        start_time = time.time()
        file_size = os.path.getsize(config.file_path)
        
        result = UploadResult(
            success=False,
            provider=self.provider.value,
            bucket_name=config.bucket_name,
            remote_key=config.remote_key,
            file_size=file_size
        )
        
        # 计算分片信息
        chunk_size = config.chunk_size
        total_chunks = (file_size + chunk_size - 1) // chunk_size
        result.total_chunks = total_chunks
        
        logger.info(f"开始Wasabi分片上传: {config.remote_key}, "
                   f"文件大小: {file_size/1024/1024:.1f}MB, "
                   f"分片数: {total_chunks}, "
                   f"分片大小: {chunk_size/1024/1024:.1f}MB")
        
        try:
            # 1. 初始化分片上传
            upload_id = self._initiate_multipart_upload(config)
            if not upload_id:
                result.error = "分片上传初始化失败"
                return result
            
            # 2. 并发上传分片
            parts = self._upload_parts_concurrent(config, upload_id, total_chunks)
            
            if len(parts) != total_chunks:
                result.error = f"分片上传不完整: {len(parts)}/{total_chunks}"
                self._abort_multipart_upload(config.bucket_name, config.remote_key, upload_id)
                return result
            
            # 3. 完成分片上传
            complete_result = self._complete_multipart_upload(
                config.bucket_name, config.remote_key, upload_id, parts
            )
            
            if not complete_result:
                result.error = "分片上传完成失败"
                return result
            
            # 4. 验证上传完整性
            if config.enable_checksum_validation:
                if not self._verify_upload_integrity(config, file_size):
                    result.error = "文件完整性验证失败"
                    return result
            
            upload_time = time.time() - start_time
            result.success = True
            result.upload_time = upload_time
            result.upload_speed_mbps = (file_size / (1024 * 1024)) / upload_time * 8
            result.chunks_uploaded = len(parts)
            result.etag = complete_result.get('ETag')
            
            logger.info(f"Wasabi分片上传成功: {config.remote_key}, "
                       f"用时: {upload_time:.1f}s, "
                       f"速度: {result.upload_speed_mbps:.1f}Mbps")
            
        except Exception as e:
            result.error = f"Wasabi分片上传异常: {e}"
            logger.error(result.error)
        
        return result
    
    def _initiate_multipart_upload(self, config: UploadConfig) -> Optional[str]:
        """初始化分片上传"""
        try:
            kwargs = {
                'Bucket': config.bucket_name,
                'Key': config.remote_key
            }
            
            if config.metadata:
                kwargs['Metadata'] = config.metadata
            
            response = self._client.create_multipart_upload(**kwargs)
            upload_id = response['UploadId']
            
            logger.debug(f"分片上传初始化成功: upload_id={upload_id}")
            return upload_id
            
        except Exception as e:
            logger.error(f"分片上传初始化失败: {e}")
            return None
    
    def _upload_parts_concurrent(self, config: UploadConfig, upload_id: str, 
                               total_chunks: int) -> List[Dict[str, Any]]:
        """并发上传分片"""
        parts = []
        upload_lock = threading.Lock()
        
        def upload_part(part_number: int) -> Optional[Dict[str, Any]]:
            """上传单个分片"""
            try:
                # 计算分片范围
                start = (part_number - 1) * config.chunk_size
                end = min(start + config.chunk_size, config.file_size)
                chunk_size = end - start
                
                # 读取分片数据
                with open(config.file_path, 'rb') as f:
                    f.seek(start)
                    chunk_data = f.read(chunk_size)
                
                # 上传分片
                response = self._client.upload_part(
                    Bucket=config.bucket_name,
                    Key=config.remote_key,
                    PartNumber=part_number,
                    UploadId=upload_id,
                    Body=chunk_data
                )
                
                part_info = {
                    'ETag': response['ETag'],
                    'PartNumber': part_number
                }
                
                logger.debug(f"分片上传成功: part={part_number}/{total_chunks}, "
                           f"大小: {chunk_size/1024:.1f}KB")
                
                return part_info
                
            except Exception as e:
                logger.error(f"分片上传失败: part={part_number}, error={e}")
                return None
        
        # 使用线程池并发上传
        with ThreadPoolExecutor(max_workers=config.max_concurrent_uploads) as executor:
            future_to_part = {
                executor.submit(upload_part, i): i 
                for i in range(1, total_chunks + 1)
            }
            
            for future in as_completed(future_to_part):
                part_number = future_to_part[future]
                try:
                    part_info = future.result()
                    if part_info:
                        with upload_lock:
                            parts.append(part_info)
                except Exception as e:
                    logger.error(f"分片上传任务异常: part={part_number}, error={e}")
        
        # 按分片号排序
        parts.sort(key=lambda x: x['PartNumber'])
        
        return parts
    
    def _complete_multipart_upload(self, bucket_name: str, remote_key: str, 
                                  upload_id: str, parts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """完成分片上传"""
        try:
            multipart_upload = {
                'Parts': parts
            }
            
            response = self._client.complete_multipart_upload(
                Bucket=bucket_name,
                Key=remote_key,
                UploadId=upload_id,
                MultipartUpload=multipart_upload
            )
            
            logger.debug("分片上传完成")
            return response
            
        except Exception as e:
            logger.error(f"完成分片上传失败: {e}")
            return None
    
    def _abort_multipart_upload(self, bucket_name: str, remote_key: str, upload_id: str):
        """中止分片上传"""
        try:
            self._client.abort_multipart_upload(
                Bucket=bucket_name,
                Key=remote_key,
                UploadId=upload_id
            )
            logger.info(f"分片上传已中止: upload_id={upload_id}")
        except Exception as e:
            logger.warning(f"中止分片上传失败: {e}")
    
    def _verify_upload_integrity(self, config: UploadConfig, expected_size: int) -> bool:
        """验证上传完整性"""
        try:
            # 获取远程文件信息
            response = self._client.head_object(
                Bucket=config.bucket_name,
                Key=config.remote_key
            )
            
            remote_size = response['ContentLength']
            
            if remote_size != expected_size:
                logger.error(f"文件大小不匹配: 本地={expected_size}, 远程={remote_size}")
                return False
            
            # TODO: 可以添加MD5或其他校验和验证
            
            return True
            
        except Exception as e:
            logger.error(f"完整性验证失败: {e}")
            return False
    
    def check_file_exists(self, bucket_name: str, remote_key: str) -> bool:
        """检查文件是否存在"""
        try:
            self._client.head_object(Bucket=bucket_name, Key=remote_key)
            return True
        except ClientError as e:
            if e.response['Error']['Code'] == '404':
                return False
            logger.error(f"检查文件存在性失败: {e}")
            return False
        except Exception as e:
            logger.error(f"检查文件存在性异常: {e}")
            return False
    
    def delete_file(self, bucket_name: str, remote_key: str) -> bool:
        """删除文件"""
        try:
            self._client.delete_object(Bucket=bucket_name, Key=remote_key)
            logger.info(f"Wasabi文件删除成功: {remote_key}")
            return True
        except Exception as e:
            logger.error(f"Wasabi文件删除失败: {remote_key}, error={e}")
            return False
    
    def get_file_info(self, bucket_name: str, remote_key: str) -> Optional[Dict[str, Any]]:
        """获取文件信息"""
        try:
            response = self._client.head_object(Bucket=bucket_name, Key=remote_key)
            
            return {
                'size': response['ContentLength'],
                'etag': response['ETag'],
                'last_modified': response['LastModified'],
                'metadata': response.get('Metadata', {}),
                'content_type': response.get('ContentType', ''),
            }
        except Exception as e:
            logger.error(f"获取Wasabi文件信息失败: {remote_key}, error={e}")
            return None
```

### 火山引擎TOS存储实现

```python
# core/storage_tos.py
import tos
import os
import time
import threading
from typing import Dict, Any, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

class TOSStorage(StorageInterface):
    """
    火山引擎TOS存储实现
    
    TOS (Torch Object Storage) 是火山引擎提供的对象存储服务
    针对国内网络环境优化，提供高性能上传下载
    """
    
    def __init__(self, config: Dict[str, Any]):
        super().__init__(StorageProvider.TOS, config)
        
        self.region = config.get("region", "cn-beijing")
        self.endpoint = config.get("endpoint")
        self.access_key = config.get("access_key")
        self.secret_key = config.get("secret_key")
        
        # TOS特有配置
        self.connection_timeout = config.get("connection_timeout", 30)
        self.socket_timeout = config.get("socket_timeout", 30)
        self.max_retry_count = config.get("max_retry_count", 3)
        self.enable_crc = config.get("enable_crc", True)
    
    def initialize_client(self) -> bool:
        """初始化TOS客户端"""
        try:
            # 创建TOS客户端配置
            client_config = tos.ClientConfig(
                region=self.region,
                endpoint=self.endpoint,
                connection_timeout=self.connection_timeout,
                socket_timeout=self.socket_timeout,
                max_retry_count=self.max_retry_count,
                enable_crc=self.enable_crc
            )
            
            # 创建TOS客户端
            self._client = tos.TosClientV2(
                self.access_key,
                self.secret_key,
                client_config
            )
            
            # 测试连接
            self._client.list_buckets()
            logger.info("TOS客户端初始化成功")
            
            return True
            
        except Exception as e:
            logger.error(f"TOS客户端初始化失败: {e}")
            return False
    
    def upload_file_multipart(self, config: UploadConfig) -> UploadResult:
        """TOS分片上传实现"""
        start_time = time.time()
        file_size = os.path.getsize(config.file_path)
        
        result = UploadResult(
            success=False,
            provider=self.provider.value,
            bucket_name=config.bucket_name,
            remote_key=config.remote_key,
            file_size=file_size
        )
        
        try:
            # TOS SDK方式上传（自动分片）
            if file_size <= config.chunk_size:
                # 小文件直接上传
                with open(config.file_path, 'rb') as f:
                    upload_response = self._client.put_object(
                        bucket=config.bucket_name,
                        key=config.remote_key,
                        content=f,
                        content_length=file_size,
                        meta=config.metadata
                    )
            else:
                # 大文件使用TOS分片上传
                upload_response = self._client.upload_file(
                    bucket=config.bucket_name,
                    key=config.remote_key,
                    file_path=config.file_path,
                    part_size=config.chunk_size,
                    task_num=config.max_concurrent_uploads
                )
            
            # 验证上传结果
            if config.enable_checksum_validation:
                remote_info = self.get_file_info(config.bucket_name, config.remote_key)
                if not remote_info or remote_info['size'] != file_size:
                    result.error = "TOS文件完整性验证失败"
                    return result
            
            upload_time = time.time() - start_time
            result.success = True
            result.upload_time = upload_time
            result.upload_speed_mbps = (file_size / (1024 * 1024)) / upload_time * 8
            result.etag = getattr(upload_response, 'etag', None)
            
            logger.info(f"TOS上传成功: {config.remote_key}, "
                       f"大小: {file_size/1024/1024:.1f}MB, "
                       f"用时: {upload_time:.1f}s, "
                       f"速度: {result.upload_speed_mbps:.1f}Mbps")
            
        except Exception as e:
            result.error = f"TOS上传异常: {e}"
            logger.error(result.error)
        
        return result
    
    def upload_file(self, config: UploadConfig) -> UploadResult:
        """TOS简单上传"""
        return self.upload_file_multipart(config)  # TOS统一使用分片上传
    
    def check_file_exists(self, bucket_name: str, remote_key: str) -> bool:
        """检查TOS文件是否存在"""
        try:
            self._client.head_object(bucket=bucket_name, key=remote_key)
            return True
        except tos.exceptions.TosServerError as e:
            if e.status_code == 404:
                return False
            logger.error(f"TOS检查文件存在性失败: {e}")
            return False
        except Exception as e:
            logger.error(f"TOS检查文件存在性异常: {e}")
            return False
    
    def delete_file(self, bucket_name: str, remote_key: str) -> bool:
        """删除TOS文件"""
        try:
            self._client.delete_object(bucket=bucket_name, key=remote_key)
            logger.info(f"TOS文件删除成功: {remote_key}")
            return True
        except Exception as e:
            logger.error(f"TOS文件删除失败: {remote_key}, error={e}")
            return False
    
    def get_file_info(self, bucket_name: str, remote_key: str) -> Optional[Dict[str, Any]]:
        """获取TOS文件信息"""
        try:
            response = self._client.head_object(bucket=bucket_name, key=remote_key)
            
            return {
                'size': response.content_length,
                'etag': response.etag,
                'last_modified': response.last_modified,
                'metadata': response.meta,
                'content_type': response.content_type,
            }
        except Exception as e:
            logger.error(f"获取TOS文件信息失败: {remote_key}, error={e}")
            return None
```

### 阿里云OSS存储实现

```python
# core/storage_oss.py
import oss2
import os
import time
import threading
from typing import Dict, Any, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

class OSSStorage(StorageInterface):
    """
    阿里云OSS存储实现
    
    OSS (Object Storage Service) 是阿里云提供的对象存储服务
    提供高可靠性、高可用性的云存储服务
    """
    
    def __init__(self, config: Dict[str, Any]):
        super().__init__(StorageProvider.OSS, config)
        
        self.endpoint = config.get("endpoint")
        self.access_key_id = config.get("access_key_id")
        self.access_key_secret = config.get("access_key_secret")
        
        # OSS特有配置
        self.connect_timeout = config.get("connect_timeout", 30)
        self.read_timeout = config.get("read_timeout", 120)
        self.max_retries = config.get("max_retries", 3)
        self.enable_crc = config.get("enable_crc", True)
    
    def initialize_client(self) -> bool:
        """初始化OSS客户端"""
        try:
            # 创建OSS认证对象
            auth = oss2.Auth(self.access_key_id, self.access_key_secret)
            
            # 创建OSS服务实例（用于创建Bucket实例）
            self._auth = auth
            self._endpoint = self.endpoint
            
            # 测试连接
            service = oss2.Service(auth, self.endpoint)
            buckets = service.list_buckets()
            
            logger.info("OSS客户端初始化成功")
            return True
            
        except Exception as e:
            logger.error(f"OSS客户端初始化失败: {e}")
            return False
    
    def _get_bucket_client(self, bucket_name: str):
        """获取Bucket客户端"""
        return oss2.Bucket(
            self._auth,
            self._endpoint,
            bucket_name,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            max_retries=self.max_retries,
            enable_crc=self.enable_crc
        )
    
    def upload_file_multipart(self, config: UploadConfig) -> UploadResult:
        """OSS分片上传实现"""
        start_time = time.time()
        file_size = os.path.getsize(config.file_path)
        
        result = UploadResult(
            success=False,
            provider=self.provider.value,
            bucket_name=config.bucket_name,
            remote_key=config.remote_key,
            file_size=file_size
        )
        
        try:
            bucket = self._get_bucket_client(config.bucket_name)
            
            if file_size <= config.chunk_size:
                # 小文件直接上传
                with open(config.file_path, 'rb') as f:
                    upload_result = bucket.put_object(
                        config.remote_key,
                        f,
                        headers=config.metadata
                    )
            else:
                # 大文件分片上传
                upload_result = oss2.resumable_upload(
                    bucket,
                    config.remote_key,
                    config.file_path,
                    part_size=config.chunk_size,
                    num_threads=config.max_concurrent_uploads,
                    headers=config.metadata
                )
            
            # 验证上传结果
            if config.enable_checksum_validation:
                remote_info = self.get_file_info(config.bucket_name, config.remote_key)
                if not remote_info or remote_info['size'] != file_size:
                    result.error = "OSS文件完整性验证失败"
                    return result
            
            upload_time = time.time() - start_time
            result.success = True
            result.upload_time = upload_time
            result.upload_speed_mbps = (file_size / (1024 * 1024)) / upload_time * 8
            result.etag = getattr(upload_result, 'etag', None)
            
            logger.info(f"OSS上传成功: {config.remote_key}, "
                       f"大小: {file_size/1024/1024:.1f}MB, "
                       f"用时: {upload_time:.1f}s, "
                       f"速度: {result.upload_speed_mbps:.1f}Mbps")
            
        except Exception as e:
            result.error = f"OSS上传异常: {e}"
            logger.error(result.error)
        
        return result
    
    def upload_file(self, config: UploadConfig) -> UploadResult:
        """OSS简单上传"""
        return self.upload_file_multipart(config)  # OSS统一使用分片上传
    
    def check_file_exists(self, bucket_name: str, remote_key: str) -> bool:
        """检查OSS文件是否存在"""
        try:
            bucket = self._get_bucket_client(bucket_name)
            return bucket.object_exists(remote_key)
        except Exception as e:
            logger.error(f"OSS检查文件存在性异常: {e}")
            return False
    
    def delete_file(self, bucket_name: str, remote_key: str) -> bool:
        """删除OSS文件"""
        try:
            bucket = self._get_bucket_client(bucket_name)
            bucket.delete_object(remote_key)
            logger.info(f"OSS文件删除成功: {remote_key}")
            return True
        except Exception as e:
            logger.error(f"OSS文件删除失败: {remote_key}, error={e}")
            return False
    
    def get_file_info(self, bucket_name: str, remote_key: str) -> Optional[Dict[str, Any]]:
        """获取OSS文件信息"""
        try:
            bucket = self._get_bucket_client(bucket_name)
            metadata = bucket.head_object(remote_key)
            
            return {
                'size': metadata.content_length,
                'etag': metadata.etag,
                'last_modified': metadata.last_modified,
                'metadata': metadata.headers,
                'content_type': metadata.content_type,
            }
        except Exception as e:
            logger.error(f"获取OSS文件信息失败: {remote_key}, error={e}")
            return None
```


## 相关页面
- [[多桶并发上传：WasabiTOSOSS高性能实现]] — 总览