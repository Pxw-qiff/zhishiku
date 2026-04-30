---
title: 双模式视频下载引擎实战
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - yt-dlp
  - 原子操作
  - 下载引擎
  - 字幕处理
scenes:
  - yt-dlp批量下载音频字幕元数据
  - 标准/简化双模式下载切换
  - 下载失败自动回滚清理残留文件
pitfalls:
  - yt-dlp默认下载繁体字幕需手动过滤
  - FFmpeg转码中途崩溃留下不完整文件需清理
  - 文件命名中视频ID含特殊字符导致路径错误
capabilities:
  - 原子下载操作（全部成功或全部回滚）
  - 字幕清洗（删除繁体/拼音标注行）
  - 元数据JSON自动生成
related:
  - type: 互补方案
    doc: 工具集成/下载工具/yt-dlp下载器增强设计
    note: 增强设计侧重yt-dlp参数调优和错误自愈，本文侧重双模式实现和原子下载
  - type: 同源模式
    doc: 项目经验/全栈项目/youtube-项目全景文档
    note: 全景文档描述下载在整体流程中的位置，本文深入下载引擎实现
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-系统启动恢复与容错机制
    note: 子进程隔离是下载引擎的可选增强层
  - type: 上下游
    doc: 项目经验/全栈项目/youtube-多云存储上传架构实战
    note: 下载完成的文件交由上传引擎推送到云存储
created: 2026-04-12
complexity: ⭐⭐⭐
---

# 双模式视频下载引擎实战

## 业务背景

系统根据交付需求提供两种下载模式：

| 模式 | 产出物 | 交付方式 | 适用场景 |
|------|--------|----------|----------|
| 标准模式 | 音频 + 字幕 + 元数据（1:1:1） | Wasabi/TOS/OSS 多云 | 正式数据交付 |
| 简化模式 | MP4 视频文件 | SFTP 传输 | 快速视频采集 |

## 标准模式：VideoDownloader

`core/download_video.py` 实现原子下载，确保每个视频的三个文件要么全部成功，要么全部清理。

### 原子下载流程

```python
class VideoDownloader:
    def download_video(self, url: str, video_id: str, batch_id: int = None) -> Dict:
        """
        原子下载：音频 + 字幕 + 元数据
        任一环节失败则清理所有已下载文件
        """
        output_dir = self._get_output_dir(batch_id)
        downloaded_files = []
        
        try:
            # 1. 下载音频
            audio_path = self._download_audio(url, video_id, output_dir)
            downloaded_files.append(audio_path)
            
            # 2. 下载中文字幕
            subtitle_path = self._download_subtitle(url, video_id, output_dir)
            downloaded_files.append(subtitle_path)
            
            # 3. 清洗字幕（删除繁体、拼音行）
            self._clean_subtitle(subtitle_path)
            
            # 4. 生成元数据JSON
            metadata_path = self._generate_metadata(url, video_id, output_dir)
            downloaded_files.append(metadata_path)
            
            # 5. 验证1:1:1完整性
            if not all(os.path.exists(f) and os.path.getsize(f) > 0 for f in downloaded_files):
                raise Exception("文件完整性校验失败")
            
            return {
                "success": True,
                "video_id": video_id,
                "audio_path": audio_path,
                "subtitle_path": subtitle_path,
                "metadata_path": metadata_path,
            }
        
        except Exception as e:
            # 原子回滚：清理所有已下载文件
            self._cleanup_files(downloaded_files)
            logger.error(f"下载失败(已回滚): video_id={video_id}, error={e}")
            return {"success": False, "video_id": video_id, "error": str(e)}
```

### 音频下载

