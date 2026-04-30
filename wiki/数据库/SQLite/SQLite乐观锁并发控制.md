---
tags:
- 数据库
- SQLite
- 乐观锁
- 并发控制
- 版本号
project: Flickr图片下载器
complexity: ⭐⭐
title: SQLite乐观锁并发控制
created: '2026-04-09'
category: 编程
---
## 业务背景

在批量下载任务中，多个异步下载线程可能同时更新同一张图片的状态，造成并发冲突问题：

- **状态覆盖**：后提交的事务覆盖先提交的状态更新
- **计数器错误**：重试计数、进度计数等字段更新丢失
- **数据不一致**：任务统计与实际图片状态不匹配
- **幻读问题**：读取状态到更新状态之间，数据被其他线程修改

业务约束条件：
- 高并发场景（20-50个并发下载线程）
- 轻量级解决方案（SQLite环境，不能使用重量级锁）
- 性能要求（避免阻塞等待，保证下载效率）
- 数据一致性（确保状态更新的原子性）

## 业务规则与数据设计

### 乐观锁字段设计

**版本号策略**：每个需要并发更新的表增加version字段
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

-- 任务表设计
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    status TEXT DEFAULT 'pending',
    downloaded_count INTEGER DEFAULT 0,
    failed_count INTEGER DEFAULT 0,
    version INTEGER DEFAULT 1,           -- 乐观锁版本号
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

### 更新冲突检测规则

**CAS（Compare-And-Swap）操作**：
```sql
-- 标准乐观锁更新模式
UPDATE images 
SET status = ?, retry_count = ?, version = version + 1, updated_at = CURRENT_TIMESTAMP
WHERE id = ? AND version = ?;

-- 检查affected_rows判断更新是否成功
-- affected_rows = 0 表示版本冲突，需要重试
```

### 重试策略设计

**指数退避重试**：
```python
RETRY_CONFIG = {
    'max_retries': 3,           # 最大重试次数
    'base_delay': 0.01,         # 基础延迟（秒）
    'backoff_factor': 2.0,      # 退避因子
    'jitter': True              # 随机抖动
}
```

## 完整实现流程

### 1. 状态更新流程

```
读取当前记录（包含version）
↓
业务逻辑处理
↓
执行乐观锁更新（WHERE version = old_version）
↓
检查affected_rows
├── = 1 → 更新成功，返回
└── = 0 → 版本冲突，重试
```

### 2. 冲突重试流程

```
版本冲突检测
↓
计算重试延迟时间
↓
随机抖动避免雷群
↓
重新读取最新数据
↓
重新执行业务逻辑
```

### 3. 批量操作流程

```
获取批量数据（含version）
↓
逐条执行乐观锁更新
↓
统计成功/失败数量
↓
返回详细结果报告
```

## 关键代码实现

### 核心乐观锁更新方法

```python
import sqlite3
import time
import random
from typing import Optional, Tuple, Dict, Any

class OptimisticLockError(Exception):
    """乐观锁冲突异常"""
    pass

class ImageModel:
    @staticmethod
    def update_status_optimistic(image_id: int, old_status: str, new_status: str, max_retries: int = 3) -> bool:
        """使用乐观锁更新图片状态"""
        
        for attempt in range(max_retries + 1):
            try:
                with get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # 1. 读取当前记录和版本号
                    cursor.execute('''
                        SELECT status, retry_count, version 
                        FROM images 
                        WHERE id = ?
                    ''', (image_id,))
                    
                    row = cursor.fetchone()
                    if not row:
                        logger.warning(f'图片记录不存在: {image_id}')
                        return False
                    
                    current_status, retry_count, current_version = row
                    
                    # 2. 业务逻辑检查
                    if current_status != old_status:
                        logger.info(f'图片状态已变更: {image_id}, 期望{old_status}, 实际{current_status}')
                        return False
                    
                    # 3. 执行乐观锁更新
                    cursor.execute('''
                        UPDATE images 
                        SET status = ?, version = version + 1, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ? AND version = ?
                    ''', (new_status, image_id, current_version))
                    
                    # 4. 检查更新结果
                    if cursor.rowcount == 1:
                        conn.commit()
                        logger.debug(f'状态更新成功: {image_id} {old_status} -> {new_status}')
                        return True
                    else:
                        # 版本冲突，准备重试
                        logger.debug(f'版本冲突，重试 {attempt + 1}/{max_retries}: {image_id}')
                        conn.rollback()
                        
                        if attempt < max_retries:
                            # 指数退避 + 随机抖动
                            base_delay = 0.01 * (2 ** attempt)
                            jitter = random.uniform(0, base_delay * 0.1)
                            time.sleep(base_delay + jitter)
                        
            except sqlite3.Error as e:
                logger.error(f'数据库错误: {image_id}, 错误: {e}')
                if attempt < max_retries:
                    time.sleep(0.05 * (2 ** attempt))
                else:
                    raise e
        
        # 重试耗尽
        logger.warning(f'乐观锁重试失败: {image_id}')
        return False
```

