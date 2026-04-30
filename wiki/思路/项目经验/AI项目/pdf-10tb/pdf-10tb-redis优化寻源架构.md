---
title: PDF-10TB Redis优化寻源与HTTP会话池
category: 项目经验
direction: AI项目
project: PDF-10TB
tags:
  - Redis
  - HTTP会话池
  - 无数据库查询
  - 批量处理
  - BeautifulSoup
scenes:
  - 高频任务领取避免数据库压力
  - HTTP连接复用提升性能
  - Academia.edu PDF链接提取
pitfalls:
  - Redis bytes/str编码混乱
  - 会话池未归还导致泄漏
  - Academia.edu JSON解析失败
related:
  - type: 同源模式
    doc: 项目经验/AI项目/youtube-Redis多维缓存高速去重
    note: 都是Redis优化查询，本文侧重任务领取，对方侧重去重缓存
capabilities:
  - Redis无数据库查询任务领取
  - HTTP会话池连接复用
  - Academia.edu PDF提取
  - 批量结果缓冲写入
created: 2025-06-13
complexity: ⭐⭐⭐
---

# PDF-10TB Redis优化寻源与HTTP会话池

## 业务背景

### 问题场景
- 寻源模块需要高频领取任务（每秒数十次）
- 每次领取都查MySQL会造成数据库压力
- HTTP请求频繁创建/销毁连接浪费资源
- Academia.edu等平台的PDF链接隐藏在JS渲染的JSON中

### 设计目标
- **零数据库查询**：任务领取和状态更新全部走Redis
- **连接复用**：HTTP会话池避免重复建连
- **批量处理**：结果缓冲后批量写入

## 核心实现

### 1. Redis任务队列架构

```
┌─────────────────────────────────────────────────┐
│                Redis 数据结构                    │
├─────────────────────────────────────────────────┤
│ pdf:source:queue     │ List  │ 待处理任务队列   │
│ pdf:task:detail:{cid}│ Hash  │ 任务详情         │
│ pdf:task:status:{id} │ Hash  │ 处理结果状态     │
│ pdf:source:stats     │ Hash  │ 统计计数器       │
└─────────────────────────────────────────────────┘
```

### 2. 无数据库查询的任务领取

```python
def _claim_tasks_from_redis(self, batch_size: int) -> List[Dict]:
    """从Redis队列领取任务 - 无数据库查询"""
    claimed_tasks = []
    
    for _ in range(batch_size):
        # 原子操作：从队列右侧弹出任务ID
        data_cid = redis_client.rpop("pdf:source:queue")
        if not data_cid:
            break  # 队列为空，立即跳出（避免空转）
        
        # 处理bytes/str编码问题
        data_cid = data_cid.decode('utf-8') if isinstance(data_cid, bytes) else data_cid
        
        # 获取任务详情（从Redis Hash）
        task_detail_key = f"pdf:task:detail:{data_cid}"
        task_info = redis_client.hgetall(task_detail_key)
        
        if not task_info:
            logger.warning(f"Redis中找不到任务详情: {data_cid}")
            self.atomic_stats['redis_miss_count'] += 1
            continue
        
        # 安全解码函数
        def safe_decode(value, default=''):
            if isinstance(value, bytes):
                return value.decode('utf-8')
            return value if value else default
        
        source_url = safe_decode(task_info.get('file_url') or task_info.get(b'file_url', ''))
        
        # URL有效性检查
        if not source_url or source_url.strip() == '':
            logger.warning(f"任务 {data_cid} 的source_url为空，跳过")
            continue
        
        task_data = {
            'data_cid': data_cid,
            'source_url': source_url,
            'file_host': safe_decode(task_info.get('file_host') or task_info.get(b'file_host', '')),
            'task_id': f"task_{data_cid}_{int(time.time())}"
        }
        claimed_tasks.append(task_data)
        
        # 标记任务为处理中状态（直接写Redis）
        redis_client.hset(task_detail_key, {
            'status': 'processing',
            'claimed_at': time.time()
        })
        
        self.atomic_stats['redis_hit_count'] += 1
    
    return claimed_tasks
```

