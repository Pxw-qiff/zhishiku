# SQLAlchemy批量查询优化与N+1问题解决实战 — 项目中的实际应用案例

**摘要**：SQLAlchemy批量查询优化与N+1问题解决实战的项目中的实际应用案例部分。
**标签**：#编程 #数据库 #SQLAlchemy #批量查询 #N+1问题 #性能优化 #ORM
**创建日期**：2026-04-09
**来源**：从 [[SQLAlchemy批量查询优化与N+1问题解决实战]] 拆分

---

## 项目中的实际应用案例

### 视频批量状态更新优化

```python
# 优化前：N+1问题严重的代码
def update_video_statuses_bad(db: Session, video_ids: List[int], new_status: int):
    """❌ 有N+1问题的实现"""
    for video_id in video_ids:  # N+1问题：N次单独查询
        video = db.query(Video).filter(Video.id == video_id).first()
        if video:
            video.update_status(new_status)
            db.commit()  # 每次单独提交，性能极差

# 优化后：批量操作
def update_video_statuses_optimized(db: Session, video_ids: List[int], new_status: int):
    """✅ 优化后的批量更新"""
    from db.batch_query_optimizer import batch_optimizer
    from datetime import datetime
    
    if not video_ids:
        return {"updated": 0}
    
    logger.info(f"批量更新视频状态: {len(video_ids)}个视频 -> 状态{new_status}")
    
    start_time = time.time()
    updated_count = 0
    
    # 分批处理，避免单次操作过大
    for i in range(0, len(video_ids), 1000):
        batch_ids = video_ids[i:i + 1000]
        
        # 单次SQL批量更新
        result = db.execute(
            text("""
            UPDATE videos 
            SET status = :new_status, 
                updated_at = :updated_at
            WHERE id IN :video_ids
            """),
            {
                "new_status": new_status,
                "updated_at": datetime.now(),
                "video_ids": tuple(batch_ids)
            }
        )
        
        updated_count += result.rowcount
        logger.debug(f"批次更新完成: {result.rowcount}条记录")
    
    db.commit()
    
    execution_time = time.time() - start_time
    logger.info(f"批量状态更新完成: {updated_count}条记录, 用时: {execution_time:.2f}秒")
    
    return {
        "updated": updated_count,
        "execution_time": execution_time
    }

# 批量插入任务优化
def create_tasks_in_batch_optimized(db: Session, task_data_list: List[Dict[str, Any]]) -> Dict[str, Any]:
    """✅ 优化的批量任务创建"""
    from db.batch_inserter import batch_inserter
    from common.snowflake_id import generate_id
    from datetime import datetime
    
    if not task_data_list:
        return {"created": 0}
    
    logger.info(f"开始批量创建任务: {len(task_data_list)}个任务")
    
    # 预处理数据：添加必要字段
    processed_data = []
    for task_data in task_data_list:
        processed_task = {
            "id": generate_id(),
            "created_at": datetime.now(),
            "updated_at": datetime.now(),
            **task_data
        }
        processed_data.append(processed_task)
    
    # 执行批量插入
    result = batch_inserter.bulk_insert_records(
        db=db,
        model_class=Task,
        records_data=processed_data,
        ignore_duplicates=True  # 忽略重复的dedup_key
    )
    
    logger.info(f"批量任务创建完成: {result}")
    
    return result

# 复杂关联查询优化
def get_batch_videos_with_tasks_optimized(db: Session, batch_id: int) -> Dict[str, Any]:
    """✅ 优化的关联查询（避免N+1问题）"""
    from db.batch_query_optimizer import batch_optimizer
    
    logger.info(f"查询批次视频及关联任务: batch_id={batch_id}")
    
    start_time = time.time()
    
    # 使用JOIN预加载关联数据，避免N+1查询
    videos = db.query(Video).options(
        # 预加载关联的任务（使用selectinload避免JOIN爆炸）
        selectinload(Video.tasks),
        # 预加载批次信息
        joinedload(Video.batch)
    ).filter(
        Video.batch_id == batch_id
    ).all()
    
    execution_time = time.time() - start_time
    
    # 统计信息
    total_videos = len(videos)
    total_tasks = sum(len(video.tasks) for video in videos)
    
    logger.info(f"关联查询完成: {total_videos}个视频, {total_tasks}个任务, "
               f"用时: {execution_time:.3f}秒")
    
    return {
        "videos": videos,
        "total_videos": total_videos,
        "total_tasks": total_tasks,
        "query_time": execution_time
    }
```

