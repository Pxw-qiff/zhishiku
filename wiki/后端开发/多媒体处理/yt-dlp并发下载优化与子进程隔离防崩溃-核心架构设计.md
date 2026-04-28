# yt-dlp并发下载优化与子进程隔离防崩溃 — 核心架构设计

**摘要**：yt-dlp并发下载优化与子进程隔离防崩溃的核心架构设计部分。
**标签**：#编程 #Python #yt-dlp #并发下载 #子进程隔离 #崩溃防护
**创建日期**：2026-04-09
**来源**：从 [[yt-dlp并发下载优化与子进程隔离防崩溃]] 拆分

---

## 核心架构设计

### 子进程隔离架构

```python
# core/download_video.py
import subprocess
import json
import os
import tempfile
import time
import logging
from typing import Dict, Any, Optional, List, Tuple
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass

logger = logging.getLogger(__name__)

@dataclass
class DownloadConfig:
    """下载配置"""
    video_url: str
    output_dir: str
    video_id: str
    proxy_url: Optional[str] = None
    max_concurrent_fragments: int = 8
    download_timeout: int = 1800  # 30分钟超时
    subprocess_timeout: int = 2400  # 40分钟子进程超时
    max_retries: int = 3
    quality_preference: str = "best[height<=720]"

class VideoDownloader:
    """
    视频下载器（子进程隔离版本）
    
    设计原理：
    1. 主进程负责任务调度和结果处理
    2. 子进程执行实际的yt-dlp下载操作
    3. 通过JSON文件进行进程间通信
    4. 支持超时控制和异常恢复
    """
    
    def __init__(self):
        self.temp_dir = tempfile.gettempdir()
        self.download_script_path = self._prepare_download_script()
    
    def download_video(self, config: DownloadConfig) -> Dict[str, Any]:
        """
        下载视频（主入口方法）
        
        Args:
            config: 下载配置
            
        Returns:
            下载结果字典
        """
        logger.info(f"开始下载视频: url={config.video_url}, id={config.video_id}")
        
        result = {
            "success": False,
            "video_id": config.video_id,
            "video_url": config.video_url,
            "downloaded_files": {},
            "metadata": {},
            "error": None,
            "retry_count": 0
        }
        
        for attempt in range(config.max_retries + 1):
            try:
                result["retry_count"] = attempt
                
                # 执行子进程下载
                download_result = self._execute_subprocess_download(config)
                
                if download_result["success"]:
                    result.update(download_result)
                    logger.info(f"视频下载成功: id={config.video_id}, attempt={attempt}")
                    return result
                else:
                    logger.warning(f"下载尝试失败: id={config.video_id}, attempt={attempt}, error={download_result.get('error')}")
                    result["error"] = download_result.get("error")
                    
                    if attempt < config.max_retries:
                        retry_delay = min(60 * (2 ** attempt), 300)  # 指数退避，最大5分钟
                        logger.info(f"等待{retry_delay}秒后重试...")
                        time.sleep(retry_delay)
            
            except Exception as e:
                logger.error(f"下载异常: id={config.video_id}, attempt={attempt}, error={e}")
                result["error"] = str(e)
                
                if attempt < config.max_retries:
                    time.sleep(30)  # 异常后等待30秒
        
        logger.error(f"视频下载最终失败: id={config.video_id}, retries={config.max_retries}")
        return result
    
    def _execute_subprocess_download(self, config: DownloadConfig) -> Dict[str, Any]:
        """执行子进程下载"""
        # 创建临时通信文件
        comm_file = os.path.join(self.temp_dir, f"yt_dlp_comm_{config.video_id}_{int(time.time())}.json")
        
        try:
            # 准备子进程参数
            subprocess_args = self._build_subprocess_args(config, comm_file)
            
            # 启动子进程
            logger.debug(f"启动下载子进程: cmd={subprocess_args[:3]}...")  # 只记录前几个参数
            
            process = subprocess.Popen(
                subprocess_args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=config.output_dir
            )
            
            # 等待子进程完成（带超时）
            try:
                stdout, stderr = process.communicate(timeout=config.subprocess_timeout)
                return_code = process.returncode
                
                logger.debug(f"子进程结束: return_code={return_code}")
                
                # 读取通信文件结果
                if os.path.exists(comm_file):
                    with open(comm_file, 'r', encoding='utf-8') as f:
                        result = json.load(f)
                    
                    # 附加进程信息
                    result["subprocess_info"] = {
                        "return_code": return_code,
                        "stdout": stdout[-1000:] if stdout else "",  # 只保留最后1000字符
                        "stderr": stderr[-1000:] if stderr else ""
                    }
                    
                    return result
                else:
                    return {
                        "success": False,
                        "error": f"通信文件不存在，子进程可能崩溃: return_code={return_code}",
                        "subprocess_info": {
                            "return_code": return_code,
                            "stdout": stdout,
                            "stderr": stderr
                        }
                    }
            
            except subprocess.TimeoutExpired:
                # 超时，强制终止子进程
                logger.warning(f"子进程超时，强制终止: video_id={config.video_id}")
                process.kill()
                try:
                    process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                
                return {
                    "success": False,
                    "error": f"下载超时({config.subprocess_timeout}秒)，子进程已终止"
                }
        
        finally:
            # 清理临时文件
            if os.path.exists(comm_file):
                try:
                    os.remove(comm_file)
                except Exception as e:
                    logger.warning(f"清理通信文件失败: {e}")
    
    def _build_subprocess_args(self, config: DownloadConfig, comm_file: str) -> List[str]:
        """构建子进程参数"""
        args = [
            "python", self.download_script_path,
            "--video-url", config.video_url,
            "--output-dir", config.output_dir,
            "--video-id", config.video_id,
            "--comm-file", comm_file,
            "--max-concurrent-fragments", str(config.max_concurrent_fragments),
            "--download-timeout", str(config.download_timeout),
            "--quality", config.quality_preference
        ]
        
        if config.proxy_url:
            args.extend(["--proxy", config.proxy_url])
        
        return args
    
    def _prepare_download_script(self) -> str:
        """准备下载脚本文件"""
        script_path = os.path.join(self.temp_dir, "yt_dlp_subprocess.py")
        
        # 检查脚本是否已存在且是最新的
        if os.path.exists(script_path):
            return script_path
        
        # 创建下载脚本
        script_content = self._generate_download_script()
        
        with open(script_path, 'w', encoding='utf-8') as f:
            f.write(script_content)
        
        logger.info(f"下载脚本已创建: {script_path}")
        return script_path
    
    def _generate_download_script(self) -> str:
        """生成独立的下载脚本内容"""
        return '''#!/usr/bin/env python
"""
yt-dlp下载子进程脚本

独立运行在子进程中，通过JSON文件与主进程通信
支持并发分片下载和完整的错误处理
"""

import sys
import os
import json
import argparse
import tempfile
import time
from pathlib import Path
import subprocess

def setup_logging():
    import logging
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[
            logging.StreamHandler(sys.stdout)
        ]
    )
    return logging.getLogger(__name__)

def download_with_yt_dlp(args):
    """使用yt-dlp下载视频"""
    logger = setup_logging()
    
    result = {
        "success": False,
        "video_id": args.video_id,
        "downloaded_files": {},
        "metadata": {},
        "error": None,
        "download_info": {}
    }
    
    try:
        # 构建yt-dlp命令
        yt_dlp_cmd = [
            "yt-dlp",
            "--extract-flat", "false",
            "--write-info-json",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs", "zh-Hans,zh-Hant,zh,en",
            "--convert-subs", "srt",
            "--embed-metadata",
            "--add-metadata",
            "--format", args.quality,
            "--concurrent-fragments", str(args.max_concurrent_fragments),
            "--output", os.path.join(args.output_dir, f"{args.video_id}.%(ext)s")
        ]
        
        # 添加代理参数
        if args.proxy:
            yt_dlp_cmd.extend(["--proxy", args.proxy])
        
        # 添加URL
        yt_dlp_cmd.append(args.video_url)
        
        logger.info(f"执行yt-dlp命令: {' '.join(yt_dlp_cmd[:5])}...")
        
        # 执行yt-dlp
        process = subprocess.Popen(
            yt_dlp_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=args.output_dir
        )
        
        # 实时读取输出
        output_lines = []
        while True:
            line = process.stdout.readline()
            if line:
                output_lines.append(line.strip())
                logger.info(f"yt-dlp: {line.strip()}")
            elif process.poll() is not None:
                break
        
        return_code = process.returncode
        logger.info(f"yt-dlp进程结束: return_code={return_code}")
        
        if return_code == 0:
            # 下载成功，查找下载的文件
            downloaded_files = find_downloaded_files(args.output_dir, args.video_id)
            
            if downloaded_files:
                result["success"] = True
                result["downloaded_files"] = downloaded_files
                result["download_info"] = {
                    "output_lines": output_lines[-50:],  # 保留最后50行输出
                    "return_code": return_code
                }
                
                # 读取元数据
                info_file = downloaded_files.get("info")
                if info_file and os.path.exists(info_file):
                    try:
                        with open(info_file, 'r', encoding='utf-8') as f:
                            metadata = json.load(f)
                        result["metadata"] = extract_video_metadata(metadata)
                    except Exception as e:
                        logger.warning(f"读取元数据失败: {e}")
                
                logger.info(f"下载成功: files={list(downloaded_files.keys())}")
            else:
                result["error"] = "yt-dlp执行成功但未找到下载文件"
        else:
            result["error"] = f"yt-dlp执行失败: return_code={return_code}"
            result["download_info"] = {
                "output_lines": output_lines,
                "return_code": return_code
            }
    
    except Exception as e:
        result["error"] = f"下载异常: {str(e)}"
        logger.error(f"下载异常: {e}", exc_info=True)
    
    return result

def find_downloaded_files(output_dir: str, video_id: str) -> dict:
    """查找下载的文件"""
    downloaded_files = {}
    
    # 可能的文件扩展名
    extensions = {
        "video": [".mp4", ".mkv", ".webm", ".m4a", ".mp3"],
        "subtitle": [".srt", ".vtt"],
        "info": [".info.json"]
    }
    
    for file_type, exts in extensions.items():
        for ext in exts:
            # 尝试不同的文件名模式
            patterns = [
                f"{video_id}{ext}",
                f"{video_id}.zh-Hans{ext}",
                f"{video_id}.zh{ext}"
            ]
            
            for pattern in patterns:
                file_path = os.path.join(output_dir, pattern)
                if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
                    downloaded_files[file_type] = file_path
                    break
            
            if file_type in downloaded_files:
                break
    
    return downloaded_files

def extract_video_metadata(info_dict: dict) -> dict:
    """提取视频元数据"""
    return {
        "title": info_dict.get("title", ""),
        "description": info_dict.get("description", ""),
        "duration": info_dict.get("duration"),
        "view_count": info_dict.get("view_count"),
        "upload_date": info_dict.get("upload_date"),
        "uploader": info_dict.get("uploader", ""),
        "channel": info_dict.get("channel", ""),
        "format": info_dict.get("format", ""),
        "resolution": info_dict.get("resolution"),
        "fps": info_dict.get("fps"),
        "filesize": info_dict.get("filesize"),
        "video_id": info_dict.get("id", ""),
        "original_url": info_dict.get("original_url", ""),
        "thumbnail": info_dict.get("thumbnail")
    }

def write_result(comm_file: str, result: dict):
    """写入通信结果文件"""
    try:
        with open(comm_file, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"写入结果文件失败: {e}", file=sys.stderr)

def main():
    parser = argparse.ArgumentParser(description='yt-dlp下载子进程')
    parser.add_argument('--video-url', required=True, help='视频URL')
    parser.add_argument('--output-dir', required=True, help='输出目录')
    parser.add_argument('--video-id', required=True, help='视频ID')
    parser.add_argument('--comm-file', required=True, help='通信文件路径')
    parser.add_argument('--max-concurrent-fragments', type=int, default=8, help='最大并发分片数')
    parser.add_argument('--download-timeout', type=int, default=1800, help='下载超时时间')
    parser.add_argument('--quality', default='best[height<=720]', help='质量偏好')
    parser.add_argument('--proxy', help='代理URL')
    
    args = parser.parse_args()
    
    # 确保输出目录存在
    os.makedirs(args.output_dir, exist_ok=True)
    
    # 执行下载
    result = download_with_yt_dlp(args)
    
    # 写入结果
    write_result(args.comm_file, result)
    
    # 返回适当的退出码
    sys.exit(0 if result["success"] else 1)

if __name__ == "__main__":
    main()
'''
```


## 相关页面
- [[yt-dlp并发下载优化与子进程隔离防崩溃]] — 总览