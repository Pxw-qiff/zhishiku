---
title: YouTube-10TB - 视频格式降级与智能过滤机制
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - 视频过滤
  - 格式降级
  - yt-dlp
  - MySQL缓存
  - 批量验证
scenes:
  - 批量下载前预检过滤减少无效下载
  - 视频格式不可用时自动降级重试
  - 有些视频下载失败是因为格式问题能不能自动换一种格式下
pitfalls:
  - 年龄验证视频无法获取格式
  - 超大视频导致内存耗尽
  - 缓存命中率低时验证耗时长
  - 代理导致格式检查失败
related:
  - type: 上下游
    doc: 项目经验/AI项目/youtube-多维度搜索策略引擎
    note: 搜索结果经过本模块过滤后才进入下载
  - type: 上下游
    doc: 项目经验/AI项目/youtube-规范化存储数据交付
    note: 过滤通过的视频由StorageManager存储
capabilities:
  - 缓存优先批量过滤模式
  - 格式从高到低降级重试
  - 年龄/地区/大小多维度预检
created: 2025-06-13
complexity: ⭐⭐
---
# YouTube-10TB - 视频格式降级与智能过滤机制

## 背景与问题

### 业务场景
搜索到的视频列表中，部分视频因年龄限制、地区限制、格式不可用、超大文件等原因无法下载。如果不预先过滤直接下载，会浪费大量时间和带宽在注定失败的任务上。

### 核心问题
1. **无效下载浪费资源**：100个视频中可能20%无法下载，但不检查就不知道
2. **格式不可用**：视频最高质量格式下载失败，但低质量格式可能可用
3. **逐个验证太慢**：每个视频格式检查需要1-3秒，100个视频串行需要5分钟

## 方案设计

### 两层机制

```
第一层：EnhancedVideoFilter（预检过滤）
  MySQL缓存优先 → 并发批量验证 → 写回缓存
  目标：快速剔除不可下载的视频

第二层：VideoFormatResolver（下载时格式降级）
  获取所有格式 → 按分辨率从高到低尝试 → 每个格式3次重试
  目标：最大化下载成功率
```

## 实现过程

### 1. 预检过滤（EnhancedVideoFilter）

```python
class EnhancedVideoFilter:
    """增强视频过滤器 - 缓存优先+并发验证"""
    
    def filter_videos_unified(self, videos, keyword):
        """统一过滤入口"""
        # 第1步：MySQL缓存批量检查
        cached_results, uncached_videos = self._check_cache_batch(videos)
        
        # 第2步：对未缓存视频并发验证
        if uncached_videos:
            validated_results = self._validate_videos_batch(uncached_videos)
            # 写回MySQL缓存
            self._update_cache_batch(validated_results)
        
        # 第3步：合并结果
        passed = [v for v in cached_results + validated_results if v['passed']]
        
        # 第4步：内存清理
        del cached_results, uncached_videos, validated_results
        gc.collect()
        
        return passed
    
    def _check_cache_batch(self, videos):
        """MySQL缓存批量检查 - 避免重复验证"""
        cached, uncached = [], []
        video_ids = [v.get('id') for v in videos]
        
        # 批量查询MySQL video_filter_cache表
        cache_results = self.cache_manager.batch_query(video_ids)
        
        for video in videos:
            vid = video.get('id')
            if vid in cache_results:
                video['passed'] = cache_results[vid]['is_valid']
                cached.append(video)
            else:
                uncached.append(video)
        
        return cached, uncached
    
    def _validate_videos_batch(self, videos, batch_size=100):
        """并发批量验证（100个一批）"""
        results = []
        
        for batch in self._chunk(videos, batch_size):
            with ThreadPoolExecutor(max_workers=Config.SEARCH_MAX_THREADS) as executor:
                futures = {
                    executor.submit(self._validate_single_video, v): v 
                    for v in batch
                }
                for future in as_completed(futures):
                    result = future.result()
                    results.append(result)
        
        return results
    
    def _validate_single_video(self, video):
        """单个视频多维度验证"""
        video_id = video.get('id', '')
        
        # 检查1：video_data表去重（是否已下载过）
        if self._is_already_downloaded(video_id):
            return {'video': video, 'passed': False, 'reason': '已下载'}
        
        # 检查2：年龄限制
        if video.get('age_limit', 0) > 0:
            return {'video': video, 'passed': False, 'reason': '年龄限制'}
        
        # 检查3：时长过滤
        duration = video.get('duration', 0)
        if duration < Config.MIN_DURATION:
            return {'video': video, 'passed': False, 'reason': f'时长不足{Config.MIN_DURATION}秒'}
        
        # 检查4：文件大小预估
        filesize = video.get('filesize_approx', 0)
        if filesize > Config.MAX_VIDEO_SIZE_GB * 1024**3:
            return {'video': video, 'passed': False, 'reason': '超过大小限制'}
        
        # 检查5：格式可用性
        formats = self.helper.get_available_formats(video.get('webpage_url', ''))
        if not formats:
            return {'video': video, 'passed': False, 'reason': '无可用格式'}
        
        return {'video': video, 'passed': True, 'reason': 'OK'}
```

