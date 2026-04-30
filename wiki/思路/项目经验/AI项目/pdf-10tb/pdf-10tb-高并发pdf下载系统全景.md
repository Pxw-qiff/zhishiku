---
title: PDF-10TB 高并发PDF下载系统全景
category: 项目经验
direction: AI项目
project: PDF-10TB
tags:
  - 高并发下载
  - 线程池
  - Redis
  - MySQL
  - 华为云OBS
  - 定时调度
scenes:
  - TB级PDF批量下载
  - 学术文献批量采集
  - 多源PDF自动寻源下载上传
pitfalls:
  - Redis队列空消费
  - HTTP会话泄漏
  - OBS分片上传失败
capabilities:
  - 三阶段流水线（寻源→下载→上传）
  - Redis优化无数据库查询寻源
  - HTTP会话池连接复用
  - 断点续传下载
  - OBS分片上传
  - 乐观锁任务领取
  - 指数退避重试
created: 2025-06-13
complexity: ⭐⭐⭐⭐
---

# PDF-10TB 高并发PDF下载系统全景

## 业务背景

### 业务需求
- **目标**：从多个学术平台（Academia.edu等）批量下载PDF文献，上传至华为云OBS存储
- **规模**：TB级数据量，需要高并发处理能力
- **约束**：
  - 原始URL可能是网页而非直链，需要寻源提取真实下载地址
  - 部分平台需要Cookies认证
  - 网络不稳定，需要断点续传和重试机制
  - 下载完成后需上传OBS并清理本地文件

### 核心挑战
1. **寻源复杂**：Academia.edu等平台的PDF隐藏在JS渲染的页面中，需要解析JSON数据提取
2. **高并发压力**：30线程并发下载，需要连接池和队列管理
3. **数据一致性**：MySQL + Redis双写同步，状态更新原子性
4. **资源管理**：内存控制、文件清理、连接释放

## 系统架构

### 三阶段流水线

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│   寻源模块   │ → │   下载模块   │ → │   上传模块   │
│ source_mgr  │    │ download_mgr│    │ upload_mgr  │
└─────────────┘    └─────────────┘    └─────────────┘
      ↓                  ↓                  ↓
┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│ 10线程池    │    │ 30线程池    │    │ 15线程池    │
│ HTTP会话池  │    │ 断点续传    │    │ OBS分片上传 │
└─────────────┘    └─────────────┘    └─────────────┘
```

### 任务状态流转

```
状态码定义：0-初始, 1-处理中, 2-成功, 3-失败

source_status: 0 → 1 → 2 → (触发下载)
download_status:      0 → 1 → 2 → (触发上传)
upload_status:             0 → 1 → 2 → (完成)
```

### 数据流架构

```
Redis任务队列 (pdf:source:queue)
       ↓ rpop
┌──────────────────────────────┐
│    CronScheduler 定时调度    │
│  (cron表达式 / interval模式) │
└──────────────────────────────┘
       ↓
┌──────────────────────────────┐
│   RedisSourceManager 寻源    │
│  - 从Redis队列领取任务        │
│  - HTTP解析提取下载链接       │
│  - 结果直接写回Redis          │
└──────────────────────────────┘
       ↓
┌──────────────────────────────┐
│    DownloadManager 下载      │
│  - 断点续传 (Range请求)       │
│  - MD5完整性校验              │
│  - 进度回调实时推送           │
└──────────────────────────────┘
       ↓
┌──────────────────────────────┐
│    UploadManager 上传        │
│  - 小文件简单上传             │
│  - 大文件分片上传 (5MB/片)    │
│  - 上传验证 + 本地清理        │
└──────────────────────────────┘
```

## 核心配置参数

```python
# 线程池配置
source_max_workers = 10      # 寻源并发数
download_max_workers = 30    # 下载并发数
upload_max_workers = 15      # 上传并发数
task_queue_size = 50         # 任务队列容量

# 网络配置
timeout = 30                 # 请求超时(秒)
retry_delays = [1, 3, 5]     # 指数退避重试间隔

# OBS配置
multipart_threshold = 5MB    # 分片上传阈值
chunk_size = 5MB             # 分片大小

