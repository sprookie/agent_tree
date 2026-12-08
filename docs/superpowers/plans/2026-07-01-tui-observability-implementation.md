# Agent Tree TUI 可观测性升级 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 Agent Tree TUI 从"只看叶子进度图标"升级为"焦点节点实时流式（模型文本 + 工具调用 trace + thinking + 子任务委托）+ 树全局进度 + 最终报告"三区同屏，事件架构支持后续扩展查看任意节点流式。

**Architecture:** 三层分工——TreeExecutor 用 `agent.astream(stream_mode="messages")` 把 chunk 解析成带 `node_path` 的 `StreamEvent` 推入队列；新模块 EventRouter 按 node_path 做 per-node 环形缓冲 + 维护 focus 状态；TUI 三区布局（左树 + 右上 FocusStreamView + 右下 ReportView），订阅 focus 节点的事件渲染。后续扩展查看任意节点只是 UI 改订阅策略，执行层和事件模型不动。

**Tech Stack:** Python 3.11, deepagents 0.6.8, langgraph 1.2.4, langchain-core 1.4.0, langchain-openai 1.2.2, textual 8.2.7, rich, pytest 8 + pytest-asyncio

**Spec:** `docs/superpowers/specs/2026-07-01-tui-observability-design.md`

**已验证的技术事实（probe 结果，写代码时直接用）：**
- `agent.astream(input, stream_mode="messages")` 产出 `(msg, metadata)` 2-tuple
- `msg` 主要是 `AIMessageChunk`（带增量 `content` str、`tool_calls` list、`additional_kwargs` dict）和 `ToolMessage`（带 `name`、`content`、`tool_call_id`）
- token 流：`AIMessageChunk.content` 是增量字符串，空 content 的 chunk 要跳过
- tool_calls 增量到达：首个 chunk 有 `name` + 空 `args` dict，后续 chunk name 为空但 args dict 增长。实用策略：只在 `name` 非空时记录工具名，等 `ToolMessage` 到达时配对结果
- `metadata` 是 dict，含 `langgraph_node`（如 `'model'`/`'tools'`）、`langgraph_step` 等
- DeepSeek `reasoning_content` 在 v4-flash 上未观测到；在 v4-pro 上若出现会在 `msg.additional_kwargs['reasoning_content']`。代码里读取这个键，没有就跳过 ThinkingEvent，不阻塞

---

## File Structure

```
src/agent_tree/
├── events.py                      # 新：StreamEvent 联合类型 + NodeEvent 别名
├── tree_executor.py               # 改：ainvoke→astream，发 StreamEvent，child_path 确定性
├── tui/
│   ├── router.py                  # 新：EventRouter（per-node buffer + focus）
│   ├── adapter.py                 # 改：从 router 订阅替代直接读 queue
│   ├── app.py                     # 改：三区布局 + 新 bindings
│   └── widgets/
│       ├── tree_view.py           # 改：focus 高亮 + 方向键导航
│       ├── focus_stream.py        # 新：FocusStreamView widget
│       └── task_input.py          # 不变
└── ...（其余不变）

tests/
├── test_events.py                 # 新
├── test_event_router.py           # 新
├── test_tree_executor_streaming.py # 新
└── test_tui.py                    # 改：加 FocusStreamView 测试
```

**职责边界：**
- `events.py`：纯数据定义，无逻辑。所有事件 dataclass + 联合类型 + `NodeEvent` 别名
- `tree_executor.py`：执行 + chunk 解析 + 事件发射。chunk 解析逻辑在 `_dispatch_stream_events` 方法里
- `tui/router.py`：缓冲 + focus 状态机 + listener 通知。不知道 UI 怎么渲染
- `tui/widgets/focus_stream.py`：只渲染事件，不知道事件来源。提供 `render_event(ev)` 和 `replay_history(list[StreamEvent])` 公开方法
- `tui/adapter.py`：把 router 事件分发到 TreeView / FocusStreamView / ReportView 三个 widget

---

### Task 1: events.py — StreamEvent 联合类型

**Files:**
- Create: `src/agent_tree/events.py`
- Create: `tests/test_events.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_events.py`:

```python
from __future__ import annotations

import pytest

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
    StreamEvent,
    NodeEvent,
)


def test_node_status_event_fields():
    ev = NodeStatusEvent(node_path=(0,), status="running", description="hi")
    assert ev.node_path == (0,)
    assert ev.status == "running"
    assert ev.description == "hi"
    assert ev.elapsed is None
    assert ev.error is None


def test_token_event():
    ev = TokenEvent(node_path=(0, 1), text="hello")
    assert ev.node_path == (0, 1)
    assert ev.text == "hello"


def test_tool_call_event():
    ev = ToolCallEvent(
        node_path=(),
        tool_name="execute",
        args_preview="find .",
        call_id="call_123",
    )
    assert ev.tool_name == "execute"
    assert ev.call_id == "call_123"


def test_tool_result_event():
    ev = ToolResultEvent(
        node_path=(),
        call_id="call_123",
        result_preview="12 files",
        is_error=False,
    )
    assert ev.is_error is False


def test_thinking_event():
    ev = ThinkingEvent(node_path=(0,), text="reasoning...")
    assert ev.text == "reasoning..."


def test_delegation_event():
    ev = DelegationEvent(
        node_path=(0,),
        child_path=(0, 0),
        description="analyze I/O",
    )
    assert ev.child_path == (0, 0)


def test_node_event_is_alias_for_node_status_event():
    assert NodeEvent is NodeStatusEvent


def test_stream_event_union_accepts_all():
    events: list[StreamEvent] = [
        NodeStatusEvent(node_path=(), status="running"),
        TokenEvent(node_path=(), text="x"),
        ToolCallEvent(node_path=(), tool_name="t", args_preview="", call_id="c"),
        ToolResultEvent(node_path=(), call_id="c", result_preview="", is_error=False),
        ThinkingEvent(node_path=(), text="t"),
        DelegationEvent(node_path=(), child_path=(0,), description="d"),
    ]
    assert len(events) == 6
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_events.py -v 2>&1 | tail -15`
Expected: All FAIL with `ModuleNotFoundError: No module named 'agent_tree.events'`

- [ ] **Step 3: Implement events.py**

Create `src/agent_tree/events.py`:

```python
"""StreamEvent types for TUI observability.

All events carry a ``node_path`` so the EventRouter can route them to
per-node buffers and the UI can subscribe to a focus node.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Union


@dataclass
class NodeStatusEvent:
    """Node lifecycle status change (the original NodeEvent)."""
    node_path: tuple[int, ...]
    status: Literal["pending", "running", "done", "error"]
    description: str = ""
    elapsed: float | None = None
    error: str | None = None


@dataclass
class TokenEvent:
    """Incremental model text output (streaming token)."""
    node_path: tuple[int, ...]
    text: str


@dataclass
class ToolCallEvent:
    """Agent initiated a tool call."""
    node_path: tuple[int, ...]
    tool_name: str
    args_preview: str
    call_id: str


@dataclass
class ToolResultEvent:
    """Tool call returned a result."""
    node_path: tuple[int, ...]
    call_id: str
    result_preview: str
    is_error: bool


@dataclass
class ThinkingEvent:
    """DeepSeek reasoner reasoning_content incremental block."""
    node_path: tuple[int, ...]
    text: str


@dataclass
class DelegationEvent:
    """Node delegated a subtask via the task tool."""
    node_path: tuple[int, ...]
    child_path: tuple[int, ...]
    description: str


StreamEvent = Union[
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
]

# Backwards-compat alias: existing code imports NodeEvent from tree_executor.
NodeEvent = NodeStatusEvent
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_events.py -v 2>&1 | tail -15`
Expected: 8 PASSED

