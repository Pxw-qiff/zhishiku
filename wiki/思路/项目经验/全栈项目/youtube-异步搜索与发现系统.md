---
title: YouTube 异步搜索与发现系统
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - asyncio
  - aiohttp
  - yt-dlp
  - 搜索策略
  - 并发控制
scenes:
  - YouTube关键词搜索自动化采集
  - 异步高并发爬虫与内容筛选
  - 视频内容去重与自动入库
pitfalls:
  - YouTube页面结构变化导致ytInitialData解析失败
  - 协程中调用同步yt-dlp需用asyncio.to_thread包装
  - 搜索结果翻页的continuation token提取不稳定
capabilities:
  - asyncio + aiohttp 协程高并发搜索
  - 多维度搜索策略矩阵（关键词×排序×时长×页数）
  - Redis Set 去重防重复导入
  - AI关键词自动扩展
related:
  - type: 同源模式
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 全景文档描述搜索在整体架构中的位置，本文深入搜索实现细节
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-高并发频道视频导入
    note: 搜索发现的视频通过导入模块写入数据库
created: 2026-04-12
complexity: ⭐⭐⭐
---

# YouTube 异步搜索与发现系统

## 业务背景

除了手动导入频道/视频 URL，系统还需要**主动搜索发现**符合条件的视频（中文普通话 + 人工字幕），持续扩充数据池。核心挑战：

- **搜索量大**：数十个关键词 × 多种排序策略 × 多页翻页 = 数千次搜索请求
- **筛选严格**：必须是中文内容且有人工上传字幕，过滤率高达 90%+
- **去重要求**：避免重复导入已有视频
- **速度要求**：协程并发搜索，最大化吞吐

## 双引擎架构

系统提供同步（线程池）和异步（协程）两种搜索引擎，通过配置切换：

```python
# core/search_processor.py 启动时自动选择
if ASYNC_SEARCH_AVAILABLE:
    # 使用 AsyncSearchProcessor（推荐）
    async_processor = AsyncSearchProcessor()
    asyncio.run(async_processor.run_search(...))
else:
    # 回退到同步线程池
    with ThreadPoolExecutor(max_workers=N) as pool:
        pool.map(self._sync_search, strategies)
```

## 多维度搜索策略矩阵

`core/search_parameter_manager.py` 管理搜索策略的排列组合：

```python
class SearchParameterManager:
    """多维度搜索参数管理器，生成 1100+ 种搜索策略"""
    
    def generate_strategies(self, keywords):
        strategies = []
        for keyword in keywords:
            for variant in self._generate_keyword_variants(keyword):
                for sort_by in ['relevance', 'upload_date', 'view_count']:
                    for duration in ['short', 'medium', 'long', None]:
                        strategies.append({
                            'keyword': variant,
                            'sort_by': sort_by,
                            'duration': duration,
                            'max_pages': settings.SEARCH_MAX_PAGES
                        })
        
        # 按配置比例随机采样执行
        execute_count = int(len(strategies) * settings.SEARCH_EXECUTE_RATIO)
        return random.sample(strategies, execute_count)
```

**关键词变体生成**：
- 原始关键词：`"中文教程"`
- 变体：`"中文教程 2024"`, `"中文教程 完整版"`, `"中文教程 字幕"` ...

### AI 关键词扩展

```python
# core/ai_keyword_expander.py
class AIKeywordExpander:
    """利用 LLM 自动扩展搜索关键词"""
    
    def expand(self, base_keywords):
        # 调用 LLM API 生成语义相关的扩展词
        prompt = f"基于以下关键词，生成10个语义相关的中文搜索词：{base_keywords}"
        expanded = self._call_llm(prompt)
        return base_keywords + expanded
```

## AsyncSearchProcessor 核心实现

`core/async_search.py` 是高并发搜索的核心，使用 `asyncio` + `aiohttp` 实现。

### 搜索阶段：asyncio.to_thread 包装 yt-dlp

```python
async def _search_single_strategy(self, strategy, semaphore):
    """执行单个搜索策略"""
    async with semaphore:  # 信号量控制并发
        try:
            # yt-dlp 是同步库，用 to_thread 包装到协程
            results = await asyncio.to_thread(
                self._ytdlp_search,
                query=strategy['keyword'],
                sort_by=strategy['sort_by'],
                duration=strategy.get('duration')
            )
            return results
        except Exception as e:
            logger.error(f"搜索失败: {strategy['keyword']}, 错误: {e}")
            return []

def _ytdlp_search(self, query, sort_by, duration):
    """同步 yt-dlp 搜索"""
    ydl_opts = {
        'quiet': True,
        'extract_flat': True,  # 只提取链接，不下载
        'proxy': settings.PROXY_URL if settings.DOWNLOAD_USE_PROXY else None,
    }
    search_url = f"ytsearch50:{query}"  # 搜索前 50 条
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        result = ydl.extract_info(search_url, download=False)
        return result.get('entries', [])
```

### 筛选阶段：aiohttp 直接请求 YouTube

搜索得到候选视频后，需要逐个检查是否符合条件（中文内容 + 人工字幕）。这里用 `aiohttp` 直接请求 YouTube 页面，比再调用 yt-dlp 快得多：

```python
async def _filter_videos(self, candidates, semaphore):
    """异步筛选视频"""
    connector = aiohttp.TCPConnector(limit=100, ttl_dns_cache=300)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [
            self._check_single_video(session, video, semaphore)
            for video in candidates
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return [r for r in results if r and not isinstance(r, Exception)]

async def _check_single_video(self, session, video, semaphore):
    """检查单个视频是否符合条件"""
    async with semaphore:
        url = f"https://www.youtube.com/watch?v={video['id']}"
        async with session.get(url, proxy=self.proxy) as resp:
            html = await resp.text()
            
            # 从 HTML 中提取 ytInitialData
            yt_data = self._extract_yt_initial_data(html)
            if not yt_data:
                return None
            
            # 检查是否中文内容
            if not self._is_chinese_content(yt_data):
                return None
            
            # 检查是否有人工字幕
            if not self._has_manual_subtitles(yt_data):
                return None
            
            return video
```

