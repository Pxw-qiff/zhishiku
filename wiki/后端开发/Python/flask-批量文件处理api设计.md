# Flask批量文件处理API设计

**摘要**：> Web界面与批量处理引擎解耦设计，通过RESTful API实现异步任务状态跟踪
**标签**：#Flask #批量处理 #异步任务 #RESTful API
**创建日期**：2026-04-09
**来源**：项目 audio-check-two

---

# Flask批量文件处理API设计

> Web界面与批量处理引擎解耦设计，通过RESTful API实现异步任务状态跟踪

## 业务背景

音频检测系统需要支持两种处理模式：
- **单文件检测**：用户上传文件立即检测，同步返回结果
- **批量处理**：扫描目录中大量文件，异步处理，实时跟踪进度

**核心挑战**：
- Web请求超时限制与长时间处理任务的矛盾
- 用户需要实时了解批量任务的进度和状态
- 处理过程中的错误需要及时反馈给前端

## 业务规则与数据设计

### API设计原则

1. **同步vs异步分离**：单文件同步，批量异步
2. **状态机清晰**：任务状态转换路径明确
3. **错误分级**：区分系统错误和业务错误
4. **进度透明**：实时展示处理进度和速率

### 批量任务状态流转

```
idle → starting → running → stopping → stopped
  ↓                ↓           ↓
error ←─────────── error ←── error
```

**状态说明**：
- `idle`：系统空闲，可以启动新任务
- `starting`：正在初始化（扫描文件、启动消费者）
- `running`：正在处理文件
- `stopping`：正在停止（等待当前任务完成）
- `stopped`：已停止
- `error`：发生错误

### 核心数据结构

```python
# 任务状态响应
class TaskStatusResponse:
    status: str           # 任务状态
    total_files: int      # 总文件数
    processed_files: int  # 已处理文件数
    failed_files: int     # 失败文件数
    current_file: str     # 当前处理文件
    processing_rate: float # 处理速率(文件/分钟)
    estimated_time: int   # 预计完成时间(秒)
    error_message: str    # 错误信息

# 文件上传响应
class UploadResponse:
    success: bool
    file_id: str         # 文件标识
    is_valid: bool       # 检测结果
    detection_result: dict # 详细结果
    error_message: str   # 错误信息
```

## 完整实现流程

### 步骤1：单文件检测API

**同步处理，立即返回结果**：

```python
@app.route('/upload', methods=['POST'])
def upload_file():
    """单文件上传检测接口"""
    try:
        # 1. 文件验证
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': '未选择文件'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'success': False, 'error': '文件名为空'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'success': False, 'error': '不支持的文件格式'}), 400
        
        # 2. 保存文件
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        unique_filename = f"{timestamp}_{filename}"
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        file.save(file_path)
        
        logger.info(f"文件已上传: {file_path}")
        
        # 3. 执行检测
        detection_service = DetectionService()
        is_valid, result, audio_path, segments = detection_service.detect(
            input_file=file_path,
            verbose=False
        )
        
        # 4. 构造响应
        response_data = {
            'success': True,
            'file_id': unique_filename,
            'filename': filename,
            'is_valid': is_valid,
            'detection_result': {
                'max_gap': result.max_gap,
                'threshold': result.threshold,
                'total_gaps': result.total_gaps,
                'reason': result.reason if not is_valid else None
            }
        }
        
        logger.info(f"检测完成: {filename} -> {'合格' if is_valid else '不合格'}")
        return jsonify(response_data)
        
    except Exception as e:
        logger.error(f"文件检测失败: {e}", exc_info=True)
        return jsonify({
            'success': False,
            'error': f'检测失败: {str(e)}'
        }), 500
    finally:
        # 清理上传的临时文件
        try:
            if 'file_path' in locals() and os.path.exists(file_path):
                os.remove(file_path)
                logger.debug(f"已清理临时文件: {file_path}")
        except Exception as e:
            logger.warning(f"清理临时文件失败: {e}")
```

### 步骤2：批量任务控制API

**异步任务生命周期管理**：

