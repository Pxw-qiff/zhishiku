---
title: Flickr多源图片批量下载业务设计
category: 项目经验
direction: AI项目
project: Flickr-Downloader
tags:
  - 业务设计
  - 多源适配
  - 任务调度
  - Flickr API
  - 进度管理
scenes:
  - 批量图片下载系统
  - 多源数据采集方案
  - 需要从多个来源批量下载大量图片
pitfalls:
  - 大批量任务URL签名过期
  - API返回空页面误判任务结束
  - 群组URL的ID解析失败
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 分布式任务调度与负载均衡
---
## 业务背景

Flickr作为全球最大的图片社区平台，拥有海量高质量图片资源。项目需要支持从三个不同维度批量获取图片：

1. **关键词搜索**：根据用户输入关键词，获取相关图片
2. **群组采集**：获取特定群组内所有成员分享的图片  
3. **博主采集**：获取指定用户上传的所有图片

面临的核心业务约束：
- Flickr API有严格的访问频率限制
- 图片URL签名具有时效性（通常几小时后失效）
- 不同获取方式的API参数和响应结构存在差异
- 需要支持大批量数据（单个任务可能涉及数万张图片）

## 业务规则与数据设计

### 核心业务规则

1. **URL解析规则**
   - 群组URL格式：`https://www.flickr.com/groups/[群组路径名]/`
   - 博主URL格式：`https://www.flickr.com/photos/[用户ID或用户名]/`
   - 解析出的路径名需要进一步获取真正的NSID（如`128470702@N02`格式）

2. **分页获取规则**
   - 每页默认50张图片（可配置1-500）
   - 支持指定页码范围（如只获取第10-20页）
   - 连续5次API返回空数据才停止获取

3. **数据去重规则**
   - 任务内去重：基于`image_id`，避免同一任务重复存储
   - 全局去重：跨任务检查，已下载成功的图片直接跳过

### 关键数据结构设计

**任务表字段设计**：
```sql
-- 任务基础信息
task_type: 'search'|'group'|'blogger'  -- 任务类型
keyword: TEXT                          -- 搜索关键词（仅搜索任务）
source_url: TEXT                       -- 原始URL
source_id: TEXT                        -- 解析后的真实ID

-- 分页控制
start_page: INTEGER DEFAULT 1          -- 起始页码
end_page: INTEGER                      -- 结束页码（NULL表示获取全部）
current_page: INTEGER DEFAULT 1       -- 当前进度页码
per_page: INTEGER DEFAULT 50          -- 每页数量

-- 进度统计
total_count: INTEGER DEFAULT 0        -- 已获取图片总数
downloaded_count: INTEGER DEFAULT 0   -- 已下载成功数
failed_count: INTEGER DEFAULT 0       -- 下载失败数
skipped_count: INTEGER DEFAULT 0      -- 跳过数（已存在）
```

**图片表字段设计**：
```sql
task_id: INTEGER                       -- 关联任务ID
image_id: TEXT NOT NULL               -- Flickr图片唯一标识
download_url: TEXT                    -- 主要下载URL
fallback_urls: TEXT                   -- 备用URL列表（JSON格式）
resolution: TEXT                      -- 分辨率标识（如url_h, url_o）
width/height: INTEGER                 -- 图片尺寸
status: 'pending'|'downloaded'|'failed'  -- 下载状态
version: INTEGER DEFAULT 1           -- 乐观锁版本号
```

## 完整实现流程

### 1. 任务创建与参数解析

```
用户输入URL/关键词
↓
URLParser解析（群组/博主需要解析路径名）
↓
创建Task记录（状态：pending）
↓
启动后台执行线程
```

**关键判断逻辑**：
```python
# 群组URL解析
if task_type == 'group':
    group_path = URLParser.parse_group_url(source_url)  # 获取路径名
    if not URLParser.is_nsid_format(group_path):
        # 通过浏览器访问页面，从HTML中提取真实群组ID
        real_group_id = await fetch_real_group_id(group_path)
```

### 2. API参数获取与验证

```
检查设置中的API凭证
↓
如果凭证缺失或过期 → 启动浏览器自动获取
↓
验证API Key有效性
↓
更新任务状态为running
```

### 3. 流式数据获取

```
设置补充阈值（默认pending数量≤总数20%时补充）
↓
【循环】检查pending图片数量
↓
如果≤阈值 → 获取下一页API数据
↓
解析图片信息并插入数据库
↓
直到：连续5页空数据 OR 达到指定结束页
```

**流式获取的核心价值**：避免一次性获取大量数据导致的内存占用和URL签名批量过期。

