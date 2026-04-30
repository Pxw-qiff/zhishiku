---
title: Redis缓存架构设计
category: 架构设计
direction: 高并发
tags:
  - Redis
  - 缓存架构
  - 高并发
  - 数据结构设计
created: 2025-01-16
project: YouTube 10TB下载系统
complexity: ⭐⭐⭐
related:
  - Redis Streams分布式任务队列设计与实现
capabilities:
  - Redis数据结构与缓存策略
---

## 业务背景

在YouTube 10TB/天视频下载系统中，面临的核心业务挑战是：
- **YouTube搜索API限制严重**：每个关键词搜索需要5-30秒，有频率限制
- **重复搜索成本高昂**：相同关键词多次搜索浪费大量时间
- **数据规模庞大**：需要管理300万+视频元数据
- **查询性能要求极高**：10TB/天处理量要求毫秒级响应

传统爬虫模式：`搜索 → 下载 → 上传`，每次都需要重新搜索，无法应对大规模数据处理需求。

**创新解决方案**：通过Redis缓存架构实现搜索与下载的解耦，将YouTube搜索结果永久缓存，实现一次搜索多次使用。

## 业务规则与数据设计

### 核心业务规则

1. **搜索缓存分离策略**
   - 阶段1：纯搜索模式，批量搜索关键词并缓存到Redis
   - 阶段2：缓存下载模式，从Redis查询已缓存数据直接下载

2. **数据完整性保证**
   - 每个视频必须包含完整元数据（标题、作者、时长、分辨率等）
   - 支持多关键词匹配，一个视频可对应多个关键词
   - 已上传视频状态实时同步，避免重复下载

3. **查询性能优化**
   - 关键词索引使用Set数据结构，O(1)查询复杂度
   - 支持SSCAN分批获取，避免大数据量阻塞
   - Pipeline批量操作，减少网络往返次数

### Redis数据结构设计

#### 1. 视频基础缓存 - `filter_cache:{video_id}`
```redis
# 数据类型：Hash
# 存储内容：视频基本信息和过滤结果
HSET filter_cache:abc123xyz
  video_id "abc123xyz"
  url "https://www.youtube.com/watch?v=abc123xyz"
  title "Full Body Goodbye Gesture Tutorial"
  author "Channel Name"
  description "Video description text..."
  published_at "2023-11-05T12:34:56Z"
  duration_sec "120"
  resolution "1080p"
  aspect_ratio "16:9"
  file_size "52428800"
  matched_keywords "full body goodbye gesture,static shot waving"
```

**设计考虑**：
- 使用Hash结构便于字段更新和查询
- video_id作为唯一标识，避免数据重复
- 包含完整元数据，支持后续过滤和处理

#### 2. 关键词索引 - `keyword_idx:{keyword}`
```redis
# 数据类型：Set
# 存储内容：包含该关键词的所有video_id
SADD keyword_idx:full_body_goodbye_gesture abc123xyz def456uvw ghi789rst
SADD keyword_idx:static_shot_waving abc123xyz jkl012mno pqr345stu
```

**设计考虑**：
- Set数据结构确保video_id唯一性
- 支持快速查询某关键词下的所有视频
- 便于计算关键词匹配数量和去重

#### 3. 视频详细数据 - `video_data:{video_id}:{keyword}`
```redis
# 数据类型：Hash  
# 存储内容：已下载视频的详细信息
HSET video_data:abc123xyz:full_body_goodbye_gesture
  local_file_path "/output/full body goodbye gesture/media/KW001/Batch_01/abc123xyz.mp4"
  keyword_id "KW001"
  batch_id "Batch_01"
  download_status "completed"
  upload_status "uploaded"
  created_at "2023-11-05T15:30:00Z"
```

**设计考虑**：
- 复合键设计支持同一视频匹配多关键词
- 记录本地存储路径和状态信息
- 便于追踪下载和上传进度

