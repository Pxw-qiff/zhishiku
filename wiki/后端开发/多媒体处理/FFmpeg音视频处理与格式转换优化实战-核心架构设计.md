# FFmpeg音视频处理与格式转换优化实战 — 核心架构设计

**摘要**：FFmpeg音视频处理与格式转换优化实战的核心架构设计部分。
**标签**：#编程 #多媒体 #FFmpeg #音视频处理 #格式转换 #批量处理 #性能优化
**创建日期**：2026-04-09
**来源**：从 [[FFmpeg音视频处理与格式转换优化实战]] 拆分

---

## 核心架构设计

### FFmpeg命令构建器

```python
# core/ffmpeg_commander.py
import subprocess
import os
import time
import json
import logging
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
import re

logger = logging.getLogger(__name__)

class OutputFormat(Enum):
    """输出格式枚举"""
    MP4_H264 = "mp4_h264"
    MP3_AUDIO = "mp3_audio"
    AAC_AUDIO = "aac_audio"
    WEBM_VP9 = "webm_vp9"
    THUMBNAIL = "thumbnail"

class QualityPreset(Enum):
    """质量预设枚举"""
    HIGH_QUALITY = "high"      # 高质量，文件较大
    BALANCED = "balanced"      # 平衡质量和大小
    COMPRESSED = "compressed"  # 高压缩，文件较小
    FAST = "fast"             # 快速编码，质量一般

@dataclass
class FFmpegConfig:
    """FFmpeg配置"""
    input_file: str
    output_file: str
    output_format: OutputFormat
    quality_preset: QualityPreset = QualityPreset.BALANCED
    
    # 视频参数
    video_codec: str = "libx264"
    video_bitrate: Optional[str] = None
    video_resolution: Optional[str] = None  # 例如: "1280x720"
    video_fps: Optional[int] = None
    
    # 音频参数  
    audio_codec: str = "aac"
    audio_bitrate: str = "128k"
    audio_sample_rate: int = 44100
    
    # 高级参数
    hardware_acceleration: bool = False
    gpu_codec: Optional[str] = None  # "h264_nvenc", "h264_qsv"等
    preset: str = "medium"  # ultrafast, superfast, veryfast, faster, fast, medium, slow, slower, veryslow
    crf: Optional[int] = None  # 恒定质量因子 (0-51)
    
    # 处理参数
    start_time: Optional[str] = None  # 开始时间 "00:01:30"
    duration: Optional[str] = None    # 持续时间 "00:02:00"
    
    # 其他参数
    overwrite: bool = True
    extra_options: List[str] = None

class FFmpegCommander:
    """
    FFmpeg命令构建器
    
    功能：
    1. 根据配置生成优化的FFmpeg命令
    2. 支持多种输出格式和质量预设
    3. 硬件加速和性能优化
    4. 智能参数调整
    """
    
    def __init__(self):
        self.ffmpeg_path = self._find_ffmpeg_executable()
        self.hardware_info = self._detect_hardware_capabilities()
    
    def build_command(self, config: FFmpegConfig) -> List[str]:
        """构建FFmpeg命令"""
        cmd = [self.ffmpeg_path]
        
        # 硬件加速配置
        if config.hardware_acceleration:
            hw_args = self._build_hardware_args(config)
            cmd.extend(hw_args)
        
        # 输入文件
        if config.start_time:
            cmd.extend(["-ss", config.start_time])
        
        cmd.extend(["-i", config.input_file])
        
        # 输出参数
        output_args = self._build_output_args(config)
        cmd.extend(output_args)
        
        # 覆盖参数
        if config.overwrite:
            cmd.append("-y")
        
        # 额外参数
        if config.extra_options:
            cmd.extend(config.extra_options)
        
        # 输出文件
        cmd.append(config.output_file)
        
        return cmd
    
    def _build_hardware_args(self, config: FFmpegConfig) -> List[str]:
        """构建硬件加速参数"""
        args = []
        
        if config.gpu_codec and config.gpu_codec in self.hardware_info.get("supported_encoders", []):
            # NVIDIA GPU加速
            if "nvenc" in config.gpu_codec:
                args.extend(["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"])
            # Intel Quick Sync加速
            elif "qsv" in config.gpu_codec:
                args.extend(["-hwaccel", "qsv", "-hwaccel_output_format", "qsv"])
            # AMD GPU加速
            elif "amf" in config.gpu_codec:
                args.extend(["-hwaccel", "d3d11va", "-hwaccel_output_format", "d3d11"])
        
        return args
    
    def _build_output_args(self, config: FFmpegConfig) -> List[str]:
        """构建输出参数"""
        args = []
        
        if config.output_format == OutputFormat.MP4_H264:
            args.extend(self._build_video_args(config))
            args.extend(self._build_audio_args(config))
        
        elif config.output_format == OutputFormat.MP3_AUDIO:
            args.extend(["-vn"])  # 禁用视频
            args.extend(self._build_mp3_args(config))
        
        elif config.output_format == OutputFormat.AAC_AUDIO:
            args.extend(["-vn"])  # 禁用视频
            args.extend(self._build_aac_args(config))
        
        elif config.output_format == OutputFormat.THUMBNAIL:
            args.extend(self._build_thumbnail_args(config))
        
        # 持续时间
        if config.duration:
            args.extend(["-t", config.duration])
        
        return args
    
    def _build_video_args(self, config: FFmpegConfig) -> List[str]:
        """构建视频编码参数"""
        args = []
        
        # 视频编解码器
        if config.hardware_acceleration and config.gpu_codec:
            args.extend(["-c:v", config.gpu_codec])
        else:
            args.extend(["-c:v", config.video_codec])
        
        # 质量预设调整
        if config.quality_preset == QualityPreset.HIGH_QUALITY:
            args.extend(["-preset", "slow", "-crf", "18"])
        elif config.quality_preset == QualityPreset.BALANCED:
            args.extend(["-preset", "medium", "-crf", "23"])
        elif config.quality_preset == QualityPreset.COMPRESSED:
            args.extend(["-preset", "slow", "-crf", "28"])
        elif config.quality_preset == QualityPreset.FAST:
            args.extend(["-preset", "fast", "-crf", "23"])
        
        # 自定义CRF
        if config.crf is not None:
            # 移除预设中的CRF设置
            if "-crf" in args:
                crf_index = args.index("-crf")
                args[crf_index + 1] = str(config.crf)
            else:
                args.extend(["-crf", str(config.crf)])
        
        # 自定义比特率（优先于CRF）
        if config.video_bitrate:
            # 移除CRF设置，使用比特率
            if "-crf" in args:
                crf_index = args.index("-crf")
                del args[crf_index:crf_index + 2]
            args.extend(["-b:v", config.video_bitrate])
        
        # 分辨率
        if config.video_resolution:
            args.extend(["-s", config.video_resolution])
        
        # 帧率
        if config.video_fps:
            args.extend(["-r", str(config.video_fps)])
        
        # 像素格式
        args.extend(["-pix_fmt", "yuv420p"])
        
        return args
    
    def _build_audio_args(self, config: FFmpegConfig) -> List[str]:
        """构建音频编码参数"""
        args = []
        
        args.extend(["-c:a", config.audio_codec])
        args.extend(["-b:a", config.audio_bitrate])
        args.extend(["-ar", str(config.audio_sample_rate)])
        args.extend(["-ac", "2"])  # 立体声
        
        return args
    
    def _build_mp3_args(self, config: FFmpegConfig) -> List[str]:
        """构建MP3音频参数"""
        args = []
        
        args.extend(["-c:a", "libmp3lame"])
        
        # 根据质量预设调整参数
        if config.quality_preset == QualityPreset.HIGH_QUALITY:
            args.extend(["-q:a", "0"])  # VBR最高质量
        elif config.quality_preset == QualityPreset.BALANCED:
            args.extend(["-b:a", "192k"])
        elif config.quality_preset == QualityPreset.COMPRESSED:
            args.extend(["-b:a", "128k"])
        else:
            args.extend(["-b:a", "160k"])
        
        args.extend(["-ar", str(config.audio_sample_rate)])
        
        return args
    
    def _build_aac_args(self, config: FFmpegConfig) -> List[str]:
        """构建AAC音频参数"""
        args = []
        
        args.extend(["-c:a", "aac"])
        args.extend(["-b:a", config.audio_bitrate])
        args.extend(["-ar", str(config.audio_sample_rate)])
        args.extend(["-ac", "2"])
        
        return args
    
    def _build_thumbnail_args(self, config: FFmpegConfig) -> List[str]:
        """构建缩略图参数"""
        args = []
        
        args.extend(["-vf", "scale=320:240:force_original_aspect_ratio=decrease"])
        args.extend(["-vframes", "1"])
        args.extend(["-f", "image2"])
        
        return args
    
    def _find_ffmpeg_executable(self) -> str:
        """查找FFmpeg可执行文件"""
        # 常见的FFmpeg安装路径
        possible_paths = [
            "ffmpeg",  # 系统PATH中
            "/usr/bin/ffmpeg",  # Linux标准路径
            "/usr/local/bin/ffmpeg",  # Linux本地安装
            "C:\\ffmpeg\\bin\\ffmpeg.exe",  # Windows常见路径
            "C:\\Program Files\\ffmpeg\\bin\\ffmpeg.exe"
        ]
        
        for path in possible_paths:
            try:
                result = subprocess.run(
                    [path, "-version"],
                    capture_output=True,
                    text=True,
                    timeout=5
                )
                if result.returncode == 0:
                    logger.info(f"找到FFmpeg: {path}")
                    return path
            except (subprocess.SubprocessError, FileNotFoundError):
                continue
        
        raise FileNotFoundError("未找到FFmpeg可执行文件，请确认FFmpeg已正确安装")
    
    def _detect_hardware_capabilities(self) -> Dict[str, Any]:
        """检测硬件加速能力"""
        capabilities = {
            "supported_encoders": [],
            "supported_decoders": [],
            "gpu_available": False
        }
        
        try:
            # 检测支持的编码器
            result = subprocess.run(
                [self.ffmpeg_path, "-encoders"],
                capture_output=True,
                text=True,
                timeout=10
            )
            
            if result.returncode == 0:
                output = result.stdout
                
                # 检测NVIDIA编码器
                if "h264_nvenc" in output:
                    capabilities["supported_encoders"].append("h264_nvenc")
                    capabilities["gpu_available"] = True
                
                # 检测Intel Quick Sync编码器
                if "h264_qsv" in output:
                    capabilities["supported_encoders"].append("h264_qsv")
                
                # 检测AMD编码器
                if "h264_amf" in output:
                    capabilities["supported_encoders"].append("h264_amf")
                    capabilities["gpu_available"] = True
        
        except Exception as e:
            logger.warning(f"检测硬件能力失败: {e}")
        
        logger.info(f"硬件能力: {capabilities}")
        return capabilities
    
    def estimate_output_size(self, config: FFmpegConfig, input_duration: float) -> Optional[int]:
        """估算输出文件大小（字节）"""
        try:
            if config.output_format == OutputFormat.MP4_H264:
                # 估算视频大小
                if config.video_bitrate:
                    video_bitrate_kbps = self._parse_bitrate(config.video_bitrate)
                else:
                    # 基于CRF估算比特率
                    crf = config.crf or self._get_default_crf(config.quality_preset)
                    video_bitrate_kbps = self._estimate_bitrate_from_crf(crf)
                
                audio_bitrate_kbps = self._parse_bitrate(config.audio_bitrate)
                
                total_bitrate_kbps = video_bitrate_kbps + audio_bitrate_kbps
                estimated_size = int(total_bitrate_kbps * 1000 / 8 * input_duration)
                
                return estimated_size
            
            elif config.output_format in [OutputFormat.MP3_AUDIO, OutputFormat.AAC_AUDIO]:
                audio_bitrate_kbps = self._parse_bitrate(config.audio_bitrate)
                estimated_size = int(audio_bitrate_kbps * 1000 / 8 * input_duration)
                
                return estimated_size
        
        except Exception as e:
            logger.warning(f"估算文件大小失败: {e}")
        
        return None
    
    def _parse_bitrate(self, bitrate_str: str) -> int:
        """解析比特率字符串，返回kbps"""
        if bitrate_str.endswith('k') or bitrate_str.endswith('K'):
            return int(bitrate_str[:-1])
        elif bitrate_str.endswith('m') or bitrate_str.endswith('M'):
            return int(bitrate_str[:-1]) * 1000
        else:
            return int(bitrate_str)
    
    def _get_default_crf(self, quality_preset: QualityPreset) -> int:
        """获取质量预设对应的默认CRF"""
        crf_map = {
            QualityPreset.HIGH_QUALITY: 18,
            QualityPreset.BALANCED: 23,
            QualityPreset.COMPRESSED: 28,
            QualityPreset.FAST: 23
        }
        return crf_map.get(quality_preset, 23)
    
    def _estimate_bitrate_from_crf(self, crf: int) -> int:
        """基于CRF估算比特率（粗略估算）"""
        # 这是一个简化的估算公式，实际比特率会根据内容复杂度变化
        if crf <= 18:
            return 4000  # 高质量
        elif crf <= 23:
            return 2000  # 中等质量
        elif crf <= 28:
            return 1000  # 压缩质量
        else:
            return 500   # 低质量
```