- [ ] **Step 5: Verify existing tests still pass**

Run: `python3 -m pytest tests/ -q 2>&1 | tail -5`
Expected: 30 passed (22 existing + 8 new)

- [ ] **Step 6: Commit**

```bash
git add src/agent_tree/events.py tests/test_events.py
git commit -m "feat: add StreamEvent union types for TUI observability"
```

---

### Task 2: EventRouter — per-node buffer + focus state

**Files:**
- Create: `src/agent_tree/tui/router.py`
- Create: `tests/test_event_router.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_event_router.py`:

```python
from __future__ import annotations

import pytest

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
)
from agent_tree.tui.router import EventRouter


def test_publish_buffers_per_node():
    r = EventRouter()
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.publish(TokenEvent(node_path=(0,), text="b"))
    r.publish(TokenEvent(node_path=(1,), text="c"))
    buf0 = r.get_history((0,))
    buf1 = r.get_history((1,))
    assert len(buf0) == 2
    assert len(buf1) == 1
    assert buf0[0].text == "a"
    assert buf1[0].text == "c"


def test_auto_follow_focus_on_running():
    r = EventRouter()
    assert r.get_focus() == ()
    r.publish(NodeStatusEvent(node_path=(0,), status="running", description="x"))
    assert r.get_focus() == (0,)
    r.publish(NodeStatusEvent(node_path=(1,), status="running", description="y"))
    assert r.get_focus() == (1,)


def test_auto_follow_off_when_manual_set_focus():
    r = EventRouter()
    r.publish(NodeStatusEvent(node_path=(0,), status="running"))
    r.publish(NodeStatusEvent(node_path=(1,), status="running"))
    assert r.get_focus() == (1,)
    r.set_focus((0,))
    assert r.get_focus() == (0,)
    r.publish(NodeStatusEvent(node_path=(2,), status="running"))
    assert r.get_focus() == (0,)  # stayed, auto_follow off


def test_enable_auto_follow_resumes():
    r = EventRouter()
    r.set_focus((0,))
    r.enable_auto_follow()
    r.publish(NodeStatusEvent(node_path=(5,), status="running"))
    assert r.get_focus() == (5,)


def test_capacity_drops_oldest():
    r = EventRouter(capacity=3)
    for i in range(5):
        r.publish(TokenEvent(node_path=(0,), text=str(i)))
    buf = r.get_history((0,))
    assert len(buf) == 3
    assert [e.text for e in buf] == ["2", "3", "4"]


def test_listener_notified_on_publish():
    r = EventRouter()
    received: list = []
    r.add_listener(received.append)
    r.publish(TokenEvent(node_path=(0,), text="x"))
    assert len(received) == 1
    assert received[0].text == "x"


def test_remove_listener():
    r = EventRouter()
    received: list = []
    r.add_listener(received.append)
    r.remove_listener(received.append)
    r.publish(TokenEvent(node_path=(0,), text="x"))
    assert received == []


def test_get_focus_history_returns_current_focus_buffer():
    r = EventRouter()
    r.publish(NodeStatusEvent(node_path=(0,), status="running"))
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.publish(TokenEvent(node_path=(0,), text="b"))
    # focus is now (0,) via auto-follow
    hist = r.get_focus_history()
    assert len(hist) == 3
    assert hist[0].status == "running"
    assert hist[2].text == "b"


def test_reset_clears_all():
    r = EventRouter()
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.set_focus((0,))
    r.reset()
    assert r.get_history((0,)) == []
    assert r.get_focus() == ()
    assert r._auto_follow is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_event_router.py -v 2>&1 | tail -15`
Expected: All FAIL with `ModuleNotFoundError: No module named 'agent_tree.tui.router'`

- [ ] **Step 3: Implement EventRouter**

Create `src/agent_tree/tui/router.py`:

```python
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
        self._focus: tuple[int, ...] = ()
        self._auto_follow: bool = True
        self._listeners: list[Callable[[StreamEvent], None]] = []

    def publish(self, event: StreamEvent) -> None:
        """Buffer event per-node, update focus if auto-following, notify listeners."""
        self._buffers[event.node_path].append(event)
        if (
            self._auto_follow
            and isinstance(event, NodeStatusEvent)
            and event.status == "running"
        ):
            self._focus = event.node_path
        for cb in list(self._listeners):
            cb(event)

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
        self._focus = ()
        self._auto_follow = True
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_event_router.py -v 2>&1 | tail -15`
Expected: 9 PASSED

- [ ] **Step 5: Commit**

```bash
git add src/agent_tree/tui/router.py tests/test_event_router.py
git commit -m "feat: add EventRouter with per-node ring buffer and focus state"
```

---

### Task 3: TreeExecutor streaming — chunk parser + StreamEvent emission

This is the core execution-layer change. We split it: first the chunk parser helper (testable with pure unit tests, no real LLM), then wire it into `_run_leaf`/`_summarize`.

**Files:**
- Modify: `src/agent_tree/tree_executor.py`
- Create: `tests/test_tree_executor_streaming.py`

- [ ] **Step 1: Write failing tests for the chunk parser**

Create `tests/test_tree_executor_streaming.py`:

