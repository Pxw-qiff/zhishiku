---
title: YouTube-10TB - Redis多维缓存与高速去重架构
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - Redis
  - Hash
  - Set
  - SSCAN
  - Pipeline
  - 连接池
scenes:
  - 用Redis缓存百万级视频元数据实现毫秒级查询
  - 需要O(1)时间去重的大规模数据采集
  - 每次下载都要查一遍YouTube太慢了能不能缓存起来
pitfalls:
  - Redis内存膨胀
  - SSCAN遍历中途数据变化
  - Pipeline批量异常回滚
  - 连接池耗尽
related:
  - type: 同源模式
    doc: 项目经验/AI项目/youtube-搜索缓存下载三层解耦
    note: 本文侧重Redis数据结构设计细节，对方侧重架构分层
  - type: 互补方案
    doc: 项目经验/AI项目/Redis分级重试队列与Lua原子去重
    note: 本文是Hash/Set缓存场景，对方是队列+Lua原子操作场景
capabilities:
  - Redis多数据结构组合缓存方案
  - SSCAN分批遍历+Pipeline批量读取
  - O(1)去重检查模式
created: 2025-06-13
complexity: ⭐⭐
---
# YouTube-10TB - Redis多维缓存与高速去重架构

## 背景与问题

### 业务场景
系统已积累233万+视频元数据，需要支撑三种高频操作：缓存查询（替代YouTube搜索）、上传去重（避免重复上传）、关键词索引（快速定位某关键词下所有视频）。MySQL查询速度无法满足高并发需求。

### 核心问题
1. **查询慢**：MySQL全表扫描233万条记录需要数秒，无法支撑20台机器并发查询
2. **去重慢**：每下载一个视频都要查MySQL判断是否已上传，QPS受限于数据库连接
3. **索引缺失**：MySQL无法高效支持"某关键词下所有视频ID"的集合操作

## 方案设计

### 四种Redis数据结构

| Key模式 | 数据类型 | 用途 | 数据量 |
| --- | --- | --- | --- |
| `filter_cache:{video_id}` | Hash | 视频元数据缓存 | 233万+ |
| `keyword_idx:{keyword}` | Set | 关键词→视频ID索引 | 数千个关键词 |
| `video_data:{video_id}:{keyword}` | Hash | 下载详情(含文件路径) | 按需增长 |
| `uploaded_urls` | Set | 已上传URL去重集合 | 持续增长 |

## 实现过程

### 1. RedisManager 连接管理

```python
class RedisManager:
    """Redis连接管理器 - 连接池+自动重连+上下文管理器"""
    
    def __init__(self):
        self.pool = redis.ConnectionPool(
            host=Config.REDIS_HOST,
            port=Config.REDIS_PORT,
            password=Config.REDIS_PASSWORD,
            db=Config.REDIS_DB,
            max_connections=Config.REDIS_MAX_CONNECTIONS,  # 默认50
            socket_timeout=Config.REDIS_SOCKET_TIMEOUT,
            socket_connect_timeout=Config.REDIS_SOCKET_CONNECT_TIMEOUT,
            retry_on_timeout=True,
            health_check_interval=30
        )
        self.client = redis.Redis(connection_pool=self.pool)
    
    def get_connection(self):
        """获取连接（自动重连）"""
        try:
            self.client.ping()
            return self.client
        except redis.ConnectionError:
            # 重建连接池
            self.pool = self._create_pool()
            self.client = redis.Redis(connection_pool=self.pool)
            return self.client
```

### 2. 视频元数据缓存（Hash）

```python
def cache_video_metadata(self, video_id, metadata):
    """缓存视频元数据到 filter_cache:{video_id}"""
    key = f"filter_cache:{video_id}"
    # 只存必要字段，节省内存（每条约500字节）
    cache_data = {
        'id': video_id,
        'title': metadata.get('title', ''),
        'duration': str(metadata.get('duration', 0)),
        'url': metadata.get('webpage_url', ''),
        'uploader': metadata.get('uploader', ''),
        'upload_date': metadata.get('upload_date', ''),
        'view_count': str(metadata.get('view_count', 0)),
        'cached_at': datetime.now().isoformat()
    }
    self.client.hset(key, mapping=cache_data)

def get_video_metadata(self, video_id):
    """从缓存获取视频元数据"""
    key = f"filter_cache:{video_id}"
    data = self.client.hgetall(key)
    return data if data else None
```