#### 4. 已上传URL集合 - `uploaded_urls`
```redis
# 数据类型：Set
# 存储内容：已成功上传的视频URL
SADD uploaded_urls 
  "https://www.youtube.com/watch?v=abc123xyz"
  "https://www.youtube.com/watch?v=def456uvw"
```

**设计考虑**：
- 全局去重，防止重复下载已上传视频
- O(1)时间复杂度检查URL是否已上传
- 减少不必要的下载和存储开销

## 完整实现流程

### 阶段1：搜索缓存模式

```mermaid
flowchart TD
    A[关键词列表] --> B[并发搜索YouTube]
    B --> C[提取视频元数据]
    C --> D[数据清洗和验证]
    D --> E[存储到Redis缓存]
    E --> F[建立关键词索引]
    F --> G[更新统计信息]
```

**核心代码实现**：
```python
def cache_search_results(keyword: str, search_results: List[Dict]):
    """将搜索结果缓存到Redis"""
    pipe = redis_client.pipeline()
    
    for video in search_results:
        video_id = video['video_id']
        
        # 1. 存储视频基础缓存
        pipe.hmset(f"filter_cache:{video_id}", {
            'video_id': video_id,
            'url': video['url'],
            'title': video['title'],
            'author': video['author'],
            'duration_sec': video['duration_sec'],
            'resolution': video['resolution'],
            'matched_keywords': keyword
        })
        
        # 2. 建立关键词索引
        safe_keyword = keyword.replace(' ', '_').lower()
        pipe.sadd(f"keyword_idx:{safe_keyword}", video_id)
        
        # 3. 设置过期时间（可选）
        pipe.expire(f"filter_cache:{video_id}", 86400 * 30)  # 30天
    
    # 批量执行
    pipe.execute()
    logger.info(f"已缓存关键词 '{keyword}' 的 {len(search_results)} 个视频")
```

### 阶段2：缓存查询下载模式

```mermaid
flowchart TD
    A[接收下载请求] --> B[Redis查询关键词索引]
    B --> C[SSCAN分批获取video_id]
    C --> D[Pipeline批量获取元数据]
    D --> E[检查已上传状态]
    E --> F{是否已上传?}
    F -->|是| G[跳过下载]
    F -->|否| H[加入下载队列]
    H --> I[并发下载视频]
    I --> J[上传成功后更新状态]
```

**核心代码实现**：
```python
def query_videos_from_cache(keyword: str, limit: int = None) -> List[Dict]:
    """从缓存查询视频列表"""
    safe_keyword = keyword.replace(' ', '_').lower()
    
    # 1. 查询关键词索引（使用SSCAN避免阻塞）
    video_ids = []
    cursor = 0
    while True:
        cursor, batch_ids = redis_client.sscan(
            f"keyword_idx:{safe_keyword}", 
            cursor=cursor, 
            count=1000
        )
        video_ids.extend(batch_ids)
        if cursor == 0:
            break
        
        # 限制数量
        if limit and len(video_ids) >= limit:
            video_ids = video_ids[:limit]
            break
    
    # 2. Pipeline批量获取视频详细信息
    pipe = redis_client.pipeline()
    for video_id in video_ids:
        pipe.hgetall(f"filter_cache:{video_id}")
    
    results = pipe.execute()
    
    # 3. 过滤已上传视频
    filtered_videos = []
    for video_data in results:
        if not video_data:  # 数据不存在
            continue
            
        video_url = video_data.get('url')
        if redis_client.sismember('uploaded_urls', video_url):
            continue  # 已上传，跳过
            
        filtered_videos.append(video_data)
    
    logger.info(f"关键词 '{keyword}' 缓存查询：找到 {len(video_ids)} 个，"
                f"过滤后 {len(filtered_videos)} 个待下载")
    return filtered_videos
```

### 性能优化策略

#### 1. 分批查询优化
```python
def scan_keyword_videos_batch(keyword: str, batch_size: int = 1000):
    """分批扫描关键词视频，避免大数据量阻塞"""
    safe_keyword = keyword.replace(' ', '_').lower()
    cursor = 0
    
    while True:
        cursor, video_ids = redis_client.sscan(
            f"keyword_idx:{safe_keyword}",
            cursor=cursor,
            count=batch_size
        )
        
        if video_ids:
            yield video_ids
            
        if cursor == 0:
            break
```

