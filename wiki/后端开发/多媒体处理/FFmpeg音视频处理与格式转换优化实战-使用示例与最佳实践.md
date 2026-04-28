# FFmpeg音视频处理与格式转换优化实战 — 使用示例与最佳实践

**摘要**：FFmpeg音视频处理与格式转换优化实战的使用示例与最佳实践部分。
**标签**：#编程 #多媒体 #FFmpeg #音视频处理 #格式转换 #批量处理 #性能优化
**创建日期**：2026-04-09
**来源**：从 [[FFmpeg音视频处理与格式转换优化实战]] 拆分

---

## 使用示例与最佳实践

### 完整使用示例

```python
# 使用示例：完整的音视频处理工作流
def process_video_batch(input_files: List[str], output_dir: str) -> Dict[str, Any]:
    """
    批量处理音视频文件
    
    Args:
        input_files: 输入文件列表
        output_dir: 输出目录
    
    Returns:
        处理结果汇总
    """
    from core.media_processing_workflow import media_workflow
    
    # 创建输出目录
    os.makedirs(output_dir, exist_ok=True)
    
    # 提交处理任务
    task_ids = []
    for input_file in input_files:
        if os.path.exists(input_file):
            # 创建标准工作流
            task = media_workflow.create_standard_workflow(
                input_file=input_file,
                output_dir=output_dir,
                include_audio=True,
                include_thumbnail=True
            )
            
            # 自定义配置
            task.config.update({
                "video_quality": QualityPreset.BALANCED,
                "audio_quality": "192k",
                "thumbnail_size": "320x240",
                "cleanup_source": False  # 不删除源文件
            })
            
            task_id = media_workflow.submit_task(task)
            task_ids.append(task_id)
            
            logger.info(f"已提交处理任务: {os.path.basename(input_file)} -> {task_id}")
    
    # 处理任务队列
    logger.info(f"开始批量处理: {len(task_ids)}个任务")
    process_result = media_workflow.process_queue()
    
    # 收集结果
    results = []
    for task_id in task_ids:
        task_status = media_workflow.get_task_status(task_id)
        if task_status:
            results.append(task_status)
    
    # 统计结果
    successful_count = sum(1 for r in results if r.get("status") == "completed")
    
    # 获取性能建议
    recommendations = ffmpeg_optimizer.get_optimization_recommendations()
    
    return {
        "success": process_result["processed"] > 0,
        "total_files": len(input_files),
        "processed_files": process_result["processed"],
        "failed_files": process_result["failed"],
        "success_rate": f"{successful_count / len(results) * 100:.1f}%" if results else "0%",
        "output_directory": output_dir,
        "task_results": results,
        "processing_statistics": media_workflow.get_workflow_statistics(),
        "optimization_recommendations": recommendations
    }

# 单文件处理示例
def process_single_video(input_file: str, output_dir: str, 
                        quality: QualityPreset = QualityPreset.BALANCED) -> Dict[str, Any]:
    """
    处理单个视频文件
    """
    # 视频格式转换
    video_config = ffmpeg_optimizer.optimize_config(
        input_file=input_file,
        target_format=OutputFormat.MP4_H264,
        target_quality=quality
    )
    video_config.output_file = os.path.join(output_dir, f"{os.path.splitext(os.path.basename(input_file))[0]}.mp4")
    
    # 音频提取
    audio_config = FFmpegConfig(
        input_file=input_file,
        output_file=os.path.join(output_dir, f"{os.path.splitext(os.path.basename(input_file))[0]}.mp3"),
        output_format=OutputFormat.MP3_AUDIO,
        quality_preset=quality,
        audio_bitrate="192k"
    )
    
    processor = FFmpegProcessor()
    
    # 执行处理
    video_result = processor.process_video(video_config)
    audio_result = processor.process_video(audio_config)
    
    return {
        "video_conversion": {
            "success": video_result.success,
            "output_file": video_config.output_file if video_result.success else None,
            "processing_time": video_result.processing_time,
            "compression_ratio": video_result.compression_ratio,
            "error": video_result.error_message
        },
        "audio_extraction": {
            "success": audio_result.success,
            "output_file": audio_config.output_file if audio_result.success else None,
            "processing_time": audio_result.processing_time,
            "error": audio_result.error_message
        }
    }
```


## 性能监控与调优建议

### 监控指标收集

```python
# 关键性能指标
PERFORMANCE_METRICS = {
    "处理速度": "秒/分钟视频",
    "压缩效率": "压缩比例",
    "资源使用": "CPU/内存使用率",
    "成功率": "处理成功百分比",
    "硬件加速": "GPU使用情况"
}

# 调优建议
OPTIMIZATION_TIPS = [
    "启用硬件加速可提升处理速度3-5倍",
    "合理设置CRF值(18-28)平衡质量和大小",
    "使用faster预设可减少50%处理时间",
    "批量处理时控制并发数避免资源争用",
    "定期清理临时文件释放磁盘空间"
]
```


## 相关页面
- [[FFmpeg音视频处理与格式转换优化实战]] — 总览