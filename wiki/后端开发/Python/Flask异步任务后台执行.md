# Flask异步任务后台执行

**摘要**：Flask Web应用中需要执行长时间运行的任务，如批量下载、数据处理等，直接在请求处理函数中执行会导致用户界面阻塞：
**标签**：#Flask #异步任务 #后台执行 #线程管理 #Web服务
**创建日期**：2026-04-09
**来源**：项目 Flickr图片下载器

---

## 业务背景

Flask Web应用中需要执行长时间运行的任务，如批量下载、数据处理等，直接在请求处理函数中执行会导致用户界面阻塞：

- **响应超时**：长时间任务导致HTTP请求超时
- **用户体验**：用户无法获得及时的反馈和响应
- **资源占用**：阻塞的请求占用服务器连接资源
- **并发限制**：无法同时处理多个任务请求

业务约束条件：
- 轻量级解决方案，不依赖外部队列服务
- 任务状态可追踪，支持实时进度查询
- 错误处理和日志记录完备
- 支持任务的暂停、恢复和取消操作

## 业务规则与数据设计

### 异步执行模式

**线程池管理**：
```python
# 任务执行配置
ASYNC_TASK_CONFIG = {
    'max_concurrent_tasks': 3,      # 最大并发任务数
    'thread_pool_size': 5,          # 线程池大小
    'task_timeout': 3600,           # 任务超时时间（秒）
    'cleanup_interval': 300         # 清理间隔（秒）
}
```

**任务状态管理**：
```python
# 任务状态枚举
TASK_STATUS = {
    'PENDING': 'pending',       # 等待执行
    'RUNNING': 'running',       # 执行中
    'COMPLETED': 'completed',   # 已完成
    'FAILED': 'failed',        # 执行失败
    'PAUSED': 'paused',        # 已暂停
    'CANCELLED': 'cancelled'    # 已取消
}
```

### 任务队列设计

**内存队列结构**：
```python
# 任务队列管理器
task_queue = {
    'pending_tasks': [],           # 等待执行的任务
    'running_tasks': {},           # 正在执行的任务
    'completed_tasks': {},         # 已完成的任务历史
    'task_threads': {}             # 任务线程映射
}
```

## 完整实现流程

### 1. 任务创建与提交

```
用户发起任务请求
↓
验证任务参数
↓
创建任务记录
↓
加入任务队列
↓
立即返回任务ID
↓
后台线程异步执行
```

### 2. 任务调度与执行

```
任务调度器轮询
↓
检查并发数限制
↓
从队列获取待执行任务
↓
分配线程执行任务
↓
更新任务状态
↓
处理执行结果
```

### 3. 状态查询与控制

```
客户端查询任务状态
↓
从任务管理器获取状态
↓
返回进度和结果信息
↓
处理用户控制操作（暂停/恢复/取消）
```

## 关键代码实现

### 异步任务管理器

