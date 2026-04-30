---
title: YouTube-10TB下载系统 项目全景文档
category: 项目经验
direction: 全栈项目
project: YouTube 10TB下载系统
tags:
  - FastAPI
  - Redis Streams
  - yt-dlp
  - 多云存储
  - 任务调度
scenes:
  - 大规模音视频数据批量采集与交付
  - YouTube视频自动下载与云存储分发
  - 50万小时级别数据处理流水线设计
pitfalls:
  - yt-dlp C层崩溃导致主进程挂掉
  - Redis Streams消息堆积与消费者组管理
  - 多云存储上传一致性保障
capabilities:
  - 双模式下载引擎（标准/简化）
  - Redis Streams 三队列流水线
  - 多云统一上传架构
  - 子进程隔离防崩溃
  - 批次乐观锁分配
related:
  - type: 互补方案
    doc: 架构设计/项目复盘/50万小时音视频数据交付项目复盘文档
    note: 复盘文档侧重架构概述与伪代码设计，本文侧重基于实际代码的项目全景与模块关系
  - type: 上下游
    doc: 云服务集成/对象存储/TOS增强客户端设计
    note: TOS客户端是本系统存储层的组件之一，本文描述其在整体架构中的位置
  - type: 上下游
    doc: 工具集成/下载工具/yt-dlp下载器增强设计
    note: yt-dlp增强设计是本系统下载层的核心引擎，本文描述其在整体流程中的角色
created: 2026-04-12
complexity: ⭐⭐⭐
---

# YouTube-10TB下载系统 项目全景文档

## 项目概述

**系统名称**：音视频抓取与元数据处理系统（youtube-day-15T）

**核心目标**：从 YouTube 批量采集音视频资源，提取音频、字幕、元数据，通过多云存储（Wasabi / TOS / Aliyun OSS）+ 硬盘/SFTP 实现双交付，支撑 50 万小时数据处理能力。

**质量约束**：
- 仅接受纯中文普通话内容
- 仅接受人工上传字幕（拒绝 AI 自动生成）
- 数据 1:1:1 完整性保证（音频 : 字幕 : 元数据）

## 技术栈

| 层级 | 技术 | 用途 |
|------|------|------|
| Web 框架 | FastAPI | API 服务，前端管理界面 |
| ORM | SQLAlchemy 2.0 | 数据库操作，连接池管理 |
| 数据库 | MySQL 8.0 | 视频/频道/批次/任务持久化 |
| 消息队列 | Redis Streams | 三队列流水线（下载/上传/采集） |
| 下载引擎 | yt-dlp + FFmpeg | 音视频下载与格式处理 |
| 对象存储 | Wasabi S3 / TOS / Aliyun OSS | 多云交付 |
| 文件传输 | SFTP (paramiko) | 简化模式硬盘交付 |
| 配置管理 | Pydantic Settings | 环境变量驱动的配置体系 |
| ID 生成 | Snowflake | 分布式唯一 ID |

## 系统架构

```
┌─────────────────────────────────────────────────────────┐
│                      API 层 (FastAPI)                    │
│  tasks.py  │  search.py  │  health.py  │  batch_integrity│
└──────┬─────────────┬──────────────┬─────────────────────┘
       │             │              │
┌──────▼─────┐ ┌─────▼──────┐ ┌────▼──────────┐
│ 导入服务    │ │ 搜索服务    │ │ 任务/状态查询  │
│TaskService │ │SearchProc  │ │               │
│FastImport  │ │AsyncSearch │ │               │
└──────┬─────┘ └─────┬──────┘ └───────────────┘
       │             │
┌──────▼─────────────▼──────────────────────────┐
│              Redis Streams 队列层              │
│  download_queue  │  upload_queue  │  gather_q  │
└──────┬───────────────────┬────────────────────┘
       │                   │
┌──────▼─────┐      ┌──────▼──────┐
│ 下载处理层  │      │  上传处理层  │
│TaskProcessor│      │UploadProc   │
│SimpleTask  │      │SFTPUpload   │
│VideoDownldr│      │StorageMgr   │
└──────┬─────┘      └──────┬──────┘
       │                   │
┌──────▼───────────────────▼────────────────────┐
│              数据持久层                         │
│  MySQL (Video/Channel/Batch/Task)              │
│  本地文件系统 (output/ 目录)                    │
│  多云存储 (Wasabi / TOS / OSS / SFTP)          │
└───────────────────────────────────────────────┘
```

## 双运行模式

系统支持两种运行模式，适配不同交付需求：

### 标准模式（Standard）

