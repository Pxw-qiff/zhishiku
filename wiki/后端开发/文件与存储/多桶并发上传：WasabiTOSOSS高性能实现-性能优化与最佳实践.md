# 多桶并发上传：Wasabi/TOS/OSS高性能实现 — 性能优化与最佳实践

**摘要**：多桶并发上传：Wasabi/TOS/OSS高性能实现的性能优化与最佳实践部分。
**标签**：#编程 #Python #云存储 #并发上传 #Wasabi #TOS #OSS #分片上传
**创建日期**：2026-04-09
**来源**：从 [[多桶并发上传：WasabiTOSOSS高性能实现]] 拆分

---

## 性能优化与最佳实践

### 连接池与内存优化

```python
# core/upload_optimizer.py
import gc
import psutil
import threading
from typing import Dict, Any, List, Tuple
import time

class UploadOptimizer:
    """
    上传性能优化器
    
    功能：
    1. 动态调整并发参数
    2. 内存使用监控和优化
    3. 网络连接池管理
    4. 上传速度优化建议
    """
    
    def __init__(self):
        self.performance_metrics: List[Dict[str, Any]] = []
        self.memory_threshold = 0.8  # 内存使用率阈值
        self.optimal_chunk_size = 5 * 1024 * 1024  # 5MB
        self.optimal_concurrency = 8
    
    def optimize_upload_config(self, file_size: int, available_memory: int, 
                             network_bandwidth_mbps: float = None) -> Dict[str, Any]:
        """优化上传配置"""
        config = {}
        
        # 1. 动态分片大小
        chunk_size = self._calculate_optimal_chunk_size(file_size, available_memory)
        config["chunk_size"] = chunk_size
        
        # 2. 动态并发数
        concurrency = self._calculate_optimal_concurrency(
            file_size, chunk_size, network_bandwidth_mbps
        )
        config["max_concurrent_uploads"] = concurrency
        
        # 3. 内存使用策略
        if psutil.virtual_memory().percent > self.memory_threshold * 100:
            config["enable_memory_optimization"] = True
            config["chunk_size"] = min(chunk_size, 2 * 1024 * 1024)  # 降至2MB
            config["max_concurrent_uploads"] = max(concurrency // 2, 2)  # 减半并发
        
        logger.info(f"上传配置优化: 分片={config['chunk_size']/1024/1024:.1f}MB, "
                   f"并发={config['max_concurrent_uploads']}")
        
        return config
    
    def _calculate_optimal_chunk_size(self, file_size: int, available_memory: int) -> int:
        """计算最佳分片大小"""
        # 基于文件大小调整分片
        if file_size < 50 * 1024 * 1024:  # < 50MB
            base_chunk_size = 1 * 1024 * 1024  # 1MB
        elif file_size < 500 * 1024 * 1024:  # < 500MB
            base_chunk_size = 5 * 1024 * 1024  # 5MB
        elif file_size < 5 * 1024 * 1024 * 1024:  # < 5GB
            base_chunk_size = 10 * 1024 * 1024  # 10MB
        else:
            base_chunk_size = 20 * 1024 * 1024  # 20MB
        
        # 基于可用内存调整
        memory_limit = available_memory * 0.1  # 使用10%可用内存
        max_chunk_by_memory = max(memory_limit // 8, 1024 * 1024)  # 至少1MB
        
        return min(base_chunk_size, int(max_chunk_by_memory))
    
    def _calculate_optimal_concurrency(self, file_size: int, chunk_size: int, 
                                     bandwidth_mbps: float = None) -> int:
        """计算最佳并发数"""
        # 基于文件分片数量
        total_chunks = (file_size + chunk_size - 1) // chunk_size
        base_concurrency = min(total_chunks, 16)  # 最多16个并发
        
        # 基于带宽调整（如果已知）
        if bandwidth_mbps:
            # 每个连接假设能使用1-5Mbps
            optimal_by_bandwidth = int(bandwidth_mbps / 3)
            base_concurrency = min(base_concurrency, max(optimal_by_bandwidth, 2))
        
        # 基于系统资源调整
        cpu_count = psutil.cpu_count()
        memory_percent = psutil.virtual_memory().percent
        
        if memory_percent > 80:
            base_concurrency = max(base_concurrency // 2, 2)
        elif cpu_count and base_concurrency > cpu_count * 2:
            base_concurrency = cpu_count * 2
        
        return max(min(base_concurrency, 12), 2)  # 限制在2-12之间
    
    def monitor_upload_performance(self, provider: str, upload_result: UploadResult, 
                                 system_metrics: Dict[str, float]):
        """监控上传性能"""
        metric = {
            "timestamp": time.time(),
            "provider": provider,
            "file_size_mb": upload_result.file_size / (1024 * 1024),
            "upload_time": upload_result.upload_time,
            "speed_mbps": upload_result.upload_speed_mbps,
            "success": upload_result.success,
            "chunks_uploaded": upload_result.chunks_uploaded,
            "total_chunks": upload_result.total_chunks,
            "cpu_percent": system_metrics.get("cpu_percent", 0),
            "memory_percent": system_metrics.get("memory_percent", 0),
            "network_io": system_metrics.get("network_io", 0)
        }
        
        self.performance_metrics.append(metric)
        
        # 限制历史记录长度
        if len(self.performance_metrics) > 500:
            self.performance_metrics = self.performance_metrics[-500:]
    
    def get_performance_recommendations(self) -> List[str]:
        """获取性能优化建议"""
        if len(self.performance_metrics) < 10:
            return ["数据不足，需要更多上传记录来提供建议"]
        
        recommendations = []
        recent_metrics = self.performance_metrics[-50:]  # 最近50次
        
        # 分析成功率
        success_rate = sum(1 for m in recent_metrics if m["success"]) / len(recent_metrics)
        if success_rate < 0.9:
            recommendations.append("上传成功率较低，建议检查网络连接和存储服务配置")
        
        # 分析上传速度
        speeds = [m["speed_mbps"] for m in recent_metrics if m["success"] and m["speed_mbps"] > 0]
        if speeds:
            avg_speed = sum(speeds) / len(speeds)
            if avg_speed < 5:
                recommendations.append("上传速度较慢，建议增加并发数或检查网络带宽")
            elif avg_speed > 50:
                recommendations.append("上传速度良好，当前配置较为优化")
        
        # 分析内存使用
        memory_usage = [m["memory_percent"] for m in recent_metrics]
        avg_memory = sum(memory_usage) / len(memory_usage)
        if avg_memory > 85:
            recommendations.append("内存使用率高，建议降低并发数或减小分片大小")
        
        # 分析按存储服务的性能差异
        provider_speeds = {}
        for metric in recent_metrics:
            if metric["success"] and metric["speed_mbps"] > 0:
                provider = metric["provider"]
                if provider not in provider_speeds:
                    provider_speeds[provider] = []
                provider_speeds[provider].append(metric["speed_mbps"])
        
        if len(provider_speeds) > 1:
            avg_speeds = {p: sum(speeds)/len(speeds) for p, speeds in provider_speeds.items()}
            fastest = max(avg_speeds, key=avg_speeds.get)
            slowest = min(avg_speeds, key=avg_speeds.get)
            
            if avg_speeds[fastest] / avg_speeds[slowest] > 2:
                recommendations.append(f"{fastest}上传速度明显快于{slowest}，建议优先使用{fastest}")
        
        return recommendations if recommendations else ["当前上传性能良好，无需特别优化"]
    
    def trigger_memory_cleanup(self):
        """触发内存清理"""
        try:
            # 强制垃圾回收
            gc.collect()
            
            # 获取内存使用情况
            memory_info = psutil.virtual_memory()
            logger.info(f"内存清理后使用率: {memory_info.percent:.1f}%")
            
            return memory_info.percent < 85  # 返回是否清理成功
        except Exception as e:
            logger.error(f"内存清理失败: {e}")
            return False
```


## 相关页面
- [[多桶并发上传：WasabiTOSOSS高性能实现]] — 总览