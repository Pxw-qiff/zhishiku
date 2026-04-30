"""
从 upstream/master 批量导入新增文件到本地 wiki/ 目录结构。
目录映射：远程仓库目录 → 本地 wiki/ 子目录。
"""

import subprocess
import os
import sys

WIKI_DIR = "D:/zhishiku/wiki"

# 远程目录 → 本地 wiki/ 子目录映射
DIR_MAP = {
    "AI知识": "AI与机器学习",
    "AI知识/Prompt工程": "AI与机器学习/Prompt工程",
    "AI知识/AI应用开发": "AI与机器学习/AI应用开发",
    "AI知识/AI应用开发/CLI代理系统": "AI与机器学习/AI应用开发/CLI代理系统",
    "AI知识/AI应用开发/Agent工具系统": "AI与机器学习/AI应用开发/Agent工具系统",
    "AI知识/AI应用开发/多Agent协作": "AI与机器学习/AI应用开发/多Agent协作",
    "编程": "后端开发",
    "编程/Python": "后端开发/Python",
    "编程/后端": "后端开发",
    "编程/后端/Python": "后端开发/Python",
    "编程/后端/Java": "后端开发/Java",
    "编程/后端/Go": "后端开发/Go",
    "编程/后端/数据库": "数据库",
    "编程/前端": "前端开发",
    "编程/前端/React": "前端开发/React",
    "编程/数据库": "数据库",
    "编程/数据库/SQLite": "数据库/SQLite",
    "逆向": "后端开发/逆向",
    "逆向/爬虫": "后端开发/网络与爬虫",
    "逆向/爬虫/通用爬虫": "后端开发/网络与爬虫/通用爬虫",
    "逆向/爬虫/自动化注册": "后端开发/网络与爬虫/自动化注册",
    "逆向/协议逆向": "后端开发/逆向/协议逆向",
    "运维部署": "DevOps",
    "运维部署/Docker": "DevOps/Docker",
    "运维部署/Nginx": "DevOps/Nginx",
    "运维部署/Linux": "DevOps/Linux",
    "运维部署/内网穿透": "DevOps/内网穿透",
    "架构设计": "思路/架构设计",
    "架构设计/系统设计": "思路/架构设计/系统设计",
    "架构设计/高并发": "思路/架构设计/高并发",
    "架构设计/设计模式": "思路/架构设计/设计模式",
    "工具效率": "工具与效率",
    "工具集成": "工具与效率",
    "系统优化": "思路/优化经验",
    "数据分析": "后端开发/数据分析",
    "网络通信": "后端开发/网络通信",
    "云服务集成": "后端开发/云服务集成",
    "项目经验": "思路/项目经验",
    "项目经验/AI项目": "思路/项目经验/AI项目",
    "项目经验/AI项目/MindAPI": "思路/项目经验/AI项目/MindAPI",
    "项目经验/AI项目/Hermes-Agent": "思路/项目经验/AI项目/Hermes-Agent",
    "项目经验/AI项目/Claude-Design-Sys-Prompt": "思路/项目经验/AI项目/Claude-Design-Sys-Prompt",
    "项目经验/AI项目/Qwen3-VL直播截图初筛MVP": "思路/项目经验/AI项目/Qwen3-VL直播截图初筛MVP",
    "项目经验/AI项目/ask-ct": "思路/项目经验/AI项目/ask-ct",
    "项目经验/AI项目/flickr": "思路/项目经验/AI项目/flickr",
    "项目经验/AI项目/pdf-10tb": "思路/项目经验/AI项目/pdf-10tb",
    "项目经验/AI项目/ppt-ai-bot": "思路/项目经验/AI项目/ppt-ai-bot",
    "项目经验/AI项目/youtube": "思路/项目经验/AI项目/youtube",
    "项目经验/AI项目/Grok2API": "思路/项目经验/AI项目/Grok2API",
    "项目经验/全栈项目": "思路/项目经验/全栈项目",
    "项目经验/开源项目": "思路/项目经验/开源项目",
    "项目经验/开源项目/mem0": "思路/项目经验/开源项目/mem0",
    "项目经验/开源项目/claude-code-router": "思路/项目经验/开源项目/claude-code-router",
    "项目经验/开源项目/claw-code": "思路/项目经验/开源项目/claw-code",
    "项目经验/系统优化案例": "思路/优化经验",
    "周报": "思路/周报",
    "附件": "附件",
}