# 数据库连接池
mysql_pool_size = 10
mysql_max_overflow = 20
redis_max_connections = 20
```

## 核心模块实现

### 1. 定时调度器 (CronScheduler)

**关键设计**：
- 支持两种调度模式：cron表达式 / 固定间隔
- 模块独立开关，支持单独启停
- 进度回调机制，实时上报处理状态

```python
# 调度配置示例
scheduler_config = {
    "source_enabled": True,
    "source_interval": 60,        # 每60秒执行一次
    "source_batch_size": 10,      # 每批处理10个任务
    
    "download_enabled": True,
    "download_cron": "*/5 * * * *",  # 每5分钟
    "download_batch_size": 20
}
```

### 2. Redis优化寻源 (RedisSourceManager)

**核心优化**：所有查询从Redis进行，避免数据库查询

```python
# 任务领取流程（无数据库查询）
def _claim_tasks_from_redis(self, batch_size):
    claimed_tasks = []
    for _ in range(batch_size):
        # 原子操作：从队列右侧弹出任务
        data_cid = redis_client.rpop("pdf:source:queue")
        if not data_cid:
            break
        
        # 获取任务详情（从Redis Hash）
        task_info = redis_client.hgetall(f"pdf:task:detail:{data_cid}")
        
        # 标记为处理中
        redis_client.hset(f"pdf:task:detail:{data_cid}", {
            'status': 'processing',
            'claimed_at': time.time()
        })
        
        claimed_tasks.append(task_info)
    return claimed_tasks
```

**HTTP会话池复用**：
```python
# 预创建会话池，避免每次请求新建连接
self.session_pool = queue.Queue(maxsize=10)
for _ in range(10):
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0...',
        'Accept': 'text/html,application/xhtml+xml...'
    })
    self.session_pool.put(session)

# 使用时借用，用完归还
session = self.session_pool.get()
try:
    response = session.get(url, cookies=cookies, timeout=30)
finally:
    self.session_pool.put(session)
```

### 3. Academia.edu PDF链接提取

**关键坑点**：Academia.edu的下载链接隐藏在React组件的JSON中

```python
def _extract_academia_download_url(self, soup):
    # 查找React组件脚本
    scripts = soup.find_all('script', class_='js-react-on-rails-component')
    
    for script in scripts:
        if script.get('data-component-name') == 'TopCardDs':
            data = json.loads(script.string)
            
            # 方案1: downloadableAttachments
            if 'work' in data and 'downloadableAttachments' in data['work']:
                attachments = data['work']['downloadableAttachments']
                if attachments:
                    return attachments[0].get('downloadUrl')
            
            # 方案2: links数组（备用）
            if 'links' in data and data['links']:
                return data['links'][0].get('url')
    
    return None
```

### 4. 断点续传下载

```python
def _download_with_resume(self, url, local_path, progress_callback):
    # 检查已下载大小
    downloaded_size = 0
    if os.path.exists(local_path):
        downloaded_size = os.path.getsize(local_path)
    
    # 设置Range头实现断点续传
    headers = {}
    if downloaded_size > 0:
        headers['Range'] = f'bytes={downloaded_size}-'
    
    response = session.get(url, headers=headers, stream=True)
    
    # 206 = 部分内容，支持断点续传
    if response.status_code == 206:
        mode = 'ab'  # 追加写入
    else:
        mode = 'wb'  # 全新写入
        downloaded_size = 0
    
    # 流式写入 + 进度回调
    with open(local_path, mode) as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)
            downloaded_size += len(chunk)
            progress_callback(downloaded_size, total_size)
```

### 5. 乐观锁任务领取

```python
def try_claim_task(session, model_class, status_field, target_status, processing_status):
    """
    乐观锁领取任务 - 单SQL原子操作
    """
    # 查询可用任务
    available = session.query(model_class).filter(
        getattr(model_class, status_field) == target_status
    ).limit(1).all()
    
    for task in available:
        # 原子更新：只有状态仍为target_status时才更新成功
        result = session.query(model_class).filter(
            model_class.id == task.id,
            getattr(model_class, status_field) == target_status  # 乐观锁条件
        ).update({status_field: processing_status})
        
        if result > 0:
            return task  # 领取成功
        # result == 0 表示被其他进程抢走了
    
    return None
```

### 6. OBS分片上传

```python
def upload_multipart(self, local_path, obs_path, chunk_size=5*1024*1024):
    file_size = os.path.getsize(local_path)
    
    # 初始化分片上传
    upload_id = self.client.initiateMultipartUpload(bucket, obs_path)
    
    parts = []
    with open(local_path, 'rb') as f:
        part_number = 1
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            
            # 上传分片
            result = self.client.uploadPart(
                bucket, obs_path, part_number, upload_id, chunk
            )
            parts.append({
                'partNumber': part_number,
                'etag': result.etag
            })
            part_number += 1
    
    # 合并分片
    self.client.completeMultipartUpload(bucket, obs_path, upload_id, parts)
