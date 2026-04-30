---
title: FFmpeg音频提取错误处理实战
category: 编程
direction: 多媒体
tech: FFmpeg
tags:
  - FFmpeg
  - 音频处理
  - 错误处理
  - 编码兼容
created: 2026-04-09
complexity: ⭐⭐
project: audio-check-two
---

# FFmpeg音频提取错误处理实战

> 全面处理FFmpeg音频提取中的编码格式、容器格式、损坏文件等各种异常情况

## 业务背景

在批量音频检测场景中，需要从各种视频文件中提取音频：
- 用户上传的视频格式多样：MP4、AVI、MOV、MKV、WMV等
- 编码标准不统一：H.264、H.265、VP9、老旧编码等
- 文件质量参差不齐：损坏文件、不完整文件、非标准编码
- 音频轨道复杂：多音轨、无音轨、损坏音轨

**核心挑战**：
- FFmpeg命令执行失败时需要精准的错误分类和处理
- 不同错误类型需要不同的重试策略和备用方案
- 保证批量处理的稳定性，避免单个文件错误影响整体流程

## 业务规则与数据设计

### 错误分类体系

```python
class AudioExtractionError(Exception):
    """音频提取错误基类"""
    pass

class FileNotFoundError(AudioExtractionError):
    """文件不存在错误"""
    pass

class UnsupportedFormatError(AudioExtractionError):
    """不支持的格式错误"""
    pass

class CorruptedFileError(AudioExtractionError):
    """文件损坏错误"""
    pass

class NoAudioStreamError(AudioExtractionError):
    """无音频流错误"""
    pass

class EncodingError(AudioExtractionError):
    """编码错误"""
    pass

class FFmpegExecutionError(AudioExtractionError):
    """FFmpeg执行错误"""
    pass
```

### 错误模式匹配

```python
ERROR_PATTERNS = {
    'file_not_found': [
        r'No such file or directory',
        r'could not find codec parameters',
        r'Invalid data found when processing input'
    ],
    'unsupported_format': [
        r'Unknown format',
        r'Operation not permitted',
        r'Invalid argument'
    ],
    'corrupted_file': [
        r'moov atom not found',
        r'Invalid data found',
        r'Header missing',
        r'truncated file'
    ],
    'no_audio_stream': [
        r'Stream map .* matches no streams',
        r'Cannot find a matching stream',
        r'No audio streams found'
    ],
    'encoding_error': [
        r'Conversion failed',
        r'Error while decoding',
        r'Invalid encoder'
    ]
}
```

## 完整实现流程

### 步骤1：FFmpeg命令构建和执行

**基础音频提取服务**：

