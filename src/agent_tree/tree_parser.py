from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .tree_node import TreeNode

_BULLET_RE = re.compile(r"^\s*[-*]\s+")
_STRIP_MARKER_RE = re.compile(r"^[-*]\s+")

Source = Literal["explicit", "list", "flat"]


@dataclass
class ParseReport:
    """解析结果 + 供 UI 反馈的结构化信息。

    ``source`` 标示树是怎么来的：
    - ``explicit``：用户写了 ``@tree`` 标记
    - ``list``：未写标记，但识别为缩进列表（自动识别）
    - ``flat``：没有层级信号，整体作为单个任务
    """

    tree: TreeNode
    source: Source = "flat"
    warnings: list[str] = field(default_factory=list)
    node_count: int = 1
    max_depth: int = 0

    @property
    def is_flat(self) -> bool:
        return self.source == "flat"

    def summary(self) -> str:
        """一行描述，用于状态栏 / 日志。"""
        if self.source == "flat":
            return "single task · not decomposed"
        return f"{self.max_depth + 1} levels · {self.node_count} nodes"


def _measure(node: TreeNode) -> tuple[int, int]:
    """返回 (节点总数, 最大深度)。"""
    count = 0
    max_depth = 0
    stack = [node]
    while stack:
        cur = stack.pop()
        count += 1
        max_depth = max(max_depth, cur.depth)
        stack.extend(cur.children)
    return count, max_depth


class TreeParser:
    """Parse @tree (or auto-detected indented list) into a TreeNode hierarchy."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def parse(self, text: str) -> TreeNode:
        """向后兼容入口：只返回树。"""
        return self.parse_report(text).tree

    def parse_report(self, text: str) -> ParseReport:
        """解析并返回带来源、警告、规模统计的报告。"""
        lines = text.splitlines()

        start = self._find_tree_start(lines)
        if start is not None:
            return self._build(lines, start, "explicit")

        list_start = self._find_list_start(lines)
        if list_start is not None:
            return self._build(lines, list_start, "list")

        tree = TreeNode(description=text.strip(), depth=0, node_path=())
        count, max_depth = _measure(tree)
        return ParseReport(tree=tree, source="flat", node_count=count, max_depth=max_depth)

    def parse_file(self, path: Path) -> TreeNode:
        return self.parse(path.read_text())

    def parse_file_report(self, path: Path) -> ParseReport:
        return self.parse_report(path.read_text())

    @staticmethod
    def outline(tree: TreeNode, *, indent: int = 2) -> str:
        """把树渲染回缩进文本（CLI --dry-run 用）。"""
        out: list[str] = []

        def walk(node: TreeNode, level: int) -> None:
            if level == 0:
                out.append(node.description)
            else:
                out.append(" " * (indent * (level - 1)) + "- " + node.description)
            for child in node.children:
                walk(child, level + 1)

        walk(tree, 0)
        return "\n".join(out)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build(self, lines: list[str], start: int, source: Source) -> ParseReport:
        body = lines[start:]
        tree, warnings = self._parse_lines(body, base_line=start + 1)
        count, max_depth = _measure(tree)
        return ParseReport(
            tree=tree,
            source=source,
            warnings=warnings,
            node_count=count,
            max_depth=max_depth,
        )

    def _find_tree_start(self, lines: list[str]) -> int | None:
        for i, line in enumerate(lines):
            if line.strip() == "@tree":
                return i + 1
        return None

    def _find_list_start(self, lines: list[str]) -> int | None:
        """无 @tree 时探测缩进列表。

        仅在存在 **缩进层级信号**（至少一行缩进的项目符号）时识别，
        纯平铺的 ``- a`` 列表不会被当作树——避免把普通文本误判成树。
        返回列表块起始行号（含可能存在的标题行）。
        """
        bullet_idx: list[int] = []
        for i, line in enumerate(lines):
            if not line.strip() or line.strip().startswith("#"):
                continue
            if _BULLET_RE.match(line):
                bullet_idx.append(i)
        if len(bullet_idx) < 2:
            return None
        indented = [
            i for i in bullet_idx if len(lines[i]) - len(lines[i].lstrip()) > 0
        ]
        if not indented:
            return None

        first = bullet_idx[0]
        # 若上方（跨过空行/注释）紧邻顶格普通文本，则它是 root
        j = first - 1
        while j >= 0 and (not lines[j].strip() or lines[j].strip().startswith("#")):
            j -= 1
        if (
            j >= 0
            and not _BULLET_RE.match(lines[j])
            and len(lines[j]) - len(lines[j].lstrip()) == 0
        ):
            return j
        return first

    def _parse_lines(
        self, lines: list[str], base_line: int = 1
    ) -> tuple[TreeNode, list[str]]:
        # Filter blank lines and comments（保留原始行号用于反馈）
        content: list[tuple[int, str]] = [
            (base_line + i, line)
            for i, line in enumerate(lines)
            if line.strip() and not line.strip().startswith("#")
        ]
        if not content:
            return TreeNode(description="(empty tree)", depth=0, node_path=()), []

        indent_unit = self._detect_indent([ln for _, ln in content])
        warnings: list[str] = []

        root_text = _STRIP_MARKER_RE.sub("", content[0][1].lstrip()).strip()
        root = TreeNode(description=root_text, depth=0, node_path=())

        stack: list[tuple[TreeNode, int]] = [(root, 0)]
        last_depth = 0

        for line_no, line in content[1:]:
            raw_indent = len(line) - len(line.lstrip())
            depth = raw_indent // indent_unit
            description = _STRIP_MARKER_RE.sub("", line.lstrip()).strip()
            if not description:
                continue

            # 反馈：缩进不是基准宽度的整数倍 → 层级可能不符预期
            if raw_indent and raw_indent % indent_unit != 0:
                warnings.append(
                    f"line {line_no}: indent {raw_indent} is not a multiple of "
                    f"{indent_unit} — treated as L{depth}"
                )
            # 反馈：层级跳跃（常见手误）
            if depth - last_depth > 1:
                warnings.append(
                    f"line {line_no}: jumps from L{last_depth} to L{depth} — "
                    "indent one level at a time"
                )
            last_depth = depth

            while len(stack) > 1 and stack[-1][1] >= depth:
                stack.pop()

            parent_node, _ = stack[-1]
            child_idx = len(parent_node.children)
            node = TreeNode(
                description=description,
                depth=parent_node.depth + 1,
                node_path=parent_node.node_path + (child_idx,),
            )
            parent_node.children.append(node)
            stack.append((node, depth))

        # 去重但保持顺序
        seen: set[str] = set()
        unique: list[str] = []
        for w in warnings:
            if w not in seen:
                seen.add(w)
                unique.append(w)
        return root, unique

    def _detect_indent(self, lines: list[str]) -> int:
        """Return the smallest non-zero indent width found in the lines."""
        for line in lines:
            if not line.strip() or line.strip().startswith("#"):
                continue
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            if indent > 0:
                return indent
        return 2  # default