### 批量更新乐观锁实现

```python
@staticmethod
def bulk_update_status_optimistic(image_updates: list) -> Dict[str, Any]:
    """批量更新图片状态（乐观锁）"""
    
    results = {
        'success_count': 0,
        'conflict_count': 0,
        'error_count': 0,
        'failed_images': [],
        'details': []
    }
    
    for update_info in image_updates:
        image_id = update_info['image_id']
        old_status = update_info['old_status']
        new_status = update_info['new_status']
        
        try:
            success = ImageModel.update_status_optimistic(
                image_id, old_status, new_status, max_retries=3
            )
            
            if success:
                results['success_count'] += 1
                results['details'].append({
                    'image_id': image_id,
                    'status': 'success',
                    'old_status': old_status,
                    'new_status': new_status
                })
            else:
                results['conflict_count'] += 1
                results['failed_images'].append(image_id)
                results['details'].append({
                    'image_id': image_id,
                    'status': 'conflict',
                    'old_status': old_status,
                    'new_status': new_status
                })
                
        except Exception as e:
            results['error_count'] += 1
            results['failed_images'].append(image_id)
            results['details'].append({
                'image_id': image_id,
                'status': 'error',
                'error': str(e)
            })
            logger.error(f'批量更新异常: {image_id}, 错误: {e}')
    
    logger.info(f'批量更新完成: 成功{results["success_count"]}, 冲突{results["conflict_count"]}, 异常{results["error_count"]}')
    return results
```

### 重试计数器乐观锁

```python
@staticmethod
def increment_retry_count_optimistic(image_id: int, max_retries: int = 3) -> bool:
    """乐观锁递增重试计数"""
    
    for attempt in range(max_retries + 1):
        try:
            with get_db_connection() as conn:
                cursor = conn.cursor()
                
                # 读取当前重试次数和版本号
                cursor.execute('''
                    SELECT retry_count, version 
                    FROM images 
                    WHERE id = ?
                ''', (image_id,))
                
                row = cursor.fetchone()
                if not row:
                    return False
                
                current_retry_count, current_version = row
                new_retry_count = current_retry_count + 1
                
                # 乐观锁更新
                cursor.execute('''
                    UPDATE images 
                    SET retry_count = ?, version = version + 1, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND version = ?
                ''', (new_retry_count, image_id, current_version))
                
                if cursor.rowcount == 1:
                    conn.commit()
                    logger.debug(f'重试计数更新成功: {image_id} retry_count={new_retry_count}')
                    return True
                else:
                    conn.rollback()
                    if attempt < max_retries:
                        time.sleep(0.01 * (2 ** attempt))
                
        except sqlite3.Error as e:
            logger.error(f'重试计数更新异常: {image_id}, 错误: {e}')
            if attempt == max_retries:
                raise e
            time.sleep(0.05 * (2 ** attempt))
    
    return False
```

