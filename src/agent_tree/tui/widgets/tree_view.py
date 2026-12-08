from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static

from ...tree_node import TreeNode
from ..render import fit, key_value, pad, progress, rule
from ..state import Path, UiState, parent_map, visible_nodes
from ..themes import get_palette

NodeStatus = Literal["pending", "running", "done", "error"]

# 状态图标字符（颜色由主题 palette 决定，见 _status_style）
_ICON_CHAR = {
    "pending": "○",
    "running": "◷",
    "done": "✓",
    "error": "✗",
}

_STATUS_WORD = {
    "pending": "QUEUED",
    "running": "RUNNING",
    "done": "DONE",
    "error": "ERROR",
}

_SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


@dataclass
class NodeState:
    node_path: Path
    description: str
    status: NodeStatus = "pending"
    elapsed: float | None = None
    error: str | None = None
    depth: int = 0
    children: list[NodeState] = field(default_factory=list)


def _fmt_elapsed(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    if seconds < 60:
        return f"{seconds:.1f}s"
    total = int(seconds)
    return f"{total // 60:02d}:{total % 60:02d}"


def _compact(value: int) -> str:
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)


class TreeView(Widget):
    """AGENT TREE 面板（参考 ``renderTreePane``）。

    - 行结构：``► ├─ ▼ ✓ label            DONE 1.5s``（选中行整行反色）
    - 折叠是视图状态（存在 ``UiState.collapsed``），流式事件到来时保留
    - 底部：会话预算条 + DEPTH/ACTIVE/QUEUED/ERRORS + 图例
    """

    can_focus = True

    DEFAULT_CSS = """
    TreeView {
        height: 1fr;
        border: solid $border;
        padding: 0 1;
        overflow-y: hidden;
    }
    TreeView:focus {
        border: solid $primary;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._root: NodeState | None = None
        self._node_states: dict[Path, NodeState] = {}
        self._tick: int = 0
        self._state: UiState = UiState()
        # 底部预算条所需的会话指标（由 app 推送）
        self._budget_used: int = 0
        self._budget_limit: int = 0
        self._errors: int = 0

    # ------------------------------------------------------------------
    # Theme / state
    # ------------------------------------------------------------------

    def _palette(self):
        """当前主题的渲染样式表（未挂载时回落默认主题）。"""
        return get_palette(getattr(self, "app", None))

    def _status_style(self, status: NodeStatus) -> str:
        return self._palette().status(status)

    def bind_state(self, state: UiState) -> None:
        """绑定共享视图状态（选择 / 折叠的唯一真相）。"""
        self._state = state
        self._refresh_display()

    @property
    def state(self) -> UiState:
        return self._state

    def compose(self) -> ComposeResult:
        yield Static(self._waiting_text(), id="tree-content")

    def _waiting_text(self) -> Text:
        """空状态：像素小树苗 + 提示文案（主题驱动配色）。"""
        text = Text()
        try:
            from ..pixel import get_default_sprite, sprite_to_text
            from ..themes import get_tree_palette

            sprite = get_default_sprite()
            text, _ = sprite_to_text(
                sprite,
                11,
                6,
                palette=get_tree_palette(getattr(self, "app", None)),
                background=self._palette().background,
            )
        except Exception:
            text = Text()
        p = self._palette()
        out = Text()
        out.append_text(text)
        out.append("\n")
        out.append("  (waiting for task — Ctrl+Enter to preview a plan)\n", style=p.muted)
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
    # Public API（保持向后兼容）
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
        """一次性载入完整计划树（全部 pending），用于执行前预览。"""
        self._root = None
        self._node_states = {}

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

    def upsert_node(
        self,
        node_path: Path,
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
        return (
            len(nodes),
            sum(1 for n in nodes if n.status == "done"),
            sum(1 for n in nodes if n.status == "error"),
        )

    def counts(self) -> tuple[int, int, int]:
        """Return (running, pending, max_depth)。"""
        nodes = list(self._node_states.values())
        running = sum(1 for n in nodes if n.status == "running")
        pending = sum(1 for n in nodes if n.status == "pending")
        depth = max((n.depth for n in nodes), default=0)
        return running, pending, depth

    def node_description(self, path: Path) -> str | None:
        node = self._node_states.get(path)
        return node.description if node else None

    def node_id(self, path: Path) -> str:
        """节点短 id：root / L1-0 / L2-0.1。"""
        if not path:
            return "root"
        return f"L{len(path)}-{'.'.join(str(i) for i in path)}"

    def set_budget(self, used: int, limit: int, errors: int = 0) -> None:
        self._budget_used = used
        self._budget_limit = limit
        self._errors = errors
        self._refresh_display()

    # ------------------------------------------------------------------
    # Focus / selection
    # ------------------------------------------------------------------

    def set_focus_pointer(self, path: Path | None) -> None:
        """高亮选中节点（None 回到根）。"""
        self._state.selected = path if path is not None else ()
        self._refresh_display()

    def get_focus_pointer(self) -> Path | None:
        return self._state.selected

    @property
    def _focus_pointer(self) -> Path | None:
        """兼容旧属性：选择指针现在存放在共享 UiState 里。"""
        return self._state.selected

    @_focus_pointer.setter
    def _focus_pointer(self, value: Path | None) -> None:
        self._state.selected = value if value is not None else ()

    @property
    def selected(self) -> Path:
        return self._state.selected

    def _visible(self):
        if self._root is None:
            return []
        return visible_nodes(self._node_states, self._root.node_path, self._state.collapsed)

    def _all_paths_ordered(self) -> list[Path]:
        """返回所有节点路径（显示顺序，忽略折叠）。"""
        if self._root is None:
            return []
        out: list[Path] = []
        self._collect_paths(self._root, out)
        return out

    def _collect_paths(self, node: NodeState, out: list) -> None:
        out.append(node.node_path)
        for child in node.children:
            self._collect_paths(child, out)

    def move_focus(self, direction: int) -> None:
        """在可见行中移动选择（+1 下 / -1 上）。"""
        visible = self._visible()
        if not visible:
            return
        paths = [v.path for v in visible]
        current = self._state.selected
        if current not in paths:
            self._state.selected = paths[0]
        else:
            idx = paths.index(current)
            self._state.selected = paths[max(0, min(len(paths) - 1, idx + direction))]
        self._refresh_display()

    def select_parent(self) -> None:
        parents = parent_map(self._node_states)
        parent = parents.get(self._state.selected)
        if parent is not None:
            self._state.selected = parent
            self._refresh_display()

    def toggle_selected(self) -> None:
        node = self._node_states.get(self._state.selected)
        if node is not None and node.children:
            self._state.toggle(self._state.selected)
            self._refresh_display()

    def on_key(self, event) -> None:
        """方向键移动选择（其余导航键由 app 统一处理）。"""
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

    def _width(self) -> int:
        try:
            return max(16, self.size.width)
        except Exception:
            return 60

    def _height(self) -> int:
        try:
            return self.size.height
        except Exception:
            return 0

    def _refresh_display(self) -> None:
        if self._root is None:
            return
        try:
            self.query_one("#tree-content", Static).update(self._build())
        except Exception:
            pass

    def redraw(self) -> None:
        """外部状态变化后重绘（app 在修改 UiState 后调用）。"""
        self._refresh_display()

    def _render_to_text(self, *, full: bool = True) -> Text:
        """渲染树为 Text（测试 / 调试用；``full`` 时不做窗口裁剪）。"""
        return self._build(full=full)

    def _build(self, *, full: bool = False) -> Text:
        p = self._palette()
        width = self._width()
        height = self._height()
        visible = self._visible()
        if not visible:
            return Text()

        footer_height = 0
        if not full and height >= 10:
            footer_height = min(6, max(4, height // 4))
        rows_height = (
            max(1, height - footer_height) if (not full and height) else len(visible)
        )

        selected_index = max(
            0, next((i for i, v in enumerate(visible) if v.path == self._state.selected), 0)
        )
        if full or not height:
            rows = visible
        else:
            scroll = max(
                0, min(selected_index - rows_height // 2, len(visible) - rows_height)
            )
            rows = visible[scroll : scroll + rows_height]

        out = Text(no_wrap=True, overflow="ignore")
        for index, item in enumerate(rows):
            node = self._node_states[item.path]
            out.append_text(self._render_row(node, item, width))
            if index != len(rows) - 1 or footer_height:
                out.append("\n")

        if footer_height:
            out.append_text(self._render_footer(width))
        return out

    def _render_row(self, node: NodeState, item, width: int) -> Text:
        p = self._palette()
        selected = item.path == self._state.selected
        bg = p.selected if selected else None
        style_bg = f" on {bg}" if bg else ""

        icon_char = _ICON_CHAR[node.status]
        icon_style = self._status_style(node.status)
        if node.status == "running":
            icon_char = _SPINNER_FRAMES[self._tick]

        branch = "" if node.depth == 0 else f"{item.prefix}{'└─' if item.is_last else '├─'}"
        if node.children:
            fold = "▼ " if self._state.is_expanded(item.path) else "▶ "
        else:
            fold = "· "
        marker = "► " if selected else "  "

        right = f"{_STATUS_WORD[node.status]} {_fmt_elapsed(node.elapsed)}"
        name = f"{marker}{branch}{fold}{icon_char} "
        name_width = max(6, width - len(right) - 2)

        out = Text()
        out.append(name, style=(p.focus_marker if selected else p.muted) + style_bg)
        label_style = (
            (p.bright if selected else (p.dim if node.status == "pending" else p.text))
            + (" bold" if selected or node.depth == 0 else "")
            + style_bg
        )
        out.append(fit(node.description, max(4, name_width - len(name))), style=label_style)

        if node.status == "error" and node.error:
            out.append(f"  ← {fit(node.error, 24)}", style=p.status_error + style_bg)

        gap = width - out.cell_len - len(right)
        if gap > 0:
            out.append(" " * gap, style=f"on {bg}" if bg else "")
        out.append(
            right,
            style=self._status_style(node.status) + (" bold" if selected else "") + style_bg,
        )
        return pad(out, width, style=f"on {bg}" if bg else None)

    def _render_footer(self, width: int) -> Text:
        p = self._palette()
        out = Text(no_wrap=True, overflow="ignore")
        out.append_text(rule(width, p.dim))
        out.append("\n")
        used = _compact(self._budget_used)
        limit = _compact(self._budget_limit) if self._budget_limit else "—"
        out.append_text(key_value(width, "SESSION", f"{used} / {limit}", p.dim, p.text))
        out.append("\n")
        ratio = (self._budget_used / self._budget_limit) if self._budget_limit else 0.0
        out.append_text(progress(width, ratio, p.primary, p.border))
        out.append("\n")
        running, pending, depth = self.counts()
        stats_line = (
            f"DEPTH {depth}   ACTIVE {running}   QUEUED {pending}   ERRORS {self._errors}"
        )
        out.append(fit(stats_line, width), style=p.dim)
        out.append("\n")
        out.append(fit("● running  ✓ done  ▸ folded  · queued", width), style=p.dim)
        return out
