# SQLAlchemy批量查询优化与N+1问题解决实战 — 实际业务场景优化案例

**摘要**：SQLAlchemy批量查询优化与N+1问题解决实战的实际业务场景优化案例部分。
**标签**：#编程 #数据库 #SQLAlchemy #批量查询 #N+1问题 #性能优化 #ORM
**创建日期**：2026-04-09
**来源**：从 [[SQLAlchemy批量查询优化与N+1问题解决实战]] 拆分

---

## 实际业务场景优化案例

### 视频任务关联查询优化

```python
# 优化前的代码（存在严重N+1问题）
def get_videos_with_tasks_bad(db: Session, batch_id: int) -> List[Dict[str, Any]]:
    """❌ 有N+1问题的实现"""
    videos = db.query(Video).filter(Video.batch_id == batch_id).all()
    
    result = []
    for video in videos:  # N+1问题开始
        # 每个视频都会执行一次查询
        tasks = db.query(Task).filter(Task.video_id == video.id).all()  # +1查询
        
        result.append({
            "video": video,
            "tasks": tasks,
            "task_count": len(tasks)
        })
    
    return result

# 优化后的代码
def get_videos_with_tasks_optimized(db: Session, batch_id: int) -> List[Dict[str, Any]]:
    """✅ 优化后的实现（解决N+1问题）"""
    from db.batch_query_optimizer import batch_optimizer
    
    logger.info(f"查询批次视频及关联任务: batch_id={batch_id}")
    start_time = time.time()
    
    # 方案1：使用预加载关联（推荐）
    videos = db.query(Video).options(
        selectinload(Video.tasks)  # 预加载所有关联任务
    ).filter(
        Video.batch_id == batch_id
    ).all()
    
    # 直接使用预加载的数据，无额外查询
    result = []
    for video in videos:
        result.append({
            "video": video,
            "tasks": video.tasks,  # 已预加载，无查询
            "task_count": len(video.tasks)
        })
    
    execution_time = time.time() - start_time
    logger.info(f"关联查询完成: {len(videos)}个视频, 用时: {execution_time:.3f}秒")
    
    return result

# 方案2：手动批量关联查询（适用于复杂场景）
def get_videos_with_tasks_manual_batch(db: Session, batch_id: int) -> List[Dict[str, Any]]:
    """✅ 手动批量关联查询"""
    from db.batch_query_optimizer import batch_optimizer
    
    start_time = time.time()
    
    # 1. 批量查询视频
    videos = db.query(Video).filter(Video.batch_id == batch_id).all()
    
    if not videos:
        return []
    
    # 2. 批量查询所有关联任务
    video_ids = [video.id for video in videos]
    video_tasks_mapping = batch_optimizer.optimized_relationship_query(
        db, Video, video_ids, 'tasks'
    )
    
    # 3. 组装结果
    result = []
    for video in videos:
        tasks = video_tasks_mapping.get(video.id, [])
        result.append({
            "video": video,
            "tasks": tasks,
            "task_count": len(tasks)
        })
    
    execution_time = time.time() - start_time
    logger.info(f"手动批量关联查询完成: {len(videos)}个视频, "
               f"用时: {execution_time:.3f}秒")
    
    return result
```

### 大批量数据导入优化

```python
# core/data_import_optimizer.py
def import_video_data_optimized(db: Session, video_data_list: List[Dict[str, Any]]) -> Dict[str, Any]:
    """✅ 优化的大批量视频数据导入"""
    from db.batch_inserter import batch_inserter
    from common.snowflake_id import generate_id
    from datetime import datetime
    
    if not video_data_list:
        return {"imported": 0}
    
    logger.info(f"开始大批量数据导入: {len(video_data_list)}条记录")
    
    start_time = time.time()
    
    # 1. 数据预处理和验证
    valid_data = []
    duplicate_urls = set()
    
    for video_data in video_data_list:
        # 检查必要字段
        if not video_data.get("gather_url"):
            continue
        
        # 去重检查
        url = video_data["gather_url"]
        if url in duplicate_urls:
            continue
        duplicate_urls.add(url)
        
        # 添加必要字段
        processed_data = {
            "id": generate_id(),
            "created_at": datetime.now(),
            "updated_at": datetime.now(),
            "status": Video.STATUS_DISCOVERED,
            **video_data
        }
        valid_data.append(processed_data)
    
    # 2. 检查数据库中的重复记录
    existing_urls = set()
    if valid_data:
        urls_to_check = [data["gather_url"] for data in valid_data]
        
        # 分批查询现有URL（避免IN子句过长）
        for i in range(0, len(urls_to_check), 1000):
            batch_urls = urls_to_check[i:i + 1000]
            existing_records = db.query(Video.gather_url).filter(
                Video.gather_url.in_(batch_urls)
            ).all()
            
            existing_urls.update(record.gather_url for record in existing_records)
    
    # 3. 过滤出真正需要插入的数据
    new_data = [
        data for data in valid_data 
        if data["gather_url"] not in existing_urls
    ]
    
    logger.info(f"数据预处理完成: 原始={len(video_data_list)}, "
               f"有效={len(valid_data)}, 新增={len(new_data)}")
    
    # 4. 执行批量插入
    if new_data:
        # 使用批量插入器
        with get_batch_db_session() as batch_db:
            insert_result = batch_inserter.bulk_insert_records(
                db=batch_db,
                model_class=Video,
                records_data=new_data,
                ignore_duplicates=True
            )
    else:
        insert_result = {"inserted": 0}
    
    total_time = time.time() - start_time
    
    logger.info(f"大批量导入完成: 导入 {insert_result.get('inserted', 0)} 条记录, "
               f"总用时: {total_time:.2f}秒")
    
    return {
        "imported": insert_result.get("inserted", 0),
        "skipped_duplicates": len(video_data_list) - len(new_data),
        "total_processing_time": total_time,
        "import_speed": f"{insert_result.get('inserted', 0) / total_time:.0f} 条/秒" if total_time > 0 else "0 条/秒"
    }
```


