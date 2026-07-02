from __future__ import annotations

from ..events import NodeStatusEvent, StreamEvent
from .router import EventRouter
from .widgets.focus_stream import FocusStreamView
from .widgets.tree_view import TreeView


class TreeUIAdapter:
    """Bridges EventRouter events to TreeView + FocusStreamView widgets.

    Subscribes to the router. NodeStatusEvents update the tree (and the
    report view when root completes). Other events render in the focus
    stream only if they belong to the current focus node. On focus switch,
    replays the new focus node's buffered history into the stream view.
    """

    def __init__(
        self,
        tree_view: TreeView,
        focus_stream: FocusStreamView,
        router: EventRouter,
    ) -> None:
        self._tree_view = tree_view
        self._focus_stream = focus_stream
        self._router = router

    def start(self) -> None:
        self._router.add_listener(self._on_event)

    def stop(self) -> None:
        self._router.remove_listener(self._on_event)

    def set_focus(self, path: tuple[int, ...]) -> None:
        """Manually switch focus and replay history."""
        self._router.set_focus(path)
        self._tree_view.set_focus_pointer(path)
        self._focus_stream.replay_history(self._router.get_focus_history())

    def enable_auto_follow(self) -> None:
        self._router.enable_auto_follow()

    def _on_event(self, event: StreamEvent) -> None:
        if isinstance(event, NodeStatusEvent):
            self._tree_view.upsert_node(
                node_path=event.node_path,
                description=event.description,
                status=event.status,
                elapsed=event.elapsed,
                error=event.error,
            )
            if self._router.auto_follow:
                self._tree_view.set_focus_pointer(self._router.get_focus())

        if event.node_path == self._router.get_focus():
            self._focus_stream.render_event(event)