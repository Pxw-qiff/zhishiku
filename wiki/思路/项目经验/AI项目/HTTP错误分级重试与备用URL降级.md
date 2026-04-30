---
title: HTTP错误分级重试与备用URL降级
category: 项目经验
direction: AI项目
project: Flickr-Downloader
tags:
  - 错误重试
  - 备用URL
  - 容错机制
  - HTTP状态码
  - 指数退避
scenes:
  - 图片下载429限流应对
  - CDN资源多URL容错下载
  - 网络不稳定环境批量下载
pitfalls:
  - HTTP 429重试过多导致长时间阻塞
  - 所有URL重试策略相同导致资源浪费
  - 超时错误过度重试消耗时间
related:
  - type: 互补方案
    doc: 项目经验/AI项目/多分辨率图片智能选择策略
    note: 本文侧重下载时的重试执行，对方侧重备用URL生成
created: 2026-04-13
complexity: ⭐⭐⭐
capabilities:
  - HTTP错误分级处理
  - 多URL容错下载
---

## 业务背景

Flickr图片下载工具在大规模批量下载时遇到多种网络错误：

1. **HTTP 429 限流**：请求过快触发服务端限制，需要冷却后重试
2. **HTTP 403/404/410**：资源签名过期或被删除，当前URL不可用
3. **连接超时**：网络波动导致请求超时
4. **其他HTTP错误**：服务端临时故障等

**传统方案的问题**：
- 所有错误使用相同重试策略，429重试过多导致任务阻塞数小时
- 超时错误反复重试，浪费大量时间
- 资源不可用时仍在原URL上重试，不尝试备用URL

业务约束条件：
- 单个任务可能包含数万张图片，每张图片失败重试不能阻塞整体进度
- 部分图片有多个可用URL（不同分辨率版本），应充分利用
- 需要平衡重试成功率和整体下载速度

## 业务规则与数据设计

### 错误分级策略

| 错误类型 | 重试策略 | 备用URL策略 | 设计考虑 |
|---------|---------|------------|---------|
| HTTP 429 | 1次，等待1秒 | 重试用尽后尝试 | 避免长时间阻塞，限流通常短暂 |
| HTTP 403/404/410 | 不重试 | 立即尝试 | URL已失效，重试无意义 |
| 连接超时 | 不重试 | 立即尝试 | 可能是CDN节点问题 |
| 连接错误 | 不重试 | 立即尝试 | 网络问题，换URL可能有效 |
| 其他HTTP错误 | 5次，指数退避 | 重试用尽后尝试 | 服务端临时故障可能恢复 |

### 备用URL数据结构

```sql
-- 图片表中的备用URL字段
download_url: TEXT       -- 主要下载URL（最优分辨率）
fallback_urls: TEXT      -- 备用URL列表（JSON数组，按优先级排序）
```

**fallback_urls 示例**：
```json
[
  "https://live.staticflickr.com/1234/img_k.jpg",
  "https://live.staticflickr.com/1234/img_h.jpg",
  "https://live.staticflickr.com/1234/img_l.jpg"
]
```

### 重试配置

```python
# 普通错误：指数退避，5次重试
RETRY_DELAYS = [1, 3, 5, 7, 10]  # 秒
MAX_RETRY = 5

# HTTP 429专用：快速失败，避免阻塞
RETRY_429_DELAYS = [1]  # 只重试1次，等待1秒
MAX_RETRY_429 = 1

# 超时配置
TIMEOUT_TOTAL = 180      # 单张图片总超时3分钟
TIMEOUT_CONNECT = 10     # 连接超时10秒
```

## 完整实现流程

### 整体重试流程

```
构建URL列表：[主URL] + 备用URL列表
↓
遍历每个URL（url_index: 0 → N）
├── 初始化该URL的429重试计数器
├── 循环尝试当前URL（attempt: 0 → MAX_RETRY）
│   ├── 发起HTTP请求
│   ├── 根据响应状态码判断：
│   │   ├── 200 → 下载成功，返回
│   │   ├── 429 → 检查429重试计数，决定重试或跳到下一个URL
│   │   ├── 403/404/410 → 直接跳到下一个URL
│   │   ├── 超时/连接错误 → 直接跳到下一个URL
│   │   └── 其他错误 → 指数退避重试，用尽后跳到下一个URL
│   └── 继续下一次尝试
└── 所有URL都失败 → 标记为failed
```

### HTTP 429处理流程

```
收到HTTP 429响应
↓
检查该URL的429重试计数
├── < MAX_RETRY_429（1次）
│   ├── 等待1秒
│   ├── 计数器+1
│   └── continue（重试当前URL）
└── >= MAX_RETRY_429
    ├── 记录"429重试用尽"
    └── break（跳到下一个URL）
```

### 备用URL切换流程

```
当前URL失败（403/404/410/超时/429用尽）
↓
记录失败原因到日志
↓
break当前URL的重试循环
↓
for循环自动进入下一个URL
↓
重置该URL的重试计数器
↓
开始新URL的尝试
```

## 关键代码实现

### 分级重试核心逻辑