```python
import subprocess
import os
import logging
import tempfile
from pathlib import Path
from typing import Optional, Tuple, List
import re

class AudioService:
    """音频提取服务"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.temp_dir = tempfile.gettempdir()
        
        # FFmpeg可执行文件路径检查
        self.ffmpeg_path = self._find_ffmpeg()
        
    def _find_ffmpeg(self) -> str:
        """查找FFmpeg可执行文件"""
        possible_paths = [
            'ffmpeg',  # PATH中的ffmpeg
            'ffmpeg.exe',  # Windows
            '/usr/bin/ffmpeg',  # Linux标准路径
            '/usr/local/bin/ffmpeg',  # 自编译路径
            './bin/ffmpeg',  # 项目本地路径
        ]
        
        for path in possible_paths:
            try:
                result = subprocess.run(
                    [path, '-version'], 
                    capture_output=True, 
                    timeout=5,
                    check=True
                )
                if result.returncode == 0:
                    self.logger.info(f"找到FFmpeg: {path}")
                    return path
            except (subprocess.SubprocessError, FileNotFoundError):
                continue
        
        raise RuntimeError("未找到FFmpeg可执行文件，请确保已安装FFmpeg")
    
    def extract_audio(self, video_path: str, output_dir: str = None) -> str:
        """
        从视频文件提取音频
        
        Args:
            video_path: 视频文件路径
            output_dir: 输出目录，默认为临时目录
            
        Returns:
            提取的音频文件路径
            
        Raises:
            AudioExtractionError: 各种音频提取错误
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"视频文件不存在: {video_path}")
        
        # 生成输出路径
        video_name = Path(video_path).stem
        if output_dir is None:
            output_dir = self.temp_dir
        os.makedirs(output_dir, exist_ok=True)
        
        audio_path = os.path.join(output_dir, f"{video_name}.wav")
        
        try:
            # 尝试标准提取
            self._extract_with_retries(video_path, audio_path)
            
            # 验证输出文件
            self._validate_audio_file(audio_path)
            
            self.logger.info(f"音频提取成功: {audio_path}")
            return audio_path
            
        except Exception as e:
            # 清理可能生成的不完整文件
            if os.path.exists(audio_path):
                try:
                    os.remove(audio_path)
                except:
                    pass
            
            # 重新抛出具体的错误类型
            raise self._classify_error(str(e), video_path)
    
    def _extract_with_retries(self, video_path: str, audio_path: str) -> None:
        """带重试机制的音频提取"""
        
        # 策略1：标准提取（最常用）
        strategies = [
            self._strategy_standard,
            self._strategy_force_audio,
            self._strategy_best_audio_stream,
            self._strategy_compatible_format,
            self._strategy_raw_copy
        ]
        
        last_error = None
        for i, strategy in enumerate(strategies, 1):
            try:
                self.logger.debug(f"尝试策略 {i}: {strategy.__name__}")
                strategy(video_path, audio_path)
                return  # 成功则直接返回
                
            except Exception as e:
                last_error = e
                self.logger.warning(f"策略 {i} 失败: {e}")
                
                # 清理失败的输出文件
                if os.path.exists(audio_path):
                    try:
                        os.remove(audio_path)
                    except:
                        pass
                
                continue
        
        # 所有策略都失败
        raise FFmpegExecutionError(f"所有提取策略均失败，最后错误: {last_error}")
    
    def _strategy_standard(self, video_path: str, audio_path: str) -> None:
        """策略1：标准音频提取"""
        cmd = [
            self.ffmpeg_path,
            '-i', video_path,
            '-vn',  # 禁用视频
            '-acodec', 'pcm_s16le',  # 16位PCM编码
            '-ar', '16000',  # 16kHz采样率
            '-ac', '1',  # 单声道
            '-y',  # 覆盖输出文件
            audio_path
        ]
        
        self._execute_ffmpeg_command(cmd)
    
    def _strategy_force_audio(self, video_path: str, audio_path: str) -> None:
        """策略2：强制音频提取（忽略错误）"""
        cmd = [
            self.ffmpeg_path,
            '-err_detect', 'ignore_err',  # 忽略错误
            '-i', video_path,
            '-vn',
            '-acodec', 'pcm_s16le',
            '-ar', '16000',
            '-ac', '1',
            '-avoid_negative_ts', 'make_zero',  # 避免负时间戳
            '-y',
            audio_path
        ]
        
        self._execute_ffmpeg_command(cmd)
    
    def _strategy_best_audio_stream(self, video_path: str, audio_path: str) -> None:
        """策略3：选择最佳音频流"""
        # 先检查音频流信息
        audio_streams = self._get_audio_streams(video_path)
        
        if not audio_streams:
            raise NoAudioStreamError("文件中没有音频流")
        
        # 选择最佳音频流（通常是第一个）
        best_stream = audio_streams[0]
        
        cmd = [
            self.ffmpeg_path,
            '-i', video_path,
            '-map', f'0:a:{best_stream["index"]}',  # 映射特定音频流
            '-acodec', 'pcm_s16le',
            '-ar', '16000',
            '-ac', '1',
            '-y',
            audio_path
        ]
        
        self._execute_ffmpeg_command(cmd)
    
    def _strategy_compatible_format(self, video_path: str, audio_path: str) -> None:
        """策略4：兼容格式转换"""
        cmd = [
            self.ffmpeg_path,
            '-i', video_path,
            '-vn',
            '-acodec', 'libmp3lame',  # 使用MP3编码器
            '-ab', '128k',  # 128k比特率
            '-ar', '16000',
            '-ac', '1',
            '-y',
            audio_path.replace('.wav', '.mp3')  # 临时使用MP3格式
        ]
        
        mp3_path = audio_path.replace('.wav', '.mp3')
        self._execute_ffmpeg_command(cmd)
        
        # 再转换为WAV
        cmd2 = [
            self.ffmpeg_path,
            '-i', mp3_path,
            '-acodec', 'pcm_s16le',
            '-y',
            audio_path
        ]
        
        try:
            self._execute_ffmpeg_command(cmd2)
        finally:
            # 清理临时MP3文件
            if os.path.exists(mp3_path):
                os.remove(mp3_path)
    
    def _strategy_raw_copy(self, video_path: str, audio_path: str) -> None:
        """策略5：原始音频复制（无转码）"""
        cmd = [
            self.ffmpeg_path,
            '-i', video_path,
            '-vn',
            '-acodec', 'copy',  # 直接复制，不转码
            '-y',
            audio_path.replace('.wav', '.aac')  # 保持原格式
        ]
        
        raw_path = audio_path.replace('.wav', '.aac')
        self._execute_ffmpeg_command(cmd)
        
        # 再转换为标准WAV
        cmd2 = [
            self.ffmpeg_path,
            '-i', raw_path,
            '-acodec', 'pcm_s16le',
            '-ar', '16000',
            '-ac', '1',
            '-y',
            audio_path
        ]
        
        try:
            self._execute_ffmpeg_command(cmd2)
        finally:
            if os.path.exists(raw_path):
                os.remove(raw_path)
```

