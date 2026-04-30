---
title: YouTube-10TB - 搜索-缓存-下载三层解耦架构
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - Redis
  - yt-dlp
  - 生产者-消费者
  - SSCAN
  - Pipeline
  - 搜索缓存分离
scenes:
  - 大规模数据采集中搜索与下载解耦提速30倍
  - 需要反复利用搜索结果的爬虫系统
  - 每次搜索5秒太慢了能不能缓存起来直接用
pitfalls:
  - YouTube搜索API限制
  - 搜索结果重复
  - Redis缓存与数据库一致性
  - SSCAN游标中途数据变化
related:
  - type: 同源模式
    doc: 项目经验/AI项目/youtube-Redis多维缓存高速去重
    note: 本文侧重架构分层设计，对方侧重Redis数据结构细节
  - type: 上下游
    doc: 项目经验/AI项目/youtube-多维度搜索策略引擎
    note: 搜索策略引擎是本架构第一阶段的核心实现
  - type: 上下游
    doc: 项目经验/AI项目/youtube-异步上传队列批量写入
    note: 本架构下载完成后触发异步上传队列
capabilities:
  - 搜索与下载两阶段解耦
  - Redis缓存优先查询模式
  - SSCAN分批遍历+Pipeline批量读取
created: 2025-06-13
complexity: ⭐⭐⭐
---
# YouTube-10TB - 搜索-缓存-下载三层解耦架构

## 背景与问题

### 业务场景
YouTube 10TB/天视频批量下载管理系统，需要从YouTube按关键词搜索并下载海量视频（日处理10TB+），部署在20台1000兆带宽服务器上，Redis已缓存233万+视频元数据。

### 核心问题
**传统串行模式"搜索→下载→上传"效率极低**：

1. **YouTube搜索慢**：每个关键词搜索耗时5-30秒，有API频率限制
2. **重复搜索浪费**：同一关键词每次任务都要重新搜索，结果大量重复
3. **搜索阻塞下载**：搜索完才能开始下载，带宽在搜索期间完全空闲

### 问题分析
```
传统模式（每次任务都走搜索）：
  YouTube搜索(5-30秒/关键词) → 过滤验证 → 下载 → 上传
  
问题：
  ① 搜索慢：100个关键词 × 30秒 = 50分钟纯搜索
  ② 重复搜索：同一关键词昨天搜过今天又搜，结果90%重复
  ③ 带宽浪费：搜索期间1000Mbps带宽完全闲置
```

## 方案设计

### 两阶段解耦架构
将"搜索"和"下载"拆分为完全独立的两个阶段，通过Redis缓存层解耦：

```
阶段1：只搜索模式（SEARCH_ONLY_MODE=true）
  YouTube多维度搜索 → 视频元数据 → 存入Redis + MySQL
  目标：积累233万+视频元数据缓存池

阶段2：缓存下载模式（CacheDownloader）
  Redis查询(0.1秒) → 过滤去重 → 直接下载 → 异步上传
  跳过YouTube搜索，速度提升30倍
```

### 核心数据流

```
阶段1数据写入路径：
  yt-dlp搜索 → VideoDeduplicator三重去重
      → Redis: filter_cache:{video_id} (Hash，视频元数据)
      → Redis: keyword_idx:{keyword} (Set，关键词→视频ID索引)
      → MySQL: video_filter_cache (验证缓存表)

阶段2数据读取路径：
  CacheDownloader.download_from_cache(keywords)
      → Redis: SMEMBERS keyword_idx:{keyword} → 获取video_id集合
      → Redis: HGETALL filter_cache:{video_id} → 获取元数据
      → Redis: SISMEMBER uploaded_urls → O(1)去重检查
      → 通过则下载 → 完成后 SADD uploaded_urls
```

## 实现过程

### 1. 只搜索模式（阶段1入口）

搜索结果通过 `EnhancedFastSearcher` 写入Redis缓存，配置 `SEARCH_ONLY_MODE=true` 时不触发下载：

```python
# enhanced_fast_searcher.py - 搜索结果写入缓存
class EnhancedFastSearcher:
    def search_videos_for_download(self, keywords, count_per_keyword):
        """多维度搜索，结果写入Redis缓存"""
        deduplicator = VideoDeduplicator()  # 三重去重器
        
        for keyword in keywords:
            # 生成多维度搜索策略（排序×时间×年份×分页 = 100+策略）
            strategies = self.param_manager.generate_search_strategies(keyword, count_per_keyword)
            
            for strategy in strategies:
                results = self._execute_search(strategy)
                for video in results:
                    added, video_hash = deduplicator.add_video(video)
                    if added:
                        # 写入Redis缓存（由redis_manager完成）
                        # filter_cache:{video_id} = Hash(元数据)
                        # keyword_idx:{keyword} = Set(video_id)
                        pass
```

