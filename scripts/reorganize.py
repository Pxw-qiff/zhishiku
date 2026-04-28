#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
目录重组脚本：将膨胀目录按主题拆分为子目录

处理：
1. 后端开发 (58) → 按技术栈/领域拆分
2. 思路/问题解决 (122) → 按项目/领域拆分
3. 思路/架构设计 (38) → 按主题拆分
4. AI与机器学习 (14) → 按类型拆分
"""

import os
import re
import shutil
from pathlib import Path
from collections import defaultdict

WIKI_DIR = Path(r"D:\zhishiku\wiki")

# ============================================================================
# 分组规则：文件名关键词 → 子目录
# ============================================================================

BACKEND_GROUPS = {
    "Python": [
        "asyncio", "python-", "Python", "pydantic", "sqlalchemy",
        "flask-", "Flask", "fastapi-", "python-yaml",
    ],
    "Java与Spring": [
        "java-", "spring-", "Spring-",
    ],
    "Go": [
        "go-",
    ],
    "Redis与消息队列": [
        "redis-", "Redis",
    ],
    "网络与爬虫": [
        "playwright-", "Playwright", "Turnstile", "浏览器",
        "反混淆js", "网络请求", "异步HTTP", "智能代理池",
        "网页数据验证", "网页快照验证", "代理管理", "flickr-",
    ],
    "多媒体处理": [
        "ffmpeg", "FFmpeg", "yt-dlp", "音频", "视频",
    ],
    "文件与存储": [
        "多桶并发上传", "文件操作", "文件扫描", "配置驱动",
        "yaml配置",
    ],
    "系统与性能": [
        "错误处理", "统计数据", "模糊搜索", "性能优化",
        "批量执行", "clash", "Clash", "并发任务调度",
        "批量任务执行", "启动健康检查", "模型名称推断",
    ],
    "账号与注册": [
        "基于继承的多平台", "多平台账号", "临时邮箱",
    ],
}

PROBLEM_GROUPS = {
    "PPT-AI-Bot项目": [
        "ppt-ai-bot-", "pptx生成",
    ],
    "YouTube下载系统": [
        "youtube-",
    ],
    "直播与视频处理": [
        "直播", "FFmpeg直播", "AI视听", "视频格式",
        "Playwright网络监听",
    ],
    "Hermes-Agent项目": [
        "hermes-agent-",
    ],
    "Claude设计系统": [
        "claude-design-",
    ],
    "Mem0记忆系统": [
        "mem0-",
    ],
    "Ask-CT项目": [
        "ask-ct-",
    ],
    "账号与注册系统": [
        "多平台注册", "批量注册", "临时邮箱", "Cloudflare-Turnstile",
        "浏览器自动化-反检测", "基于继承的多平台",
        "多平台账号", "多因素认证", "多因子认证",
        "python-recaptcha",
    ],
    "AI服务集成": [
        "ai-", "AI-", "ai模板", "ai账号", "llm-",
        "Gemini多模态", "搜索代理", "多ai", "多Key",
        "qwen3", "stable-whisper", "ai任务",
        "本地vlm", "快速核查",
    ],
    "PDF处理系统": [
        "pdf-10tb-",
    ],
    "Flickr图片系统": [
        "flickr-", "Flickr", "高分辨率图片", "多分辨率图片",
    ],
    "定价与计费": [
        "价格核算", "定价倍率", "统一计费", "SaaS订阅",
        "微信支付", "价格计算", "佣金", "多平台API价格",
    ],
    "任务编排与状态": [
        "异步任务", "异步批量", "任务状态",
        "用户任务中断", "大纲生成", "大纲直出",
    ],
    "通信与协议": [
        "websocket-", "HTTP回调", "SSE流式",
        "直播精简", "统一认证", "HTTP错误分级",
    ],
    "数据处理": [
        "API数据获取", "audio-check", "java-大数据",
        "java-高并发", "MindAPI", "MySQL分库", "MySQL乐观锁",
        "SQLite分库", "SQLite乐观锁", "java-playwright",
    ],
    "业务架构实践": [
        "单页编辑", "格式解析", "缓存架构",
        "服务提供商", "选型决策", "redis分布式",
        "Redis分布式", "Redis分级", "正式环境",
        "多提供商", "遥测管道",
        "自适应限流", "自适应限速",
        "渠道亲和", "渠道选择", "流式下载",
        "TOS上传", "Playwright五类", "clash-代理",
        "Clash代理按设备",
    ],
}

ARCH_GROUPS = {
    "并发与调度": [
        "动态并发", "异步任务", "异步上传", "生产者消费者",
        "两阶段令牌桶", "5层动态", "任务队列",
        "预取缓冲区", "ai任务高并发",
    ],
    "分布式系统": [
        "python-redis-streams", "Redis-Streams", "redis-缓存",
        "分布式文件", "sqlite-分库", "sqlite-乐观锁",
        "熔断模式", "容错重试",
    ],
    "项目架构": [
        "50万小时", "批次管理", "大规模数据",
        "三层解耦", "bridge-", "服务商接入",
        "遥测管道", "配置驱动-架构",
    ],
    "API与网关": [
        "ai-api", "api-监控", "api-风控", "go-弹性", "go-自适应",
        "go-服务商模式", "go-适配器模式", "多端智能路由",
        "平台插拔架构", "平台热插拔", "渠道智能分发",
    ],
    "业务模式": [
        "策略模式", "模板方法", "管道式", "单例模式",
        "多维度token", "容错设计", "视频审核",
        "jsonl-会话", "佣金", "生产消费-架构",
    ],
}

AI_GROUPS = {
    "Agent与工具": [
        "hermes-", "Nous-", "自学习AI",
        "mcp-", "tool-interface", "queryengine",
        "swarm-",
    ],
    "Prompt与生成": [
        "AI提示词", "提示词工程", "Skills编写", "Skills生成",
        "openai-", "AI话术", "工程质量引导",
    ],
    "模型与推理": [
        "modelscope-",
    ],
}


def match_group(filename: str, groups: dict) -> str:
    """根据文件名匹配到子目录"""
    for group_name, keywords in groups.items():
        for kw in keywords:
            if kw.lower() in filename.lower():
                return group_name
    return ""


def reorganize_directory(dir_path: Path, groups: dict, dry_run: bool = False):
    """重组单个目录"""
    dir_name = dir_path.relative_to(WIKI_DIR)
    print(f"\n{'='*60}")
    print(f"重组: {dir_name}")
    print(f"{'='*60}")

    moves = defaultdict(list)
    unmatched = []

    for f in sorted(dir_path.iterdir()):
        if not f.is_file() or f.suffix != ".md" or f.name == "索引.md":
            continue
        group = match_group(f.stem, groups)
        if group:
            moves[group].append(f)
        else:
            unmatched.append(f)

    for group, files in sorted(moves.items()):
        print(f"\n  [{group}] ({len(files)} 篇)")
        for f in files:
            print(f"    {f.stem}")

    if unmatched:
        print(f"\n  [未分类] ({len(unmatched)} 篇)")
        for f in unmatched:
            print(f"    {f.stem}")

    if dry_run:
        return moves, unmatched

    for group, files in moves.items():
        sub_dir = dir_path / group
        sub_dir.mkdir(exist_ok=True)

        for f in files:
            dest = sub_dir / f.name
            shutil.move(str(f), str(dest))

        idx = sub_dir / "索引.md"
        group_display = group
        lines = [
            f"# {group_display}",
            "",
            f"本目录收录{group_display}相关的技术文档。",
            "",
            "## 页面列表",
            "",
        ]
        for f in sorted(files, key=lambda x: x.stem):
            content = (sub_dir / f.name).read_text(encoding="utf-8")
            title_m = re.search(r'^#\s+(.+)', content, re.MULTILINE)
            title = title_m.group(1).strip() if title_m else f.stem
            lines.append(f"- [[{f.stem}]] — {title}")
        lines.append("")
        idx.write_text("\n".join(lines), encoding="utf-8")

    # Update parent 索引.md
    parent_idx = dir_path / "索引.md"
    if parent_idx.exists():
        rebuild_parent_index(dir_path, moves, unmatched)

    return moves, unmatched


def rebuild_parent_index(dir_path: Path, moves: dict, unmatched: list):
    """重建父目录索引"""
    dir_name = dir_path.name
    if dir_path.parent.name == "思路":
        parent_parts = dir_path.relative_to(WIKI_DIR)
        dir_name = str(parent_parts).replace("\\", "/").split("/")[-1]

    lines = [
        f"# {dir_name}",
        "",
        f"本目录收录{dir_name}相关的技术文档。",
        "",
    ]

    # Sub-directories
    sub_dirs = sorted([d for d in dir_path.iterdir() if d.is_dir() and d.name != "_模板"])
    if sub_dirs:
        lines.append("## 子目录")
        lines.append("")
        for sd in sub_dirs:
            doc_count = sum(1 for f in sd.iterdir() if f.suffix == ".md" and f.name != "索引.md")
            lines.append(f"- [[{sd.name}/索引|{sd.name}]] — {doc_count} 篇")
        lines.append("")

    # Remaining docs in parent
    if unmatched:
        lines.append("## 页面列表")
        lines.append("")
        for f in sorted(unmatched, key=lambda x: x.stem):
            content = f.read_text(encoding="utf-8")
            title_m = re.search(r'^#\s+(.+)', content, re.MULTILINE)
            title = title_m.group(1).strip() if title_m else f.stem
            lines.append(f"- [[{f.stem}]] — {title}")
        lines.append("")

    idx_path = dir_path / "索引.md"
    idx_path.write_text("\n".join(lines), encoding="utf-8")


def update_all_links():
    """更新所有文件中的 [[link]] 使其能通过模糊匹配找到新位置"""
    # Obsidian 风格的 [[filename]] 链接不含路径，所以移动文件到子目录后
    # 链接仍然有效（scanner 的 resolve_wiki_link 会递归搜索）
    # 但索引中的链接需要更新
    pass


def main():
    import sys
    dry_run = "--dry-run" in sys.argv

    if dry_run:
        print("=== 试运行模式 ===\n")

    all_moves = {}

    # 1. 后端开发
    moves, unmatched = reorganize_directory(
        WIKI_DIR / "后端开发", BACKEND_GROUPS, dry_run
    )
    all_moves["后端开发"] = (moves, unmatched)

    # 2. 思路/问题解决
    moves, unmatched = reorganize_directory(
        WIKI_DIR / "思路" / "问题解决", PROBLEM_GROUPS, dry_run
    )
    all_moves["思路/问题解决"] = (moves, unmatched)

    # 3. 思路/架构设计
    moves, unmatched = reorganize_directory(
        WIKI_DIR / "思路" / "架构设计", ARCH_GROUPS, dry_run
    )
    all_moves["思路/架构设计"] = (moves, unmatched)

    # 4. AI与机器学习
    moves, unmatched = reorganize_directory(
        WIKI_DIR / "AI与机器学习", AI_GROUPS, dry_run
    )
    all_moves["AI与机器学习"] = (moves, unmatched)

    # Summary
    print(f"\n{'='*60}")
    print("汇总")
    print(f"{'='*60}")
    for dir_name, (moves, unmatched) in all_moves.items():
        total_moved = sum(len(files) for files in moves.values())
        print(f"  {dir_name}: {total_moved} 篇分组, {len(unmatched)} 篇留原目录")

    if dry_run:
        print("\n试运行完成，未做任何修改。去掉 --dry-run 执行实际重组。")


if __name__ == "__main__":
    main()