### 步骤2：错误分类和处理

**智能错误识别和分类**：

```python
def _execute_ffmpeg_command(self, cmd: List[str], timeout: int = 300) -> None:
    """执行FFmpeg命令"""
    try:
        self.logger.debug(f"执行FFmpeg命令: {' '.join(cmd)}")
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True
        )
        
        if result.stderr:
            self.logger.debug(f"FFmpeg stderr: {result.stderr}")
            
    except subprocess.TimeoutExpired:
        raise FFmpegExecutionError(f"FFmpeg执行超时 ({timeout}秒)")
        
    except subprocess.CalledProcessError as e:
        error_output = e.stderr or e.stdout or str(e)
        self.logger.error(f"FFmpeg执行失败: {error_output}")
        raise FFmpegExecutionError(error_output)

def _classify_error(self, error_message: str, video_path: str) -> AudioExtractionError:
    """根据错误信息分类错误类型"""
    error_lower = error_message.lower()
    
    # 文件不存在或无法访问
    for pattern in ERROR_PATTERNS['file_not_found']:
        if re.search(pattern.lower(), error_lower):
            return FileNotFoundError(f"文件不存在或无法访问: {video_path}")
    
    # 不支持的格式
    for pattern in ERROR_PATTERNS['unsupported_format']:
        if re.search(pattern.lower(), error_lower):
            return UnsupportedFormatError(f"不支持的视频格式: {video_path}")
    
    # 文件损坏
    for pattern in ERROR_PATTERNS['corrupted_file']:
        if re.search(pattern.lower(), error_lower):
            return CorruptedFileError(f"视频文件损坏: {video_path}")
    
    # 无音频流
    for pattern in ERROR_PATTERNS['no_audio_stream']:
        if re.search(pattern.lower(), error_lower):
            return NoAudioStreamError(f"视频文件无音频流: {video_path}")
    
    # 编码错误
    for pattern in ERROR_PATTERNS['encoding_error']:
        if re.search(pattern.lower(), error_lower):
            return EncodingError(f"音频编码失败: {video_path}")
    
    # 其他FFmpeg错误
    return FFmpegExecutionError(f"FFmpeg执行错误: {error_message}")

def _get_audio_streams(self, video_path: str) -> List[dict]:
    """获取视频文件的音频流信息"""
    cmd = [
        self.ffmpeg_path,
        '-i', video_path,
        '-hide_banner',
        '-v', 'quiet',
        '-print_format', 'json',
        '-show_streams',
        '-select_streams', 'a'  # 只显示音频流
    ]
    
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        import json
        data = json.loads(result.stdout)
        
        streams = []
        for i, stream in enumerate(data.get('streams', [])):
            streams.append({
                'index': i,
                'codec': stream.get('codec_name'),
                'sample_rate': stream.get('sample_rate'),
                'channels': stream.get('channels'),
                'duration': stream.get('duration')
            })
        
        return streams
        
    except Exception as e:
        self.logger.warning(f"获取音频流信息失败: {e}")
        return []

def _validate_audio_file(self, audio_path: str) -> None:
    """验证生成的音频文件"""
    if not os.path.exists(audio_path):
        raise FFmpegExecutionError("音频文件未生成")
    
    # 检查文件大小
    file_size = os.path.getsize(audio_path)
    if file_size < 1024:  # 小于1KB认为异常
        raise FFmpegExecutionError("生成的音频文件过小，可能损坏")
    
    # 使用FFmpeg验证文件完整性
    cmd = [
        self.ffmpeg_path,
        '-v', 'error',
        '-i', audio_path,
        '-f', 'null',
        '-'
    ]
    
    try:
        result = subprocess.run(
            cmd, 
            capture_output=True, 
            text=True, 
            timeout=30,
            check=True
        )
        
        if result.stderr and 'error' in result.stderr.lower():
            raise FFmpegExecutionError(f"音频文件验证失败: {result.stderr}")
            
    except subprocess.TimeoutExpired:
        raise FFmpegExecutionError("音频文件验证超时")
    except subprocess.CalledProcessError as e:
        raise FFmpegExecutionError(f"音频文件验证失败: {e.stderr}")
```

