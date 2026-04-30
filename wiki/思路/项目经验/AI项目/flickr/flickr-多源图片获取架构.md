---
title: Flickr多源图片获取架构
category: 项目经验
direction: AI项目
project: Flickr-Downloader
tags:
  - 多源适配
  - 策略模式
  - API集成
  - 业务架构
scenes:
  - 多平台图片采集
  - 多数据源适配架构
  - 批量图片获取
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 多平台图片采集
  - 多数据源适配架构
---
# 多源图片获取系统业务架构设计

## 背景与问题

### 业务需求
设计一个图片获取系统，支持从多个数据源获取图片资源：
1. **Flickr群组**：从指定群组获取成员上传的图片
2. **Flickr博主**：获取特定博主的所有公开图片  
3. **关键词搜索**：通过搜索关键词获取相关图片
4. **Pexels搜索**：从Pexels免费图库获取高质量图片

### 架构挑战
1. **数据源差异**：不同API的参数格式、响应结构、分页机制都不同
2. **统一接口**：需要为上层业务提供统一的调用接口
3. **扩展性要求**：未来可能接入更多图片源（Unsplash、Pixabay等）
4. **容错处理**：不同API的稳定性和限流策略不同

## 方案设计

### 整体架构：策略模式 + 工厂模式

```
┌──────────────────────────────────────────────────────────┐
│                    统一任务执行器                          │
│  ┌─────────────────────────────────────────────────────┐ │
│  │            任务类型路由器                           │ │
│  │  if task_type == 'search' → FlickrSearchStrategy   │ │
│  │  if task_type == 'group' → FlickrGroupStrategy     │ │
│  │  if task_type == 'blogger' → FlickrBloggerStrategy │ │
│  │  if task_type == 'pexels' → PexelsSearchStrategy   │ │
│  └─────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────┐
│                   策略实现层                              │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────┐   │
│  │FlickrSearch │  │FlickrGroup  │  │  PexelsSearch   │   │
│  │   Strategy  │  │  Strategy   │  │    Strategy     │   │
│  │             │  │             │  │                 │   │
│  │•参数构建    │  │•URL解析     │  │•免费API调用     │   │
│  │•搜索API调用 │  │•群组API调用 │  │•高质量筛选      │   │
│  │•结果解析    │  │•成员筛选    │  │•格式转换        │   │
│  └─────────────┘  └─────────────┘  └─────────────────┘   │
└──────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────┐
│                   数据适配层                              │
│          统一的Photo对象格式                              │
│  {                                                       │
│    "image_id": "唯一标识",                               │
│    "title": "标题",                                      │
│    "download_url": "下载地址",                           │
│    "resolution": "分辨率标识",                           │
│    "width": 宽度, "height": 高度                         │
│  }                                                       │
└──────────────────────────────────────────────────────────┘
```

### 核心设计模式

#### 1. **策略模式实现**
```python
class TaskExecutor:
    async def execute(self, task_id):
        task = Task.get_by_id(task_id)
        
        # 根据任务类型选择不同的执行策略
        if task['task_type'] == 'pexels_search':
            await self._pexels_streaming_download(task)
        elif task['task_type'] == 'search':
            await self._flickr_search_download(task)
        elif task['task_type'] == 'group':
            await self._flickr_group_download(task)
        elif task['task_type'] == 'blogger':
            await self._flickr_blogger_download(task)

    async def _flickr_search_download(self, task):
        """Flickr搜索策略：关键词搜索"""
        for page in range(start_page, end_page + 1):
            photos = await self.api_client.search_images(
                keyword=task['keyword'],
                page=page,
                per_page=task.get('per_page', 50)
            )
            await self._process_photos(photos, task)

    async def _flickr_group_download(self, task):
        """Flickr群组策略：群组图片获取"""
        for page in range(start_page, end_page + 1):
            photos = await self.api_client.get_group_photos(
                group_id=task['source_id'],
                page=page,
                per_page=task.get('per_page', 50)
            )
            await self._process_photos(photos, task)
```