```python
# 全局任务管理器
batch_processor = None
task_status = {
    'status': 'idle',
    'total_files': 0,
    'processed_files': 0,
    'failed_files': 0,
    'current_file': '',
    'start_time': None,
    'error_message': ''
}

@app.route('/api/batch/start', methods=['POST'])
def start_batch_processing():
    """启动批量处理任务"""
    global batch_processor, task_status
    
    try:
        # 1. 检查当前状态
        if task_status['status'] not in ['idle', 'stopped', 'error']:
            return jsonify({
                'success': False,
                'error': f"当前状态为 {task_status['status']}，无法启动新任务"
            }), 400
        
        # 2. 获取参数
        data = request.get_json() or {}
        scan_directory = data.get('scan_directory', Config.get('batch_scan.base_path'))
        scan_days = data.get('scan_days', Config.get('batch_scan.scan_days', 1))
        max_workers = data.get('max_workers', Config.get('batch_scan.consumer.max_workers', 3))
        
        # 3. 验证目录
        if not os.path.exists(scan_directory):
            return jsonify({
                'success': False,
                'error': f'扫描目录不存在: {scan_directory}'
            }), 400
        
        # 4. 更新状态
        task_status.update({
            'status': 'starting',
            'total_files': 0,
            'processed_files': 0,
            'failed_files': 0,
            'current_file': '',
            'start_time': time.time(),
            'error_message': ''
        })
        
        # 5. 启动批量处理器
        def start_processor():
            global batch_processor, task_status
            try:
                from src.batch.api import BatchProcessor
                batch_processor = BatchProcessor()
                
                # 设置任务状态回调
                def on_status_update(status_info):
                    task_status.update(status_info)
                
                batch_processor.set_status_callback(on_status_update)
                
                # 启动处理
                batch_processor.start(
                    scan_directory=scan_directory,
                    scan_days=scan_days,
                    max_workers=max_workers
                )
                
            except Exception as e:
                logger.error(f"批量处理启动失败: {e}", exc_info=True)
                task_status.update({
                    'status': 'error',
                    'error_message': str(e)
                })
        
        # 异步启动
        threading.Thread(target=start_processor, daemon=True).start()
        
        return jsonify({
            'success': True,
            'message': '批量处理任务已启动',
            'config': {
                'scan_directory': scan_directory,
                'scan_days': scan_days,
                'max_workers': max_workers
            }
        })
        
    except Exception as e:
        logger.error(f"启动批量处理失败: {e}", exc_info=True)
        task_status.update({
            'status': 'error',
            'error_message': str(e)
        })
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/batch/stop', methods=['POST'])
def stop_batch_processing():
    """停止批量处理任务"""
    global batch_processor, task_status
    
    try:
        if task_status['status'] not in ['running', 'starting']:
            return jsonify({
                'success': False,
                'error': f"当前状态为 {task_status['status']}，无法停止"
            }), 400
        
        # 更新状态
        task_status.update({
            'status': 'stopping',
            'error_message': ''
        })
        
        # 异步停止处理器
        def stop_processor():
            global batch_processor, task_status
            try:
                if batch_processor:
                    batch_processor.stop()
                    batch_processor = None
                
                task_status['status'] = 'stopped'
                logger.info("批量处理任务已停止")
                
            except Exception as e:
                logger.error(f"停止批量处理失败: {e}", exc_info=True)
                task_status.update({
                    'status': 'error', 
                    'error_message': str(e)
                })
        
        threading.Thread(target=stop_processor, daemon=True).start()
        
        return jsonify({
            'success': True,
            'message': '正在停止批量处理任务...'
        })
        
    except Exception as e:
        logger.error(f"停止批量处理失败: {e}", exc_info=True)
        return jsonify({'success': False, 'error': str(e)}), 500
```

### 步骤3：状态查询API

**实时进度跟踪**：

```python
@app.route('/api/status', methods=['GET'])
def get_system_status():
    """获取系统状态和批量处理进度"""
    global task_status
    
    try:
        # 计算处理速率和预估时间
        current_time = time.time()
        processing_rate = 0.0
        estimated_time = 0
        
        if (task_status['status'] == 'running' and 
            task_status['start_time'] and 
            task_status['processed_files'] > 0):
            
            elapsed_time = current_time - task_status['start_time']
            processing_rate = (task_status['processed_files'] / elapsed_time) * 60  # 文件/分钟
            
            remaining_files = task_status['total_files'] - task_status['processed_files']
            if processing_rate > 0:
                estimated_time = int((remaining_files / processing_rate) * 60)  # 秒
        
        # 构造响应
        response = {
            'system_status': 'running',
            'batch_task': {
                **task_status,
                'processing_rate': round(processing_rate, 2),
                'estimated_time': estimated_time,
                'progress_percentage': (
                    (task_status['processed_files'] / task_status['total_files'] * 100)
                    if task_status['total_files'] > 0 else 0
                )
            }
        }
        
        return jsonify(response)
        
    except Exception as e:
        logger.error(f"获取状态失败: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/logs', methods=['GET'])
def get_recent_logs():
    """获取最近的处理日志"""
    try:
        # 参数处理
        lines = request.args.get('lines', 50, type=int)
        level = request.args.get('level', 'INFO')
        
        # 读取日志文件
        log_file = 'logs/batch_processing.log'
        if not os.path.exists(log_file):
            return jsonify({'logs': []})
        
        # 读取最后N行
        with open(log_file, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()
            recent_lines = all_lines[-lines:] if len(all_lines) > lines else all_lines
        
        # 过滤日志级别
        filtered_logs = []
        for line in recent_lines:
            line = line.strip()
            if line and (level == 'ALL' or level in line):
                filtered_logs.append(line)
        
        return jsonify({'logs': filtered_logs})
        
    except Exception as e:
        logger.error(f"获取日志失败: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500
```

