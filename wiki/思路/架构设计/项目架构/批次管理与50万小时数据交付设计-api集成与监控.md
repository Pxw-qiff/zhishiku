# 批次管理与50万小时数据交付设计 — API集成与监控

**摘要**：批次管理与50万小时数据交付设计的API集成与监控部分。
**标签**：#架构设计 #批次管理 #数据交付 #文件组织 #大规模数据处理
**创建日期**：2026-04-12
**来源**：从 [[批次管理与50万小时数据交付设计]] 拆分

---

## API集成与监控

### 批次管理API

```python
# api/routers/batch_integrity.py
from fastapi import APIRouter, HTTPException, Query
from typing import Optional
from core.batch_integrity_checker import batch_integrity_checker
from core.file_organizer import file_organizer
from core.batch_allocator import batch_allocator
from db.base import get_db_session_with_retry
from db.models.batch import Batch

router = APIRouter(tags=["批次完整性"])

@router.get("/batches")
async def list_batches(
    status: Optional[int] = Query(None, description="批次状态过滤"),
    limit: int = Query(50, ge=1, le=100, description="返回数量限制")
):
    """获取批次列表"""
    try:
        with get_db_session_with_retry() as db:
            query = db.query(Batch)
            
            if status is not None:
                query = query.filter(Batch.status == status)
            
            batches = query.order_by(Batch.created_at.desc()).limit(limit).all()
            
            batch_list = []
            for batch in batches:
                progress_info = batch.get_progress_info()
                batch_list.append(progress_info)
            
            return {
                "batches": batch_list,
                "total": len(batch_list)
            }
            
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取批次列表失败: {e}")

@router.get("/batches/{batch_id}/integrity")
async def check_batch_integrity(batch_id: int):
    """检查批次完整性"""
    result = batch_integrity_checker.check_batch_integrity(batch_id)
    
    if not result["success"]:
        raise HTTPException(status_code=404, detail=result["error"])
    
    return result

@router.get("/batches/{batch_id}/summary")
async def get_batch_summary(batch_id: int):
    """获取批次文件汇总"""
    result = file_organizer.generate_batch_summary(batch_id)
    
    if not result["success"]:
        raise HTTPException(status_code=404, detail=result["error"])
    
    return result

@router.get("/allocation-stats")
async def get_allocation_stats():
    """获取批次分配统计"""
    stats = batch_allocator.get_batch_allocation_stats()
    return stats

@router.post("/batches/{batch_id}/complete")
async def complete_batch(batch_id: int):
    """标记批次为完成状态"""
    try:
        with get_db_session_with_retry() as db:
            batch = db.query(Batch).filter(Batch.id == batch_id).first()
            
            if not batch:
                raise HTTPException(status_code=404, detail="批次不存在")
            
            if batch.status != Batch.STATUS_PROCESSING:
                raise HTTPException(status_code=400, detail="只有处理中的批次可以标记为完成")
            
            # 更新统计信息
            batch.update_statistics(db)
            
            # 标记为完成
            batch.mark_as_completed()
            
            db.commit()
            
            return {
                "success": True,
                "message": f"批次 {batch.batch_name} 已标记为完成",
                "batch_info": batch.get_progress_info()
            }
            
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"完成批次失败: {e}")
```

### 监控仪表板数据

```python
# api/routers/dashboard.py
@router.get("/dashboard/batch-overview")
async def get_batch_overview():
    """获取批次概览数据（用于仪表板）"""
    try:
        stats = batch_allocator.get_batch_allocation_stats()
        
        with get_db_session_with_retry() as db:
            # 获取最近完成的批次
            recent_batches = db.query(Batch).filter(
                Batch.status == Batch.STATUS_COMPLETED
            ).order_by(Batch.completed_at.desc()).limit(5).all()
            
            recent_batch_info = []
            for batch in recent_batches:
                batch_info = batch.get_progress_info()
                batch_info["completed_at"] = batch.completed_at.isoformat() if batch.completed_at else None
                recent_batch_info.append(batch_info)
        
        return {
            "overall_stats": stats,
            "recent_completed_batches": recent_batch_info,
            "progress_indicators": {
                "hours_target": 500000,
                "hours_completed": stats.get("total_duration_hours", 0),
                "completion_percentage": stats.get("progress_to_500k_hours", 0),
                "estimated_batches_needed": int(500000 / 1000) if stats.get("total_duration_hours", 0) > 0 else "计算中"  # 假设平均每批次1000小时
            }
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取批次概览失败: {e}")
```


## 大规模数据处理优化

### 批次切换策略

```python
# 批次切换触发条件配置
BATCH_SWITCHING_CONFIG = {
    # 容量触发
    "capacity_threshold": 45000,  # 45000个视频时触发新批次
    "capacity_buffer": 5000,      # 5000个缓冲区
    
    # 时间触发  
    "time_threshold_hours": 168,  # 7天后强制切换批次
    
    # 大小触发
    "size_threshold_gb": 500,     # 500GB后考虑切换
    
    # 质量触发
    "failure_rate_threshold": 0.1, # 失败率超过10%时切换
}
```

### 并行处理优化

```python
# 文件操作并发配置
FILE_PROCESSING_CONFIG = {
    "integrity_check_workers": 20,     # 完整性检查并发数
    "file_copy_workers": 10,           # 文件复制并发数
    "batch_summary_workers": 5,        # 批次汇总并发数
    
    "chunk_size": 1000,                # 分块处理大小
    "memory_limit_gb": 8,              # 内存使用限制
}
```

### 存储空间管理

```python
# 存储空间监控与清理
STORAGE_MANAGEMENT_CONFIG = {
    "disk_usage_threshold": 0.85,      # 磁盘使用率阈值
    "cleanup_old_batches": True,       # 是否清理旧批次
    "archive_after_days": 30,          # 多少天后归档
    "backup_completed_batches": True,  # 是否备份完成的批次
}
```


## 相关页面
- [[批次管理与50万小时数据交付设计]] — 总览