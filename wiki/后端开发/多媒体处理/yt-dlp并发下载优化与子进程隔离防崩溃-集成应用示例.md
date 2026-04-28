# yt-dlp并发下载优化与子进程隔离防崩溃 — 集成应用示例

**摘要**：yt-dlp并发下载优化与子进程隔离防崩溃的集成应用示例部分。
**标签**：#编程 #Python #yt-dlp #并发下载 #子进程隔离 #崩溃防护
**创建日期**：2026-04-09
**来源**：从 [[yt-dlp并发下载优化与子进程隔离防崩溃]] 拆分

---

## 集成应用示例

### 完整下载流程

```python
# 使用示例：集成所有组件的完整下载流程
def download_video_with_optimization(video_url: str, video_id: str, 
                                    output_dir: str) -> Dict[str, Any]:
    """
    优化版视频下载流程
    
    集成子进程隔离、性能优化、代理管理、错误恢复等所有功能
    """
    from core.download_video import VideoDownloader, DownloadConfig
    from core.download_optimizer import download_optimizer
    from core.proxy_manager import proxy_manager
    from core.download_recovery import download_recovery_manager, ErrorType
    
    # 1. 创建基础配置
    base_config = DownloadConfig(
        video_url=video_url,
        output_dir=output_dir,
        video_id=video_id,
        max_concurrent_fragments=8,
        download_timeout=1800,
        max_retries=3
    )
    
    # 2. 优化配置
    optimized_config = download_optimizer.optimize_download_config(base_config)
    
    # 3. 创建下载器
    downloader = VideoDownloader()
    
    start_time = time.time()
    
    # 4. 执行下载（带智能重试）
    for attempt in range(optimized_config.max_retries + 1):
        try:
            logger.info(f"开始下载尝试 {attempt + 1}/{optimized_config.max_retries + 1}: {video_id}")
            
            result = downloader.download_video(optimized_config)
            
            if result["success"]:
                # 下载成功，记录性能
                download_time = time.time() - start_time
                download_optimizer.record_performance(optimized_config, result, download_time)
                
                # 记录代理性能
                if optimized_config.proxy_url:
                    proxy_manager.record_proxy_performance(
                        optimized_config.proxy_url, True, download_time
                    )
                
                logger.info(f"视频下载成功: {video_id}, 用时: {download_time:.1f}秒")
                return result
            
            else:
                # 下载失败，分析错误并制定恢复计划
                error_message = result.get("error", "未知错误")
                error_type = download_recovery_manager.analyze_error(
                    error_message, result.get("subprocess_info")
                )
                
                logger.warning(f"下载失败: {video_id}, 错误类型: {error_type.value}, "
                              f"错误信息: {error_message}")
                
                if attempt < optimized_config.max_retries:
                    # 创建并执行恢复计划
                    recovery_actions = download_recovery_manager.create_recovery_plan(
                        error_type, optimized_config, attempt
                    )
                    
                    optimized_config = download_recovery_manager.apply_recovery_actions(
                        recovery_actions, optimized_config
                    )
                    
                    # 记录失败信息
                    download_recovery_manager.record_failure(
                        optimized_config, error_message, error_type, recovery_actions
                    )
                    
                    # 记录代理失败
                    if optimized_config.proxy_url:
                        proxy_manager.record_proxy_performance(
                            optimized_config.proxy_url, False
                        )
                
                else:
                    # 最终失败
                    total_time = time.time() - start_time
                    logger.error(f"视频下载最终失败: {video_id}, 总用时: {total_time:.1f}秒")
                    return result
        
        except Exception as e:
            logger.error(f"下载过程异常: {video_id}, error={e}", exc_info=True)
            if attempt >= optimized_config.max_retries:
                return {
                    "success": False,
                    "video_id": video_id,
                    "error": f"下载过程异常: {e}"
                }
    
    return {
        "success": False,
        "video_id": video_id,
        "error": "下载重试次数耗尽"
    }

# 批量下载示例
def batch_download_with_concurrency(video_list: List[Dict[str, str]], 
                                   max_concurrent: int = 3) -> List[Dict[str, Any]]:
    """
    并发批量下载
    
    Args:
        video_list: 视频列表 [{"url": "", "id": "", "output_dir": ""}]
        max_concurrent: 最大并发数
    """
    results = []
    
    with ThreadPoolExecutor(max_workers=max_concurrent) as executor:
        future_to_video = {
            executor.submit(
                download_video_with_optimization,
                video["url"],
                video["id"], 
                video["output_dir"]
            ): video
            for video in video_list
        }
        
        for future in as_completed(future_to_video):
            video = future_to_video[future]
            try:
                result = future.result()
                results.append(result)
                
                status = "成功" if result["success"] else "失败"
                logger.info(f"批量下载 - {video['id']}: {status}")
                
            except Exception as e:
                logger.error(f"批量下载异常 - {video['id']}: {e}")
                results.append({
                    "success": False,
                    "video_id": video["id"],
                    "error": str(e)
                })
    
    success_count = sum(1 for r in results if r["success"])
    logger.info(f"批量下载完成: {success_count}/{len(results)} 成功")
    
    return results
```


## 相关页面
- [[yt-dlp并发下载优化与子进程隔离防崩溃]] — 总览