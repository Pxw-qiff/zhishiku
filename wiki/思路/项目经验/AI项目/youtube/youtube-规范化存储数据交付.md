---
title: YouTube-10TB - 规范化存储与数据交付体系
category: 项目经验
direction: AI项目
project: YouTube-10TB
tags:
  - JSON Schema
  - 目录结构
  - 元数据
  - yt-dlp
  - 清单文件
  - 数据规范
scenes:
  - 海量视频文件的标准化目录管理
  - 数据交付需要严格的Schema验证
  - 下载的视频怎么组织目录让别人能用
pitfalls:
  - 文件名特殊字符导致路径错误
  - 清单文件与实际文件不一致
  - 目录嵌套过深导致Windows路径超限
  - 元数据字段缺失
related:
  - type: 上下游
    doc: 项目经验/AI项目/youtube-视频格式降级智能过滤
    note: 过滤通过的视频由本模块存储
  - type: 上下游
    doc: 项目经验/AI项目/youtube-TOS分片上传断点续传
    note: 本模块生成的文件由TOS上传模块处理
capabilities:
  - JSON Schema数据验证
  - 关键词→视频目录结构规范
  - 清单文件自动生成
created: 2025-06-13
complexity: ⭐⭐
---
# YouTube-10TB - 规范化存储与数据交付体系

## 背景与问题

### 业务场景
每天下载10TB视频，需要按统一规范存储到本地和TOS对象存储。客户端需要能够理解目录结构和元数据格式，实现自动化处理。

### 核心问题
1. **目录结构混乱**：不同关键词、不同任务下载的视频混在一起，无法分类管理
2. **元数据不完整**：yt-dlp返回的元数据字段不统一，下游处理报错
3. **数据交付不规范**：客户收到的数据没有清单文件，无法验证完整性

## 方案设计

### 三层规范

```
1. 目录结构规范：keyword_id/video_id/  固定两级目录
2. 元数据规范：  JSON Schema校验每个视频的元数据
3. 清单文件规范：manifest.json 记录关键词下所有视频清单
```

## 实现过程

### 1. 目录结构规范

```
output/
├── {keyword_id}/                    # 以keyword_id命名（安全路径）
│   ├── {video_id}/                  # 以video_id命名
│   │   ├── {video_id}.mp4          # 视频文件
│   │   ├── {video_id}_metadata.json # 视频元数据
│   │   └── {video_id}_thumbnail.jpg # 缩略图（可选）
│   ├── {video_id}/
│   │   ├── ...
│   └── manifest.json               # 关键词清单文件
├── {keyword_id}/
│   ├── ...
└── download_summary.json           # 全局下载摘要
```

路径生成逻辑：

```python
class StorageManager:
    """存储管理器 - 规范化目录和文件管理"""
    
    def get_video_output_path(self, keyword_id, video_id):
        """生成视频存储路径"""
        # 清理不安全字符
        safe_keyword = self._sanitize_path(keyword_id)
        safe_video = self._sanitize_path(video_id)
        
        video_dir = os.path.join(Config.OUTPUT_DIR, safe_keyword, safe_video)
        os.makedirs(video_dir, exist_ok=True)
        return video_dir
    
    def _sanitize_path(self, name):
        """清理路径中的特殊字符"""
        # 移除/替换 Windows不允许的字符
        invalid_chars = '<>:"/\\|?*'
        for char in invalid_chars:
            name = name.replace(char, '_')
        # 限制长度（Windows MAX_PATH=260）
        return name[:100]
```

### 2. 视频元数据Schema验证

```python
class JSONValidator:
    """JSON数据验证器"""
    
    @staticmethod
    def get_video_metadata_schema():
        """视频元数据验证规则"""
        return {
            'type': 'object',
            'required': ['id', 'title', 'url', 'duration', 'uploader'],
            'properties': {
                'id': {'type': 'string', 'minLength': 1, 'description': 'YouTube视频ID'},
                'title': {'type': 'string', 'minLength': 1, 'description': '视频标题'},
                'url': {'type': 'string', 'format': 'uri', 'description': '视频URL'},
                'duration': {'type': 'number', 'minimum': 0, 'description': '时长(秒)'},
                'uploader': {'type': 'string', 'description': '上传者'},
                'upload_date': {'type': 'string', 'pattern': '^\\d{8}$', 'description': '上传日期YYYYMMDD'},
                'view_count': {'type': 'integer', 'minimum': 0, 'description': '观看次数'},
                'like_count': {'type': 'integer', 'minimum': 0, 'description': '点赞数'},
                'description': {'type': 'string', 'description': '视频描述'},
                'thumbnail': {'type': 'string', 'format': 'uri', 'description': '缩略图URL'},
                'format': {'type': 'string', 'description': '视频格式'},
                'resolution': {'type': 'string', 'description': '分辨率'},
                'filesize': {'type': 'number', 'minimum': 0, 'description': '文件大小(字节)'},
                'download_time': {'type': 'string', 'description': '下载时间ISO格式'},
                'keyword': {'type': 'string', 'description': '搜索关键词'},
                'server_ip': {'type': 'string', 'description': '下载服务器IP'}
            }
        }
    
    @staticmethod
    def validate_video_metadata(data):
        """验证视频元数据"""
        schema = JSONValidator.get_video_metadata_schema()
        try:
            jsonschema.validate(data, schema)
            return True, None
        except jsonschema.ValidationError as e:
            return False, str(e.message)
```