### 2. 缓存下载模式（阶段2入口）

`CacheDownloader` 从Redis缓存直接查询已有视频元数据进行下载，跳过YouTube搜索：

```python
# cache_downloader.py - 从Redis缓存下载
class CacheDownloader:
    def download_from_cache(self, keywords, count_per_keyword):
        """从Redis缓存查询并下载视频"""
        
        # 并发查询多个关键词（CACHE_QUERY_CONCURRENT=5）
        with ThreadPoolExecutor(max_workers=Config.CACHE_QUERY_CONCURRENT) as executor:
            futures = {}
            for keyword in keywords:
                future = executor.submit(self._query_and_download_keyword, keyword, count_per_keyword)
                futures[future] = keyword
            
            for future in as_completed(futures):
                keyword_result = future.result()
                # 汇总结果...

    def _query_and_download_keyword(self, keyword, count):
        """单个关键词的缓存查询+下载流程"""
        
        # 第1步：从Redis查询关键词下所有video_id（毫秒级）
        video_ids = redis_manager.get_keyword_video_ids(keyword)
        # 内部实现：SMEMBERS keyword_idx:{keyword}
        
        # 第2步：SSCAN分批获取 + Pipeline批量查询元数据
        download_queue = []
        for batch_ids in self._batch_scan(video_ids, page_size=1000):
            # Pipeline批量获取详细信息
            videos_metadata = redis_manager.batch_get_video_data(batch_ids)
            
            for video in videos_metadata:
                # 第3步：O(1)检查是否已上传
                if redis_manager.is_url_uploaded(video['url']):
                    continue  # 跳过已上传
                
                download_queue.append(video)
                if len(download_queue) >= count:
                    break
        
        # 第4步：提交下载 → 完成后触发异步上传
        self._batch_download(download_queue, keyword)
```

### 3. 查询性能对比

| 操作 | 传统YouTube搜索 | Redis缓存查询 | 提升倍数 |
|------|----------------|--------------|---------|
| 单关键词查询 | 5-30秒 | 0.1-1秒 | 30x |
| 100关键词批量 | 50分钟 | 30秒 | 100x |
| 去重检查 | 需全量遍历 | O(1) SISMEMBER | ∞ |
| 元数据获取 | 需再次API调用 | HGETALL毫秒返回 | 50x |

### 4. 配置驱动切换

两个阶段通过环境变量切换，无需改代码：

```env
# 阶段1：只搜索，积累缓存
SEARCH_ONLY_MODE=true
SEARCH_MAX_THREADS=1500

# 阶段2：缓存下载，跳过搜索
SEARCH_ONLY_MODE=false
CACHE_DOWNLOAD_PAGE_SIZE=1000
CACHE_QUERY_CONCURRENT=5
CACHE_DOWNLOAD_QUEUE_SIZE=5000
```

## 遇到的问题与解决

### 问题1：SSCAN遍历中途数据变化
**现象**：SSCAN遍历keyword_idx集合时，其他线程同时在写入新数据，导致遍历结果不一致。
**解决**：SSCAN游标机制本身保证最终一致性（可能出现少量重复但不会遗漏）。在CacheDownloader侧通过VideoDeduplicator二次去重消除重复项。

### 问题2：搜索结果大量重复
**现象**：多种搜索策略（排序×时间×年份）返回的视频高度重叠，100策略实际只新增30%新视频。
**解决**：VideoDeduplicator 使用三重去重（video_id HashSet + URL HashSet + 内容MD5 HashSet），搜索阶段即时去重，避免重复写入Redis。

### 问题3：Redis内存增长过快
**现象**：233万视频元数据的filter_cache占用大量Redis内存。
**解决**：filter_cache只存必要字段（id/title/duration/url/uploader），完整信息在下载时再通过yt-dlp获取。每条记录约500字节，233万条约1.1GB，在可控范围内。

## 可复用经验

### 适用场景
- **数据采集系统**：搜索结果需要多次复用的爬虫（商品、图片、视频采集）
- **API限流场景**：外部API有频率限制，通过缓存层减少调用次数
- **批量处理流水线**：上游数据获取慢、下游处理快，通过中间缓存解耦

### 核心模式
```
生产者（搜索） → 缓存层（Redis） → 消费者（下载）
  慢、有限制        快、无限制         快、高并发
  
关键：两阶段可独立扩展，搜索跑一次，下载用多次
```

### 设计要点
1. **缓存层选择Redis**：支持Set（去重）+ Hash（元数据）+ Pipeline（批量），比MySQL查询快100倍
2. **配置驱动切换**：`SEARCH_ONLY_MODE` 环境变量控制，部署时灵活切换阶段
3. **增量积累**：缓存池只增不删（除非过期清理），每次搜索都在扩充缓存池
4. **去重前置**：搜索阶段即时去重比下载阶段去重效率高，避免无效下载
