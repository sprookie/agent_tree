"""EventRouter — per-node ring buffer + focus state for TUI observability.

The executor publishes StreamEvents (each carrying a node_path). The router
buffers them per-node and tracks which node the UI is focused on. Focus
auto-follows the most recent ``running`` node unless the user manually
pinned a focus. This design lets later UI work add "view any node" by
simply changing the subscription — the router and executor stay unchanged.
"""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable

from ..events import NodeStatusEvent, StreamEvent


class EventRouter:
    def __init__(self, capacity: int = 2000) -> None:
        self._capacity = capacity
        self._buffers: dict[tuple[int, ...], deque[StreamEvent]] = defaultdict(
            lambda: deque(maxlen=capacity)
        )
        # 全局顺序缓冲：暂停（hold）后据此重放，恢复真实顺序
        self._all: deque[StreamEvent] = deque(maxlen=capacity)
        self._focus: tuple[int, ...] = ()
        self._auto_follow: bool = True
        self._listeners: list[Callable[[StreamEvent], None]] = []

    def publish(self, event: StreamEvent) -> None:
        """Buffer event per-node, update focus if auto-following, notify listeners."""
        self._buffers[event.node_path].append(event)
        self._all.append(event)
        if (
            self._auto_follow
            and isinstance(event, NodeStatusEvent)
            and event.status == "running"
        ):
            self._focus = event.node_path
        for cb in list(self._listeners):
            cb(event)

    def put_nowait(self, event: StreamEvent) -> None:
        """Sync queue-compatible interface for TreeExecutor._emit."""
        self.publish(event)

    def set_focus(self, path: tuple[int, ...]) -> None:
        """Manually pin focus to a node; disables auto-follow."""
        self._auto_follow = False
        self._focus = path

    def enable_auto_follow(self) -> None:
        """Resume auto-following the most recent running node."""
        self._auto_follow = True

    @property
    def auto_follow(self) -> bool:
        return self._auto_follow

    def get_focus(self) -> tuple[int, ...]:
        return self._focus

    def get_history(self, path: tuple[int, ...]) -> list[StreamEvent]:
        """Return a snapshot copy of a node's buffered events."""
        return list(self._buffers.get(path, ()))

    def get_focus_history(self) -> list[StreamEvent]:
        """Return a snapshot of the current focus node's events."""
        return list(self._buffers.get(self._focus, ()))

    def all_events(self) -> list[StreamEvent]:
        """全局顺序的全部缓冲事件（暂停后重放用）。"""
        return list(self._all)

    def add_listener(self, cb: Callable[[StreamEvent], None]) -> None:
        self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[StreamEvent], None]) -> None:
        try:
            self._listeners.remove(cb)
        except ValueError:
            pass

    def reset(self) -> None:
        """Clear all buffers and reset focus to defaults."""
        self._buffers.clear()
        self._all.clear()
        self._focus = ()
        self._auto_follow = True
