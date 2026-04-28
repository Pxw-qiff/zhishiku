#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
知识库迁移脚本：从 knowledge-base-system 迁移到 zhishiku

功能：
1. 读取源仓库所有 .md 文档
2. 解析 YAML frontmatter，转换为内联元数据格式
3. 按类别映射写入 wiki/ 目录
4. 生成/更新所有索引文件
5. 跳过已存在的文档（去重）
"""

import os
import re
import sys
import yaml
from pathlib import Path
from datetime import datetime
from collections import defaultdict


# ============================================================================
# 配置
# ============================================================================

SRC_ROOT = Path(r"C:\Users\pxw\AppData\Local\Temp\knowledge-base-system")
DST_ROOT = Path(r"D:\zhishiku")
WIKI_DIR = DST_ROOT / "wiki"

EXCLUDE_SRC_DIRS = {".git", ".obsidian", ".claudian", "00.索引", "周报", "scripts", "附件"}
EXCLUDE_SRC_FILES = {"CLAUDE.md", "README.md", "LICENSE", "首页.md", "优化建设逻辑.md",
                     "知识库-读取规范.md", "知识库-维护规则.md"}

CATEGORY_MAP = {
    "AI知识": "AI与机器学习",
    "编程/Python": "后端开发",
    "编程/后端/Go": "后端开发",
    "编程/后端/Java": "后端开发",
    "编程/后端/Python": "后端开发",
    "编程/后端/Nodejs": "后端开发",
    "编程/后端/数据库": "数据库",
    "编程/前端": "前端开发",
    "编程/数据库": "数据库",
    "编程/多媒体": "后端开发",
    "编程/算法": "后端开发",
    "架构设计": "思路/架构设计",
    "项目经验": "思路/问题解决",
    "逆向": "后端开发",
    "运维部署": "DevOps",
    "工具集成": "工具与效率",
    "工具效率": "工具与效率",
    "数据分析": "后端开发",
    "网络通信": "后端开发",
    "系统优化": "思路/优化经验",
    "云服务集成": "DevOps",
}

EXISTING_DOCS = {
    "hermes-agent", "hermes-desktop", "Nous-Research", "自学习AI智能体",
    "refactor-doc-writer", "universal-skill-creator",
    "ai-design-skills", "vitalsync-dashboard-design",
    "从AI生成UI中提取设计经验", "设计师与AI的共处之道",
    "服务商接入模块重构",
}


# ============================================================================
# 工具函数
# ============================================================================

def parse_frontmatter(content: str):
    """解析 YAML frontmatter，返回 (metadata_dict, body_str)"""
    if not content.startswith("---"):
        return {}, content

    end = content.find("---", 3)
    if end == -1:
        return {}, content

    yaml_str = content[3:end].strip()
    body = content[end + 3:].strip()

    try:
        meta = yaml.safe_load(yaml_str) or {}
    except yaml.YAMLError:
        meta = {}

    return meta, body


def map_category(src_rel_path: str) -> str:
    """根据源文件相对路径确定目标分类目录"""
    parts = src_rel_path.replace("\\", "/").split("/")

    for length in range(len(parts) - 1, 0, -1):
        prefix = "/".join(parts[:length])
        if prefix in CATEGORY_MAP:
            return CATEGORY_MAP[prefix]

    top = parts[0] if parts else ""
    if top in CATEGORY_MAP:
        return CATEGORY_MAP[top]

    return "后端开发"


def extract_summary(body: str, title: str) -> str:
    """从正文中提取摘要"""
    lines = body.split("\n")
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("```"):
            continue
        if line.startswith("|"):
            continue
        if line.startswith("-") or line.startswith("*"):
            continue
        if line.startswith("**") and ("：" in line or ":" in line):
            continue
        clean = re.sub(r'\*\*.*?\*\*', '', line).strip()
        if len(clean) > 10:
            if len(clean) > 100:
                clean = clean[:100] + "…"
            return clean

    return f"{title}的技术实现与经验总结"


def tags_to_inline(tags) -> str:
    """将标签列表转换为内联格式"""
    if not tags:
        return "#技术经验"
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.replace(",", " ").split()]
    result = []
    for t in tags:
        t = str(t).strip()
        if not t:
            continue
        if not t.startswith("#"):
            t = "#" + t
        result.append(t)
    return " ".join(result) if result else "#技术经验"


def convert_doc(meta: dict, body: str) -> str:
    """将 YAML frontmatter 文档转换为内联元数据格式"""
    title = meta.get("title", "未命名文档")
    tags = meta.get("tags", [])
    created = meta.get("created", datetime.now().strftime("%Y-%m-%d"))
    if isinstance(created, datetime):
        created = created.strftime("%Y-%m-%d")
    elif not isinstance(created, str):
        created = str(created)

    summary = extract_summary(body, title)
    inline_tags = tags_to_inline(tags)

    header = f"# {title}\n\n"
    header += f"**摘要**：{summary}\n"
    header += f"**标签**：{inline_tags}\n"
    header += f"**创建日期**：{created}\n"

    source_project = meta.get("project", "")
    if source_project:
        header += f"**来源**：项目 {source_project}\n"

    header += "\n---\n\n"

    cleaned_body = body
    if cleaned_body.startswith("## 业务背景") or cleaned_body.startswith("## "):
        pass
    else:
        first_heading = re.search(r'^##\s', cleaned_body, re.MULTILINE)
        if first_heading:
            preamble = cleaned_body[:first_heading.start()].strip()
            rest = cleaned_body[first_heading.start():]
            if preamble:
                cleaned_body = preamble + "\n\n" + rest
            else:
                cleaned_body = rest

    result = header + cleaned_body

    if "\n## 相关页面" not in result and "\n## Related" not in result:
        result += "\n\n## 相关页面\n\n"
        related = meta.get("related", [])
        if related:
            for r in related:
                result += f"- [[{r}]]\n"

    return result


def sanitize_filename(name: str) -> str:
    """清理文件名"""
    name = name.replace(" ", "-")
    name = re.sub(r'[<>:"/\\|?*]', '-', name)
    name = re.sub(r'-+', '-', name)
    return name.strip("-")


# ============================================================================
# 主流程
# ============================================================================

def collect_source_files() -> list:
    """收集源仓库所有待迁移文件"""
    files = []
    for root, dirs, filenames in os.walk(SRC_ROOT):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_SRC_DIRS]
        root_path = Path(root)

        for f in filenames:
            if f in EXCLUDE_SRC_FILES:
                continue
            if not f.endswith(".md"):
                continue
            if f == "_索引.md":
                continue

            fp = root_path / f
            try:
                rel_path = fp.relative_to(SRC_ROOT)
            except ValueError:
                continue

            files.append((fp, str(rel_path)))

    return files


def migrate():
    """执行迁移"""
    files = collect_source_files()
    print(f"找到 {len(files)} 个待迁移文档")

    stats = {
        "migrated": 0,
        "skipped_existing": 0,
        "skipped_dup": 0,
        "errors": 0,
    }

    category_docs = defaultdict(list)
    written_stems = set()

    for fp, rel_path in files:
        try:
            content = fp.read_text(encoding="utf-8")
        except Exception as e:
            print(f"  [错误] 读取失败: {rel_path} - {e}")
            stats["errors"] += 1
            continue

        meta, body = parse_frontmatter(content)
        title = meta.get("title", fp.stem)

        stem = sanitize_filename(fp.stem)

        if stem in EXISTING_DOCS or fp.stem in EXISTING_DOCS:
            print(f"  [跳过] 已存在: {rel_path}")
            stats["skipped_existing"] += 1
            continue

        if stem in written_stems:
            stem = stem + "-" + sanitize_filename(Path(rel_path).parent.name)
            if stem in written_stems:
                print(f"  [跳过] 重名: {rel_path}")
                stats["skipped_dup"] += 1
                continue

        target_category = map_category(rel_path)
        target_dir = WIKI_DIR / target_category
        target_dir.mkdir(parents=True, exist_ok=True)

        target_file = target_dir / f"{stem}.md"

        converted = convert_doc(meta, body)

        target_file.write_text(converted, encoding="utf-8")
        written_stems.add(stem)

        category_docs[target_category].append({
            "stem": stem,
            "title": title,
            "file": target_file,
        })

        stats["migrated"] += 1

    print(f"\n迁移完成:")
    print(f"  成功: {stats['migrated']}")
    print(f"  跳过(已存在): {stats['skipped_existing']}")
    print(f"  跳过(重名): {stats['skipped_dup']}")
    print(f"  错误: {stats['errors']}")

    update_indexes(category_docs)

    return stats


def update_indexes(category_docs: dict):
    """更新所有索引文件"""
    print("\n更新索引文件...")

    for category, docs in category_docs.items():
        idx_dir = WIKI_DIR / category
        idx_path = idx_dir / "索引.md"

        existing_content = ""
        existing_entries = set()
        if idx_path.exists():
            existing_content = idx_path.read_text(encoding="utf-8")
            for link in re.findall(r'\[\[([^\]|]+?)(?:\|[^\]]+)?\]\]', existing_content):
                existing_entries.add(link.split("/")[-1].replace(".md", ""))

        new_entries = []
        for doc in docs:
            if doc["stem"] not in existing_entries:
                new_entries.append(doc)

        if not new_entries and existing_content:
            continue

        if existing_content and new_entries:
            append_lines = []
            for doc in new_entries:
                append_lines.append(f"- [[{doc['stem']}]] — {doc['title']}")

            if existing_content.rstrip().endswith("\n"):
                updated = existing_content.rstrip() + "\n"
            else:
                updated = existing_content.rstrip() + "\n\n"

            updated += "\n".join(append_lines) + "\n"
            idx_path.write_text(updated, encoding="utf-8")
            print(f"  [更新] {category}/索引.md (+{len(new_entries)} 条)")
        else:
            cat_name = category.split("/")[-1] if "/" in category else category
            lines = [
                f"# {cat_name}",
                "",
                f"本目录收录{cat_name}相关的技术文档。",
                "",
                "## 页面列表",
                "",
            ]
            all_docs_in_dir = []
            if idx_path.exists():
                pass
            for doc in docs:
                all_docs_in_dir.append(f"- [[{doc['stem']}]] — {doc['title']}")
            for existing_stem in existing_entries:
                already = any(d["stem"] == existing_stem for d in docs)
                if not already:
                    all_docs_in_dir.append(f"- [[{existing_stem}]]")

            lines.extend(sorted(all_docs_in_dir))
            lines.append("")

            idx_path.write_text("\n".join(lines), encoding="utf-8")
            print(f"  [新建] {category}/索引.md ({len(all_docs_in_dir)} 条)")

    update_top_index(category_docs)


def update_top_index(category_docs: dict):
    """更新一级索引页面数"""
    top_idx = WIKI_DIR / "索引.md"
    if not top_idx.exists():
        print("  [警告] wiki/索引.md 不存在")
        return

    content = top_idx.read_text(encoding="utf-8")

    category_page_counts = {}
    for cat_dir in WIKI_DIR.iterdir():
        if not cat_dir.is_dir():
            continue
        if cat_dir.name.startswith("_"):
            continue
        count = 0
        for root, dirs, files in os.walk(cat_dir):
            dirs[:] = [d for d in dirs if d != "_模板"]
            for f in files:
                if f.endswith(".md") and f != "索引.md":
                    count += 1
        category_page_counts[cat_dir.name] = count

    new_categories = set()
    for category in category_docs:
        top_cat = category.split("/")[0]
        new_categories.add(top_cat)

    lines = content.split("\n")
    new_lines = []
    for line in lines:
        m = re.search(r'\[\[([^\]|]+?)/索引\]\].*?\|\s*(\d+)\s*\|', line)
        if m:
            cat_name = m.group(1)
            if cat_name in category_page_counts:
                old_count = m.group(2)
                new_count = str(category_page_counts[cat_name])
                line = line.replace(f"| {old_count} |", f"| {new_count} |")
        new_lines.append(line)

    for cat_name in new_categories:
        if cat_name not in content:
            desc_map = {
                "逆向": "JS反混淆、爬虫、自动化",
                "网络通信": "代理池、网络协议",
                "数据分析": "数据处理、统计分析",
                "系统优化": "性能优化、资源管理",
                "云服务集成": "对象存储、云服务",
            }
            if cat_name in desc_map:
                count = category_page_counts.get(cat_name, 0)
                table_line = f"| [[{cat_name}/索引]] | {desc_map[cat_name]} | {count} |"
                for i, line in enumerate(new_lines):
                    if line.strip().startswith("*最后更新"):
                        new_lines.insert(i, table_line)
                        break

    last_update_found = False
    for i, line in enumerate(new_lines):
        if line.strip().startswith("*最后更新"):
            new_lines[i] = f"*最后更新：{datetime.now().strftime('%Y-%m-%d')}*"
            last_update_found = True
            break

    top_idx.write_text("\n".join(new_lines), encoding="utf-8")
    print(f"  [更新] wiki/索引.md 页面数已同步")


# ============================================================================
# 入口
# ============================================================================

if __name__ == "__main__":
    print("=" * 60)
    print("知识库迁移工具")
    print(f"源: {SRC_ROOT}")
    print(f"目标: {WIKI_DIR}")
    print("=" * 60)

    if not SRC_ROOT.exists():
        print(f"错误: 源目录不存在 - {SRC_ROOT}")
        sys.exit(1)

    if not WIKI_DIR.exists():
        print(f"错误: 目标目录不存在 - {WIKI_DIR}")
        sys.exit(1)

    migrate()