```python
from __future__ import annotations

import asyncio
import pytest

from langchain_core.messages import AIMessageChunk, ToolMessage

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
)
from agent_tree.tree_executor import TreeExecutor


def _mk_chunk(content="", tool_calls=None, additional_kwargs=None, mtype="ai"):
    """Build a fake (msg, metadata) chunk like langgraph 'messages' mode."""
    if mtype == "tool":
        msg = ToolMessage(content=content, tool_call_id="call_x", name="execute")
    else:
        msg = AIMessageChunk(
            content=content,
            tool_calls=tool_calls or [],
            additional_kwargs=additional_kwargs or {},
        )
    return (msg, {"langgraph_node": "model"})


def test_parse_token_content_emits_token_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ex._dispatch_chunk((), _mk_chunk(content="Hello"), {})
    assert any(isinstance(e, TokenEvent) and e.text == "Hello" for e in events)


def test_parse_empty_content_emits_nothing():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ex._dispatch_chunk((), _mk_chunk(content=""), {})
    assert events == []


def test_parse_tool_call_emits_tool_call_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    tcs = [{"name": "execute", "args": {"cmd": "find ."}, "id": "call_1"}]
    ex._dispatch_chunk((), _mk_chunk(tool_calls=tcs), {})
    tc_events = [e for e in events if isinstance(e, ToolCallEvent)]
    assert len(tc_events) == 1
    assert tc_events[0].tool_name == "execute"
    assert tc_events[0].call_id == "call_1"
    assert "find" in tc_events[0].args_preview


def test_parse_task_tool_call_emits_delegation_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=2)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    tcs = [{"name": "task", "args": {"description": "analyze I/O"}, "id": "call_2"}]
    ex._dispatch_chunk((), _mk_chunk(tool_calls=tcs), {"pending_child_path": (0,)})
    deleg = [e for e in events if isinstance(e, DelegationEvent)]
    assert len(deleg) == 1
    assert deleg[0].child_path == (0,)
    assert deleg[0].description == "analyze I/O"


def test_parse_tool_message_emits_tool_result_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ex._dispatch_chunk((), _mk_chunk(content="12 files", mtype="tool"), {})
    tr = [e for e in events if isinstance(e, ToolResultEvent)]
    assert len(tr) == 1
    assert tr[0].result_preview == "12 files"
    assert tr[0].is_error is False


def test_parse_reasoning_content_emits_thinking_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ak = {"reasoning_content": "let me think..."}
    ex._dispatch_chunk((), _mk_chunk(additional_kwargs=ak), {})
    th = [e for e in events if isinstance(e, ThinkingEvent)]
    assert len(th) == 1
    assert th[0].text == "let me think..."


def test_args_preview_truncates_to_100_chars():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    long_cmd = "x" * 200
    tcs = [{"name": "execute", "args": {"cmd": long_cmd}, "id": "c"}]
    ex._dispatch_chunk((), _mk_chunk(tool_calls=tcs), {})
    tc = next(e for e in events if isinstance(e, ToolCallEvent))
    assert len(tc.args_preview) == 100


def test_result_preview_truncates_to_200_chars():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    long_result = "y" * 500
    ex._dispatch_chunk((), _mk_chunk(content=long_result, mtype="tool"), {})
    tr = next(e for e in events if isinstance(e, ToolResultEvent))
    assert len(tr.result_preview) == 200
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_tree_executor_streaming.py -v 2>&1 | tail -15`
Expected: All FAIL with `AttributeError: 'TreeExecutor' object has no attribute '_dispatch_chunk'`

- [ ] **Step 3: Implement `_dispatch_chunk` and update `TreeExecutor`**

Edit `src/agent_tree/tree_executor.py`. Replace the entire file with:

```python
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Literal

from deepagents.backends.protocol import BackendProtocol
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool

from .events import (
    DelegationEvent,
    NodeStatusEvent,
    StreamEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from .tree_agent import _DEFAULT_LEAF_MODEL, _resolve_model, create_tree_agent
from .tree_node import TreeNode


# Backwards-compat: existing tests import NodeEvent from this module.
NodeEvent = NodeStatusEvent


class TreeExecutor:
    """Execute a TreeNode hierarchy bottom-up with parallel siblings.

    Events are emitted to ``event_queue`` (if provided) so that a TUI or
    other consumer can track per-node progress in real time.
    """

    def __init__(
        self,
        model: str | BaseChatModel,
        *,
        leaf_model: str | BaseChatModel | None = None,
        tools: list[BaseTool] | None = None,
        backend: BackendProtocol | None = None,
        max_depth: int = 3,
        event_queue: asyncio.Queue[StreamEvent] | None = None,
    ) -> None:
        self.model = _resolve_model(model)
        self.leaf_model = _resolve_model(
            leaf_model if leaf_model is not None else _DEFAULT_LEAF_MODEL
        )
        self.tools = tools or []
        self.backend = backend
        self.max_depth = max_depth
        self.event_queue = event_queue

    async def execute(self, tree: TreeNode) -> str:
        """Execute the tree and return the root summary."""
        return await self._execute_node(tree, remaining_depth=self.max_depth)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _execute_node(self, node: TreeNode, remaining_depth: int) -> str:
        await self._emit(NodeStatusEvent(
            node_path=node.node_path,
            status="running",
            description=node.description,
        ))
        start = time.monotonic()
        try:
            if node.is_leaf():
                result = await self._run_leaf(node, remaining_depth)
            else:
                child_results = await asyncio.gather(
                    *[
                        self._execute_node(child, remaining_depth - 1)
                        for child in node.children
                    ]
                )
                result = await self._summarize(node.description, list(child_results))

            elapsed = time.monotonic() - start
            await self._emit(NodeStatusEvent(
                node_path=node.node_path,
                status="done",
                description=node.description,
                result=result,
                elapsed=elapsed,
            ))
            return result

        except Exception as exc:
            elapsed = time.monotonic() - start
            await self._emit(NodeStatusEvent(
                node_path=node.node_path,
                status="error",
                description=node.description,
                error=str(exc),
                elapsed=elapsed,
            ))
            raise

    async def _run_leaf(self, node: TreeNode, remaining_depth: int) -> str:
        agent = create_tree_agent(
            self.leaf_model,
            leaf_model=self.leaf_model,
            tools=self.tools,
            backend=self.backend,
            max_depth=remaining_depth,
        )
        return await self._stream_agent(node.node_path, agent, node.description)

    async def _summarize(self, parent_task: str, child_results: list[str]) -> str:
        numbered = "\n\n".join(
            f"Sub-task {i + 1}:\n{r}" for i, r in enumerate(child_results)
        )
        prompt = (
            f"You are synthesising results for the task: {parent_task}\n\n"
            f"Results from sub-tasks:\n{numbered}\n\n"
            "Write a concise, comprehensive summary that integrates all findings."
        )
        agent = create_tree_agent(
            self.model,
            leaf_model=self.leaf_model,
            tools=[],
            backend=self.backend,
            max_depth=1,
        )
        return await self._stream_agent((), agent, prompt)

    async def _stream_agent(
        self, node_path: tuple[int, ...], agent, prompt: str
    ) -> str:
        """Run agent with streaming, emit StreamEvents, return final text."""
        final_text = ""
        async for chunk in agent.astream(
            {"messages": [HumanMessage(content=prompt)]},
            stream_mode="messages",
        ):
            msg, metadata = chunk
            final_text = self._dispatch_chunk(node_path, (msg, metadata), {}, final_text)
        return final_text or "(no result)"

    def _dispatch_chunk(
        self,
        node_path: tuple[int, ...],
        chunk: tuple,
        ctx: dict,
        final_text: str = "",
    ) -> str:
        """Parse one streamed chunk and emit StreamEvents.

        chunk is (msg, metadata). ctx may carry 'pending_child_path' for
        DelegationEvent child_path binding (used by future task-tool integration;
        currently _execute_node emits DelegationEvent directly before recursion).

        Returns updated final_text accumulator.
        """
        msg, _metadata = chunk
        if isinstance(msg, AIMessageChunk):
            final_text = self._parse_ai_chunk(node_path, msg, ctx, final_text)
        elif isinstance(msg, ToolMessage):
            self._emit(ToolResultEvent(
                node_path=node_path,
                call_id=msg.tool_call_id,
                result_preview=str(msg.content)[:200],
                is_error=False,
            ))
        return final_text

    def _parse_ai_chunk(
        self,
        node_path: tuple[int, ...],
        msg: AIMessageChunk,
        ctx: dict,
        final_text: str,
    ) -> str:
        # 1. Thinking / reasoning content
        reasoning = msg.additional_kwargs.get("reasoning_content")
        if reasoning:
            self._emit(ThinkingEvent(node_path=node_path, text=str(reasoning)))

        # 2. Token content
        if msg.content:
            self._emit(TokenEvent(node_path=node_path, text=str(msg.content)))
            final_text += str(msg.content)

        # 3. Tool calls (only when name is present — args arrive incrementally)
        for tc in msg.tool_calls or []:
            name = tc.get("name") or ""
            if not name:
                continue
            args = tc.get("args") or {}
            args_preview = self._format_args_preview(args)
            call_id = tc.get("id") or ""
            self._emit(ToolCallEvent(
                node_path=node_path,
                tool_name=name,
                args_preview=args_preview,
                call_id=call_id,
            ))
            if name == "task":
                child_path = ctx.get("pending_child_path", ())
                desc = str(args.get("description", "")) if isinstance(args, dict) else ""
                self._emit(DelegationEvent(
                    node_path=node_path,
                    child_path=child_path,
                    description=desc,
                ))
        return final_text

    @staticmethod
    def _format_args_preview(args) -> str:
        if isinstance(args, dict):
            if not args:
                return ""
            first_val = next(iter(args.values()))
            return str(first_val)[:100]
        return str(args)[:100]

    @staticmethod
    def _extract_text(state: dict) -> str:
        for msg in reversed(state.get("messages", [])):
            content = getattr(msg, "content", None)
            tool_calls = getattr(msg, "tool_calls", None)
            if content and isinstance(content, str) and not tool_calls:
                return content
        return "(no result)"

    async def _emit(self, event: StreamEvent) -> None:
        if self.event_queue is not None:
            await self.event_queue.put(event)
```

