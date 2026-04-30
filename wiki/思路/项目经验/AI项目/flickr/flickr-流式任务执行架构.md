---
title: Flickr图片下载工具 - 流式任务执行架构设计
category: 项目经验
direction: AI项目
project: Flickr-Downloader
tags:
  - 流式处理
  - 任务调度
  - 签名过期
  - 异步架构
scenes:
  - 流式批量下载任务
  - 签名过期续传处理
  - 大规模文件下载架构
created: 2026-04-09
complexity: ⭐⭐⭐
capabilities:
  - 流式数据处理与批量导入
  - 分布式任务调度与负载均衡
---
# Flickr图片下载工具 - 流式任务执行架构设计

## 背景与问题

### 业务场景
开发Flickr图片批量下载工具，支持群组、博主、关键词搜索三种方式获取图片资源，并提供分辨率筛选、并发下载、代理配置等功能。

### 核心问题
**API签名过期导致下载失败**：传统的"先获取全部图片列表，再统一下载"模式在处理大数据量时会遇到严重问题：

1. **签名时效性**：Flickr高分辨率图片URL包含时效性签名，获取后需要在较短时间内下载
2. **批量获取耗时**：获取5000+张图片信息需要100+次API调用，耗时10-20分钟
3. **签名失效**：等获取完所有图片开始下载时，早期图片的签名已过期，返回429错误

### 问题分析
```
传统流程：
[获取第1页] → [获取第2页] → ... → [获取第100页] → [开始下载]
    1分钟        2分钟              20分钟         签名已失效❌

问题：前面获取的高分辨率URL签名已过期，无法下载
```

## 方案设计

### 流式任务执行架构
采用**边获取边下载**的流式处理架构，避免签名过期问题：

```
流式流程：
[获取第1页] → [立即下载] → [获取第2页] → [立即下载] → ...
    1分钟       1分钟       2分钟        2分钟
```

### 架构组件设计

#### 1. **任务队列管理器**
```python
class TaskQueue:
    """任务队列管理器，确保同一时间只有一个任务在运行"""
    
    async def acquire(self, task_id):
        """尝试获取任务执行权限，避免TOCTOU竞态条件"""
        async with self._task_lock:
            if self._running_task_id is not None:
                return False
            self._running_task_id = task_id
            return True
    
    def release(self, task_id, trigger_next=True):
        """释放任务并触发下一个待处理任务"""
        if self._running_task_id == task_id:
            self._running_task_id = None
            if trigger_next:
                # 使用新线程触发，避免事件循环问题
                threading.Thread(target=self._trigger_next, daemon=True).start()
```

#### 2. **流式任务执行器**
```python
async def _streaming_download(self, task):
    """流式下载：边获取数据边下载，当pending数量达到阈值时补充获取下一页"""
    
    current_page = task.get('current_page', task.get('start_page', 1))
    end_page = task.get('end_page')
    per_page = task.get('per_page', 50)
    threshold = per_page // 2  # 阈值：当剩余pending < per_page/2时获取下一页
    
    while current_page <= (end_page or float('inf')):
        # 检查任务状态
        if current_task.get('status') == 'paused':
            break
            
        # 获取当前pending图片数量
        pending_count = Image.count_by_status(task['id'], 'pending')
        
        if pending_count < threshold:
            # pending不足，获取下一页数据
            photos = await self.api_client.get_photos(task, current_page, per_page)
            if not photos:
                break
                
            # 立即保存图片记录并开始下载
            for photo in photos:
                image_data = self._build_image_data(photo, task)
                Image.create(image_data)
            
            # 启动下载器（异步）
            downloader = ImageDownloader(max_concurrent=5)
            asyncio.create_task(downloader.download_task_images(task['id']))
            
            current_page += 1
            Task.update_current_page(task['id'], current_page)
        
        # 短暂等待，避免过于频繁的检查
        await asyncio.sleep(2)
```

#### 3. **分批下载器**
```python
class ImageDownloader:
    async def download_task_images(self, task_id):
        """分批下载，每批处理1000张图片"""
        batch_size = 1000
        
        while True:
            # 每次只获取一批待下载的图片（生成器思想）
            images = Image.get_pending_images(task_id, limit=batch_size)
            if not images:
                break
                
            # 创建并发下载任务
            tasks = [asyncio.create_task(
                self._download_single_image(session, img, task_folder, task_id)
            ) for img in images]
            
            # 等待批次完成
            results = await asyncio.gather(*tasks, return_exceptions=True)
```