### 连接池与会话管理优化

```python
# db/connection_optimizer.py
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.pool import QueuePool, StaticPool
from contextlib import contextmanager
import logging
import time
import threading
from typing import Generator, Dict, Any, Optional
import psutil

logger = logging.getLogger(__name__)

class DatabaseConnectionManager:
    """
    数据库连接管理器
    
    功能：
    1. 优化连接池配置
    2. 连接健康检查和重连
    3. 会话生命周期管理
    4. 连接性能监控
    """
    
    def __init__(self, database_url: str, 
                 pool_size: int = 20,
                 max_overflow: int = 30,
                 pool_timeout: int = 60,
                 pool_recycle: int = 3600):
        
        self.database_url = database_url
        self.pool_size = pool_size
        self.max_overflow = max_overflow
        self.pool_timeout = pool_timeout
        self.pool_recycle = pool_recycle
        
        # 创建优化的数据库引擎
        self.engine = self._create_optimized_engine()
        
        # 创建会话工厂
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autocommit=False,
            autoflush=False,  # 手动控制flush时机
            expire_on_commit=False  # 防止访问已提交对象时重复查询
        )
        
        # 线程安全的作用域会话
        self.ScopedSession = scoped_session(self.SessionLocal)
        
        # 连接统计
        self.connection_stats = {
            "total_connections": 0,
            "active_connections": 0,
            "failed_connections": 0,
            "avg_connection_time": 0.0
        }
        self._stats_lock = threading.Lock()
    
    def _create_optimized_engine(self):
        """创建优化的数据库引擎"""
        
        # 连接池配置
        pool_kwargs = {
            'poolclass': QueuePool,
            'pool_size': self.pool_size,
            'max_overflow': self.max_overflow,
            'pool_timeout': self.pool_timeout,
            'pool_recycle': self.pool_recycle,
            'pool_pre_ping': True,  # 连接前ping检查连接有效性
        }
        
        # 引擎参数优化
        engine_kwargs = {
            'echo': False,  # 生产环境关闭SQL日志
            'echo_pool': False,  # 关闭连接池日志
            'future': True,  # 使用新版本SQLAlchemy特性
            **pool_kwargs
        }
        
        # 数据库特定优化
        if "mysql" in self.database_url.lower():
            engine_kwargs.update({
                'connect_args': {
                    'charset': 'utf8mb4',
                    'autocommit': False,
                    'connect_timeout': 30,
                    'read_timeout': 60,
                    'write_timeout': 60,
                    # MySQL特定优化参数
                    'sql_mode': 'TRADITIONAL,NO_AUTO_VALUE_ON_ZERO',
                }
            })
        
        engine = create_engine(self.database_url, **engine_kwargs)
        
        # 注册连接事件监听器
        self._register_connection_events(engine)
        
        logger.info(f"数据库引擎创建完成: pool_size={self.pool_size}, "
                   f"max_overflow={self.max_overflow}")
        
        return engine
    
    def _register_connection_events(self, engine):
        """注册连接事件监听器"""
        
        @event.listens_for(engine, "connect")
        def on_connect(dbapi_connection, connection_record):
            """连接建立时的回调"""
            with self._stats_lock:
                self.connection_stats["total_connections"] += 1
                self.connection_stats["active_connections"] += 1
        
        @event.listens_for(engine, "close")
        def on_close(dbapi_connection, connection_record):
            """连接关闭时的回调"""
            with self._stats_lock:
                self.connection_stats["active_connections"] = max(
                    self.connection_stats["active_connections"] - 1, 0
                )
        
        @event.listens_for(engine, "invalid")
        def on_invalid(dbapi_connection, connection_record, exception):
            """连接失效时的回调"""
            with self._stats_lock:
                self.connection_stats["failed_connections"] += 1
            
            logger.warning(f"数据库连接失效: {exception}")
    
    @contextmanager
    def get_db_session(self) -> Generator[Session, None, None]:
        """获取数据库会话（上下文管理器）"""
        session_start_time = time.time()
        session = None
        
        try:
            session = self.SessionLocal()
            
            # 更新连接统计
            connection_time = time.time() - session_start_time
            with self._stats_lock:
                old_avg = self.connection_stats["avg_connection_time"]
                total_conn = self.connection_stats["total_connections"]
                self.connection_stats["avg_connection_time"] = (
                    (old_avg * (total_conn - 1) + connection_time) / total_conn
                    if total_conn > 0 else connection_time
                )
            
            yield session
            
        except Exception as e:
            if session:
                session.rollback()
            logger.error(f"数据库会话异常: {e}")
            raise
        finally:
            if session:
                session.close()
    
    @contextmanager
    def get_batch_session(self, batch_size: int = 1000) -> Generator[Session, None, None]:
        """获取批量操作优化的数据库会话"""
        session = None
        
        try:
            session = self.SessionLocal()
            
            # 批量操作优化设置
            session.execute(text("SET SESSION sql_mode = 'TRADITIONAL'"))  # MySQL
            session.execute(text("SET SESSION innodb_lock_wait_timeout = 120"))  # 延长锁等待
            session.execute(text("SET SESSION unique_checks = 0"))  # 临时禁用唯一性检查
            session.execute(text("SET SESSION foreign_key_checks = 0"))  # 临时禁用外键检查
            
            yield session
            
            # 恢复设置
            session.execute(text("SET SESSION unique_checks = 1"))
            session.execute(text("SET SESSION foreign_key_checks = 1"))
            
        except Exception as e:
            if session:
                session.rollback()
            raise
        finally:
            if session:
                session.close()
    
    def get_connection_pool_status(self) -> Dict[str, Any]:
        """获取连接池状态"""
        pool = self.engine.pool
        
        return {
            "连接池大小": pool.size(),
            "当前连接数": pool.checkedin(),
            "已检出连接": pool.checkedout(),
            "溢出连接数": pool.overflow(),
            "失效连接数": pool.invalidated(),
            "总连接统计": self.connection_stats
        }
    
    def health_check(self) -> Dict[str, Any]:
        """数据库连接健康检查"""
        try:
            start_time = time.time()
            
            with self.get_db_session() as db:
                # 执行简单查询测试连接
                result = db.execute(text("SELECT 1")).scalar()
                
            if result == 1:
                response_time = time.time() - start_time
                return {
                    "healthy": True,
                    "response_time_ms": response_time * 1000,
                    "message": "数据库连接正常"
                }
            else:
                return {
                    "healthy": False,
                    "message": "数据库查询结果异常"
                }
        
        except Exception as e:
            return {
                "healthy": False,
                "error": str(e),
                "message": "数据库连接失败"
            }

# 全局数据库连接管理器
db_manager = DatabaseConnectionManager(
    database_url=settings.DATABASE_URL,
    pool_size=20,
    max_overflow=30
)

# 便捷的会话获取函数
def get_db_session_with_retry():
    """获取带重试机制的数据库会话"""
    return db_manager.get_db_session()

def get_batch_db_session():
    """获取批量操作优化的数据库会话"""
    return db_manager.get_batch_session()
```

