---
tags:
- 异步编程
- HTTP下载
- 重试策略
- aiohttp
- 错误处理
project: Flickr图片下载器
complexity: ⭐⭐
title: 异步HTTP下载重试策略
created: '2026-04-09'
category: 编程
---
## 业务背景

批量图片下载任务中，网络请求失败是常见问题，需要完善的重试机制来保证下载成功率：

- **网络不稳定**：临时网络抖动导致连接超时或中断
- **服务端限流**：目标服务器返回429 Too Many Requests
- **资源不可用**：图片链接失效或临时无法访问（4xx/5xx错误）
- **代理问题**：代理服务器不稳定或切换过程中的连接失败

业务约束条件：
- 高并发下载（20-50个并发）
- 不同错误类型需要不同的重试策略
- 避免无效重试浪费资源和时间
- 支持备用URL的降级重试机制

## 业务规则与数据设计

### 重试策略分类

**按错误类型分层重试**：
```python
RETRY_STRATEGIES = {
    'network_error': {
        'max_retries': 3,
        'base_delay': 1.0,
        'backoff_factor': 2.0,
        'jitter': True
    },
    'rate_limit': {
        'max_retries': 5, 
        'base_delay': 30.0,
        'backoff_factor': 1.5,
        'jitter': True
    },
    'server_error': {
        'max_retries': 2,
        'base_delay': 5.0,
        'backoff_factor': 2.0,
        'jitter': False
    }
}
```

### 错误分类规则

**网络错误**：
- `aiohttp.ClientTimeout`：请求超时
- `aiohttp.ClientConnectorError`：连接失败
- `aiohttp.ServerDisconnectedError`：服务器断开连接

**服务限流**：
- HTTP 429：请求频率过高
- HTTP 503：服务不可用（临时）

**服务器错误**：
- HTTP 5xx：服务器内部错误
- HTTP 4xx（除429外）：客户端错误，通常不重试

### 备用URL机制

**URL优先级设计**：
```python
# 图片表中的URL字段设计
download_url: TEXT          # 主要下载URL
fallback_urls: TEXT         # 备用URL列表（JSON格式）

# 备用URL结构
fallback_urls = [
    "https://backup1.example.com/image.jpg",
    "https://backup2.example.com/image.jpg", 
    "https://cdn.example.com/image.jpg"
]
```

## 完整实现流程

### 1. 错误检测与分类

```
HTTP请求执行
↓
捕获异常/检查状态码
↓
错误类型判断
├── 网络错误 → 网络重试策略
├── 限流错误 → 限流重试策略
├── 服务错误 → 服务重试策略
└── 客户端错误 → 直接失败或尝试备用URL
```

### 2. 重试延迟计算

```
获取重试策略配置
↓
计算基础延迟时间
↓
应用指数退避算法
↓
添加随机抖动（可选）
↓
执行延迟等待
```

### 3. 备用URL降级流程

```
主URL重试失败
↓
检查是否有备用URL
├── 有 → 切换到下一个备用URL
└── 无 → 标记为最终失败
↓
重置重试计数器
↓
使用备用URL重新开始下载
```

## 关键代码实现

### 异步下载重试核心逻辑