### ytInitialData 解析

YouTube 页面内嵌 `ytInitialData` JSON，包含视频详细信息：

```python
def _extract_yt_initial_data(self, html):
    """从 YouTube HTML 提取 ytInitialData"""
    pattern = r'var ytInitialData\s*=\s*({.*?});</script>'
    match = re.search(pattern, html)
    if match:
        return json.loads(match.group(1))
    return None

def _is_chinese_content(self, yt_data):
    """判断是否中文内容"""
    # 检查视频标题和描述中的中文字符比例
    title = self._get_video_title(yt_data)
    chinese_ratio = sum(1 for c in title if '\u4e00' <= c <= '\u9fff') / max(len(title), 1)
    return chinese_ratio > 0.3

def _has_manual_subtitles(self, yt_data):
    """检查是否有人工上传字幕（非自动生成）"""
    captions = self._get_caption_tracks(yt_data)
    for track in captions:
        if track.get('kind') != 'asr':  # asr = 自动生成
            if 'zh' in track.get('languageCode', ''):
                return True
    return False
```

### 翻页：Continuation Token

YouTube 搜索结果翻页使用 continuation token，而非传统分页：

```python
async def _search_with_pagination(self, session, query, max_pages=5):
    """带翻页的搜索"""
    all_videos = []
    continuation_token = None
    
    for page in range(max_pages):
        if page == 0:
            # 首页：直接请求搜索 URL
            url = f"https://www.youtube.com/results?search_query={query}"
            async with session.get(url) as resp:
                html = await resp.text()
                yt_data = self._extract_yt_initial_data(html)
                videos, continuation_token = self._parse_search_results(yt_data)
        else:
            # 后续页：使用 continuation token
            if not continuation_token:
                break
            videos, continuation_token = await self._fetch_continuation(
                session, continuation_token
            )
        
        all_videos.extend(videos)
    
    return all_videos
```

## 并发控制

```python
# 三层并发控制
keyword_semaphore = asyncio.Semaphore(settings.SEARCH_KEYWORD_CONCURRENCY)    # 关键词级 (默认 3)
strategy_semaphore = asyncio.Semaphore(settings.SEARCH_STRATEGY_CONCURRENCY)  # 策略级 (默认 5)
filter_semaphore = asyncio.Semaphore(settings.SEARCH_FILTER_CONCURRENCY)      # 筛选级 (默认 20)
```

搜索阶段并发低（避免被 YouTube 限流），筛选阶段并发高（轻量 HTTP 请求）。

## Redis 去重机制

使用 Redis Set 存储已导入的视频 ID，搜索时实时去重：

```python
class SearchDeduplicator:
    REDIS_KEY = "search:imported_videos"
    
    def is_duplicate(self, video_id):
        """检查视频是否已导入"""
        return self.redis_client.sismember(self.REDIS_KEY, video_id)
    
    def mark_imported(self, video_ids):
        """标记视频为已导入"""
        if video_ids:
            self.redis_client.sadd(self.REDIS_KEY, *video_ids)
    
    def _sync_from_db(self):
        """从 MySQL 同步已有视频 ID 到 Redis"""
        # 启动时执行，确保 Redis 和 DB 一致
        with get_db_session() as db:
            video_ids = db.query(Video.video_url_hash).all()
            pipe = self.redis_client.pipeline()
            for batch in chunk_list(video_ids, 1000):
                pipe.sadd(self.REDIS_KEY, *batch)
            pipe.execute()
```

## 搜索结果入库

筛选通过的视频调用现有的导入链路写入数据库：

```python
async def _import_qualified_videos(self, videos):
    """将合格视频导入数据库"""
    video_urls = [f"https://www.youtube.com/watch?v={v['id']}" for v in videos]
    
    with get_db_session_with_retry() as db:
        task_service = TaskService(db)
        result = task_service.import_video_urls(
            video_urls=video_urls,
            priority=0
        )
    
    # 标记已导入，防止重复搜索
    self.deduplicator.mark_imported([v['id'] for v in videos])
    
    logger.info(f"搜索导入完成: 导入 {result['imported_count']}, 跳过 {result['skipped_count']}")
```

## API 接口

```python
# api/routers/search.py
POST /api/v1/search/start    # 启动搜索（支持自定义关键词/策略数/执行比例）
POST /api/v1/search/stop     # 停止搜索
GET  /api/v1/search/status   # 实时状态（搜索数/中文数/有字幕数/已导入数/速度）
GET  /api/v1/search/config   # 当前配置
GET  /api/v1/search/dedup-stats   # 去重统计
POST /api/v1/search/sync-dedup   # 手动同步去重数据
```

## 实战经验总结

1. **asyncio.to_thread 包装同步库**：yt-dlp 是同步库，直接在协程中调用会阻塞事件循环，必须用 `asyncio.to_thread` 包装
2. **aiohttp 连接池配置**：`TCPConnector(limit=100, ttl_dns_cache=300)` 限制并发连接数 + DNS 缓存
3. **搜索/筛选分层并发**：搜索阶段低并发（3-5），筛选阶段高并发（20+），避免被限流
4. **continuation token 不稳定**：YouTube 页面结构经常变化，需要正则兜底 + 异常处理
5. **Redis Set 去重优于 DB 查询**：`SISMEMBER` O(1) 复杂度，比 MySQL `SELECT EXISTS` 快数个量级