```
频道URL → 视频链接提取 → 入库(Video表)
    → TaskDispatcher 扫描 → Redis download_queue
    → TaskProcessor 消费 → VideoDownloader 下载
        → 音频(.mp3/.m4a) + 字幕(.srt) + 元数据(.json)
    → Redis upload_queue
    → UploadProcessor 消费 → StorageManager 上传
        → Wasabi S3 + TOS/OSS + 本地备份
    → 完整性校验 → 状态更新
```

**产出物**：每个视频 ID 对应 3 个文件（1:1:1），上传到云存储 + 本地硬盘备份。

### 简化模式（Simple）

```
视频URL/ID → Redis simple_download_queue
    → SimpleTaskProcessor 消费 → SimpleVideoDownloader 下载
        → MP4 视频文件（仅视频，跳过字幕和元数据）
    → Redis simple_upload_queue
    → SFTPUploadProcessor 消费 → SFTP 上传到远程服务器
    → 可选删除本地文件
```

**产出物**：每个视频 ID 对应 1 个 MP4 文件，通过 SFTP 交付。

## 核心数据流

### 完整生命周期

```
1. 导入阶段
   POST /api/v1/tasks/channels  →  TaskService.import_channel_urls()
   POST /api/v1/tasks/fast-import  →  FastImportService (高并发异步)
   ├── yt-dlp extract_flat 获取视频列表
   ├── URL MD5 去重
   ├── BatchAllocator 分配批次（乐观锁）
   └── 批量写入 Video 表（status=DISCOVERED）

2. 分发阶段
   POST /api/v1/tasks/dispatch/start  →  TaskDispatcher.start()
   ├── 定时扫描 Video(status=DISCOVERED)
   ├── 创建 Task 记录
   └── 推入 Redis download_queue (Streams)

3. 下载阶段
   POST /api/v1/tasks/download/start  →  TaskProcessor.start()
   ├── 预取缓冲区从 Redis 批量拉取任务
   ├── 线程池并发执行 VideoDownloader.download_video()
   │   ├── yt-dlp 下载音频 + 中文字幕
   │   ├── 清理字幕（删除繁体/拼音）
   │   ├── 生成元数据 JSON
   │   └── 校验 1:1:1 文件关系
   ├── 可选：子进程隔离（防 C 层崩溃）
   └── 成功后推入 Redis upload_queue

4. 上传阶段
   POST /api/v1/tasks/upload/start  →  UploadProcessor.start()
   ├── 预取缓冲区从 Redis 批量拉取任务
   ├── 线程池并发执行 StorageManager 上传
   │   ├── Wasabi S3（随机前缀优化性能）
   │   ├── TOS / Aliyun OSS（可选）
   │   └── 本地硬盘备份
   └── 更新 Video 状态为 COMPLETED

5. 校验阶段
   POST /api/v1/batch-integrity/check  →  BatchIntegrityChecker
   ├── 按批次扫描远端文件
   ├── 按视频 ID 分组，校验 1:1:1 完整性
   └── 缺失文件自动补下载补上传
```

## 模块地图

### API 层 (`api/`)

| 模块 | 文件 | 职责 |
|------|------|------|
| 应用入口 | `main.py` | FastAPI 实例、中间件、路由注册、生命周期管理 |
| 任务路由 | `routers/tasks.py` | 频道/视频导入、任务分发、下载/上传控制 |
| 搜索路由 | `routers/search.py` | 搜索启停、状态查询、去重管理 |
| 健康检查 | `routers/health.py` | 系统健康、资源指标、组件状态 |
| 批次校验 | `routers/batch_integrity.py` | 批次文件完整性检查与补足 |
| 任务服务 | `services/task_service.py` | 频道/视频导入、分发器/处理器控制 |
| 极速导入 | `services/fast_import_service.py` | 高并发异步频道导入 |

### 核心处理层 (`core/`)

| 模块 | 文件 | 职责 |
|------|------|------|
| 任务分发器 | `task_dispatcher.py` | 定时扫描 DB → 推送 Redis 队列 |
| 任务处理器 | `task_processor.py` | 消费下载队列 → 线程池执行下载 |
| 简化处理器 | `simple_task_processor.py` | 简化模式下载队列消费 |
| 标准下载器 | `download_video.py` | 原子下载（音频+字幕+元数据） |
| 简化下载器 | `simple_video_downloader.py` | MP4 视频下载 |
| 子进程下载 | `subprocess_download.py` | 进程隔离防 C 层崩溃 |
| 上传处理器 | `upload_processor.py` | 消费上传队列 → 多云存储上传 |
| 存储管理器 | `storage_manager.py` | Wasabi/TOS/OSS 统一上传接口 |
| SFTP管理器 | `sftp_upload_manager.py` | SFTP 连接池 + 并发上传 |
| SFTP处理器 | `sftp_upload_processor.py` | 简化模式 SFTP 上传队列消费 |
| 搜索处理器 | `search_processor.py` | YouTube 搜索编排（同步线程池） |
| 异步搜索 | `async_search.py` | asyncio + aiohttp 高并发搜索 |
| 批次校验 | `batch_integrity_checker.py` | 1:1:1 文件完整性校验与补足 |