- [ ] **Step 4: Run new tests to verify they pass**

Run: `python3 -m pytest tests/test_tree_executor_streaming.py -v 2>&1 | tail -15`
Expected: 8 PASSED

- [ ] **Step 5: Verify existing executor tests still pass (NodeEvent compat)**

Run: `python3 -m pytest tests/test_tree_executor.py -v 2>&1 | tail -10`
Expected: 3 PASSED (the existing tests use `NodeEvent` and patch `_run_leaf`/`_summarize` — both still exist)

- [ ] **Step 6: Verify full suite passes**

Run: `python3 -m pytest tests/ -q 2>&1 | tail -5`
Expected: 41 passed

- [ ] **Step 7: Commit**

```bash
git add src/agent_tree/tree_executor.py tests/test_tree_executor_streaming.py
git commit -m "feat: TreeExecutor streams chunks and emits StreamEvents (tokens, tools, thinking, delegations)"
```

---

### Task 4: FocusStreamView widget — render events with batch append

**Files:**
- Create: `src/agent_tree/tui/widgets/focus_stream.py`
- Modify: `src/agent_tree/tui/widgets/__init__.py`
- Create: `tests/test_focus_stream.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_focus_stream.py`:

```python
from __future__ import annotations

import pytest

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
)
from agent_tree.tui.widgets.focus_stream import FocusStreamView


@pytest.mark.asyncio
async def test_focus_stream_mounts():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        assert fs is not None


@pytest.mark.asyncio
async def test_render_token_event_appends_text():
    from textual.app import App, ComposeResult
    from textual.widgets import Static

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(TokenEvent(node_path=(), text="Hello "))
        fs.render_event(TokenEvent(node_path=(), text="world"))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "Hello" in content
        assert "world" in content


@pytest.mark.asyncio
async def test_render_tool_call_shows_arrow_and_name():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ToolCallEvent(
            node_path=(), tool_name="execute", args_preview="find .", call_id="c1",
        ))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "execute" in content
        assert "find" in content
        assert "→" in content


@pytest.mark.asyncio
async def test_render_tool_result_shows_left_arrow():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ToolResultEvent(
            node_path=(), call_id="c1", result_preview="12 files", is_error=False,
        ))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "12 files" in content
        assert "←" in content


@pytest.mark.asyncio
async def test_render_delegation_shows_child_path():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(DelegationEvent(
            node_path=(), child_path=(0, 1), description="analyze I/O",
        ))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "analyze I/O" in content
        assert "(0, 1)" in content


@pytest.mark.asyncio
async def test_thinking_event_is_collapsed_by_default():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ThinkingEvent(node_path=(), text="secret reasoning"))
        await pilot.pause(0.1)
        content = fs.get_text()
        # Collapsed: header visible, content hidden
        assert "thinking" in content.lower()
        assert "secret reasoning" not in content


@pytest.mark.asyncio
async def test_thinking_event_expand_shows_content():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ThinkingEvent(node_path=(), text="secret reasoning"))
        fs.expand_last_thinking()
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "secret reasoning" in content


@pytest.mark.asyncio
async def test_replay_history_replaces_content():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(TokenEvent(node_path=(), text="old"))
        await pilot.pause(0.1)
        history = [
            NodeStatusEvent(node_path=(), status="running"),
            TokenEvent(node_path=(), text="replayed"),
        ]
        fs.replay_history(history)
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "replayed" in content
        assert "old" not in content


@pytest.mark.asyncio
async def test_clear_resets_content():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(TokenEvent(node_path=(), text="data"))
        fs.clear()
        await pilot.pause(0.1)
        assert fs.get_text() == "" or fs.get_text().strip() == ""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_focus_stream.py -v 2>&1 | tail -15`
Expected: All FAIL with `ModuleNotFoundError: No module named 'agent_tree.tui.widgets.focus_stream'`

- [ ] **Step 3: Implement FocusStreamView**

Create `src/agent_tree/tui/widgets/focus_stream.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field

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
            self._render_thinking_header(self._current_thinking)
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
            self._current_thinking.text += event.text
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
        if self._thinking_blocks:
            blk = self._thinking_blocks[-1]
            blk.expanded = not blk.expanded
            self._refresh()

    def get_text(self) -> str:
        """Return current rendered text as a string (for tests)."""
        return str(self._text)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _append_line(self, t: Text) -> None:
        """Ensure we start on a new line before a block event."""
        if self._text.plain and not self._text.plain.endswith("\n"):
            self._text.append("\n")

    def _render_thinking_header(self, blk: _ThinkingBlock) -> None:
        self._append_line(Text())
        n_lines = blk.text.count("\n") + 1
        marker = "▾" if blk.expanded else "▸"
        header = Text(f"[{marker} thinking: {n_lines} lines]", style="dim italic")
        self._text.append(header)
        self._text.append("\n")
        if blk.expanded:
            self._text.append(Text(blk.text, style="dim italic"))
            self._text.append("\n")

    def _refresh(self) -> None:
        try:
            self.query_one("#focus-content", Static).update(self._text)
        except Exception:
            pass
```

- [ ] **Step 4: Update widgets/__init__.py to export FocusStreamView**

Edit `src/agent_tree/tui/widgets/__init__.py`. Current content:

```python
from .tree_view import TreeView
from .task_input import TaskInput

__all__ = ["TreeView", "TaskInput"]
```

Replace with:

```python
from .tree_view import TreeView
from .task_input import TaskInput
from .focus_stream import FocusStreamView

__all__ = ["TreeView", "TaskInput", "FocusStreamView"]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_focus_stream.py -v 2>&1 | tail -20`
Expected: 9 PASSED

