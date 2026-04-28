# 多桶并发上传：Wasabi/TOS/OSS高性能实现 — 多桶并发上传管理器

**摘要**：多桶并发上传：Wasabi/TOS/OSS高性能实现的多桶并发上传管理器部分。
**标签**：#编程 #Python #云存储 #并发上传 #Wasabi #TOS #OSS #分片上传
**创建日期**：2026-04-09
**来源**：从 [[多桶并发上传：WasabiTOSOSS高性能实现]] 拆分

---

## 多桶并发上传管理器

### 统一上传协调器

```python
# core/multi_storage_uploader.py
import asyncio
import time
import threading
from typing import Dict, Any, List, Optional, Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from core.storage_interface import StorageInterface, UploadConfig, UploadResult
from core.storage_wasabi import WasabiStorage
from core.storage_tos import TOSStorage
from core.storage_oss import OSSStorage

@dataclass
class MultiUploadConfig:
    """多存储上传配置"""
    file_path: str
    remote_key: str
    storage_configs: Dict[str, Dict[str, Any]]  # 存储配置
    concurrent_uploads: bool = True             # 是否并发上传
    require_all_success: bool = False           # 是否要求全部成功
    min_success_count: int = 1                  # 最少成功数量
    progress_callback: Optional[Callable] = None
    metadata: Optional[Dict[str, str]] = None

@dataclass  
class MultiUploadResult:
    """多存储上传结果"""
    success: bool
    total_storages: int
    successful_uploads: List[UploadResult] = field(default_factory=list)
    failed_uploads: List[UploadResult] = field(default_factory=list)
    total_upload_time: float = 0.0
    overall_speed_mbps: float = 0.0

class MultiStorageUploader:
    """
    多存储并发上传管理器
    
    功能：
    1. 统一管理多个存储服务的上传
    2. 支持并发上传提升效率
    3. 灵活的成功策略配置
    4. 统一的进度回调和监控
    """
    
    def __init__(self):
        self.storage_clients: Dict[str, StorageInterface] = {}
        self.upload_history: List[MultiUploadResult] = []
        self._lock = threading.Lock()
    
    def initialize_storages(self, storage_configs: Dict[str, Dict[str, Any]]) -> Dict[str, bool]:
        """初始化存储客户端"""
        results = {}
        
        for provider_name, config in storage_configs.items():
            try:
                # 根据提供商创建相应的存储客户端
                if provider_name.lower() == "wasabi":
                    client = WasabiStorage(config)
                elif provider_name.lower() == "tos":
                    client = TOSStorage(config)
                elif provider_name.lower() == "oss":
                    client = OSSStorage(config)
                else:
                    logger.error(f"不支持的存储提供商: {provider_name}")
                    results[provider_name] = False
                    continue
                
                # 初始化客户端
                if client.initialize_client():
                    self.storage_clients[provider_name] = client
                    results[provider_name] = True
                    logger.info(f"存储客户端初始化成功: {provider_name}")
                else:
                    results[provider_name] = False
                    logger.error(f"存储客户端初始化失败: {provider_name}")
                
            except Exception as e:
                logger.error(f"存储客户端创建异常: {provider_name}, error={e}")
                results[provider_name] = False
        
        initialized_count = sum(1 for r in results.values() if r)
        logger.info(f"存储客户端初始化完成: {initialized_count}/{len(storage_configs)}")
        
        return results
    
    def upload_file(self, config: MultiUploadConfig) -> MultiUploadResult:
        """执行多存储上传"""
        start_time = time.time()
        
        # 获取文件信息
        file_size = os.path.getsize(config.file_path)
        
        result = MultiUploadResult(
            success=False,
            total_storages=len(config.storage_configs)
        )
        
        logger.info(f"开始多存储上传: {config.remote_key}, "
                   f"文件大小: {file_size/1024/1024:.1f}MB, "
                   f"存储服务: {list(config.storage_configs.keys())}")
        
        if config.concurrent_uploads:
            # 并发上传
            upload_results = self._upload_concurrent(config, file_size)
        else:
            # 顺序上传
            upload_results = self._upload_sequential(config, file_size)
        
        # 分析上传结果
        successful_results = [r for r in upload_results if r.success]
        failed_results = [r for r in upload_results if not r.success]
        
        result.successful_uploads = successful_results
        result.failed_uploads = failed_results
        
        # 判断整体成功条件
        success_count = len(successful_results)
        
        if config.require_all_success:
            result.success = success_count == len(config.storage_configs)
        else:
            result.success = success_count >= config.min_success_count
        
        # 计算总体性能指标
        total_time = time.time() - start_time
        result.total_upload_time = total_time
        
        if successful_results:
            # 基于成功上传计算平均速度
            avg_speed = sum(r.upload_speed_mbps for r in successful_results) / len(successful_results)
            result.overall_speed_mbps = avg_speed
        
        # 记录上传历史
        with self._lock:
            self.upload_history.append(result)
            if len(self.upload_history) > 1000:
                self.upload_history = self.upload_history[-1000:]
        
        logger.info(f"多存储上传完成: {config.remote_key}, "
                   f"成功: {success_count}/{len(config.storage_configs)}, "
                   f"用时: {total_time:.1f}s, "
                   f"整体成功: {result.success}")
        
        return result
    
    def _upload_concurrent(self, config: MultiUploadConfig, file_size: int) -> List[UploadResult]:
        """并发上传到多个存储"""
        upload_results = []
        
        def upload_to_storage(provider_name: str, storage_config: Dict[str, Any]) -> UploadResult:
            """上传到单个存储"""
            if provider_name not in self.storage_clients:
                return UploadResult(
                    success=False,
                    provider=provider_name,
                    bucket_name="",
                    remote_key=config.remote_key,
                    error="存储客户端未初始化"
                )
            
            storage_client = self.storage_clients[provider_name]
            
            # 创建上传配置
            upload_config = UploadConfig(
                file_path=config.file_path,
                remote_key=config.remote_key,
                bucket_name=storage_config["bucket_name"],
                chunk_size=storage_config.get("chunk_size", 5 * 1024 * 1024),
                max_concurrent_uploads=storage_config.get("max_concurrent_uploads", 8),
                enable_checksum_validation=storage_config.get("enable_checksum_validation", True),
                metadata=config.metadata
            )
            
            try:
                # 选择上传方式
                if file_size > upload_config.chunk_size * 2:
                    # 大文件使用分片上传
                    return storage_client.upload_file_multipart(upload_config)
                else:
                    # 小文件使用简单上传
                    return storage_client.upload_file(upload_config)
                    
            except Exception as e:
                return UploadResult(
                    success=False,
                    provider=provider_name,
                    bucket_name=upload_config.bucket_name,
                    remote_key=config.remote_key,
                    file_size=file_size,
                    error=f"上传异常: {e}"
                )
        
        # 使用线程池并发上传
        max_workers = min(len(config.storage_configs), 3)  # 限制最大并发数
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_provider = {
                executor.submit(upload_to_storage, provider_name, storage_config): provider_name
                for provider_name, storage_config in config.storage_configs.items()
            }
            
            for future in as_completed(future_to_provider):
                provider_name = future_to_provider[future]
                try:
                    result = future.result()
                    upload_results.append(result)
                    
                    # 调用进度回调
                    if config.progress_callback:
                        config.progress_callback(provider_name, result)
                        
                except Exception as e:
                    logger.error(f"并发上传任务异常: {provider_name}, error={e}")
                    error_result = UploadResult(
                        success=False,
                        provider=provider_name,
                        bucket_name="",
                        remote_key=config.remote_key,
                        error=f"任务执行异常: {e}"
                    )
                    upload_results.append(error_result)
        
        return upload_results
    
    def _upload_sequential(self, config: MultiUploadConfig, file_size: int) -> List[UploadResult]:
        """顺序上传到多个存储"""
        upload_results = []
        
        for provider_name, storage_config in config.storage_configs.items():
            if provider_name not in self.storage_clients:
                result = UploadResult(
                    success=False,
                    provider=provider_name,
                    bucket_name="",
                    remote_key=config.remote_key,
                    error="存储客户端未初始化"
                )
                upload_results.append(result)
                continue
            
            storage_client = self.storage_clients[provider_name]
            
            # 创建上传配置
            upload_config = UploadConfig(
                file_path=config.file_path,
                remote_key=config.remote_key,
                bucket_name=storage_config["bucket_name"],
                chunk_size=storage_config.get("chunk_size", 5 * 1024 * 1024),
                max_concurrent_uploads=storage_config.get("max_concurrent_uploads", 8),
                enable_checksum_validation=storage_config.get("enable_checksum_validation", True),
                metadata=config.metadata
            )
            
            try:
                # 执行上传
                if file_size > upload_config.chunk_size * 2:
                    result = storage_client.upload_file_multipart(upload_config)
                else:
                    result = storage_client.upload_file(upload_config)
                
                upload_results.append(result)
                
                # 调用进度回调
                if config.progress_callback:
                    config.progress_callback(provider_name, result)
                
                logger.info(f"顺序上传完成: {provider_name}, 成功: {result.success}")
                
            except Exception as e:
                logger.error(f"顺序上传异常: {provider_name}, error={e}")
                error_result = UploadResult(
                    success=False,
                    provider=provider_name,
                    bucket_name=upload_config.bucket_name,
                    remote_key=config.remote_key,
                    file_size=file_size,
                    error=f"上传异常: {e}"
                )
                upload_results.append(error_result)
        
        return upload_results
    
    def check_file_consistency(self, bucket_configs: Dict[str, str], remote_key: str) -> Dict[str, Any]:
        """检查多存储间文件一致性"""
        consistency_report = {
            "remote_key": remote_key,
            "total_storages": len(bucket_configs),
            "consistent_files": 0,
            "inconsistent_files": [],
            "missing_files": [],
            "file_info": {}
        }
        
        for provider_name, bucket_name in bucket_configs.items():
            if provider_name not in self.storage_clients:
                consistency_report["missing_files"].append({
                    "provider": provider_name,
                    "reason": "存储客户端未初始化"
                })
                continue
            
            storage_client = self.storage_clients[provider_name]
            
            try:
                # 检查文件是否存在
                if not storage_client.check_file_exists(bucket_name, remote_key):
                    consistency_report["missing_files"].append({
                        "provider": provider_name,
                        "bucket": bucket_name,
                        "reason": "文件不存在"
                    })
                    continue
                
                # 获取文件信息
                file_info = storage_client.get_file_info(bucket_name, remote_key)
                if file_info:
                    consistency_report["file_info"][provider_name] = file_info
                    consistency_report["consistent_files"] += 1
                else:
                    consistency_report["inconsistent_files"].append({
                        "provider": provider_name,
                        "bucket": bucket_name,
                        "reason": "无法获取文件信息"
                    })
                
            except Exception as e:
                logger.error(f"检查文件一致性异常: {provider_name}, error={e}")
                consistency_report["inconsistent_files"].append({
                    "provider": provider_name,
                    "bucket": bucket_name,
                    "reason": f"检查异常: {e}"
                })
        
        # 分析文件大小一致性
        file_sizes = [info["size"] for info in consistency_report["file_info"].values()]
        if len(set(file_sizes)) <= 1:
            consistency_report["size_consistent"] = True
        else:
            consistency_report["size_consistent"] = False
            consistency_report["size_details"] = {
                provider: info["size"] 
                for provider, info in consistency_report["file_info"].items()
            }
        
        return consistency_report
    
    def get_upload_statistics(self) -> Dict[str, Any]:
        """获取上传统计信息"""
        if not self.upload_history:
            return {"message": "暂无上传记录"}
        
        recent_uploads = self.upload_history[-100:]  # 最近100次上传
        
        total_uploads = len(recent_uploads)
        successful_uploads = sum(1 for r in recent_uploads if r.success)
        
        # 按存储服务统计成功率
        provider_stats = {}
        for upload_result in recent_uploads:
            for success_result in upload_result.successful_uploads:
                provider = success_result.provider
                if provider not in provider_stats:
                    provider_stats[provider] = {"success": 0, "total": 0}
                provider_stats[provider]["success"] += 1
                provider_stats[provider]["total"] += 1
            
            for failed_result in upload_result.failed_uploads:
                provider = failed_result.provider
                if provider not in provider_stats:
                    provider_stats[provider] = {"success": 0, "total": 0}
                provider_stats[provider]["total"] += 1
        
        # 计算各服务成功率
        provider_success_rates = {}
        for provider, stats in provider_stats.items():
            if stats["total"] > 0:
                success_rate = stats["success"] / stats["total"] * 100
                provider_success_rates[provider] = f"{success_rate:.1f}%"
            else:
                provider_success_rates[provider] = "0%"
        
        # 计算平均速度
        speeds = [r.overall_speed_mbps for r in recent_uploads if r.overall_speed_mbps > 0]
        avg_speed = sum(speeds) / len(speeds) if speeds else 0
        
        return {
            "总上传次数": total_uploads,
            "成功次数": successful_uploads,
            "整体成功率": f"{successful_uploads / total_uploads * 100:.1f}%" if total_uploads > 0 else "0%",
            "平均上传速度": f"{avg_speed:.1f} Mbps",
            "各存储服务成功率": provider_success_rates
        }
    
    def cleanup_resources(self):
        """清理资源"""
        for provider_name, storage_client in self.storage_clients.items():
            try:
                storage_client.cleanup_resources()
                logger.info(f"存储客户端资源清理完成: {provider_name}")
            except Exception as e:
                logger.warning(f"存储客户端资源清理失败: {provider_name}, error={e}")

# 全局多存储上传器实例
multi_storage_uploader = MultiStorageUploader()
```


## 相关页面
- [[多桶并发上传：WasabiTOSOSS高性能实现]] — 总览