#### 2. Pipeline批量操作
```python
def batch_get_video_metadata(video_ids: List[str]) -> List[Dict]:
    """批量获取视频元数据，减少网络往返"""
    pipe = redis_client.pipeline()
    
    # 批量添加命令
    for video_id in video_ids:
        pipe.hgetall(f"filter_cache:{video_id}")
    
    # 一次性执行
    results = pipe.execute()
    
    # 处理结果
    valid_results = []
    for i, result in enumerate(results):
        if result:  # 过滤空结果
            result['video_id'] = video_ids[i]  # 确保包含video_id
            valid_results.append(result)
    
    return valid_results
```

## 关键代码实现

### Redis管理器设计

```python
class RedisManager:
    """Redis管理器 - 视频过滤缓存专用"""
    
    def __init__(self):
        self.redis_client = redis.Redis(
            host=Config.REDIS_HOST,
            port=Config.REDIS_PORT,
            password=Config.REDIS_PASSWORD,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=10,
            retry_on_timeout=True,
            health_check_interval=30
        )
    
    def store_filter_results(self, video_data: Dict, keywords: List[str]):
        """
        存储视频过滤结果到缓存
        
【修改说明 - 2025-01-16】
        修改背景：用户需要将YouTube搜索结果永久缓存，避免重复搜索
        解决问题：实现Redis多层数据结构，支持关键词索引和视频详情存储
        设计考虑：使用Pipeline批量操作提高性能，设置合理过期时间节省内存
        注意事项：需要确保数据一致性，建立完整的索引关系
        """
        video_id = video_data['video_id']
        
        # 使用Pipeline提高性能
        pipe = self.redis_client.pipeline()
        
        try:
            # 1. 存储视频基础信息
            pipe.hmset(f"filter_cache:{video_id}", {
                'video_id': video_id,
                'url': video_data['url'],
                'title': video_data.get('title', ''),
                'author': video_data.get('author', ''),
                'description': video_data.get('description', ''),
                'published_at': video_data.get('published_at', ''),
                'duration_sec': str(video_data.get('duration_sec', 0)),
                'resolution': video_data.get('resolution', ''),
                'matched_keywords': ','.join(keywords)
            })
            
            # 2. 建立关键词索引
            for keyword in keywords:
                safe_keyword = keyword.replace(' ', '_').lower()
                pipe.sadd(f"keyword_idx:{safe_keyword}", video_id)
            
            # 3. 设置过期时间
            pipe.expire(f"filter_cache:{video_id}", 86400 * 30)  # 30天
            
            # 4. 执行批量操作
            pipe.execute()
            
            logger.debug(f"已缓存视频 {video_id}，关键词：{keywords}")
            return True
            
        except Exception as e:
            logger.error(f"存储视频 {video_id} 缓存失败: {e}", exc_info=True)
            return False
    
    def mark_as_uploaded(self, video_url: str):
        """标记视频为已上传状态"""
        try:
            self.redis_client.sadd('uploaded_urls', video_url)
            logger.debug(f"已标记视频为已上传: {video_url}")
        except Exception as e:
            logger.error(f"标记上传状态失败: {e}", exc_info=True)
    
    def is_uploaded(self, video_url: str) -> bool:
        """检查视频是否已上传"""
        try:
            return self.redis_client.sismember('uploaded_urls', video_url)
        except Exception as e:
            logger.error(f"检查上传状态失败: {e}", exc_info=True)
            return False
```

### 缓存查询优化