### 任务进度统计乐观锁

```python
@staticmethod
def update_task_progress_optimistic(task_id: int, downloaded_delta: int = 0, 
                                   failed_delta: int = 0, max_retries: int = 3) -> bool:
    """乐观锁更新任务进度统计"""
    
    if downloaded_delta == 0 and failed_delta == 0:
        return True  # 无需更新
    
    for attempt in range(max_retries + 1):
        try:
            with get_db_connection() as conn:
                cursor = conn.cursor()
                
                # 读取当前进度和版本号
                cursor.execute('''
                    SELECT downloaded_count, failed_count, version 
                    FROM tasks 
                    WHERE id = ?
                ''', (task_id,))
                
                row = cursor.fetchone()
                if not row:
                    logger.warning(f'任务不存在: {task_id}')
                    return False
                
                current_downloaded, current_failed, current_version = row
                new_downloaded = current_downloaded + downloaded_delta
                new_failed = current_failed + failed_delta
                
                # 乐观锁更新
                cursor.execute('''
                    UPDATE tasks 
                    SET downloaded_count = ?, failed_count = ?, 
                        version = version + 1, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND version = ?
                ''', (new_downloaded, new_failed, task_id, current_version))
                
                if cursor.rowcount == 1:
                    conn.commit()
                    logger.debug(f'任务进度更新成功: task_id={task_id}, downloaded={new_downloaded}, failed={new_failed}')
                    return True
                else:
                    conn.rollback()
                    if attempt < max_retries:
                        # 任务统计冲突较少，使用较短延迟
                        time.sleep(0.005 * (2 ** attempt))
                
        except sqlite3.Error as e:
            logger.error(f'任务进度更新异常: {task_id}, 错误: {e}')
            if attempt == max_retries:
                raise e
            time.sleep(0.02 * (2 ** attempt))
    
    logger.warning(f'任务进度更新重试失败: {task_id}')
    return False
```

### 批量重置操作乐观锁

```python
@staticmethod
def reset_failed_images_optimistic(task_id: int, batch_size: int = 100) -> Dict[str, int]:
    """乐观锁批量重置失败图片状态"""
    
    results = {'reset_count': 0, 'conflict_count': 0, 'error_count': 0}
    
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            
            # 分批获取失败图片
            cursor.execute('''
                SELECT id, version 
                FROM images 
                WHERE task_id = ? AND status = 'failed'
                LIMIT ?
            ''', (task_id, batch_size))
            
            failed_images = cursor.fetchall()
            
            for image_id, version in failed_images:
                try:
                    # 单独执行每个图片的重置，避免整体事务回滚
                    cursor.execute('''
                        UPDATE images 
                        SET status = 'pending', retry_count = 0, 
                            version = version + 1, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ? AND version = ?
                    ''', (image_id, version))
                    
                    if cursor.rowcount == 1:
                        results['reset_count'] += 1
                    else:
                        results['conflict_count'] += 1
                        logger.debug(f'重置时版本冲突: {image_id}')
                        
                except sqlite3.Error as e:
                    results['error_count'] += 1
                    logger.error(f'重置图片异常: {image_id}, 错误: {e}')
            
            conn.commit()
            
    except sqlite3.Error as e:
        logger.error(f'批量重置异常: {task_id}, 错误: {e}')
        results['error_count'] += len(failed_images)
    
    logger.info(f'批量重置完成: 成功{results["reset_count"]}, 冲突{results["conflict_count"]}, 异常{results["error_count"]}')
    return results
```

## 遇到的问题与解决过程

### 问题1：高频冲突导致重试失败率高

**发现场景**：50个并发线程更新同一条记录时，冲突率达到80%，重试3次后仍有30%失败。

**问题分析**：
- 指数退避时间过短，重试间隔不够
- 随机抖动范围太小，多线程仍然同时重试
- 缺少冲突检测，无法动态调整策略