```python
def _download_audio(self, url, video_id, output_dir):
    """使用yt-dlp下载音频"""
    audio_dir = os.path.join(output_dir, "audio")
    os.makedirs(audio_dir, exist_ok=True)
    
    output_template = os.path.join(audio_dir, f"{video_id}.%(ext)s")
    
    ydl_opts = {
        'format': 'bestaudio[ext=m4a]/bestaudio',
        'outtmpl': output_template,
        'quiet': True,
        'no_warnings': True,
        'proxy': settings.PROXY_URL if settings.DOWNLOAD_USE_PROXY else None,
        # 分片下载配置
        'concurrent_fragment_downloads': settings.YTDLP_CONCURRENT_FRAGMENTS,
    }
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])
    
    # 查找下载后的实际文件
    return self._find_downloaded_file(audio_dir, video_id)
```

### 字幕下载与清洗

```python
def _download_subtitle(self, url, video_id, output_dir):
    """下载中文字幕（仅人工上传）"""
    caption_dir = os.path.join(output_dir, "captions")
    os.makedirs(caption_dir, exist_ok=True)
    
    output_template = os.path.join(caption_dir, f"{video_id}.%(ext)s")
    
    ydl_opts = {
        'skip_download': True,          # 不下载视频
        'writesubtitles': True,         # 写入字幕
        'writeautomaticsub': False,     # 不要自动生成字幕
        'subtitleslangs': ['zh-Hans', 'zh-CN', 'zh'],  # 中文简体优先
        'subtitlesformat': 'srt',
        'outtmpl': output_template,
        'quiet': True,
        'proxy': settings.PROXY_URL if settings.DOWNLOAD_USE_PROXY else None,
    }
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])
    
    return self._find_downloaded_file(caption_dir, video_id)

def _clean_subtitle(self, subtitle_path):
    """清洗字幕文件"""
    if not subtitle_path or not os.path.exists(subtitle_path):
        return
    
    with open(subtitle_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    lines = content.split('\n')
    cleaned_lines = []
    
    for line in lines:
        # 跳过繁体中文行（含繁体特征字符）
        if self._is_traditional_chinese(line):
            continue
        # 跳过拼音标注行
        if self._is_pinyin_line(line):
            continue
        cleaned_lines.append(line)
    
    with open(subtitle_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(cleaned_lines))
```

### 元数据生成

```python
def _generate_metadata(self, url, video_id, output_dir):
    """提取视频元数据并生成JSON"""
    meta_dir = os.path.join(output_dir, "meta")
    os.makedirs(meta_dir, exist_ok=True)
    
    ydl_opts = {
        'skip_download': True,
        'quiet': True,
        'proxy': settings.PROXY_URL if settings.DOWNLOAD_USE_PROXY else None,
    }
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    
    metadata = {
        "video_id": video_id,
        "title": info.get("title", ""),
        "description": info.get("description", ""),
        "uploader": info.get("uploader", ""),
        "uploader_id": info.get("uploader_id", ""),
        "upload_date": info.get("upload_date", ""),
        "duration": info.get("duration", 0),
        "view_count": info.get("view_count", 0),
        "like_count": info.get("like_count", 0),
        "tags": info.get("tags", []),
        "categories": info.get("categories", []),
        "language": info.get("language", ""),
        "extracted_at": datetime.now().isoformat()
    }
    
    meta_path = os.path.join(meta_dir, f"{video_id}.json")
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    
    return meta_path
```

### 失败回滚

```python
def _cleanup_files(self, file_paths):
    """清理已下载的文件（原子回滚）"""
    for path in file_paths:
        if path and os.path.exists(path):
            try:
                os.remove(path)
                logger.debug(f"已清理文件: {path}")
            except OSError as e:
                logger.warning(f"清理文件失败: {path}, error={e}")
```

## 简化模式：SimpleVideoDownloader

`core/simple_video_downloader.py` 只下载 MP4 视频文件，跳过字幕和元数据。

