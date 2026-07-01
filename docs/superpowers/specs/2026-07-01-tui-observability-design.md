# Agent Tree TUI 可观测性升级设计

**日期**: 2026-07-01
**状态**: approved
**语言**: Python
**依赖**: deepagents SDK, langgraph, textual, rich
**前置**: claude-rewrite 分支当前实现（`src/agent_tree/`）

---

## 1. 动机与目标

当前 TUI 已实现左右分栏（树进度 + 最终报告），但作为 agent harness coding 工具，**可观测性严重不足**：

- **模型输出不可见**：`TreeExecutor._run_leaf` 用 `agent.ainvoke()` 拿最终 state，中间 token 全部丢弃
- **只看叶子进度图标**：非叶子节点只发 `running`/`done` 两个事件，中间层 LLM 摘要、工具调用、子任务派发过程完全黑盒
- **工具调用不可见**：agent 调 `execute`/`read_file`/`task` 时 TUI 无任何显示
- **thinking/reasoning 不可见**：DeepSeek reasoner 的 `reasoning_content` 被丢弃
- **节点详情无法查看**：树只有一行摘要，点不开

**本次目标**：把 TUI 升级为"焦点节点实时流式 + 树全局进度 + 最终报告"三区同屏，让用户能看见模型思考。事件架构须支持后续扩展到"查看任意节点流式"。

## 2. 关键决策（已与用户确认）

| # | 决策 | 选择 | 理由 |
|---|---|---|---|
| 1 | 模型流式可见范围 | **焦点节点流式**（当前阶段） | 接近 opencode 单 session 体验，避免多节点并发时屏幕拥挤 |
| 2 | 扩展性约束 | 事件架构须支持后续"查看任意节点流式" | 后续只是 UI 加节点切换，执行层和事件模型不动 |
| 3 | 布局 | **方案 B：右栏纵分割** | 树左侧完整高度；右上焦点流式（实时思考）；右下最终报告。迁移成本低，全局进度始终可见 |
| 4 | 流式区内容 | 模型文本流 + 工具调用 trace + thinking（可折叠）+ 子任务委托事件 | 覆盖 agent harness 应有的全部可见性元素 |
| 5 | 焦点切换 | **自动跟随最近 running 节点 + 可手动切换 + 历史回看** | 默认被动跟随有"活"感，主动切换提供控制感，历史回看需要 per-node 缓冲 |
| 6 | per-node token/cost | 本阶段不做 | 用户未选，留作后续 |

## 3. 架构总览

```
┌─────────────────────────────────────────────────────┐
│ TreeExecutor (执行层改造)                            │
│   agent.ainvoke → agent.astream(stream_mode=...)    │
│   解析 chunk → 发射带 node_path 的 StreamEvent       │
└───────────────┬─────────────────────────────────────┘
                │ asyncio.Queue[StreamEvent]
┌───────────────▼─────────────────────────────────────┐
│ EventRouter (新模块 tui/router.py)                   │
│   per-node 环形缓冲 (deque, maxlen=2000)             │
│   focus_node 状态 + auto_follow 标志                  │
│   get_focus_history() / set_focus(path)             │
└───────────────┬─────────────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────────┐
│ TUI (Textual)                                       │
│   TreeView (左, 加 focus 高亮 + 方向键切换)           │
│   FocusStreamView (右上, 新 widget)                  │
│   ReportView (右下, 原输出区)                         │
└─────────────────────────────────────────────────────┘
```

**核心思想**：执行层只负责"产生带 `node_path` 的事件"，EventRouter 负责"按节点缓冲 + 提供 focus 视图"，UI 只负责"渲染 focus 节点的事件"。后续扩展"查看任意节点"只是 UI 改订阅策略，执行层和事件模型完全不动。

## 4. 事件模型

把现有 `NodeEvent` 扩展成 `StreamEvent` 联合类型，所有事件都带 `node_path`。定义在 `src/agent_tree/events.py`（新文件，从 `tree_executor.py` 抽出并扩展）。

