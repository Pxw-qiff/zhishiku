---
title: 高并发频道/视频导入
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - yt-dlp
  - 批量导入
  - 去重
  - 异步并发
scenes:
  - 批量频道/视频URL导入与去重入库
  - yt-dlp extract_flat极速提取视频列表
  - 高并发异步数据入库防OOM
pitfalls:
  - extract_flat模式下部分频道返回空列表需重试
  - URL归一化不彻底导致去重遗漏
  - 批量commit间隔过大导致DB连接超时
capabilities:
  - extract_flat极速频道视频列表提取
  - URL MD5去重防重复导入
  - db_batch_utils分批入库防OOM
related:
  - type: 同源模式
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 全景文档描述导入在整体流程中的位置，本文深入导入实现细节
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-批次管理与数据完整性保障
    note: 导入时调用BatchAllocator分配批次
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-redis-streams任务调度系统
    note: 导入完成后TaskDispatcher从DB扫描并推入队列
created: 2026-04-12
complexity: ⭐⭐
---

# 高并发频道/视频导入

## 业务背景

系统支持三种导入方式，覆盖不同效率需求：

| 方式 | API | 场景 | 并发模型 |
|------|-----|------|----------|
| 标准导入 | `POST /tasks/channels` | 少量频道，同步等待 | 同步串行 |
| 简化导入 | `POST /tasks/videos-simple` | 视频ID/URL直接导入 | 同步 |
| 极速导入 | `POST /tasks/fast-import` | 大批量频道，异步 | asyncio + ThreadPool |

## 标准导入流程

`api/services/task_service.py` 处理标准频道/视频导入：

### 频道URL归一化

```python
def _normalize_channel_url(self, url: str) -> str:
    """归一化频道URL，统一格式"""
    url = url.strip()
    
    # 处理各种YouTube频道URL格式
    # https://www.youtube.com/@username
    # https://www.youtube.com/channel/UC...
    # https://www.youtube.com/c/ChannelName
    # https://youtube.com/@username
    
    # 去除尾部斜杠和多余参数
    parsed = urlparse(url)
    clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"
    return clean_url
```

### URL MD5 去重

```python
def _check_duplicates(self, urls: List[str], db: Session) -> Tuple[List[str], List[str]]:
    """检查URL是否已存在，返回(新URL列表, 重复URL列表)"""
    new_urls = []
    dup_urls = []
    
    for url in urls:
        url_hash = hashlib.md5(url.encode()).hexdigest()
        exists = db.query(Channel).filter(
            Channel.channel_url_hash == url_hash
        ).first()
        
        if exists:
            dup_urls.append(url)
        else:
            new_urls.append(url)
    
    return new_urls, dup_urls
```

Video 模型同样使用 MD5 hash 去重：

```python
class Video(Base):
    video_url_hash = Column(String(32), unique=True)  # URL的MD5
    
    @staticmethod
    def generate_url_hash(url: str) -> str:
        return hashlib.md5(url.encode()).hexdigest()
```

## FastImportService — 极速导入

`api/services/fast_import_service.py` 实现高并发异步导入，处理大批量频道（数百个）。

### 整体流程

```
输入: 数百个频道URL
    ↓
1. URL归一化 + 去重
    ↓
2. asyncio.gather 并发提取视频列表
   (每个频道用 yt-dlp extract_flat)
    ↓
3. 汇总所有视频URL + 二次去重
    ↓
4. BatchAllocator 分配批次
    ↓
5. db_batch_utils 批量写入 Video 表
    ↓
输出: 导入统计（总数/新增/跳过/失败）
```

### 并发视频列表提取

```python
class FastImportService:
    async def fast_import(self, channel_urls: List[str], db: Session):
        """极速导入：并发提取所有频道的视频列表"""
        
        # 1. 归一化 + 频道级去重
        normalized = [self._normalize_url(u) for u in channel_urls]
        new_channels, dup_channels = self._check_channel_duplicates(normalized, db)
        
        # 2. 并发提取视频列表
        semaphore = asyncio.Semaphore(settings.FAST_IMPORT_CONCURRENCY)  # 默认 10
        tasks = [
            self._extract_channel_videos(url, semaphore)
            for url in new_channels
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 3. 汇总并去重
        all_video_urls = []
        for result in results:
            if isinstance(result, Exception):
                logger.error(f"频道提取失败: {result}")
                continue
            all_video_urls.extend(result)
        
        # 视频级去重
        unique_videos = self._deduplicate_videos(all_video_urls, db)
        
        # 4. 分配批次 + 批量入库
        allocations = self.batch_allocator.allocate_items(len(unique_videos), db)
        self._batch_insert_videos(unique_videos, allocations, db)
        
        return {
            "total_channels": len(channel_urls),
            "new_channels": len(new_channels),
            "dup_channels": len(dup_channels),
            "total_videos": len(all_video_urls),
            "unique_videos": len(unique_videos),
        }
```

### extract_flat 模式提取

