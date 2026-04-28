# yt-dlp并发下载优化与子进程隔离防崩溃 — 错误处理与恢复机制

**摘要**：yt-dlp并发下载优化与子进程隔离防崩溃的错误处理与恢复机制部分。
**标签**：#编程 #Python #yt-dlp #并发下载 #子进程隔离 #崩溃防护
**创建日期**：2026-04-09
**来源**：从 [[yt-dlp并发下载优化与子进程隔离防崩溃]] 拆分

---

## 错误处理与恢复机制

### 智能重试策略

```python
# core/download_recovery.py
import time
import json
import os
import logging
from typing import Dict, Any, List, Optional, Callable
from enum import Enum
from dataclasses import dataclass

logger = logging.getLogger(__name__)

class ErrorType(Enum):
    """错误类型枚举"""
    NETWORK_ERROR = "network_error"
    SUBPROCESS_CRASH = "subprocess_crash"
    TIMEOUT_ERROR = "timeout_error"
    PROXY_ERROR = "proxy_error"
    FORMAT_ERROR = "format_error"
    PERMISSION_ERROR = "permission_error"
    QUOTA_EXCEEDED = "quota_exceeded"
    UNKNOWN_ERROR = "unknown_error"

@dataclass
class RecoveryAction:
    """恢复动作"""
    action_type: str
    parameters: Dict[str, Any]
    priority: int = 1  # 优先级，数字越小优先级越高

class DownloadRecoveryManager:
    """
    下载恢复管理器
    
    功能：
    1. 错误分类和根因分析
    2. 智能重试策略制定
    3. 自动恢复动作执行
    4. 失败模式统计和优化
    """
    
    def __init__(self):
        self.error_patterns = self._initialize_error_patterns()
        self.recovery_strategies = self._initialize_recovery_strategies()
        self.failure_history: List[Dict[str, Any]] = []
    
    def analyze_error(self, error_message: str, subprocess_info: Dict[str, Any] = None) -> ErrorType:
        """分析错误类型"""
        error_message_lower = error_message.lower()
        
        # 网络相关错误
        network_keywords = ["connection", "network", "timeout", "dns", "resolve", "unreachable"]
        if any(keyword in error_message_lower for keyword in network_keywords):
            return ErrorType.NETWORK_ERROR
        
        # 代理相关错误  
        proxy_keywords = ["proxy", "socks", "tunnel", "407", "authentication"]
        if any(keyword in error_message_lower for keyword in proxy_keywords):
            return ErrorType.PROXY_ERROR
        
        # 子进程崩溃
        if subprocess_info:
            return_code = subprocess_info.get("return_code")
            if return_code and return_code < 0:  # 信号终止
                return ErrorType.SUBPROCESS_CRASH
        
        # 超时错误
        if "timeout" in error_message_lower or "超时" in error_message:
            return ErrorType.TIMEOUT_ERROR
        
        # 格式/视频不可用错误
        format_keywords = ["format", "unavailable", "private", "deleted", "not available"]
        if any(keyword in error_message_lower for keyword in format_keywords):
            return ErrorType.FORMAT_ERROR
        
        # 权限错误
        permission_keywords = ["permission", "access", "forbidden", "401", "403"]
        if any(keyword in error_message_lower for keyword in permission_keywords):
            return ErrorType.PERMISSION_ERROR
        
        # 配额超限
        quota_keywords = ["quota", "rate limit", "too many", "429"]
        if any(keyword in error_message_lower for keyword in quota_keywords):
            return ErrorType.QUOTA_EXCEEDED
        
        return ErrorType.UNKNOWN_ERROR
    
    def create_recovery_plan(self, error_type: ErrorType, config: DownloadConfig, 
                           attempt_count: int) -> List[RecoveryAction]:
        """创建恢复计划"""
        strategy = self.recovery_strategies.get(error_type, [])
        
        recovery_actions = []
        
        for action_template in strategy:
            # 根据尝试次数调整参数
            action = self._customize_action(action_template, config, attempt_count)
            if action:
                recovery_actions.append(action)
        
        # 按优先级排序
        recovery_actions.sort(key=lambda x: x.priority)
        
        return recovery_actions
    
    def apply_recovery_actions(self, actions: List[RecoveryAction], 
                             config: DownloadConfig) -> DownloadConfig:
        """应用恢复动作"""
        modified_config = config
        
        for action in actions:
            logger.info(f"执行恢复动作: {action.action_type}")
            
            if action.action_type == "switch_proxy":
                modified_config = self._apply_proxy_switch(modified_config, action.parameters)
            
            elif action.action_type == "reduce_concurrency":
                modified_config = self._apply_concurrency_reduction(modified_config, action.parameters)
            
            elif action.action_type == "increase_timeout":
                modified_config = self._apply_timeout_increase(modified_config, action.parameters)
            
            elif action.action_type == "change_quality":
                modified_config = self._apply_quality_change(modified_config, action.parameters)
            
            elif action.action_type == "wait_cooldown":
                self._apply_cooldown_wait(action.parameters)
            
            elif action.action_type == "clear_cache":
                self._apply_cache_clear(modified_config, action.parameters)
        
        return modified_config
    
    def _apply_proxy_switch(self, config: DownloadConfig, params: Dict[str, Any]) -> DownloadConfig:
        """切换代理"""
        from core.proxy_manager import proxy_manager
        
        exclude_proxies = [config.proxy_url] if config.proxy_url else []
        
        if params.get("use_best"):
            new_proxy = proxy_manager.get_best_proxy(exclude_proxies)
        else:
            new_proxy = proxy_manager.get_random_proxy(exclude_proxies)
        
        if new_proxy:
            logger.info(f"切换代理: {config.proxy_url} -> {new_proxy}")
            config.proxy_url = new_proxy
        else:
            logger.warning("无可用代理，移除代理设置")
            config.proxy_url = None
        
        return config
    
    def _apply_concurrency_reduction(self, config: DownloadConfig, params: Dict[str, Any]) -> DownloadConfig:
        """降低并发数"""
        reduction_factor = params.get("factor", 0.5)
        new_fragments = max(int(config.max_concurrent_fragments * reduction_factor), 1)
        
        logger.info(f"降低并发数: {config.max_concurrent_fragments} -> {new_fragments}")
        config.max_concurrent_fragments = new_fragments
        
        return config
    
    def _apply_timeout_increase(self, config: DownloadConfig, params: Dict[str, Any]) -> DownloadConfig:
        """增加超时时间"""
        increase_factor = params.get("factor", 1.5)
        new_timeout = int(config.download_timeout * increase_factor)
        new_subprocess_timeout = int(config.subprocess_timeout * increase_factor)
        
        logger.info(f"增加超时时间: {config.download_timeout}s -> {new_timeout}s")
        config.download_timeout = min(new_timeout, 3600)  # 最大1小时
        config.subprocess_timeout = min(new_subprocess_timeout, 4200)  # 最大70分钟
        
        return config
    
    def _apply_quality_change(self, config: DownloadConfig, params: Dict[str, Any]) -> DownloadConfig:
        """改变视频质量"""
        new_quality = params.get("quality", "worst[height>=360]")
        
        logger.info(f"降低视频质量: {config.quality_preference} -> {new_quality}")
        config.quality_preference = new_quality
        
        return config
    
    def _apply_cooldown_wait(self, params: Dict[str, Any]):
        """等待冷却"""
        wait_time = params.get("seconds", 30)
        logger.info(f"冷却等待: {wait_time}秒")
        time.sleep(wait_time)
    
    def _apply_cache_clear(self, config: DownloadConfig, params: Dict[str, Any]):
        """清理缓存"""
        cache_dirs = params.get("dirs", ["~/.cache/yt-dlp"])
        
        for cache_dir in cache_dirs:
            expanded_dir = os.path.expanduser(cache_dir)
            if os.path.exists(expanded_dir):
                try:
                    import shutil
                    shutil.rmtree(expanded_dir)
                    logger.info(f"缓存已清理: {expanded_dir}")
                except Exception as e:
                    logger.warning(f"缓存清理失败: {expanded_dir}, error={e}")
    
    def _initialize_error_patterns(self) -> Dict[ErrorType, List[str]]:
        """初始化错误模式"""
        return {
            ErrorType.NETWORK_ERROR: [
                "connection.*reset", "connection.*refused", "network.*unreachable",
                "dns.*resolution", "timeout.*occurred"
            ],
            ErrorType.PROXY_ERROR: [
                "proxy.*error", "407.*authentication", "socks.*failed",
                "tunnel.*connection.*failed"
            ],
            ErrorType.SUBPROCESS_CRASH: [
                "segmentation.*fault", "core.*dumped", "illegal.*instruction"
            ],
            ErrorType.FORMAT_ERROR: [
                "video.*unavailable", "private.*video", "video.*deleted",
                "unsupported.*format"
            ]
        }
    
    def _initialize_recovery_strategies(self) -> Dict[ErrorType, List[Dict[str, Any]]]:
        """初始化恢复策略"""
        return {
            ErrorType.NETWORK_ERROR: [
                {"action_type": "switch_proxy", "priority": 1, "use_best": True},
                {"action_type": "increase_timeout", "priority": 2, "factor": 2.0},
                {"action_type": "reduce_concurrency", "priority": 3, "factor": 0.5},
                {"action_type": "wait_cooldown", "priority": 4, "seconds": 60}
            ],
            ErrorType.PROXY_ERROR: [
                {"action_type": "switch_proxy", "priority": 1, "use_best": False},
                {"action_type": "wait_cooldown", "priority": 2, "seconds": 30}
            ],
            ErrorType.TIMEOUT_ERROR: [
                {"action_type": "increase_timeout", "priority": 1, "factor": 1.5},
                {"action_type": "reduce_concurrency", "priority": 2, "factor": 0.7},
                {"action_type": "switch_proxy", "priority": 3, "use_best": True}
            ],
            ErrorType.SUBPROCESS_CRASH: [
                {"action_type": "reduce_concurrency", "priority": 1, "factor": 0.3},
                {"action_type": "clear_cache", "priority": 2, "dirs": ["~/.cache/yt-dlp"]},
                {"action_type": "wait_cooldown", "priority": 3, "seconds": 120}
            ],
            ErrorType.FORMAT_ERROR: [
                {"action_type": "change_quality", "priority": 1, "quality": "worst"}
            ],
            ErrorType.QUOTA_EXCEEDED: [
                {"action_type": "wait_cooldown", "priority": 1, "seconds": 300},
                {"action_type": "switch_proxy", "priority": 2, "use_best": False}
            ]
        }
    
    def _customize_action(self, action_template: Dict[str, Any], config: DownloadConfig, 
                         attempt_count: int) -> Optional[RecoveryAction]:
        """自定义恢复动作"""
        action_type = action_template["action_type"]
        priority = action_template["priority"]
        
        # 根据尝试次数调整参数
        params = action_template.copy()
        del params["action_type"]
        del params["priority"]
        
        # 尝试次数越多，动作越激进
        if action_type == "increase_timeout":
            params["factor"] = params.get("factor", 1.5) * (1 + attempt_count * 0.2)
        
        elif action_type == "reduce_concurrency":
            params["factor"] = params.get("factor", 0.5) * (1 - attempt_count * 0.1)
        
        elif action_type == "wait_cooldown":
            params["seconds"] = params.get("seconds", 30) * (attempt_count + 1)
        
        return RecoveryAction(
            action_type=action_type,
            parameters=params,
            priority=priority
        )
    
    def record_failure(self, config: DownloadConfig, error_message: str, 
                      error_type: ErrorType, recovery_actions: List[RecoveryAction]):
        """记录失败信息"""
        failure_record = {
            "timestamp": time.time(),
            "video_id": config.video_id,
            "error_message": error_message,
            "error_type": error_type.value,
            "config": {
                "proxy_url": config.proxy_url,
                "max_concurrent_fragments": config.max_concurrent_fragments,
                "quality_preference": config.quality_preference
            },
            "recovery_actions": [
                {"action_type": action.action_type, "parameters": action.parameters}
                for action in recovery_actions
            ]
        }
        
        self.failure_history.append(failure_record)
        
        # 限制历史记录长度
        if len(self.failure_history) > 1000:
            self.failure_history = self.failure_history[-1000:]
    
    def get_failure_statistics(self) -> Dict[str, Any]:
        """获取失败统计"""
        if not self.failure_history:
            return {"message": "暂无失败记录"}
        
        recent_failures = self.failure_history[-100:]  # 最近100次失败
        
        # 错误类型统计
        error_type_counts = {}
        for failure in recent_failures:
            error_type = failure["error_type"]
            error_type_counts[error_type] = error_type_counts.get(error_type, 0) + 1
        
        # 恢复动作效果统计
        action_effectiveness = {}
        for failure in recent_failures:
            for action in failure["recovery_actions"]:
                action_type = action["action_type"]
                if action_type not in action_effectiveness:
                    action_effectiveness[action_type] = {"used": 0, "success": 0}
                action_effectiveness[action_type]["used"] += 1
        
        return {
            "总失败次数": len(self.failure_history),
            "最近100次错误类型分布": error_type_counts,
            "恢复动作使用统计": action_effectiveness,
            "最常见错误": max(error_type_counts.items(), key=lambda x: x[1])[0] if error_type_counts else "无",
        }

# 全局恢复管理器实例
download_recovery_manager = DownloadRecoveryManager()
```


## 相关页面
- [[yt-dlp并发下载优化与子进程隔离防崩溃]] — 总览