---
title: 批次管理与数据完整性保障
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - 乐观锁
  - 批次管理
  - 数据完整性
  - ORM
scenes:
  - 大批量数据分批交付与容量管理
  - 乐观锁并发控制防超额分配
  - 文件完整性1:1:1校验与自动补足
pitfalls:
  - 乐观锁冲突时需指数退避重试而非立即重试
  - 跨平台路径分隔符不一致导致目录创建失败
  - OSS ListObjects 分页token处理不当导致漏扫文件
capabilities:
  - 乐观锁批次容量管理
  - 1:1:1文件完整性校验与自动补足
  - Snowflake ID + 日期编码的批次生成策略
related:
  - type: 同源模式
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 全景文档描述批次在整体流程中的位置，本文深入批次管理实现
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-高并发频道视频导入
    note: 导入模块调用BatchAllocator分配批次
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-多云存储上传架构实战
    note: 上传完成后由BatchIntegrityChecker校验完整性
created: 2026-04-12
complexity: ⭐⭐⭐
---

# 批次管理与数据完整性保障

## 业务背景

50万小时数据需要按批次交付给客户，每个批次包含固定数量的视频（默认50000个），每个视频对应3个文件（音频+字幕+元数据）。核心挑战：

- **容量控制**：多个并发导入线程同时分配批次，不能超额
- **目录管理**：每个批次有独立的输出目录结构
- **完整性保证**：交付时必须确保每个视频的3个文件齐全（1:1:1）
- **补足机制**：缺失文件需自动重新下载并上传

## Batch ORM 模型

`db/models/batch.py` 定义了批次的完整生命周期：

```python
class Batch(Base):
    __tablename__ = "batches"
    
    # Snowflake ID
    id = Column(BigInteger, primary_key=True)
    
    # 批次标识
    batch_date = Column(Date, nullable=False)          # 批次日期
    batch_number = Column(Integer, nullable=False)      # 当日序号
    batch_code = Column(String(32), nullable=False)     # 编码: "20260412_001"
    
    # 容量管理
    max_items = Column(Integer, nullable=False, default=50000)
    actual_count = Column(Integer, nullable=False, default=0)
    
    # 乐观锁
    version = Column(Integer, nullable=False, default=1)
    
    # 状态: 1=开放 2=已关闭 3=已归档
    STATUS_OPEN = 1
    STATUS_CLOSED = 2
    STATUS_ARCHIVED = 3
    status = Column(TINYINT, nullable=False, default=1)
    
    # 目录
    output_dir = Column(String(512))
    
    def is_full(self) -> bool:
        return self.actual_count >= self.max_items
    
    def remaining_capacity(self) -> int:
        return max(0, self.max_items - self.actual_count)
    
    def close_batch(self):
        self.status = self.STATUS_CLOSED
        self.closed_at = func.current_timestamp()
```

### 批次编码规则

```python
@classmethod
def create_new_batch(cls, batch_date, batch_number, max_items=50000):
    batch_code = f"{batch_date.strftime('%Y%m%d')}_{batch_number:03d}"
    batch = cls(
        id=generate_snowflake_id(),
        batch_date=batch_date,
        batch_number=batch_number,
        batch_code=batch_code,
        max_items=max_items
    )
    # 生成目录结构
    batch.output_dir = os.path.join(
        settings.OUTPUT_DIR, batch_code
    )
    return batch
```

产出示例：`output/20260412_001/audio/`、`output/20260412_001/captions/`、`output/20260412_001/meta/`

## BatchAllocator — 乐观锁容量管理

`common/batch_allocator.py` 是批次分配的核心，解决多线程并发分配时的容量竞争问题。

### 核心分配逻辑

```python
class BatchAllocator:
    def allocate_items(self, item_count: int, db: Session) -> List[Tuple[int, int]]:
        """
        将 item_count 个项目分配到批次中
        返回: [(batch_id, count), ...] 分配结果
        """
        allocations = []
        remaining = item_count
        
        while remaining > 0:
            # 1. 获取当前开放的批次
            batch = self._get_or_create_open_batch(db)
            
            # 2. 计算本次可分配数量
            capacity = batch.remaining_capacity()
            to_allocate = min(remaining, capacity)
            
            # 3. 乐观锁更新（核心）
            success = self._optimistic_update(db, batch, to_allocate)
            
            if success:
                allocations.append((batch.id, to_allocate))
                remaining -= to_allocate
                
                # 批次满了则关闭
                if to_allocate >= capacity:
                    batch.close_batch()
                    db.commit()
            else:
                # 乐观锁冲突，重新获取批次
                db.rollback()
                continue
        
        return allocations
```

### 乐观锁更新

```python
def _optimistic_update(self, db: Session, batch: Batch, delta: int) -> bool:
    """乐观锁更新批次计数"""
    result = db.execute(
        update(Batch)
        .where(
            Batch.id == batch.id,
            Batch.version == batch.version  # 版本号必须匹配
        )
        .values(
            actual_count=Batch.actual_count + delta,
            version=Batch.version + 1  # 版本号 +1
        )
    )
    db.commit()
    
    if result.rowcount == 1:
        return True  # 更新成功
    else:
        return False  # 版本冲突，其他线程已修改
```

**乐观锁原理**：

