---
title: SQLite乐观锁与批量操作优化
category: 项目经验
direction: AI项目
project: Flickr-Downloader
tags:
  - SQLite
  - 乐观锁
  - 批量操作
  - 并发控制
  - 数据一致性
scenes:
  - 并发任务状态更新防冲突
  - SQLite批量插入准确计数
  - 轻量级乐观锁无Redis场景
pitfalls:
  - executemany后rowcount不准确
  - 版本冲突静默跳过导致数据丢失
related:
  - type: 同源模式
    doc: 项目经验/AI项目/MySQL乐观锁多机分布式任务领取与僵尸任务修复
    note: 本文侧重SQLite单机场景，对方侧重MySQL多机分布式场景
created: 2026-04-13
complexity: ⭐⭐⭐
capabilities:
  - SQLite乐观锁并发控制
  - 批量插入准确计数
---

## 业务背景

Flickr图片下载工具中，多个异步下载协程并发更新图片状态，需要解决：

1. **并发状态更新冲突**：多个协程同时标记同一张图片的下载状态
2. **批量插入计数不准**：使用 `INSERT OR IGNORE` 去重时，需要知道实际插入了多少条
3. **轻量级方案需求**：桌面应用不希望引入 Redis 等外部依赖

业务约束条件：
- SQLite 是单文件数据库，写锁会阻塞其他写操作
- Python 的 sqlite3 模块 `executemany` 后 `rowcount` 可能不准确
- 需要兼顾性能和数据一致性

## 业务规则与数据设计

### 乐观锁字段设计

```sql
-- 图片表中的乐观锁字段
CREATE TABLE images (
    id INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL,
    image_id TEXT NOT NULL,
    status TEXT DEFAULT 'pending',  -- pending/downloading/downloaded/failed
    version INTEGER DEFAULT 1,      -- 乐观锁版本号
    updated_at DATETIME,
    -- 其他字段...
    UNIQUE(task_id, image_id)       -- 联合唯一索引，支持去重插入
);
```

**version 字段的业务含义**：
- 每次更新状态时 version + 1
- 更新前检查 version 是否与预期一致
- 不一致说明其他协程已修改，当前更新应跳过

### 批量插入计数策略

```python
# 使用 total_changes 而非 rowcount
changes_before = conn.total_changes
cursor.executemany('INSERT OR IGNORE INTO images ...', data)
conn.commit()
inserted_count = conn.total_changes - changes_before
```

**为什么用 total_changes**：
- `rowcount` 在 `executemany` 后只反映最后一条语句的影响行数
- `total_changes` 是连接级别的累计值，能准确反映实际变更数

## 完整实现流程

### 1. 乐观锁状态更新流程

```
协程获取图片记录（含当前version）
↓
执行下载操作
↓
UPDATE ... WHERE id=? AND version=?
↓
检查 affected_rows
├── >0：更新成功，继续后续逻辑
└── =0：版本冲突，跳过（其他协程已处理）
```

### 2. 批量插入去重流程

```
准备批量数据（可能包含重复）
↓
记录 changes_before = conn.total_changes
↓
执行 INSERT OR IGNORE（唯一约束自动去重）
↓
计算 inserted = conn.total_changes - changes_before
↓
返回实际插入数量
```

## 关键代码实现

### 乐观锁状态更新

```python
@staticmethod
def update_status(image_id, status, local_path=None, file_size=None, 
                  error_message=None, version=None):
    """更新图片状态，使用乐观锁机制，版本号冲突时跳过"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 构建更新语句，每次更新 version + 1
    updates = ['status = ?', 'updated_at = ?', 'version = version + 1']
    params = [status, datetime.now()]
    
    if local_path:
        updates.append('local_path = ?')
        params.append(local_path)
    if file_size is not None:
        updates.append('file_size = ?')
        params.append(file_size)
    if error_message:
        updates.append('error_message = ?')
        params.append(error_message)
    
    params.append(image_id)
    
    # 乐观锁：如果指定了版本号，只有版本匹配才更新
    if version is not None:
        cursor.execute(
            f'UPDATE images SET {", ".join(updates)} WHERE id = ? AND version = ?',
            tuple(params) + (version,)
        )
    else:
        # 不指定版本号时直接更新（用于非并发场景）
        cursor.execute(
            f'UPDATE images SET {", ".join(updates)} WHERE id = ?',
            tuple(params)
        )
    
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    
    # 返回是否更新成功（版本冲突时返回 False）
    return affected > 0
```

### 批量插入准确计数

```python
@staticmethod
def bulk_create(images_data, batch_size=1000):
    """批量创建图片记录，分批处理避免内存问题
    
    【关键】使用 total_changes() 替代 rowcount，因为 executemany 后 rowcount 可能不准确
    """
    if not images_data:
        return 0
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    total_inserted = 0
    
    # 分批处理，避免大事务
    for i in range(0, len(images_data), batch_size):
        batch = images_data[i:i + batch_size]
        
        # 【关键】记录插入前的总变更数
        changes_before = conn.total_changes
        
        # INSERT OR IGNORE：唯一约束冲突时静默跳过
        cursor.executemany('''
            INSERT OR IGNORE INTO images (
                task_id, image_id, title, owner_id, owner_name,
                original_url, download_url, fallback_urls, resolution, width, height
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', [
            (
                img.get('task_id'),
                img.get('image_id'),
                img.get('title'),
                img.get('owner_id'),
                img.get('owner_name'),
                img.get('original_url'),
                img.get('download_url'),
                img.get('fallback_urls'),
                img.get('resolution'),
                img.get('width'),
                img.get('height')
            ) for img in batch
        ])
        
        conn.commit()  # 每批提交一次，避免长事务
        
        # 【关键】计算本批实际插入数量
        changes_after = conn.total_changes
        total_inserted += (changes_after - changes_before)
    
    conn.close()
    
    return total_inserted
```

