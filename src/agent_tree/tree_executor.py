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