### 步骤3：批量处理中的错误恢复

**错误恢复和统计**：

```python
from dataclasses import dataclass
from typing import Dict, Any
from collections import defaultdict

@dataclass
class ProcessingStats:
    """处理统计信息"""
    total_files: int = 0
    successful: int = 0
    failed: int = 0
    error_breakdown: Dict[str, int] = None
    
    def __post_init__(self):
        if self.error_breakdown is None:
            self.error_breakdown = defaultdict(int)

class BatchAudioProcessor:
    """批量音频处理器"""
    
    def __init__(self):
        self.audio_service = AudioService()
        self.logger = logging.getLogger(__name__)
        self.stats = ProcessingStats()
        
    def process_batch(self, video_files: List[str], 
                     output_dir: str = None,
                     continue_on_error: bool = True) -> ProcessingStats:
        """
        批量处理视频文件
        
        Args:
            video_files: 视频文件列表
            output_dir: 输出目录
            continue_on_error: 是否在错误时继续处理
            
        Returns:
            处理统计信息
        """
        self.stats = ProcessingStats()
        self.stats.total_files = len(video_files)
        
        for i, video_file in enumerate(video_files, 1):
            try:
                self.logger.info(f"处理文件 {i}/{len(video_files)}: {video_file}")
                
                audio_path = self.audio_service.extract_audio(video_file, output_dir)
                self.stats.successful += 1
                
                self.logger.info(f"✅ 成功: {video_file} -> {audio_path}")
                
            except AudioExtractionError as e:
                self._handle_extraction_error(e, video_file, continue_on_error)
                
            except Exception as e:
                self.logger.error(f"❌ 未知错误 {video_file}: {e}", exc_info=True)
                self.stats.failed += 1
                self.stats.error_breakdown['unknown_error'] += 1
                
                if not continue_on_error:
                    raise
        
        self._log_final_stats()
        return self.stats
    
    def _handle_extraction_error(self, error: AudioExtractionError, 
                               video_file: str, continue_on_error: bool):
        """处理音频提取错误"""
        error_type = type(error).__name__
        self.stats.failed += 1
        self.stats.error_breakdown[error_type] += 1
        
        # 根据错误类型记录不同级别的日志
        if isinstance(error, NoAudioStreamError):
            self.logger.warning(f"⚠️ 无音频流: {video_file}")
        elif isinstance(error, CorruptedFileError):
            self.logger.warning(f"⚠️ 文件损坏: {video_file}")
        elif isinstance(error, UnsupportedFormatError):
            self.logger.warning(f"⚠️ 格式不支持: {video_file}")
        else:
            self.logger.error(f"❌ 提取失败: {video_file} - {error}")
        
        if not continue_on_error:
            raise error
    
    def _log_final_stats(self):
        """记录最终统计信息"""
        success_rate = (self.stats.successful / self.stats.total_files * 100) if self.stats.total_files > 0 else 0
        
        self.logger.info("=" * 60)
        self.logger.info("批量处理完成统计:")
        self.logger.info(f"总文件数: {self.stats.total_files}")
        self.logger.info(f"成功: {self.stats.successful}")
        self.logger.info(f"失败: {self.stats.failed}")
        self.logger.info(f"成功率: {success_rate:.1f}%")
        
        if self.stats.error_breakdown:
            self.logger.info("错误分类:")
            for error_type, count in self.stats.error_breakdown.items():
                self.logger.info(f"  {error_type}: {count}")
        
        self.logger.info("=" * 60)

def cleanup_temp_files(temp_dir: str = None, max_age_hours: int = 24):
    """清理临时音频文件"""
    if temp_dir is None:
        temp_dir = tempfile.gettempdir()
    
    import time
    current_time = time.time()
    max_age_seconds = max_age_hours * 3600
    
    cleaned_count = 0
    
    try:
        temp_path = Path(temp_dir)
        for file_path in temp_path.glob("*.wav"):
            try:
                file_age = current_time - file_path.stat().st_mtime
                if file_age > max_age_seconds:
                    file_path.unlink()
                    cleaned_count += 1
            except Exception:
                continue
        
        logging.info(f"清理了 {cleaned_count} 个过期临时文件")
        
    except Exception as e:
        logging.warning(f"清理临时文件失败: {e}")
```