```python
import asyncio
import aiohttp
import time
import random
from typing import List, Optional, Dict, Any

class AsyncDownloadRetryHandler:
    def __init__(self, max_concurrent=20, timeout=30):
        self.max_concurrent = max_concurrent
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.retry_strategies = {
            'network_error': {'max_retries': 3, 'base_delay': 1.0, 'backoff_factor': 2.0},
            'rate_limit': {'max_retries': 5, 'base_delay': 30.0, 'backoff_factor': 1.5},
            'server_error': {'max_retries': 2, 'base_delay': 5.0, 'backoff_factor': 2.0}
        }
    
    async def download_with_retry(self, session: aiohttp.ClientSession, 
                                image_info: Dict, save_path: str, task_id: int) -> bool:
        """带重试机制的图片下载"""
        image_id = image_info['image_id']
        primary_url = image_info['download_url']
        fallback_urls = self._parse_fallback_urls(image_info.get('fallback_urls'))
        
        all_urls = [primary_url] + fallback_urls
        
        for url_index, url in enumerate(all_urls):
            logger.debug(f'尝试下载URL {url_index + 1}/{len(all_urls)}: {image_id}')
            
            success = await self._download_single_url_with_retry(
                session, url, save_path, image_id, task_id
            )
            
            if success:
                logger.info(f'下载成功: {image_id} (URL {url_index + 1})')
                return True
            else:
                logger.warning(f'URL下载失败: {image_id} (URL {url_index + 1})')
        
        # 所有URL都失败
        logger.error(f'所有URL下载失败: {image_id}')
        return False
    
    async def _download_single_url_with_retry(self, session: aiohttp.ClientSession, 
                                            url: str, save_path: str, 
                                            image_id: str, task_id: int) -> bool:
        """单个URL的重试下载"""
        retry_count = 0
        
        while True:
            try:
                # 检查任务是否被取消
                if self._is_task_cancelled(task_id):
                    return False
                
                # 执行下载
                success = await self._perform_download(session, url, save_path)
                
                if success:
                    # 下载成功，更新数据库状态
                    Image.update_status_optimistic(image_id, 'pending', 'downloaded')
                    return True
                else:
                    # 下载失败但无异常（如文件写入问题）
                    return False
                    
            except Exception as e:
                # 异常处理和重试判断
                error_type = self._classify_error(e)
                retry_strategy = self.retry_strategies.get(error_type)
                
                if not retry_strategy or retry_count >= retry_strategy['max_retries']:
                    logger.error(f'下载最终失败: {image_id}, 错误: {e}')
                    return False
                
                retry_count += 1
                delay = self._calculate_retry_delay(retry_strategy, retry_count)
                
                logger.warning(f'下载失败，{delay}秒后重试 ({retry_count}/{retry_strategy["max_retries"]}): {image_id}, 错误: {e}')
                await asyncio.sleep(delay)
    
    def _classify_error(self, error: Exception) -> str:
        """错误分类"""
        if isinstance(error, (aiohttp.ClientTimeout, 
                            aiohttp.ClientConnectorError, 
                            aiohttp.ServerDisconnectedError,
                            asyncio.TimeoutError)):
            return 'network_error'
        
        if isinstance(error, aiohttp.ClientResponseError):
            if error.status == 429:  # Too Many Requests
                return 'rate_limit'
            elif 500 <= error.status < 600:  # Server errors
                return 'server_error'
            else:  # Client errors (4xx except 429)
                return 'client_error'
        
        # 其他未知错误按网络错误处理
        return 'network_error'
    
    def _calculate_retry_delay(self, strategy: Dict, attempt: int) -> float:
        """计算重试延迟时间"""
        base_delay = strategy['base_delay']
        backoff_factor = strategy['backoff_factor']
        
        # 指数退避
        delay = base_delay * (backoff_factor ** (attempt - 1))
        
        # 添加随机抖动（避免雷群效应）
        if strategy.get('jitter', True):
            jitter = delay * 0.1 * random.random()
            delay = delay + jitter
        
        # 限制最大延迟时间
        max_delay = strategy.get('max_delay', 300)  # 默认最大5分钟
        return min(delay, max_delay)
    
    async def _perform_download(self, session: aiohttp.ClientSession, 
                              url: str, save_path: str) -> bool:
        """执行实际的下载操作"""
        try:
            async with session.get(url, timeout=self.timeout) as response:
                # 检查HTTP状态码
                if response.status != 200:
                    raise aiohttp.ClientResponseError(
                        request_info=response.request_info,
                        history=response.history,
                        status=response.status,
                        message=f'HTTP {response.status}'
                    )
                
                # 检查内容类型（可选）
                content_type = response.headers.get('content-type', '').lower()
                if not any(img_type in content_type for img_type in ['image/', 'application/octet-stream']):
                    logger.warning(f'疑似非图片内容: {content_type} - {url}')
                
                # 流式读取并保存文件
                os.makedirs(os.path.dirname(save_path), exist_ok=True)
                
                async with aiofiles.open(save_path, 'wb') as f:
                    async for chunk in response.content.iter_chunked(8192):
                        await f.write(chunk)
                
                # 验证文件大小
                file_size = os.path.getsize(save_path)
                content_length = response.headers.get('content-length')
                
                if content_length and abs(file_size - int(content_length)) > 100:
                    logger.warning(f'文件大小不匹配: 期望{content_length}, 实际{file_size}')
                
                logger.debug(f'文件下载完成: {save_path} ({file_size} bytes)')
                return True
                
        except Exception as e:
            # 清理可能的不完整文件
            if os.path.exists(save_path):
                try:
                    os.remove(save_path)
                except:
                    pass
            raise e
```

