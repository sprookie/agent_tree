"""LogStore —— 把 StreamEvent 归一化为带时间戳与级别的日志行。

参考实现（``src/core/types.ts`` 的 ``LogEntry`` + ``logsForNode``）的 Python 化：

- 级别沿用参考的 8 级：``think | tool | ok | read | note | wait | error | exec``；
- 选中父节点时，UI 通过 ``descendant_ids`` 收集整个分支的日志；
- 流式 token / thinking 会**合并**到同一条目，避免把输出切成碎片；
- 环形缓冲（默认 400 条），避免长跑任务把内存吃满。

事件 → 级别的映射：

======================  ========  ==========================================
事件                     级别      消息
======================  ========  ==========================================
ThinkingEvent            think     累积的推理文本（默认折叠）
TokenEvent               note      累积的模型输出文本
ToolCallEvent            tool      ``→ name(args)``
ToolResultEvent          ok/error  ``← preview``
DelegationEvent          exec      ``→ delegate L2 (0, 1): description``
NodeStatusEvent(done)    ok        ``done · 2.1s``
NodeStatusEvent(error)   error     ``error · message``
======================  ========  ==========================================
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime

from ..events import (
    DelegationEvent,
    NodeStatusEvent,
    StreamEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)

Level = str
Path = tuple[int, ...]

LEVELS: tuple[str, ...] = ("think", "tool", "ok", "read", "note", "wait", "error", "exec")


@dataclass
class LogEntry:
    """一条日志。``stream`` 标记它是否由流式事件合并而来。"""

    id: int
    node_path: Path
    timestamp: str
    level: Level
    message: str
    stream: str = ""  # "" | "token" | "thinking"
    expanded: bool = False
    tool_name: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def is_thinking(self) -> bool:
        return self.stream == "thinking"

    def line_count(self) -> int:
        return self.message.count("\n") + 1

    def event_name(self) -> str:
        """事件流里显示的名字（对齐参考实现的 tool.call / tool.result 风格）。"""
        if self.level == "think":
            return "thinking"
        if self.level == "tool":
            return "tool.call"
        if self.level == "ok":
            return "tool.result" if self.message.startswith("←") else "node.done"
        if self.level == "error":
            return "error"
        if self.level == "note":
            return "stream"
        if self.level == "exec":
            return "delegation"
        return self.level


class LogStore:
    """事件 → 日志行的归一化与查询。"""

    def __init__(
        self,
        capacity: int = 400,
        clock: Callable[[], str] | None = None,
    ) -> None:
        self._capacity = capacity
        self._entries: deque[LogEntry] = deque(maxlen=capacity)
        self._last_by_node: dict[Path, LogEntry] = {}
        self._next_id = 0
        self._clock = clock or (lambda: datetime.now().strftime("%H:%M:%S"))

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------

    def add_event(self, event: StreamEvent) -> LogEntry | None:
        """归一化一个事件；无需落日志的事件返回 ``None``。"""
        path = event.node_path

        if isinstance(event, ThinkingEvent):
            return self._append_stream(path, "think", "thinking", event.text)
        if isinstance(event, TokenEvent):
            return self._append_stream(path, "note", "token", event.text)
        if isinstance(event, ToolCallEvent):
            args = f"({event.args_preview})" if event.args_preview else "()"
            entry = self._push(path, "tool", f"→ {event.tool_name}{args}")
            entry.tool_name = event.tool_name
            entry.meta["call_id"] = event.call_id
            return entry
        if isinstance(event, ToolResultEvent):
            level = "error" if event.is_error else "ok"
            return self._push(path, level, f"← {event.result_preview}")
        if isinstance(event, DelegationEvent):
            depth = len(event.child_path)
            return self._push(
                path,
                "exec",
                f"→ delegate L{depth} {event.child_path}: {event.description}",
            )
        if isinstance(event, NodeStatusEvent):
            if event.status == "done":
                timing = f" · {event.elapsed:.1f}s" if event.elapsed else ""
                return self._push(path, "ok", f"done{timing}")
            if event.status == "error":
                err = f" · {event.error}" if event.error else ""
                return self._push(path, "error", f"error{err}")
            return None
        return None

    def _append_stream(
        self, path: Path, level: Level, stream: str, text: str
    ) -> LogEntry:
        last = self._last_by_node.get(path)
        if last is not None and last.stream == stream and self._is_live(last):
            last.message += text
            return last
        entry = self._push(path, level, text)
        entry.stream = stream
        return entry

    def _is_live(self, entry: LogEntry) -> bool:
        """条目是否仍在环形缓冲里（未被淘汰）。"""
        return entry.id > self._next_id - self._capacity

    def _push(self, path: Path, level: Level, message: str) -> LogEntry:
        self._next_id += 1
        entry = LogEntry(
            id=self._next_id,
            node_path=path,
            timestamp=self._clock(),
            level=level,
            message=message,
        )
        self._entries.append(entry)
        self._last_by_node[path] = entry
        return entry

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def all(self) -> list[LogEntry]:
        return list(self._entries)

    def entries_for(
        self,
        node_path: Path,
        descendants: Iterable[Path] | None = None,
        needle: str = "",
    ) -> list[LogEntry]:
        """节点作用域（默认含子树）+ 文本过滤。"""
        ids = set(descendants) if descendants is not None else {node_path}
        ids.add(node_path)
        key = needle.strip().lower()
        return [
            e
            for e in self._entries
            if e.node_path in ids
            and (not key or key in f"{e.level} {e.message}".lower())
        ]

    def recent(self, count: int) -> list[LogEntry]:
        """最近 ``count`` 条（倒序，最新在前）。"""
        if count <= 0:
            return []
        return list(reversed(list(self._entries)[-count:]))

    def token_total(self, node_path: Path | None = None) -> int:
        """估算 token（按 4 字符 ≈ 1 token）。"""
        total = 0
        for e in self._entries:
            if node_path is None or e.node_path == node_path:
                total += len(e.message) // 4
        return total

    def expand_last_thinking(self, node_path: Path | None = None) -> LogEntry | None:
        """切换最近一条 thinking 条目的展开状态。"""
        for entry in reversed(self._entries):
            if entry.is_thinking and (node_path is None or entry.node_path == node_path):
                entry.expanded = not entry.expanded
                return entry
        return None

    def clear(self) -> None:
        self._entries.clear()
        self._last_by_node.clear()