### 3. 清单文件（manifest.json）

```python
def generate_manifest(self, keyword_id, keyword, videos):
    """生成关键词清单文件"""
    manifest = {
        'keyword_id': keyword_id,
        'keyword': keyword,
        'total_videos': len(videos),
        'generated_at': datetime.now().isoformat(),
        'server_ip': self.server_ip,
        'videos': []
    }
    
    for video in videos:
        manifest['videos'].append({
            'video_id': video['id'],
            'title': video.get('title', ''),
            'duration': video.get('duration', 0),
            'file_path': f"{video['id']}/{video['id']}.mp4",
            'metadata_path': f"{video['id']}/{video['id']}_metadata.json",
            'filesize': video.get('filesize', 0),
            'upload_status': video.get('upload_status', 'pending')
        })
    
    manifest_path = os.path.join(Config.OUTPUT_DIR, keyword_id, 'manifest.json')
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    
    return manifest_path
```

### 4. 清单文件Schema验证

```python
@staticmethod
def get_manifest_schema():
    """清单文件验证规则"""
    return {
        'type': 'object',
        'required': ['keyword_id', 'keyword', 'total_videos', 'generated_at', 'videos'],
        'properties': {
            'keyword_id': {'type': 'string'},
            'keyword': {'type': 'string'},
            'total_videos': {'type': 'integer', 'minimum': 0},
            'generated_at': {'type': 'string'},
            'server_ip': {'type': 'string'},
            'videos': {
                'type': 'array',
                'items': {
                    'type': 'object',
                    'required': ['video_id', 'file_path'],
                    'properties': {
                        'video_id': {'type': 'string'},
                        'title': {'type': 'string'},
                        'file_path': {'type': 'string'},
                        'metadata_path': {'type': 'string'},
                        'filesize': {'type': 'number'},
                        'upload_status': {'type': 'string'}
                    }
                }
            }
        }
    }
```

### 5. TOS对象存储路径映射

```python
def get_tos_object_key(self, keyword_id, video_id, filename):
    """生成TOS对象存储的key"""
    # 本地路径: output/keyword_id/video_id/video_id.mp4
    # TOS路径:  videos/keyword_id/video_id/video_id.mp4
    return f"videos/{keyword_id}/{video_id}/{filename}"
```

### 6. 自定义JSON编码器

Flask应用中处理特殊类型的JSON序列化：

```python
class CustomJSONEncoder(json.JSONEncoder):
    """自定义JSON编码器 - 支持datetime和Decimal"""
    def default(self, obj):
        if isinstance(obj, datetime):
            return obj.isoformat()
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)
```

## 遇到的问题与解决

### 问题1：文件名特殊字符
**现象**：视频标题包含`<>:"/\|?*`等字符，作为文件名在Windows上报错。
**解决**：`_sanitize_path` 将所有不安全字符替换为下划线，并限制长度100字符。使用video_id（11位字母数字）而非标题作为目录名，从根本上避免问题。

### 问题2：元数据字段缺失
**现象**：部分视频yt-dlp返回的元数据没有`uploader`或`view_count`字段。
**解决**：Schema中只对5个核心字段（id/title/url/duration/uploader）设置`required`，其他字段允许缺失。缺失字段在写入时用默认值填充。

### 问题3：清单文件与实际文件不一致
**现象**：部分视频下载失败但仍被写入manifest，导致manifest中的file_path指向不存在的文件。
**解决**：manifest在所有视频下载完成后再生成（而非边下载边写），只包含`upload_status='success'`的视频。

## 可复用经验

### 适用场景
- **批量数据交付**：任何需要交付给客户的批量数据集
- **爬虫数据管理**：图片/视频/文档的标准化存储
- **数据完整性验证**：JSON Schema保证数据格式统一

### 设计要点
1. **用ID而非标题做目录名**：ID是安全的ASCII字符，标题可能包含任意Unicode
2. **Schema验证前置**：在写入前验证，而非交付后发现格式错误
3. **清单文件最后生成**：所有下载完成后再生成manifest，确保数据一致
4. **路径映射统一**：本地路径和TOS路径保持同构，便于对照检查