### 步骤4：高级错误处理策略

**智能重试和降级处理**：

```python
class SmartAudioProcessor:
    """智能音频处理器"""
    
    def __init__(self):
        self.audio_service = AudioService()
        self.fallback_processors = [
            self._try_with_ffprobe_check,
            self._try_format_conversion,
            self._try_segment_extraction,
            self._try_external_tools
        ]
    
    def extract_with_fallback(self, video_path: str, output_dir: str = None) -> str:
        """带降级策略的音频提取"""
        
        # 首先尝试标准提取
        try:
            return self.audio_service.extract_audio(video_path, output_dir)
        except AudioExtractionError as e:
            logging.warning(f"标准提取失败: {e}, 尝试降级策略")
        
        # 逐一尝试降级策略
        for fallback in self.fallback_processors:
            try:
                return fallback(video_path, output_dir)
            except Exception as e:
                logging.debug(f"降级策略失败 {fallback.__name__}: {e}")
                continue
        
        raise AudioExtractionError("所有提取策略均失败")
    
    def _try_with_ffprobe_check(self, video_path: str, output_dir: str) -> str:
        """策略：先用ffprobe检查文件信息"""
        
        # 使用ffprobe获取详细信息
        file_info = self._get_file_info_with_ffprobe(video_path)
        
        if not file_info.get('has_audio', False):
            raise NoAudioStreamError("FFprobe确认文件无音频流")
        
        if file_info.get('corrupted', False):
            raise CorruptedFileError("FFprobe检测到文件损坏")
        
        # 根据文件信息调整提取参数
        custom_cmd = self._build_custom_command(video_path, output_dir, file_info)
        return self._execute_custom_extraction(custom_cmd)
    
    def _try_format_conversion(self, video_path: str, output_dir: str) -> str:
        """策略：先转换容器格式再提取音频"""
        
        # 转换为通用MP4格式
        temp_mp4 = os.path.join(tempfile.gettempdir(), f"temp_{os.getpid()}.mp4")
        
        try:
            cmd = [
                self.audio_service.ffmpeg_path,
                '-i', video_path,
                '-c', 'copy',  # 流复制，不重新编码
                '-movflags', '+faststart',
                '-y',
                temp_mp4
            ]
            
            subprocess.run(cmd, check=True, capture_output=True)
            
            # 从转换后的文件提取音频
            return self.audio_service.extract_audio(temp_mp4, output_dir)
            
        finally:
            if os.path.exists(temp_mp4):
                os.remove(temp_mp4)
    
    def _try_segment_extraction(self, video_path: str, output_dir: str) -> str:
        """策略：分段提取音频（处理超长或损坏文件）"""
        
        # 获取文件时长
        duration = self._get_file_duration(video_path)
        if duration is None or duration < 30:
            raise AudioExtractionError("文件时长获取失败或过短")
        
        # 提取前30秒作为样本
        sample_duration = min(30, duration)
        
        video_name = Path(video_path).stem
        if output_dir is None:
            output_dir = tempfile.gettempdir()
        
        audio_path = os.path.join(output_dir, f"{video_name}.wav")
        
        cmd = [
            self.audio_service.ffmpeg_path,
            '-i', video_path,
            '-t', str(sample_duration),  # 只提取指定时长
            '-vn',
            '-acodec', 'pcm_s16le',
            '-ar', '16000',
            '-ac', '1',
            '-y',
            audio_path
        ]
        
        subprocess.run(cmd, check=True, capture_output=True)
        return audio_path
    
    def _try_external_tools(self, video_path: str, output_dir: str) -> str:
        """策略：尝试使用其他工具（如moviepy）"""
        try:
            import moviepy.editor as mp
            
            video_name = Path(video_path).stem
            if output_dir is None:
                output_dir = tempfile.gettempdir()
            
            audio_path = os.path.join(output_dir, f"{video_name}.wav")
            
            # 使用moviepy提取
            video = mp.VideoFileClip(video_path)
            if video.audio is not None:
                video.audio.write_audiofile(
                    audio_path,
                    fps=16000,
                    nbytes=2,
                    codec='pcm_s16le',
                    verbose=False,
                    logger=None
                )
                video.close()
                return audio_path
            else:
                raise NoAudioStreamError("MoviePy确认无音频流")
                
        except ImportError:
            raise AudioExtractionError("MoviePy未安装，无法使用降级策略")
        except Exception as e:
            raise AudioExtractionError(f"MoviePy提取失败: {e}")
    
    def _get_file_info_with_ffprobe(self, video_path: str) -> Dict[str, Any]:
        """使用ffprobe获取文件详细信息"""
        cmd = [
            'ffprobe',
            '-v', 'quiet',
            '-print_format', 'json',
            '-show_format',
            '-show_streams',
            video_path
        ]
        
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            import json
            data = json.loads(result.stdout)
            
            # 分析音频流
            audio_streams = [s for s in data.get('streams', []) if s.get('codec_type') == 'audio']
            
            return {
                'has_audio': len(audio_streams) > 0,
                'audio_streams': len(audio_streams),
                'duration': float(data.get('format', {}).get('duration', 0)),
                'format': data.get('format', {}).get('format_name', ''),
                'corrupted': False  # 简化实现
            }
            
        except Exception:
            return {'has_audio': False, 'corrupted': True}
    
    def _get_file_duration(self, video_path: str) -> Optional[float]:
        """获取视频文件时长"""
        info = self._get_file_info_with_ffprobe(video_path)
        duration = info.get('duration', 0)
        return duration if duration > 0 else None
```