### 429错误的特殊处理

```python
async def _handle_rate_limit_error(self, response: aiohttp.ClientResponse, 
                                 retry_count: int, image_id: str) -> float:
    """处理429限流错误的特殊逻辑"""
    
    # 检查Retry-After头
    retry_after = response.headers.get('Retry-After')
    if retry_after:
        try:
            # Retry-After可能是秒数或HTTP日期
            if retry_after.isdigit():
                suggested_delay = int(retry_after)
            else:
                # 解析HTTP日期格式
                from email.utils import parsedate_to_datetime
                retry_time = parsedate_to_datetime(retry_after)
                suggested_delay = (retry_time - datetime.now()).total_seconds()
            
            # 限制最大等待时间
            suggested_delay = min(suggested_delay, 300)  # 最大5分钟
            
            logger.info(f'服务器建议延迟{suggested_delay}秒: {image_id}')
            return suggested_delay
        except:
            pass
    
    # 没有Retry-After头，使用默认策略
    strategy = self.retry_strategies['rate_limit']
    return self._calculate_retry_delay(strategy, retry_count)
```

### 批量下载控制器

```python
class BatchDownloadController:
    def __init__(self, max_concurrent=20):
        self.max_concurrent = max_concurrent
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.retry_handler = AsyncDownloadRetryHandler(max_concurrent)
    
    async def download_batch(self, images: List[Dict], task_folder: str, task_id: int):
        """批量下载图片"""
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=100, limit_per_host=20),
            timeout=aiohttp.ClientTimeout(total=60)
        ) as session:
            
            # 创建下载任务
            download_tasks = []
            for image_info in images:
                task = self._create_download_task(session, image_info, task_folder, task_id)
                download_tasks.append(task)
            
            # 执行并发下载
            results = await asyncio.gather(*download_tasks, return_exceptions=True)
            
            # 统计结果
            success_count = sum(1 for r in results if r is True)
            error_count = sum(1 for r in results if isinstance(r, Exception))
            
            logger.info(f'批次下载完成: 成功{success_count}, 错误{error_count}, 总计{len(results)}')
            
            return success_count
    
    async def _create_download_task(self, session: aiohttp.ClientSession, 
                                  image_info: Dict, task_folder: str, task_id: int):
        """创建单个下载任务"""
        async with self.semaphore:  # 限制并发数
            try:
                image_id = image_info['image_id']
                file_name = f"{image_id}.jpg"
                save_path = os.path.join(task_folder, file_name)
                
                # 检查文件是否已存在
                if os.path.exists(save_path):
                    logger.debug(f'文件已存在，跳过: {save_path}')
                    Image.update_status_optimistic(image_id, 'pending', 'downloaded')
                    return True
                
                # 执行下载
                return await self.retry_handler.download_with_retry(
                    session, image_info, save_path, task_id
                )
                
            except Exception as e:
                logger.error(f'下载任务异常: {image_info.get("image_id")}, 错误: {e}')
                return e
```

### 重试统计和监控