```python
class SimpleVideoDownloader:
    def download(self, url: str, video_id: str, output_dir: str = None) -> Dict:
        """简化下载：仅MP4视频"""
        
        if output_dir is None:
            output_dir = settings.SIMPLE_DOWNLOAD_DIR
        os.makedirs(output_dir, exist_ok=True)
        
        output_template = os.path.join(output_dir, f"{video_id}.%(ext)s")
        
        ydl_opts = {
            'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
            'outtmpl': output_template,
            'quiet': True,
            'merge_output_format': 'mp4',
            'proxy': settings.PROXY_URL if settings.DOWNLOAD_USE_PROXY else None,
        }
        
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
            
            video_path = self._find_downloaded_file(output_dir, video_id)
            
            return {
                "success": True,
                "video_id": video_id,
                "video_path": video_path,
                "file_size": os.path.getsize(video_path)
            }
        except Exception as e:
            self._cleanup_failed(output_dir, video_id)
            return {"success": False, "video_id": video_id, "error": str(e)}
```

**与标准模式的关键差异**：

| 特性 | 标准模式 | 简化模式 |
|------|----------|----------|
| 产出物 | 音频 + 字幕 + 元数据 | MP4 视频 |
| 目录结构 | `batch/audio/`, `batch/captions/`, `batch/meta/` | 单一目录 |
| 文件命名 | `{video_id}.{ext}` | `{video_id}.mp4` |
| 字幕处理 | 下载 + 清洗 | 跳过 |
| 元数据 | JSON 生成 | 跳过 |
| 后续流程 | → UploadProcessor → 云存储 | → SFTPUploadProcessor → SFTP |

## 目录结构设计

标准模式按批次组织：

```
output/
├── 20260412_001/          # 批次目录
│   ├── audio/
│   │   ├── dQw4w9WgXcQ.m4a
│   │   └── ...
│   ├── captions/
│   │   ├── dQw4w9WgXcQ.srt
│   │   └── ...
│   └── meta/
│       ├── dQw4w9WgXcQ.json
│       └── ...
├── 20260412_002/
│   └── ...
```

简化模式平铺存放：

```
simple_download/
├── dQw4w9WgXcQ.mp4
├── abc123def.mp4
└── ...
```

## yt-dlp 关键配置

```python
# common/config.py 中的下载相关配置
DOWNLOAD_USE_PROXY = True
PROXY_URL = "socks5://127.0.0.1:1080"

# yt-dlp 分片并发下载
YTDLP_CONCURRENT_FRAGMENTS = 4     # 并发分片数

# 下载并发
DOWNLOAD_MAX_CONCURRENT_WORKERS = 10  # 线程池大小
```

**代理配置要点**：YouTube 下载通常需要代理，配置通过 `ydl_opts['proxy']` 传递给 yt-dlp，支持 HTTP/SOCKS5 代理。

## 文件查找辅助

yt-dlp 的实际输出文件扩展名不完全可控，需要通过文件系统查找：

```python
def _find_downloaded_file(self, directory, video_id):
    """在目录中查找指定video_id的文件"""
    for filename in os.listdir(directory):
        name, ext = os.path.splitext(filename)
        if name == video_id or name.startswith(f"{video_id}."):
            return os.path.join(directory, filename)
    
    raise FileNotFoundError(f"未找到视频文件: video_id={video_id}, dir={directory}")
```

## 实战经验总结

1. **原子下载是核心保障**：任一文件下载失败即全部回滚，避免出现不完整的 1:0:1 或 0:1:1 情况
2. **字幕语言优先级**：`zh-Hans > zh-CN > zh`，确保优先获取简体中文
3. **writeautomaticsub=False**：必须显式关闭自动生成字幕，否则会混入 ASR 结果
4. **分片并发下载**：`concurrent_fragment_downloads=4` 可显著加速大文件下载
5. **文件查找而非构造路径**：yt-dlp 可能输出 `.m4a`/`.webm`/`.opus` 等不同格式，必须用 glob 查找
6. **字幕清洗不可省略**：部分频道的字幕文件包含繁体和拼音标注，不清洗会影响数据质量