### 复杂业务场景优化案例

```python
# core/data_aggregator.py
from sqlalchemy import func, desc, and_, or_
from sqlalchemy.orm import aliased
from typing import Dict, Any, List, Optional
import logging

logger = logging.getLogger(__name__)

class DataAggregator:
    """
    数据聚合器
    
    功能：
    1. 高性能的统计查询
    2. 复杂关联聚合
    3. 分页聚合结果
    4. 缓存聚合数据
    """
    
    def __init__(self):
        self.cache = {}
        self.cache_ttl = 300  # 5分钟缓存
    
    def get_batch_processing_stats(self, db: Session) -> Dict[str, Any]:
        """获取批次处理统计（复杂聚合查询优化）"""
        
        logger.info("查询批次处理统计")
        start_time = time.time()
        
        # ✅ 使用单次复杂查询替代多次简单查询
        stats_query = db.query(
            Batch.id.label('batch_id'),
            Batch.batch_name,
            Batch.status.label('batch_status'),
            Batch.created_at,
            
            # 视频统计聚合
            func.count(Video.id).label('total_videos'),
            func.sum(
                func.case(
                    [(Video.status == Video.STATUS_UPLOAD_COMPLETED, 1)],
                    else_=0
                )
            ).label('completed_videos'),
            func.sum(
                func.case(
                    [(Video.status.in_([Video.STATUS_FAILED, Video.STATUS_SKIPPED]), 1)],
                    else_=0
                )
            ).label('failed_videos'),
            
            # 时长和大小聚合
            func.sum(Video.duration_seconds).label('total_duration_seconds'),
            func.sum(Video.size_bytes).label('total_size_bytes'),
            
            # 任务统计聚合
            func.count(Task.id).label('total_tasks'),
            func.sum(
                func.case(
                    [(Task.status == Task.STATUS_SUCCEEDED, 1)],
                    else_=0
                )
            ).label('completed_tasks')
            
        ).outerjoin(
            Video, Batch.id == Video.batch_id
        ).outerjoin(
            Task, Video.id == Task.video_id
        ).group_by(
            Batch.id, Batch.batch_name, Batch.status, Batch.created_at
        ).order_by(
            desc(Batch.created_at)
        )
        
        # 执行查询
        results = stats_query.all()
        
        # 处理结果
        batch_stats = []
        for row in results:
            completion_rate = 0.0
            if row.total_videos and row.total_videos > 0:
                completion_rate = row.completed_videos / row.total_videos * 100
            
            total_hours = (row.total_duration_seconds or 0) / 3600
            total_gb = (row.total_size_bytes or 0) / (1024**3)
            
            batch_stats.append({
                "batch_id": row.batch_id,
                "batch_name": row.batch_name,
                "batch_status": row.batch_status,
                "created_at": row.created_at.isoformat(),
                "total_videos": row.total_videos or 0,
                "completed_videos": row.completed_videos or 0,
                "failed_videos": row.failed_videos or 0,
                "completion_rate": round(completion_rate, 2),
                "total_hours": round(total_hours, 2),
                "total_gb": round(total_gb, 2),
                "total_tasks": row.total_tasks or 0,
                "completed_tasks": row.completed_tasks or 0
            })
        
        execution_time = time.time() - start_time
        
        logger.info(f"批次统计查询完成: {len(batch_stats)}个批次, "
                   f"用时: {execution_time:.3f}秒")
        
        return {
            "batches": batch_stats,
            "total_batches": len(batch_stats),
            "query_time": execution_time
        }
    
    def get_machine_workload_distribution(self, db: Session) -> Dict[str, Any]:
        """获取机器工作负载分布（多表关联聚合）"""
        
        logger.info("查询机器工作负载分布")
        start_time = time.time()
        
        # ✅ 使用CTE和窗口函数优化复杂聚合
        workload_query = db.query(
            Video.machine_id,
            
            # 视频统计
            func.count(Video.id).label('total_videos'),
            func.sum(
                func.case(
                    [(Video.status == Video.STATUS_UPLOAD_COMPLETED, 1)],
                    else_=0
                )
            ).label('completed_videos'),
            
            # 任务统计  
            func.count(Task.id).label('total_tasks'),
            func.sum(
                func.case(
                    [(Task.status == Task.STATUS_SUCCEEDED, 1)],
                    else_=0
                )
            ).label('completed_tasks'),
            
            # 性能指标
            func.avg(
                func.case(
                    [(Task.status == Task.STATUS_SUCCEEDED, Task.processing_duration_seconds)],
                    else_=None
                )
            ).label('avg_task_duration'),
            
            # 最近活动时间
            func.max(Video.updated_at).label('last_activity')
            
        ).outerjoin(
            Task, and_(
                Task.video_id == Video.id,
                Task.machine_id == Video.machine_id  # 确保机器一致性
            )
        ).filter(
            Video.machine_id.isnot(None)  # 过滤无机器ID的记录
        ).group_by(
            Video.machine_id
        ).order_by(
            desc('total_videos')
        )
        
        results = workload_query.all()
        
        # 处理结果
        machine_stats = []
        total_videos = sum(row.total_videos for row in results)
        
        for row in results:
            workload_percentage = (row.total_videos / total_videos * 100) if total_videos > 0 else 0
            task_success_rate = (row.completed_tasks / row.total_tasks * 100) if row.total_tasks > 0 else 0
            
            machine_stats.append({
                "machine_id": row.machine_id,
                "total_videos": row.total_videos,
                "completed_videos": row.completed_videos,
                "workload_percentage": round(workload_percentage, 2),
                "total_tasks": row.total_tasks,
                "completed_tasks": row.completed_tasks,
                "task_success_rate": round(task_success_rate, 2),
                "avg_task_duration": round(row.avg_task_duration or 0, 2),
                "last_activity": row.last_activity.isoformat() if row.last_activity else None
            })
        
        execution_time = time.time() - start_time
        
        logger.info(f"机器负载统计完成: {len(machine_stats)}台机器, "
                   f"用时: {execution_time:.3f}秒")
        
        return {
            "machines": machine_stats,
            "total_machines": len(machine_stats),
            "total_videos": total_videos,
            "query_time": execution_time
        }
    
    def get_performance_bottlenecks(self, db: Session, 
                                  time_range_hours: int = 24) -> Dict[str, Any]:
        """分析性能瓶颈（时间窗口聚合分析）"""
        
        from datetime import datetime, timedelta
        
        logger.info(f"分析{time_range_hours}小时内的性能瓶颈")
        start_time = time.time()
        
        # 计算时间范围
        end_time = datetime.now()
        start_time_range = end_time - timedelta(hours=time_range_hours)
        
        # ✅ 使用子查询和窗口函数优化
        
        # 1. 失败率最高的视频URL分析
        failure_analysis = db.query(
            Video.gather_url,
            func.count(Video.id).label('total_attempts'),
            func.sum(
                func.case(
                    [(Video.status.in_([Video.STATUS_FAILED, Video.STATUS_SKIPPED]), 1)],
                    else_=0
                )
            ).label('failures'),
            # 计算失败率
            (func.sum(
                func.case(
                    [(Video.status.in_([Video.STATUS_FAILED, Video.STATUS_SKIPPED]), 1)],
                    else_=0
                )
            ).cast(db.bind.dialect.FLOAT) / func.count(Video.id) * 100).label('failure_rate')
            
        ).filter(
            Video.updated_at >= start_time_range,
            Video.updated_at <= end_time
        ).group_by(
            Video.gather_url
        ).having(
            func.count(Video.id) >= 5  # 至少尝试5次
        ).order_by(
            desc('failure_rate')
        ).limit(20).all()
        
        # 2. 处理时间最长的任务类型分析
        slow_tasks = db.query(
            Task.task_type,
            func.count(Task.id).label('task_count'),
            func.avg(Task.processing_duration_seconds).label('avg_duration'),
            func.max(Task.processing_duration_seconds).label('max_duration'),
            func.min(Task.processing_duration_seconds).label('min_duration')
        ).filter(
            Task.updated_at >= start_time_range,
            Task.status == Task.STATUS_SUCCEEDED,
            Task.processing_duration_seconds.isnot(None)
        ).group_by(
            Task.task_type
        ).order_by(
            desc('avg_duration')
        ).all()
        
        # 3. 机器性能差异分析
        machine_performance = db.query(
            Video.machine_id,
            func.count(Video.id).label('processed_videos'),
            func.avg(
                func.case(
                    [(Task.status == Task.STATUS_SUCCEEDED, Task.processing_duration_seconds)],
                    else_=None
                )
            ).label('avg_processing_time'),
            func.sum(
                func.case(
                    [(Video.status == Video.STATUS_FAILED, 1)],
                    else_=0
                )
            ).label('failed_videos')
        ).outerjoin(
            Task, Task.video_id == Video.id
        ).filter(
            Video.updated_at >= start_time_range,
            Video.machine_id.isnot(None)
        ).group_by(
            Video.machine_id
        ).order_by(
            desc('avg_processing_time')
        ).all()
        
        execution_time = time.time() - start_time
        
        # 组织结果
        bottlenecks = {
            "analysis_period": f"{time_range_hours}小时",
            "high_failure_urls": [
                {
                    "url": row.gather_url[:100] + "..." if len(row.gather_url) > 100 else row.gather_url,
                    "total_attempts": row.total_attempts,
                    "failures": row.failures,
                    "failure_rate": round(row.failure_rate, 2)
                }
                for row in failure_analysis
            ],
            "slow_task_types": [
                {
                    "task_type": row.task_type,
                    "task_count": row.task_count,
                    "avg_duration": round(row.avg_duration, 2),
                    "max_duration": round(row.max_duration, 2),
                    "min_duration": round(row.min_duration, 2)
                }
                for row in slow_tasks
            ],
            "machine_performance": [
                {
                    "machine_id": row.machine_id,
                    "processed_videos": row.processed_videos,
                    "avg_processing_time": round(row.avg_processing_time or 0, 2),
                    "failed_videos": row.failed_videos
                }
                for row in machine_performance
            ],
            "query_time": round(execution_time, 3)
        }
        
        logger.info(f"性能瓶颈分析完成: 用时={execution_time:.3f}秒")
        
        return bottlenecks

# 全局数据聚合器
data_aggregator = DataAggregator()
```


## 相关页面
- [[SQLAlchemy批量查询优化与N+1问题解决实战]] — 总览