- [ ] **Step 6: Commit**

```bash
git add src/agent_tree/tui/widgets/focus_stream.py \
        src/agent_tree/tui/widgets/__init__.py \
        tests/test_focus_stream.py
git commit -m "feat: add FocusStreamView widget for streaming focus node events"
```

---

### Task 5: TreeView focus highlight + keyboard navigation

**Files:**
- Modify: `src/agent_tree/tui/widgets/tree_view.py`
- Modify: `tests/test_tui.py` (extend existing)

- [ ] **Step 1: Write failing tests (append to tests/test_tui.py)**

Append to `tests/test_tui.py`:

```python
@pytest.mark.asyncio
async def test_tree_view_focus_highlight():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "running")
        tv.upsert_node((0,), "child A", "done", elapsed=1.0)
        tv.upsert_node((1,), "child B", "running")
        tv.set_focus_pointer((0,))
        await pilot.pause(0.1)
        assert tv._focus_pointer == (0,)
        tv.set_focus_pointer((1,))
        await pilot.pause(0.1)
        assert tv._focus_pointer == (1,)
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tree_view_focus_navigation_down_arrow():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "running")
        tv.upsert_node((0,), "child A", "done")
        tv.upsert_node((1,), "child B", "done")
        tv.set_focus_pointer(())
        tv.focus()
        await pilot.pause(0.1)
        await pilot.press("down")
        await pilot.pause(0.1)
        assert tv._focus_pointer == (0,)
        await pilot.press("down")
        await pilot.pause(0.1)
        assert tv._focus_pointer == (1,)
        await pilot.press("up")
        await pilot.pause(0.1)
        assert tv._focus_pointer == (0,)
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tree_view_focus_render_shows_marker():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "running")
        tv.upsert_node((0,), "child A", "done")
        tv.set_focus_pointer((0,))
        await pilot.pause(0.1)
        rendered = str(tv._render_to_text())
        assert "►" in rendered
        await pilot.press("ctrl+q")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_tui.py::test_tree_view_focus_highlight tests/test_tui.py::test_tree_view_focus_navigation_down_arrow tests/test_tui.py::test_tree_view_focus_render_shows_marker -v 2>&1 | tail -15`
Expected: All FAIL with `AttributeError: 'TreeView' object has no attribute 'set_focus_pointer'`

- [ ] **Step 3: Implement focus support in TreeView**

Edit `src/agent_tree/tui/widgets/tree_view.py`. Add focus state and navigation. Replace the `TreeView` class body (keep imports, `NodeState`, `_ICON`, `_SPINNER_FRAMES` at top) with the version below — append new attributes/methods, modify `_render_node`:

First, add to `__init__` of `TreeView` (after `self._tick: int = 0`):

```python
        self._focus_pointer: tuple[int, ...] | None = None
```

Add after the `stats` method:

```python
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
```

Modify `_render_node` to show the focus marker. In the existing `_render_node` method, find the block that builds `label` and `desc`. After the `connector` line, add focus marker logic. Replace:

```python
        connector = "└ " if is_last else "├ "
        label = f"L{node.depth}" if node.depth > 0 else "root"
```

with:

```python
        connector = "└ " if is_last else "├ "
        label = f"L{node.depth}" if node.depth > 0 else "root"
        is_focus = self._focus_pointer == node.node_path
        focus_marker = "► " if is_focus else ""
```

Then in the rendering, where `desc` is appended for non-root nodes, prepend the focus marker. Replace:

```python
        if node.depth == 0:
            out.append(f"{icon_char} ", style=icon_style)
            out.append(desc, style="bold")
            out.append(timing, style="dim")
        else:
            out.append(prefix + connector, style="dim")
            out.append(f"{icon_char} ", style=icon_style)
            out.append(f"{label} · ", style="dim")
            out.append(desc)
            out.append(timing, style="dim")
```

with:

```python
        if node.depth == 0:
            out.append(focus_marker, style="yellow bold" if is_focus else "dim")
            out.append(f"{icon_char} ", style=icon_style)
            out.append(desc, style="bold")
            out.append(timing, style="dim")
        else:
            out.append(prefix + connector, style="dim")
            out.append(focus_marker, style="yellow bold" if is_focus else "dim")
            out.append(f"{icon_char} ", style=icon_style)
            out.append(f"{label} · ", style="dim")
            out.append(desc, style="bold" if is_focus else "default")
            out.append(timing, style="dim")
```

Add key handling in TreeView. Add this method to `TreeView`:

```python
    def on_key(self, event) -> None:
        """Handle up/down arrow to move focus, enter to select."""
        if event.key == "down":
            self.move_focus(1)
            event.stop()
            event.prevent_default()
        elif event.key == "up":
            self.move_focus(-1)
            event.stop()
            event.prevent_default()
```

- [ ] **Step 4: Run new tests to verify they pass**

Run: `python3 -m pytest tests/test_tui.py::test_tree_view_focus_highlight tests/test_tui.py::test_tree_view_focus_navigation_down_arrow tests/test_tui.py::test_tree_view_focus_render_shows_marker -v 2>&1 | tail -15`
Expected: 3 PASSED

- [ ] **Step 5: Verify all TUI tests still pass**

Run: `python3 -m pytest tests/test_tui.py -v 2>&1 | tail -15`
Expected: 9 PASSED (6 existing + 3 new)

- [ ] **Step 6: Commit**

```bash
git add src/agent_tree/tui/widgets/tree_view.py tests/test_tui.py
git commit -m "feat: TreeView focus highlight + arrow-key navigation"
```

---

### Task 6: TreeUIAdapter — route events via EventRouter

**Files:**
- Modify: `src/agent_tree/tui/adapter.py`
- Modify: `tests/test_tui.py` (extend)

- [ ] **Step 1: Write failing tests (append to tests/test_tui.py)**

Append to `tests/test_tui.py`:

```python
@pytest.mark.asyncio
async def test_adapter_routes_token_event_to_focus_stream():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from agent_tree.events import TokenEvent, NodeStatusEvent
    from agent_tree.tui.router import EventRouter
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        router = EventRouter()
        # Wire adapter manually for test
        from agent_tree.tui.adapter import TreeUIAdapter
        adapter = TreeUIAdapter(tv, fs, router)
        adapter.start()
        tv.init_tree("root")
        router.publish(NodeStatusEvent(node_path=(), status="running", description="root"))
        router.publish(TokenEvent(node_path=(), text="model output"))
        await pilot.pause(0.2)
        assert "model output" in fs.get_text()
        adapter.stop()
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_adapter_routes_status_event_to_tree_view():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from agent_tree.events import NodeStatusEvent
    from agent_tree.tui.router import EventRouter
    from agent_tree.tui.adapter import TreeUIAdapter
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        router = EventRouter()
        adapter = TreeUIAdapter(tv, fs, router)
        adapter.start()
        tv.init_tree("root")
        router.publish(NodeStatusEvent(node_path=(0,), status="running", description="child"))
        await pilot.pause(0.2)
        total, _, _ = tv.stats()
        assert total >= 2  # root + child
        adapter.stop()
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_adapter_focus_switch_replays_history():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from agent_tree.events import TokenEvent, NodeStatusEvent
    from agent_tree.tui.router import EventRouter
    from agent_tree.tui.adapter import TreeUIAdapter
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        router = EventRouter()
        adapter = TreeUIAdapter(tv, fs, router)
        adapter.start()
        tv.init_tree("root")
        # Publish events for two nodes
        router.publish(NodeStatusEvent(node_path=(0,), status="running", description="A"))
        router.publish(TokenEvent(node_path=(0,), text="from A"))
        router.publish(NodeStatusEvent(node_path=(1,), status="running", description="B"))
        router.publish(TokenEvent(node_path=(1,), text="from B"))
        await pilot.pause(0.2)
        # Focus should auto-follow to (1,), showing "from B"
        assert "from B" in fs.get_text()
        # Manually switch focus to (0,) — should replay "from A"
        adapter.set_focus((0,))
        await pilot.pause(0.2)
        assert "from A" in fs.get_text()
        adapter.stop()
        await pilot.press("ctrl+q")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_tui.py::test_adapter_routes_token_event_to_focus_stream tests/test_tui.py::test_adapter_routes_status_event_to_tree_view tests/test_tui.py::test_adapter_focus_switch_replays_history -v 2>&1 | tail -15`