```python
async def _do_download(self, session, image, save_folder, task_id):
    """下载单张图片，实现分级重试和备用URL降级"""
    import json
    
    image_id = image['id']
    download_url = image['download_url']
    
    # 获取备用URL列表
    fallback_urls = []
    if image.get('fallback_urls'):
        try:
            fallback_urls = json.loads(image['fallback_urls'])
        except:
            pass
    
    # 构建所有要尝试的URL列表
    all_urls = [download_url] + fallback_urls
    
    logger.info(f'开始下载图片 ID={image_id}, 可用URL数: {len(all_urls)}', 
                module='downloader', task_id=task_id)
    
    max_retry = Setting.get('max_retry', 3)
    last_error = None
    
    # 【HTTP 429专用配置】只重试1次，等待1秒，避免长时间阻塞
    retry_429_delays = [1]
    max_retry_429 = len(retry_429_delays)
    
    # 遍历所有URL
    for url_index, current_url in enumerate(all_urls):
        url_label = f'URL[{url_index+1}/{len(all_urls)}]'
        retry_429_count = 0  # 每个URL独立计数429重试
        
        # 对当前URL进行重试
        for attempt in range(max_retry):
            try:
                logger.info(f'[图片{image_id}] {url_label} 尝试 {attempt+1}/{max_retry}', 
                           module='downloader', task_id=task_id)
                
                async with session.get(current_url, proxy=self.proxy) as response:
                    if response.status == 200:
                        # 下载成功
                        content = await response.read()
                        # 保存文件...
                        return True
                    
                    elif response.status in [403, 404, 410]:
                        # 【资源不可用】不重试，直接尝试备用URL
                        logger.warning(
                            f'[图片{image_id}] {url_label} HTTP {response.status}，尝试备用URL', 
                            module='downloader', task_id=task_id)
                        last_error = f'HTTP {response.status}'
                        break  # 跳出当前URL的重试循环，尝试下一个URL
                    
                    elif response.status == 429:
                        # 【HTTP 429专用处理】
                        if retry_429_count < max_retry_429:
                            delay = retry_429_delays[retry_429_count]
                            retry_429_count += 1
                            logger.warning(
                                f'[图片{image_id}] {url_label} HTTP 429限流，'
                                f'{delay}秒后第{retry_429_count}/{max_retry_429}次重试', 
                                module='downloader', task_id=task_id)
                            await asyncio.sleep(delay)
                            continue  # 继续当前URL的重试
                        else:
                            # 429重试用尽，尝试备用URL
                            last_error = 'HTTP 429 限流，重试次数用尽'
                            logger.warning(
                                f'[图片{image_id}] {url_label} HTTP 429重试{max_retry_429}次后仍失败，'
                                f'尝试备用URL', 
                                module='downloader', task_id=task_id)
                            break
                    
                    else:
                        # 【其他HTTP错误】指数退避重试
                        last_error = f'HTTP {response.status}'
                        raise Exception(last_error)
            
            except asyncio.TimeoutError:
                # 【超时错误】直接尝试备用URL，不在当前URL重试
                logger.warning(
                    f'[图片{image_id}] {url_label} 超时，尝试备用URL', 
                    module='downloader', task_id=task_id)
                last_error = '连接超时'
                break
            
            except aiohttp.ClientError as e:
                # 【连接错误】直接尝试备用URL
                last_error = str(e)
                logger.warning(
                    f'[图片{image_id}] {url_label} 连接错误: {last_error}，尝试备用URL', 
                    module='downloader', task_id=task_id)
                break
            
            except Exception as e:
                # 【其他错误】指数退避重试
                last_error = str(e)
                if attempt < max_retry - 1:
                    delay = retry_delays[attempt]
                    logger.warning(
                        f'[图片{image_id}] {url_label} 错误: {last_error}，'
                        f'{delay}秒后重试', 
                        module='downloader', task_id=task_id)
                    await asyncio.sleep(delay)
                else:
                    break
    
    # 所有URL都失败
    Image.update_status(image_id, 'failed', error_message=last_error or '所有URL下载失败')
    logger.error(f'✗ [图片{image_id}] 所有URL下载失败: {last_error}', 
                module='downloader', task_id=task_id)
    return False
```

### 429错误专用处理

```python
# 设计考虑：
# 1. 429是服务端主动限流，短暂等待后通常可恢复
# 2. 但如果持续429，说明该URL的CDN节点负载高
# 3. 此时换备用URL（可能指向不同CDN节点）比等待更有效
# 4. 用户要求只重试1次，避免任务长时间阻塞

elif response.status == 429:
    if retry_429_count < max_retry_429:
        delay = retry_429_delays[retry_429_count]
        retry_429_count += 1
        await asyncio.sleep(delay)
        continue  # 重试当前URL
    else:
        break  # 尝试备用URL
```

### 超时和连接错误处理