```python
import threading
import asyncio
import time
from typing import Dict, Any, Callable, Optional
from concurrent.futures import ThreadPoolExecutor
from flask import current_app

class AsyncTaskManager:
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._initialized = True
        self.max_concurrent_tasks = 3
        self.thread_pool = ThreadPoolExecutor(max_workers=5)
        self.running_tasks = {}
        self.task_results = {}
        self.task_lock = threading.Lock()
        
        logger.info('异步任务管理器初始化完成')
    
    def submit_task(self, task_func: Callable, task_args: tuple = (), 
                   task_kwargs: dict = None, task_id: str = None) -> str:
        """提交异步任务"""
        if task_kwargs is None:
            task_kwargs = {}
        
        if task_id is None:
            task_id = f"task_{int(time.time() * 1000)}"
        
        with self.task_lock:
            # 检查并发任务数限制
            if len(self.running_tasks) >= self.max_concurrent_tasks:
                raise RuntimeError(f'超出最大并发任务数限制: {self.max_concurrent_tasks}')
            
            # 创建任务信息
            task_info = {
                'id': task_id,
                'status': 'pending',
                'start_time': None,
                'end_time': None,
                'progress': 0,
                'result': None,
                'error': None,
                'created_at': time.time()
            }
            
            self.running_tasks[task_id] = task_info
        
        # 提交任务到线程池
        future = self.thread_pool.submit(self._execute_task, task_id, task_func, task_args, task_kwargs)
        
        # 保存Future对象用于取消操作
        self.running_tasks[task_id]['future'] = future
        
        logger.info(f'任务已提交: {task_id}')
        return task_id
    
    def _execute_task(self, task_id: str, task_func: Callable, args: tuple, kwargs: dict):
        """执行具体任务"""
        try:
            # 更新任务状态
            with self.task_lock:
                if task_id not in self.running_tasks:
                    return  # 任务已被取消
                
                self.running_tasks[task_id].update({
                    'status': 'running',
                    'start_time': time.time()
                })
            
            logger.info(f'开始执行任务: {task_id}')
            
            # 执行任务函数
            result = task_func(task_id, *args, **kwargs)
            
            # 任务成功完成
            with self.task_lock:
                if task_id in self.running_tasks:
                    self.running_tasks[task_id].update({
                        'status': 'completed',
                        'end_time': time.time(),
                        'progress': 100,
                        'result': result
                    })
            
            logger.info(f'任务执行完成: {task_id}')
            
        except Exception as e:
            # 任务执行失败
            logger.error(f'任务执行失败: {task_id}, 错误: {e}')
            
            with self.task_lock:
                if task_id in self.running_tasks:
                    self.running_tasks[task_id].update({
                        'status': 'failed',
                        'end_time': time.time(),
                        'error': str(e)
                    })
    
    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        """获取任务状态"""
        with self.task_lock:
            task_info = self.running_tasks.get(task_id)
            if task_info:
                # 返回任务信息副本，避免并发修改
                return task_info.copy()
        
        # 检查历史结果
        return self.task_results.get(task_id)
    
    def cancel_task(self, task_id: str) -> bool:
        """取消任务"""
        with self.task_lock:
            if task_id not in self.running_tasks:
                return False
            
            task_info = self.running_tasks[task_id]
            
            # 尝试取消Future
            future = task_info.get('future')
            if future and future.cancel():
                task_info.update({
                    'status': 'cancelled',
                    'end_time': time.time()
                })
                logger.info(f'任务已取消: {task_id}')
                return True
            
            # 如果任务已开始执行，标记为取消状态
            if task_info['status'] == 'running':
                task_info['status'] = 'cancelled'
                logger.info(f'任务标记为取消: {task_id}')
                return True
        
        return False
    
    def cleanup_completed_tasks(self, max_age_seconds: int = 3600):
        """清理已完成的任务"""
        current_time = time.time()
        completed_tasks = []
        
        with self.task_lock:
            for task_id, task_info in list(self.running_tasks.items()):
                if task_info['status'] in ['completed', 'failed', 'cancelled']:
                    task_age = current_time - task_info.get('end_time', current_time)
                    if task_age > max_age_seconds:
                        completed_tasks.append(task_id)
                        # 移到历史记录
                        self.task_results[task_id] = task_info
                        del self.running_tasks[task_id]
        
        if completed_tasks:
            logger.info(f'清理已完成任务: {len(completed_tasks)}个')
    
    def get_task_statistics(self) -> Dict[str, int]:
        """获取任务统计信息"""
        stats = {'pending': 0, 'running': 0, 'completed': 0, 'failed': 0, 'cancelled': 0}
        
        with self.task_lock:
            for task_info in self.running_tasks.values():
                status = task_info['status']
                if status in stats:
                    stats[status] += 1
        
        return stats
```

### Flask路由集成