### 音视频处理执行器

```python
# core/ffmpeg_processor.py
import subprocess
import os
import time
import json
import re
import threading
from typing import Dict, Any, Optional, Callable, List
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import psutil

@dataclass
class ProcessingResult:
    """处理结果"""
    success: bool
    input_file: str
    output_file: str
    processing_time: float = 0.0
    original_size: int = 0
    output_size: int = 0
    compression_ratio: float = 0.0
    error_message: Optional[str] = None
    ffmpeg_output: Optional[str] = None

class FFmpegProcessor:
    """
    FFmpeg处理执行器
    
    功能：
    1. 执行FFmpeg命令并监控进程
    2. 实时进度追踪和回调
    3. 错误处理和重试机制
    4. 资源使用监控
    """
    
    def __init__(self, max_concurrent_processes: int = 4):
        self.commander = FFmpegCommander()
        self.max_concurrent_processes = max_concurrent_processes
        self.active_processes: Dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()
    
    def process_video(self, config: FFmpegConfig, 
                     progress_callback: Optional[Callable] = None,
                     timeout: int = 3600) -> ProcessingResult:
        """处理单个视频文件"""
        start_time = time.time()
        
        result = ProcessingResult(
            success=False,
            input_file=config.input_file,
            output_file=config.output_file
        )
        
        # 检查输入文件
        if not os.path.exists(config.input_file):
            result.error_message = f"输入文件不存在: {config.input_file}"
            return result
        
        result.original_size = os.path.getsize(config.input_file)
        
        # 创建输出目录
        output_dir = os.path.dirname(config.output_file)
        os.makedirs(output_dir, exist_ok=True)
        
        try:
            # 构建FFmpeg命令
            cmd = self.commander.build_command(config)
            
            logger.info(f"开始处理: {config.input_file}")
            logger.debug(f"FFmpeg命令: {' '.join(cmd)}")
            
            # 执行FFmpeg命令
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                universal_newlines=True
            )
            
            # 注册活跃进程
            process_id = str(id(process))
            with self._lock:
                self.active_processes[process_id] = process
            
            try:
                # 监控进程输出和进度
                ffmpeg_output = self._monitor_process(
                    process, config.input_file, progress_callback, timeout
                )
                
                return_code = process.returncode
                
                if return_code == 0:
                    # 处理成功
                    result.success = True
                    result.processing_time = time.time() - start_time
                    result.ffmpeg_output = ffmpeg_output
                    
                    # 计算输出文件信息
                    if os.path.exists(config.output_file):
                        result.output_size = os.path.getsize(config.output_file)
                        if result.original_size > 0:
                            result.compression_ratio = result.output_size / result.original_size
                    
                    logger.info(f"处理完成: {config.output_file}, "
                               f"用时: {result.processing_time:.1f}s, "
                               f"压缩比: {result.compression_ratio:.2f}")
                else:
                    result.error_message = f"FFmpeg退出码: {return_code}"
                    result.ffmpeg_output = ffmpeg_output
                    logger.error(f"处理失败: {config.input_file}, {result.error_message}")
            
            finally:
                # 清理活跃进程记录
                with self._lock:
                    self.active_processes.pop(process_id, None)
        
        except subprocess.TimeoutExpired:
            result.error_message = f"处理超时({timeout}秒)"
            logger.error(result.error_message)
            
            # 强制终止进程
            try:
                process.kill()
                process.wait(timeout=10)
            except:
                pass
        
        except Exception as e:
            result.error_message = f"处理异常: {e}"
            logger.error(f"处理异常: {config.input_file}, {e}")
        
        return result
    
    def _monitor_process(self, process: subprocess.Popen, input_file: str,
                        progress_callback: Optional[Callable], timeout: int) -> str:
        """监控FFmpeg进程输出"""
        output_lines = []
        duration_seconds = None
        
        try:
            # 尝试获取视频时长
            duration_seconds = self._get_video_duration(input_file)
        except:
            pass
        
        start_time = time.time()
        
        while True:
            # 检查超时
            if time.time() - start_time > timeout:
                process.terminate()
                time.sleep(5)
                if process.poll() is None:
                    process.kill()
                raise subprocess.TimeoutExpired(process.args, timeout)
            
            # 读取输出
            try:
                line = process.stdout.readline()
                if not line:
                    if process.poll() is not None:
                        break
                    continue
                
                line = line.strip()
                output_lines.append(line)
                
                # 解析进度信息
                if progress_callback and duration_seconds:
                    progress = self._parse_progress(line, duration_seconds)
                    if progress is not None:
                        progress_callback(progress)
                
                # 记录关键日志
                if any(keyword in line.lower() for keyword in ['error', 'failed', 'invalid']):
                    logger.warning(f"FFmpeg警告: {line}")
            
            except Exception as e:
                logger.debug(f"读取FFmpeg输出异常: {e}")
                break
        
        # 等待进程结束
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
        
        return '\n'.join(output_lines)
    
    def _get_video_duration(self, video_file: str) -> Optional[float]:
        """获取视频时长（秒）"""
        try:
            cmd = [
                self.commander.ffmpeg_path.replace('ffmpeg', 'ffprobe'),
                '-v', 'quiet',
                '-print_format', 'json',
                '-show_format',
                video_file
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            
            if result.returncode == 0:
                info = json.loads(result.stdout)
                duration = float(info['format']['duration'])
                return duration
        
        except Exception as e:
            logger.debug(f"获取视频时长失败: {e}")
        
        return None
    
    def _parse_progress(self, line: str, total_duration: float) -> Optional[float]:
        """解析FFmpeg进度信息"""
        # 匹配时间进度: time=00:01:23.45
        time_match = re.search(r'time=(\d{2}):(\d{2}):(\d{2})\.(\d{2})', line)
        if time_match:
            hours = int(time_match.group(1))
            minutes = int(time_match.group(2))
            seconds = int(time_match.group(3))
            centiseconds = int(time_match.group(4))
            
            current_seconds = hours * 3600 + minutes * 60 + seconds + centiseconds / 100
            progress = min(current_seconds / total_duration, 1.0)
            
            return progress
        
        return None
    
    def batch_process(self, configs: List[FFmpegConfig],
                     progress_callback: Optional[Callable] = None) -> List[ProcessingResult]:
        """批量处理视频文件"""
        results = []
        
        logger.info(f"开始批量处理: {len(configs)}个文件")
        
        with ThreadPoolExecutor(max_workers=self.max_concurrent_processes) as executor:
            # 提交所有任务
            future_to_config = {
                executor.submit(self.process_video, config, progress_callback): config
                for config in configs
            }
            
            # 收集结果
            for future in as_completed(future_to_config):
                config = future_to_config[future]
                try:
                    result = future.result()
                    results.append(result)
                    
                    status = "成功" if result.success else "失败"
                    logger.info(f"批量处理 - {os.path.basename(config.input_file)}: {status}")
                
                except Exception as e:
                    logger.error(f"批量处理异常: {config.input_file}, error={e}")
                    error_result = ProcessingResult(
                        success=False,
                        input_file=config.input_file,
                        output_file=config.output_file,
                        error_message=str(e)
                    )
                    results.append(error_result)
        
        success_count = sum(1 for r in results if r.success)
        logger.info(f"批量处理完成: {success_count}/{len(results)} 成功")
        
        return results
    
    def terminate_all_processes(self):
        """终止所有活跃的FFmpeg进程"""
        with self._lock:
            active_count = len(self.active_processes)
            
            for process_id, process in self.active_processes.items():
                try:
                    process.terminate()
                    logger.info(f"终止FFmpeg进程: {process_id}")
                except Exception as e:
                    logger.warning(f"终止进程失败: {process_id}, {e}")
            
            # 等待进程结束
            time.sleep(3)
            
            # 强制杀死未结束的进程
            for process_id, process in self.active_processes.items():
                try:
                    if process.poll() is None:
                        process.kill()
                        logger.warning(f"强制杀死FFmpeg进程: {process_id}")
                except:
                    pass
            
            self.active_processes.clear()
        
        logger.info(f"已终止{active_count}个FFmpeg进程")
    
    def get_system_resource_usage(self) -> Dict[str, float]:
        """获取系统资源使用情况"""
        try:
            cpu_percent = psutil.cpu_percent(interval=1)
            memory_info = psutil.virtual_memory()
            
            return {
                "cpu_percent": cpu_percent,
                "memory_percent": memory_info.percent,
                "memory_available_gb": memory_info.available / (1024**3),
                "active_ffmpeg_processes": len(self.active_processes)
            }
        
        except Exception as e:
            logger.warning(f"获取系统资源使用情况失败: {e}")
            return {}
```