```python
@dataclass
class NodeStatusEvent:
    """原 NodeEvent，节点状态变化。"""
    node_path: tuple[int, ...]
    status: Literal["pending", "running", "done", "error"]
    description: str = ""
    elapsed: float | None = None
    error: str | None = None

@dataclass
class TokenEvent:
    """模型文本输出的增量块（streaming token）。"""
    node_path: tuple[int, ...]
    text: str

@dataclass
class ToolCallEvent:
    """agent 发起工具调用。"""
    node_path: tuple[int, ...]
    tool_name: str
    args_preview: str       # 参数摘要，前 100 字
    call_id: str

@dataclass
class ToolResultEvent:
    """工具调用返回。"""
    node_path: tuple[int, ...]
    call_id: str
    result_preview: str     # 返回值摘要，前 200 字
    is_error: bool

@dataclass
class ThinkingEvent:
    """DeepSeek reasoner 的 reasoning_content 增量块。"""
    node_path: tuple[int, ...]
    text: str

@dataclass
class DelegationEvent:
    """节点通过 task 工具派发子任务（中间层过程可见化的关键）。"""
    node_path: tuple[int, ...]
    child_path: tuple[int, ...]   # 派发到的子节点路径
    description: str

StreamEvent = (
    NodeStatusEvent | TokenEvent | ToolCallEvent
    | ToolResultEvent | ThinkingEvent | DelegationEvent
)
```

**为什么这样设计**：每个事件自描述且带 `node_path`，EventRouter 按 `node_path` 分流到 per-node buffer，UI 订阅 focus 节点即可。后续扩展多节点订阅只改订阅策略，事件类型不变。

**向后兼容**：在 `events.py` 末尾定义 `NodeEvent = NodeStatusEvent` 别名，并在 `__init__.py` 继续导出 `NodeEvent`。现有 `test_tree_executor.py` 的 `NodeEvent` 引用继续工作；`tree_executor.py` 内部也改用 `NodeStatusEvent` 但保留 `NodeEvent` 导入兼容。

## 5. 执行层改造（TreeExecutor）

### 5.1 流式化关键路径

当前 `_run_leaf` 和 `_summarize` 用 `agent.ainvoke()` 拿最终 state。改为 `agent.astream(stream_mode="messages")`，逐 chunk 解析并发射事件：

```python
async def _run_leaf(self, node, remaining_depth):
    agent = create_tree_agent(...)
    path = node.node_path
    final_text = ""
    async for chunk in agent.astream(
        {"messages": [HumanMessage(content=node.description)]},
        stream_mode="messages",
    ):
        # chunk 是 (message, metadata) 2-tuple (langgraph "messages" 模式)
        msg, metadata = chunk
        final_text = self._dispatch_stream_events(path, msg, final_text)
    return final_text
```

### 5.2 chunk 解析逻辑（`_dispatch_stream_events`）

`stream_mode="messages"` 产出的 `msg` 是增量 `AIMessage` / `ToolMessage`。解析规则：

| chunk 类型 | 识别条件 | 发射事件 |
|---|---|---|
| `AIMessage` 含 `content` 增量 | `isinstance(msg, AIMessage) and msg.content` | `TokenEvent(node_path, msg.content)` |
| `AIMessage` 含 `reasoning_content` | `msg.additional_kwargs.get("reasoning_content")` | `ThinkingEvent(node_path, ...)` |
| `AIMessage` 含 `tool_calls` | `msg.tool_calls` 非空 | 对每个 call 发 `ToolCallEvent`；若 `tool_name == "task"` 额外发 `DelegationEvent`（child_path 由 TreeExecutor 在 `_execute_node` 创建子任务时确定性计算为 `parent_path + (child_index,)`，发射时直接带上） |
| `ToolMessage` | `isinstance(msg, ToolMessage)` | `ToolResultEvent(node_path, call_id, content[:200], is_error)` |

**child_path 确定（简化方案）**：TreeExecutor 在 `_execute_node` 创建子任务前，先生成确定性的 `child_path = parent_path + (child_index,)`。DelegationEvent 发射时直接带完整 `child_path`，无需延迟绑定或回填。这样事件流线性、易调试。

### 5.3 中间层节点也流式化

当前中间层（非叶子）节点走 `asyncio.gather(子节点) → _summarize`，自身不调 agent。改造后：
- **`_summarize` 也改 astream**：中间层 LLM 摘要过程可见（TokenEvent + ThinkingEvent）
- **子任务派发可见**：当中间层 agent 自主调 task 工具时（free 模式，如 `demo_fs.py`），其工具调用产生 `ToolCallEvent` + `DelegationEvent`

### 5.4 错误隔离

`astream` 包 try/except，per-node 异常发 `NodeStatusEvent(error)` 后继续，不阻断其他并行节点。保留当前 `try/except` 在 `_execute_node` 外层的结构。