```python
from flask import Blueprint, request, jsonify
from core.task_executor import TaskExecutor

api_bp = Blueprint('async_api', __name__)
task_manager = AsyncTaskManager()

@api_bp.route('/tasks', methods=['POST'])
def create_task():
    """创建新的下载任务"""
    try:
        data = request.get_json()
        
        # 验证必要参数
        required_fields = ['task_type', 'source_url']
        for field in required_fields:
            if field not in data:
                return jsonify({'error': f'缺少必要字段: {field}'}), 400
        
        # 创建任务记录
        task_id = Task.create(**data)
        
        # 提交异步执行任务
        async_task_id = task_manager.submit_task(
            task_func=execute_download_task,
            task_args=(task_id,),
            task_id=f'download_{task_id}'
        )
        
        return jsonify({
            'task_id': task_id,
            'async_task_id': async_task_id,
            'status': 'submitted',
            'message': '任务已提交，正在后台执行'
        }), 201
        
    except Exception as e:
        logger.error(f'创建任务失败: {e}')
        return jsonify({'error': str(e)}), 500

@api_bp.route('/tasks/<int:task_id>/status', methods=['GET'])
def get_task_status(task_id):
    """获取任务状态"""
    try:
        # 获取数据库中的任务信息
        task = Task.get_by_id(task_id)
        if not task:
            return jsonify({'error': '任务不存在'}), 404
        
        # 获取异步执行状态
        async_task_id = f'download_{task_id}'
        async_status = task_manager.get_task_status(async_task_id)
        
        # 合并状态信息
        response = {
            'task_id': task_id,
            'database_status': task['status'],
            'async_status': async_status['status'] if async_status else 'unknown',
            'progress': {
                'total_count': task['total_count'],
                'downloaded_count': task['downloaded_count'],
                'failed_count': task['failed_count'],
                'current_page': task['current_page']
            },
            'created_at': task['created_at'],
            'updated_at': task['updated_at']
        }
        
        if async_status:
            response['execution_time'] = async_status.get('end_time', time.time()) - async_status.get('start_time', time.time())
            if async_status.get('error'):
                response['error'] = async_status['error']
        
        return jsonify(response)
        
    except Exception as e:
        logger.error(f'获取任务状态失败: {e}')
        return jsonify({'error': str(e)}), 500

@api_bp.route('/tasks/<int:task_id>/control', methods=['POST'])
def control_task(task_id):
    """控制任务执行（暂停/恢复/取消）"""
    try:
        data = request.get_json()
        action = data.get('action')
        
        if action not in ['pause', 'resume', 'cancel']:
            return jsonify({'error': '无效的控制操作'}), 400
        
        task = Task.get_by_id(task_id)
        if not task:
            return jsonify({'error': '任务不存在'}), 404
        
        async_task_id = f'download_{task_id}'
        
        if action == 'pause':
            Task.update_status(task_id, 'paused')
            return jsonify({'message': '任务已暂停'})
            
        elif action == 'resume':
            if task['status'] == 'paused':
                # 重新提交任务
                new_async_id = task_manager.submit_task(
                    task_func=execute_download_task,
                    task_args=(task_id,),
                    task_id=async_task_id
                )
                return jsonify({'message': '任务已恢复', 'async_task_id': new_async_id})
            else:
                return jsonify({'error': '任务不在暂停状态'}), 400
                
        elif action == 'cancel':
            # 取消异步任务
            cancelled = task_manager.cancel_task(async_task_id)
            if cancelled:
                Task.update_status(task_id, 'cancelled')
                return jsonify({'message': '任务已取消'})
            else:
                return jsonify({'error': '无法取消任务'}), 400
        
    except Exception as e:
        logger.error(f'控制任务失败: {e}')
        return jsonify({'error': str(e)}), 500

@api_bp.route('/tasks/statistics', methods=['GET'])
def get_task_statistics():
    """获取任务统计信息"""
    try:
        # 数据库统计
        db_stats = Task.get_statistics()
        
        # 异步任务统计
        async_stats = task_manager.get_task_statistics()
        
        return jsonify({
            'database_tasks': db_stats,
            'async_tasks': async_stats,
            'timestamp': time.time()
        })
        
    except Exception as e:
        logger.error(f'获取统计信息失败: {e}')
        return jsonify({'error': str(e)}), 500
```

### 任务执行函数

```python
def execute_download_task(async_task_id: str, task_id: int) -> Dict[str, Any]:
    """异步执行下载任务"""
    try:
        logger.info(f'开始执行下载任务: {task_id}')
        
        # 创建任务执行器
        executor = TaskExecutor()
        
        # 执行任务
        success = asyncio.run(executor.execute(task_id))
        
        # 获取最终统计
        task = Task.get_by_id(task_id)
        result = {
            'task_id': task_id,
            'success': success,
            'final_status': task['status'] if task else 'unknown',
            'downloaded_count': task['downloaded_count'] if task else 0,
            'failed_count': task['failed_count'] if task else 0,
            'total_count': task['total_count'] if task else 0
        }
        
        logger.info(f'任务执行完成: {task_id}, 结果: {result}')
        return result
        
    except Exception as e:
        logger.error(f'任务执行异常: {task_id}, 错误: {e}')
        raise e

def is_task_cancelled(async_task_id: str) -> bool:
    """检查任务是否被取消"""
    task_manager = AsyncTaskManager()
    status = task_manager.get_task_status(async_task_id)
    return status and status.get('status') == 'cancelled'
```

### 定期清理任务

