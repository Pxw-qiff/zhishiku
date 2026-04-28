# SQLite乐观锁并发控制

**摘要**：在批量下载任务中，多个异步下载线程可能同时更新同一张图片的状态，造成并发冲突问题：
**标签**：#数据库 #SQLite #乐观锁 #并发控制 #版本号
**创建日期**：2026-04-09
**来源**：项目 Flickr图片下载器

---

## 业务背景

在批量下载任务中，多个异步下载线程可能同时更新同一张图片的状态，造成并发冲突问题：

- **状态竞争**：多个线程同时将图片状态从`pending`改为`downloading`
- **进度丢失**：并发更新导致某些状态变更被覆盖
- **数据不一致**：最终的图片状态与实际情况不符

传统解决方案的限制：
- 悲观锁会降低并发性能
- SQLite不支持复杂的行级锁机制
- 简单的互斥锁无法处理跨进程场景

业务约束条件：
- 高并发环境（20-50个下载线程）
- 需要保证数据一致性
- 要求高性能，避免长时间锁等待
- 支持重试机制，处理冲突恢复

## 业务规则与数据设计

### 乐观锁核心原理

**版本号机制**：每个可能产生并发的记录都包含一个版本号字段
```sql
-- 图片表设计
CREATE TABLE images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    image_id TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    retry_count INTEGER DEFAULT 0,
    version INTEGER DEFAULT 1,           -- 乐观锁版本号
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

### 并发控制策略

**更新时的版本检查**：
1. 读取当前记录的版本号
2. 执行业务逻辑处理
3. 更新时检查版本号是否变化
4. 如果版本号一致，更新成功并递增版本号
5. 如果版本号不一致，说明有并发修改，更新失败

### 冲突处理规则

**重试策略设计**：
- 最大重试次数：3次
- 重试间隔：递增延迟（50ms, 100ms, 200ms）
- 冲突检测：通过受影响行数判断
- 失败回退：记录冲突日志，返回失败状态

## 完整实现流程

### 1. 乐观锁读取操作

```
查询记录（包含version字段）
↓
在应用层缓存version值
↓
执行业务逻辑
↓
准备更新操作
```

### 2. 乐观锁更新操作

```
构建UPDATE语句（WHERE条件包含version）
↓
执行UPDATE操作
↓
检查受影响行数
├── 受影响行数=1 → 更新成功
├── 受影响行数=0 → 版本冲突
└── 受影响行数>1 → 数据异常
```

### 3. 冲突重试机制

```
更新失败（版本冲突）
↓
检查重试次数
├── 未超过最大次数 → 延迟后重试
└── 超过最大次数 → 返回失败
```

## 关键代码实现

### 乐观锁更新基础方法

```python
@staticmethod
def update_status_optimistic(image_id, old_status, new_status, max_retries=3):
    """使用乐观锁更新图片状态"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    for attempt in range(max_retries + 1):
        try:
            # 先读取当前记录及其版本号
            cursor.execute(
                'SELECT version, status FROM images WHERE image_id = ?',
                (image_id,)
            )
            row = cursor.fetchone()
            
            if not row:
                logger.error(f'图片记录不存在: {image_id}')
                conn.close()
                return False
            
            current_version, current_status = row
            
            # 检查状态是否符合预期
            if current_status != old_status:
                logger.warning(f'图片状态已变更: {image_id}, 期望:{old_status}, 实际:{current_status}')
                conn.close()
                return False
            
            # 执行乐观锁更新
            cursor.execute('''
                UPDATE images 
                SET status = ?, version = version + 1, updated_at = ?
                WHERE image_id = ? AND version = ?
            ''', (new_status, datetime.now(), image_id, current_version))
            
            # 检查更新结果
            if cursor.rowcount == 1:
                conn.commit()
                logger.debug(f'图片状态更新成功: {image_id} {old_status}->{new_status}')
                conn.close()
                return True
            elif cursor.rowcount == 0:
                # 版本冲突，需要重试
                logger.warning(f'版本冲突，准备重试: {image_id}, 尝试次数:{attempt+1}')
                if attempt < max_retries:
                    time.sleep(0.05 * (2 ** attempt))  # 指数退避
                    continue
                else:
                    logger.error(f'版本冲突重试失败: {image_id}')
                    conn.close()
                    return False
            else:
                # 异常情况：影响了多行
                logger.error(f'乐观锁更新异常，影响行数: {cursor.rowcount}')
                conn.rollback()
                conn.close()
                return False
                
        except Exception as e:
            logger.error(f'乐观锁更新异常: {image_id}, 错误: {e}')
            conn.rollback()
            if attempt < max_retries:
                time.sleep(0.05 * (2 ** attempt))
                continue
            else:
                conn.close()
                return False
    
    conn.close()
    return False
```

### 批量乐观锁更新

```python
@staticmethod
def bulk_update_status_optimistic(image_updates):
    """批量更新图片状态（乐观锁）"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    success_count = 0
    failed_updates = []
    
    try:
        for image_id, old_status, new_status in image_updates:
            # 读取当前版本
            cursor.execute(
                'SELECT version, status FROM images WHERE image_id = ?',
                (image_id,)
            )
            row = cursor.fetchone()
            
            if not row:
                failed_updates.append((image_id, 'record_not_found'))
                continue
                
            current_version, current_status = row
            
            if current_status != old_status:
                failed_updates.append((image_id, 'status_mismatch'))
                continue
            
            # 执行乐观锁更新
            cursor.execute('''
                UPDATE images 
                SET status = ?, version = version + 1, updated_at = ?
                WHERE image_id = ? AND version = ?
            ''', (new_status, datetime.now(), image_id, current_version))
            
            if cursor.rowcount == 1:
                success_count += 1
            else:
                failed_updates.append((image_id, 'version_conflict'))
        
        conn.commit()
        logger.info(f'批量更新完成: 成功{success_count}, 失败{len(failed_updates)}')
        
    except Exception as e:
        conn.rollback()
        logger.error(f'批量更新异常: {e}')
        
    finally:
        conn.close()
    
    return success_count, failed_updates
