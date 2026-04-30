---
title: YouTube-10TB - 内存紧急制动与任务自动恢复
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - 紧急制动
  - 任务恢复
  - GC
  - psutil
  - 周期清理
scenes:
  - 7×24小时运行服务的OOM前最后防线
  - 需要零数据丢失的自动故障恢复
  - 服务器内存爆了任务全丢了能不能自动恢复
pitfalls:
  - 任务状态保存不完整
  - 重启脚本不存在导致卡死
  - 恢复文件JSON损坏
  - 清理过程中新任务写入
related:
  - type: 互补方案
    doc: 项目经验/AI项目/youtube-多维资源监控动态并发
    note: 动态并发是常态调控，本文是极端情况最后防线
capabilities:
  - 内存紧急制动+任务保存+自动恢复
  - 周期性内存清理（12项清理策略）
created: 2025-06-13
complexity: ⭐⭐
---
# YouTube-10TB - 内存紧急制动与任务自动恢复

## 背景与问题

### 业务场景
系统7×24小时运行，长时间运行后内存持续增长（线程池累积、搜索缓存膨胀、任务数据堆积）。动态并发控制只能降低新增负载，无法释放已占用的内存。当内存达到极限时需要最后防线。

### 核心问题
1. **Python内存难以主动释放**：gc.collect()只能回收循环引用，大量对象被线程池引用无法回收
2. **OOM后数据丢失**：如果被操作系统OOM Killer直接杀掉，运行中的任务全部丢失
3. **手动重启不现实**：20台服务器7×24运行，无法人工值守

## 方案设计

### 两层防护体系

```
第一层：MemoryCleaner（周期性清理，缓和内存增长）
  每60秒检查 → 内存>65% → 执行12项清理 → 降低内存

第二层：MemoryEmergencyController（紧急制动，最后防线）
  内存>85% → 保存任务 → 调用重启脚本 → os._exit(0)
  启动时 → 检查恢复文件 → 自动恢复任务
```

## 实现过程

### 1. 内存紧急制动（MemoryEmergencyController）

```python
class MemoryEmergencyController:
    """内存紧急制动控制器"""
    
    _instance = None  # 单例
    
    def __init__(self):
        self.emergency_threshold = Config.MEMORY_EMERGENCY_THRESHOLD  # 85%
        self.auto_restart = Config.MEMORY_EMERGENCY_AUTO_RESTART  # True
        self.recovery_file = 'tasks_recovery.json'
        self._triggered = False  # 防止重复触发
    
    def check_and_trigger(self):
        """检查内存并触发紧急制动"""
        if self._triggered:
            return  # 已触发过，不重复执行
        
        memory = psutil.virtual_memory()
        if memory.percent >= self.emergency_threshold:
            logger.critical(f"内存使用率 {memory.percent}% >= {self.emergency_threshold}%，触发紧急制动!")
            self._triggered = True
            self._execute_emergency_procedure()
    
    def _execute_emergency_procedure(self):
        """执行紧急制动流程"""
        # 第1步：保存所有运行中的任务
        self._save_running_tasks()
        
        # 第2步：调用重启脚本
        if self.auto_restart:
            self._call_emergency_restart_script()
        
        # 第3步：强制退出（不走正常shutdown，避免更多内存分配）
        os._exit(0)
    
    def _save_running_tasks(self):
        """保存运行中的任务到恢复文件"""
        try:
            from utils.task_manager import task_manager
            running_tasks = []
            for task_id, task in task_manager.tasks.items():
                if task.get('status') in ['running', 'pending']:
                    running_tasks.append({
                        'task_id': task_id,
                        'keywords': task.get('keywords', []),
                        'count_per_keyword': task.get('count_per_keyword', 500),
                        'task_type': task.get('task_type', 'enhanced'),
                        'saved_at': datetime.now().isoformat()
                    })
            
            with open(self.recovery_file, 'w') as f:
                json.dump(running_tasks, f, ensure_ascii=False, indent=2)
            
            logger.info(f"已保存 {len(running_tasks)} 个任务到 {self.recovery_file}")
        except Exception as e:
            logger.error(f"保存任务失败: {e}")
    
    def _call_emergency_restart_script(self):
        """调用重启脚本"""
        script_path = os.path.join(os.path.dirname(__file__), '..', 'emergency_restart.sh')
        if os.path.exists(script_path):
            subprocess.Popen(['bash', script_path], start_new_session=True)
        else:
            logger.error(f"重启脚本不存在: {script_path}")
```

### 2. 启动时任务恢复

