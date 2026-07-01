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


@dataclass
class _ThinkingBlock:
    """A collapsible thinking section in the stream."""
    text: str = ""
    expanded: bool = False


class FocusStreamView(Widget):
    """Renders the focus node's streamed events (model text, tools, thinking).

    Token events append incrementally; tool/thinking/delegation events render
    as formatted lines. Thinking blocks are collapsed by default and can be
    expanded via ``expand_last_thinking()``.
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
        self._text: Text = Text()
        self._thinking_blocks: list[_ThinkingBlock] = []
        self._current_thinking: _ThinkingBlock | None = None

    def compose(self) -> ComposeResult:
        yield Static(Text("(focus node stream — waiting…)", style="dim"), id="focus-content")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def render_event(self, event: StreamEvent) -> None:
        """Append one event to the stream display."""
        # Close any open thinking block when a non-thinking event arrives
        if not isinstance(event, ThinkingEvent) and self._current_thinking is not None:
            self._thinking_blocks.append(self._current_thinking)
            self._current_thinking = None

        if isinstance(event, TokenEvent):
            self._text.append(event.text)
        elif isinstance(event, ToolCallEvent):
            self._append_line(Text())
            line = Text("→ ", style="yellow")
            line.append(event.tool_name, style="yellow bold")
            if event.args_preview:
                line.append(f"({event.args_preview})")
            self._text.append(line)
            self._text.append("\n")
        elif isinstance(event, ToolResultEvent):
            self._append_line(Text())
            style = "red" if event.is_error else "dim"
            line = Text("← ", style=style)
            line.append(event.result_preview, style=style)
            self._text.append(line)
            self._text.append("\n")
        elif isinstance(event, ThinkingEvent):
            if self._current_thinking is None:
                self._current_thinking = _ThinkingBlock()
                # Append a fresh block placeholder to the text immediately
                self._append_line(Text())
                self._text.append(self._thinking_header(self._current_thinking))
                self._text.append("\n")
            self._current_thinking.text += event.text
            # If the current block is expanded, stream its content live too
            if self._current_thinking.expanded:
                self._text.append(Text(event.text, style="dim italic"))
        elif isinstance(event, DelegationEvent):
            self._append_line(Text())
            line = Text("→ 派发到 ", style="blue bold")
            line.append(f"L{len(event.child_path)}{event.child_path}", style="blue bold")
            line.append(f": {event.description}", style="blue")
            self._text.append(line)
            self._text.append("\n")
        elif isinstance(event, NodeStatusEvent):
            if event.status in ("done", "error"):
                self._append_line(Text())
                if event.status == "done":
                    timing = f" [{event.elapsed:.1f}s]" if event.elapsed else ""
                    self._text.append(Text(f"✓ done{timing}\n", style="green"))
                else:
                    err = f" ← {event.error}" if event.error else ""
                    self._text.append(Text(f"✗ error{err}\n", style="red"))

        if isinstance(event, ThinkingEvent):
            # Re-render so the (collapsed) header line-count reflects new text
            self._rebuild()
        else:
            self._refresh()

    def replay_history(self, events: list[StreamEvent]) -> None:
        """Replace content with a replay of historical events (focus switch)."""
        self.clear()
        for ev in events:
            self.render_event(ev)

    def clear(self) -> None:
        self._text = Text()
        self._thinking_blocks = []
        self._current_thinking = None
        try:
            self.query_one("#focus-content", Static).update(Text(""))
        except Exception:
            pass

    def expand_last_thinking(self) -> None:
        """Toggle expansion of the most recent thinking block."""
        target = self._current_thinking if self._current_thinking is not None else (
            self._thinking_blocks[-1] if self._thinking_blocks else None
        )
        if target is None:
            return
        target.expanded = not target.expanded
        self._rebuild()

    def get_text(self) -> str:
        """Return current rendered text as a string (for tests)."""
        return str(self._text)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _thinking_header(blk: _ThinkingBlock) -> Text:
        n_lines = blk.text.count("\n") + 1
        marker = "▾" if blk.expanded else "▸"
        return Text(f"[{marker} thinking: {n_lines} lines]", style="dim italic")

    def _append_line(self, t: Text) -> None:
        """Ensure we start on a new line before a block event."""
        if self._text.plain and not self._text.plain.endswith("\n"):
            self._text.append("\n")

    def _rebuild(self) -> None:
        """Rebuild ``_text`` from accumulated token state and thinking blocks.

        Token text is appended into ``_text`` as it streams and is not stored
        separately; we preserve the existing pre-block text and rewrite only
        the trailing thinking headers/contents each rebuild.
        """
        # Find the cut point: text up to the last "[... thinking: ...]" header
        # that we (re)generated. We track this by rebuilding from the marker
        # inserted when the first thinking block opened.
        plain = self._text.plain
        marker = "▸ thinking"
        down_marker = "▾ thinking"
        idx = plain.find(marker)
        if idx == -1:
            idx = plain.find(down_marker)
        if idx == -1:
            # No thinking header present yet — nothing to rebuild
            self._refresh()
            return
        # Cut back to the line before the first thinking header
        cut = plain.rfind("\n", 0, idx)
        if cut == -1:
            cut = 0
        else:
            cut += 1
        # Truncate _text to the cut point
        self._text = Text(plain[:cut])
        blocks = list(self._thinking_blocks)
        if self._current_thinking is not None:
            blocks.append(self._current_thinking)
        for i, blk in enumerate(blocks):
            self._append_line(Text())
            self._text.append(self._thinking_header(blk))
            self._text.append("\n")
            if blk.expanded:
                self._text.append(Text(blk.text, style="dim italic"))
                if not blk.text.endswith("\n"):
                    self._text.append("\n")
        self._refresh()

    def _refresh(self) -> None:
        try:
            self.query_one("#focus-content", Static).update(self._text)
        except Exception:
            pass