# 不导入的文件/目录
SKIP_PATTERNS = [
    "00.索引/",
    "CLAUDE.md",
    "LICENSE",
    ".gitignore",
    "README.md",
    "知识库-维护规则.md",
    "知识库-读取规范.md",
    "首页.md",
    "优化建设逻辑.md",
    "batch_update_scenes_pitfalls.py",
    "git_commit.py",
    "scripts/",
    ".obsidian/",
    ".claudian/",
]


def should_skip(filepath):
    for pat in SKIP_PATTERNS:
        if filepath.startswith(pat) or filepath == pat:
            return True
    if filepath.endswith("/_索引.md"):
        return True
    return False


def map_directory(remote_dir):
    """Find the best matching local directory for a remote directory."""
    if remote_dir in DIR_MAP:
        return DIR_MAP[remote_dir]

    # Try progressively shorter prefixes
    parts = remote_dir.split("/")
    for i in range(len(parts), 0, -1):
        prefix = "/".join(parts[:i])
        if prefix in DIR_MAP:
            suffix = "/".join(parts[i:])
            mapped = DIR_MAP[prefix]
            if suffix:
                return f"{mapped}/{suffix}"
            return mapped

    # Fallback: put in a reasonable place
    return f"_导入/{remote_dir}"


def get_new_files():
    """Get list of .md files from upstream/master via ls-tree."""
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-tree", "-r",
         "--name-only", "upstream/master"],
        capture_output=True, cwd="D:/zhishiku"
    )
    raw = result.stdout.decode("utf-8", errors="replace")
    files = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if should_skip(line):
            continue
        if not line.endswith(".md"):
            continue
        files.append(line)
    return sorted(set(files))


def read_upstream_file(filepath):
    """Read a file from upstream/master."""
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", "show",
         f"upstream/master:{filepath}"],
        capture_output=True, cwd="D:/zhishiku"
    )
    return result.stdout.decode("utf-8", errors="replace")


def main():
    files = get_new_files()
    print(f"Found {len(files)} new .md files to import")

    imported = 0
    skipped = 0
    errors = 0
    dir_counts = {}

    for filepath in files:
        # Determine remote directory
        parts = filepath.rsplit("/", 1)
        if len(parts) == 2:
            remote_dir, filename = parts
        else:
            remote_dir, filename = "", filepath

        # Map to local directory
        local_dir = map_directory(remote_dir) if remote_dir else ""

        if local_dir:
            target_dir = os.path.join(WIKI_DIR, local_dir)
        else:
            target_dir = WIKI_DIR

        target_path = os.path.join(target_dir, filename)

        # Skip if already exists
        if os.path.exists(target_path):
            skipped += 1
            continue

        # Read content from upstream
        content = read_upstream_file(filepath)
        if not content or len(content) < 10:
            errors += 1
            print(f"  ERROR: empty content for {filepath}")
            continue

        # Create directory if needed
        os.makedirs(target_dir, exist_ok=True)

        # Write file
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)

        imported += 1
        dir_key = local_dir or "(root)"
        dir_counts[dir_key] = dir_counts.get(dir_key, 0) + 1

        if imported % 20 == 0:
            print(f"  Progress: {imported} imported...")

    print(f"\nDone!")
    print(f"  Imported: {imported}")
    print(f"  Skipped (already exist): {skipped}")
    print(f"  Errors: {errors}")
    print(f"\nBy directory:")
    for d, c in sorted(dir_counts.items(), key=lambda x: -x[1]):
        print(f"  {c:4d}  wiki/{d}")


if __name__ == "__main__":
    main()