```python
def recover_tasks_on_startup(self):
    """启动时恢复上次紧急制动保存的任务"""
    if not os.path.exists(self.recovery_file):
        return []
    
    try:
        with open(self.recovery_file, 'r') as f:
            saved_tasks = json.load(f)
        
        logger.info(f"发现 {len(saved_tasks)} 个待恢复任务")
        
        # 恢复后删除文件，避免重复恢复
        os.remove(self.recovery_file)
        
        return saved_tasks  # 返回给TaskManager重新提交
    except json.JSONDecodeError:
        logger.error("恢复文件JSON损坏，跳过恢复")
        os.remove(self.recovery_file)
        return []
```

### 3. 周期性内存清理（MemoryCleaner）

```python
class MemoryCleaner:
    """周期性内存清理器 - 12项清理策略"""
    
    def __init__(self):
        self.interval = Config.MEMORY_CLEANER_INTERVAL  # 60秒
        self.threshold = Config.MEMORY_CLEANER_THRESHOLD  # 65%
    
    def cleanup(self):
        """执行全面内存清理"""
        memory_before = psutil.virtual_memory().percent
        
        # 1. Python GC强制回收
        gc.collect()
        
        # 2. 清理已完成任务数据
        self._cleanup_completed_tasks()
        
        # 3. 清理搜索缓存（内存中的临时搜索结果）
        self._cleanup_search_cache()
        
        # 4. 清理线程池已完成的Future对象
        self._cleanup_thread_pool_futures()
        
        # 5. 清理日志处理器缓冲区
        self._cleanup_log_buffers()
        
        # 6. 清理yt-dlp临时文件
        self._cleanup_ytdlp_temp()
        
        # 7. 清理MySQL连接池中的空闲连接
        self._cleanup_db_connections()
        
        # 8. 清理上传进度文件（已完成的）
        self._cleanup_upload_progress()
        
        # 9. 清理统计数据缓存
        self._cleanup_stats_cache()
        
        # 10. 清理视频过滤器缓存
        self._cleanup_filter_cache()
        
        # 11. 清理任务管理器中过期任务
        self._cleanup_expired_tasks()
        
        # 12. 收缩Python内存（Linux专用）
        self._shrink_memory()
        
        memory_after = psutil.virtual_memory().percent
        logger.info(f"内存清理完成: {memory_before:.1f}% → {memory_after:.1f}%")
    
    def _shrink_memory(self):
        """尝试将释放的内存归还操作系统（Linux libc malloc_trim）"""
        try:
            import ctypes
            libc = ctypes.CDLL("libc.so.6")
            libc.malloc_trim(0)
        except Exception:
            pass  # Windows上不支持，静默忽略
```

### 4. 重启脚本（emergency_restart.sh）

```bash
#!/bin/bash
# emergency_restart.sh - 紧急重启脚本

echo "[$(date)] 内存紧急制动 - 开始重启流程"

# 1. 等待旧进程完全退出
sleep 5

# 2. 清理临时文件
rm -rf output/temp_*
rm -rf logs/*.log.1  # 清理旧日志

# 3. 重新启动应用
cd /path/to/youtube_10TB
nohup python app.py > logs/app.log 2>&1 &

echo "[$(date)] 应用已重启，PID: $!"
```

## 遇到的问题与解决

### 问题1：恢复文件JSON损坏
**现象**：`os._exit(0)` 在 `json.dump` 写入一半时触发，导致JSON文件不完整。
**解决**：先写入临时文件 `.recovery.tmp`，写入完成后用 `os.rename` 原子替换。即使中途退出，旧恢复文件仍然完整。

### 问题2：清理过程中新任务写入
**现象**：MemoryCleaner清理已完成任务时，TaskManager同时在创建新任务，导致ConcurrentModificationError。
**解决**：清理操作加锁 `with task_manager._lock:`，或使用 `list(tasks.items())` 创建快照后再遍历。

### 问题3：gc.collect()效果有限
**现象**：调用gc.collect()后内存几乎没有下降，因为大部分对象被线程池、缓存字典等强引用。
**解决**：gc.collect()只是12项清理中的第1项。真正有效的是清理已完成任务数据（第2项）、线程池Future对象（第4项）和搜索缓存（第3项），这些才是内存大户。

## 可复用经验

### 适用场景
- **7×24运行的后台服务**：爬虫、消息消费者、数据处理管道
- **内存泄漏无法根治时**：Python长时间运行内存碎片化不可避免
- **不能人工值守的服务器集群**：需要自动故障恢复

### 设计要点
1. **两层防护**：周期清理（缓和）+ 紧急制动（兜底），避免单点依赖
2. **保存再退出**：必须先持久化任务状态再exit，否则数据丢失
3. **原子写入**：恢复文件用临时文件+rename，防止写入中途被打断
4. **清理有优先级**：先清大户（已完成任务、线程池Future），再清小户（日志缓冲、临时文件）
5. **`os._exit(0)` 而非 `sys.exit()`**：紧急制动不走正常shutdown流程，避免更多内存分配
