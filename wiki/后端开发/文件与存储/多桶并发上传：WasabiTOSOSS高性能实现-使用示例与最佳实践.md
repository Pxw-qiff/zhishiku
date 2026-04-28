# 多桶并发上传：Wasabi/TOS/OSS高性能实现 — 使用示例与最佳实践

**摘要**：多桶并发上传：Wasabi/TOS/OSS高性能实现的使用示例与最佳实践部分。
**标签**：#编程 #Python #云存储 #并发上传 #Wasabi #TOS #OSS #分片上传
**创建日期**：2026-04-09
**来源**：从 [[多桶并发上传：WasabiTOSOSS高性能实现]] 拆分

---

## 使用示例与最佳实践

### 完整使用示例

```python
# 使用示例：完整的多存储上传流程
def upload_video_files(video_id: str, file_paths: Dict[str, str]) -> Dict[str, Any]:
    """
    上传视频相关文件到多个存储
    
    Args:
        video_id: 视频ID
        file_paths: 文件路径字典 {"audio": "path", "subtitle": "path", "metadata": "path"}
    
    Returns:
        上传结果汇总
    """
    from core.multi_storage_uploader import multi_storage_uploader
    from core.upload_optimizer import UploadOptimizer
    
    # 初始化存储配置
    storage_configs = {
        "wasabi": {
            "endpoint_url": "https://s3.wasabisys.com",
            "access_key": os.getenv("WASABI_ACCESS_KEY"),
            "secret_key": os.getenv("WASABI_SECRET_KEY"),
            "region": "us-east-1"
        },
        "tos": {
            "region": "cn-beijing", 
            "endpoint": os.getenv("TOS_ENDPOINT"),
            "access_key": os.getenv("TOS_ACCESS_KEY"),
            "secret_key": os.getenv("TOS_SECRET_KEY")
        },
        "oss": {
            "endpoint": os.getenv("OSS_ENDPOINT"),
            "access_key_id": os.getenv("OSS_ACCESS_KEY_ID"),
            "access_key_secret": os.getenv("OSS_ACCESS_KEY_SECRET")
        }
    }
    
    # 初始化存储客户端
    init_results = multi_storage_uploader.initialize_storages(storage_configs)
    available_storages = [name for name, success in init_results.items() if success]
    
    if not available_storages:
        return {"success": False, "error": "没有可用的存储服务"}
    
    optimizer = UploadOptimizer()
    upload_results = {}
    
    # 为每个文件类型上传
    for file_type, file_path in file_paths.items():
        if not os.path.exists(file_path):
            upload_results[file_type] = {
                "success": False,
                "error": f"文件不存在: {file_path}"
            }
            continue
        
        # 构建远程路径
        remote_key = f"videos/{video_id}/{file_type}/{os.path.basename(file_path)}"
        
        # 优化上传配置
        file_size = os.path.getsize(file_path)
        available_memory = psutil.virtual_memory().available
        optimal_config = optimizer.optimize_upload_config(file_size, available_memory)
        
        # 准备存储配置
        upload_storage_configs = {}
        for storage_name in available_storages:
            bucket_name = f"video-storage-{storage_name.lower()}"
            upload_storage_configs[storage_name] = {
                "bucket_name": bucket_name,
                **optimal_config
            }
        
        # 创建上传配置
        multi_upload_config = MultiUploadConfig(
            file_path=file_path,
            remote_key=remote_key,
            storage_configs=upload_storage_configs,
            concurrent_uploads=True,
            min_success_count=2,  # 至少成功上传到2个存储
            metadata={
                "video_id": video_id,
                "file_type": file_type,
                "upload_time": str(int(time.time()))
            }
        )
        
        # 执行上传
        logger.info(f"开始上传 {file_type}: {file_path}")
        upload_result = multi_storage_uploader.upload_file(multi_upload_config)
        
        # 记录结果
        upload_results[file_type] = {
            "success": upload_result.success,
            "successful_storages": [r.provider for r in upload_result.successful_uploads],
            "failed_storages": [r.provider for r in upload_result.failed_uploads],
            "total_time": upload_result.total_upload_time,
            "average_speed": upload_result.overall_speed_mbps,
            "remote_key": remote_key
        }
        
        if upload_result.success:
            logger.info(f"{file_type}上传成功: "
                       f"{len(upload_result.successful_uploads)}/{upload_result.total_storages}个存储")
        else:
            logger.error(f"{file_type}上传失败: 成功存储数量不足")
        
        # 监控性能
        for result in upload_result.successful_uploads:
            system_metrics = {
                "cpu_percent": psutil.cpu_percent(),
                "memory_percent": psutil.virtual_memory().percent,
                "network_io": psutil.net_io_counters().bytes_sent if psutil.net_io_counters() else 0
            }
            optimizer.monitor_upload_performance(result.provider, result, system_metrics)
    
    # 汇总结果
    total_files = len(file_paths)
    successful_files = sum(1 for r in upload_results.values() if r.get("success"))
    
    # 获取性能建议
    recommendations = optimizer.get_performance_recommendations()
    
    return {
        "success": successful_files == total_files,
        "video_id": video_id,
        "total_files": total_files,
        "successful_files": successful_files,
        "file_results": upload_results,
        "available_storages": available_storages,
        "performance_recommendations": recommendations,
        "upload_statistics": multi_storage_uploader.get_upload_statistics()
    }

# 批量上传示例
def batch_upload_videos(video_list: List[Dict[str, Any]], max_concurrent: int = 2) -> List[Dict[str, Any]]:
    """
    批量上传视频文件
    
    Args:
        video_list: 视频列表 [{"video_id": "", "file_paths": {}}]
        max_concurrent: 最大并发上传数
    """
    results = []
    
    with ThreadPoolExecutor(max_workers=max_concurrent) as executor:
        future_to_video = {
            executor.submit(
                upload_video_files,
                video["video_id"],
                video["file_paths"]
            ): video
            for video in video_list
        }
        
        for future in as_completed(future_to_video):
            video = future_to_video[future]
            try:
                result = future.result()
                results.append(result)
                
                status = "成功" if result["success"] else "失败"
                logger.info(f"批量上传 - {video['video_id']}: {status}")
                
            except Exception as e:
                logger.error(f"批量上传异常 - {video['video_id']}: {e}")
                results.append({
                    "success": False,
                    "video_id": video["video_id"],
                    "error": str(e)
                })
    
    success_count = sum(1 for r in results if r["success"])
    logger.info(f"批量上传完成: {success_count}/{len(results)} 成功")
    
    return results
```


## 相关页面
- [[多桶并发上传：WasabiTOSOSS高性能实现]] — 总览