## 遇到的问题与解决过程

### 问题1：编码参数兼容性

**现象**：某些老旧视频文件使用标准参数无法提取音频

**排查过程**：
1. 发现一些老格式视频使用非标准编码参数
2. FFmpeg的默认解码器无法处理某些编码变体
3. 需要针对不同年代的视频使用不同的处理策略

**解决方案**：
- 建立编码参数兼容性数据库
- 根据文件创建时间和格式选择合适的解码参数
- 提供多种编码器作为备选方案

### 问题2：内存和超时管理

**现象**：处理大文件时出现内存不足或处理超时

**排查过程**：
1. 某些4K视频文件处理需要大量内存
2. 损坏文件可能导致FFmpeg陷入无限循环
3. 批量处理时累积的内存泄露问题

**解决方案**：
```python
def _execute_with_resource_limits(self, cmd: List[str]) -> None:
    """带资源限制的命令执行"""
    
    # 设置进程资源限制
    def set_limits():
        import resource
        # 限制内存使用（1GB）
        resource.setrlimit(resource.RLIMIT_AS, (1024*1024*1024, 1024*1024*1024))
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,  # 5分钟超时
            preexec_fn=set_limits,  # Linux/Mac
            check=True
        )
    except subprocess.TimeoutExpired:
        raise FFmpegExecutionError("处理超时，可能是文件过大或损坏")
```