```

### 重试计数的乐观锁更新

```python
@staticmethod
def increment_retry_count_optimistic(image_id, max_retries=3):
    """乐观锁递增重试计数"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    for attempt in range(max_retries + 1):
        try:
            # 读取当前状态
            cursor.execute(
                'SELECT version, retry_count FROM images WHERE image_id = ?',
                (image_id,)
            )
            row = cursor.fetchone()
            
            if not row:
                conn.close()
                return False
                
            current_version, current_retry_count = row
            new_retry_count = current_retry_count + 1
            
            # 乐观锁更新
            cursor.execute('''
                UPDATE images 
                SET retry_count = ?, version = version + 1, updated_at = ?
                WHERE image_id = ? AND version = ?
            ''', (new_retry_count, datetime.now(), image_id, current_version))
            
            if cursor.rowcount == 1:
                conn.commit()
                logger.debug(f'重试计数更新成功: {image_id}, 新计数:{new_retry_count}')
                conn.close()
                return True
            elif cursor.rowcount == 0:
                logger.debug(f'重试计数版本冲突: {image_id}, 尝试次数:{attempt+1}')
                if attempt < max_retries:
                    time.sleep(0.02 * (2 ** attempt))  # 较短的重试间隔
                    continue
                else:
                    conn.close()
                    return False
                    
        except Exception as e:
            logger.error(f'重试计数更新异常: {image_id}, 错误: {e}')
            conn.rollback()
            if attempt < max_retries:
                time.sleep(0.02 * (2 ** attempt))
                continue
            else:
                conn.close()
                return False
    
    conn.close()
    return False
```

### 乐观锁状态重置

```python
@staticmethod
def reset_failed_images_optimistic(task_id, batch_size=100):
    """乐观锁批量重置失败图片状态"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    total_reset = 0
    
    try:
        while True:
            # 分批获取失败的图片
            cursor.execute('''
                SELECT image_id, version 
                FROM images 
                WHERE task_id = ? AND status = 'failed' 
                LIMIT ?
            ''', (task_id, batch_size))
            
            failed_images = cursor.fetchall()
            if not failed_images:
                break
            
            batch_success = 0
            for image_id, version in failed_images:
                # 乐观锁重置状态
                cursor.execute('''
                    UPDATE images 
                    SET status = 'pending', retry_count = 0, 
                        version = version + 1, updated_at = ?
                    WHERE image_id = ? AND version = ?
                ''', (datetime.now(), image_id, version))
                
                if cursor.rowcount == 1:
                    batch_success += 1
            
            conn.commit()
            total_reset += batch_success
            logger.info(f'本批重置: {batch_success}/{len(failed_images)}')
            
            if batch_success == 0:
                # 全部冲突，说明有其他进程在处理
                break
                
    except Exception as e:
        conn.rollback()
        logger.error(f'批量重置异常: {e}')
    finally:
        conn.close()
    
    logger.info(f'任务{task_id}重置完成: 总计{total_reset}张图片')
    return total_reset
