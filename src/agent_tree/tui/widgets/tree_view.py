from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import Static

from ...tree_node import TreeNode
from ..themes import get_palette

NodeStatus = Literal["pending", "running", "done", "error"]

# 状态图标字符（颜色由主题 palette 决定，见 _status_style）
_ICON_CHAR = {
    "pending": "○",
    "running": "◷",
    "done": "✓",
    "error": "✗",
}

_SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


@dataclass
class NodeState:
    node_path: tuple[int, ...]
    description: str
    status: NodeStatus = "pending"
    elapsed: float | None = None
    error: str | None = None
    depth: int = 0
    children: list[NodeState] = field(default_factory=list)


class TreeView(Widget):
    """Live tree progress widget with spinner animation for running nodes."""

    can_focus = True

    # 计划预览模式下的快捷键（由 app 侧动作实现，非计划模式时为 no-op）
    BINDINGS = [
        Binding("enter", "app.plan_run", "Run", show=False),
        Binding("escape", "app.plan_edit", "Back", show=False),
        Binding("d", "app.plan_decompose", "AI split", show=False),
    ]

    DEFAULT_CSS = """
    TreeView {
        height: 1fr;
        padding: 0 1;
        overflow-y: auto;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._root: NodeState | None = None
        self._node_states: dict[tuple[int, ...], NodeState] = {}
        self._tick: int = 0
        self._focus_pointer: tuple[int, ...] | None = None

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def _palette(self):
        """当前主题的渲染样式表（未挂载时回落默认主题）。"""
        return get_palette(getattr(self, "app", None))

    def _status_style(self, status: NodeStatus) -> str:
        p = self._palette()
        return {
            "pending": p.status_pending,
            "running": p.status_running,
            "done": p.status_done,
            "error": p.status_error,
        }[status]

    def compose(self) -> ComposeResult:
        yield Static(self._waiting_text(), id="tree-content")

    def _waiting_text(self) -> Text:
        """空状态：像素小树苗 + 提示文案（主题驱动配色）。"""
        try:
            v = self.app.current_theme.variables
        except Exception:
            v = {}
        light = v.get("logo-light", "green")
        main = v.get("logo-main", "green")
        trunk = v.get("logo-trunk", "green")
        p = self._palette()
        out = Text()
        for row, color in [
            ("   ▄██▄   ", light),
            ("  ██████  ", main),
            ("   ▀██▀   ", main),
            ("    ██    ", trunk),
            ("    ██    ", trunk),
            (" ▄▄▄██▄▄▄ ", main),
        ]:
            out.append(row + "\n", style=color)
        out.append("\n  (waiting for task…)\n", style=p.muted)
        return out

    def on_mount(self) -> None:
        self.set_interval(0.12, self._tick_spinner)

    def _tick_spinner(self) -> None:
        if self._has_running():
            self._tick = (self._tick + 1) % len(_SPINNER_FRAMES)
            self._refresh_display()

    def _has_running(self) -> bool:
        return any(n.status == "running" for n in self._node_states.values())

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def reset(self) -> None:
        self._root = None
        self._node_states = {}
        try:
            self.query_one("#tree-content", Static).update(self._waiting_text())
        except Exception:
            pass

    def init_tree(self, root_description: str) -> None:
        self._root = None
        self._node_states = {}
        root = NodeState(node_path=(), description=root_description, depth=0)
        self._root = root
        self._node_states[()] = root
        self._refresh_display()

    def load_plan(self, tree: TreeNode) -> None:
        """一次性载入完整计划树（全部 pending），用于执行前预览。

        执行阶段 NodeStatusEvent 会按 node_path 逐节点 upsert，
        因此预览的 pending 节点会被自然“点亮”为 running/done。
        """
        self._root = None
        self._node_states = {}
        self._focus_pointer = None

        def build(node: TreeNode) -> NodeState:
            state = NodeState(
                node_path=node.node_path,
                description=node.description,
                status="pending",
                depth=node.depth,
            )
            self._node_states[state.node_path] = state
            for child in node.children:
                state.children.append(build(child))
            return state

        self._root = build(tree)
        self._refresh_display()

    def node_description(self, path: tuple[int, ...]) -> str | None:
        node = self._node_states.get(path)
        return node.description if node else None

    def upsert_node(
        self,
        node_path: tuple[int, ...],
        description: str,
        status: NodeStatus,
        elapsed: float | None = None,
        error: str | None = None,
    ) -> None:
        if node_path not in self._node_states:
            depth = len(node_path)
            node = NodeState(node_path=node_path, description=description, depth=depth)
            self._node_states[node_path] = node
            parent_path = node_path[:-1]
            if parent_path in self._node_states:
                parent = self._node_states[parent_path]
                if node not in parent.children:
                    parent.children.append(node)

        n = self._node_states[node_path]
        n.status = status
        n.description = description
        n.elapsed = elapsed
        n.error = error
        self._refresh_display()

    def stats(self) -> tuple[int, int, int]:
        """Return (total, done, error) node counts."""
        nodes = list(self._node_states.values())
        return len(nodes), sum(1 for n in nodes if n.status == "done"), sum(1 for n in nodes if n.status == "error")

    # ------------------------------------------------------------------
    # Focus navigation
    # ------------------------------------------------------------------

    def set_focus_pointer(self, path: tuple[int, ...] | None) -> None:
        """Highlight the given node as the focus node (or None to clear)."""
        self._focus_pointer = path
        self._refresh_display()

    def get_focus_pointer(self) -> tuple[int, ...] | None:
        return self._focus_pointer

    def _all_paths_ordered(self) -> list[tuple[int, ...]]:
        """Return all node paths in display order (root, then depth-first)."""
        if self._root is None:
            return []
        out: list[tuple[int, ...]] = []
        self._collect_paths(self._root, out)
        return out

    def _collect_paths(self, node: NodeState, out: list) -> None:
        out.append(node.node_path)
        for child in node.children:
            self._collect_paths(child, out)

    def move_focus(self, direction: int) -> None:
        """Move focus by +1 (down) or -1 (up) in display order."""
        paths = self._all_paths_ordered()
        if not paths:
            return
        current = self._focus_pointer
        if current is None or current not in paths:
            self._focus_pointer = paths[0]
            self._refresh_display()
            return
        idx = paths.index(current)
        new_idx = max(0, min(len(paths) - 1, idx + direction))
        self._focus_pointer = paths[new_idx]
        self._refresh_display()

    def _render_to_text(self) -> Text:
        """Render the tree to a Text object (for tests)."""
        out = Text()
        if self._root is not None:
            self._render_node(self._root, out, prefix="", is_last=True)
        return out

    def on_key(self, event) -> None:
        """Handle up/down arrow to move focus."""
        if event.key == "down":
            self.move_focus(1)
            event.stop()
            event.prevent_default()
        elif event.key == "up":
            self.move_focus(-1)
            event.stop()
            event.prevent_default()

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _refresh_display(self) -> None:
        if self._root is None:
            return
        rich_text = Text()
        self._render_node(self._root, rich_text, prefix="", is_last=True)
        try:
            self.query_one("#tree-content", Static).update(rich_text)
        except Exception:
            pass

    def _render_node(
        self, node: NodeState, out: Text, prefix: str, is_last: bool
    ) -> None:
        p = self._palette()
        icon_char = _ICON_CHAR[node.status]
        icon_style = self._status_style(node.status)
        if node.status == "running":
            icon_char = _SPINNER_FRAMES[self._tick]

        connector = "└ " if is_last else "├ "
        label = f"L{node.depth}" if node.depth > 0 else "root"
        desc = node.description[:60] + "…" if len(node.description) > 60 else node.description

        is_focus = self._focus_pointer == node.node_path
        focus_marker = "► " if is_focus else ""

        if node.elapsed is not None:
            timing = f" [{node.elapsed:.1f}s]"
        elif node.status == "running":
            timing = " [running…]"
        else:
            timing = ""

        if node.depth == 0:
            out.append(focus_marker, style=p.focus_marker if is_focus else p.muted)
            out.append(f"{icon_char} ", style=icon_style)
            out.append(desc, style=p.muted if node.status == "pending" else p.title)
            out.append(timing, style=p.muted)
        else:
            out.append(prefix + connector, style=p.muted)
            out.append(focus_marker, style=p.focus_marker if is_focus else p.muted)
            out.append(f"{icon_char} ", style=icon_style)
            out.append(f"{label} · ", style=p.muted)
            if node.status == "pending":
                desc_style = p.focus_marker if is_focus else p.muted
            else:
                desc_style = "bold" if is_focus else "default"
            out.append(desc, style=desc_style)
            out.append(timing, style=p.muted)

        if node.status == "error" and node.error:
            out.append(f"  ← {node.error[:40]}", style=p.status_error)

        out.append("\n")

        child_prefix = prefix + ("  " if is_last else "│ ")
        for i, child in enumerate(node.children):
            self._render_node(child, out, child_prefix, i == len(node.children) - 1)