**解决方案**：动态重试策略调整
```python
def calculate_adaptive_delay(attempt: int, conflict_count: int) -> float:
    """根据冲突情况动态计算延迟"""
    base_delay = 0.01 * (2 ** attempt)
    
    # 高冲突情况下增加基础延迟
    if conflict_count > 10:
        base_delay *= 2
    elif conflict_count > 5:
        base_delay *= 1.5
    
    # 增大随机抖动范围
    jitter_range = min(base_delay * 0.3, 0.1)
    jitter = random.uniform(0, jitter_range)
    
    return base_delay + jitter
```

### 问题2：批量操作事务一致性问题

**发现场景**：批量更新时，部分记录成功部分失败，导致事务状态不一致。

**根因分析**：
- SQLite事务中一个UPDATE失败会导致整个事务回滚
- 乐观锁冲突是业务逻辑层面的"失败"，不应该触发事务回滚
- 需要区分系统异常和业务冲突

**解决方案**：细粒度事务控制
```python
def bulk_update_with_fine_grained_transactions(updates):
    results = {'success': [], 'conflicts': [], 'errors': []}
    
    for update in updates:
        try:
            with get_db_connection() as conn:  # 每个更新独立事务
                success = execute_single_update(conn, update)
                if success:
                    results['success'].append(update['image_id'])
                else:
                    results['conflicts'].append(update['image_id'])
        except Exception as e:
            results['errors'].append({'image_id': update['image_id'], 'error': str(e)})
    
    return results
```

### 问题3：版本号溢出风险

**发现场景**：长期运行的系统中，热点记录的version字段可能达到INTEGER上限。

**问题分析**：
- SQLite的INTEGER类型最大值为2^63-1
- 即使每秒更新1000次，也需要数千年才会溢出
- 但在极端场景下仍需要考虑

**解决方案**：版本号重置机制
```python
@staticmethod
def check_and_reset_version_if_needed(table_name: str, threshold: int = 1000000):
    """检查并重置过高的版本号"""
    
    with get_db_connection() as conn:
        cursor = conn.cursor()
        
        # 检查最大版本号
        cursor.execute(f'SELECT MAX(version) FROM {table_name}')
        max_version = cursor.fetchone()[0] or 0
        
        if max_version > threshold:
            logger.warning(f'检测到高版本号: {table_name}, max_version={max_version}')
            
            # 重置所有记录的版本号为1（在维护窗口期执行）
            cursor.execute(f'''
                UPDATE {table_name} 
                SET version = 1, updated_at = CURRENT_TIMESTAMP
            ''')
            
            conn.commit()
            logger.info(f'版本号重置完成: {table_name}')
```

## 可复用经验

### 1. 乐观锁适用场景判断
- **适合**：读多写少、冲突率低(<20%)、对性能要求高的场景
- **不适合**：写密集、高冲突率(>50%)、要求强一致性的场景
- **评估方法**：通过监控冲突率和重试成功率来判断是否适用

### 2. 重试策略设计原则
- **指数退避**：避免重试风暴，给系统缓冲时间
- **随机抖动**：防止多线程同步重试
- **最大重试次数**：避免无限重试消耗资源
- **动态调整**：根据冲突情况自适应调整策略

### 3. 事务边界控制
- **细粒度事务**：每个乐观锁操作使用独立事务
- **冲突与异常分离**：版本冲突不触发事务回滚，系统异常才回滚
- **批量操作容错**：部分失败不影响整体操作继续进行

### 4. 监控与观测
- **冲突率监控**：实时监控版本冲突的频率和分布
- **重试成功率**：评估重试策略的有效性
- **性能指标**：对比乐观锁与悲观锁的性能差异

## 适用场景

1. **高并发下载任务**：多线程同时更新文件下载状态
2. **分布式任务调度**：多个worker同时更新任务执行状态
3. **电商库存管理**：高并发场景下的库存扣减操作
4. **点赞计数系统**：社交媒体中的点赞、评论计数更新
5. **游戏积分系统**：多个模块同时更新用户积分和等级