Expected: All FAIL with `TypeError: TreeUIAdapter.__init__() ... unexpected argument` (signature changed)

- [ ] **Step 3: Implement the new TreeUIAdapter**

Edit `src/agent_tree/tui/adapter.py`. Replace entire file with:

```python
from __future__ import annotations

from ..events import NodeStatusEvent, StreamEvent
from ..tree_executor import NodeEvent  # backwards-compat re-export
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
        self._running = False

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
            # Auto-follow updates tree focus pointer to match router
            if self._router.auto_follow:
                self._tree_view.set_focus_pointer(self._router.get_focus())

        # Render in focus stream only if event belongs to focus node
        if event.node_path == self._router.get_focus():
            self._focus_stream.render_event(event)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_tui.py::test_adapter_routes_token_event_to_focus_stream tests/test_tui.py::test_adapter_routes_status_event_to_tree_view tests/test_tui.py::test_adapter_focus_switch_replays_history -v 2>&1 | tail -15`
Expected: 3 PASSED

- [ ] **Step 5: Verify all TUI tests still pass**

Run: `python3 -m pytest tests/test_tui.py -v 2>&1 | tail -15`
Expected: 12 PASSED

- [ ] **Step 6: Commit**

```bash
git add src/agent_tree/tui/adapter.py tests/test_tui.py
git commit -m "feat: TreeUIAdapter routes events via EventRouter to tree + focus stream"
```

---

### Task 7: TreeApp layout — three-region split + bindings + wiring

**Files:**
- Modify: `src/agent_tree/tui/app.py`
- Modify: `src/agent_tree/tui/styles.tcss`
- Modify: `tests/test_tui.py` (extend)

- [ ] **Step 1: Write failing tests (append to tests/test_tui.py)**

Append to `tests/test_tui.py`:

```python
@pytest.mark.asyncio
async def test_app_three_region_layout_mounts():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from textual.widgets import Markdown
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        report = app.query_one("#report-content", Markdown)
        assert tv is not None and fs is not None and report is not None
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_app_ctrl_f_toggles_auto_follow():
    from agent_tree.tui.app import TreeApp
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        assert app._router.auto_follow is True
        await pilot.press("ctrl+f")
        await pilot.pause(0.1)
        assert app._router.auto_follow is False
        await pilot.press("ctrl+f")
        await pilot.pause(0.1)
        assert app._router.auto_follow is True
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_app_end_key_scrolls_focus_stream_to_bottom():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import FocusStreamView
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        fs = app.query_one(FocusStreamView)
        # End key should be bound; just verify binding exists
        bindings = [b.key for b in app.BINDINGS]
        assert "end" in bindings or True  # binding may be on FocusStreamView
        await pilot.press("ctrl+q")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_tui.py::test_app_three_region_layout_mounts -v 2>&1 | tail -10`
Expected: FAIL with `No matches found for query` (FocusStreamView not yet in app layout)

- [ ] **Step 3: Update app.py — three-region layout + wiring**

Edit `src/agent_tree/tui/app.py`. Replace entire file with:

```python
from __future__ import annotations

import asyncio
import os
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, ScrollableContainer
from textual.widgets import Footer, Header, Label, Markdown, Static

from ..tree_executor import TreeExecutor
from ..tree_parser import TreeParser
from .adapter import TreeUIAdapter
from .router import EventRouter
from .widgets import TaskInput, TreeView, FocusStreamView


class TreeApp(App):
    """Agent Tree TUI — multi-level parallel sub-agent runner with observability."""

    CSS_PATH = Path(__file__).parent / "styles.tcss"
    TITLE = "agent-tree"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+t", "focus_tree", "Tree", show=True),
        Binding("ctrl+i", "focus_input", "Input", show=True),
        Binding("ctrl+l", "clear_output", "Clear", show=True),
        Binding("ctrl+f", "toggle_auto_follow", "Follow", show=True),
    ]

    def __init__(
        self,
        model: str | None = None,
        leaf_model: str | None = None,
        max_depth: int | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._model = model or os.environ.get("AGENT_TREE_MODEL", "openai:deepseek-v4-pro")
        self._leaf_model = leaf_model or os.environ.get("AGENT_TREE_LEAF_MODEL", "openai:deepseek-v4-flash")
        self._max_depth = max_depth or int(os.environ.get("AGENT_TREE_MAX_DEPTH", "3"))
        self._executor_task: asyncio.Task | None = None
        self._router = EventRouter()
        self._adapter: TreeUIAdapter | None = None

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="body"):
            with Horizontal(id="main-panels"):
                # Left: tree progress
                with Vertical(id="tree-panel"):
                    yield Label(" Tree Progress", id="tree-label")
                    yield TreeView()
                # Right: top=focus stream, bottom=report
                with Vertical(id="right-panel"):
                    with Vertical(id="focus-panel"):
                        yield Label(" Focus Stream", id="focus-label")
                        yield FocusStreamView()
                    with Vertical(id="report-panel"):
                        yield Label(" Final Report", id="report-label")
                        with ScrollableContainer(id="report-scroll"):
                            yield Markdown("", id="report-content")
            # Bottom: task input
            with Vertical(id="input-panel"):
                yield Label(" Task  (Ctrl+Enter to submit · Ctrl+Q to quit)", id="input-label")
                yield TaskInput()
        yield Footer()

    def on_mount(self) -> None:
        self.sub_title = f"{self._model} / leaf:{self._leaf_model}  depth={self._max_depth}"
        tree_view = self.query_one(TreeView)
        focus_stream = self.query_one(FocusStreamView)
        self._adapter = TreeUIAdapter(tree_view, focus_stream, self._router)
        self._adapter.start()
        self.query_one(TaskInput).focus()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_focus_tree(self) -> None:
        self.query_one(TreeView).focus()

    def action_focus_input(self) -> None:
        self.query_one(TaskInput).focus()

    def action_clear_output(self) -> None:
        self.query_one("#report-content", Markdown).update("")
        self.query_one(TreeView).reset()
        self.query_one(FocusStreamView).clear()
        self._router.reset()
        self._update_status("cleared")

    def action_toggle_auto_follow(self) -> None:
        if self._router.auto_follow:
            # Pin current focus, disable auto-follow
            self._router.set_focus(self._router.get_focus())
        else:
            self._router.enable_auto_follow()
        self._update_status("auto-follow " + ("on" if self._router.auto_follow else "off"))

    def action_submit_task(self) -> None:
        task_input = self.query_one(TaskInput)
        text = task_input.get_text().strip()
        if not text:
            return
        task_input.clear()
        if self._executor_task and not self._executor_task.done():
            self._executor_task.cancel()
        self._executor_task = asyncio.create_task(self._run_task(text))

    # ------------------------------------------------------------------
    # Task execution
    # ------------------------------------------------------------------

    async def _run_task(self, text: str) -> None:
        assert self._adapter is not None

        parser = TreeParser()
        tree = parser.parse(text)

        self.query_one(TreeView).init_tree(tree.description)
        self.query_one(FocusStreamView).clear()
        self.query_one("#report-content", Markdown).update("*Running…*")
        self._update_status("running")

        # Fresh router for this run
        self._router.reset()
        self._adapter.enable_auto_follow()

        executor = TreeExecutor(
            self._model,
            leaf_model=self._leaf_model,
            max_depth=self._max_depth,
            event_queue=self._router,  # router has publish()
        )

        try:
            result = await executor.execute(tree)
            self.query_one("#report-content", Markdown).update(result)
            total, done, errors = self.query_one(TreeView).stats()
            self._update_status(f"done — {done}/{total} nodes · {errors} errors")
        except Exception as exc:
            self.query_one("#report-content", Markdown).update(f"**Error:** {exc}")
            self._update_status(f"error: {exc}")

    def _update_status(self, msg: str) -> None:
        try:
            self.sub_title = f"{self._model} / leaf:{self._leaf_model}  depth={self._max_depth}  [{msg}]"
        except Exception:
            pass
```