### 步骤4：前端集成接口

**JavaScript轮询和状态展示**：

```javascript
// 批量处理状态管理
class BatchProcessingManager {
    constructor() {
        this.statusInterval = null;
        this.isPolling = false;
    }
    
    // 启动批量处理
    async startBatchProcessing(config) {
        try {
            const response = await fetch('/api/batch/start', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(config)
            });
            
            const result = await response.json();
            if (result.success) {
                this.startStatusPolling();
                this.updateUI('starting', '正在启动批量处理...');
            } else {
                this.showError(result.error);
            }
            
            return result;
        } catch (error) {
            this.showError(`启动失败: ${error.message}`);
            throw error;
        }
    }
    
    // 停止批量处理
    async stopBatchProcessing() {
        try {
            const response = await fetch('/api/batch/stop', {
                method: 'POST'
            });
            
            const result = await response.json();
            if (result.success) {
                this.updateUI('stopping', '正在停止批量处理...');
            } else {
                this.showError(result.error);
            }
            
            return result;
        } catch (error) {
            this.showError(`停止失败: ${error.message}`);
            throw error;
        }
    }
    
    // 开始状态轮询
    startStatusPolling() {
        if (this.isPolling) return;
        
        this.isPolling = true;
        this.statusInterval = setInterval(async () => {
            try {
                const response = await fetch('/api/status');
                const data = await response.json();
                this.updateBatchStatus(data.batch_task);
            } catch (error) {
                console.error('获取状态失败:', error);
            }
        }, 2000); // 每2秒查询一次
    }
    
    // 停止状态轮询
    stopStatusPolling() {
        if (this.statusInterval) {
            clearInterval(this.statusInterval);
            this.statusInterval = null;
        }
        this.isPolling = false;
    }
    
    // 更新批量处理状态
    updateBatchStatus(taskStatus) {
        const statusElement = document.getElementById('batch-status');
        const progressElement = document.getElementById('progress-bar');
        const detailsElement = document.getElementById('batch-details');
        
        // 更新状态显示
        if (statusElement) {
            statusElement.textContent = this.getStatusText(taskStatus.status);
            statusElement.className = `status ${taskStatus.status}`;
        }
        
        // 更新进度条
        if (progressElement) {
            const percentage = taskStatus.progress_percentage || 0;
            progressElement.style.width = `${percentage}%`;
            progressElement.textContent = `${Math.round(percentage)}%`;
        }
        
        // 更新详细信息
        if (detailsElement) {
            detailsElement.innerHTML = `
                <div>总文件数: ${taskStatus.total_files}</div>
                <div>已处理: ${taskStatus.processed_files}</div>
                <div>失败: ${taskStatus.failed_files}</div>
                <div>当前文件: ${taskStatus.current_file || '无'}</div>
                <div>处理速率: ${taskStatus.processing_rate} 文件/分钟</div>
                <div>预计完成时间: ${this.formatTime(taskStatus.estimated_time)}</div>
                ${taskStatus.error_message ? `<div class="error">错误: ${taskStatus.error_message}</div>` : ''}
            `;
        }
        
        // 根据状态控制轮询
        if (['idle', 'stopped', 'error'].includes(taskStatus.status)) {
            this.stopStatusPolling();
        }
    }
    
    getStatusText(status) {
        const statusMap = {
            'idle': '空闲',
            'starting': '正在启动...',
            'running': '运行中',
            'stopping': '正在停止...',
            'stopped': '已停止',
            'error': '错误'
        };
        return statusMap[status] || status;
    }
    
    formatTime(seconds) {
        if (!seconds) return '未知';
        
        const hours = Math.floor(seconds / 3600);
        const minutes = Math.floor((seconds % 3600) / 60);
        const secs = seconds % 60;
        
        if (hours > 0) {
            return `${hours}小时${minutes}分钟`;
        } else if (minutes > 0) {
            return `${minutes}分钟${secs}秒`;
        } else {
            return `${secs}秒`;
        }
    }
    
    updateUI(status, message) {
        // 更新UI状态
        console.log(`状态更新: ${status} - ${message}`);
    }
    
    showError(message) {
        // 显示错误信息
        console.error(message);
        alert(message);
    }
}

// 全局实例
const batchManager = new BatchProcessingManager();
```