```

## 遇到的问题与解决过程

### 问题1：高频冲突导致重试失败率过高

**发现场景**：50个并发线程同时下载时，乐观锁冲突率达到30%以上。

**问题分析**：
- 多个线程几乎同时读取同一条记录
- 指数退避时间过短，冲突仍然频繁
- 重试次数限制导致部分更新永久失败

**解决方案**：分层冲突处理
```python
# 动态调整重试策略
base_delay = 0.05 if attempt < 2 else 0.1
jitter = random.uniform(0.8, 1.2)  # 添加随机抖动
time.sleep(base_delay * (2 ** attempt) * jitter)

# 增加冲突检测和负载均衡
if conflict_rate > 0.2:  # 冲突率过高时
    time.sleep(random.uniform(0.1, 0.5))  # 随机延迟分散压力
```

### 问题2：批量更新的事务一致性

**发现场景**：批量更新部分成功、部分失败时，事务处理不当导致数据不一致。

**根因分析**：
- 乐观锁冲突属于正常业务逻辑，不应该回滚整个事务
- 需要区分系统异常和业务冲突
- 批量操作需要记录详细的失败原因

**解决方案**：细粒度事务控制
```python
# 将乐观锁冲突作为正常结果处理
for image_update in image_updates:
    try:
        result = single_optimistic_update(image_update)
        if result.success:
            success_count += 1
        else:
            failed_updates.append((image_id, result.reason))
    except SystemError as e:
        # 只有系统异常才回滚
        conn.rollback()
        raise e

conn.commit()  # 批量提交成功的更新
```

### 问题3：版本号溢出和重置

**发现场景**：长期运行的系统中，某些热点记录的版本号增长很快，担心整数溢出。

**问题分析**：
- SQLite的INTEGER类型最大值为2^63-1
- 按每秒1000次更新计算，需要2.9亿年才能溢出
- 实际上不是真正的问题，但需要监控

**解决方案**：版本号监控和理论重置机制
```python
def check_version_health():
    """检查版本号健康状况"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('SELECT MAX(version), COUNT(*) FROM images')
    max_version, total_count = cursor.fetchone()
    
    if max_version > 1000000:  # 设置警告阈值
        logger.warning(f'检测到高版本号: {max_version}')
    
    conn.close()
    return max_version, total_count
```

## 可复用经验

### 1. 乐观锁的适用场景判断
乐观锁适用于：
- 读多写少的场景
- 冲突概率较低的业务
- 对性能要求高，不能容忍锁等待的系统
- 分布式环境下的数据一致性控制

### 2. 版本号字段的设计原则
- 使用整数类型，便于比较和递增
- 初始值设为1而非0，避免与NULL混淆
- 在所有可能并发修改的表中都添加version字段
- 考虑版本号的业务语义（如是否需要回退）

### 3. 冲突重试的策略优化
- 指数退避 + 随机抖动避免雷群效应
- 根据冲突率动态调整重试策略
- 设置合理的最大重试次数（通常3-5次）
- 记录详细的冲突统计用于系统调优

### 4. 批量操作的事务管理
- 区分业务冲突和系统异常
- 乐观锁冲突不应导致整个批量操作失败
- 提供详细的成功/失败统计和原因
- 考虑部分成功场景的业务处理逻辑

## 适用场景

1. **高并发的状态更新**：电商订单状态、库存扣减、任务调度等
2. **分布式系统的数据同步**：多节点间的数据一致性保证
3. **轻量级的并发控制**：SQLite等不支持复杂锁机制的数据库
4. **缓存更新场景**：Redis、Memcached等的版本控制
5. **文档协作系统**：多用户同时编辑时的冲突检测和解决

## 相关页面