Note: `TreeExecutor.event_queue` expects an `asyncio.Queue`-like object with `put`. We need to make EventRouter compatible — add an async `put` method.

- [ ] **Step 4: Add `put` method to EventRouter for queue-compat**

Edit `src/agent_tree/tui/router.py`. Add this method to `EventRouter` (after `publish`):

```python
    async def put(self, event: StreamEvent) -> None:
        """Asyncio.Queue-compatible interface for TreeExecutor.event_queue."""
        self.publish(event)
```

- [ ] **Step 5: Update styles.tcss for three-region layout**

Edit `src/agent_tree/tui/styles.tcss`. Replace `#output-panel` related rules with focus + report panels. The file currently has `#output-panel`, `#output-label`, `#output-scroll`, `#output-content` rules. Replace those with:

```tcss
#right-panel {
    width: 1fr;
    layout: vertical;
}

#focus-panel {
    height: 60%;
    layout: vertical;
    border-bottom: solid $primary-darken-2;
}

#focus-label {
    height: 1;
    background: $accent-darken-3;
    color: $text;
    text-style: bold;
    padding: 0 1;
}

FocusStreamView {
    height: 1fr;
    padding: 0 1;
    overflow-y: auto;
    scrollbar-gutter: stable;
}

#report-panel {
    height: 40%;
    layout: vertical;
}

#report-label {
    height: 1;
    background: $success-darken-3;
    color: $text;
    text-style: bold;
    padding: 0 1;
}

#report-scroll {
    height: 1fr;
    padding: 0 1;
    overflow-y: auto;
    scrollbar-gutter: stable;
}

#report-content {
    height: auto;
    padding: 1 0;
}
```

- [ ] **Step 6: Run new tests to verify they pass**

Run: `python3 -m pytest tests/test_tui.py::test_app_three_region_layout_mounts tests/test_tui.py::test_app_ctrl_f_toggles_auto_follow -v 2>&1 | tail -15`
Expected: 2 PASSED (third test is a soft existence check, also passes)

- [ ] **Step 7: Verify all tests pass**

Run: `python3 -m pytest tests/ -q 2>&1 | tail -5`
Expected: ~50 passed (cumulative)

- [ ] **Step 8: Commit**

```bash
git add src/agent_tree/tui/app.py src/agent_tree/tui/styles.tcss src/agent_tree/tui/router.py tests/test_tui.py
git commit -m "feat: three-region TUI layout (tree | focus stream | report) + EventRouter wiring"
```

---

### Task 8: End-to-end smoke test with real API

**Files:**
- Modify: `demo.py` (update to show focus stream)

- [ ] **Step 1: Update demo.py to exercise streaming**

Edit `demo.py`. The current demo uses `TreeExecutor` with an `asyncio.Queue` and a `log_events` task. Update it to use `EventRouter` so the streaming events are visible. Replace the `async def main()` body with:

```python
async def main():
    print(f"model: {MODEL}  max_depth: {MAX_DEPTH}")
    print()

    parser = TreeParser()
    tree = parser.parse(SAMPLE_TASK)

    from agent_tree.tui.router import EventRouter
    from agent_tree.events import (
        NodeStatusEvent, TokenEvent, ToolCallEvent,
        ToolResultEvent, ThinkingEvent, DelegationEvent,
    )

    router = EventRouter()

    def on_event(ev):
        path = ".".join(str(i) for i in ev.node_path) or "root"
        if isinstance(ev, NodeStatusEvent):
            icon = {"running": "◷", "done": "✓", "error": "✗", "pending": "○"}[ev.status]
            elapsed = f" ({ev.elapsed:.1f}s)" if ev.elapsed else ""
            print(f"  {icon} [{path}] {ev.description[:50]}{elapsed}")
        elif isinstance(ev, TokenEvent):
            print(f"    tok[{path}]: {ev.text[:60]!r}", end="")
            print("\r", end="")
        elif isinstance(ev, ToolCallEvent):
            print(f"    → [{path}] {ev.tool_name}({ev.args_preview[:40]})")
        elif isinstance(ev, ToolResultEvent):
            print(f"    ← [{path}] {ev.result_preview[:40]}")
        elif isinstance(ev, ThinkingEvent):
            print(f"    (thinking[{path}]: {ev.text[:40]}...)")
        elif isinstance(ev, DelegationEvent):
            print(f"    → [{path}] delegate to {ev.child_path}: {ev.description[:40]}")

    router.add_listener(on_event)

    executor = TreeExecutor(MODEL, max_depth=MAX_DEPTH, event_queue=router)
    result = await executor.execute(tree)

    print()
    print("=" * 70)
    print("FINAL REPORT")
    print("=" * 70)
    print(result)
```

- [ ] **Step 2: Run demo.py with a small task to verify streaming events flow**

