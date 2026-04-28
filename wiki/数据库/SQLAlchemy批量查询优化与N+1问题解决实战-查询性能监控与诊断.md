# SQLAlchemy批量查询优化与N+1问题解决实战 — 查询性能监控与诊断

**摘要**：SQLAlchemy批量查询优化与N+1问题解决实战的查询性能监控与诊断部分。
**标签**：#编程 #数据库 #SQLAlchemy #批量查询 #N+1问题 #性能优化 #ORM
**创建日期**：2026-04-09
**来源**：从 [[SQLAlchemy批量查询优化与N+1问题解决实战]] 拆分

---

## 查询性能监控与诊断

### 慢查询监控器

```python
# db/slow_query_monitor.py
import time
import threading
import statistics
from typing import Dict, Any, List, Optional, Callable
from collections import deque
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)

@dataclass
class SlowQueryRecord:
    """慢查询记录"""
    timestamp: float
    sql: str
    execution_time: float
    parameters: Optional[str] = None
    context: Optional[str] = None
    stack_trace: Optional[str] = None

class SlowQueryMonitor:
    """
    慢查询监控器
    
    功能：
    1. 自动检测慢查询
    2. 统计慢查询模式
    3. 生成优化建议
    4. 实时告警机制
    """
    
    def __init__(self, slow_threshold: float = 1.0, max_records: int = 1000):
        self.slow_threshold = slow_threshold  # 慢查询阈值（秒）
        self.max_records = max_records
        
        self.slow_queries: deque = deque(maxlen=max_records)
        self.query_patterns: Dict[str, List[float]] = {}
        self.alert_callbacks: List[Callable] = []
        
        self._lock = threading.Lock()
    
    def record_query_performance(self, sql: str, execution_time: float,
                               parameters: str = None, context: str = None):
        """记录查询性能"""
        
        # 标准化SQL模式
        sql_pattern = self._normalize_sql(sql)
        
        with self._lock:
            # 记录查询模式性能
            if sql_pattern not in self.query_patterns:
                self.query_patterns[sql_pattern] = []
            
            self.query_patterns[sql_pattern].append(execution_time)
            
            # 限制每个模式的记录数量
            if len(self.query_patterns[sql_pattern]) > 100:
                self.query_patterns[sql_pattern] = self.query_patterns[sql_pattern][-100:]
        
        # 检查是否为慢查询
        if execution_time >= self.slow_threshold:
            slow_record = SlowQueryRecord(
                timestamp=time.time(),
                sql=sql,
                execution_time=execution_time,
                parameters=parameters,
                context=context
            )
            
            with self._lock:
                self.slow_queries.append(slow_record)
            
            logger.warning(f"检测到慢查询: {execution_time:.3f}秒 - {sql[:100]}...")
            
            # 触发告警
            self._trigger_alerts(slow_record)
    
    def _normalize_sql(self, sql: str) -> str:
        """标准化SQL语句"""
        import re
        
        # 移除参数值，保留结构
        normalized = re.sub(r'\b\d+\b', '?', sql.upper().strip())
        normalized = re.sub(r"'[^']*'", "'?'", normalized)
        normalized = re.sub(r'"[^"]*"', '"?"', normalized)
        normalized = re.sub(r'\s+', ' ', normalized)  # 压缩空白字符
        
        return normalized
    
    def get_slow_query_analysis(self) -> Dict[str, Any]:
        """获取慢查询分析报告"""
        with self._lock:
            if not self.slow_queries:
                return {"message": "暂无慢查询记录"}
            
            slow_list = list(self.slow_queries)
        
        # 按执行时间排序
        slow_list.sort(key=lambda x: x.execution_time, reverse=True)
        
        # 分析最慢的查询
        top_slow_queries = []
        for record in slow_list[:10]:
            top_slow_queries.append({
                "execution_time": round(record.execution_time, 3),
                "sql": record.sql[:200] + "..." if len(record.sql) > 200 else record.sql,
                "timestamp": time.strftime("%H:%M:%S", time.localtime(record.timestamp)),
                "context": record.context
            })
        
        # 分析慢查询模式
        pattern_analysis = {}
        for pattern, execution_times in self.query_patterns.items():
            if len(execution_times) >= 3:  # 至少执行3次
                avg_time = statistics.mean(execution_times)
                if avg_time >= self.slow_threshold * 0.8:  # 接近慢查询阈值
                    pattern_analysis[pattern] = {
                        "execution_count": len(execution_times),
                        "avg_time": round(avg_time, 3),
                        "max_time": round(max(execution_times), 3),
                        "min_time": round(min(execution_times), 3),
                        "total_time": round(sum(execution_times), 3)
                    }
        
        # 按总时间排序（影响最大的模式）
        sorted_patterns = sorted(
            pattern_analysis.items(),
            key=lambda x: x[1]["total_time"],
            reverse=True
        )
        
        return {
            "总慢查询数": len(slow_list),
            "慢查询阈值": f"{self.slow_threshold}秒",
            "最慢的10个查询": top_slow_queries,
            "慢查询模式分析": dict(sorted_patterns[:10]),
            "性能影响最大的模式": sorted_patterns[0] if sorted_patterns else None
        }
    
    def get_optimization_suggestions(self) -> List[str]:
        """获取查询优化建议"""
        suggestions = []
        
        with self._lock:
            if not self.query_patterns:
                return ["暂无查询数据，无法提供优化建议"]
        
        # 分析查询模式
        for pattern, execution_times in self.query_patterns.items():
            if len(execution_times) < 3:
                continue
            
            avg_time = statistics.mean(execution_times)
            
            # 基于SQL模式给出建议
            if "SELECT" in pattern and "JOIN" not in pattern and avg_time > 0.5:
                if "WHERE" in pattern and "IN" in pattern:
                    suggestions.append(f"建议为IN查询添加索引或使用JOIN优化")
                else:
                    suggestions.append(f"建议为WHERE条件添加合适的索引")
            
            if "COUNT(*)" in pattern and avg_time > 2.0:
                suggestions.append("COUNT查询较慢，考虑使用近似统计或缓存结果")
            
            if pattern.count("SELECT") > 1 and avg_time > 1.0:
                suggestions.append("检测到可能的N+1查询模式，建议使用JOIN或批量查询")
        
        # 通用建议
        slow_query_count = len([q for q in self.slow_queries if q.execution_time > self.slow_threshold])
        if slow_query_count > 50:
            suggestions.append("慢查询数量较多，建议全面检查数据库索引和查询语句")
        
        return suggestions if suggestions else ["当前查询性能良好，暂无优化建议"]
    
    def _trigger_alerts(self, slow_record: SlowQueryRecord):
        """触发慢查询告警"""
        for callback in self.alert_callbacks:
            try:
                callback(slow_record)
            except Exception as e:
                logger.error(f"慢查询告警回调失败: {e}")
    
    def register_alert_callback(self, callback: Callable):
        """注册告警回调"""
        self.alert_callbacks.append(callback)

# 全局慢查询监控器
slow_query_monitor = SlowQueryMonitor(slow_threshold=1.0)

# 集成到查询分析器
def enhanced_query_profiler_callback(statement, parameters, execution_time, context=None):
    """增强的查询分析回调"""
    query_profiler.record_query(statement, parameters, execution_time, context)
    slow_query_monitor.record_query_performance(statement, execution_time, str(parameters), context)

# 替换原来的事件监听器
@event.listens_for(Engine, "after_cursor_execute")
def enhanced_after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    """增强的查询执行后回调"""
    if hasattr(context, '_query_start_time'):
        execution_time = time.time() - context._query_start_time
        enhanced_query_profiler_callback(statement, parameters, execution_time)
```


## 相关页面
- [[SQLAlchemy批量查询优化与N+1问题解决实战]] — 总览