```
线程A: SELECT ... WHERE id=1 → version=3, actual_count=100
线程B: SELECT ... WHERE id=1 → version=3, actual_count=100

线程A: UPDATE ... SET actual_count=200, version=4 WHERE id=1 AND version=3
  → rowcount=1 ✅ 成功

线程B: UPDATE ... SET actual_count=200, version=4 WHERE id=1 AND version=3
  → rowcount=0 ❌ 版本已变为4，冲突！重试
```

### 自动创建新批次

```python
def _get_or_create_open_batch(self, db: Session) -> Batch:
    """获取开放批次，不存在则创建"""
    batch = db.query(Batch).filter(
        Batch.status == Batch.STATUS_OPEN
    ).first()
    
    if batch is None or batch.is_full():
        # 创建新批次
        today = date.today()
        # 计算当日序号
        last_batch = db.query(Batch).filter(
            Batch.batch_date == today
        ).order_by(Batch.batch_number.desc()).first()
        
        next_number = (last_batch.batch_number + 1) if last_batch else 1
        
        batch = Batch.create_new_batch(today, next_number)
        db.add(batch)
        db.commit()
        
        # 创建目录
        batch.create_directories()
    
    return batch
```

## BatchIntegrityChecker — 1:1:1 完整性校验

`core/batch_integrity_checker.py` 在数据交付前校验每个视频的文件完整性。

### 文件分类与分组

```python
class FileType(Enum):
    METADATA = "metadata"
    AUDIO = "audio"
    SUBTITLE = "subtitle"

@dataclass
class VideoFiles:
    video_id: str
    metadata: Optional[FileInfo] = None
    audio: Optional[FileInfo] = None
    subtitle: Optional[FileInfo] = None
    
    def is_complete(self) -> bool:
        """检查是否1:1:1完整"""
        return all([self.metadata, self.audio, self.subtitle])
    
    def missing_types(self) -> List[FileType]:
        """获取缺失的文件类型"""
        missing = []
        if not self.metadata: missing.append(FileType.METADATA)
        if not self.audio: missing.append(FileType.AUDIO)
        if not self.subtitle: missing.append(FileType.SUBTITLE)
        return missing
```

### 校验流程

```python
class BatchIntegrityChecker:
    def check_batch(self, batch_code: str) -> Dict[str, Any]:
        """校验单个批次的完整性"""
        
        # 1. 从云存储列出该批次所有文件
        remote_files = self._list_remote_files(batch_code)
        
        # 2. 按视频ID分组
        video_groups: Dict[str, VideoFiles] = {}
        for file_info in remote_files:
            vid = file_info.video_id
            if vid not in video_groups:
                video_groups[vid] = VideoFiles(video_id=vid)
            
            # 按文件类型归类
            if file_info.file_type == FileType.AUDIO:
                video_groups[vid].audio = file_info
            elif file_info.file_type == FileType.SUBTITLE:
                video_groups[vid].subtitle = file_info
            elif file_info.file_type == FileType.METADATA:
                video_groups[vid].metadata = file_info
        
        # 3. 统计完整性
        complete = [v for v in video_groups.values() if v.is_complete()]
        incomplete = [v for v in video_groups.values() if not v.is_complete()]
        
        return {
            "batch_code": batch_code,
            "total_videos": len(video_groups),
            "complete": len(complete),
            "incomplete": len(incomplete),
            "completeness_rate": len(complete) / max(len(video_groups), 1),
            "missing_details": [
                {"video_id": v.video_id, "missing": [t.value for t in v.missing_types()]}
                for v in incomplete
            ]
        }
```

### 自动补足

```python
def repair_batch(self, batch_code: str, max_concurrent: int = 5):
    """补足缺失文件"""
    check_result = self.check_batch(batch_code)
    
    if not check_result["incomplete"]:
        return {"message": "批次完整，无需补足"}
    
    with ThreadPoolExecutor(max_workers=max_concurrent) as pool:
        futures = []
        for item in check_result["missing_details"]:
            video_id = item["video_id"]
            missing_types = item["missing"]
            
            future = pool.submit(
                self._repair_single_video,
                video_id=video_id,
                batch_code=batch_code,
                missing_types=missing_types
            )
            futures.append(future)
        
        results = [f.result() for f in as_completed(futures)]
    
    return {
        "repaired": sum(1 for r in results if r["success"]),
        "failed": sum(1 for r in results if not r["success"])
    }

def _repair_single_video(self, video_id, batch_code, missing_types):
    """补足单个视频的缺失文件"""
    # 从数据库获取视频URL
    with get_db_session_with_retry() as db:
        video = db.query(Video).filter(Video.id == video_id).first()
        if not video:
            return {"success": False, "error": "视频记录不存在"}
    
    # 重新下载缺失文件
    downloader = VideoDownloader()
    # ... 按缺失类型重新下载并上传
```

## API 接口

```python
# api/routers/batch_integrity.py
POST /api/v1/batch-integrity/check/{batch_code}   # 校验指定批次
POST /api/v1/batch-integrity/repair/{batch_code}   # 补足指定批次
GET  /api/v1/batch-integrity/summary               # 所有批次完整性概览
```

## 实战经验总结

1. **乐观锁 vs 悲观锁**：选择乐观锁因为写冲突概率低（批次容量大），悲观锁会严重降低并发性能
2. **批次编码设计**：`日期_序号` 格式既可排序又可读，便于运维定位
3. **Snowflake ID**：避免自增 ID 在分布式环境下的冲突，且包含时间信息
4. **目录创建时机**：在批次创建时立即创建目录结构，避免下载时目录不存在
5. **补足策略**：只补缺失的文件类型，不重新下载已有文件，节省带宽和时间