#### 2. **API适配器模式**
```python
class FlickrAPIClient:
    """Flickr API适配器"""
    
    async def search_images(self, keyword, page, per_page):
        """统一的搜索接口"""
        url = f"https://api.flickr.com/services/rest"
        params = {
            'method': 'flickr.getty.affiliate.search',
            'search_phrase': keyword,
            'page_size': per_page,
            'page': page,
            'api_key': self.api_key,
            'format': 'json',
            'nojsoncallback': 1
        }
        
        response = await self._make_request(url, params)
        return self._parse_search_response(response)

    async def get_group_photos(self, group_id, page, per_page):
        """群组图片获取"""
        params = {
            'method': 'flickr.groups.pools.getPhotos',
            'group_id': group_id,
            'page': page,
            'per_page': per_page,
            'extras': 'url_sq,url_m,url_l,url_h,url_k,url_o,o_dims',
            # ... 其他参数
        }
        
        response = await self._make_request(self.base_url, params)
        return self._parse_photos_response(response)

class PexelsAPIClient:
    """Pexels API适配器"""
    
    async def search_photos(self, keyword, page, per_page):
        """Pexels搜索接口"""
        url = f"https://api.pexels.com/v1/search"
        headers = {'Authorization': self.api_key}
        params = {
            'query': keyword,
            'page': page,
            'per_page': per_page,
            'orientation': 'all'
        }
        
        response = await self._make_request(url, params, headers)
        return self._parse_pexels_response(response)
```

#### 3. **数据格式标准化**
```python
def _build_image_data(self, photo, task, source='flickr'):
    """构建标准化的图片数据结构"""
    if source == 'flickr':
        return {
            'task_id': task['id'],
            'image_id': str(photo.get('id', '')),
            'title': photo.get('title', ''),
            'owner_id': photo.get('owner', ''),
            'owner_name': photo.get('ownername', ''),
            'download_url': selected_url['url'],
            'resolution': selected_url['resolution'],
            'width': selected_url['width'],
            'height': selected_url['height'],
            'status': 'pending'
        }
    elif source == 'pexels':
        return {
            'task_id': task['id'],
            'image_id': str(photo['id']),
            'title': photo.get('alt', f"Pexels图片{photo['id']}"),
            'owner_id': photo['photographer_id'],
            'owner_name': photo['photographer'],
            'download_url': photo['src']['large'],
            'resolution': 'large',
            'width': photo['width'],
            'height': photo['height'],
            'status': 'pending'
        }
```

### URL解析与ID提取

#### 1. **Flickr群组URL解析**
```python
class URLParser:
    @staticmethod
    async def parse_group_url(url):
        """从群组URL提取真实的群组ID"""
        # 示例: https://www.flickr.com/groups/xspot/ 
        # 需要通过浏览器访问获取真实NSID
        
        page = await browser_manager.get_page()
        await page.goto(url)
        
        # 查找meta标签获取群组ID
        meta_element = await page.query_selector('meta[property="twitter:player"]')
        if meta_element:
            content = await meta_element.get_attribute('content')
            # 解析: https://embedr.flickr.com/groups/19961191@N00
            if '/groups/' in content:
                group_id = content.split('/groups/')[-1]
                return group_id
                
        return None

    @staticmethod
    def parse_blogger_url(url):
        """从博主URL提取用户ID"""
        # 示例: https://www.flickr.com/photos/128470702@N02/
        import re
        match = re.search(r'/photos/([^/]+)', url)
        return match.group(1) if match else None
```