### 数据层 (`db/` + `cache/`)

| 模块 | 文件 | 职责 |
|------|------|------|
| Video 模型 | `db/models/video.py` | 视频/音频记录，Snowflake ID，URL MD5 去重 |
| Channel 模型 | `db/models/channel.py` | 频道记录，URL hash 唯一约束 |
| Batch 模型 | `db/models/batch.py` | 批次生命周期，乐观锁版本控制 |
| Task 模型 | `db/models/task.py` | 任务记录，类型/状态/租约管理 |
| 队列管理 | `cache/queue_manager.py` | Redis Streams 封装，消费者组，批量操作 |

### 公共层 (`common/`)

| 模块 | 文件 | 职责 |
|------|------|------|
| 配置中心 | `config.py` | Pydantic Settings，环境变量，路径解析 |
| 启动恢复 | `startup_recovery.py` | restart/continue 双模式恢复 |
| 批次分配 | `batch_allocator.py` | 乐观锁批次容量管理 |
| 批量工具 | `db_batch_utils.py` | 分批插入/查询/去重 |
| ID 生成 | `snowflake_id.py` | Snowflake 分布式唯一 ID |

## 关键设计决策

### 1. Redis Streams 而非 Celery

选择 Redis Streams 作为任务队列而非 Celery/RabbitMQ，原因：
- **轻量级**：无需额外 broker 进程，复用已有 Redis
- **消费者组**：原生支持多消费者竞争消费 + 消息确认
- **持久化**：消息不丢失，支持断点续消费
- **批量操作**：XREADGROUP 支持批量拉取，减少网络往返

### 2. 子进程隔离下载

yt-dlp/FFmpeg 基于 C/C++ 实现，段错误（SIGSEGV）会直接杀死 Python 进程。采用 `multiprocessing` 将每次下载隔离到子进程，主进程仅监控结果：

```python
# core/subprocess_download.py 核心思路
def download_in_subprocess(url, video_id, batch_id, ...):
    result_queue = multiprocessing.Queue()
    p = multiprocessing.Process(target=_worker, args=(..., result_queue))
    p.start()
    p.join(timeout=timeout)
    # 子进程崩溃不影响主进程
```

### 3. 预取缓冲模型

下载/上传处理器都采用「预取线程 + 本地缓冲队列 + 执行线程池」三层架构：

```
Redis Queue ──预取线程──▶ queue.Queue(maxsize=30) ──执行线程──▶ 下载/上传
                  ↑                                      │
                  └── 当 buffer < threshold 时触发预取 ────┘
```

避免了执行线程直接竞争 Redis 连接，提升吞吐。

### 4. 批次乐观锁

批次容量管理使用数据库乐观锁（version 字段），避免分布式环境下的超额分配：

```python
# common/batch_allocator.py
UPDATE batches SET actual_count = actual_count + :delta,
                   version = version + 1
WHERE id = :id AND version = :expected_version
```

### 5. 双交付机制

所有数据同时写入云存储和本地硬盘，确保任一通道故障时数据不丢失。S3 Key 使用随机前缀优化分区性能。

## 详细文档导航

本全景文档是入口，以下文档深入各模块实现：

| 文档 | 聚焦内容 |
|------|----------|
| [[youtube-redis-streams任务调度系统]] | 三队列流水线 + 预取缓冲 + 消费者组管理 |
| [[youtube-异步搜索与发现系统]] | asyncio 协程搜索 + 多维度策略 + AI 关键词扩展 |
| [[youtube-批次管理与数据完整性保障]] | 乐观锁分配 + 1:1:1 校验补足 |
| [[youtube-高并发频道视频导入]] | extract_flat 极速导入 + 批量去重入库 |
| [[youtube-系统启动恢复与容错机制]] | restart/continue 恢复 + 子进程隔离 |
| [[youtube-双模式视频下载引擎实战]] | 标准/简化双模式 + 原子下载回滚 |
| [[youtube-多云存储上传架构实战]] | Wasabi+TOS+OSS+SFTP 四通道统一上传 |
