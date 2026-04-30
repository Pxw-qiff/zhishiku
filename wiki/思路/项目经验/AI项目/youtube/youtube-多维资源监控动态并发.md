---
title: YouTube-10TB - 多维资源监控与动态并发控制
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - 动态并发
  - 信号量
  - 单例模式
  - psutil
  - 防震荡
  - 资源监控
scenes:
  - 7×24小时高并发服务的资源自适应保护
  - 服务器内存磁盘有限需要动态调整负载
  - 系统跑着跑着内存满了就崩了能不能自己调
pitfalls:
  - 并发频繁震荡
  - 冷却期设置不当
  - 内存磁盘阈值误判
  - 槽位释放遗漏导致死锁
related:
  - type: 上下游
    doc: 项目经验/AI项目/youtube-内存紧急制动任务恢复
    note: 本文是常态资源调控，对方是极端情况下的最后防线
  - type: 互补方案
    doc: 项目经验/AI项目/youtube-异步上传队列批量写入
    note: 上传槽位由本文的DynamicSlotManager控制
capabilities:
  - 内存/磁盘双维度动态并发调整
  - 信号量运行时动态扩缩容
  - 防震荡冷却期机制
created: 2025-06-13
complexity: ⭐⭐⭐
---
# YouTube-10TB - 多维资源监控与动态并发控制

## 背景与问题

### 业务场景
系统在20台服务器上7×24小时运行，每台同时下载+上传大量视频文件。不同服务器配置不同（2GB~64GB内存），不同时段负载差异大。固定并发数要么浪费资源、要么导致OOM。

### 核心问题
1. **内存维度**：大量视频元数据+线程池+缓存占用内存，并发太高会OOM
2. **磁盘维度**：下载速度>上传速度时，本地磁盘快速填满，磁盘满后写入失败
3. **并发震荡**：资源使用率在阈值附近波动时，并发数频繁上下跳动

## 方案设计

### 双控制器架构

```
                    ┌─────────────────────────┐
                    │    DynamicConcurrency    │  内存维度
                    │      Controller          │  调整：下载+上传并发
                    │  (75%警告/88%危险/60%恢复) │
                    └────────────┬────────────┘
                                 │
  ┌──────────────────────────────┼──────────────────────────────┐
  │                              │                              │
  ▼                              ▼                              ▼
下载并发                      上传并发                    DynamicSlotManager
(Semaphore)                 (Semaphore)                  (运行时动态信号量)
  ▲                                                          
  │                                                          
  ┌─────────────────────────┐                               
  │  DynamicDiskConcurrency │  磁盘维度                    
  │      Controller         │  仅调整：下载并发            
  │ (85%警告/92%危险/70%恢复)│                              
  └─────────────────────────┘                               
```

### 关键设计决策
- **内存控制器**调整下载+上传两种并发
- **磁盘控制器**仅调整下载并发（上传反而能释放磁盘空间，不应降低）
- 两个控制器独立运行，取最严格的限制生效

## 实现过程

### 1. 内存维度并发控制

```python
# dynamic_concurrency_controller.py
class DynamicConcurrencyController:
    """根据内存使用率动态调整下载和上传并发数"""
    
    _instance = None  # 单例模式
    
    def __init__(self):
        # 三级阈值配置
        self.warning_threshold = 75.0    # 内存75%→降低并发
        self.critical_threshold = 88.0   # 内存88%→最小并发
        self.recovery_threshold = 60.0   # 内存60%→恢复并发
        
        # 防震荡配置
        self.upgrade_delay = 300   # 并发提升延迟5分钟
        self.downgrade_delay = 0   # 并发降低立即生效
        
        # DynamicSlotManager 管理运行时信号量
        self.download_slot_manager = DynamicSlotManager("download", initial_slots)
        self.upload_slot_manager = DynamicSlotManager("upload", initial_slots)
    
    def adjust_concurrency(self, memory_percent):
        """根据内存使用率调整并发"""
        new_level = self._calculate_level(memory_percent)
        
        if new_level > self.current_level:
            # 降级：立即生效（downgrade_delay=0）
            self._apply_downgrade(new_level)
        elif new_level < self.current_level:
            # 升级：延迟5分钟（防震荡）
            if time.time() - self.last_downgrade_time > self.upgrade_delay:
                self._apply_upgrade(new_level)
```

### 2. 磁盘维度并发控制

