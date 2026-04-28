# yt-dlp并发下载优化与子进程隔离防崩溃 — 并发优化与性能提升

**摘要**：yt-dlp并发下载优化与子进程隔离防崩溃的并发优化与性能提升部分。
**标签**：#编程 #Python #yt-dlp #并发下载 #子进程隔离 #崩溃防护
**创建日期**：2026-04-09
**来源**：从 [[yt-dlp并发下载优化与子进程隔离防崩溃]] 拆分

---

## 并发优化与性能提升

### 分片并发下载配置

```python
# core/download_optimizer.py
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import logging

logger = logging.getLogger(__name__)

@dataclass
class PerformanceMetrics:
    """性能指标"""
    total_download_time: float = 0.0
    average_speed_mbps: float = 0.0
    concurrent_fragments: int = 0
    retry_count: int = 0
    proxy_used: bool = False
    file_sizes: Dict[str, int] = field(default_factory=dict)

class DownloadOptimizer:
    """
    下载优化器
    
    功能：
    1. 动态调整并发分片数量
    2. 网络状况检测和代理选择
    3. 下载性能监控和优化建议
    """
    
    def __init__(self):
        self.performance_history: List[PerformanceMetrics] = []
        self.optimal_fragment_count = 8
        self.proxy_performance: Dict[str, float] = {}
    
    def optimize_download_config(self, base_config: DownloadConfig, 
                                video_info: Dict[str, Any] = None) -> DownloadConfig:
        """
        优化下载配置
        
        Args:
            base_config: 基础配置
            video_info: 视频信息（可选）
            
        Returns:
            优化后的配置
        """
        optimized_config = base_config
        
        # 1. 动态调整并发分片数
        optimal_fragments = self._calculate_optimal_fragments(video_info)
        optimized_config.max_concurrent_fragments = optimal_fragments
        
        # 2. 选择最佳代理
        optimal_proxy = self._select_optimal_proxy()
        if optimal_proxy:
            optimized_config.proxy_url = optimal_proxy
        
        # 3. 调整质量设置（基于历史性能）
        optimal_quality = self._adjust_quality_setting(base_config.quality_preference)
        optimized_config.quality_preference = optimal_quality
        
        # 4. 动态超时设置
        optimal_timeout = self._calculate_optimal_timeout(video_info)
        optimized_config.download_timeout = optimal_timeout
        
        logger.info(f"配置优化完成: fragments={optimal_fragments}, "
                   f"proxy={'是' if optimal_proxy else '否'}, "
                   f"timeout={optimal_timeout}s")
        
        return optimized_config
    
    def _calculate_optimal_fragments(self, video_info: Dict[str, Any] = None) -> int:
        """计算最佳分片数量"""
        if not self.performance_history:
            return 8  # 默认值
        
        # 分析历史性能数据
        recent_metrics = self.performance_history[-10:]  # 最近10次
        
        # 按分片数量分组分析
        fragment_performance = {}
        for metric in recent_metrics:
            fragments = metric.concurrent_fragments
            if fragments not in fragment_performance:
                fragment_performance[fragments] = []
            fragment_performance[fragments].append(metric.average_speed_mbps)
        
        # 找到性能最佳的分片数
        best_fragments = 8
        best_speed = 0.0
        
        for fragments, speeds in fragment_performance.items():
            avg_speed = sum(speeds) / len(speeds)
            if avg_speed > best_speed:
                best_speed = avg_speed
                best_fragments = fragments
        
        # 考虑视频大小进行微调
        if video_info and video_info.get("filesize"):
            file_size_mb = video_info["filesize"] / (1024 * 1024)
            if file_size_mb < 50:  # 小文件
                return min(best_fragments, 4)
            elif file_size_mb > 500:  # 大文件
                return min(best_fragments * 2, 16)
        
        return max(min(best_fragments, 16), 2)  # 限制在2-16之间
    
    def _select_optimal_proxy(self) -> Optional[str]:
        """选择最佳代理"""
        if not self.proxy_performance:
            return None
        
        # 选择平均速度最快的代理
        best_proxy = max(self.proxy_performance.items(), key=lambda x: x[1])
        
        # 只有当代理明显更快时才使用
        if best_proxy[1] > 1.2:  # 比无代理快20%以上
            return best_proxy[0]
        
        return None
    
    def _adjust_quality_setting(self, base_quality: str) -> str:
        """调整质量设置"""
        if not self.performance_history:
            return base_quality
        
        # 分析最近的下载速度
        recent_speeds = [m.average_speed_mbps for m in self.performance_history[-5:]]
        avg_speed = sum(recent_speeds) / len(recent_speeds)
        
        # 根据网络速度调整质量
        if avg_speed < 2.0:  # 网速较慢
            return "best[height<=480]"
        elif avg_speed > 10.0:  # 网速很快
            return "best[height<=1080]"
        else:
            return "best[height<=720]"  # 默认
    
    def _calculate_optimal_timeout(self, video_info: Dict[str, Any] = None) -> int:
        """计算最佳超时时间"""
        base_timeout = 1800  # 30分钟基础超时
        
        if video_info and video_info.get("duration"):
            # 根据视频时长调整超时
            duration_minutes = video_info["duration"] / 60
            dynamic_timeout = int(duration_minutes * 60 + 600)  # 视频时长 + 10分钟缓冲
            return max(min(dynamic_timeout, 3600), base_timeout)  # 限制在30分钟-1小时
        
        return base_timeout
    
    def record_performance(self, config: DownloadConfig, result: Dict[str, Any], 
                          download_time: float):
        """记录下载性能"""
        if not result["success"]:
            return
        
        # 计算下载速度
        total_size = sum(
            os.path.getsize(path) for path in result["downloaded_files"].values()
            if os.path.exists(path)
        )
        
        speed_mbps = (total_size / (1024 * 1024)) / download_time * 8 if download_time > 0 else 0
        
        # 创建性能指标
        metrics = PerformanceMetrics(
            total_download_time=download_time,
            average_speed_mbps=speed_mbps,
            concurrent_fragments=config.max_concurrent_fragments,
            retry_count=result.get("retry_count", 0),
            proxy_used=bool(config.proxy_url),
            file_sizes={k: os.path.getsize(v) for k, v in result["downloaded_files"].items()}
        )
        
        # 添加到历史记录
        self.performance_history.append(metrics)
        
        # 限制历史记录长度
        if len(self.performance_history) > 100:
            self.performance_history = self.performance_history[-100:]
        
        # 更新代理性能记录
        if config.proxy_url:
            if config.proxy_url not in self.proxy_performance:
                self.proxy_performance[config.proxy_url] = speed_mbps
            else:
                # 使用指数移动平均
                old_speed = self.proxy_performance[config.proxy_url]
                self.proxy_performance[config.proxy_url] = old_speed * 0.7 + speed_mbps * 0.3
        
        logger.info(f"性能记录: 速度={speed_mbps:.2f}Mbps, "
                   f"分片数={config.max_concurrent_fragments}, "
                   f"用时={download_time:.1f}s")
    
    def get_performance_report(self) -> Dict[str, Any]:
        """获取性能报告"""
        if not self.performance_history:
            return {"message": "暂无性能数据"}
        
        recent_metrics = self.performance_history[-20:]  # 最近20次
        
        speeds = [m.average_speed_mbps for m in recent_metrics]
        times = [m.total_download_time for m in recent_metrics]
        fragments = [m.concurrent_fragments for m in recent_metrics]
        
        return {
            "总下载次数": len(self.performance_history),
            "最近20次统计": {
                "平均速度": f"{sum(speeds) / len(speeds):.2f} Mbps",
                "平均用时": f"{sum(times) / len(times):.1f} 秒",
                "最佳分片数": max(set(fragments), key=fragments.count),
                "成功率": f"{len([m for m in recent_metrics if m.retry_count == 0]) / len(recent_metrics) * 100:.1f}%"
            },
            "代理性能": {
                proxy: f"{speed:.2f} Mbps" 
                for proxy, speed in sorted(self.proxy_performance.items(), 
                                         key=lambda x: x[1], reverse=True)
            } if self.proxy_performance else "无代理使用记录"
        }

# 全局优化器实例
download_optimizer = DownloadOptimizer()
```


## 相关页面
- [[yt-dlp并发下载优化与子进程隔离防崩溃]] — 总览