---
title: SQLite乐观锁分布式任务调度
category: 编程
direction: 数据库
tech: SQLite
tags:
  - SQLite
  - 乐观锁
  - 分布式任务
  - WAL模式
created: 2026-04-09
complexity: ⭐⭐⭐
project: audio-check-two
---

# SQLite乐观锁分布式任务调度

> 基于SQLite WAL模式和UPDATE原子性实现零依赖的多机分布式任务分发

## 业务背景

在音频检测系统中，需要多台机器协作处理大量音频文件。传统方案需要引入Redis/RabbitMQ等中间件，增加了部署复杂度。

**核心需求**：
- 多台机器从共享任务池中竞争获取任务
- 避免重复处理同一文件
- 处理机器故障时的任务回收
- 零外部依赖，降低部署门槛

## 业务规则与数据设计

### 任务状态流转

```
pending → claimed → processing → completed/failed
   ↑                    ↓
   └── timeout_recovery ←┘
```

**状态说明**：
- `pending`：待处理（初始状态）
- `claimed`：已被某台机器领取
- `processing`：正在处理中  
- `completed`：处理成功
- `failed`：处理失败

### 数据库表设计

```sql
CREATE TABLE detection_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT NOT NULL,
    file_hash TEXT UNIQUE NOT NULL,        -- SHA256哈希，防重复
    status TEXT NOT NULL DEFAULT 'pending', -- 任务状态
    machine_name TEXT,                      -- 处理机器标识
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    claimed_at TIMESTAMP,                   -- 领取时间
    completed_at TIMESTAMP,                 -- 完成时间
    
    -- 检测结果相关字段
    is_valid INTEGER,                       -- 是否合格（0/1）
    max_gap_seconds REAL,                   -- 最大时间跨度
    detection_time REAL,                    -- 检测耗时
    audio_path TEXT,                        -- 音频文件路径
    report_path TEXT,                       -- 报告路径
    log_path TEXT,                          -- 日志路径
    error_message TEXT                      -- 错误信息
);

-- 核心索引：确保乐观锁性能
CREATE INDEX idx_status_hash ON detection_records(status, file_hash);
CREATE INDEX idx_updated_status ON detection_records(updated_at, status);
CREATE INDEX idx_file_hash ON detection_records(file_hash);
```

### 机器标识生成

```python
def get_machine_id() -> str:
    """生成唯一的机器标识"""
    import socket
    import getpass
    
    hostname = socket.gethostname()
    username = getpass.getuser()
    
    # 获取IPv4地址（优先选择192.168.0.x网段）
    ipv4 = get_ipv4_address()  
    
    if ipv4:
        return f"{hostname}-{username}-{ipv4}"
    else:
        return f"{hostname}-{username}"
```

## 完整实现流程

### 步骤1：WAL模式配置

**WAL模式优势**：允许多个读者与一个写者并发访问，大幅提升并发性能

```python
def _configure_wal_mode(self, conn):
    """配置WAL模式以支持并发访问"""
    try:
        # 启用WAL模式
        conn.execute("PRAGMA journal_mode = WAL")
        
        # WAL检查点设置（1000页后自动合并）
        conn.execute("PRAGMA wal_autocheckpoint = 1000")
        
        # 数据库繁忙超时（30秒）
        conn.execute("PRAGMA busy_timeout = 30000")
        
        # 同步模式：平衡性能和安全性
        conn.execute("PRAGMA synchronous = NORMAL")
        
        # 启用外键约束
        conn.execute("PRAGMA foreign_keys = ON")
        
        logger.debug("WAL模式配置完成")
        
    except sqlite3.Error as e:
        logger.error(f"WAL模式配置失败: {e}")
        raise
```

### 步骤2：乐观锁任务领取

**核心原理**：利用UPDATE语句的原子性，多台机器同时执行，只有一台成功

```python
def claim_task_by_hash(self, file_hash: str, machine_id: str) -> bool:
    """
    通过乐观锁领取指定任务
    
    Args:
        file_hash: 文件哈希值
        machine_id: 机器标识
        
    Returns:
        是否领取成功
    """
    def _claim_operation():
        with self._get_connection() as conn:
            cursor = conn.execute("""
                UPDATE detection_records
                SET status = 'claimed', 
                    machine_name = ?, 
                    claimed_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE file_hash = ? AND status = 'pending'
            """, (machine_id, file_hash))
            
            conn.commit()
            success = cursor.rowcount > 0
            
            if success:
                logger.debug(f"成功领取任务: {file_hash}")
            
            return success
    
    return self._execute_with_retry(_claim_operation)

def claim_any_pending_task(self, machine_id: str) -> Optional[str]:
    """
    领取任何一个待处理任务
    
    Args:
        machine_id: 机器标识
        
    Returns:
        成功领取的任务文件哈希，无任务时返回None
    """
    def _claim_operation():
        with self._get_connection() as conn:
            # 先查找一个pending任务
            cursor = conn.execute("""
                SELECT file_hash FROM detection_records
                WHERE status = 'pending'
                ORDER BY created_at ASC
                LIMIT 1
            """)
            
            result = cursor.fetchone()
            if not result:
                return None
            
            file_hash = result[0]
            
            # 尝试领取这个任务
            cursor = conn.execute("""
                UPDATE detection_records
                SET status = 'claimed',
                    machine_name = ?,
                    claimed_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE file_hash = ? AND status = 'pending'
            """, (machine_id, file_hash))
            
            conn.commit()
            
            if cursor.rowcount > 0:
                logger.info(f"成功领取任务: {file_hash}")
                return file_hash
            else:
                # 该任务已被其他机器领取
                logger.debug(f"任务已被其他机器领取: {file_hash}")
                return None
    
    return self._execute_with_retry(_claim_operation)
```

