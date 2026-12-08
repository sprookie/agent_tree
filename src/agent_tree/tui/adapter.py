"""TreeUIAdapter —— 把 EventRouter 的事件桥接到各个面板。

职责（对应参考实现里 App + renderer 的分工）：

- 事件 → 树节点状态（``TreeView.upsert_node``）
- 事件 → 日志行（``FocusStreamView`` 内部的 ``LogStore``）
- 事件 → 会话指标（``SessionMetrics``）与原始事件流（``TraceView``）
- 自动跟随：``router`` 的 focus 变化同步到 ``UiState.selected``
- **hold（暂停）**：暂停期间不更新任何面板，事件仍进 router 缓冲；
  恢复时用 ``replay()`` 按全局顺序重建树、日志与指标。

所有参数在旧签名 ``(tree_view, focus_stream, router)`` 之后都是可选关键字，
既有测试与调用方无需改动。
"""

from __future__ import annotations

from collections.abc import Callable

from ..events import NodeStatusEvent, StreamEvent
from .metrics import SessionMetrics
from .router import EventRouter
from .state import UiState, descendant_ids
from .widgets.focus_stream import FocusStreamView
from .widgets.panes import TraceView
from .widgets.tree_view import TreeView


class TreeUIAdapter:
    """Bridges EventRouter events to the TUI panels."""

    def __init__(
        self,
        tree_view: TreeView,
        focus_stream: FocusStreamView,
        router: EventRouter,
        *,
        state: UiState | None = None,
        metrics: SessionMetrics | None = None,
        trace: TraceView | None = None,
        on_change: Callable[[StreamEvent], None] | None = None,
        model: str = "",
    ) -> None:
        self._tree_view = tree_view
        self._focus_stream = focus_stream
        self._router = router
        self._state = state or tree_view.state
        self._metrics = metrics
        self._trace = trace
        self._on_change = on_change
        self._model = model
        self._paused = False
        self._replaying = False
        # 输出面板作用域：selection = 选中节点 + 子树；all = 整棵树
        self._scope_mode = "selection"
        self._scope_path: tuple[int, ...] | None = None
        self._scope_ids: set[tuple[int, ...]] | None = None

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def start(self) -> None:
        self._router.add_listener(self._on_event)

    def stop(self) -> None:
        self._router.remove_listener(self._on_event)

    # ------------------------------------------------------------------
    # 焦点 / 跟随
    # ------------------------------------------------------------------

    def set_focus(self, path: tuple[int, ...]) -> None:
        """手动选中节点：关闭自动跟随并同步选择。"""
        self._router.set_focus(path)
        self._state.selected = path
        self._tree_view.redraw()
        self._sync_scope(force=True)
        if self._on_change:
            self._on_change(NodeStatusEvent(node_path=path, status="running"))

    def enable_auto_follow(self) -> None:
        self._router.enable_auto_follow()

    def set_scope_mode(self, mode: str) -> None:
        """``selection``（默认）或 ``all``（logs 标签页：整棵树）。"""
        self._scope_mode = mode
        self._sync_scope(force=True)

    def _descendants(self, path: tuple[int, ...]) -> set[tuple[int, ...]]:
        return descendant_ids(self._tree_view._node_states, path)

    def _sync_scope(self, *, force: bool = False) -> None:
        """把输出面板作用域同步到当前选择 / 树结构。"""
        nodes = self._tree_view._node_states
        root = () if self._scope_mode == "all" else self._state.selected
        ids = descendant_ids(nodes, root) if nodes else {root}
        if force or root != self._scope_path or ids != self._scope_ids:
            self._focus_stream.set_scope(root, ids)
            self._scope_path = root
            self._scope_ids = ids

    # ------------------------------------------------------------------
    # hold / replay
    # ------------------------------------------------------------------

    @property
    def paused(self) -> bool:
        return self._paused

    def set_paused(self, paused: bool) -> None:
        """hold 事件流；恢复时重放缓冲事件。"""
        if paused == self._paused:
            return
        self._paused = paused
        if not paused:
            self.replay()

    def replay(self) -> None:
        """按全局顺序用 router 缓冲重建树、日志与指标。

        重放不改变用户当前的选择（hold 期间的选择应被尊重）。
        """
        events = self._router.all_events()
        selected = self._state.selected
        self._tree_view.reset()
        self._focus_stream.clear()
        if self._metrics is not None:
            self._metrics.nodes.clear()
        self._replaying = True
        try:
            for event in events:
                self._apply(event, notify=False)
        finally:
            self._replaying = False
        if selected in self._tree_view._node_states or not self._tree_view._node_states:
            self._state.selected = selected
        self._sync_scope(force=True)
        self._tree_view.redraw()
        self._focus_stream.redraw()
        if self._on_change and events:
            self._on_change(events[-1])

    # ------------------------------------------------------------------
    # 事件应用
    # ------------------------------------------------------------------

    def _on_event(self, event: StreamEvent) -> None:
        if self._paused:
            return
        self._apply(event, notify=True)

    def _apply(self, event: StreamEvent, *, notify: bool) -> None:
        if isinstance(event, NodeStatusEvent):
            self._tree_view.upsert_node(
                node_path=event.node_path,
                description=event.description,
                status=event.status,
                elapsed=event.elapsed,
                error=event.error,
            )
            if self._router.auto_follow and not self._replaying:
                self._state.selected = self._router.get_focus()
                self._tree_view.redraw()
            # 树结构或选择可能变化 → 同步输出作用域
            self._sync_scope()

        # 日志与事件流：全部事件都写入（输出面板按作用域过滤）
        self._focus_stream.render_event(event)
        if self._trace is not None:
            self._trace.add_event(event)
        if self._metrics is not None:
            self._metrics.observe(event, model=self._model)

        if notify and self._on_change:
            self._on_change(event)
