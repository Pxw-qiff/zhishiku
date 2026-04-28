#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修复剩余的悬空链接（第二轮）

策略：
1. 构建 title→stem 查找表（从所有 wiki 文档的 # 标题行）
2. 修复 [[[[ 双重括号 → [[
3. 用查找表将标题链接映射到实际文件名
4. 移除指向确实不存在的概念性页面的链接
5. 移除指向外部仓库的链接（如 NousResearch_hermes-agent_...）
"""

import os
import re
from pathlib import Path

WIKI_DIR = Path(r"D:\zhishiku\wiki")


def build_lookup() -> dict:
    """构建 title→stem 和 stem→stem 的查找表"""
    lookup = {}
    for root, dirs, files in os.walk(WIKI_DIR):
        dirs[:] = [d for d in dirs if not d.startswith("_")]
        for f in files:
            if not f.endswith(".md") or f == "索引.md":
                continue
            fp = Path(root) / f
            try:
                content = fp.read_text(encoding="utf-8")
            except Exception:
                continue
            stem = Path(f).stem
            lookup[stem] = stem
            lookup[stem.lower()] = stem

            m = re.search(r'^#\s+(.+)', content, re.MULTILINE)
            if m:
                title = m.group(1).strip()
                lookup[title] = stem
                lookup[title.lower()] = stem

                normalized = title.replace("：", ":").replace(" ", "-")
                lookup[normalized] = stem
                lookup[normalized.lower()] = stem

    return lookup


def normalize_for_search(text: str) -> str:
    return text.lower().replace(" ", "-").replace("：", ":").replace("_", "-")


def find_best_match(link_text: str, lookup: dict) -> str:
    """尝试多种方式匹配链接到实际文件"""
    if link_text in lookup:
        return lookup[link_text]
    if link_text.lower() in lookup:
        return lookup[link_text.lower()]

    normalized = normalize_for_search(link_text)
    if normalized in lookup:
        return lookup[normalized]

    for key, stem in lookup.items():
        if normalize_for_search(key) == normalized:
            return stem

    for key, stem in lookup.items():
        nk = normalize_for_search(key)
        nl = normalized
        if len(nl) > 5 and len(nk) > 5:
            if nl in nk or nk in nl:
                return stem

    return ""


EXTERNAL_PATTERNS = [
    r'NousResearch_',
    r'fathah_',
]

REMOVE_LINKS = {
    "SKILL",
    "JS逆向",
}

CONCEPTUAL_PAGES = {
    "内存管理优化",
    "多线程编程实战",
    "性能监控实战",
    "高可用架构设计",
}


def fix_file(filepath: Path, lookup: dict) -> int:
    content = filepath.read_text(encoding="utf-8")
    original = content
    fixes = 0

    double_bracket_pattern = r'\[\[\[\[([^\]]+)\]\]'
    def fix_double(m):
        nonlocal fixes
        fixes += 1
        inner = m.group(1)
        return f"[[{inner}]]"
    content = re.sub(double_bracket_pattern, fix_double, content)

    def replace_link(m):
        nonlocal fixes
        full = m.group(0)
        inner = m.group(1)

        for pat in EXTERNAL_PATTERNS:
            if re.match(pat, inner):
                fixes += 1
                return ""

        if inner in REMOVE_LINKS:
            fixes += 1
            return ""

        if inner in CONCEPTUAL_PAGES:
            fixes += 1
            return inner

        matched = find_best_match(inner, lookup)
        if matched and matched != inner:
            fixes += 1
            return f"[[{matched}]]"

        return full

    content = re.sub(r'\[\[([^\]]+)\]\]', replace_link, content)

    content = re.sub(r'- \n', '', content)
    content = re.sub(r'\n{4,}', '\n\n\n', content)

    if content != original:
        filepath.write_text(content, encoding="utf-8")

    return fixes


def main():
    print("构建查找表...")
    lookup = build_lookup()
    print(f"  查找表含 {len(lookup)} 个条目")

    print("\n扫描悬空链接并修复...")
    total_fixes = 0
    fixed_files = 0

    for root, dirs, files in os.walk(WIKI_DIR):
        dirs[:] = [d for d in dirs if not d.startswith("_")]
        for f in files:
            if not f.endswith(".md"):
                continue
            fp = Path(root) / f
            n = fix_file(fp, lookup)
            if n > 0:
                total_fixes += n
                fixed_files += 1
                rel = fp.relative_to(WIKI_DIR)
                print(f"  [{n:3d} 处] {rel}")

    print(f"\n修复完成: {fixed_files} 个文件, {total_fixes} 处链接")


if __name__ == "__main__":
    main()
