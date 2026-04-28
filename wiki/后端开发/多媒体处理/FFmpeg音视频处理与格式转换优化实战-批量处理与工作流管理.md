# FFmpeg音视频处理与格式转换优化实战 — 批量处理与工作流管理

**摘要**：FFmpeg音视频处理与格式转换优化实战的批量处理与工作流管理部分。
**标签**：#编程 #多媒体 #FFmpeg #音视频处理 #格式转换 #批量处理 #性能优化
**创建日期**：2026-04-09
**来源**：从 [[FFmpeg音视频处理与格式转换优化实战]] 拆分

---

## 批量处理与工作流管理

### 音视频处理工作流

```python
# core/media_processing_workflow.py
import os
import json
import time
import logging
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass, field
from enum import Enum
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

logger = logging.getLogger(__name__)

class WorkflowStep(Enum):
    """工作流步骤"""
    VIDEO_ANALYSIS = "video_analysis"
    VIDEO_CONVERSION = "video_conversion"
    AUDIO_EXTRACTION = "audio_extraction"
    THUMBNAIL_GENERATION = "thumbnail_generation"
    QUALITY_CHECK = "quality_check"
    CLEANUP = "cleanup"

@dataclass
class ProcessingTask:
    """处理任务"""
    task_id: str
    input_file: str
    output_dir: str
    steps: List[WorkflowStep]
    config: Optional[Dict[str, Any]] = None
    priority: int = 1
    created_at: float = field(default_factory=time.time)
    status: str = "pending"
    progress: float = 0.0
    error_message: Optional[str] = None
    results: Dict[str, Any] = field(default_factory=dict)

class MediaProcessingWorkflow:
    """
    音视频处理工作流管理器
    
    功能：
    1. 定义标准化的处理流程
    2. 任务队列管理和调度
    3. 进度跟踪和状态管理
    4. 错误处理和重试机制
    """
    
    def __init__(self, max_concurrent_tasks: int = 4):
        self.processor = FFmpegProcessor(max_concurrent_tasks)
        self.optimizer = ffmpeg_optimizer
        
        self.task_queue: List[ProcessingTask] = []
        self.active_tasks: Dict[str, ProcessingTask] = {}
        self.completed_tasks: List[ProcessingTask] = []
        
        self.max_concurrent_tasks = max_concurrent_tasks
        self._lock = threading.Lock()
        
        # 工作流步骤定义
        self.step_handlers = {
            WorkflowStep.VIDEO_ANALYSIS: self._analyze_video,
            WorkflowStep.VIDEO_CONVERSION: self._convert_video,
            WorkflowStep.AUDIO_EXTRACTION: self._extract_audio,
            WorkflowStep.THUMBNAIL_GENERATION: self._generate_thumbnail,
            WorkflowStep.QUALITY_CHECK: self._check_quality,
            WorkflowStep.CLEANUP: self._cleanup_temp_files
        }
    
    def create_standard_workflow(self, input_file: str, output_dir: str,
                               include_audio: bool = True,
                               include_thumbnail: bool = True) -> ProcessingTask:
        """创建标准处理工作流"""
        
        task_id = f"workflow_{int(time.time())}_{hash(input_file) % 10000}"
        
        # 定义处理步骤
        steps = [WorkflowStep.VIDEO_ANALYSIS, WorkflowStep.VIDEO_CONVERSION]
        
        if include_audio:
            steps.append(WorkflowStep.AUDIO_EXTRACTION)
        
        if include_thumbnail:
            steps.append(WorkflowStep.THUMBNAIL_GENERATION)
        
        steps.extend([WorkflowStep.QUALITY_CHECK, WorkflowStep.CLEANUP])
        
        task = ProcessingTask(
            task_id=task_id,
            input_file=input_file,
            output_dir=output_dir,
            steps=steps,
            config={
                "video_quality": QualityPreset.BALANCED,
                "audio_quality": "192k",
                "thumbnail_size": "320x240",
                "cleanup_source": False
            }
        )
        
        logger.info(f"创建标准工作流: {task_id}, 步骤数: {len(steps)}")
        
        return task
    
    def submit_task(self, task: ProcessingTask) -> str:
        """提交处理任务"""
        with self._lock:
            self.task_queue.append(task)
            self.task_queue.sort(key=lambda x: x.priority, reverse=True)
        
        logger.info(f"任务已提交: {task.task_id}")
        return task.task_id
    
    def process_queue(self) -> Dict[str, Any]:
        """处理任务队列"""
        processed_count = 0
        failed_count = 0
        
        logger.info(f"开始处理队列: {len(self.task_queue)}个待处理任务")
        
        with ThreadPoolExecutor(max_workers=self.max_concurrent_tasks) as executor:
            # 提交任务到线程池
            future_to_task = {}
            
            with self._lock:
                available_tasks = self.task_queue[:self.max_concurrent_tasks]
                for task in available_tasks:
                    self.task_queue.remove(task)
                    self.active_tasks[task.task_id] = task
                    
                    future = executor.submit(self._execute_task, task)
                    future_to_task[future] = task
            
            # 等待任务完成
            for future in as_completed(future_to_task):
                task = future_to_task[future]
                
                try:
                    result = future.result()
                    
                    with self._lock:
                        self.active_tasks.pop(task.task_id, None)
                        self.completed_tasks.append(task)
                    
                    if task.status == "completed":
                        processed_count += 1
                        logger.info(f"任务完成: {task.task_id}")
                    else:
                        failed_count += 1
                        logger.error(f"任务失败: {task.task_id}, 错误: {task.error_message}")
                
                except Exception as e:
                    logger.error(f"任务执行异常: {task.task_id}, {e}")
                    task.status = "failed"
                    task.error_message = str(e)
                    failed_count += 1
                    
                    with self._lock:
                        self.active_tasks.pop(task.task_id, None)
                        self.completed_tasks.append(task)
        
        logger.info(f"队列处理完成: 成功={processed_count}, 失败={failed_count}")
        
        return {
            "processed": processed_count,
            "failed": failed_count,
            "remaining_in_queue": len(self.task_queue)
        }
    
    def _execute_task(self, task: ProcessingTask) -> Dict[str, Any]:
        """执行单个任务"""
        task.status = "running"
        task.progress = 0.0
        
        logger.info(f"开始执行任务: {task.task_id}")
        
        try:
            total_steps = len(task.steps)
            
            for i, step in enumerate(task.steps):
                logger.debug(f"执行步骤 {i+1}/{total_steps}: {step.value}")
                
                # 执行步骤
                step_result = self.step_handlers[step](task)
                
                if not step_result.get("success", False):
                    task.status = "failed"
                    task.error_message = step_result.get("error", f"步骤{step.value}失败")
                    return {"success": False, "error": task.error_message}
                
                # 更新进度
                task.progress = (i + 1) / total_steps
                task.results[step.value] = step_result
            
            task.status = "completed"
            task.progress = 1.0
            
            logger.info(f"任务执行完成: {task.task_id}")
            return {"success": True, "results": task.results}
        
        except Exception as e:
            task.status = "failed"
            task.error_message = str(e)
            logger.error(f"任务执行异常: {task.task_id}, {e}")
            return {"success": False, "error": str(e)}
    
    def _analyze_video(self, task: ProcessingTask) -> Dict[str, Any]:
        """分析视频文件"""
        try:
            # 获取视频信息
            file_info = self.optimizer._analyze_input_file(task.input_file)
            
            # 保存分析结果
            task.results["video_analysis"] = file_info
            
            logger.debug(f"视频分析完成: {task.input_file}, "
                        f"时长={file_info.get('duration_seconds', 0):.1f}s")
            
            return {"success": True, "file_info": file_info}
        
        except Exception as e:
            return {"success": False, "error": f"视频分析失败: {e}"}
    
    def _convert_video(self, task: ProcessingTask) -> Dict[str, Any]:
        """转换视频格式"""
        try:
            # 生成输出文件路径
            base_name = os.path.splitext(os.path.basename(task.input_file))[0]
            output_file = os.path.join(task.output_dir, f"{base_name}.mp4")
            
            # 优化配置
            config = self.optimizer.optimize_config(
                task.input_file,
                OutputFormat.MP4_H264,
                task.config.get("video_quality", QualityPreset.BALANCED)
            )
            config.output_file = output_file
            
            # 执行转换
            result = self.processor.process_video(
                config,
                progress_callback=lambda progress: setattr(task, 'step_progress', progress)
            )
            
            if result.success:
                logger.debug(f"视频转换完成: {output_file}")
                return {
                    "success": True,
                    "output_file": output_file,
                    "processing_time": result.processing_time,
                    "compression_ratio": result.compression_ratio
                }
            else:
                return {"success": False, "error": result.error_message}
        
        except Exception as e:
            return {"success": False, "error": f"视频转换失败: {e}"}
    
    def _extract_audio(self, task: ProcessingTask) -> Dict[str, Any]:
        """提取音频"""
        try:
            # 生成输出文件路径
            base_name = os.path.splitext(os.path.basename(task.input_file))[0]
            output_file = os.path.join(task.output_dir, f"{base_name}.mp3")
            
            # 音频提取配置
            config = FFmpegConfig(
                input_file=task.input_file,
                output_file=output_file,
                output_format=OutputFormat.MP3_AUDIO,
                quality_preset=QualityPreset.BALANCED,
                audio_bitrate=task.config.get("audio_quality", "192k")
            )
            
            # 执行提取
            result = self.processor.process_video(config)
            
            if result.success:
                logger.debug(f"音频提取完成: {output_file}")
                return {
                    "success": True,
                    "output_file": output_file,
                    "processing_time": result.processing_time
                }
            else:
                return {"success": False, "error": result.error_message}
        
        except Exception as e:
            return {"success": False, "error": f"音频提取失败: {e}"}
    
    def _generate_thumbnail(self, task: ProcessingTask) -> Dict[str, Any]:
        """生成缩略图"""
        try:
            # 生成输出文件路径
            base_name = os.path.splitext(os.path.basename(task.input_file))[0]
            output_file = os.path.join(task.output_dir, f"{base_name}_thumb.jpg")
            
            # 缩略图配置
            config = FFmpegConfig(
                input_file=task.input_file,
                output_file=output_file,
                output_format=OutputFormat.THUMBNAIL,
                start_time="00:00:10",  # 从第10秒开始截取
                extra_options=["-vf", f"scale={task.config.get('thumbnail_size', '320:240')}:force_original_aspect_ratio=decrease"]
            )
            
            # 执行生成
            result = self.processor.process_video(config)
            
            if result.success:
                logger.debug(f"缩略图生成完成: {output_file}")
                return {
                    "success": True,
                    "output_file": output_file
                }
            else:
                return {"success": False, "error": result.error_message}
        
        except Exception as e:
            return {"success": False, "error": f"缩略图生成失败: {e}"}
    
    def _check_quality(self, task: ProcessingTask) -> Dict[str, Any]:
        """质量检查"""
        try:
            quality_issues = []
            
            # 检查输出文件是否存在
            for step_name, step_result in task.results.items():
                if "output_file" in step_result:
                    output_file = step_result["output_file"]
                    
                    if not os.path.exists(output_file):
                        quality_issues.append(f"{step_name}: 输出文件不存在")
                    elif os.path.getsize(output_file) == 0:
                        quality_issues.append(f"{step_name}: 输出文件为空")
            
            # 检查压缩比是否合理
            if "video_conversion" in task.results:
                compression_ratio = task.results["video_conversion"].get("compression_ratio", 0)
                if compression_ratio > 2.0:
                    quality_issues.append("视频文件可能未压缩或压缩失败")
                elif compression_ratio < 0.1:
                    quality_issues.append("视频压缩比过高，质量可能受影响")
            
            if quality_issues:
                logger.warning(f"质量检查发现问题: {quality_issues}")
                return {
                    "success": True,  # 不因质量问题停止工作流
                    "issues": quality_issues,
                    "quality_score": 0.5
                }
            else:
                logger.debug("质量检查通过")
                return {
                    "success": True,
                    "issues": [],
                    "quality_score": 1.0
                }
        
        except Exception as e:
            return {"success": False, "error": f"质量检查失败: {e}"}
    
    def _cleanup_temp_files(self, task: ProcessingTask) -> Dict[str, Any]:
        """清理临时文件"""
        try:
            cleaned_files = []
            
            # 根据配置决定是否清理源文件
            if task.config.get("cleanup_source", False):
                try:
                    os.remove(task.input_file)
                    cleaned_files.append(task.input_file)
                    logger.debug(f"清理源文件: {task.input_file}")
                except Exception as e:
                    logger.warning(f"清理源文件失败: {e}")
            
            # 清理可能的临时文件
            temp_extensions = [".tmp", ".temp", ".part"]
            output_dir = task.output_dir
            
            if os.path.exists(output_dir):
                for file in os.listdir(output_dir):
                    if any(file.endswith(ext) for ext in temp_extensions):
                        temp_file_path = os.path.join(output_dir, file)
                        try:
                            os.remove(temp_file_path)
                            cleaned_files.append(temp_file_path)
                        except Exception as e:
                            logger.warning(f"清理临时文件失败: {temp_file_path}, {e}")
            
            logger.debug(f"清理完成: {len(cleaned_files)}个文件")
            return {
                "success": True,
                "cleaned_files": cleaned_files
            }
        
        except Exception as e:
            return {"success": False, "error": f"清理失败: {e}"}
    
    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        """获取任务状态"""
        # 检查活跃任务
        if task_id in self.active_tasks:
            task = self.active_tasks[task_id]
            return {
                "task_id": task_id,
                "status": task.status,
                "progress": task.progress,
                "current_step": len(task.results),
                "total_steps": len(task.steps),
                "error_message": task.error_message
            }
        
        # 检查完成任务
        for task in self.completed_tasks:
            if task.task_id == task_id:
                return {
                    "task_id": task_id,
                    "status": task.status,
                    "progress": task.progress,
                    "completed_steps": len(task.results),
                    "total_steps": len(task.steps),
                    "error_message": task.error_message,
                    "results": task.results
                }
        
        # 检查队列中的任务
        for task in self.task_queue:
            if task.task_id == task_id:
                return {
                    "task_id": task_id,
                    "status": "queued",
                    "progress": 0.0,
                    "position_in_queue": self.task_queue.index(task) + 1
                }
        
        return None
    
    def get_workflow_statistics(self) -> Dict[str, Any]:
        """获取工作流统计信息"""
        total_tasks = len(self.completed_tasks)
        successful_tasks = sum(1 for task in self.completed_tasks if task.status == "completed")
        
        if total_tasks == 0:
            return {"message": "暂无工作流统计数据"}
        
        # 计算平均处理时间
        processing_times = []
        for task in self.completed_tasks:
            if "video_conversion" in task.results:
                processing_time = task.results["video_conversion"].get("processing_time", 0)
                if processing_time > 0:
                    processing_times.append(processing_time)
        
        avg_processing_time = sum(processing_times) / len(processing_times) if processing_times else 0
        
        # 步骤成功率统计
        step_stats = {}
        for task in self.completed_tasks:
            for step_name in task.results:
                if step_name not in step_stats:
                    step_stats[step_name] = {"total": 0, "success": 0}
                
                step_stats[step_name]["total"] += 1
                if task.results[step_name].get("success", False):
                    step_stats[step_name]["success"] += 1
        
        # 计算步骤成功率
        step_success_rates = {}
        for step_name, stats in step_stats.items():
            if stats["total"] > 0:
                success_rate = stats["success"] / stats["total"] * 100
                step_success_rates[step_name] = f"{success_rate:.1f}%"
        
        return {
            "总任务数": total_tasks,
            "成功任务数": successful_tasks,
            "整体成功率": f"{successful_tasks / total_tasks * 100:.1f}%",
            "平均处理时间": f"{avg_processing_time:.1f}秒",
            "当前队列长度": len(self.task_queue),
            "活跃任务数": len(self.active_tasks),
            "各步骤成功率": step_success_rates
        }

# 全局工作流管理器实例
media_workflow = MediaProcessingWorkflow()
```


## 相关页面
- [[FFmpeg音视频处理与格式转换优化实战]] — 总览