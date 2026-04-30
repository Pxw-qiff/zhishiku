"""
生成/更新所有 索引.md：
1. 为缺失索引的目录创建新的 索引.md
2. 更新已有索引中的页面数统计
3. 将新文件条目追加到已有索引
"""

import os
import re

WIKI_DIR = "D:/zhishiku/wiki"

SKIP_FILES = {
    "索引.md", "知识库-读取规范.md", "知识库-维护规范.md", "日志.md",
}
SKIP_DIRS = {"_模板"}


def get_title_from_file(filepath):
    """Extract title from a markdown file."""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read(2000)

        # Try YAML frontmatter title
        m = re.match(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
        if m:
            fm = m.group(1)
            tm = re.search(r"^title:\s*(.+)$", fm, re.MULTILINE)
            if tm:
                return tm.group(1).strip().strip('"').strip("'")

        # Try first H1
        for line in content.splitlines():
            if line.startswith("# "):
                return line[2:].strip()

        # Fallback: filename without extension
        return os.path.splitext(os.path.basename(filepath))[0]
    except Exception:
        return os.path.splitext(os.path.basename(filepath))[0]


def count_all_md(directory):
    """Count all .md files recursively, excluding index/meta files."""
    count = 0
    for root, dirs, files in os.walk(directory):
        for f in files:
            if f.endswith(".md") and f not in SKIP_FILES:
                count += 1
    return count


def get_existing_links(index_path):
    """Get set of file links already mentioned in an index."""
    if not os.path.exists(index_path):
        return set()
    try:
        with open(index_path, "r", encoding="utf-8") as f:
            content = f.read()
        # Match [[filename]] or [[path|name]] patterns
        links = set()
        for m in re.finditer(r"\[\[([^\]|]+?)(?:\|[^\]]+)?\]\]", content):
            links.add(m.group(1))
        return links
    except Exception:
        return set()


def create_index(directory, dir_name):
    """Create a new 索引.md for a directory."""
    index_path = os.path.join(directory, "索引.md")

    md_files = sorted([
        f for f in os.listdir(directory)
        if f.endswith(".md") and f not in SKIP_FILES
    ])

    subdirs = sorted([
        d for d in os.listdir(directory)
        if os.path.isdir(os.path.join(directory, d)) and d not in SKIP_DIRS
    ])

    lines = [f"# {dir_name}\n"]

    if subdirs:
        lines.append("\n## 子目录\n")
        for sd in subdirs:
            sd_path = os.path.join(directory, sd)
            count = count_all_md(sd_path)
            lines.append(f"- [[{sd}/索引|{sd}]] — {count} 篇")

    if md_files:
        lines.append("\n## 文档\n")
        for f in md_files:
            fp = os.path.join(directory, f)
            title = get_title_from_file(fp)
            name = os.path.splitext(f)[0]
            lines.append(f"- [[{name}]] — {title}")

    content = "\n".join(lines) + "\n"

    with open(index_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return True


def update_existing_index(directory):
    """Add missing file entries to an existing index and update counts."""
    index_path = os.path.join(directory, "索引.md")
    if not os.path.exists(index_path):
        return False

    existing_links = get_existing_links(index_path)

    md_files = sorted([
        f for f in os.listdir(directory)
        if f.endswith(".md") and f not in SKIP_FILES
    ])

    subdirs = sorted([
        d for d in os.listdir(directory)
        if os.path.isdir(os.path.join(directory, d)) and d not in SKIP_DIRS
    ])

    # Find new files not in index
    new_files = []
    for f in md_files:
        name = os.path.splitext(f)[0]
        if name not in existing_links:
            new_files.append(f)

    # Find new subdirs not in index
    new_subdirs = []
    for sd in subdirs:
        if f"{sd}/索引" not in existing_links and sd not in existing_links:
            new_subdirs.append(sd)

    if not new_files and not new_subdirs:
        return False

    with open(index_path, "r", encoding="utf-8") as fh:
        content = fh.read()

    additions = []
    if new_subdirs:
        additions.append("\n### 新增子目录\n")
        for sd in new_subdirs:
            sd_path = os.path.join(directory, sd)
            count = count_all_md(sd_path)
            additions.append(f"- [[{sd}/索引|{sd}]] — {count} 篇")

    if new_files:
        additions.append("\n### 新增文档\n")
        for f in new_files:
            fp = os.path.join(directory, f)
            title = get_title_from_file(fp)
            name = os.path.splitext(f)[0]
            additions.append(f"- [[{name}]] — {title}")

    # Append before any trailing ---
    addition_text = "\n".join(additions) + "\n"

    # Update subdir counts in existing content
    for sd in subdirs:
        sd_path = os.path.join(directory, sd)
        count = count_all_md(sd_path)
        # Update patterns like "[[sd/索引|sd]] — N 篇"
        content = re.sub(
            rf"(\[\[{re.escape(sd)}/索引\|{re.escape(sd)}\]\]\s*—\s*)\d+(\s*篇)",
            rf"\g<1>{count}\g<2>",
            content
        )

    content = content.rstrip() + "\n" + addition_text

    with open(index_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return True


def main():
    created = 0
    updated = 0

    for root, dirs, files in os.walk(WIKI_DIR):
        rel = os.path.relpath(root, WIKI_DIR).replace(os.sep, "/")
        if rel == ".":
            continue
        dir_name = os.path.basename(root)

        if dir_name in SKIP_DIRS:
            continue

        md_files = [f for f in files if f.endswith(".md") and f not in SKIP_FILES]
        subdirs_here = [d for d in dirs if d not in SKIP_DIRS]

        if not md_files and not subdirs_here:
            continue

        index_path = os.path.join(root, "索引.md")

        if not os.path.exists(index_path):
            create_index(root, dir_name)
            created += 1
            print(f"  CREATED: {rel}/索引.md")
        else:
            if update_existing_index(root):
                updated += 1
                print(f"  UPDATED: {rel}/索引.md")

    # Update the L1 index
    update_l1_index()

    print(f"\nDone! Created: {created}, Updated: {updated}")


def update_l1_index():
    """Update wiki/索引.md with correct page counts."""
    index_path = os.path.join(WIKI_DIR, "索引.md")
    with open(index_path, "r", encoding="utf-8") as f:
        content = f.read()

    dirs_to_count = [
        "AI与机器学习", "前端开发", "后端开发", "数据库", "DevOps", "工具与效率", "思路"
    ]

    for d in dirs_to_count:
        dp = os.path.join(WIKI_DIR, d)
        if os.path.isdir(dp):
            count = count_all_md(dp)
            content = re.sub(
                rf"(\[\[{re.escape(d)}/索引\]\][^|]*?\|\s*)\d+(\s*\|)",
                rf"\g<1>{count}\g<2>",
                content
            )

    # Also update date
    content = re.sub(
        r"\*最后更新：\d{4}-\d{2}-\d{2}\*",
        "*最后更新：2026-04-30*",
        content
    )

    with open(index_path, "w", encoding="utf-8") as f:
        f.write(content)
    print("  UPDATED: 索引.md (L1 index)")


if __name__ == "__main__":
    main()