### 2. 下载时格式降级（VideoFormatResolver）

```python
class VideoFormatResolver:
    """视频格式解析和降级下载"""
    
    def download_video_with_format_fallback(self, entry, keyword, keyword_id,
                                            temp_dir, task_id, ydl_opts,
                                            min_resolution='360p', max_retries=5):
        """带格式降级重试的视频下载"""
        video_id = entry.get('id', '')
        
        # 第1步：获取所有可用格式
        all_formats = self.helper.get_available_formats(video_url, ydl_opts)
        if not all_formats:
            raise Exception("无法获取格式信息")
        
        # 第2步：过滤符合最低分辨率的格式
        valid_formats = self.helper.filter_formats_by_resolution(all_formats, min_resolution)
        if not valid_formats:
            raise Exception(f"所有格式都不满足{min_resolution}")
        
        # 第3步：按分辨率从高到低尝试
        for format_index, selected_format in enumerate(valid_formats):
            format_id = selected_format.get('format_id')
            resolution = f"{selected_format.get('height', 0)}p"
            
            # 每个格式最多重试3次
            for attempt in range(3):
                try:
                    if attempt > 0:
                        time.sleep(5)  # 格式内重试固定等待5秒
                    
                    format_specific_opts = ydl_opts.copy()
                    format_specific_opts['format'] = format_id
                    
                    result = self._download_single_video(
                        entry, keyword, keyword_id, temp_dir,
                        task_id, format_specific_opts, min_resolution
                    )
                    
                    if result:
                        return result  # 下载成功
                        
                except Exception as e:
                    if self._is_age_verification_error(str(e)):
                        raise  # 年龄验证不可重试
                    continue
        
        return None  # 所有格式都失败
    
    def _is_age_verification_error(self, error_str):
        """检查是否年龄验证错误"""
        age_keywords = ['age', 'verify', 'Sign in to confirm', 'age-restricted']
        return any(kw.lower() in error_str.lower() for kw in age_keywords)
```

## 遇到的问题与解决

### 问题1：缓存命中率低时验证耗时长
**现象**：首次运行时MySQL缓存为空，100%未命中，全部需要并发验证，耗时长。
**解决**：随着运行积累缓存命中率逐步提升。初期用更大的线程池并发验证加速。同时搜索阶段的`SEARCH_ONLY_MODE`会预填充缓存。

### 问题2：年龄验证视频无法获取格式列表
**现象**：某些视频在获取格式阶段就报年龄验证错误，而非下载阶段。
**解决**：在 `_is_age_verification_error` 中匹配年龄相关关键词，格式获取阶段检测到直接跳过，不浪费重试机会。

### 问题3：格式降级后文件质量差异大
**现象**：1080p格式失败后降级到360p，质量落差太大。
**解决**：`min_resolution='360p'` 设置最低可接受分辨率。低于此分辨率的格式直接跳过，宁可不下载也不要质量太差。

## 可复用经验

### 适用场景
- **批量媒体下载**：图片、视频、音频批量下载前的可用性预检
- **API降级重试**：主要接口失败时自动切换备用接口
- **缓存验证**：验证结果缓存到数据库，避免重复检查

### 设计要点
1. **缓存优先**：先查MySQL缓存，命中则跳过验证，命中率随运行时间提升
2. **批量+并发**：100个一批并发验证，比串行快10倍
3. **降级有底线**：`min_resolution` 设置最低质量标准，不无限降级
4. **不可恢复错误快速失败**：年龄验证等不可恢复错误直接跳过，不浪费重试
