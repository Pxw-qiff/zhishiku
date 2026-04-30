---
title: YouTube-10TB - 多维度YouTube搜索策略引擎
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - 多维搜索
  - yt-dlp
  - HashMap
  - HashSet
  - 去重
  - Gemini
scenes:
  - 突破YouTube搜索结果数量限制获取更多视频
  - 多维度搜索策略最大化数据覆盖率
  - 同一个关键词搜来搜去就那些视频怎么找到更多
pitfalls:
  - 搜索策略重叠导致大量重复
  - 分页深度受yt-dlp限制
  - 搜索频率被YouTube限流
  - Gemini变体生成API调用失败
related:
  - type: 上下游
    doc: 项目经验/AI项目/youtube-搜索缓存下载三层解耦
    note: 本模块是三层架构中搜索阶段的核心实现
  - type: 上下游
    doc: 项目经验/AI项目/youtube-视频格式降级智能过滤
    note: 搜索结果需要经过过滤器筛选后才进入下载
capabilities:
  - 多维度搜索策略生成（7类+倒序=100+策略/关键词）
  - 三重去重（ID+URL+MD5 HashSet）
  - 关键词变体生成（Gemini API）
created: 2025-06-13
complexity: ⭐⭐
---
# YouTube-10TB - 多维度YouTube搜索策略引擎

## 背景与问题

### 业务场景
单个关键词需要获取500+视频，但YouTube搜索API默认只返回50-100个结果。需要通过多维度搜索策略组合，突破数量限制，最大化数据覆盖率。

### 核心问题
1. **搜索结果数量有限**：YouTube单次搜索最多返回几百个结果
2. **结果高度重叠**：不同排序方式返回的结果大量重复
3. **关键词覆盖不足**：同一主题可能有多种表达方式，单一关键词覆盖面窄

## 方案设计

### SearchParameterManager 七维策略

```
为每个关键词生成100+搜索策略组合：

1. 基础排序策略: relevance / upload_date / view_count / rating（4种）
2. 时间分段策略: hour / today / week / month / year（5种）
3. 年份分段策略: 2015 / 2016 / ... / 2024（10种）
4. 分页深度策略: 1-50 / 51-100 / ... / 1401-1500（18段×3排序=54种）
5. 视频时长策略: short / medium / long（3种）
6. 搜索运算符策略: intitle: / "精确匹配"（多种）
7. 视频质量策略: HD / 4K等画质过滤

+ 倒序版本: 所有策略再生成reverse版，翻倍覆盖
```

## 实现过程

### 1. 搜索策略生成

```python
class SearchParameterManager:
    """多维度搜索参数管理器"""
    
    def generate_search_strategies(self, keyword, total_count=500):
        """为单个关键词生成多维度搜索策略"""
        strategies = []
        single_search_count = min(200, total_count // 4)
        
        # 7类策略
        strategies.extend(self._generate_base_strategies(keyword, ...))
        strategies.extend(self._generate_time_based_strategies(keyword, ...))
        strategies.extend(self._generate_year_based_strategies(keyword, ...))
        strategies.extend(self._generate_deep_pagination_strategies(keyword, ...))
        strategies.extend(self._generate_duration_based_strategies(keyword, ...))
        strategies.extend(self._generate_operator_based_strategies(keyword, ...))
        strategies.extend(self._generate_quality_based_strategies(keyword, ...))
        
        # 所有策略生成倒序版本（翻倍覆盖）
        reverse_strategies = self._generate_reverse_strategies(strategies)
        strategies.extend(reverse_strategies)
        
        return strategies  # 通常100+个策略
```

### 2. 分页深度挖掘（核心创新）

利用yt-dlp的 `playlist_start` 和 `playlist_end` 参数实现深度分页：

```python
def _generate_deep_pagination_strategies(self, keyword, target_count, single_search_count):
    """分页深度挖掘 - 从第1个到第1500个"""
    strategies = []
    
    # 18个分页段，逐段扩大
    page_ranges = [
        (1, 50), (51, 100), (101, 150), (151, 200),
        (201, 250), (251, 300), (301, 400), (401, 500),
        (501, 600), (601, 700), (701, 800), (801, 900),
        (901, 1000), (1001, 1100), (1101, 1200),
        (1201, 1300), (1301, 1400), (1401, 1500)
    ]
    
    # 每个分页段×3种排序 = 54个策略
    sort_orders = ['relevance', 'upload_date', 'view_count']
    
    for start, end in page_ranges:
        for sort_order in sort_orders:
            strategy = {
                'keyword': keyword,
                'search_query': self._build_search_query(keyword),
                'sort_order': sort_order,
                'playlist_start': start,
                'playlist_end': end,
                'count': end - start + 1,
                'strategy_type': 'deep_pagination',
                'description': f'深度分页-{start}到{end}-{sort_order}'
            }
            strategies.append(strategy)
    
    return strategies
```