### 步骤3：任务状态更新

```python
def update_task_status(self, file_hash: str, status: str, 
                      machine_id: str, **extra_fields) -> bool:
    """
    更新任务状态
    
    Args:
        file_hash: 文件哈希
        status: 新状态
        machine_id: 机器标识
        **extra_fields: 额外字段
    """
    def _update_operation():
        with self._get_connection() as conn:
            # 构建动态SQL
            set_clauses = ["status = ?", "updated_at = CURRENT_TIMESTAMP"]
            params = [status]
            
            # 添加额外字段
            for field, value in extra_fields.items():
                set_clauses.append(f"{field} = ?")
                params.append(value)
            
            # 添加WHERE条件参数
            params.extend([file_hash, machine_id])
            
            sql = f"""
                UPDATE detection_records
                SET {', '.join(set_clauses)}
                WHERE file_hash = ? AND machine_name = ?
            """
            
            cursor = conn.execute(sql, params)
            conn.commit()
            
            success = cursor.rowcount > 0
            if not success:
                logger.warning(f"更新任务状态失败: {file_hash} -> {status}")
            
            return success
    
    return self._execute_with_retry(_update_operation)
```

### 步骤4：指数退避重试机制

**解决数据库锁竞争**：多台机器同时访问时的冲突处理

```python
def _execute_with_retry(self, operation, max_retries: int = 3):
    """
    带指数退避的重试机制
    
    Args:
        operation: 要执行的操作函数
        max_retries: 最大重试次数
    """
    RETRY_DELAY = 0.1  # 基础延迟100ms
    
    for attempt in range(max_retries):
        try:
            return operation()
        except sqlite3.OperationalError as e:
            error_msg = str(e).lower()
            
            # 只重试数据库锁定相关错误
            if ("database is locked" in error_msg or 
                "database is busy" in error_msg) and attempt < max_retries - 1:
                
                wait_time = RETRY_DELAY * (2 ** attempt)  # 指数退避
                logger.warning(f"数据库锁定，{wait_time}秒后重试... (尝试 {attempt + 1}/{max_retries})")
                time.sleep(wait_time)
            else:
                # 非锁定错误或已达最大重试次数
                logger.error(f"数据库操作失败: {e}")
                raise
        except Exception as e:
            # 其他异常直接抛出
            logger.error(f"数据库操作异常: {e}")
            raise
    
    # 正常情况不会到这里
    raise RuntimeError("重试机制异常")
```

### 步骤5：超时任务回收

**处理故障机器**：定期清理长时间未完成的任务

```python
def cleanup_stale_tasks(self, timeout_minutes: int = 30) -> int:
    """
    清理超时的任务，将其状态重置为pending
    
    Args:
        timeout_minutes: 超时时间（分钟）
        
    Returns:
        清理的任务数量
    """
    def _cleanup_operation():
        with self._get_connection() as conn:
            cursor = conn.execute("""
                UPDATE detection_records
                SET status = 'pending',
                    machine_name = NULL,
                    claimed_at = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE status IN ('claimed', 'processing')
                  AND updated_at < datetime('now', '-{} minutes')
            """.format(timeout_minutes))
            
            conn.commit()
            cleaned_count = cursor.rowcount
            
            if cleaned_count > 0:
                logger.warning(f"清理了 {cleaned_count} 个超时任务")
            
            return cleaned_count
    
    return self._execute_with_retry(_cleanup_operation)

def get_machine_stats(self) -> Dict[str, Any]:
    """获取各机器的任务处理统计"""
    def _stats_operation():
        with self._get_connection() as conn:
            cursor = conn.execute("""
                SELECT 
                    machine_name,
                    COUNT(*) as total_tasks,
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as completed,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed,
                    SUM(CASE WHEN status = 'processing' THEN 1 ELSE 0 END) as processing,
                    AVG(detection_time) as avg_detection_time,
                    MAX(updated_at) as last_activity
                FROM detection_records
                WHERE machine_name IS NOT NULL
                GROUP BY machine_name
                ORDER BY total_tasks DESC
            """)
            
            results = []
            for row in cursor.fetchall():
                results.append({
                    'machine_name': row[0],
                    'total_tasks': row[1],
                    'completed': row[2],
                    'failed': row[3],
                    'processing': row[4],
                    'success_rate': row[2] / row[1] if row[1] > 0 else 0,
                    'avg_detection_time': row[5],
                    'last_activity': row[6]
                })
            
            return results
    
    return self._execute_with_retry(_stats_operation)
```

