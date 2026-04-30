---
title: 流式下载机制解决API签名过期
category: 项目经验
direction: AI项目
project: Flickr-Downloader
tags:
  - 流式处理
  - API签名
  - 过期处理
  - 连续下载
  - 阈值控制
scenes:
  - API签名过期处理
  - 长时间下载任务续传
  - 大批量下载中途URL失效续传
pitfalls:
  - 阈值过小导致频繁API调用
  - 连续空页面误判任务结束
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 流式数据处理与批量导入
---
## 业务背景

大规模图片下载项目中遇到的核心问题：**API返回的图片下载URL具有时效性**，通常3-4小时后签名失效，返回403错误。

传统的"批量获取→批量下载"模式在处理大量数据时必然失败：
- 一次性获取1万张图片信息需要1-2小时
- 开始下载时，前面获取的URL已接近失效
- 大批量任务的成功率极低

业务约束条件：
- Flickr API限制每页最多500张，通常设为50张平衡效率
- 单个任务可能包含几万到几十万张图片
- API获取频率受限，无法无限制加速获取过程
- 必须保证下载成功率，避免重复获取造成的资源浪费

## 业务规则与数据设计

### 流式下载核心规则

1. **阈值触发机制**
   - 设置pending图片数量阈值（默认为预期总数的20%）
   - 当pending数量≤阈值时，获取下一页API数据补充
   - 确保始终有足够的待下载图片，但不会积压过多

2. **批次平衡策略**
   - 下载批次大小 = max(阈值 ÷ 2, 10)
   - 既保证下载效率，又避免获取速度跟不上下载速度
   - 典型配置：阈值40张，批次20张

3. **双轨并行模式**
   - 获取线程：监控pending数量，按需补充数据
   - 下载线程：持续消费pending状态图片
   - 两个过程异步并行，互不阻塞

### 关键数据结构

**任务进度追踪字段**：
```sql
total_count: INTEGER      -- 已获取图片总数（持续增长）
current_page: INTEGER     -- 当前获取到的页码
downloaded_count: INTEGER -- 已下载成功数
pending_count: INTEGER    -- 计算字段：SELECT COUNT(*) WHERE status='pending'
```

**流式控制状态**：
```python
refill_threshold: int     -- 补充阈值
fetching_complete: bool   -- 获取是否完成
empty_page_count: int     -- 连续空页计数器
current_page: int         -- 当前获取页码
batch_size: int          -- 下载批次大小
```

## 完整实现流程

### 1. 初始化流式参数

```python
# 根据任务规模动态计算阈值
total_expected = (end_page - start_page + 1) * per_page if end_page else 10000
refill_percent = Setting.get('streaming_refill_percent', 20)  # 默认20%
refill_threshold = max(total_expected * refill_percent // 100, 10)
batch_size = max(refill_threshold // 2, 10)  # 下载批次大小
```

### 2. 双轮循环控制逻辑

```
外层循环：持续运行直到任务完成
├── 检查是否需要补充数据（pending数量≤阈值 且 获取未完成）
│   ├── 获取下一页API数据
│   ├── 解析并存储图片信息
│   └── 更新获取状态
├── 获取当前批次待下载图片
├── 并发下载本批次图片
└── 统计结果并继续下一轮
```

### 3. 获取与下载的时序控制

```
时间轴：0----30s----60s----90s----120s
获取：  页1   页2    页3    页4     页5
下载：  ↑批1  ↑批2   ↑批3   ↑批4    ↑批5
状态：  20→0  40→20  60→40  80→60   100→80
```

每次下载完成一个批次后，pending数量下降，触发下一页获取。

## 关键代码实现

### 流式下载主控制器

```python
async def _streaming_download(self, task):
    task_id = task['id']
    
    # 计算流式参数
    refill_threshold = self._calculate_refill_threshold(task)
    batch_size = max(refill_threshold // 2, 10)
    
    current_page = task['start_page']
    empty_page_count = 0
    fetching_complete = False
    
    async with aiohttp.ClientSession() as session:
        while True:
            # 检查任务状态
            if self._is_task_paused_or_cancelled(task_id):
                break
            
            # 补充数据判断
            pending_count = Image.count_by_status(task_id, 'pending')
            if pending_count <= refill_threshold and not fetching_complete:
                success = await self._refill_data(task, current_page, empty_page_count)
                if success:
                    current_page += 1
                    empty_page_count = 0
                else:
                    empty_page_count += 1
                    if empty_page_count >= 5:
                        fetching_complete = True
            
            # 下载当前批次
            images = Image.get_pending_images(task_id, limit=batch_size)
            if not images:
                if fetching_complete:
                    break  # 所有数据获取完成且无待下载图片
                else:
                    await asyncio.sleep(0.5)  # 等待获取补充
                    continue
            
            await self._download_batch(session, images, task_id)
```

