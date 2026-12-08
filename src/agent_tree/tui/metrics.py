"""会话指标 —— 参考 ``RuntimeMetrics`` / ``AgentNode`` 的 token、cost、elapsed 字段。

**诚实性约定**：本项目的 ``TreeExecutor`` 目前不上报真实 token 与费用，
因此这里的 token 是按「4 字符 ≈ 1 token」的**估算**，UI 上以 ``~`` 前缀标注；
费用仅在配置了单价环境变量时才计算，否则显示 ``—``。

环境变量：
- ``AGENT_TREE_CONTEXT_LIMIT``：上下文预算（默认 128000）
- ``AGENT_TREE_PRICE_IN`` / ``AGENT_TREE_PRICE_OUT``：每 1k token 的美元单价
"""

from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass, field

from ..events import (
    NodeStatusEvent,
    StreamEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)

Path = tuple[int, ...]

_CHARS_PER_TOKEN = 4
DEFAULT_CONTEXT_LIMIT = 128_000


def estimate_tokens(text: str) -> int:
    """粗略 token 估算（4 字符 ≈ 1 token）。"""
    return len(text) // _CHARS_PER_TOKEN


@dataclass
class NodeMetrics:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    tool_calls: int = 0
    elapsed: float = 0.0
    model: str = ""

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class SessionMetrics:
    """会话级指标（顶部状态栏 / 检查器使用）。"""

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:4].upper())
    started_at: float = field(default_factory=time.monotonic)
    context_limit: int = DEFAULT_CONTEXT_LIMIT
    price_in: float | None = None
    price_out: float | None = None
    nodes: dict[Path, NodeMetrics] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "SessionMetrics":
        limit = os.environ.get("AGENT_TREE_CONTEXT_LIMIT")
        price_in = os.environ.get("AGENT_TREE_PRICE_IN")
        price_out = os.environ.get("AGENT_TREE_PRICE_OUT")
        return cls(
            context_limit=int(limit) if limit and limit.isdigit() else DEFAULT_CONTEXT_LIMIT,
            price_in=float(price_in) if price_in else None,
            price_out=float(price_out) if price_out else None,
        )

    # ------------------------------------------------------------------
    # 观测
    # ------------------------------------------------------------------

    def node(self, path: Path) -> NodeMetrics:
        metrics = self.nodes.get(path)
        if metrics is None:
            metrics = NodeMetrics()
            self.nodes[path] = metrics
        return metrics

    def observe(self, event: StreamEvent, model: str = "") -> None:
        """把一个事件折算进指标。"""
        path = event.node_path
        metrics = self.node(path)
        if model and not metrics.model:
            metrics.model = model

        if isinstance(event, TokenEvent):
            metrics.output_tokens += estimate_tokens(event.text)
        elif isinstance(event, ThinkingEvent):
            metrics.output_tokens += estimate_tokens(event.text)
        elif isinstance(event, ToolCallEvent):
            metrics.tool_calls += 1
            metrics.input_tokens += estimate_tokens(event.args_preview)
        elif isinstance(event, ToolResultEvent):
            metrics.input_tokens += estimate_tokens(event.result_preview)
        elif isinstance(event, NodeStatusEvent):
            if event.description:
                metrics.input_tokens += estimate_tokens(event.description)
            if event.elapsed:
                metrics.elapsed = event.elapsed
        self._apply_cost(metrics)

    def _apply_cost(self, metrics: NodeMetrics) -> None:
        if self.price_in is None and self.price_out is None:
            return
        cost = 0.0
        if self.price_in is not None:
            cost += metrics.input_tokens / 1000 * self.price_in
        if self.price_out is not None:
            cost += metrics.output_tokens / 1000 * self.price_out
        metrics.cost_usd = cost

    # ------------------------------------------------------------------
    # 汇总
    # ------------------------------------------------------------------

    @property
    def session_seconds(self) -> int:
        return int(time.monotonic() - self.started_at)

    @property
    def context_used(self) -> int:
        return sum(m.total_tokens for m in self.nodes.values())

    @property
    def context_ratio(self) -> float:
        if self.context_limit <= 0:
            return 0.0
        return min(1.0, self.context_used / self.context_limit)

    @property
    def cost_known(self) -> bool:
        return self.price_in is not None or self.price_out is not None

    def total_cost(self) -> float:
        return sum(m.cost_usd for m in self.nodes.values())

    def restart(self) -> None:
        """新任务开始：重置会话计时与节点指标。"""
        self.started_at = time.monotonic()
        self.nodes.clear()


def compact_number(value: int) -> str:
    """1234 → ``1.2k``（参考 compactNumber）。"""
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)


def format_clock(seconds: float) -> str:
    """秒 → ``MM:SS``（参考 time()）。"""
    total = int(seconds)
    return f"{total // 60:02d}:{total % 60:02d}"