**关键点**：
- `rpop` 是原子操作，天然防止重复领取
- bytes/str 编码必须显式处理（Redis返回可能是bytes）
- 空URL检查避免后续处理报错

### 3. HTTP会话池连接复用

```python
class RedisSourceManager:
    def __init__(self):
        # 预创建会话池
        self.session_pool = queue.Queue(maxsize=settings.threading.source_max_workers)
        
        for _ in range(settings.threading.source_max_workers):
            session = requests.Session()
            session.headers.update({
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
                'Accept-Encoding': 'gzip, deflate, br',
                'Connection': 'keep-alive'  # 保持连接
            })
            self.session_pool.put(session)
        
        logger.info(f"HTTP会话池初始化完成，连接数: {settings.threading.source_max_workers}")
```

**使用模式**：
```python
def _optimized_fetch_and_parse(self, url: str, cookies: Dict):
    # 从池中借用会话
    session = self.session_pool.get()
    try:
        response = session.get(
            url,
            cookies=cookies,
            timeout=settings.network.timeout,
            allow_redirects=True
        )
        
        content_type = response.headers.get('Content-Type', '')
        
        # 如果直接是PDF，跳过HTML解析
        if 'application/pdf' in content_type:
            return None, response, time.time() - start_time
        
        # HTML解析
        soup = BeautifulSoup(response.content, 'html.parser')
        return soup, response, time.time() - start_time
        
    finally:
        # 必须归还会话（无论成功失败）
        self.session_pool.put(session)
```

**关键点**：
- `Connection: keep-alive` 保持TCP连接
- `finally` 块确保会话归还，避免泄漏
- 会话池大小 = 线程池大小，避免等待

### 4. Academia.edu PDF链接提取

Academia.edu的下载链接不在HTML标签中，而是隐藏在React组件的JSON数据里：

```python
def _extract_academia_download_url(self, soup) -> Tuple[Optional[str], float]:
    """从Academia.edu页面提取PDF下载链接"""
    start_time = time.time()
    
    # 查找React组件脚本
    scripts = soup.find_all('script', class_='js-react-on-rails-component')
    
    for script in scripts:
        component_name = script.get('data-component-name')
        if component_name != 'TopCardDs':
            continue
        
        try:
            json_text = script.string
            if not json_text:
                continue
            
            data = json.loads(json_text)
            
            # 方案1: 从 work.downloadableAttachments 提取 downloadUrl
            if 'work' in data and 'downloadableAttachments' in data['work']:
                attachments = data['work']['downloadableAttachments']
                if attachments and len(attachments) > 0:
                    download_url = attachments[0].get('downloadUrl')
                    if download_url:
                        return download_url, time.time() - start_time
            
            # 方案2: 从 links 数组提取（备用方案）
            if 'links' in data and data['links']:
                link = data['links'][0]
                download_url = link.get('url')
                if download_url:
                    return download_url, time.time() - start_time
                    
        except json.JSONDecodeError as e:
            logger.debug(f"JSON解析错误: {e}")
            continue
        except (KeyError, IndexError, TypeError) as e:
            logger.debug(f"数据结构错误: {e}")
            continue
    
    return None, time.time() - start_time
```

**关键点**：
- Academia.edu使用React服务端渲染，数据在`<script class="js-react-on-rails-component">`中
- 通过`data-component-name="TopCardDs"`定位正确的组件
- 两种提取路径兜底，提高成功率

### 5. 通用PDF链接提取

对于非Academia的网站，使用通用方法：

```python
def _extract_generic_pdf_links(self, soup, base_url: str) -> List[Dict]:
    """从任何网页中提取PDF下载链接"""
    pdf_links = []
    
    for link in soup.find_all('a', href=True):
        href = link.get('href', '')
        
        # 检查是否包含.pdf
        if '.pdf' not in href.lower():
            continue
        
        # 构建完整URL
        if href.startswith('http'):
            full_url = href
        elif href.startswith('//'):
            full_url = 'https:' + href
        elif href.startswith('/'):
            full_url = urljoin(base_url, href)
        else:
            full_url = urljoin(base_url, href)
        
        pdf_links.append({
            'url': full_url,
            'text': link.get_text(strip=True),
            'raw_href': href
        })
    
    return pdf_links
```