## 遇到的问题与解决过程

### 问题1：网络文件系统的文件锁

**现象**：在NAS共享目录上部署时，多台机器无法正确竞争任务

**排查过程**：
1. 发现SQLite依赖操作系统的文件锁机制
2. NFS/SMB协议的文件锁传递存在延迟和不一致
3. 部分网络文件系统不支持SQLite的锁定机制

**解决方案**：
- 确保NFS挂载时使用正确的锁选项：`mount -t nfs -o lock server:/path /mount`
- SMB使用版本2.0+：`mount -t cifs -o vers=2.0,cache=none`
- 增加WAL模式的busy_timeout，给网络锁更多时间

### 问题2：高并发下的死锁

**现象**：多台机器同时启动时出现"database is locked"错误

**排查过程**：
1. 多个进程同时执行CREATE TABLE导致锁竞争
2. 表结构初始化与任务领取操作冲突
3. 没有合适的重试和退避机制

**解决方案**：
- 数据库初始化与任务处理分离
- 实现指数退避重试机制
- 使用DEFERRED事务隔离级别降低锁冲突

### 问题3：任务重复处理

**现象**：同一文件被多台机器重复处理

**排查过程**：
1. 发现是文件哈希计算不一致导致的
2. Windows和Linux的文件路径分隔符差异
3. 文件内容相同但路径不同的情况

**解决方案**：
```python
def calculate_file_hash(file_path: str) -> str:
    """计算文件SHA256哈希（跨平台一致）"""
    import hashlib
    from pathlib import Path
    
    # 标准化路径（解决跨平台问题）
    normalized_path = str(Path(file_path).resolve())
    
    # 组合文件路径和内容哈希
    path_hash = hashlib.sha256(normalized_path.encode('utf-8')).hexdigest()[:8]
    
    # 计算文件内容哈希
    content_hash = hashlib.sha256()
    with open(file_path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b""):
            content_hash.update(chunk)
    
    return f"{path_hash}_{content_hash.hexdigest()}"
```

## 可复用经验

### SQLite分布式模式适用范围

**推荐场景（2-10台机器）**：
- 文件处理、数据转换等CPU密集型任务
- 部署环境受限，无法引入外部中间件
- 任务执行时间在分钟级别，对实时性要求不高
- 机器间通过共享存储通信

**不推荐场景**：
- 超过10台机器的大规模分布式
- 毫秒级实时任务调度
- 需要复杂任务依赖关系的场景
- 对任务队列有复杂路由需求

### 核心设计原则

1. **原子性优先**：利用SQL UPDATE的原子性实现无锁竞争
2. **状态机清晰**：任务状态转换明确，便于故障恢复
3. **超时机制**：通过时间戳判断任务是否超时，实现故障转移
4. **幂等设计**：重复执行不会产生副作用
5. **降级友好**：可以平滑退化到单机模式

### 性能优化要点

```python
# 连接池配置
def _get_connection(self):
    """获取数据库连接（带连接池）"""
    conn = sqlite3.connect(
        self.db_path,
        isolation_level='DEFERRED',  # 延迟事务，提高并发
        timeout=30.0,                # 连接超时
        check_same_thread=False      # 允许跨线程使用
    )
    
    self._configure_wal_mode(conn)
    return conn

# 批量操作优化
def batch_insert_tasks(self, file_paths: List[str], batch_size: int = 100):
    """批量插入任务（提高写入性能）"""
    with self._get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")  # 立即获取写锁
        
        for i in range(0, len(file_paths), batch_size):
            batch = file_paths[i:i + batch_size]
            data = [(self.calculate_file_hash(path), path) for path in batch]
            
            conn.executemany("""
                INSERT OR IGNORE INTO detection_records (file_hash, file_path)
                VALUES (?, ?)
            """, data)
        
        conn.commit()
```

## 适用场景

- **小规模分布式系统**：2-10台机器的任务调度
- **零依赖部署**：无法安装Redis/RabbitMQ的环境
- **文件处理系统**：批量处理大量文件的场景
- **边缘计算**：资源受限的边缘设备集群
- **开发测试环境**：快速搭建分布式处理能力

**技术选型对比**：

| 方案 | 部署复杂度 | 性能 | 扩展性 | 适用规模 |
|------|-----------|------|--------|----------|
| SQLite乐观锁 | 极低 | 中等 | 有限 | 2-10台 |
| Redis+Celery | 中等 | 高 | 很好 | 10-100台 |
| RabbitMQ | 高 | 很高 | 极好 | 100+台 |
