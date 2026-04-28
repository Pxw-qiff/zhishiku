# yt-dlp下载器增强设计 — 完整实现流程

**摘要**：yt-dlp下载器增强设计的完整实现流程部分。
**标签**：#yt-dlp #下载优化 #错误处理 #参数调优
**创建日期**：2025-01-16
**来源**：从 [[yt-dlp下载器增强设计]] 拆分

---

## 完整实现流程

### 1. 增强版下载器主类

```python
class EnhancedYouTubeDownloader:
    """增强版YouTube下载器"""
    
    def __init__(self):
        """
        初始化增强版下载器
        
        【修改说明 - 2025-01-16】
        修改背景：原生yt-dlp无法满足大规模下载的稳定性和性能要求
        解决问题：集成智能参数调优、错误自愈、监控集成，提升下载成功率
        设计考虑：模块化设计+多层错误处理+实时监控，实现工业级下载
        注意事项：需要平衡性能和稳定性，避免过度激进的优化导致系统不稳定
        """
        # 基础配置
        self.config = Config.YOUTUBE_CONFIG
        self.output_dir = Config.OUTPUT_DIR
        
        # 优化配置
        self.ytdlp_config = OptimizedYtdlpConfig()
        self._adjust_config_by_system_status()
        
        # 任务管理
        self.active_tasks: Dict[str, DownloadTaskStatus] = {}
        self.task_lock = threading.Lock()
        
        # 错误处理器
        self.error_handler = DownloadErrorHandler()
        self.retry_manager = RetryManager()
        
        # 性能监控
        self.performance_monitor = DownloadPerformanceMonitor()
        
        # 代理管理
        self.proxy_manager = get_intelligent_proxy_pool_manager()
        
        # 资源监控
        self.resource_monitor = get_system_health_monitor()
        
        # 统计收集器
        self.statistics_collector = get_statistics_collector()
        
        # Hook函数
        self._setup_progress_hooks()
        
        logger.info("🚀 增强版YouTube下载器初始化完成")
    
    def _adjust_config_by_system_status(self):
        """根据系统状态调整配置"""
        try:
            # 获取系统资源状态
            memory_usage = psutil.virtual_memory().percent
            cpu_usage = psutil.cpu_percent(interval=1)
            
            # 根据资源使用情况调整并发
            if memory_usage > 80:
                self.ytdlp_config.concurrent_fragments = 2
                self.ytdlp_config.fragment_retries = 5
                logger.info(f"🔧 内存使用率高({memory_usage}%)，降低并发参数")
            elif memory_usage < 50 and cpu_usage < 50:
                self.ytdlp_config.concurrent_fragments = 6
                self.ytdlp_config.fragment_retries = 15
                logger.info(f"🚀 系统资源充足，提升并发参数")
            
            # 根据网络状况调整超时
            network_quality = self._estimate_network_quality()
            if network_quality == 'poor':
                self.ytdlp_config.socket_timeout = 60
                self.ytdlp_config.retries = 5
            elif network_quality == 'excellent':
                self.ytdlp_config.socket_timeout = 15
                self.ytdlp_config.retries = 2
                
        except Exception as e:
            logger.warning(f"调整配置失败，使用默认配置: {e}")
    
    def _estimate_network_quality(self) -> str:
        """估算网络质量"""
        try:
            import requests
            start_time = time.time()
            
            # 测试网络连接速度
            response = requests.get('http://httpbin.org/ip', timeout=10)
            response_time = time.time() - start_time
            
            if response.status_code == 200:
                if response_time < 1.0:
                    return 'excellent'
                elif response_time < 3.0:
                    return 'good'
                else:
                    return 'poor'
            else:
                return 'poor'
                
        except Exception:
            return 'unknown'
    
    def _setup_progress_hooks(self):
        """设置进度回调Hook"""
        def progress_hook(d):
            """yt-dlp进度回调函数"""
            try:
                if 'id' not in d:
                    return
                    
                video_id = d['id']
                task = self._find_task_by_video_id(video_id)
                
                if not task:
                    return
                
                with self.task_lock:
                    # 更新下载状态
                    if d['status'] == 'downloading':
                        task.status = 'running'
                        task.downloaded_bytes = d.get('downloaded_bytes', 0)
                        task.total_bytes = d.get('total_bytes') or d.get('total_bytes_estimate', 0)
                        task.download_speed = d.get('speed', 0) or 0
                        task.eta = d.get('eta')
                        
                        # 更新文件名
                        if 'filename' in d:
                            task.filename = os.path.basename(d['filename'])
                            task.output_path = d['filename']
                    
                    elif d['status'] == 'finished':
                        task.status = 'completed'
                        task.finished_at = time.time()
                        task.downloaded_bytes = task.total_bytes or 0
                        
                        if 'filename' in d:
                            task.filename = os.path.basename(d['filename'])
                            task.output_path = d['filename']
                    
                    elif d['status'] == 'error':
                        task.status = 'failed'
                        task.error_count += 1
                        task.last_error = str(d.get('error', 'Unknown error'))
                        
                    # 记录性能数据
                    self.performance_monitor.record_progress(task)
                
            except Exception as e:
                logger.error(f"进度回调处理失败: {e}")
        
        self.progress_hook = progress_hook
    
    def _find_task_by_video_id(self, video_id: str) -> Optional[DownloadTaskStatus]:
        """根据video_id查找任务"""
        for task in self.active_tasks.values():
            if task.video_id == video_id:
                return task
        return None
    
    def download_video(self, url: str, keyword: str, output_dir: Optional[str] = None) -> DownloadTaskStatus:
        """下载单个视频"""
        try:
            # 创建任务
            task = self._create_download_task(url, keyword, output_dir)
            
            # 预处理检查
            if not self._preprocess_check(task):
                return task
            
            # 开始下载
            return self._execute_download(task)
            
        except Exception as e:
            logger.error(f"下载视频失败: {url} - {e}")
            # 创建失败任务记录
            task = DownloadTaskStatus(
                task_id=f"failed_{int(time.time())}",
                video_id="unknown",
                url=url,
                keyword=keyword,
                status='failed',
                created_at=time.time(),
                last_error=str(e),
                error_type='system'
            )
            return task
    
    def _create_download_task(self, url: str, keyword: str, output_dir: Optional[str]) -> DownloadTaskStatus:
        """创建下载任务"""
        # 提取video_id
        video_id = self._extract_video_id(url)
        
        # 创建任务
        task = DownloadTaskStatus(
            task_id=f"{video_id}_{int(time.time())}",
            video_id=video_id,
            url=url,
            keyword=keyword,
            status='pending',
            created_at=time.time()
        )
        
        # 注册任务
        with self.task_lock:
            self.active_tasks[task.task_id] = task
        
        logger.info(f"📝 创建下载任务: {task.task_id}")
        return task
    
    def _extract_video_id(self, url: str) -> str:
        """从URL提取video_id"""
        import re
        
        # YouTube URL patterns
        patterns = [
            r'(?:youtube\.com/watch\?v=|youtu\.be/)([a-zA-Z0-9_-]{11})',
            r'youtube\.com/embed/([a-zA-Z0-9_-]{11})',
            r'youtube\.com/v/([a-zA-Z0-9_-]{11})'
        ]
        
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        
        # 如果无法提取，返回URL的hash
        import hashlib
        return hashlib.md5(url.encode()).hexdigest()[:11]
    
    def _preprocess_check(self, task: DownloadTaskStatus) -> bool:
        """预处理检查"""
        try:
            # 检查URL可访问性
            if not self._check_url_accessibility(task.url):
                task.status = 'failed'
                task.last_error = 'URL不可访问'
                task.error_type = 'url_invalid'
                logger.warning(f"⚠️ URL不可访问: {task.url}")
                return False
            
            # 检查磁盘空间
            if not self._check_disk_space():
                task.status = 'failed'
                task.last_error = '磁盘空间不足'
                task.error_type = 'disk_full'
                logger.warning(f"⚠️ 磁盘空间不足")
                return False
            
            # 检查系统资源
            if not self._check_system_resources():
                task.status = 'failed'
                task.last_error = '系统资源不足'
                task.error_type = 'resource_limit'
                logger.warning(f"⚠️ 系统资源不足")
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"预处理检查失败: {e}")
            task.status = 'failed'
            task.last_error = f'预处理检查异常: {e}'
            task.error_type = 'system'
            return False
    
    def _check_url_accessibility(self, url: str) -> bool:
        """检查URL可访问性"""
        try:
            import requests
            
            # 获取代理配置
            proxies = {}
            if self.proxy_manager:
                proxy = self.proxy_manager.get_best_proxy()
                if proxy:
                    proxy_url = proxy.to_proxy_url()
                    proxies = {'http': proxy_url, 'https': proxy_url}
            
            # 发送HEAD请求检查可访问性
            response = requests.head(url, timeout=10, proxies=proxies, verify=False)
            return response.status_code < 400
            
        except Exception as e:
            logger.debug(f"URL可访问性检查失败: {url} - {e}")
            return False
    
    def _check_disk_space(self, min_space_gb: float = 5.0) -> bool:
        """检查磁盘空间"""
        try:
            import shutil
            
            free_bytes = shutil.disk_usage(self.output_dir).free
            free_gb = free_bytes / (1024**3)
            
            return free_gb >= min_space_gb
            
        except Exception as e:
            logger.warning(f"磁盘空间检查失败: {e}")
            return True  # 检查失败时假设有足够空间
    
    def _check_system_resources(self) -> bool:
        """检查系统资源"""
        try:
            import psutil
            
            # 检查内存使用率
            memory_percent = psutil.virtual_memory().percent
            if memory_percent > 95:
                return False
            
            # 检查CPU使用率
            cpu_percent = psutil.cpu_percent(interval=1)
            if cpu_percent > 95:
                return False
            
            return True
            
        except Exception as e:
            logger.warning(f"系统资源检查失败: {e}")
            return True  # 检查失败时假设资源充足
    
    def _execute_download(self, task: DownloadTaskStatus) -> DownloadTaskStatus:
        """执行下载"""
        try:
            task.status = 'running'
            task.started_at = time.time()
            
            logger.info(f"⬇️ 开始下载: {task.video_id} ({task.keyword})")
            
            # 准备yt-dlp配置
            ydl_opts = self._prepare_ydl_options(task)
            
            # 执行下载
            import yt_dlp
            
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                # 获取视频信息
                info = ydl.extract_info(task.url, download=False)
                if info:
                    task.video_title = info.get('title', 'Unknown')
                    task.video_duration = info.get('duration')
                    task.video_resolution = f"{info.get('width', 0)}x{info.get('height', 0)}"
                    task.video_format = info.get('ext', 'unknown')
                
                # 开始下载
                ydl.download([task.url])
            
            # 下载成功处理
            if task.status == 'running':  # 如果状态还是running，说明没有通过hook更新
                task.status = 'completed'
                task.finished_at = time.time()
            
            logger.info(f"✅ 下载完成: {task.video_id}")
            
            # 记录成功统计
            self.statistics_collector.record_download_success(task)
            
            return task
            
        except Exception as e:
            # 下载失败处理
            logger.error(f"❌ 下载失败: {task.video_id} - {e}")
            
            task.status = 'failed'
            task.finished_at = time.time()
            task.error_count += 1
            task.last_error = str(e)
            task.error_type = self.error_handler.classify_error(e)
            
            # 判断是否需要重试
            if task.is_retry_needed():
                retry_delay = self.retry_manager.calculate_retry_delay(task.retry_count)
                task.next_retry_at = time.time() + retry_delay
                task.retry_count += 1
                task.status = 'retrying'
                
                logger.info(f"🔄 将在{retry_delay}秒后重试: {task.video_id}")
            
            # 记录失败统计
            self.statistics_collector.record_download_failure(task)
            
            return task
        finally:
            # 清理任务
            with self.task_lock:
                if task.task_id in self.active_tasks and task.status in ['completed', 'failed']:
                    del self.active_tasks[task.task_id]
    
    def _prepare_ydl_options(self, task: DownloadTaskStatus) -> Dict[str, Any]:
        """准备yt-dlp选项"""
        # 基础配置
        ydl_opts = self.ytdlp_config.to_ydl_opts()
        
        # 设置输出路径
        output_template = os.path.join(
            self.output_dir,
            task.keyword,
            'media',
            '%(id)s.%(ext)s'
        )
        ydl_opts['outtmpl'] = output_template
        
        # 设置进度回调
        ydl_opts['progress_hooks'] = [self.progress_hook]
        
        # 设置代理
        if self.proxy_manager:
            proxy = self.proxy_manager.get_best_proxy(task.url)
            if proxy:
                ydl_opts['proxy'] = proxy.to_proxy_url()
        
        # 根据任务调整配置
        if task.retry_count > 0:
            # 重试时使用更保守的配置
            ydl_opts['retries'] = 1
            ydl_opts['fragment_retries'] = 3
            ydl_opts['socket_timeout'] = 60
        
        return ydl_opts
```


## 相关页面
- [[yt-dlp下载器增强设计]] — 总览