```python
# 设计考虑：
# 1. 超时通常意味着当前CDN节点响应慢或网络路径问题
# 2. 在当前URL上重试意义不大，换URL更可能成功
# 3. 备用URL可能路由到不同的CDN节点

except asyncio.TimeoutError:
    logger.warning(f'超时，尝试备用URL')
    last_error = '连接超时'
    break  # 不重试，直接尝试下一个URL

except aiohttp.ClientError as e:
    logger.warning(f'连接错误: {e}，尝试备用URL')
    last_error = str(e)
    break  # 不重试，直接尝试下一个URL
```

### 指数退避重试

```python
# 普通错误使用指数退避重试
RETRY_DELAYS = [1, 3, 5, 7, 10]

except Exception as e:
    last_error = str(e)
    if attempt < max_retry - 1:
        delay = RETRY_DELAYS[attempt]
        logger.warning(f'错误: {last_error}，{delay}秒后重试')
        await asyncio.sleep(delay)
    else:
        # 重试用尽，尝试备用URL
        break
```

## 遇到的问题与解决过程

### 问题1：HTTP 429重试过多导致长时间阻塞

**发现场景**：用户反馈某个任务下载了2小时才处理100张图片，查看日志发现大量429重试。

**根因分析**：
- 原方案对429使用与普通错误相同的5次重试
- 每次重试等待时间递增（1-3-5-7-10秒）
- 单张图片429重试5次需要26秒
- 如果CDN持续限流，任务会严重阻塞

**解决方案**：429专用重试策略
```python
# 修改前：与普通错误相同
max_retry = 5
retry_delays = [1, 3, 5, 7, 10]  # 总等待26秒

# 修改后：快速失败，尝试备用URL
retry_429_delays = [1]  # 只重试1次
max_retry_429 = 1       # 总等待1秒，然后尝试备用URL
```

**效果**：单张图片429处理时间从26秒降到1秒，备用URL通常可以正常下载。

### 问题2：所有URL重试策略相同导致资源浪费

**发现场景**：某些图片的主URL返回403（签名过期），但系统仍然在该URL上重试5次。

**根因分析**：
- 403/404/410是确定性错误，URL已不可用
- 重试该URL不会成功，纯粹浪费时间
- 而备用URL可能仍有效

**解决方案**：对确定性错误立即切换URL
```python
elif response.status in [403, 404, 410]:
    # 不重试，直接尝试备用URL
    logger.warning(f'HTTP {response.status}，尝试备用URL')
    break  # 跳出当前URL的重试循环
```

### 问题3：超时错误过度重试消耗时间

**发现场景**：网络不稳定时，某张图片超时重试5次，耗时超过15分钟（3分钟×5次）。

**根因分析**：
- 单张图片超时设置为3分钟
- 5次重试意味着最长等待15分钟
- 超时通常是网络路径问题，换URL可能走不同路径

**解决方案**：超时错误不重试，直接尝试备用URL
```python
except asyncio.TimeoutError:
    # 直接尝试备用URL，不在当前URL重试
    logger.warning(f'超时，尝试备用URL')
    break
```

**效果**：超时场景处理时间从15分钟降到3分钟×URL数量，且备用URL往往能成功。

### 问题4：429重试计数器跨URL累积

**发现场景**：第一个URL触发429重试1次后，切换到第二个URL，第二个URL没有429但也被跳过。

**根因分析**：
- 429重试计数器是全局变量
- 切换URL后计数器没有重置
- 导致第二个URL"继承"了第一个URL的重试次数

**解决方案**：每个URL独立计数
```python
for url_index, current_url in enumerate(all_urls):
    retry_429_count = 0  # 【关键】每个URL独立初始化429计数器
    
    for attempt in range(max_retry):
        # ...
        if response.status == 429:
            if retry_429_count < max_retry_429:
                retry_429_count += 1  # 只影响当前URL
                continue
```

## 可复用经验

### 1. HTTP错误分级处理模式

根据错误的"可恢复性"设计不同策略：
- **确定性错误**（403/404/410）：立即放弃，尝试备选方案
- **临时性错误**（429）：短暂重试，快速失败后尝试备选
- **网络问题**（超时/连接错误）：换路径比重试更有效
- **未知错误**：保守重试，给服务端恢复时间

### 2. 备用资源降级策略

当有多个可用资源时：
- 按优先级排序，最优资源优先尝试
- 主资源失败后立即尝试备用，不过度重试
- 每个资源独立计数，互不影响
- 记录最终使用的资源，便于问题追溯

### 3. 快速失败原则

在批量任务中，单项失败不应阻塞整体：
- 限制单项的最大处理时间
- 对持续失败的资源快速放弃
- 通过备选方案提高整体成功率
- 宁可个别失败，不要全局阻塞

### 4. 错误日志分层

不同级别错误使用不同日志级别：
- `warning`：可恢复的错误，如429重试、切换备用URL
- `error`：最终失败，所有尝试都不成功
- `info`：正常处理，如开始下载、下载成功
- `debug`：详细过程，如每次请求的具体参数

## 适用场景

1. **CDN资源下载**：多节点/多线路资源的容错下载
2. **API批量调用**：对限流敏感的API批量请求
3. **文件分片下载**：多源分片的容错重组
4. **爬虫数据采集**：多镜像站点的备用采集
5. **微服务调用**：多实例服务的故障转移
