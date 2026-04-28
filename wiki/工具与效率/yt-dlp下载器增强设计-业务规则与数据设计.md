# yt-dlp下载器增强设计 — 业务规则与数据设计

**摘要**：yt-dlp下载器增强设计的业务规则与数据设计部分。
**标签**：#yt-dlp #下载优化 #错误处理 #参数调优
**创建日期**：2025-01-16
**来源**：从 [[yt-dlp下载器增强设计]] 拆分

---

## 业务规则与数据设计

### 增强设计原则

#### 1. 智能参数调优
- **动态格式选择**：根据视频特征自动选择最佳格式
- **网络自适应**：根据网络状况动态调整并发和重试策略
- **资源感知调整**：根据系统资源使用情况调整下载参数

#### 2. 多层错误处理
- **预防性检查**：下载前进行可用性检查
- **智能重试**：不同错误类型采用不同重试策略
- **自动恢复**：自动处理常见异常情况

#### 3. 深度监控集成
- **实时状态跟踪**：下载进度、速度、错误统计
- **性能指标收集**：成功率、平均速度、资源使用
- **异常智能告警**：异常模式识别和主动告警

### 增强下载器设计

#### yt-dlp配置优化
```python
@dataclass
class OptimizedYtdlpConfig:
    """优化的yt-dlp配置"""
    
    # 基础下载配置
    format_selector: str = 'best[height<=1080]/best'
    output_template: str = '%(id)s.%(ext)s'
    
    # 网络优化配置
    concurrent_fragments: int = 4
    fragment_retries: int = 10
    file_access_retries: int = 5
    socket_timeout: int = 30
    
    # 错误处理配置
    ignoreerrors: bool = True
    continue_dl: bool = True
    retries: int = 3
    
    # 性能优化配置
    prefer_free_formats: bool = True
    merge_output_format: Optional[str] = 'mp4'
    
    # 代理配置
    proxy: Optional[str] = None
    geo_bypass: bool = True
    
    # 元数据配置
    writeinfojson: bool = True
    write_description: bool = True
    write_thumbnail: bool = True
    
    # 字幕配置
    writeautomaticsub: bool = False
    writesubtitles: bool = False
    
    # 限制配置
    ratelimit: Optional[int] = None  # 速度限制(bytes/s)
    sleep_interval: int = 0          # 下载间隔(秒)
    
    def to_ydl_opts(self) -> Dict[str, Any]:
        """转换为yt-dlp选项字典"""
        opts = {
            'format': self.format_selector,
            'outtmpl': self.output_template,
            'concurrent_fragment_downloads': self.concurrent_fragments,
            'fragment_retries': self.fragment_retries,
            'file_access_retries': self.file_access_retries,
            'socket_timeout': self.socket_timeout,
            'ignoreerrors': self.ignoreerrors,
            'continue_dl': self.continue_dl,
            'retries': self.retries,
            'prefer_free_formats': self.prefer_free_formats,
            'writeinfojson': self.writeinfojson,
            'writedescription': self.write_description,
            'writethumbnail': self.write_thumbnail,
            'writeautomaticsub': self.writeautomaticsub,
            'writesubtitles': self.writesubtitles,
            'geo_bypass': self.geo_bypass
        }
        
        # 可选配置
        if self.merge_output_format:
            opts['merge_output_format'] = self.merge_output_format
            
        if self.proxy:
            opts['proxy'] = self.proxy
            
        if self.ratelimit:
            opts['ratelimit'] = self.ratelimit
            
        if self.sleep_interval > 0:
            opts['sleep_interval'] = self.sleep_interval
            
        return opts
```

#### 下载任务状态追踪
```python
@dataclass
class DownloadTaskStatus:
    """下载任务状态"""
    task_id: str                    # 任务ID
    video_id: str                   # 视频ID
    url: str                        # 视频URL
    keyword: str                    # 关键词
    
    # 任务状态
    status: str                     # pending/running/completed/failed/retrying
    created_at: float               # 创建时间
    started_at: Optional[float] = None    # 开始时间
    finished_at: Optional[float] = None   # 完成时间
    
    # 进度信息
    total_bytes: Optional[int] = None     # 总字节数
    downloaded_bytes: int = 0             # 已下载字节数
    download_speed: float = 0             # 下载速度(bytes/s)
    eta: Optional[int] = None             # 预计剩余时间(秒)
    
    # 文件信息
    filename: Optional[str] = None        # 文件名
    file_extension: Optional[str] = None  # 文件扩展名
    output_path: Optional[str] = None     # 输出路径
    
    # 错误信息
    error_count: int = 0                  # 错误次数
    last_error: Optional[str] = None      # 最后错误信息
    error_type: Optional[str] = None      # 错误类型
    
    # 重试信息
    retry_count: int = 0                  # 重试次数
    max_retries: int = 3                  # 最大重试次数
    next_retry_at: Optional[float] = None # 下次重试时间
    
    # 元数据
    video_title: Optional[str] = None     # 视频标题
    video_duration: Optional[int] = None  # 视频时长(秒)
    video_resolution: Optional[str] = None# 视频分辨率
    video_format: Optional[str] = None    # 视频格式
    
    def get_progress_percentage(self) -> float:
        """获取下载进度百分比"""
        if not self.total_bytes or self.total_bytes == 0:
            return 0.0
        return min(100.0, (self.downloaded_bytes / self.total_bytes) * 100)
    
    def get_download_duration(self) -> Optional[float]:
        """获取下载耗时"""
        if not self.started_at:
            return None
        
        end_time = self.finished_at if self.finished_at else time.time()
        return end_time - self.started_at
    
    def calculate_average_speed(self) -> float:
        """计算平均下载速度"""
        duration = self.get_download_duration()
        if not duration or duration <= 0:
            return 0.0
            
        return self.downloaded_bytes / duration
    
    def is_retry_needed(self) -> bool:
        """判断是否需要重试"""
        return (self.status == 'failed' and 
                self.retry_count < self.max_retries and
                self.error_type in ['network', 'timeout', 'temporary'])
    
    def can_retry_now(self) -> bool:
        """判断是否可以立即重试"""
        if not self.is_retry_needed():
            return False
            
        if not self.next_retry_at:
            return True
            
        return time.time() >= self.next_retry_at
```


## 相关页面
- [[yt-dlp下载器增强设计]] — 总览