## 6. EventRouter（新模块 `src/agent_tree/tui/router.py`）

### 6.1 接口

```python
class EventRouter:
    def __init__(self, capacity: int = 2000):
        self._buffers: dict[tuple[int,...], deque[StreamEvent]] = (
            defaultdict(lambda: deque(maxlen=capacity))
        )
        self._focus: tuple[int, ...] = ()
        self._auto_follow: bool = True
        self._listeners: list[Callable[[StreamEvent], None]] = []

    def publish(self, event: StreamEvent) -> None:
        """执行层调用，缓冲事件并通知 UI。"""
        self._buffers[event.node_path].append(event)
        if self._auto_follow and isinstance(event, NodeStatusEvent) and event.status == "running":
            self._focus = event.node_path
        self._notify(event)

    def set_focus(self, path: tuple[int, ...]) -> None:
        """手动切换焦点，关闭 auto_follow。"""
        self._auto_follow = False
        self._focus = path
        self._emit_replay(path)

    def enable_auto_follow(self) -> None:
        """恢复自动跟随。"""
        self._auto_follow = True

    def get_focus(self) -> tuple[int, ...]:
        return self._focus

    def get_focus_history(self) -> list[StreamEvent]:
        """切换焦点时回放该节点全部缓冲事件。"""
        return list(self._buffers.get(self._focus, []))

    def add_listener(self, cb: Callable[[StreamEvent], None]) -> None: ...
    def remove_listener(self, cb) -> None: ...
```

### 6.2 DelegationEvent 的 child_path

DelegationEvent 的 `child_path` 由 TreeExecutor 在 `_execute_node` 创建子任务时确定性计算为 `parent_path + (child_index,)`，发射时直接带上完整路径。EventRouter 无需回填逻辑，事件流线性、易调试。

### 6.3 缓冲容量

`deque(maxlen=2000)`。一个节点的完整 trace 通常几百 chunk（token + tool calls），2000 足够。超出自动丢最老事件，不报错。内存占用：单节点上限约 2000 × ~100 bytes ≈ 200KB，10 并发节点 ≈ 2MB，可控。

## 7. TUI 改造

### 7.1 布局（方案 B）

```
Header
┌ Tree (左 40%) ──┬ Focus Stream (右上, 60% 高) ──────┐
│ ⠸ root          │ model: Let me analyze...          │
│  ├✓ L1 [►focus] │ → execute("find .")               │
│  │ ├✓ L2        │ ← 12 files found                  │
│  │ └◷L2         │ → task("analyze I/O") → L2(0,1)   │
│  └○ L1          │ [▾ thinking: 38 lines]            │
│                 ├───────────────────────────────────┤
│                 │ Final Report (右下, 40% 高)       │
│                 │ ## Summary...                     │
└─────────────────┴───────────────────────────────────┘
TaskInput (底部)
Footer
```

`styles.tcss` 调整：原 `#output-panel` 拆成 `#focus-panel`（上，60%）+ `#report-panel`（下，40%），中间加分隔线。

### 7.2 TreeView 增强（`tui/widgets/tree_view.py`）

- **focus 高亮**：focus 节点行加 `►` 前缀 + 反色背景
- **方向键导航**：`↑`/`↓` 在树节点间移动 focus 指针，`Enter` 锁定（调 `router.set_focus`），`Esc` 恢复 auto_follow
- **新 binding**：`ctrl+f` 切换 auto_follow 开/关
- 现有 `upsert_node` 保持，新增 `set_focus_pointer(path)` 方法更新高亮

### 7.3 FocusStreamView（新 widget `tui/widgets/focus_stream.py`）

Rich Text 渲染，按事件类型样式：

| 事件 | 渲染 | 样式 |
|---|---|---|
| `TokenEvent` | 逐 token append 文本 | 默认前景色 |
| `ToolCallEvent` | `→ tool_name(args_preview)` | 黄色 |
| `ToolResultEvent` | `← result_preview` | 灰色（error 时红色） |
| `ThinkingEvent` | 折叠块 `[▾ thinking: N lines]`，展开后灰色斜体 | dim italic |
| `DelegationEvent` | `→ 派发到 L2(0,1): description` | 蓝色加粗 |
| `NodeStatusEvent` | 状态行（done/error 时显示耗时 + 错误） | 同树图标色 |