```python
import atexit
from threading import Timer

class TaskCleanupScheduler:
    def __init__(self, interval=300):  # 5分钟清理一次
        self.interval = interval
        self.timer = None
        self.task_manager = AsyncTaskManager()
        
    def start(self):
        """启动定期清理"""
        self._schedule_cleanup()
        atexit.register(self.stop)
        logger.info(f'任务清理调度器已启动，间隔: {self.interval}秒')
    
    def stop(self):
        """停止定期清理"""
        if self.timer:
            self.timer.cancel()
        logger.info('任务清理调度器已停止')
    
    def _schedule_cleanup(self):
        """调度下一次清理"""
        self._cleanup()
        self.timer = Timer(self.interval, self._schedule_cleanup)
        self.timer.daemon = True
        self.timer.start()
    
    def _cleanup(self):
        """执行清理操作"""
        try:
            self.task_manager.cleanup_completed_tasks(max_age_seconds=3600)
        except Exception as e:
            logger.error(f'任务清理失败: {e}')

# Flask应用初始化时启动清理调度器
def init_app(app):
    """初始化应用"""
    cleanup_scheduler = TaskCleanupScheduler()
    cleanup_scheduler.start()
    
    app.teardown_appcontext(lambda error: None)
```

## 遇到的问题与解决过程

### 问题1：任务状态同步不及时

**发现场景**：用户查询任务状态时，数据库状态与实际执行状态不一致。

**问题分析**：
- 异步任务状态更新与数据库状态更新不同步
- 任务管理器中的状态与业务逻辑中的状态各自维护
- 用户看到的状态可能滞后于实际状态

**解决方案**：双层状态管理
```python
# 返回组合状态信息
response = {
    'database_status': task['status'],          # 业务状态
    'async_status': async_status['status'],     # 执行状态
    'effective_status': self._get_effective_status(task['status'], async_status['status'])
}

def _get_effective_status(self, db_status, async_status):
    """计算有效状态"""
    if async_status in ['running', 'pending']:
        return async_status
    elif async_status in ['completed', 'failed']:
        return async_status
    else:
        return db_status
```

### 问题2：线程池资源泄露

**发现场景**：长时间运行后，系统线程数不断增长，最终导致资源耗尽。

**根因分析**：
- ThreadPoolExecutor未正确关闭
- 任务线程在异常情况下可能没有正常清理
- 缺少应用关闭时的资源清理机制

**解决方案**：资源生命周期管理
```python
def cleanup_resources(self):
    """清理资源"""
    try:
        # 等待所有任务完成或超时
        self.thread_pool.shutdown(wait=True, timeout=30)
        logger.info('线程池已关闭')
    except Exception as e:
        logger.error(f'线程池清理异常: {e}')

# Flask应用关闭时调用
@atexit.register
def cleanup_on_exit():
    task_manager = AsyncTaskManager()
    task_manager.cleanup_resources()
```

### 问题3：任务取消不够及时

**发现场景**：用户点击取消后，任务仍然继续执行一段时间才停止。

**问题分析**：
- Future.cancel()只能取消未开始的任务
- 已经运行的任务需要内部检查取消状态
- 业务逻辑中缺少取消检查点

**解决方案**：协作式取消机制
```python
# 在任务执行的关键点检查取消状态
def _streaming_download(self, task):
    while True:
        # 检查任务是否被取消
        if is_task_cancelled(f'download_{task["id"]}'):
            logger.info(f'任务被取消，停止执行: {task["id"]}')
            break
        
        # 执行下载逻辑
        # ...
        
        # 每批次后再次检查
        if processed % 10 == 0:
            if is_task_cancelled(f'download_{task["id"]}'):
                break
```

## 可复用经验

### 1. 异步任务的轻量级实现
在不依赖外部消息队列的情况下实现异步任务：
- 使用ThreadPoolExecutor管理线程池
- 内存队列存储任务状态
- 定期清理完成的任务避免内存泄露

### 2. 状态管理的双层设计
区分执行状态和业务状态：
- 执行状态：任务在线程池中的状态
- 业务状态：任务在业务逻辑中的状态
- 有效状态：综合两者得出的最终状态

### 3. 协作式任务取消
实现可响应的任务取消机制：
- 在任务执行的关键节点检查取消状态
- 使用轻量级的状态检查而非重量级的线程中断
- 提供快速响应的用户体验

### 4. 资源生命周期管理
确保系统资源的正确释放：
- 应用启动时初始化资源
- 运行时定期清理过期资源
- 应用关闭时完整释放资源

## 适用场景

1. **中小型Web应用**：不需要复杂消息队列的简单异步任务需求
2. **批处理任务**：文件处理、数据导入导出、报表生成等
3. **长时间计算**：图像处理、数据分析、机器学习推理等
4. **外部API调用**：第三方服务集成、数据同步等耗时操作
5. **用户交互优化**：提升Web界面响应速度的后台任务处理

## 相关页面