### 智能参数优化器

```python
# core/ffmpeg_optimizer.py
import os
import json
import logging
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
import statistics

logger = logging.getLogger(__name__)

@dataclass
class OptimizationMetrics:
    """优化指标"""
    file_size_mb: float
    processing_time_seconds: float
    compression_ratio: float
    quality_score: Optional[float] = None  # 如果有质量评估
    bitrate_kbps: Optional[float] = None

class FFmpegOptimizer:
    """
    FFmpeg参数优化器
    
    功能：
    1. 基于输入文件特征优化参数
    2. 历史数据学习和参数调整
    3. 质量和性能的平衡优化
    4. 硬件资源适配
    """
    
    def __init__(self):
        self.optimization_history: List[Dict[str, Any]] = []
        self.file_type_patterns: Dict[str, Dict[str, Any]] = {}
    
    def optimize_config(self, input_file: str, target_format: OutputFormat,
                       target_quality: QualityPreset = QualityPreset.BALANCED,
                       size_constraint: Optional[int] = None) -> FFmpegConfig:
        """优化FFmpeg配置"""
        
        # 分析输入文件
        file_info = self._analyze_input_file(input_file)
        
        # 基础配置
        base_config = FFmpegConfig(
            input_file=input_file,
            output_file=self._generate_output_filename(input_file, target_format),
            output_format=target_format,
            quality_preset=target_quality
        )
        
        # 基于文件特征优化
        optimized_config = self._optimize_based_on_file_info(base_config, file_info)
        
        # 基于历史数据优化
        optimized_config = self._optimize_based_on_history(optimized_config, file_info)
        
        # 基于大小限制优化
        if size_constraint:
            optimized_config = self._optimize_for_size_constraint(
                optimized_config, file_info, size_constraint
            )
        
        # 硬件适配优化
        optimized_config = self._optimize_for_hardware(optimized_config)
        
        logger.info(f"配置优化完成: {input_file}")
        
        return optimized_config
    
    def _analyze_input_file(self, input_file: str) -> Dict[str, Any]:
        """分析输入文件特征"""
        file_info = {
            "file_size_mb": os.path.getsize(input_file) / (1024 * 1024),
            "file_extension": os.path.splitext(input_file)[1].lower(),
            "duration_seconds": None,
            "resolution": None,
            "bitrate_kbps": None,
            "fps": None,
            "has_audio": True,
            "complexity_score": 1.0  # 内容复杂度评分
        }
        
        try:
            # 使用ffprobe获取详细信息
            metadata = self._get_file_metadata(input_file)
            
            if metadata:
                file_info.update({
                    "duration_seconds": metadata.get("duration"),
                    "resolution": metadata.get("resolution"),
                    "bitrate_kbps": metadata.get("bitrate"),
                    "fps": metadata.get("fps"),
                    "has_audio": metadata.get("has_audio", True)
                })
                
                # 计算内容复杂度
                file_info["complexity_score"] = self._calculate_complexity_score(metadata)
        
        except Exception as e:
            logger.warning(f"分析文件特征失败: {e}")
        
        return file_info
    
    def _get_file_metadata(self, input_file: str) -> Optional[Dict[str, Any]]:
        """获取文件元数据"""
        try:
            cmd = [
                "ffprobe",
                "-v", "quiet",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                input_file
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            
            if result.returncode == 0:
                data = json.loads(result.stdout)
                
                metadata = {}
                
                # 解析format信息
                format_info = data.get("format", {})
                if "duration" in format_info:
                    metadata["duration"] = float(format_info["duration"])
                if "bit_rate" in format_info:
                    metadata["bitrate"] = int(format_info["bit_rate"]) / 1000  # 转换为kbps
                
                # 解析streams信息
                video_stream = None
                audio_stream = None
                
                for stream in data.get("streams", []):
                    if stream.get("codec_type") == "video" and not video_stream:
                        video_stream = stream
                    elif stream.get("codec_type") == "audio" and not audio_stream:
                        audio_stream = stream
                
                if video_stream:
                    width = video_stream.get("width")
                    height = video_stream.get("height")
                    if width and height:
                        metadata["resolution"] = f"{width}x{height}"
                    
                    fps_str = video_stream.get("r_frame_rate", "0/1")
                    if "/" in fps_str:
                        num, den = fps_str.split("/")
                        if int(den) > 0:
                            metadata["fps"] = int(num) / int(den)
                
                metadata["has_audio"] = audio_stream is not None
                
                return metadata
        
        except Exception as e:
            logger.debug(f"获取元数据失败: {e}")
        
        return None
    
    def _calculate_complexity_score(self, metadata: Dict[str, Any]) -> float:
        """计算内容复杂度评分"""
        score = 1.0
        
        # 基于分辨率
        resolution = metadata.get("resolution", "")
        if "1920x1080" in resolution or "1080" in resolution:
            score *= 1.5
        elif "1280x720" in resolution or "720" in resolution:
            score *= 1.2
        elif "3840x2160" in resolution or "4K" in resolution:
            score *= 2.0
        
        # 基于帧率
        fps = metadata.get("fps", 25)
        if fps > 30:
            score *= 1.3
        elif fps > 60:
            score *= 1.6
        
        # 基于比特率
        bitrate = metadata.get("bitrate", 1000)
        if bitrate > 5000:
            score *= 1.4
        elif bitrate > 10000:
            score *= 1.8
        
        return min(score, 3.0)  # 限制最大复杂度
    
    def _optimize_based_on_file_info(self, config: FFmpegConfig, 
                                   file_info: Dict[str, Any]) -> FFmpegConfig:
        """基于文件信息优化配置"""
        
        # 根据文件大小调整处理策略
        file_size_mb = file_info.get("file_size_mb", 0)
        
        if file_size_mb > 1000:  # 大于1GB的大文件
            config.preset = "faster"  # 使用更快的预设
            if not config.hardware_acceleration:
                config.hardware_acceleration = True  # 启用硬件加速
        elif file_size_mb < 50:  # 小于50MB的小文件
            config.preset = "slow"  # 使用更慢但质量更好的预设
        
        # 根据分辨率调整参数
        resolution = file_info.get("resolution", "")
        if "1920x1080" in resolution and config.output_format == OutputFormat.MP4_H264:
            if config.quality_preset == QualityPreset.BALANCED:
                config.crf = 23
                config.video_bitrate = None  # 使用CRF而不是固定比特率
        
        # 根据内容复杂度调整CRF
        complexity_score = file_info.get("complexity_score", 1.0)
        if complexity_score > 1.5 and config.crf:
            config.crf = max(config.crf - 2, 18)  # 复杂内容降低CRF提高质量
        
        # 根据时长调整策略
        duration = file_info.get("duration_seconds", 0)
        if duration > 3600:  # 超过1小时的长视频
            config.preset = "faster"  # 优先速度
        
        return config
    
    def _optimize_based_on_history(self, config: FFmpegConfig, 
                                  file_info: Dict[str, Any]) -> FFmpegConfig:
        """基于历史数据优化配置"""
        
        if not self.optimization_history:
            return config
        
        # 寻找相似的历史记录
        similar_records = self._find_similar_records(file_info)
        
        if similar_records:
            # 分析最优参数
            best_record = min(similar_records, 
                            key=lambda x: x.get("processing_time", float('inf')))
            
            # 应用历史最优参数
            if "optimal_crf" in best_record:
                config.crf = best_record["optimal_crf"]
            
            if "optimal_preset" in best_record:
                config.preset = best_record["optimal_preset"]
            
            logger.debug(f"应用历史优化参数: CRF={config.crf}, Preset={config.preset}")
        
        return config
    
    def _find_similar_records(self, file_info: Dict[str, Any]) -> List[Dict[str, Any]]:
        """查找相似的历史记录"""
        similar_records = []
        
        target_size = file_info.get("file_size_mb", 0)
        target_resolution = file_info.get("resolution", "")
        
        for record in self.optimization_history:
            # 文件大小相似性（±50%）
            record_size = record.get("file_size_mb", 0)
            if record_size > 0:
                size_ratio = abs(target_size - record_size) / record_size
                if size_ratio > 0.5:
                    continue
            
            # 分辨率相似性
            record_resolution = record.get("resolution", "")
            if target_resolution and record_resolution:
                if target_resolution != record_resolution:
                    continue
            
            similar_records.append(record)
        
        return similar_records[-10:]  # 返回最近的10条相似记录
    
    def _optimize_for_size_constraint(self, config: FFmpegConfig, file_info: Dict[str, Any],
                                    size_constraint: int) -> FFmpegConfig:
        """基于大小限制优化配置"""
        
        duration = file_info.get("duration_seconds", 0)
        if duration <= 0:
            return config
        
        # 计算目标比特率
        target_bitrate_kbps = (size_constraint * 8) / (duration * 1000)  # 转换为kbps
        
        # 为音频预留比特率
        audio_bitrate_kbps = self.commander._parse_bitrate(config.audio_bitrate)
        video_bitrate_kbps = max(target_bitrate_kbps - audio_bitrate_kbps, 200)
        
        # 设置视频比特率
        config.video_bitrate = f"{int(video_bitrate_kbps)}k"
        config.crf = None  # 使用比特率而不是CRF
        
        # 如果比特率过低，调整其他参数
        if video_bitrate_kbps < 500:
            config.video_resolution = "1280x720"  # 降低分辨率
            config.video_fps = 24  # 降低帧率
            config.preset = "slow"  # 使用更好的压缩
        
        logger.info(f"大小限制优化: 目标大小={size_constraint/1024/1024:.1f}MB, "
                   f"视频比特率={video_bitrate_kbps:.0f}kbps")
        
        return config
    
    def _optimize_for_hardware(self, config: FFmpegConfig) -> FFmpegConfig:
        """基于硬件配置优化"""
        
        # 检查系统资源
        try:
            cpu_count = os.cpu_count() or 4
            
            # 根据CPU核心数调整线程设置
            if hasattr(config, 'threads'):
                config.threads = min(cpu_count, 8)
            
            # 检查是否有可用的GPU加速
            if self.commander.hardware_info.get("gpu_available"):
                if not config.hardware_acceleration:
                    config.hardware_acceleration = True
                
                # 选择合适的GPU编码器
                supported_encoders = self.commander.hardware_info.get("supported_encoders", [])
                if "h264_nvenc" in supported_encoders:
                    config.gpu_codec = "h264_nvenc"
                elif "h264_qsv" in supported_encoders:
                    config.gpu_codec = "h264_qsv"
        
        except Exception as e:
            logger.warning(f"硬件优化失败: {e}")
        
        return config
    
    def _generate_output_filename(self, input_file: str, target_format: OutputFormat) -> str:
        """生成输出文件名"""
        base_name = os.path.splitext(input_file)[0]
        
        if target_format == OutputFormat.MP4_H264:
            return f"{base_name}_converted.mp4"
        elif target_format == OutputFormat.MP3_AUDIO:
            return f"{base_name}_audio.mp3"
        elif target_format == OutputFormat.AAC_AUDIO:
            return f"{base_name}_audio.aac"
        elif target_format == OutputFormat.THUMBNAIL:
            return f"{base_name}_thumb.jpg"
        else:
            return f"{base_name}_output.mp4"
    
    def record_optimization_result(self, config: FFmpegConfig, result: ProcessingResult,
                                 file_info: Dict[str, Any]):
        """记录优化结果"""
        
        record = {
            "timestamp": time.time(),
            "file_size_mb": file_info.get("file_size_mb", 0),
            "resolution": file_info.get("resolution", ""),
            "duration_seconds": file_info.get("duration_seconds", 0),
            "complexity_score": file_info.get("complexity_score", 1.0),
            
            # 配置参数
            "crf": config.crf,
            "preset": config.preset,
            "video_bitrate": config.video_bitrate,
            "hardware_acceleration": config.hardware_acceleration,
            
            # 结果指标
            "processing_time": result.processing_time,
            "compression_ratio": result.compression_ratio,
            "success": result.success
        }
        
        self.optimization_history.append(record)
        
        # 限制历史记录长度
        if len(self.optimization_history) > 1000:
            self.optimization_history = self.optimization_history[-1000:]
        
        # 更新文件类型模式
        self._update_file_type_patterns(file_info, config, result)
    
    def _update_file_type_patterns(self, file_info: Dict[str, Any], 
                                  config: FFmpegConfig, result: ProcessingResult):
        """更新文件类型处理模式"""
        
        file_ext = file_info.get("file_extension", "")
        resolution = file_info.get("resolution", "")
        
        pattern_key = f"{file_ext}_{resolution}"
        
        if pattern_key not in self.file_type_patterns:
            self.file_type_patterns[pattern_key] = {
                "samples": 0,
                "avg_processing_time": 0,
                "avg_compression_ratio": 0,
                "best_crf": config.crf,
                "best_preset": config.preset
            }
        
        pattern = self.file_type_patterns[pattern_key]
        
        # 更新平均值
        pattern["samples"] += 1
        pattern["avg_processing_time"] = (
            (pattern["avg_processing_time"] * (pattern["samples"] - 1) + result.processing_time) 
            / pattern["samples"]
        )
        pattern["avg_compression_ratio"] = (
            (pattern["avg_compression_ratio"] * (pattern["samples"] - 1) + result.compression_ratio)
            / pattern["samples"]
        )
        
        # 如果这次处理效果更好，更新最佳参数
        if result.success and result.processing_time < pattern["avg_processing_time"]:
            pattern["best_crf"] = config.crf
            pattern["best_preset"] = config.preset
    
    def get_optimization_recommendations(self) -> List[str]:
        """获取优化建议"""
        recommendations = []
        
        if len(self.optimization_history) < 10:
            return ["需要更多处理记录来提供优化建议"]
        
        recent_records = self.optimization_history[-50:]
        
        # 分析成功率
        success_rate = sum(1 for r in recent_records if r.get("success", False)) / len(recent_records)
        if success_rate < 0.9:
            recommendations.append("处理成功率较低，建议检查输入文件质量或调整参数")
        
        # 分析处理时间
        processing_times = [r["processing_time"] for r in recent_records if r.get("success", False)]
        if processing_times:
            avg_time = statistics.mean(processing_times)
            if avg_time > 300:  # 超过5分钟
                recommendations.append("处理时间较长，建议启用硬件加速或使用faster预设")
        
        # 分析压缩效果
        compression_ratios = [r["compression_ratio"] for r in recent_records if r.get("success", False)]
        if compression_ratios:
            avg_ratio = statistics.mean(compression_ratios)
            if avg_ratio > 0.8:
                recommendations.append("压缩效果不明显，建议调整CRF值或使用更严格的压缩设置")
            elif avg_ratio < 0.3:
                recommendations.append("压缩比过高可能影响质量，建议适当提高CRF值")
        
        # 硬件加速建议
        hw_usage = sum(1 for r in recent_records if r.get("hardware_acceleration", False))
        if hw_usage / len(recent_records) < 0.5 and self.commander.hardware_info.get("gpu_available"):
            recommendations.append("系统支持硬件加速但使用率不高，建议更多启用GPU加速")
        
        return recommendations if recommendations else ["当前处理参数配置良好"]

# 全局优化器实例
ffmpeg_optimizer = FFmpegOptimizer()
```


## 相关页面
- [[FFmpeg音视频处理与格式转换优化实战]] — 总览