## 遇到的问题与解决过程

### 问题1：长时间请求超时

**现象**：批量处理启动后，浏览器显示请求超时

**排查过程**：
1. 发现批量处理初始化（扫描文件）需要较长时间
2. Flask默认没有设置请求超时，但浏览器有超时限制
3. 同步启动方式阻塞了HTTP响应

**解决方案**：
- 改为异步启动：立即返回"启动中"状态
- 通过状态轮询获取实际启动结果
- 前端显示启动进度，改善用户体验

### 问题2：状态更新竞态条件

**现象**：多个用户同时操作时，状态显示混乱

**排查过程**：
1. 全局状态字典被多个请求并发修改
2. 没有适当的锁机制保护共享状态
3. 状态更新和查询存在时间窗口问题

**解决方案**：
```python
import threading

# 状态更新锁
status_lock = threading.Lock()

def update_task_status(updates):
    """线程安全的状态更新"""
    with status_lock:
        task_status.update(updates)

def get_task_status():
    """线程安全的状态读取"""
    with status_lock:
        return task_status.copy()
```

### 问题3：内存中状态丢失

**现象**：Flask应用重启后，批量任务状态丢失

**排查过程**：
1. 状态存储在内存中，进程重启时丢失
2. 长时间运行的批量任务需要持久化状态
3. 用户无法在重启后恢复任务跟踪

**解决方案**：
```python
import json
from pathlib import Path

STATUS_FILE = 'data/batch_status.json'

def save_status_to_disk():
    """保存状态到磁盘"""
    try:
        Path(STATUS_FILE).parent.mkdir(exist_ok=True)
        with open(STATUS_FILE, 'w', encoding='utf-8') as f:
            json.dump(task_status, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"保存状态失败: {e}")

def load_status_from_disk():
    """从磁盘恢复状态"""
    global task_status
    try:
        if Path(STATUS_FILE).exists():
            with open(STATUS_FILE, 'r', encoding='utf-8') as f:
                saved_status = json.load(f)
                task_status.update(saved_status)
                logger.info("已恢复批量处理状态")
    except Exception as e:
        logger.warning(f"恢复状态失败: {e}")

# 应用启动时恢复状态
load_status_from_disk()
```

## 可复用经验

### RESTful API设计模式

```python
class APIResponseBuilder:
    """标准化API响应构建器"""
    
    @staticmethod
    def success(data=None, message="操作成功"):
        return {
            'success': True,
            'message': message,
            'data': data,
            'timestamp': datetime.now().isoformat()
        }
    
    @staticmethod
    def error(message, code=None, details=None):
        return {
            'success': False,
            'error': message,
            'error_code': code,
            'details': details,
            'timestamp': datetime.now().isoformat()
        }
    
    @staticmethod
    def task_status(status, progress=None, **kwargs):
        return {
            'status': status,
            'progress': progress,
            'timestamp': datetime.now().isoformat(),
            **kwargs
        }

# 装饰器：统一错误处理
def api_error_handler(f):
    def wrapper(*args, **kwargs):
        try:
            return f(*args, **kwargs)
        except ValueError as e:
            return jsonify(APIResponseBuilder.error(str(e), 'INVALID_PARAMETER')), 400
        except FileNotFoundError as e:
            return jsonify(APIResponseBuilder.error(str(e), 'FILE_NOT_FOUND')), 404
        except Exception as e:
            logger.error(f"API错误: {e}", exc_info=True)
            return jsonify(APIResponseBuilder.error('内部服务器错误', 'INTERNAL_ERROR')), 500
    return wrapper
```

### 异步任务管理模式

1. **状态机设计**：明确定义所有可能的状态转换
2. **回调机制**：业务逻辑通过回调更新API状态
3. **线程安全**：保护共享状态的并发访问
4. **持久化**：关键状态持久化到磁盘
5. **优雅停止**：支持任务的优雅中断和恢复

## 适用场景

- **文件批量处理**：大量文件需要耗时处理的场景
- **数据导入导出**：大批量数据处理任务
- **报告生成**：复杂报告的异步生成
- **媒体转换**：音视频格式转换等CPU密集任务
- **AI批量推理**：大量数据的AI模型推理

**架构优势**：
- Web界面与处理引擎解耦
- 支持多用户并发使用
- 实时进度反馈提升用户体验
- 异步处理避免界面阻塞
- RESTful设计便于前后端分离

## 相关页面