## API集成与监控接口

### 数据库性能监控API

```python
# api/routers/db_performance.py
from fastapi import APIRouter, HTTPException
from db.query_optimizer import query_profiler
from db.slow_query_monitor import slow_query_monitor
from db.connection_optimizer import db_manager
from db.data_aggregator import data_aggregator

router = APIRouter(tags=["数据库性能"])

@router.get("/db-performance/overview")
async def get_db_performance_overview():
    """获取数据库性能概览"""
    try:
        # 连接池状态
        pool_status = db_manager.get_connection_pool_status()
        
        # 查询性能分析
        n_plus_one_report = query_profiler.get_n_plus_one_report()
        
        # 慢查询分析
        slow_query_analysis = slow_query_monitor.get_slow_query_analysis()
        
        # 优化建议
        query_suggestions = slow_query_monitor.get_optimization_suggestions()
        
        return {
            "connection_pool": pool_status,
            "n_plus_one_detection": n_plus_one_report,
            "slow_queries": slow_query_analysis,
            "optimization_suggestions": query_suggestions,
            "health_check": db_manager.health_check()
        }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取性能概览失败: {e}")

@router.get("/db-performance/bottlenecks")
async def get_performance_bottlenecks(hours: int = 24):
    """获取性能瓶颈分析"""
    try:
        with get_db_session_with_retry() as db:
            bottlenecks = data_aggregator.get_performance_bottlenecks(db, hours)
        
        return bottlenecks
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"性能瓶颈分析失败: {e}")

@router.post("/db-performance/clear-logs")
async def clear_performance_logs():
    """清空性能日志"""
    try:
        query_profiler.clear_logs()
        
        return {
            "success": True,
            "message": "性能日志已清空"
        }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清空日志失败: {e}")
```


## 最佳实践与部署建议

### 数据库配置优化

```python
# MySQL配置优化建议
MYSQL_OPTIMIZATION_CONFIG = {
    # 连接池配置
    "max_connections": 500,
    "connect_timeout": 30,
    "read_timeout": 60,
    "write_timeout": 60,
    
    # InnoDB优化
    "innodb_buffer_pool_size": "70%",  # 内存的70%
    "innodb_log_file_size": "256M",
    "innodb_flush_log_at_trx_commit": 2,  # 平衡性能和安全性
    
    # 查询优化
    "query_cache_size": "128M",
    "tmp_table_size": "256M",
    "max_heap_table_size": "256M",
    
    # 批量操作优化
    "bulk_insert_buffer_size": "64M",
    "max_allowed_packet": "64M"
}

# SQLAlchemy配置最佳实践
SQLALCHEMY_BEST_PRACTICES = {
    # 连接池设置
    "pool_size": 20,              # 基础连接数
    "max_overflow": 30,           # 溢出连接数
    "pool_timeout": 60,           # 获取连接超时
    "pool_recycle": 3600,         # 连接回收时间
    
    # 会话配置
    "autoflush": False,           # 手动控制flush
    "autocommit": False,          # 明确事务控制
    "expire_on_commit": False,    # 避免不必要的重新查询
    
    # 批量操作配置
    "bulk_batch_size": 1000,      # 批量操作大小
    "enable_query_cache": True,   # 启用查询缓存
    "lazy_loading": "select",     # 延迟加载策略
}
```


## 相关页面
- [[SQLAlchemy批量查询优化与N+1问题解决实战]] — 总览