### 3. 关键词索引（Set）+ SSCAN分批遍历

```python
def add_video_to_keyword_index(self, keyword, video_id):
    """将视频ID添加到关键词索引集合"""
    key = f"keyword_idx:{keyword}"
    self.client.sadd(key, video_id)

def get_keyword_video_ids(self, keyword):
    """获取关键词下所有视频ID（SMEMBERS）"""
    key = f"keyword_idx:{keyword}"
    return self.client.smembers(key)

def scan_keyword_videos(self, keyword, batch_size=1000):
    """SSCAN分批遍历（避免SMEMBERS阻塞大集合）"""
    key = f"keyword_idx:{keyword}"
    cursor = 0
    while True:
        cursor, batch = self.client.sscan(key, cursor=cursor, count=batch_size)
        if batch:
            yield batch
        if cursor == 0:
            break
```

### 4. Pipeline批量读取

```python
def batch_get_video_data(self, video_ids):
    """Pipeline批量获取视频元数据（减少网络往返）"""
    pipe = self.client.pipeline(transaction=False)
    
    for vid in video_ids:
        pipe.hgetall(f"filter_cache:{vid}")
    
    results = pipe.execute()
    
    videos = []
    for vid, data in zip(video_ids, results):
        if data:
            videos.append(data)
    
    return videos
```

### 5. O(1)上传去重

```python
def is_url_uploaded(self, url):
    """O(1)检查URL是否已上传"""
    return self.client.sismember('uploaded_urls', url)

def mark_url_uploaded(self, url):
    """标记URL已上传"""
    self.client.sadd('uploaded_urls', url)

def batch_check_uploaded(self, urls):
    """Pipeline批量去重检查"""
    pipe = self.client.pipeline(transaction=False)
    for url in urls:
        pipe.sismember('uploaded_urls', url)
    results = pipe.execute()
    return {url: is_uploaded for url, is_uploaded in zip(urls, results)}
```

### 6. 内存占用估算

```
filter_cache（233万条，每条约500字节）:
  Key: "filter_cache:dQw4w9WgXcQ" ≈ 30字节
  Value: Hash(8个字段) ≈ 500字节
  总计: 233万 × 530字节 ≈ 1.17GB

keyword_idx（假设5000个关键词，每个平均500个视频ID）:
  Key: "keyword_idx:python tutorial" ≈ 35字节
  Value: Set(500个11字节video_id) ≈ 5.5KB
  总计: 5000 × 5.5KB ≈ 27MB

uploaded_urls（假设100万个URL，每个约50字节）:
  总计: 100万 × 50字节 ≈ 50MB

总Redis内存: ≈ 1.25GB（可控范围内）
```

## 遇到的问题与解决

### 问题1：SSCAN遍历中途有写入
**现象**：SSCAN遍历keyword_idx集合时，搜索线程同时在写入新视频ID，导致遍历结果可能重复。
**解决**：Redis SSCAN保证不会遗漏数据（但可能有少量重复），在消费端用 `VideoDeduplicator` 二次去重消除重复。

### 问题2：Pipeline执行中部分命令失败
**现象**：Pipeline中100个HGETALL，部分key不存在返回空dict，不影响其他命令。但网络中断会导致整个Pipeline失败。
**解决**：Pipeline使用 `transaction=False`（非事务模式），网络异常时整体重试。对空结果在应用层过滤。

### 问题3：连接池耗尽
**现象**：20个下载线程+20个上传线程+5个查询线程，超过默认连接池大小，导致等待超时。
**解决**：将 `max_connections` 从默认10调整为50，覆盖所有线程需求并留有余量。

## 可复用经验

### 适用场景
- **大规模数据采集系统**：任何需要缓存+去重+索引的爬虫项目
- **元数据查询加速**：用Redis Hash替代MySQL查询，速度提升100x
- **实时去重**：Set的SISMEMBER是O(1)时间复杂度，适合高QPS去重

### 设计要点
1. **数据结构选型**：Hash存结构化数据、Set存集合和去重、SSCAN避免大集合阻塞
2. **Pipeline批量**：减少网络往返RTT，100个命令1次往返 vs 100次往返
3. **只存必要字段**：filter_cache只存8个核心字段，完整信息在下载时再获取
4. **连接池大小**：按最大并发线程数×1.5配置，避免等待超时
