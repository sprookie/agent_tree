"""UiState 与纯函数视图操作 —— 参考 ``src/core/store.ts`` + ``src/core/tree.ts``。

设计要点（与参考一致）：

- **折叠是视图状态，不是后端事实**：流式 snapshot 到来时必须保留，因此折叠集合
  存在 ``UiState`` 里，而不是节点上。
- 所有操作都是纯函数（输入 state + 树结构，输出修改后的 state），
  便于单元测试，也便于 TUI 之外的复用。

与参考的差异：参考用字符串 ``NodeId``，本项目用 ``node_path`` 元组
（``()`` 为根，``(0, 1)`` 为第一个子节点的第二个子节点）。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

Pane = Literal["tree", "output", "inspector"]
Tab = Literal["tree", "logs", "diff", "trace", "report"]
Path = tuple[int, ...]

PANES: tuple[Pane, ...] = ("tree", "output", "inspector")
TABS: tuple[Tab, ...] = ("tree", "logs", "diff", "trace", "report")


@dataclass
class UiState:
    """视图状态（不含后端事实）。"""

    selected: Path = ()
    focus: Pane = "tree"
    tab: Tab = "tree"
    collapsed: set[Path] = field(default_factory=set)
    command: str = ""
    command_mode: bool = False
    log_filter: str = ""
    show_help: bool = False
    message: str = ""
    paused: bool = False

    # ── 选择 / 折叠 ─────────────────────────────────────────────────
    def is_expanded(self, path: Path) -> bool:
        return path not in self.collapsed

    def toggle(self, path: Path) -> None:
        if path in self.collapsed:
            self.collapsed.discard(path)
        else:
            self.collapsed.add(path)

    def expand_all(self) -> None:
        self.collapsed.clear()

    def collapse_all(self, paths: Iterable[Path]) -> None:
        self.collapsed.update(paths)


@dataclass(frozen=True)
class VisibleNode:
    """按展开状态拍平后的一行。"""

    path: Path
    depth: int
    prefix: str
    is_last: bool


def visible_nodes(
    nodes: Mapping[Path, Any],
    root: Path = (),
    collapsed: Iterable[Path] = (),
) -> list[VisibleNode]:
    """把父子映射按展开状态拍平成带 ASCII 前缀的行。

    ``nodes`` 的值需要暴露 ``children``（元素带 ``node_path``），
    也就是 ``TreeView.NodeState`` 的形状。
    """
    collapsed_set = set(collapsed)
    out: list[VisibleNode] = []

    def visit(path: Path, depth: int, prefix: str, is_last: bool) -> None:
        node = nodes.get(path)
        if node is None:
            return
        out.append(VisibleNode(path, depth, prefix, is_last))
        if path in collapsed_set:
            return
        children: Sequence[Any] = getattr(node, "children", ())
        for index, child in enumerate(children):
            last = index == len(children) - 1
            child_prefix = "" if depth == 0 else prefix + ("   " if is_last else "│  ")
            visit(tuple(child.node_path), depth + 1, child_prefix, last)

    visit(root, 0, "", True)
    return out


def move_selection(state: UiState, visible: Sequence[VisibleNode], delta: int) -> None:
    """在可见行中上下移动选择。"""
    if not visible:
        return
    paths = [v.path for v in visible]
    current = paths.index(state.selected) if state.selected in paths else 0
    state.selected = paths[max(0, min(len(paths) - 1, current + delta))]


def select_parent(state: UiState, parent_of: Mapping[Path, Path | None]) -> None:
    """跳到父节点。"""
    parent = parent_of.get(state.selected)
    if parent is not None:
        state.selected = parent


def toggle_selected(state: UiState, nodes: Mapping[Path, Any]) -> None:
    """展开 / 折叠选中分支（叶子无操作）。"""
    node = nodes.get(state.selected)
    if node is not None and getattr(node, "children", ()):
        state.toggle(state.selected)


def cycle_focus(state: UiState, *, reverse: bool = False, inspector_visible: bool = True) -> None:
    """在 tree → output → inspector 之间循环焦点。"""
    panes: list[Pane] = list(PANES) if inspector_visible else ["tree", "output"]
    index = panes.index(state.focus) if state.focus in panes else 0
    state.focus = panes[(index + (-1 if reverse else 1)) % len(panes)]


def cycle_tab(state: UiState, *, reverse: bool = False) -> None:
    index = TABS.index(state.tab) if state.tab in TABS else 0
    state.tab = TABS[(index + (-1 if reverse else 1)) % len(TABS)]


def parent_map(nodes: Mapping[Path, Any]) -> dict[Path, Path | None]:
    """由父子关系反推 ``path -> parent``（根的父为 None）。"""
    out: dict[Path, Path | None] = {path: None for path in nodes}
    for path, node in nodes.items():
        for child in getattr(node, "children", ()):
            out[tuple(child.node_path)] = path
    return out


def descendant_ids(nodes: Mapping[Path, Any], root: Path) -> set[Path]:
    """选中父节点时，把子任务与工具日志一起纳入输出。"""
    result: set[Path] = set()
    stack = [root]
    while stack:
        path = stack.pop()
        if path in result:
            continue
        result.add(path)
        node = nodes.get(path)
        if node is None:
            continue
        stack.extend(tuple(child.node_path) for child in getattr(node, "children", ()))
    return result


def node_path_labels(nodes: Mapping[Path, Any], path: Path, root: Path = ()) -> str:
    """输出面包屑：``root / child / grandchild``。"""
    labels: list[str] = []
    current: Path | None = path
    parents = parent_map(nodes)
    guard = 0
    while current is not None and guard < 64:
        node = nodes.get(current)
        if node is None:
            break
        labels.append(getattr(node, "description", "?"))
        current = parents.get(current)
        guard += 1
    return " / ".join(reversed(labels))