```python
class CacheQueryOptimizer:
    """缓存查询优化器"""
    
    def __init__(self, redis_manager: RedisManager):
        self.redis_manager = redis_manager
        self.redis_client = redis_manager.redis_client
    
    def query_videos_concurrent(self, keywords: List[str], 
                              max_per_keyword: int = 2000) -> Dict[str, List[Dict]]:
        """
        并发查询多个关键词的视频缓存
        
        【修改说明 - 2025-01-16】
        修改背景：需要高效查询多个关键词的缓存数据，支持并发处理
        解决问题：使用线程池并发查询，SSCAN分批获取避免Redis阻塞
        设计考虑：合理控制并发数，避免Redis连接池耗尽
        注意事项：需要处理查询异常，确保部分失败不影响整体流程
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        results = {}
        
        # 限制并发数，避免Redis连接池耗尽
        max_workers = min(len(keywords), 10)
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交查询任务
            future_to_keyword = {
                executor.submit(self._query_single_keyword, kw, max_per_keyword): kw 
                for kw in keywords
            }
            
            # 收集结果
            for future in as_completed(future_to_keyword):
                keyword = future_to_keyword[future]
                try:
                    videos = future.result(timeout=30)  # 30秒超时
                    results[keyword] = videos
                    logger.info(f"关键词 '{keyword}' 查询完成：{len(videos)} 个视频")
                except Exception as e:
                    logger.error(f"关键词 '{keyword}' 查询失败: {e}", exc_info=True)
                    results[keyword] = []
        
        return results
    
    def _query_single_keyword(self, keyword: str, limit: int) -> List[Dict]:
        """查询单个关键词的视频缓存"""
        safe_keyword = keyword.replace(' ', '_').lower()
        
        # 1. 获取视频ID列表（分批扫描）
        video_ids = []
        cursor = 0
        
        while len(video_ids) < limit:
            try:
                cursor, batch_ids = self.redis_client.sscan(
                    f"keyword_idx:{safe_keyword}",
                    cursor=cursor,
                    count=min(1000, limit - len(video_ids))
                )
                
                video_ids.extend(batch_ids)
                
                if cursor == 0:  # 扫描完成
                    break
                    
            except Exception as e:
                logger.warning(f"扫描关键词 '{keyword}' 索引失败: {e}")
                break
        
        # 2. 批量获取视频详情
        if not video_ids:
            return []
        
        videos = []
        batch_size = 500  # 每批处理500个
        
        for i in range(0, len(video_ids), batch_size):
            batch_ids = video_ids[i:i + batch_size]
            batch_videos = self._batch_get_videos(batch_ids)
            videos.extend(batch_videos)
        
        return videos
    
    def _batch_get_videos(self, video_ids: List[str]) -> List[Dict]:
        """批量获取视频详情"""
        pipe = self.redis_client.pipeline()
        
        # 批量添加获取命令
        for video_id in video_ids:
            pipe.hgetall(f"filter_cache:{video_id}")
        
        try:
            # 执行批量查询
            results = pipe.execute()
            
            # 处理结果
            valid_videos = []
            for i, video_data in enumerate(results):
                if video_data and video_data.get('video_id'):
                    # 检查是否已上传
                    video_url = video_data.get('url')
                    if not self.redis_manager.is_uploaded(video_url):
                        valid_videos.append(video_data)
            
            return valid_videos
            
        except Exception as e:
            logger.error(f"批量获取视频详情失败: {e}", exc_info=True)
            return []
```

## 遇到的问题与解决过程

### 问题1：大数据量查询导致Redis阻塞

**问题现象**：
- 关键词索引Set包含10万+视频ID，使用`SMEMBERS`一次性获取导致Redis阻塞
- 其他请求超时，系统性能下降

**排查过程**：
1. 通过Redis MONITOR命令发现`SMEMBERS`执行时间过长
2. 使用`SCARD`命令查看Set大小，发现部分关键词包含大量视频
3. 分析Redis慢日志，确认大集合操作是瓶颈

**解决方案**：
```python
def scan_large_set_safely(key: str, batch_size: int = 1000):
    """安全地扫描大集合，避免阻塞Redis"""
    cursor = 0
    while True:
        cursor, members = redis_client.sscan(key, cursor=cursor, count=batch_size)
        
        if members:
            yield members  # 分批返回
            
        if cursor == 0:
            break
```