```

## 遇到的问题与解决

### 1. Redis队列空消费问题

**现象**：`rpop`返回None但循环继续，CPU空转

**解决**：
```python
data_cid = redis_client.rpop(queue_key)
if not data_cid:
    break  # 队列为空，立即跳出
```

### 2. HTTP会话泄漏

**现象**：长时间运行后"Too many open files"错误

**解决**：使用队列管理会话池，确保归还
```python
session = self.session_pool.get()
try:
    # 业务逻辑
finally:
    self.session_pool.put(session)  # 必须归还
```

### 3. OBS分片上传失败后清理

**现象**：分片上传中断后，残留分片占用空间

**解决**：
```python
try:
    # 分片上传
except Exception as e:
    # 取消分片上传，清理残留
    self.client.abortMultipartUpload(bucket, obs_path, upload_id)
    raise
```

## 数据模型设计

### pdf_download_tasks 表

```sql
CREATE TABLE pdf_download_tasks (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    task_id VARCHAR(50) UNIQUE NOT NULL,
    data_cid VARCHAR(50) UNIQUE NOT NULL,
    
    -- URL相关
    source_url TEXT NOT NULL,           -- 原始URL
    real_source_url TEXT,               -- 跳转后的页面URL
    real_download_url TEXT,             -- 提取的真实下载URL
    
    -- 文件信息
    local_file_path VARCHAR(500),
    file_name VARCHAR(255),
    file_size BIGINT,
    file_md5 VARCHAR(32),
    
    -- 三阶段状态（0-初始,1-处理中,2-成功,3-失败）
    source_status INT DEFAULT 0,
    source_retry_count INT DEFAULT 0,
    source_error_msg TEXT,
    
    download_status INT DEFAULT 0,
    download_retry_count INT DEFAULT 0,
    download_progress FLOAT DEFAULT 0,
    download_speed FLOAT,
    download_error_msg TEXT,
    
    upload_status INT DEFAULT 0,
    upload_retry_count INT DEFAULT 0,
    obs_path VARCHAR(500),
    upload_speed FLOAT,
    upload_error_msg TEXT,
    
    -- 系统字段
    priority INT DEFAULT 5,
    worker_thread_id VARCHAR(50),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME ON UPDATE CURRENT_TIMESTAMP,
    
    INDEX idx_source_status (source_status, source_retry_count),
    INDEX idx_download_status (download_status, download_retry_count),
    INDEX idx_upload_status (upload_status, upload_retry_count)
);
```

### Redis Key设计

```
pdf:source:queue          # List: 待寻源任务队列
pdf:download:queue        # List: 待下载任务队列
pdf:upload:queue          # List: 待上传任务队列

pdf:task:detail:{cid}     # Hash: 任务详情
pdf:task:status:{task_id} # Hash: 任务状态（含处理结果）

pdf:dedup:url:{md5}       # String: URL去重
pdf:dedup:cid:{cid}       # String: CID去重

pdf:source:stats          # Hash: 寻源统计
pdf:progress:{task_id}    # Hash: 下载进度
```

## 技术栈

- **语言**：Python 3.9+
- **Web框架**：Flask（API服务）
- **数据库**：MySQL 8.0 + SQLAlchemy
- **缓存**：Redis 6.0
- **对象存储**：华为云OBS
- **HTML解析**：BeautifulSoup4
- **HTTP客户端**：requests + 会话池
- **调度**：APScheduler / schedule

## 适用场景

1. **学术文献批量下载**：从多个学术平台采集PDF
2. **内容聚合系统**：需要从多源获取文件并统一存储
3. **数据备份迁移**：大规模文件从A平台迁移到B平台
4. **爬虫后处理**：爬取到URL后的批量下载上传流水线

## 复用价值

| 能力 | 适用场景 |
|------|----------|
| 三阶段流水线架构 | 任何需要"获取→处理→存储"的批处理系统 |
| Redis优化无DB查询 | 高频读取场景，减少数据库压力 |
| HTTP会话池 | 高并发HTTP请求场景 |
| 断点续传 | 大文件下载、不稳定网络环境 |
| OBS分片上传 | 大文件上传到对象存储 |
| 乐观锁任务领取 | 多机分布式任务分发 |

