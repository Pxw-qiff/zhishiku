---
title: SQLite乐观锁多机任务分发
category: 架构设计
direction: 系统设计
tags:
  - SQLite
  - 乐观锁
  - 分布式
  - 任务调度
created: 2026-04-09
complexity: ⭐⭐⭐
related:
  - type: 同源模式
    doc: 项目经验/AI项目/MySQL乐观锁多机分布式任务领取与僵尸任务修复
    note: 本文侧重SQLite轻量级实现，对方侧重MySQL+MyBatis-Plus企业级实现
capabilities:
  - SQLite轻量级数据持久化
  - 乐观锁并发控制与原子操作
  - 分布式任务调度与负载均衡
---

# SQLite 乐观锁多机任务分发

> 零依赖实现轻量级分布式任务分发，适合小规模（2-10台）文件处理场景

## 一、方案概述

当不想引入 Redis/RabbitMQ/Celery 等中间件，又需要多台机器协作处理任务时，可以利用 SQLite 的 **UPDATE 原子性 + WAL并发模式** 实现乐观锁任务分发。

### 核心思路

多台机器共享同一个 SQLite 数据库文件（通过网络共享文件夹），每台机器通过 CAS 式的 UPDATE 竞争领取任务。

```
机器A ─┐                     ┌─ 领取成功 → 处理
机器B ──├── SQLite(共享文件) ──┼─ 领取失败 → 重试
机器C ─┘                     └─ 领取失败 → 重试
```

## 二、乐观锁实现

### 任务领取（核心代码）

```python
def claim_task(self, file_hash: str) -> bool:
    """乐观锁领取任务"""
    machine_id = get_machine_identifier()  # "机器名(IP)"

    with self._get_connection() as conn:
        cursor = conn.execute("""
            UPDATE detection_records
            SET status = 'claimed',
                machine_name = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE file_hash = ?
              AND status = 'pending'
        """, (machine_id, file_hash))

        conn.commit()
        return cursor.rowcount > 0  # 1=领取成功，0=被别人抢了
```

**原理**：SQLite 的 `UPDATE` 是原子操作。多台机器同时执行时，只有一台机器的 `rowcount` 为 1，其余为 0。无需显式加锁。

### 任务状态流转

```
pending → claimed → processing → completed / failed
   ↑                                  |
   └──── cleanup_stale_tasks ─────────┘ (超时回收)
```

### 超时任务回收

防止机器宕机导致任务永远停留在 `claimed/processing` 状态：

```python
def cleanup_stale_tasks(self, timeout_minutes=30) -> int:
    with self._get_connection() as conn:
        cursor = conn.execute("""
            UPDATE detection_records
            SET status = 'pending',
                machine_name = NULL,
                remarks = '任务超时，自动重置',
                updated_at = CURRENT_TIMESTAMP
            WHERE status IN ('claimed', 'processing')
              AND updated_at < datetime('now', '-{} minutes')
        """.format(timeout_minutes))
        conn.commit()
        return cursor.rowcount
```

## 三、SQLite 并发配置

### WAL模式（关键）

```python
# 初始化时开启 WAL，允许多个读者 + 一个写者并发
conn.execute("PRAGMA journal_mode = WAL")
```

### 连接管理（上下文管理器 + 指数退避）

```python
@contextmanager
def _get_connection(self):
    retries = 0
    while retries < MAX_RETRIES:
        try:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=30.0,
                isolation_level='DEFERRED'  # 延迟事务，提高并发
            )
            conn.execute("PRAGMA busy_timeout = 30000")
            yield conn
            break
        except sqlite3.OperationalError:
            retries += 1
            time.sleep(RETRY_DELAY * retries)  # 指数退避
        finally:
            if conn:
                conn.close()
```

**要点**：
- `isolation_level='DEFERRED'`：只在写操作时才加锁，读操作无锁
- `busy_timeout`：等待锁释放的超时时间
- 指数退避：`0.1s → 0.2s → 0.3s → ...`，避免多机同时重试

### 机器标识

```python
def get_machine_identifier():
    """格式: 机器名(192.168.x.x)"""
    hostname = socket.gethostname()
    ip = get_ipv4_address()
    return f"{hostname}({ip})"
```

## 四、消费者工作流

```python
def _claim_and_process_task(self):
    while self._running:
        # 1. 获取 pending 任务列表
        pending = self.db.get_pending_tasks(limit=10)
        if not pending:
            time.sleep(1)
            continue

        # 2. 逐个尝试领取（乐观锁竞争）
        claimed = None
        for task in pending:
            if self.db.claim_task(task['file_hash']):
                claimed = task
                break

        if not claimed:
            time.sleep(0.1)  # 全被抢了，短暂等待
            continue

        # 3. 标记开始处理
        self.db.start_processing(claimed['file_hash'])

        # 4. 执行业务逻辑
        try:
            result = process(claimed)
            self.db.complete_task(claimed['file_hash'], status, result)
        except Exception as e:
            self.db.fail_task(claimed['file_hash'], str(e))
```

## 五、适用场景 vs 局限性

### ✅ 适用场景
- 2-10 台机器的小规模分布式
- 文件处理类任务（音视频转码、AI推理等）
- 对部署简单性要求高（不想装 Redis/MQ）
- 同一局域网内，共享文件夹延迟低

### ❌ 不适用场景
- 超过 10 台机器（SQLite 写锁竞争激烈）
- 跨机房/高延迟网络（网络文件锁不可靠）
- 需要严格消息顺序保证
- 高吞吐量场景（>1000 任务/秒）

### 升级路径

```
SQLite 乐观锁 → PostgreSQL + advisory lock → Redis + Celery/Bull
```

## 六、踩坑记录

1. **NAS文件锁问题**：SMBv1 不支持 POSIX 文件锁，必须使用 SMBv2+ 或 NFS
2. **WAL文件同步**：WAL模式的 `.wal` 和 `.shm` 文件必须与 `.db` 在同一目录且可写
3. **并发写限制**：WAL模式下仍然只允许一个写者，高并发写入需要加重试
4. **时间同步**：超时回收依赖各机器时钟一致，建议使用 NTP 同步