### 4. 并发下载执行

```
【并行执行】
从pending状态图片中获取批次（默认每批20张）
↓
为每张图片创建异步下载任务
↓
支持多URL重试（主URL失败时尝试备用URL）
↓
更新图片状态和任务进度
↓
继续下一批次直到完成
```

## 关键代码实现

### 任务执行调度器

```python
async def execute(self, task_id):
    # 获取执行权限（防止重复执行）
    if not await task_queue.acquire(task_id):
        return False
    
    # 解析真实ID（群组/博主需要）
    if task_type == 'group' and not is_nsid_format(source_id):
        source_id = await self._fetch_real_group_id(source_id)
    
    # 流式下载：边获取边下载
    await self._streaming_download(task)
```

### 流式下载控制逻辑

```python
async def _streaming_download(self, task):
    refill_threshold = total_expected * refill_percent // 100
    current_page = start_page
    empty_page_count = 0  # 连续空页计数
    
    while True:
        pending_count = Image.count_by_status(task_id, 'pending')
        
        # 需要补充数据的条件
        if pending_count <= refill_threshold and not fetching_complete:
            page_data = await self._fetch_single_page(task, current_page)
            if page_data and page_data.get('api_empty'):
                empty_page_count += 1
                if empty_page_count >= 5:  # 连续5页空数据才停止
                    fetching_complete = True
            else:
                empty_page_count = 0  # 重置计数器
        
        # 批量下载当前pending的图片
        images = Image.get_pending_images(task_id, limit=batch_size)
        if images:
            await self._download_batch(images)
```

### URL解析与ID获取

```python
async def _fetch_real_group_id(self, group_path):
    """从群组页面获取真实的群组NSID"""
    url = f"https://www.flickr.com/groups/{group_path}/"
    page = await browser_manager.get_api_page()
    await page.goto(url)
    content = await page.content()
    
    # 从HTML中提取真实群组ID
    real_id = URLParser.extract_group_id_from_html(content)
    return real_id
```

## 遇到的问题与解决过程

### 问题1：大批量任务URL签名过期

**发现场景**：一次性获取1万张图片信息后再开始下载，发现后面的图片URL已失效返回403。

**排查过程**：
1. 测试发现Flickr图片URL签名有效期约3-4小时
2. 大批量任务从获取到下载完成往往超过此时间
3. 传统的"先获取全部，再下载"模式不适用

**解决方案**：设计流式下载机制
- 设置pending图片数量阈值（默认20%）  
- 当pending数量低于阈值时才获取下一页
- 确保获取和下载的时间差最小化

### 问题2：API返回空页面的判断逻辑

**发现场景**：某些任务提前结束，实际还有更多数据未获取。

**排查过程**：
1. 发现API偶尔返回空结果（网络抖动或服务端问题）
2. 原逻辑遇到空页面就停止，导致数据丢失
3. 需要区分"真正的数据结束"和"临时的空响应"

**解决方案**：连续空页判断机制
- 连续5次API返回空数据才认为结束
- 区分API原始空返回和去重后空结果
- 每次成功获取数据时重置计数器

### 问题3：群组/博主URL的ID解析

**发现场景**：用户输入的群组URL无法直接用于API调用。

**根因分析**：
- 用户输入：`https://www.flickr.com/groups/centralparknyc/`
- API需要：群组的真实NSID如`2427173@N24`  
- URL中的路径名只是显示别名，非真实ID

**解决方案**：两级解析机制
1. URLParser从URL中解析路径名
2. 通过浏览器访问页面，从HTML元标签中提取真实NSID
3. 缓存已解析的ID避免重复解析

## 可复用经验

### 1. 流式处理大批量API数据
当API响应数据有时效性时，采用"边获取边处理"的流式模式，通过阈值控制补充时机，避免数据过期。

### 2. 多级ID解析策略  
面对用户友好URL与API实际参数不一致的情况，设计两级解析：先解析表面标识，再通过页面内容获取真实标识。

### 3. 容错性API调用
通过连续空结果计数而非单次判断来确定数据结束，提高网络抖动情况下的数据获取完整性。

### 4. 任务进度可视化
设计细粒度的进度字段（total_count, downloaded_count, failed_count, skipped_count），支持实时进度展示和断点恢复。

## 适用场景

1. **大规模内容采集系统**：需要从第三方平台批量获取媒体资源
2. **多源数据整合项目**：单一系统需要支持多种数据来源和获取方式  
3. **有时效性约束的数据处理**：API响应包含有失效期的URL或临时凭证
4. **用户友好的批量操作工具**：需要支持用户输入各种格式的源标识