#### 2. **多源URL适配**
```python
async def _fetch_real_source_id(self, task):
    """根据任务类型获取真实的数据源ID"""
    if task['task_type'] == 'group' and not URLParser.is_nsid_format(task['source_id']):
        # 群组链接需要浏览器解析
        real_id = await URLParser.parse_group_url(task['source_url'])
        if real_id:
            task['source_id'] = real_id
            logger.info(f'获取到真正的群组ID: {real_id}', task_id=task['id'])
        
    elif task['task_type'] == 'blogger' and not URLParser.is_nsid_format(task['source_id']):
        # 博主链接可直接正则解析
        real_id = URLParser.parse_blogger_url(task['source_url'])
        if real_id:
            task['source_id'] = real_id
            logger.info(f'获取到真正的用户ID: {real_id}', task_id=task['id'])
```

## 关键实现

### 1. 任务类型管理
```python
# 数据库任务类型定义
TASK_TYPES = {
    'search': 'Flickr关键词搜索',
    'group': 'Flickr群组图片',
    'blogger': 'Flickr博主图片', 
    'pexels_search': 'Pexels免费图库搜索'
}

# 前端任务创建表单
def validate_task_params(task_type, params):
    """根据任务类型验证必填参数"""
    if task_type in ['search', 'pexels_search']:
        if not params.get('keyword'):
            raise ValueError('搜索关键词不能为空')
    elif task_type in ['group', 'blogger']:
        if not params.get('source_url'):
            raise ValueError('源链接不能为空')
```

### 2. 分辨率选择统一化
```python
class ResolutionSelector:
    """统一的分辨率选择器，支持多种数据源"""
    
    @classmethod  
    def select_flickr_url(cls, photo_data, resolution):
        """Flickr分辨率选择"""
        preferred_fields = cls.RESOLUTION_MAP.get(resolution, ['url_o'])
        for field in preferred_fields:
            if photo_data.get(field):
                return cls._build_url_info(photo_data, field)
        return None
        
    @classmethod
    def select_pexels_url(cls, photo_data, resolution):
        """Pexels分辨率选择"""
        size_map = {
            '360p': 'small',
            '720p': 'medium', 
            '1080p': 'large',
            '4k': 'original'
        }
        
        size = size_map.get(resolution, 'large')
        if photo_data.get('src', {}).get(size):
            return {
                'url': photo_data['src'][size],
                'width': photo_data['width'],
                'height': photo_data['height']
            }
        return None
```

### 3. 错误处理与容错
```python
async def _handle_api_errors(self, response, source='flickr'):
    """统一的API错误处理"""
    if source == 'flickr':
        if response.get('stat') != 'ok':
            error_msg = response.get('message', '未知错误')
            if 'Invalid API Key' in error_msg:
                raise APIKeyExpiredError('API Key已过期')
            elif 'Rate limit' in error_msg:
                raise RateLimitError('API调用频率超限')
            else:
                raise APIError(f'Flickr API错误: {error_msg}')
                
    elif source == 'pexels':
        if 'error' in response:
            raise APIError(f'Pexels API错误: {response["error"]}')
```

## 经验总结

### 架构优势
1. **扩展性强**：新增数据源只需实现对应策略和适配器
2. **代码复用**：相同的下载器、分辨率选择器可支持多种源
3. **统一管理**：所有任务使用相同的状态管理和监控机制
4. **容错能力**：针对不同API特点实现专门的错误处理

### 核心模式价值
1. **策略模式**：消除了大量if-else判断，每种数据源独立实现
2. **适配器模式**：统一了不同API的调用接口，便于上层调用
3. **工厂模式**：根据配置动态创建对应的API客户端
4. **模板方法**：流式下载的核心流程可复用于所有数据源

### 适用场景
- **多数据源集成**：需要从多个第三方API获取数据
- **API差异化处理**：不同API的参数格式和响应结构差异很大
- **可扩展系统**：未来可能接入更多数据源的系统
- **统一业务逻辑**：希望为上层提供统一接口的中台系统

### 扩展方向
1. **配置驱动**：通过配置文件定义不同数据源的参数映射
2. **插件化架构**：支持热插拔不同的数据源插件
3. **智能路由**：根据关键词类型自动选择最合适的数据源
4. **数据融合**：多个数据源的结果去重和质量评分
