from __future__ import annotations

from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static

from ...events import (
    DelegationEvent,
    NodeStatusEvent,
    StreamEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from ..themes import get_palette


@dataclass
class _TokenSegment:
    """Accumulated token text — appended to incrementally."""
    text: str = ""


@dataclass
class _ThinkingBlock:
    """A collapsible thinking section in the stream."""
    text: str = ""
    expanded: bool = False


class FocusStreamView(Widget):
    """Renders the focus node's streamed events (model text, tools, thinking).

    Uses a structured segment list as source of truth. Token events append
    to the current token segment; thinking events accumulate into a thinking
    block; other events flush the current token segment and render as
    standalone lines. The display is rebuilt from segments on each refresh.
    Thinking blocks are collapsed by default and can be expanded via
    ``expand_last_thinking()``.
    """

    DEFAULT_CSS = """
    FocusStreamView {
        height: 1fr;
        padding: 0 1;
        overflow-y: auto;
        scrollbar-gutter: stable;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._segments: list = []
        self._current_token: _TokenSegment | None = None
        self._current_thinking: _ThinkingBlock | None = None

    def compose(self) -> ComposeResult:
        yield Static(
            Text("(focus node stream — waiting…)", style=self._palette().muted),
            id="focus-content",
        )

    def _palette(self):
        """当前主题的渲染样式表（未挂载时回落默认主题）。"""
        return get_palette(getattr(self, "app", None))

    def render_event(self, event: StreamEvent) -> None:
        """Append one event to the stream display."""
        if isinstance(event, ThinkingEvent):
            self._flush_token()
            if self._current_thinking is None:
                self._current_thinking = _ThinkingBlock()
            self._current_thinking.text += event.text
        else:
            if self._current_thinking is not None:
                self._segments.append(self._current_thinking)
                self._current_thinking = None
            self._flush_token()

            if isinstance(event, TokenEvent):
                if self._current_token is None:
                    self._current_token = _TokenSegment()
                self._current_token.text += event.text
            elif isinstance(event, ToolCallEvent):
                self._add_line(self._render_tool_call(event))
            elif isinstance(event, ToolResultEvent):
                self._add_line(self._render_tool_result(event))
            elif isinstance(event, DelegationEvent):
                self._add_line(self._render_delegation(event))
            elif isinstance(event, NodeStatusEvent):
                if event.status in ("done", "error"):
                    self._add_line(self._render_status(event))

        self._refresh()

    def replay_history(self, events: list[StreamEvent]) -> None:
        """Replace content with a replay of historical events (focus switch)."""
        self.clear()
        for ev in events:
            self.render_event(ev)

    def clear(self) -> None:
        self._segments = []
        self._current_token = None
        self._current_thinking = None
        try:
            self.query_one("#focus-content", Static).update(Text(""))
        except Exception:
            pass

    def expand_last_thinking(self) -> None:
        """Toggle expansion of the most recent thinking block."""
        if self._current_thinking is not None:
            self._segments.append(self._current_thinking)
            self._current_thinking = None
            self._flush_token()
        for seg in reversed(self._segments):
            if isinstance(seg, _ThinkingBlock):
                seg.expanded = not seg.expanded
                self._refresh()
                return

    def get_text(self) -> str:
        """Return current rendered text as a string (for tests)."""
        return str(self._build_text())

    def _flush_token(self) -> None:
        if self._current_token is not None and self._current_token.text:
            self._segments.append(self._current_token)
        self._current_token = None

    def _add_line(self, line: Text) -> None:
        self._segments.append(line)

    def _render_tool_call(self, event: ToolCallEvent) -> Text:
        p = self._palette()
        line = Text("→ ", style=p.tool_call)
        line.append(event.tool_name, style=p.tool_call)
        if event.args_preview:
            line.append(f"({event.args_preview})", style=p.muted)
        line.append("\n")
        return line

    def _render_tool_result(self, event: ToolResultEvent) -> Text:
        p = self._palette()
        style = p.tool_result_error if event.is_error else p.tool_result_ok
        line = Text("← ", style=style)
        line.append(event.result_preview, style=style)
        line.append("\n")
        return line

    def _render_delegation(self, event: DelegationEvent) -> Text:
        p = self._palette()
        line = Text("→ 派发到 ", style=p.delegation)
        line.append(f"L{len(event.child_path)}{event.child_path}", style=p.delegation)
        line.append(f": {event.description}", style=p.delegation)
        line.append("\n")
        return line

    def _render_status(self, event: NodeStatusEvent) -> Text:
        p = self._palette()
        if event.status == "done":
            timing = f" [{event.elapsed:.1f}s]" if event.elapsed else ""
            return Text(f"✓ done{timing}\n", style=p.status_done)
        else:
            err = f" ← {event.error}" if event.error else ""
            return Text(f"✗ error{err}\n", style=p.status_error)

    def _render_thinking(self, blk: _ThinkingBlock) -> Text:
        p = self._palette()
        n_lines = blk.text.count("\n") + 1
        marker = "▾" if blk.expanded else "▸"
        header = Text(f"[{marker} thinking: {n_lines} lines]\n", style=p.thinking)
        if blk.expanded:
            header.append(Text(blk.text, style=p.thinking))
            header.append("\n")
        return header

    def _build_text(self) -> Text:
        """Build the full display Text from all segments."""
        out = Text()
        segments = list(self._segments)
        if self._current_thinking is not None:
            segments.append(self._current_thinking)
        if self._current_token is not None and self._current_token.text:
            segments.append(self._current_token)

        for seg in segments:
            if isinstance(seg, _TokenSegment):
                out.append(seg.text)
            elif isinstance(seg, _ThinkingBlock):
                out.append(self._render_thinking(seg))
            else:
                out.append(seg)
        return out

    def _refresh(self) -> None:
        try:
            self.query_one("#focus-content", Static).update(self._build_text())
        except Exception:
            pass