### 6. 结果直接写回Redis

```python
def _update_task_result_to_redis(self, task_id: str, data_cid: str, result: Dict):
    """更新任务结果到Redis - 避免数据库写入"""
    
    # 安全处理None值
    def safe_value(value, default=''):
        return value if value is not None else default
    
    task_status_key = f"pdf:task:status:{task_id}"
    redis_client.hset(task_status_key, {
        'task_id': task_id,
        'data_cid': data_cid,
        'source_status': 2 if result['success'] else 3,
        'source_message': safe_value(result.get('error_message'), '寻源成功' if result['success'] else '寻源失败'),
        'real_source_url': safe_value(result.get('real_source_url')),
        'real_download_url': safe_value(result.get('real_download_url')),
        'updated_at': time.time(),
        'processing_time': result.get('processing_time', 0)
    })
    
    # 设置过期时间（7天）
    redis_client.expire(task_status_key, 7 * 24 * 3600)
    
    # 更新任务详情状态
    task_detail_key = f"pdf:task:detail:{data_cid}"
    redis_client.hset(task_detail_key, {
        'status': 'completed' if result['success'] else 'failed',
        'completed_at': time.time()
    })
```

### 7. 统计信息更新

```python
def _update_stats_to_redis(self, results: Dict):
    """更新统计信息到Redis"""
    stats_key = "pdf:source:stats"
    
    # 使用HINCRBY原子递增
    redis_client.hincrby(stats_key, 'total_processed', len(results['processed_tasks']))
    redis_client.hincrby(stats_key, 'success_count', results['success_count'])
    redis_client.hincrby(stats_key, 'failed_count', results['failed_count'])
    
    # 更新最后处理时间
    redis_client.hset(stats_key, {'last_updated': time.time()})
    
    # 设置过期时间（1天）
    redis_client.expire(stats_key, 24 * 3600)
```

## 遇到的问题与解决

### 1. Redis bytes/str编码混乱

**现象**：`hgetall`返回的key有时是`b'file_url'`，有时是`'file_url'`

**原因**：Redis配置`decode_responses`不一致，或者存入时编码不统一

**解决**：统一使用安全解码函数
```python
def safe_decode(value, default=''):
    if isinstance(value, bytes):
        return value.decode('utf-8')
    return value if value else default

# 同时检查bytes和str格式的key
source_url = safe_decode(task_info.get('file_url') or task_info.get(b'file_url', ''))
```

### 2. HTTP会话泄漏

**现象**：运行数小时后报"Too many open files"

**原因**：异常时未归还会话到池中

**解决**：使用`try-finally`确保归还
```python
session = self.session_pool.get()
try:
    # 业务逻辑（可能抛异常）
    response = session.get(url)
finally:
    self.session_pool.put(session)  # 必须执行
```

### 3. Academia.edu JSON解析失败

**现象**：部分页面提取不到下载链接

**原因**：
- 页面结构不同版本差异
- 用户未登录时没有下载权限
- JSON数据结构嵌套层级变化

**解决**：
- 多路径提取（downloadableAttachments + links）
- 异常捕获后继续尝试其他路径
- 记录详细日志便于排查

### 4. 空队列CPU空转

**现象**：队列为空时循环不断执行`rpop`

**解决**：
```python
data_cid = redis_client.rpop(queue_key)
if not data_cid:
    break  # 立即跳出循环
```

## 性能对比

| 指标 | 优化前（查MySQL） | 优化后（查Redis） |
|------|------------------|------------------|
| 任务领取耗时 | 50-100ms | 1-5ms |
| 数据库连接数 | 峰值30+ | 0 |
| 吞吐量 | 10任务/秒 | 100+任务/秒 |
| HTTP连接建立 | 每次新建 | 复用会话池 |

## 适用场景

1. **高频任务分发**：每秒数十次以上的任务领取场景
2. **减少数据库压力**：将读多写少的数据迁移到Redis
3. **网络密集型爬虫**：需要频繁HTTP请求的场景
4. **学术平台采集**：Academia.edu、ResearchGate等