### 3. 三重去重器（VideoDeduplicator）

```python
class VideoDeduplicator:
    """视频去重器 - 三重HashSet"""
    
    def __init__(self):
        self.seen_ids = set()       # video_id去重
        self.seen_urls = set()      # URL去重
        self.seen_hashes = set()    # 内容MD5去重
    
    def add_video(self, video):
        """尝试添加视频，返回(是否新增, hash值)"""
        video_id = video.get('id', '')
        url = video.get('webpage_url', '')
        
        # 第1层：video_id去重
        if video_id in self.seen_ids:
            return False, None
        
        # 第2层：URL去重
        if url in self.seen_urls:
            return False, None
        
        # 第3层：内容MD5去重（标题+作者+时长组合）
        content_hash = hashlib.md5(
            f"{video.get('title','')}{video.get('uploader','')}{video.get('duration',0)}".encode()
        ).hexdigest()
        
        if content_hash in self.seen_hashes:
            return False, None
        
        # 三重检查都通过，确认新视频
        self.seen_ids.add(video_id)
        self.seen_urls.add(url)
        self.seen_hashes.add(content_hash)
        
        return True, content_hash
```

### 4. 关键词变体生成（Gemini API）

```python
class KeywordVariantGenerator:
    """关键词变体生成器 - 扩展搜索覆盖面"""
    
    def generate_variants(self, keyword, max_variants=5):
        """用Gemini API生成关键词变体"""
        prompt = f"""为YouTube搜索关键词"{keyword}"生成{max_variants}个语义相近的变体：
        要求：
        1. 保持核心语义一致
        2. 使用不同的表达方式
        3. 包含英文和中文变体
        4. 只返回关键词列表，每行一个"""
        
        try:
            response = self.gemini_client.generate_content(prompt)
            variants = [line.strip() for line in response.text.split('\n') if line.strip()]
            return variants[:max_variants]
        except Exception as e:
            logger.warning(f"Gemini变体生成失败: {e}，使用空变体")
            return []
```

### 5. 搜索线程池并发执行

```python
class EnhancedFastSearcher:
    """增强版快速搜索器"""
    
    def search_videos_for_download(self, keywords, count_per_keyword):
        """并发搜索多个关键词"""
        deduplicator = VideoDeduplicator()
        all_results = {}  # HashMap: keyword → [videos]
        
        with ThreadPoolExecutor(max_workers=Config.SEARCH_MAX_THREADS) as executor:
            futures = {}
            for keyword in keywords:
                # 生成变体关键词
                variants = self.variant_generator.generate_variants(keyword)
                all_keywords = [keyword] + variants
                
                for kw in all_keywords:
                    strategies = self.param_manager.generate_search_strategies(kw, count_per_keyword)
                    for strategy in strategies:
                        future = executor.submit(self._execute_single_search, strategy)
                        futures[future] = (keyword, strategy)
            
            for future in as_completed(futures):
                keyword, strategy = futures[future]
                results = future.result()
                for video in results:
                    added, _ = deduplicator.add_video(video)
                    if added:
                        all_results.setdefault(keyword, []).append(video)
        
        return all_results
```

## 遇到的问题与解决

### 问题1：搜索策略重叠率高
**现象**：100+策略返回的视频中，实际新增比例只有30%，大量重复。
**解决**：三重去重器在搜索阶段即时过滤。同时，分页深度策略是获取新增视频最有效的手段，时间/年份策略其次。接受30%有效率作为可接受的覆盖代价。

### 问题2：yt-dlp分页深度有上限
**现象**：`playlist_end` 超过约500-1000后，YouTube不再返回更多结果。
**解决**：通过组合不同排序方式（relevance/upload_date/view_count）×不同分页段，间接扩大覆盖。相当于在不同"视角"下各自翻500页，综合覆盖达1500+。

### 问题3：Gemini变体生成超时
**现象**：Gemini API偶尔超时（5秒以上），阻塞搜索流程。
**解决**：设置3秒超时，失败时返回空变体列表，不影响原始关键词搜索。变体是锦上添花，不是核心依赖。

## 可复用经验

### 适用场景
- **搜索引擎数据采集**：任何需要最大化搜索覆盖的爬虫系统
- **API结果数量有限**：通过参数组合突破单次查询结果上限
- **大规模去重**：HashSet三重去重，O(1)时间复杂度

### 设计要点
1. **多维度交叉**：排序×时间×分页的笛卡尔积，远超单一维度效果
2. **去重前置**：搜索阶段即时去重，避免大量重复数据进入后续流程
3. **变体可选**：AI变体生成是增强手段，失败不影响核心逻辑
4. **接受冗余**：100策略30%有效率是可接受的，用搜索冗余换取覆盖完整