### 下载协程中的乐观锁使用

```python
async def _download_single_image(self, session, image, save_folder, task_id):
    """下载单张图片，乐观锁防止重复处理"""
    
    image_id = image['id']
    current_version = image.get('version', 1)  # 获取当前版本号
    
    # 执行下载...
    try:
        async with session.get(url) as response:
            if response.status == 200:
                # 保存文件...
                
                # 使用乐观锁更新状态
                success = Image.update_status(
                    image_id,
                    'downloaded',
                    local_path=str(filepath),
                    file_size=file_size,
                    version=current_version  # 传入当前版本号
                )
                
                if success:
                    logger.info(f'图片 {image_id} 下载成功')
                    return True
                else:
                    # 版本冲突，说明其他协程已处理
                    logger.info(f'图片 {image_id} 已被其他协程处理，跳过')
                    return True  # 不算失败
                    
    except Exception as e:
        # 失败时也使用乐观锁更新
        Image.update_status(
            image_id, 
            'failed', 
            error_message=str(e),
            version=current_version
        )
        return False
```

## 遇到的问题与解决过程

### 问题1：executemany 后 rowcount 不准确

**发现场景**：批量插入1000条数据，其中200条因唯一约束被忽略，但 `rowcount` 返回 1。

**排查过程**：
1. 查阅 Python sqlite3 文档，发现 `rowcount` 的行为在 `executemany` 后是未定义的
2. 不同 SQLite 版本和 Python 版本表现不一致
3. 只有最后一条语句的影响行数被记录

**解决方案**：使用 `total_changes`
```python
# total_changes 是连接级别的累计计数器
changes_before = conn.total_changes
cursor.executemany(...)
inserted = conn.total_changes - changes_before
```

### 问题2：乐观锁版本冲突时静默跳过导致数据丢失

**发现场景**：并发下载时，某张图片下载成功但状态未更新，导致重复下载。

**根因分析**：
1. 协程A和协程B同时获取到图片记录（version=1）
2. 协程A先完成下载，更新成功（version→2）
3. 协程B完成下载，更新失败（version=1不匹配）
4. 协程B的更新被静默跳过，没有任何错误提示

**解决方案**：区分"冲突跳过"和"更新失败"
```python
success = Image.update_status(image_id, 'downloaded', version=current_version)

if success:
    # 正常更新成功
    Task.update_progress(task_id, downloaded_count=1)
else:
    # 版本冲突，但这不是错误，是正常的并发处理
    # 不增加 downloaded_count，因为其他协程已经统计过
    logger.debug(f'图片 {image_id} 版本冲突，跳过统计')
```

### 问题3：高并发下 SQLite 写锁竞争

**发现场景**：20个并发协程同时更新状态，频繁出现 "database is locked" 错误。

**问题分析**：
- SQLite 的写操作是串行的，高并发写会导致锁等待
- 默认超时时间较短，容易超时失败

**解决方案**：连接配置优化 + 批量写入
```python
def get_db_connection():
    conn = sqlite3.connect(
        DATABASE_PATH,
        timeout=30,              # 写锁等待超时设为30秒
        isolation_level=None,    # 自动提交模式，减少事务持有时间
        check_same_thread=False  # 允许跨线程使用
    )
    conn.row_factory = sqlite3.Row
    return conn

# 减少写入频率：累积更新后批量同步
# 执行过程中使用增量更新
Task.update_progress(task_id, downloaded_count=1)

# 任务完成时统一校准
downloaded = Image.count_by_status(task_id, 'downloaded')
Task.sync_final_counts(task_id, downloaded, failed)
```

## 可复用经验

### 1. SQLite 乐观锁模式
适用于轻量级并发控制场景：
- 添加 `version INTEGER DEFAULT 1` 字段
- 更新时 `WHERE id=? AND version=?` + `SET version=version+1`
- 检查 `rowcount > 0` 判断是否成功
- 冲突时根据业务语义决定重试或跳过

### 2. 批量操作计数方法
`executemany` + `INSERT OR IGNORE` 场景的准确计数：
- 使用 `conn.total_changes` 前后差值
- 分批处理时每批独立计算
- 避免依赖 `cursor.rowcount`

### 3. 并发写入优化策略
SQLite 高并发写入的优化手段：
- 增大 `timeout` 参数（默认5秒太短）
- 减少单次事务持有时间
- 累积更新，减少写入频率
- 最终一致性校准

## 适用场景

1. **桌面应用数据管理**：单机轻量级并发控制，无需 Redis
2. **批量数据导入工具**：需要准确统计插入/跳过数量
3. **异步任务状态追踪**：多协程并发更新任务进度
4. **嵌入式数据库应用**：资源受限环境的并发数据访问
