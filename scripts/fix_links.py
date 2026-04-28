#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修复迁移后的 wiki 链接

问题：
1. related 字段的结构化数据（dict）被直接序列化为 [[{...}]] 链接
2. 正文中的 [[]] 链接使用源仓库的相对路径（如 ../../架构设计/高并发/...）
3. 正文中的 [[]] 链接使用源仓库的绝对路径（如 逆向/爬虫/...）

修复策略：
- 从 [[{dict}]] 中提取 doc 字段的文件名部分，转换为 [[filename]]
- 从相对路径链接中提取文件名部分
- 从绝对路径链接中提取文件名部分
- 移除指向 _索引 的链接
"""

import os
import re
import ast
from pathlib import Path


WIKI_DIR = Path(r"D:\zhishiku\wiki")

ALL_STEMS = set()
for root, dirs, files in os.walk(WIKI_DIR):
    dirs[:] = [d for d in dirs if not d.startswith("_")]
    for f in files:
        if f.endswith(".md") and f != "索引.md":
            ALL_STEMS.add(Path(f).stem)


def fix_dict_link(match_str: str) -> str:
    """修复 [[{dict}]] 格式的链接"""
    try:
        d = ast.literal_eval(match_str)
        if isinstance(d, dict) and "doc" in d:
            doc_path = d["doc"]
            stem = doc_path.split("/")[-1]
            if stem.startswith("_"):
                return ""
            return f"[[{stem}]]"
    except:
        pass
    return ""


def fix_relative_link(link_text: str) -> str:
    """修复 [[../../path/to/file|display]] 格式的链接"""
    display = ""
    if "|" in link_text:
        link_text, display = link_text.split("|", 1)

    link_text = link_text.strip()

    if link_text.startswith("..") or "/" in link_text:
        stem = link_text.split("/")[-1]
        if stem.startswith("_"):
            return ""
        stem = stem.replace(".md", "")
        if "#" in stem:
            stem = stem.split("#")[0]
        if display:
            return f"[[{stem}|{display}]]"
        return f"[[{stem}]]"

    return f"[[{link_text}]]" if not display else f"[[{link_text}|{display}]]"


def fix_file(filepath: Path) -> int:
    """修复单个文件，返回修复数量"""
    content = filepath.read_text(encoding="utf-8")
    original = content
    fixes = 0

    dict_pattern = r'\[\[\{[^]]+\}\]\]'
    def replace_dict(m):
        nonlocal fixes
        inner = m.group(0)[2:-2]
        result = fix_dict_link(inner)
        if result != m.group(0):
            fixes += 1
        return result

    content = re.sub(dict_pattern, replace_dict, content)

    def replace_link(m):
        nonlocal fixes
        inner = m.group(1)
        if inner.startswith("{"):
            return m.group(0)
        if ".." in inner or ("/" in inner and not inner.startswith("#")):
            result = fix_relative_link(inner)
            if result != m.group(0):
                fixes += 1
            return result
        return m.group(0)

    content = re.sub(r'\[\[([^\]]+)\]\]', replace_link, content)

    content = re.sub(r'- \n', '', content)
    content = re.sub(r'\n{4,}', '\n\n\n', content)

    if content != original:
        filepath.write_text(content, encoding="utf-8")

    return fixes


def main():
    total_fixes = 0
    fixed_files = 0

    for root, dirs, files in os.walk(WIKI_DIR):
        dirs[:] = [d for d in dirs if not d.startswith("_")]
        for f in files:
            if not f.endswith(".md"):
                continue
            if f == "索引.md":
                continue

            fp = Path(root) / f
            n = fix_file(fp)
            if n > 0:
                total_fixes += n
                fixed_files += 1
                rel = fp.relative_to(WIKI_DIR)
                print(f"  [{n:3d} 处] {rel}")

    print(f"\n修复完成: {fixed_files} 个文件, {total_fixes} 处链接")


if __name__ == "__main__":
    print("修复迁移链接...")
    print("=" * 60)
    main()