```python
class RetryStatistics:
    def __init__(self):
        self.stats = {
            'total_attempts': 0,
            'success_count': 0,
            'retry_count_by_type': {},
            'avg_retry_delay': 0.0,
            'max_retry_delay': 0.0
        }
    
    def record_attempt(self, error_type: str, retry_count: int, delay: float):
        """记录重试统计"""
        self.stats['total_attempts'] += 1
        
        if error_type not in self.stats['retry_count_by_type']:
            self.stats['retry_count_by_type'][error_type] = []
        
        self.stats['retry_count_by_type'][error_type].append(retry_count)
        self.stats['max_retry_delay'] = max(self.stats['max_retry_delay'], delay)
        
        # 更新平均延迟
        total_delay = self.stats['avg_retry_delay'] * (self.stats['total_attempts'] - 1) + delay
        self.stats['avg_retry_delay'] = total_delay / self.stats['total_attempts']
    
    def get_summary(self) -> Dict:
        """获取统计摘要"""
        summary = self.stats.copy()
        
        # 计算各错误类型的平均重试次数
        for error_type, counts in summary['retry_count_by_type'].items():
            if counts:
                summary[f'avg_retries_{error_type}'] = sum(counts) / len(counts)
        
        return summary
```

## 遇到的问题与解决过程

### 问题1：429错误处理不当导致无效重试

**发现场景**：大量429错误时，程序按固定延迟重试，导致持续触发限流。

**问题分析**：
- 忽略了服务器的Retry-After响应头
- 重试延迟时间设置过短
- 多个并发请求同时重试加剧了限流

**解决方案**：智能429处理
```python
# 解析Retry-After头
retry_after = response.headers.get('Retry-After')
if retry_after:
    suggested_delay = int(retry_after)
    delay = max(suggested_delay, base_delay)

# 添加随机抖动分散重试时间
jitter = delay * 0.2 * random.random()
final_delay = delay + jitter
```

### 问题2：备用URL切换时机不当

**发现场景**：主URL临时网络错误时立即切换备用URL，浪费了备用资源。

**根因分析**：
- 网络抖动是临时性的，应该优先重试主URL
- 备用URL应该作为最后的降级方案
- 不同错误类型需要不同的处理策略

**解决方案**：分层重试策略
```python
if error_type == 'network_error':
    # 网络错误先重试主URL
    if retry_count < max_retries:
        continue_retry = True
else:
    # 4xx错误直接切换备用URL
    continue_retry = False

if not continue_retry and has_fallback_urls:
    switch_to_next_url()
```

### 问题3：高并发下的连接池耗尽

**发现场景**：50并发下载时出现连接池耗尽，新请求无法建立连接。

**问题分析**：
- aiohttp默认连接池大小不足
- 长时间重试占用连接不释放
- 没有合理配置连接复用参数

**解决方案**：连接池优化
```python
connector = aiohttp.TCPConnector(
    limit=100,              # 总连接数限制
    limit_per_host=20,      # 单主机连接数限制
    keepalive_timeout=60,   # 连接保活时间
    enable_cleanup_closed=True  # 自动清理关闭的连接
)

session = aiohttp.ClientSession(
    connector=connector,
    timeout=aiohttp.ClientTimeout(total=60)
)
```

## 可复用经验

### 1. 分层错误处理策略
根据错误性质设计不同的重试策略：
- 瞬时错误（网络抖动）：快速重试
- 限流错误：较长延迟重试，遵循服务器建议
- 永久错误：不重试或快速失败

### 2. 指数退避与随机抖动
避免重试风暴的经典算法：
- 指数退避减少服务器压力
- 随机抖动分散重试时间点
- 设置最大延迟时间防止过长等待

### 3. 多层级降级机制
构建健壮的降级策略：
- 主要资源 → 备用资源 → 最终失败
- 每一层都有独立的重试策略
- 保留降级过程的详细日志

### 4. 资源控制与监控
高并发场景下的资源管理：
- 连接池大小合理配置
- 信号量控制并发数量
- 实时监控重试统计和成功率

## 适用场景

1. **批量文件下载**：图片、视频、文档等大规模文件下载任务
2. **API数据同步**：第三方API数据的批量获取和同步
3. **网络爬虫**：大规模web内容抓取和数据采集
4. **CDN资源获取**：多CDN节点的资源下载和备份
5. **微服务间通信**：服务间的HTTP调用重试和降级机制
