#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
知识库健康检查扫描工具

适配 zhishiku 知识库结构：
- wiki/ 下的所有内容
- 索引文件名为 索引.md（非 _索引.md）
- 页面使用内联元数据格式（**标签**：#tag1 #tag2）
- 分层索引：wiki/索引.md → 各目录/索引.md → 具体页面

检测项：
1. 缺失索引：有 md 文档的目录必须有 索引.md
2. 悬空链接：索引中的 [[]] 链接必须指向实际存在的文件
3. 遗漏索引：目录下的 md 文件必须在对应索引中有条目
4. 元数据完整性：检查必填字段（摘要、标签、创建日期）
5. 文档体积：超 30KB 发出警告
6. 目录膨胀：单目录超 10 篇文档
7. 孤立页面：没有被任何索引或其他页面链接的页面
8. 命名规范：文件名应为小写英文+连字符
9. 一级索引页面数同步：wiki/索引.md 中的页面数是否与实际一致
10. 双向链接检查：相关页面中的链接目标是否存在

使用方法：
    python scripts/wiki_scanner.py
    python scripts/wiki_scanner.py D:/zhishiku

输出：
    - 控制台彩色报告
    - 生成 scripts/scan_report.md
"""

import os
import re
import sys
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from dataclasses import dataclass, field
from typing import List, Dict, Set, Optional


# ============================================================================
# 配置
# ============================================================================

WIKI_DIR = "wiki"

EXCLUDE_DIRS = {".git", ".obsidian", ".claude", "raw", "output", "scripts", "_模板"}

EXCLUDE_FILES = {"CLAUDE.md", "日志.md", "知识库-读取规范.md", "知识库-维护规范.md"}

INDEX_FILENAME = "索引.md"

REQUIRED_INLINE_FIELDS = ["摘要", "标签", "创建日期"]

DOC_SIZE_LIMIT_KB = 30

DIR_DOC_WARN_COUNT = 10


# ============================================================================
# 数据类
# ============================================================================

@dataclass
class Issue:
    level: str       # error, warning, info
    category: str
    path: str
    message: str
    suggestion: str = ""


@dataclass
class ScanResult:
    total_dirs: int = 0
    total_docs: int = 0
    total_indexes: int = 0
    issues: List[Issue] = field(default_factory=list)

    def error(self, category: str, path: str, message: str, suggestion: str = ""):
        self.issues.append(Issue("error", category, path, message, suggestion))

    def warning(self, category: str, path: str, message: str, suggestion: str = ""):
        self.issues.append(Issue("warning", category, path, message, suggestion))

    def info(self, category: str, path: str, message: str, suggestion: str = ""):
        self.issues.append(Issue("info", category, path, message, suggestion))


# ============================================================================
# 工具函数
# ============================================================================

def extract_wiki_links(content: str) -> List[str]:
    pattern = r'\[\[([^\]|]+?)(?:\|[^\]]+)?\]\]'
    return re.findall(pattern, content)


def extract_inline_metadata(content: str) -> Dict[str, str]:
    metadata = {}
    patterns = {
        "摘要": r'\*\*摘要\*\*[：:]\s*(.+)',
        "标签": r'\*\*标签\*\*[：:]\s*(.+)',
        "创建日期": r'\*\*创建日期\*\*[：:]\s*(.+)',
        "最后更新": r'\*\*最后更新\*\*[：:]\s*(.+)',
        "来源": r'\*\*来源\*\*[：:]\s*(.+)',
    }
    for key, pat in patterns.items():
        m = re.search(pat, content)
        if m:
            metadata[key] = m.group(1).strip()
    return metadata


def _normalize_for_match(name: str) -> str:
    return name.lower().replace(" ", "-").replace("_", "-")


def resolve_wiki_link(link: str, base_dir: Path, wiki_root: Path) -> Optional[Path]:
    link = link.split("#")[0].strip()
    if not link:
        return None

    candidates = []

    if "/" in link:
        candidates.append(wiki_root / link)
        candidates.append(base_dir / link)
    else:
        candidates.append(base_dir / link)

    for c in candidates:
        if c.exists():
            return c
        md = c.with_suffix(".md") if not c.suffix else c
        if md.exists():
            return md
        if not c.suffix:
            md2 = Path(str(c) + ".md")
            if md2.exists():
                return md2

    norm_link = _normalize_for_match(link.split("/")[-1] if "/" in link else link)
    search_dirs = [base_dir]
    if base_dir != wiki_root:
        search_dirs.append(wiki_root)

    for search_dir in search_dirs:
        if not search_dir.is_dir():
            continue
        for root, dirs, files in os.walk(search_dir):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            for f in files:
                if not f.endswith(".md"):
                    continue
                if _normalize_for_match(Path(f).stem) == norm_link:
                    return Path(root) / f

    return None


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path)


def read_file(path: Path) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return None


# ============================================================================
# 扫描器
# ============================================================================

class WikiScanner:
    def __init__(self, root_dir: str):
        self.root = Path(root_dir).resolve()
        self.wiki = self.root / WIKI_DIR
        self.result = ScanResult()
        self.all_docs: Dict[Path, str] = {}
        self.all_indexes: Dict[Path, str] = {}
        self.all_links_from: Dict[Path, List[str]] = {}

    def scan(self) -> ScanResult:
        if not self.wiki.exists():
            print(f"错误: wiki 目录不存在 - {self.wiki}")
            sys.exit(1)

        print(f"\n扫描知识库: {self.wiki}")
        print("=" * 60)

        self._collect_files()
        self._check_missing_indexes()
        self._check_index_completeness()
        self._check_dangling_links()
        self._check_inline_metadata()
        self._check_doc_health()
        self._check_dir_bloat()
        self._check_orphan_pages()
        self._check_top_index_counts()

        return self.result

    def _collect_files(self):
        for root, dirs, files in os.walk(self.wiki):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            root_path = Path(root)
            self.result.total_dirs += 1

            for f in files:
                if not f.endswith(".md"):
                    continue
                fp = root_path / f
                content = read_file(fp)
                if content is None:
                    continue

                if f in EXCLUDE_FILES:
                    continue

                links = extract_wiki_links(content)
                self.all_links_from[fp] = links

                if f == INDEX_FILENAME:
                    self.all_indexes[fp] = content
                    self.result.total_indexes += 1
                else:
                    self.all_docs[fp] = content
                    self.result.total_docs += 1

        print(f"  {self.result.total_dirs} 目录, {self.result.total_docs} 文档, {self.result.total_indexes} 索引")

    def _check_missing_indexes(self):
        print("  检测缺失索引...")
        for root, dirs, files in os.walk(self.wiki):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            root_path = Path(root)

            if root_path == self.wiki:
                continue

            md_files = [f for f in files if f.endswith(".md") and f != INDEX_FILENAME and f not in EXCLUDE_FILES]
            has_index = INDEX_FILENAME in files

            if md_files and not has_index:
                self.result.error(
                    "缺失索引",
                    rel(root_path, self.root),
                    f"目录包含 {len(md_files)} 个文档但缺少 {INDEX_FILENAME}",
                    f"创建 {INDEX_FILENAME} 并添加文档条目",
                )

    def _check_index_completeness(self):
        print("  检测索引完整性...")
        for idx_path, content in self.all_indexes.items():
            idx_dir = idx_path.parent
            rp = rel(idx_path, self.root)

            indexed_stems = set()
            for link in extract_wiki_links(content):
                resolved = resolve_wiki_link(link, idx_dir, self.wiki)
                if resolved:
                    indexed_stems.add(resolved.stem)
                else:
                    cleaned = link.split("#")[0].split("/")[-1]
                    indexed_stems.add(cleaned)

            for doc_path in self.all_docs:
                if doc_path.parent == idx_dir:
                    if doc_path.stem not in indexed_stems:
                        self.result.warning(
                            "遗漏索引",
                            rel(doc_path, self.root),
                            f"文档未在 {rp} 中列出",
                            "在索引中添加该文档条目",
                        )

    def _check_dangling_links(self):
        print("  检测悬空链接...")
        for file_path, links in self.all_links_from.items():
            rp = rel(file_path, self.root)
            base_dir = file_path.parent
            seen = set()

            for link in links:
                if link in seen:
                    continue
                seen.add(link)
                if link.startswith("raw/"):
                    target = self.root / link
                    if not target.exists():
                        md_target = target.with_suffix(".md") if not target.suffix else target
                        if not md_target.exists():
                            self.result.warning(
                                "悬空链接",
                                rp,
                                f"[[{link}]] 指向不存在的原始资料",
                                "检查 raw/ 中是否有该文件",
                            )
                    continue

                resolved = resolve_wiki_link(link, base_dir, self.wiki)
                if resolved is None:
                    self.result.error(
                        "悬空链接",
                        rp,
                        f"[[{link}]] 指向不存在的文件",
                        "检查文件是否存在或更正链接",
                    )

    def _check_inline_metadata(self):
        print("  检测元数据完整性...")
        for doc_path, content in self.all_docs.items():
            rp = rel(doc_path, self.root)
            meta = extract_inline_metadata(content)

            missing = [f for f in REQUIRED_INLINE_FIELDS if f not in meta]
            if missing:
                self.result.info(
                    "元数据缺失",
                    rp,
                    f"缺少: {', '.join(missing)}",
                    "补充缺失的元数据字段（**摘要**、**标签**、**创建日期**）",
                )

    def _check_doc_health(self):
        print("  检测文档健康度...")
        for doc_path in self.all_docs:
            rp = rel(doc_path, self.root)

            try:
                size_kb = doc_path.stat().st_size / 1024
                if size_kb > DOC_SIZE_LIMIT_KB:
                    self.result.warning(
                        "文档体积",
                        rp,
                        f"{size_kb:.1f}KB 超过 {DOC_SIZE_LIMIT_KB}KB 上限",
                        "考虑拆分文档",
                    )
            except OSError:
                pass

            name = doc_path.stem
            has_chinese = bool(re.search(r'[\u4e00-\u9fff]', name))
            if not has_chinese and re.search(r"[A-Z]", name) and name not in {"CLAUDE"}:
                self.result.info(
                    "命名规范",
                    rp,
                    f"文件名含大写字母",
                    "建议使用小写英文+连字符",
                )
            if " " in name:
                self.result.info(
                    "命名规范",
                    rp,
                    f"文件名含空格",
                    "用连字符替代空格",
                )

    def _check_dir_bloat(self):
        print("  检测目录膨胀...")
        dir_counts: Dict[Path, int] = defaultdict(int)
        for doc_path in self.all_docs:
            dir_counts[doc_path.parent] += 1

        for d, count in dir_counts.items():
            if count > DIR_DOC_WARN_COUNT:
                self.result.info(
                    "目录膨胀",
                    rel(d, self.root),
                    f"目录包含 {count} 篇文档（阈值 {DIR_DOC_WARN_COUNT}）",
                    "考虑创建子目录分组",
                )

    def _check_orphan_pages(self):
        print("  检测孤立页面...")
        all_linked_stems: Set[str] = set()
        for links in self.all_links_from.values():
            for link in links:
                stem = link.split("#")[0].split("/")[-1]
                all_linked_stems.add(stem)

        for doc_path in self.all_docs:
            if doc_path.stem not in all_linked_stems:
                self.result.info(
                    "孤立页面",
                    rel(doc_path, self.root),
                    "没有任何页面链接到此文档",
                    "在索引或相关页面中添加 [[]] 链接",
                )

    def _check_top_index_counts(self):
        print("  检测一级索引页面数...")
        top_index = self.wiki / INDEX_FILENAME
        if not top_index.exists():
            self.result.error(
                "一级索引",
                rel(top_index, self.root),
                "一级索引文件不存在",
                f"创建 {WIKI_DIR}/{INDEX_FILENAME}",
            )
            return

        content = read_file(top_index)
        if not content:
            return

        for line in content.split("\n"):
            m = re.search(r'\[\[([^\]|]+?)(?:\|[^\]]+)?\]\].*?(\d+)\s*\|?\s*$', line)
            if not m:
                continue
            link_text = m.group(1).strip()
            claimed_count = int(m.group(2))

            resolved = resolve_wiki_link(link_text, self.wiki, self.wiki)
            if resolved and resolved.exists():
                idx_dir = resolved.parent
            else:
                parts = link_text.replace("\\", "/").split("/")
                dir_name = parts[0] if parts else link_text
                idx_dir = self.wiki / dir_name

            if not idx_dir.is_dir():
                continue

            actual = 0
            for doc_path in self.all_docs:
                if doc_path.parent == idx_dir:
                    actual += 1
                for parent in doc_path.parents:
                    if parent == idx_dir and doc_path.parent != idx_dir:
                        actual += 1
                        break

            if actual != claimed_count:
                self.result.warning(
                    "页面数不一致",
                    rel(top_index, self.root),
                    f"[[{link_text}]] 声明 {claimed_count} 页，实际 {actual} 页",
                    "更新一级索引中的页面数",
                )


# ============================================================================
# 报告
# ============================================================================

def health_score(result: ScanResult) -> int:
    total = max(result.total_docs + result.total_indexes, 1)
    errors = len([i for i in result.issues if i.level == "error"])
    warnings = len([i for i in result.issues if i.level == "warning"])
    infos = len([i for i in result.issues if i.level == "info"])
    penalty = (errors * 3 + warnings * 1 + infos * 0.3) / total * 100
    return max(0, int(100 - penalty))


def health_label(score: int) -> str:
    if score >= 90:
        return "优秀"
    elif score >= 75:
        return "良好"
    elif score >= 60:
        return "一般"
    return "需改善"


def generate_report(result: ScanResult, output_path: Path):
    score = health_score(result)
    label = health_label(score)

    errors = [i for i in result.issues if i.level == "error"]
    warnings = [i for i in result.issues if i.level == "warning"]
    infos = [i for i in result.issues if i.level == "info"]

    lines = [
        "# 知识库健康检查报告",
        "",
        f"**扫描时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## 健康度评分",
        "",
        f"**{score} / 100** — {label}",
        "",
        "## 统计概览",
        "",
        "| 指标 | 数值 |",
        "|------|------|",
        f"| 扫描目录 | {result.total_dirs} |",
        f"| 扫描文档 | {result.total_docs} |",
        f"| 索引文件 | {result.total_indexes} |",
        f"| 错误 | {len(errors)} |",
        f"| 警告 | {len(warnings)} |",
        f"| 提示 | {len(infos)} |",
        "",
    ]

    cats = defaultdict(lambda: {"error": 0, "warning": 0, "info": 0})
    for i in result.issues:
        cats[i.category][i.level] += 1

    lines.append("### 问题分类")
    lines.append("")
    lines.append("| 类别 | 错误 | 警告 | 提示 |")
    lines.append("|------|------|------|------|")
    for cat, c in sorted(cats.items()):
        lines.append(f"| {cat} | {c['error']} | {c['warning']} | {c['info']} |")
    lines.append("")

    lines.append("## 问题详情")
    lines.append("")

    def _section(title, items):
        if not items:
            return
        lines.append(f"### {title}")
        lines.append("")
        for i in items:
            lines.append(f"- **[{i.category}]** `{i.path}`")
            lines.append(f"  - {i.message}")
            if i.suggestion:
                lines.append(f"  - 建议: {i.suggestion}")
        lines.append("")

    _section("错误（必须修复）", errors)
    _section("警告（建议修复）", warnings)
    _section("提示（可选优化）", infos)

    if not result.issues:
        lines.append("无问题，知识库状态良好。")
        lines.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"\n报告已生成: {output_path}")


def print_summary(result: ScanResult):
    score = health_score(result)
    label = health_label(score)

    errors = len([i for i in result.issues if i.level == "error"])
    warnings = len([i for i in result.issues if i.level == "warning"])
    infos = len([i for i in result.issues if i.level == "info"])

    print()
    print("=" * 60)
    print(f"  健康度: {score}/100 ({label})")
    print("=" * 60)
    print(f"  错误: {errors}")
    print(f"  警告: {warnings}")
    print(f"  提示: {infos}")
    print(f"  总计: {len(result.issues)} 个问题")

    if errors > 0:
        print()
        print("关键错误:")
        for i in result.issues:
            if i.level == "error":
                print(f"  [{i.category}] {i.path}")
                print(f"    {i.message}")


# ============================================================================
# 入口
# ============================================================================

def main():
    if len(sys.argv) > 1:
        root_dir = sys.argv[1]
    else:
        root_dir = Path(__file__).parent.parent

    root_path = Path(root_dir).resolve()
    if not root_path.exists():
        print(f"错误: 目录不存在 - {root_path}")
        sys.exit(1)

    scanner = WikiScanner(str(root_path))
    result = scanner.scan()
    print_summary(result)

    report_path = root_path / "scripts" / "scan_report.md"
    generate_report(result, report_path)

    errors = len([i for i in result.issues if i.level == "error"])
    sys.exit(1 if errors > 0 else 0)


if __name__ == "__main__":
    main()