### 问题3：临时文件管理混乱

**现象**：批量处理后产生大量临时文件未清理

**排查过程**：
1. 处理失败时临时文件没有被清理
2. 多进程处理时文件名冲突
3. 程序异常退出时清理逻辑未执行

**解决方案**：
- 使用上下文管理器确保文件清理
- 进程ID+时间戳生成唯一文件名
- 信号处理器捕获程序退出事件

```python
import signal
import atexit

class TempFileManager:
    def __init__(self):
        self._temp_files = set()
        # 注册清理函数
        atexit.register(self.cleanup_all)
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def create_temp_file(self, suffix='.wav'):
        import uuid
        temp_path = os.path.join(
            tempfile.gettempdir(), 
            f"audio_{uuid.uuid4().hex[:8]}{suffix}"
        )
        self._temp_files.add(temp_path)
        return temp_path
    
    def cleanup_all(self):
        for temp_file in self._temp_files.copy():
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                self._temp_files.remove(temp_file)
            except:
                pass
    
    def _signal_handler(self, signum, frame):
        self.cleanup_all()
        sys.exit(0)
```

## 可复用经验

### FFmpeg错误处理最佳实践

```python
class FFmpegErrorHandler:
    """FFmpeg错误处理最佳实践"""
    
    @staticmethod
    def create_robust_command(input_file: str, output_file: str) -> List[str]:
        """创建健壮的FFmpeg命令"""
        return [
            'ffmpeg',
            '-hide_banner',          # 隐藏版本信息
            '-loglevel', 'error',    # 只显示错误
            '-err_detect', 'careful', # 谨慎的错误检测
            '-i', input_file,
            '-vn',                   # 禁用视频
            '-acodec', 'pcm_s16le',
            '-ar', '16000',
            '-ac', '1',
            '-avoid_negative_ts', 'make_zero',  # 处理时间戳问题
            '-max_muxing_queue_size', '1024',   # 增加队列大小
            '-y',                    # 覆盖输出
            output_file
        ]
```

### 通用多媒体处理错误恢复模式

1. **分层重试策略**：标准方法 → 兼容方法 → 降级方法
2. **错误分类处理**：不同错误类型采用不同恢复策略
3. **资源限制保护**：防止单个文件消耗过多资源
4. **优雅降级机制**：无法处理时提供最小可用结果
5. **详细错误报告**：便于后续分析和改进

## 适用场景

- **视频网站后台**：用户上传视频的音频处理
- **内容审核系统**：批量音频内容检测和分析
- **媒体转换服务**：多格式视频文件的音频提取
- **音频数据挖掘**：大量视频素材的音频数据提取
- **直播录制处理**：直播回放文件的音频分离

**技术优势**：
- 全面的错误分类和针对性处理
- 多层次的降级和重试机制
- 批量处理的稳定性保障
- 详细的处理统计和错误分析
- 跨平台兼容和资源管理