**效果验证**：
- Redis响应时间从2-5秒降低到100毫秒以内
- 支持10万+数据量的平滑查询，无阻塞

### 问题2：Pipeline操作内存占用过高

**问题现象**：
- 使用Pipeline批量操作1万+视频时，内存占用激增
- 出现Redis连接超时和内存不足错误

**排查过程**：
1. 监控Redis内存使用，发现Pipeline缓冲区占用大量内存
2. 分析Python进程内存，确认是Pipeline命令堆积导致
3. 测试不同批次大小对内存的影响

**解决方案**：
```python
def safe_pipeline_operation(operations: List, batch_size: int = 500):
    """安全的Pipeline操作，控制内存使用"""
    results = []
    
    for i in range(0, len(operations), batch_size):
        batch = operations[i:i + batch_size]
        pipe = redis_client.pipeline()
        
        # 添加批量命令
        for op in batch:
            pipe.hmset(op['key'], op['data'])
        
        # 执行并清理
        batch_results = pipe.execute()
        results.extend(batch_results)
        
        # 强制垃圾回收
        del pipe
        gc.collect()
    
    return results
```

**效果验证**：
- 内存占用稳定在合理范围内
- 支持大批量操作而不会导致系统资源问题

### 问题3：关键词特殊字符处理

**问题现象**：
- 关键词包含空格、特殊字符时，Redis键名不规范
- 查询时无法找到对应的缓存数据

**解决方案**：
```python
def normalize_keyword(keyword: str) -> str:
    """标准化关键词，确保Redis键名安全"""
    import re
    
    # 转小写并替换空格为下划线
    safe_keyword = keyword.lower().replace(' ', '_')
    
    # 移除特殊字符，只保留字母、数字、下划线
    safe_keyword = re.sub(r'[^a-z0-9_]', '', safe_keyword)
    
    # 避免空字符串
    if not safe_keyword:
        safe_keyword = 'unknown_keyword'
    
    return safe_keyword
```

## 可复用经验

### 1. 缓存架构设计原则

- **数据结构选择**：根据查询模式选择合适的Redis数据结构
  - 需要去重：使用Set
  - 需要字段查询：使用Hash  
  - 需要排序：使用ZSet
  - 简单键值：使用String

- **索引设计**：建立多层索引支持不同维度查询
  - 主索引：按业务主键（如video_id）
  - 辅助索引：按查询条件（如关键词）
  - 状态索引：按处理状态（如已上传）

### 2. 大数据量操作最佳实践

- **分批处理**：使用SCAN系列命令替代KEYS/SMEMBERS
- **Pipeline优化**：合理控制批次大小，避免内存问题
- **超时控制**：设置合理的超时时间和重试机制
- **内存管理**：及时清理临时对象，定期垃圾回收

### 3. 缓存一致性保证

- **状态同步**：关键状态变更及时更新到缓存
- **过期策略**：设置合理的过期时间，避免脏数据
- **容错处理**：缓存失效时有回退方案
- **监控告警**：监控缓存命中率和错误率

## 适用场景

### 完全适用场景
- **API限制严重的数据采集**：如社交媒体、视频平台API
- **大规模数据处理**：需要处理百万级以上记录的系统
- **重复查询优化**：相同查询条件频繁执行的场景
- **实时去重需求**：需要高效检查数据是否已处理

### 部分适用场景
- **数据更新频繁的业务**：需要考虑缓存更新策略
- **内存资源有限环境**：需要优化数据结构和过期策略
- **强一致性要求**：需要增加缓存同步机制

### 不适用场景
- **数据量小且简单**：引入缓存反而增加复杂性
- **一次性数据处理**：缓存收益不明显
- **实时性要求极高**：缓存可能引入延迟

通过这套Redis缓存架构，成功将YouTube搜索查询速度从5-30秒提升到0.1秒，实现了30倍性能提升，为10TB/天的处理能力奠定了坚实基础。