```python
# dynamic_disk_concurrency_controller.py
class DynamicDiskConcurrencyController:
    """根据磁盘使用率动态调整下载并发数（不影响上传）"""
    
    def __init__(self):
        self.warning_threshold = 85.0     # 磁盘85%→下载降至2并发
        self.critical_threshold = 92.0    # 磁盘92%→下载降至1并发
        self.recovery_threshold = 70.0    # 磁盘70%→恢复原始并发
        
        # 防震荡
        self.upgrade_delay = 300   # 5分钟冷却
        self.downgrade_delay = 0   # 立即降级
        self.adjustment_cooldown = 10.0  # 调整间隔至少10秒
    
    def adjust_concurrency(self, disk_percent):
        """仅调整下载并发，上传不受影响"""
        if disk_percent >= 92.0:
            return {'download_concurrent': 1}   # 危险：保留1个
        elif disk_percent >= 85.0:
            return {'download_concurrent': 2}   # 警告：降至2个
        elif disk_percent <= 70.0:
            return {'download_concurrent': self.original}  # 恢复
```

### 3. DynamicSlotManager（运行时信号量）

核心难点：Python标准库的 `threading.Semaphore` 不支持运行时修改容量。自研 `DynamicSlotManager` 解决：

```python
class DynamicSlotManager:
    """支持运行时动态调整容量的信号量"""
    
    def __init__(self, name, initial_slots):
        self.name = name
        self.max_slots = initial_slots
        self.current_slots = initial_slots
        self._semaphore = threading.Semaphore(initial_slots)
        self._lock = threading.Lock()
    
    def acquire(self, timeout=None):
        """获取槽位（阻塞等待）"""
        return self._semaphore.acquire(timeout=timeout)
    
    def release(self):
        """释放槽位"""
        self._semaphore.release()
    
    def resize(self, new_size):
        """运行时调整容量（核心方法）"""
        with self._lock:
            diff = new_size - self.max_slots
            if diff > 0:
                # 扩容：释放额外信号量
                for _ in range(diff):
                    self._semaphore.release()
            elif diff < 0:
                # 缩容：获取多余信号量（非阻塞，尽力而为）
                for _ in range(-diff):
                    acquired = self._semaphore.acquire(blocking=False)
                    if not acquired:
                        break  # 有线程占用，等自然释放
            self.max_slots = new_size
```

### 4. 防震荡机制

```
内存使用率在75%附近波动时：
  74% → 恢复全速(10并发)
  76% → 降低到2并发
  74% → 恢复全速(10并发)   ← 频繁切换！
  76% → 降低到2并发
  
解决方案：
  降级：立即生效（CONCURRENCY_DOWNGRADE_DELAY=0）
  升级：延迟5分钟（CONCURRENCY_UPGRADE_DELAY=300）
  
  74% → 想升级，但距上次降级不到5分钟，保持2并发
  74% → 5分钟后仍低于阈值，确认升级到10并发
```

## 遇到的问题与解决

### 问题1：槽位释放遗漏导致死锁
**现象**：上传任务异常退出后未释放槽位，槽位逐渐被耗尽，新任务永久等待。
**解决**：在 `_process_upload_task` 中使用 `try-finally` 确保槽位释放：
```python
def _process_upload_task(self, task):
    slot_acquired = False
    try:
        slot_acquired = self.dynamic_controller.acquire_upload_slot(timeout=None)
        # 执行上传...
    finally:
        if slot_acquired:
            self.dynamic_controller.release_upload_slot()  # 必定释放
```

### 问题2：缩容时信号量获取失败
**现象**：缩容时尝试 `acquire` 回收信号量，但所有槽位都被线程占用，无法回收。
**解决**：缩容采用"尽力而为"策略，用 `blocking=False` 非阻塞获取。未回收的槽位等线程自然释放后，新的 `max_slots` 上限会阻止新线程获取。

### 问题3：磁盘控制器和内存控制器冲突
**现象**：内存控制器允许8并发，但磁盘控制器只允许2并发，实际生效哪个？
**解决**：两个控制器独立设置信号量，下载任务需要同时获取两个控制器的槽位，取最严格限制自然生效。

## 可复用经验

### 适用场景
- **长时间运行的高并发服务**：Web服务器、消息队列消费者、爬虫系统
- **资源受限环境**：云服务器按量计费、共享主机、边缘设备
- **多维度资源管理**：CPU+内存+磁盘+网络任意组合监控

### 核心模式
```
多维度监控 → 独立控制器 → 统一信号量 → 防震荡保护
  psutil        per-dimension    DynamicSlot    upgrade_delay
```

### 设计要点
1. **降级立即、升级延迟**：保护优先，避免资源紧张时来回切换
2. **控制器独立**：每个维度独立判断，取最严格限制，互不干扰
3. **DynamicSlotManager**：标准信号量不支持运行时扩缩容，需要自研
4. **配置驱动**：所有阈值通过环境变量配置，不同机器可差异化部署