```python
async def _extract_channel_videos(self, channel_url: str, semaphore):
    """使用yt-dlp extract_flat提取频道视频列表"""
    async with semaphore:
        # 在线程池中执行同步yt-dlp调用
        return await asyncio.to_thread(
            self._sync_extract_flat, channel_url
        )

def _sync_extract_flat(self, channel_url: str) -> List[str]:
    """同步执行extract_flat"""
    ydl_opts = {
        'quiet': True,
        'extract_flat': True,       # 只提取链接，不下载
        'skip_download': True,
        'proxy': settings.PROXY_URL if settings.DOWNLOAD_USE_PROXY else None,
    }
    
    # 确保URL指向视频列表
    if '/videos' not in channel_url:
        channel_url = channel_url.rstrip('/') + '/videos'
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        result = ydl.extract_info(channel_url, download=False)
        entries = result.get('entries', [])
        
        video_urls = []
        for entry in entries:
            if entry and entry.get('id'):
                video_urls.append(
                    f"https://www.youtube.com/watch?v={entry['id']}"
                )
        
        return video_urls
```

**extract_flat 的优势**：只获取视频 ID 和基本元信息，不解析具体视频页面，速度比完整 extract 快 10x+。

## db_batch_utils — 批量入库工具

`common/db_batch_utils.py` 提供分批写入能力，防止大量数据一次性写入导致 OOM 或超时。

### 分批迭代器

```python
def batch_iterator(items: List, batch_size: int = 500):
    """将列表拆分为固定大小的批次"""
    for i in range(0, len(items), batch_size):
        yield items[i:i + batch_size]
```

### 批量插入

```python
def batch_insert_videos(db: Session, videos: List[Video], batch_size: int = 500):
    """分批插入视频记录"""
    total_inserted = 0
    
    for batch in batch_iterator(videos, batch_size):
        try:
            db.bulk_save_objects(batch)
            db.commit()
            total_inserted += len(batch)
            logger.info(f"已插入 {total_inserted} 条视频记录")
        except IntegrityError:
            # URL hash 冲突，逐条插入跳过重复
            db.rollback()
            for video in batch:
                try:
                    db.add(video)
                    db.commit()
                    total_inserted += 1
                except IntegrityError:
                    db.rollback()
                    logger.debug(f"跳过重复视频: {video.video_url}")
    
    return total_inserted
```

### 批量存在性检查

```python
def batch_check_exists(db: Session, url_hashes: List[str], batch_size: int = 1000):
    """批量检查URL hash是否已存在"""
    existing = set()
    
    for batch in batch_iterator(url_hashes, batch_size):
        results = db.query(Video.video_url_hash).filter(
            Video.video_url_hash.in_(batch)
        ).all()
        existing.update(r[0] for r in results)
    
    return existing
```

**关键设计**：`IN` 查询的参数数量有上限（MySQL 约 65535），必须分批查询。

## Channel 和 Video ORM 模型

### Channel 模型核心字段

```python
class Channel(Base):
    __tablename__ = "channels"
    
    id = Column(BigInteger, primary_key=True)    # Snowflake ID
    source_name = Column(String(50))              # 来源平台
    channel_url = Column(String(512))             # 频道URL
    channel_url_hash = Column(String(32), unique=True)  # URL MD5
    media_original_id = Column(String(128))       # YouTube频道ID
    status = Column(TINYINT, default=1)           # 1=待采集 2=采集中 3=已完成
    last_gathered_at = Column(DateTime)           # 上次采集时间
```

### Video 模型核心字段

```python
class Video(Base):
    __tablename__ = "videos"
    
    id = Column(BigInteger, primary_key=True)
    channel_id = Column(BigInteger, ForeignKey("channels.id"))
    batch_id = Column(BigInteger, ForeignKey("batches.id"))
    
    video_url = Column(String(512))
    video_url_hash = Column(String(32), unique=True)
    
    # 状态流转: DISCOVERED → QUEUED → DOWNLOADING → DOWNLOADED → UPLOADING → COMPLETED
    STATUS_DISCOVERED = 1
    STATUS_QUEUED = 2
    STATUS_DOWNLOADING = 3
    STATUS_DOWNLOADED = 4
    STATUS_UPLOADING = 5
    STATUS_COMPLETED = 6
    STATUS_FAILED = 7
    STATUS_SKIPPED = 8
    status = Column(TINYINT, default=1)
    
    # 元数据路径
    audio_path = Column(String(512))
    subtitle_path = Column(String(512))
    metadata_path = Column(String(512))
```

## API 接口与响应

```python
# 标准导入
POST /api/v1/tasks/channels
Body: { "urls": ["https://youtube.com/@ch1", ...] }
Response: {
    "imported_channels": 5,
    "skipped_channels": 2,
    "total_videos_discovered": 1500
}

# 极速导入
POST /api/v1/tasks/fast-import
Body: { "urls": [...], "concurrency": 10 }
Response: {
    "total_channels": 50,
    "new_channels": 45,
    "unique_videos": 12000,
    "batches_used": ["20260412_001", "20260412_002"]
}
```

## 实战经验总结

1. **extract_flat 是核心加速手段**：只提取 ID，不解析视频页，单频道从分钟级降到秒级
2. **二级去重策略**：频道级（channel_url_hash）+ 视频级（video_url_hash），避免重复入库
3. **批量 commit 间隔**：每 500 条 commit 一次，平衡性能与事务安全
4. **IntegrityError 降级**：bulk_save 遇到冲突后降级为逐条插入，保证最大化导入
5. **URL 归一化至关重要**：`youtube.com` vs `www.youtube.com` vs 带参数URL 都需统一处理