**自动滚动**：默认钉在底部跟随新事件；用户手动滚上去时暂停跟随（检测滚动位置），按 `End` 键回到底部。

**thinking 折叠交互**：方向键将 focus 指针移到 thinking 折叠块行，`Enter` 展开/折叠（与树节点导航复用方向键语义，但 FocusStreamView 内的 focus 指针独立于树的 focus）。鼠标 click 折叠块行也可切换。

**历史回放**：focus 切换时调 `router.get_focus_history()`，清空当前内容，一次性渲染全部历史事件，再继续增量。

### 7.4 ReportView

原 `#output-content` 区保持现状，结束时填最终报告。无需大改。

### 7.5 TreeUIAdapter 改造

原 adapter 把 `NodeEvent` 转给 TreeView。改造为：
- 从 `EventRouter` 订阅事件（替代直接读 queue）
- `NodeStatusEvent` → 转给 TreeView（更新树）+ ReportView（done 时填根节点结果）
- 其他事件 → 转给 FocusStreamView（仅当 `event.node_path == router.get_focus()`）

## 8. 错误处理与边界

- per-node 流式异常不阻断其他节点：`astream` try/except 发 `NodeStatusEvent(error)` 后继续
- 焦点切换时 EventRouter 回放全部历史事件，UI 一次性渲染再继续增量
- 缓冲超容量丢最老事件，不报错
- thinking 默认折叠，避免占满屏幕
- 焦点切换到不存在 buffer 的节点时显示 `(no events yet for this node)`

## 9. 项目结构变化

```
src/agent_tree/
├── events.py              # 新：StreamEvent 联合类型
├── tree_executor.py       # 改：ainvoke→astream，发 StreamEvent
├── tui/
│   ├── router.py          # 新：EventRouter
│   ├── adapter.py         # 改：从 router 订阅
│   ├── app.py             # 改：布局三区 + bindings
│   └── widgets/
│       ├── tree_view.py   # 改：focus 高亮 + 导航
│       ├── focus_stream.py # 新：FocusStreamView
│       └── task_input.py  # 不变
└── ...（其余不变）

tests/
├── test_events.py         # 新
├── test_event_router.py   # 新
├── test_tree_executor_streaming.py  # 新
└── test_tui.py            # 改：加 FocusStreamView 测试
```

## 10. 测试策略

- **`test_events.py`**：dataclass 字段、类型联合、序列化（如有需要）
- **`test_event_router.py`**：per-node 缓冲、focus 切换、auto_follow 行为、容量上限丢弃、历史回放、listener 通知
- **`test_tree_executor_streaming.py`**：用 mock agent 的 `astream`（构造假 chunk 序列），验证各类 StreamEvent 被正确发射、child_path 正确、错误隔离
- **`test_tui.py` 扩展**：headless 模式下模拟事件流（不调真实 API），验证 FocusStreamView 渲染各事件类型、focus 切换 + 历史回放、auto_follow 跟随、thinking 折叠/展开
- **真实 API 烟测**：跑一个小任务（如 demo.py 的 asyncio 分析），确认端到端流式体验、模型文本实时出现、工具调用可见

## 11. 不在 scope（后续迭代）

- **多节点同屏流式**：事件架构已支持（per-node buffer），UI 层后续加多面板订阅
- **session 持久化 / 日志回看**：当前退出即丢失，后续考虑 sqlite checkpointer
- **per-node token/cost 统计**：本阶段未做，后续在事件里加 usage 字段
- **中间层 LLM 摘要流式**：架构支持（`_summarize` 改 astream），实现期一并做，但若优先级调整可延后

## 12. 风险与缓解

| 风险 | 缓解 |
|---|---|
| langgraph `messages` 模式的 chunk 结构与预期不符 | 实现期先写一个 probe 脚本打印真实 chunk 结构再定解析逻辑 |
| DeepSeek `reasoning_content` 在 langchain-openai 里的字段位置不确定 | 同上，probe 验证；若不可得则 ThinkingEvent 暂留空实现，不阻塞其他 |
| 流式渲染性能（高频 token append 导致 Textual 卡顿） | FocusStreamView 用 batch append（每 50ms 合并一次 token），而非每 token 刷新 |
| 焦点切换历史回放时一次性渲染大量事件卡顿 | 回放时只渲染最后 N 条（如 500），头部用 `[... N earlier events hidden]` 占位 |
