#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
拆分超大文档（>30KB）为多个子文档
策略：按 ## 二级标题拆分，保留元数据和hub页面
"""

import re
from pathlib import Path
from collections import defaultdict

WIKI_DIR = Path(r"D:\zhishiku\wiki")
SIZE_LIMIT = 30 * 1024  # 30KB


def find_large_docs():
    """找出所有超过30KB的文档"""
    large = []
    for f in WIKI_DIR.rglob("*.md"):
        if f.name == "索引.md":
            continue
        size = f.stat().st_size
        if size > SIZE_LIMIT:
            large.append((f, size))
    large.sort(key=lambda x: -x[1])
    return large


def parse_doc(filepath: Path):
    """解析文档结构：元数据 + 各节"""
    content = filepath.read_text(encoding="utf-8")
    lines = content.split("\n")

    # 找元数据区域（从头到第一个 ---）
    metadata_end = 0
    title_line = ""
    meta_lines = []
    in_meta = False

    for i, line in enumerate(lines):
        if line.startswith("# ") and not title_line:
            title_line = line
        if line.strip() == "---":
            if in_meta:
                metadata_end = i + 1
                break
            # 检查是否是元数据区域
            if any(l.startswith("**摘要**") or l.startswith("**标签**") for l in lines[max(0,i-5):i+5]):
                in_meta = True
                metadata_end = i + 1

    # 如果没找到 --- 分隔的元数据，查找内联元数据
    if metadata_end == 0:
        for i, line in enumerate(lines):
            if line.startswith("**创建日期**") or line.startswith("**标签**"):
                continue
            if i > 0 and lines[i-1].startswith("**") and line.strip() == "---":
                metadata_end = i + 1
                break

    # 找到元数据头（含标题+元数据+分隔线）
    header = "\n".join(lines[:metadata_end]) if metadata_end > 0 else ""

    # 从元数据后开始，按 ## 拆分
    rest = lines[metadata_end:]
    sections = []
    current_section = {"title": "", "lines": []}

    for line in rest:
        if line.startswith("## ") and not line.startswith("### "):
            if current_section["title"] or current_section["lines"]:
                sections.append(current_section)
            section_title = line[3:].strip()
            current_section = {"title": section_title, "lines": [line]}
        else:
            current_section["lines"].append(line)

    if current_section["title"] or current_section["lines"]:
        sections.append(current_section)

    return header, title_line, sections


def estimate_section_size(section):
    """估算节的字节大小"""
    return len("\n".join(section["lines"]).encode("utf-8"))


def should_split(filepath: Path):
    """判断文档是否值得拆分"""
    header, title, sections = parse_doc(filepath)
    named_sections = [s for s in sections if s["title"]]
    if len(named_sections) < 3:
        return False
    # 至少有2个section超过5KB才值得拆
    big_sections = sum(1 for s in named_sections if estimate_section_size(s) > 5000)
    return big_sections >= 2


def generate_slug(title: str, base_stem: str) -> str:
    """生成子文档的文件名"""
    # 简化标题为文件名
    slug = title.lower()
    slug = re.sub(r'[^\w\u4e00-\u9fff-]', '-', slug)
    slug = re.sub(r'-+', '-', slug).strip('-')
    if len(slug) > 40:
        slug = slug[:40].rstrip('-')
    return f"{base_stem}-{slug}"


def split_doc(filepath: Path, dry_run=False):
    """拆分单个文档"""
    header, title_line, sections = parse_doc(filepath)
    named_sections = [s for s in sections if s["title"]]

    if len(named_sections) < 3:
        return None

    base_stem = filepath.stem
    parent_dir = filepath.parent
    doc_title = title_line.lstrip("# ").strip() if title_line else base_stem

    # 提取元数据字段
    content = filepath.read_text(encoding="utf-8")
    tags_m = re.search(r'\*\*标签\*\*：(.+)', content)
    date_m = re.search(r'\*\*创建日期\*\*：(.+)', content)
    tags = tags_m.group(1).strip() if tags_m else ""
    date = date_m.group(1).strip() if date_m else "2026-04-23"

    # 找"相关页面"section和前序内容
    related_section = None
    intro_section = None
    main_sections = []

    for s in sections:
        if s["title"] in ("相关页面", "总结", "总结与启示"):
            related_section = s
        elif not s["title"]:
            intro_section = s
        else:
            main_sections.append(s)

    # 合并小sections（<3KB）到相邻section
    merged = []
    for s in main_sections:
        if s["title"] in ("相关页面", "总结", "总结与启示"):
            continue
        sz = estimate_section_size(s)
        if merged and sz < 3000:
            merged[-1]["lines"].extend(["", *s["lines"]])
            merged[-1]["title"] = merged[-1]["title"]  # keep original title
        else:
            merged.append(dict(s))

    if len(merged) < 2:
        return None

    result = {
        "hub": filepath,
        "children": [],
        "doc_title": doc_title,
    }

    print(f"\n  拆分: {filepath.relative_to(WIKI_DIR)}")
    print(f"  原始: {filepath.stat().st_size/1024:.1f}KB, {len(sections)} 节")

    # 生成子文档
    child_links = []
    for s in merged:
        slug = generate_slug(s["title"], base_stem)
        child_path = parent_dir / f"{slug}.md"
        child_content_lines = [
            f"# {doc_title} — {s['title']}",
            "",
            f"**摘要**：{doc_title}的{s['title']}部分。",
            f"**标签**：{tags}",
            f"**创建日期**：{date}",
            f"**来源**：从 [[{base_stem}]] 拆分",
            "",
            "---",
            "",
            *s["lines"],
            "",
            "## 相关页面",
            f"- [[{base_stem}]] — 总览",
        ]
        child_content = "\n".join(child_content_lines)
        child_size = len(child_content.encode("utf-8"))

        print(f"    → {slug}.md ({child_size/1024:.1f}KB)")
        child_links.append((slug, s["title"]))
        result["children"].append(child_path)

        if not dry_run:
            child_path.write_text(child_content, encoding="utf-8")

    # 重写hub页面
    hub_lines = [
        f"# {doc_title}",
        "",
        f"**摘要**：{doc_title}总览页，按主题拆分为多个子文档。",
        f"**标签**：{tags}",
        f"**创建日期**：{date}",
        "",
        "---",
        "",
    ]

    # 保留intro
    if intro_section:
        intro_text = "\n".join(intro_section["lines"]).strip()
        if intro_text:
            hub_lines.extend([intro_text, "", "---", ""])

    hub_lines.append("## 子文档")
    hub_lines.append("")
    for slug, title in child_links:
        hub_lines.append(f"- [[{slug}]] — {title}")
    hub_lines.append("")

    # 保留相关页面
    if related_section:
        hub_lines.extend(related_section["lines"])
        hub_lines.append("")

    hub_content = "\n".join(hub_lines)

    if not dry_run:
        filepath.write_text(hub_content, encoding="utf-8")

    print(f"    Hub: {len(hub_content.encode('utf-8'))/1024:.1f}KB")
    return result


def update_index(parent_dir: Path, new_files: list):
    """更新子目录索引，添加新文件"""
    idx = parent_dir / "索引.md"
    if not idx.exists():
        return

    content = idx.read_text(encoding="utf-8")
    for f in new_files:
        stem = f.stem
        if f"[[{stem}]]" not in content:
            # 读取新文件标题
            fc = f.read_text(encoding="utf-8")
            title_m = re.search(r'^#\s+(.+)', fc, re.MULTILINE)
            title = title_m.group(1).strip() if title_m else stem
            content = content.rstrip() + f"\n- [[{stem}]] — {title}\n"

    idx.write_text(content, encoding="utf-8")


def main():
    import sys
    dry_run = "--dry-run" in sys.argv

    if dry_run:
        print("=== 试运行模式 ===\n")

    large_docs = find_large_docs()
    print(f"找到 {len(large_docs)} 篇超大文档 (>30KB)")

    split_count = 0
    skip_count = 0

    for filepath, size in large_docs:
        if not should_split(filepath):
            print(f"\n  跳过: {filepath.relative_to(WIKI_DIR)} ({size/1024:.1f}KB) — 节数不足")
            skip_count += 1
            continue

        result = split_doc(filepath, dry_run)
        if result:
            split_count += 1
            if not dry_run:
                update_index(filepath.parent, result["children"])

    print(f"\n{'='*60}")
    print(f"汇总: 拆分 {split_count} 篇, 跳过 {skip_count} 篇")
    if dry_run:
        print("试运行完成，未做任何修改。")


if __name__ == "__main__":
    main()