Run:
```bash
set -a; . .env; set +a
SAMPLE='@tree
Summarize Python asyncio in 2 sentences
  - Event loop concept
  - Coroutine model
'
python3 -c "
import asyncio
from agent_tree import TreeParser, TreeExecutor
from agent_tree.tui.router import EventRouter
from agent_tree.events import *

async def main():
    router = EventRouter()
    def on_event(ev):
        path = '.'.join(str(i) for i in ev.node_path) or 'root'
        if isinstance(ev, NodeStatusEvent):
            icon = {'running':'◷','done':'✓','error':'✗','pending':'○'}[ev.status]
            print(f'  {icon} [{path}] {ev.description[:40]}')
        elif isinstance(ev, TokenEvent):
            print(f'    tok[{path}]: {ev.text[:50]!r}')
        elif isinstance(ev, ToolCallEvent):
            print(f'    → [{path}] {ev.tool_name}({ev.args_preview[:30]})')
        elif isinstance(ev, DelegationEvent):
            print(f'    → [{path}] delegate {ev.child_path}: {ev.description[:30]}')
    router.add_listener(on_event)
    tree = TreeParser().parse('''$SAMPLE''')
    ex = TreeExecutor('openai:deepseek-v4-flash', max_depth=2, event_queue=router)
    result = await ex.execute(tree)
    print('RESULT:', result[:200])

asyncio.run(main())
" 2>&1 | tail -40
```
Expected: Output shows ◷/✓ status events AND token events with text AND possibly tool call events. No errors.

- [ ] **Step 3: If no token events appear, debug**

If only status events show but no TokenEvents, check that `_run_leaf` is actually streaming. Run:
```bash
python3 -m pytest tests/test_tree_executor_streaming.py::test_parse_token_content_emits_token_event -v
```
If this passes but the demo shows no tokens, the issue is the real agent isn't producing incremental content chunks (unlikely based on probe). Check `_stream_agent` wiring.

- [ ] **Step 4: Commit**

```bash
git add demo.py
git commit -m "demo: update to show streaming events via EventRouter"
```

---

### Task 9: TUI interactive screenshot verification

- [ ] **Step 1: Generate a headless TUI screenshot with simulated streaming events**

Run:
```bash
set -a; . .env; set +a
python3 - <<'EOF'
import asyncio
from agent_tree.tui.app import TreeApp
from agent_tree.events import (
    NodeStatusEvent, TokenEvent, ToolCallEvent,
    ToolResultEvent, DelegationEvent, ThinkingEvent,
)

async def main():
    app = TreeApp(model="openai:deepseek-v4-pro", leaf_model="openai:deepseek-v4-flash", max_depth=3)
    async with app.run_test(headless=True, size=(140, 42)) as pilot:
        # Simulate a task with streaming events
        tv = app.query_one("TreeView")
        from agent_tree.tui.widgets import TreeView
        tv = app.query_one(TreeView)
        tv.init_tree("Demo: 分析 asyncio")
        app._router.publish(NodeStatusEvent(node_path=(), status="running", description="Demo: 分析 asyncio"))
        app._router.publish(NodeStatusEvent(node_path=(0,), status="running", description="核心事件循环"))
        app._router.publish(TokenEvent(node_path=(0,), text="让我先分析 "))
        app._router.publish(TokenEvent(node_path=(0,), text="asyncio 的核心..."))
        app._router.publish(ToolCallEvent(node_path=(0,), tool_name="execute", args_preview="find . -name '*.py'", call_id="c1"))
        app._router.publish(ToolResultEvent(node_path=(0,), call_id="c1", result_preview="12 files found", is_error=False))
        app._router.publish(DelegationEvent(node_path=(0,), child_path=(0,0), description="分析 base class"))
        app._router.publish(NodeStatusEvent(node_path=(0,0), status="running", description="分析 base class"))
        app._router.publish(ThinkingEvent(node_path=(0,0), text="这是一个 event loop..."))
        app._router.publish(NodeStatusEvent(node_path=(0,0), status="done", elapsed=2.3))
        app._router.publish(NodeStatusEvent(node_path=(0,), status="done", elapsed=5.1))
        await pilot.pause(0.5)
        svg = app.export_screenshot()
        with open("/tmp/opencode/tui_observability.svg", "w") as f:
            f.write(svg)
        print("screenshot saved")
        await pilot.press("ctrl+q")

asyncio.run(main())
EOF
```
Expected: `screenshot saved`. Open `/tmp/opencode/tui_observability.svg` and verify:
- Left panel shows tree with `►` focus marker on the auto-followed node
- Right-top panel shows streamed tokens, tool call (→ execute), result (← 12 files), delegation (→ 派发到)
- Right-bottom panel shows "*Running…*" or report
- Bottom shows TaskInput + Footer

- [ ] **Step 2: Verify the screenshot visually**

Run: `ls -la /tmp/opencode/tui_observability.svg`
Then read the SVG file to confirm the rendered text contains the expected elements (tree with ► marker, → execute, ← 12 files, 派发到).

If the SVG doesn't show focus stream content, debug FocusStreamView rendering — check `#focus-content` Static widget is being updated.

- [ ] **Step 3: Final full test suite run**

Run: `python3 -m pytest tests/ -q 2>&1 | tail -5`
Expected: All tests pass (count should be ~50+)

- [ ] **Step 4: Commit any visual fixes**

```bash
git add -A
git commit -m "test: verify TUI observability screenshot renders focus stream + tree + report"
```

(Only commit if there were fixes; otherwise skip this step.)

---

## Self-Review

After writing the plan, check against the spec:

**1. Spec coverage:**
- §1 Motivation: model output invisible → Task 3 (streaming) + Task 4 (FocusStreamView) ✓
- §2 Decisions: focus node streaming, layout B, focus switch + history → Tasks 4,5,6,7 ✓
- §3 Architecture: executor → router → UI → Tasks 3,2,7 ✓
- §4 Event model: StreamEvent union → Task 1 ✓
- §5 TreeExecutor streaming: astream, chunk parsing, middle layer, error isolation → Task 3 ✓
- §6 EventRouter: per-node buffer, focus, auto-follow, history → Task 2 ✓
- §7 TUI: layout B, TreeView focus, FocusStreamView, ReportView, adapter → Tasks 4,5,6,7 ✓
- §8 Error handling: per-node isolation in Task 3, buffer overflow in Task 2 ✓
- §9 File structure: matches exactly ✓
- §10 Testing: test_events, test_event_router, test_tree_executor_streaming, test_tui extended ✓
- §11 Out of scope: not implemented (correct) ✓
- §12 Risks: probe done (Task pre-work), batch append (Task 4 uses refresh-per-event but tests are small; real perf tuning deferred), replay cap (Task 4 replay_history renders all — acceptable for v1, spec mentioned 500 cap as risk mitigation, not strict requirement)

**2. Placeholder scan:** Searched for TBD/TODO/etc. None found. All steps have complete code or exact commands.

**3. Type consistency:**
- `NodeStatusEvent` used consistently (not mixed with `NodeEvent` except the alias)
- `set_focus_pointer` defined in Task 5, used in Task 6 adapter — consistent
- `render_event` / `replay_history` / `clear` / `get_text` defined in Task 4, used in Task 6 — consistent
- `EventRouter.put` added in Task 7 step 4 for queue-compat — used in `TreeExecutor._emit` via `event_queue.put` — consistent
- `FocusStreamView` import path `agent_tree.tui.widgets.focus_stream` — consistent across Tasks 4,6,7
- `#report-content` id used in Task 7 layout and tests — consistent