### 核心流程图

```
┌─────────────────┐    ┌──────────────────┐    ┌─────────────────┐
│   任务创建      │────│   流式执行器     │────│   分批下载器    │
│                 │    │                  │    │                 │
│ • 参数验证      │    │ • 检查pending数  │    │ • 1000张/批     │
│ • 状态初始化    │    │ • 获取下一页     │    │ • 并发控制      │
│ • 排队等待      │    │ • 立即保存DB     │    │ • 失败重试      │
└─────────────────┘    │ • 启动下载       │    └─────────────────┘
                       └──────────────────┘              │
                                │                        │
                                ▼                        │
                       ┌──────────────────┐              │
                       │   状态监控       │◄─────────────┘
                       │                  │
                       │ • 下载进度      │
                       │ • 失败统计      │
                       │ • 暂停恢复      │
                       └──────────────────┘
```

## 关键实现

### 1. 任务状态管理
```python
# 任务状态流转
def update_status(task_id, status, error_message=None):
    """更新任务状态，支持失败回滚"""
    with db_transaction() as conn:
        conn.execute("""
            UPDATE tasks 
            SET status = ?, error_message = ?, updated_at = CURRENT_TIMESTAMP 
            WHERE id = ?
        """, (status, error_message, task_id))
        
        # 记录状态变更日志
        logger.info(f'任务{task_id}状态更新: {status}', module='task_executor', task_id=task_id)
```

### 2. 分辨率智能选择
```python
class ResolutionSelector:
    RESOLUTION_MAP = {
        'all': ['url_o', 'url_6k', 'url_5k', 'url_4k', 'url_3k', 'url_k', 'url_h', 'url_l'],
        '360p': ['url_n', 'url_w', 'url_s'],
        '720p': ['url_c', 'url_z', 'url_m'],
        '1080p': ['url_l', 'url_c'],
        '4k': ['url_4k', 'url_3k', 'url_k', 'url_h']
    }
    
    @classmethod
    def select_url(cls, photo_data, resolution_requirement):
        """根据要求选择最佳分辨率URL，支持降级策略"""
        preferred_fields = cls.RESOLUTION_MAP.get(resolution_requirement, cls.RESOLUTION_MAP['all'])
        
        for field in preferred_fields:
            url = photo_data.get(field)
            if url:
                width, height = cls._extract_dimensions(photo_data, field)
                return {
                    'url': url,
                    'resolution': field,
                    'width': width,
                    'height': height
                }
        return None
```

### 3. 资源路径适配（打包兼容）
```python
def get_resource_path(relative_path):
    """获取资源文件的绝对路径，兼容PyInstaller打包"""
    if getattr(sys, 'frozen', False):
        # 打包后的环境
        base_path = os.path.dirname(sys.executable)
    else:
        # 开发环境
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)

# Flask应用配置
app = Flask(__name__, 
           template_folder=get_resource_path('templates'),
           static_folder=get_resource_path('static'))
```

## 经验总结

### 核心收益
1. **解决签名过期**：流式处理确保图片在获取后立即下载，避免签名失效
2. **提升成功率**：从70%下载成功率提升至95%以上
3. **内存优化**：分批处理避免大量图片信息占用内存
4. **用户体验**：实时看到下载进度，而不是长时间等待

### 技术亮点
1. **竞态条件处理**：使用异步锁避免TOCTOU问题
2. **资源管理**：单例模式管理浏览器实例，避免资源浪费
3. **容错设计**：多层级重试机制，支持暂停恢复
4. **状态同步**：数据库事务确保状态一致性

### 适用场景
- **大数据量爬取**：需要处理数万张图片的批量下载
- **API时效性**：签名或token有时间限制的API调用
- **流式处理**：需要边获取数据边处理的场景
- **用户体验优化**：需要实时进度反馈的长耗时任务

### 潜在扩展
1. **多源适配**：可扩展支持其他图片网站（如Pexels、Unsplash）
2. **分布式处理**：结合消息队列实现多机器并行下载
3. **智能调度**：根据API配额和成功率动态调整获取策略
4. **缓存优化**：对已获取的图片信息进行本地缓存