### 数据补充核心逻辑

```python
async def _refill_data(self, task, page, empty_count):
    """补充下一页数据"""
    page_data = await self._fetch_single_page(task, page, per_page, fetched_ids)
    
    if not page_data:
        return False
    
    # 区分API原始空返回和去重后空
    if page_data.get('api_empty', False):
        # API本身返回空，计入连续空页
        return False
    
    if page_data['inserted_count'] > 0:
        # 成功获取到新数据
        Task.update_progress(task_id, 
                           total_count=page_data['inserted_count'],
                           current_page=page)
        return True
    
    # 去重后无新数据，不计入空页
    return True
```

### 批次下载执行器

```python
async def _download_batch(self, session, images, task_id):
    """并发下载一个批次的图片"""
    
    # 创建异步下载任务
    tasks = []
    for img in images:
        task = asyncio.create_task(
            downloader._download_single_image(session, img, task_folder, task_id)
        )
        tasks.append(task)
    
    # 等待批次完成
    try:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        success_count = sum(1 for r in results if r is True)
        logger.info(f'批次完成: 成功{success_count}/{len(results)}张')
    except asyncio.CancelledError:
        logger.info('批次下载被取消')
```

## 遇到的问题与解决过程

### 问题1：阈值设置过小导致频繁API调用

**发现场景**：设置阈值为5张图片时，几乎每次下载完成都触发API获取。

**问题分析**：
- 下载速度 > API获取速度时，pending队列迅速清空
- 频繁的API调用触发限频，反而降低整体效率
- 获取线程和下载线程竞争资源

**解决方案**：动态阈值计算
- 基于任务规模设置合理阈值：`total_expected * 20% / 100`
- 最小阈值保护：确保不少于10张
- 批次大小联动：下载批次 = 阈值 ÷ 2

### 问题2：连续空页面的误判

**发现场景**：某些大型群组在中间页码出现临时空响应，导致任务提前结束。

**根因分析**：
- 网络抖动或服务端负载导致偶发空响应
- 去重逻辑导致的空结果与API真实空响应混淆
- 单次空响应就结束获取，数据丢失严重

**解决方案**：精确的空页面判断
```python
# 区分三种空情况
if not images_data:
    # API原始返回空 → 计入连续空页
    return {'api_empty': True, 'inserted_count': 0}
elif not new_images_after_dedup:
    # 去重后为空 → 不计入连续空页  
    return {'api_empty': False, 'inserted_count': 0}
else:
    # 正常数据 → 重置空页计数器
    empty_page_count = 0
```

### 问题3：内存占用随任务规模线性增长

**发现场景**：10万张图片的任务导致内存占用超过2GB。

**问题分析**：
- 原始方案将fetched_image_ids存储为Python set
- 大规模任务中，set包含几十万个字符串
- 内存占用与任务规模成正比

**解决方案**：数据库去重策略
```python
# 替代内存去重
def filter_new_images(image_ids):
    """基于数据库查询进行去重"""
    if not image_ids:
        return set()
    
    placeholders = ','.join('?' * len(image_ids))
    cursor.execute(f"""
        SELECT DISTINCT image_id 
        FROM images 
        WHERE image_id IN ({placeholders}) 
        AND status = 'downloaded'
    """, tuple(image_ids))
    
    downloaded = {row[0] for row in cursor.fetchall()}
    return set(image_ids) - downloaded
```

## 可复用经验

### 1. 时效性资源的流式处理模式
当处理有时效性的资源（URL、Token、凭证）时，采用"生产消费"流式模式：
- 根据资源时效期设置合理的缓存阈值
- 生产速度与消费速度动态平衡
- 避免批量获取导致的资源过期

### 2. 双轨并行的异步处理架构
将数据获取和数据处理分为独立的异步任务：
- 获取任务：监控队列长度，按需补充数据
- 处理任务：持续消费队列，专注业务逻辑
- 通过数据库状态字段实现协调

### 3. 阈值驱动的自适应控制
基于实际业务场景动态计算控制参数：
- 阈值 = 任务规模 × 缓存比例（如20%）
- 批次大小 = 阈值 ÷ 并发系数
- 最小值保护避免极端情况

### 4. 精确的异常状态判断
区分不同类型的异常状态，避免误判：
- 网络临时异常 vs 数据真正结束
- 去重导致的空结果 vs API原始空响应
- 通过计数器和状态标志精确判断

## 适用场景

1. **大规模数据采集系统**：需要处理有时效性约束的批量资源获取
2. **流媒体内容下载**：视频/音频URL具有签名有效期的场景
3. **第三方API数据同步**：Token或URL有失效期的批量数据处理
4. **实时数据处理管道**：需要平衡数据获取和处理速度的系统
5. **大文件分片下载**：分片URL有时效性，需要边获取边下载的场景
