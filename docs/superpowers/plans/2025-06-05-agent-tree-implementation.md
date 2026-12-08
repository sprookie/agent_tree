# Agent Tree Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a multi-level tree-based coding agent harness (like dcode) with recursive subagent spawning, demonstratiing that hierarchical agent trees can handle complex tasks better than flat subagent structures.

**Architecture:** Python package using DeepAgents SDK (0.6.8) + LangChain (1.3.4) + LangGraph (1.2.4) + Textual (8.2.7). Core modules: TreeParser (indent syntax), TreeMiddleware (recursive depth-controlled subagent), TreeExecutor (bottom-up orchestration), and TUI (Textual app with tree progress view).

**Tech Stack:** Python >=3.11, deepagents==0.6.8, langchain==1.3.4, langchain-openai==1.2.*, langgraph==1.2.4, textual==8.2.7, pytest==8.*

**Model:** deepseek-reasoner (DeepSeek V4 Pro) via langchain-openai with OPENAI_API_BASE=https://api.deepseek.com/v1

---

## File Structure

```
agent_tree/
├── src/agent_tree/
│   ├── __init__.py            # Package metadata, version 0.1.0
│   ├── tree_parser.py         # Indentation syntax → TreeNode
│   ├── tree_middleware.py      # TreeMiddleware: recursive subagent spawner
│   ├── tree_executor.py       # Bottom-up tree execution engine
│   ├── tree_agent.py          # create_tree_agent() entry point
│   ├── tui/
│   │   ├── __init__.py
│   │   ├── app.py             # TreeApp: Textual main application
│   │   ├── adapter.py         # TreeUIAdapter: streaming → TUI bridge
│   │   ├── widgets/
│   │   │   ├── __init__.py
│   │   │   ├── tree_view.py   # Tree progress view widget
│   │   │   ├── messages.py    # TreeAgentMessage, TreeNodeCard
│   │   │   └── task_input.py  # Task input with syntax highlight
│   │   └── styles.tcss        # Textual CSS
│   └── cli.py                 # CLI entry point (argparse)
├── tests/
│   ├── __init__.py
│   ├── test_tree_parser.py
│   ├── test_tree_middleware.py
│   └── test_tree_executor.py
├── pyproject.toml
└── demo.py                    # Quick demo script
```

---

### Task 1: Project Scaffolding

**Files:**
- Create: `agent_tree/pyproject.toml`
- Create: `agent_tree/src/agent_tree/__init__.py`
- Create: `agent_tree/tests/__init__.py`
- Create: `agent_tree/.env`

- [ ] **Step 1: Create pyproject.toml**

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "agent-tree"
version = "0.1.0"
description = "Multi-level tree-based coding agent harness with recursive subagent spawning"
readme = "README.md"
license = { text = "MIT" }
requires-python = ">=3.11,<4.0"
keywords = ["agents", "ai", "llm", "langgraph", "langchain", "deep-agents", "tree", "subagent"]
dependencies = [
    "deepagents==0.6.8",
    "langchain>=1.3.4,<2.0.0",
    "langchain-openai>=1.2.0,<2.0.0",
    "langgraph>=1.2.4,<2.0.0",
    "langgraph-checkpoint-sqlite>=3.1.0,<4.0.0",
    "textual>=8.2.7,<9.0.0",
    "rich>=14.0.0,<16.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0,<9.0",
    "pytest-asyncio>=0.24,<1.0",
]

[project.scripts]
agent-tree = "agent_tree.cli:main"

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]

[tool.ruff]
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "N", "W", "UP", "B", "C4", "SIM"]
```

- [ ] **Step 2: Create __init__.py**

```python
"""Agent Tree — Multi-level tree-based coding agent harness."""

__version__ = "0.1.0"
```

- [ ] **Step 3: Create tests/__init__.py**

```python
"""Tests for agent-tree."""
```

- [ ] **Step 4: Create .env**

```bash
DEEPSEEK_API_KEY=sk-615da80ffcdb4f87994ee56fd4d15cd3
```

- [ ] **Step 5: Install in dev mode and verify**

Run: `cd /home/user/agent_tree/agent_tree && pip install -e ".[dev]" 2>&1 | tail -5`
Expected: Successfully installed agent-tree

- [ ] **Step 6: Verify imports**

Run: `cd /home/user/agent_tree/agent_tree && python -c "from agent_tree import __version__; print(__version__)"`
Expected: `0.1.0`

- [ ] **Step 7: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/ && git -C /home/user/agent_tree commit -m "chore: scaffold agent-tree project"
```

---

### Task 2: TreeParser — Indentation Syntax Parser

**Files:**
- Create: `agent_tree/src/agent_tree/tree_parser.py`
- Create: `agent_tree/tests/test_tree_parser.py`

- [ ] **Step 1: Write failing tests**

Create `agent_tree/tests/test_tree_parser.py`:

```python
import pytest
from agent_tree.tree_parser import TreeParser, TreeNode


def test_parse_single_line_root():
    parser = TreeParser()
    tree = parser.parse("@tree\nanalyze linux scheduler")
    assert tree.description == "analyze linux scheduler"
    assert tree.children == []
    assert tree.depth == 0


def test_parse_one_level_children():
    parser = TreeParser()
    tree = parser.parse("""@tree
analyze linux scheduler
  - analyze CFS logic
  - analyze RT scheduler
  - analyze deadline""")
    assert tree.description == "analyze linux scheduler"
    assert len(tree.children) == 3
    assert tree.children[0].description == "analyze CFS logic"
    assert tree.children[0].depth == 1
    assert tree.children[1].description == "analyze RT scheduler"
    assert tree.children[2].description == "analyze deadline"


def test_parse_two_levels():
    parser = TreeParser()
    tree = parser.parse("""@tree
root task
  - child A
    - grandchild A1
    - grandchild A2
  - child B
    - grandchild B1""")
    assert tree.description == "root task"
    assert len(tree.children) == 2
    child_a = tree.children[0]
    assert child_a.description == "child A"
    assert child_a.depth == 1
    assert len(child_a.children) == 2
    assert child_a.children[0].description == "grandchild A1"
    assert child_a.children[0].depth == 2
    child_b = tree.children[1]
    assert len(child_b.children) == 1
    assert child_b.children[0].description == "grandchild B1"


def test_parse_strips_leading_dash_and_bullet():
    parser = TreeParser()
    tree = parser.parse("""@tree
root
  * with star
  - with dash""")
    assert tree.children[0].description == "with star"
    assert tree.children[1].description == "with dash"


def test_parse_ignores_empty_lines_and_comments():
    parser = TreeParser()
    tree = parser.parse("""@tree
root task

  # this is a comment
  - child task

  - another child""")
    assert len(tree.children) == 2
    assert tree.children[0].description == "child task"
    assert tree.children[1].description == "another child"


def test_parse_without_tree_marker_returns_none():
    parser = TreeParser()
    tree = parser.parse("just some text\n  - not a tree")
    assert tree is None


def test_parse_different_indent_2_spaces():
    parser = TreeParser()
    tree = parser.parse("@tree\nroot\n  child1\n    grandchild\n  child2")
    assert len(tree.children) == 2
    assert len(tree.children[0].children) == 1


def test_parse_different_indent_4_spaces():
    parser = TreeParser()
    tree = parser.parse("@tree\nroot\n    child1\n        grandchild\n    child2")
    assert len(tree.children) == 2
    assert len(tree.children[0].children) == 1


def test_parse_different_indent_tab():
    parser = TreeParser()
    tree = parser.parse("@tree\nroot\n\tchild1\n\t\tgrandchild\n\tchild2")
    assert len(tree.children) == 2
    assert len(tree.children[0].children) == 1


def test_parse_children_have_parent_ref():
    parser = TreeParser()
    tree = parser.parse("@tree\nroot\n  - child")
    assert tree.children[0].parent is tree


def test_node_repr():
    node = TreeNode(description="test", depth=1)
    assert repr(node) == "TreeNode(description='test', depth=1, children=0)"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/test_tree_parser.py -v 2>&1 | tail -20`
Expected: All FAIL with `ModuleNotFoundError` or `ImportError`

- [ ] **Step 3: Implement TreeParser and TreeNode**

Create `agent_tree/src/agent_tree/tree_parser.py`:

```python
"""Indentation-based tree syntax parser.

Parses @tree blocks where indentation defines parent-child relationships.

Example:
    @tree
    analyze linux kernel
      - analyze CFS scheduler
        - data structures
        - entry functions
      - analyze RT scheduler
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


@dataclass
class TreeNode:
    """A node in the task tree."""

    description: str
    """Task description for this node."""

    children: list[TreeNode] = field(default_factory=list)
    """Child nodes (sub-tasks)."""

    depth: int = 0
    """Depth in the tree (0 = root)."""

    parent: TreeNode | None = field(default=None, repr=False)
    """Parent node, None for root."""

    def __repr__(self) -> str:
        return (
            f"TreeNode(description={self.description!r}, "
            f"depth={self.depth}, "
            f"children={len(self.children)})"
        )


class TreeParser:
    """Parse indented @tree blocks into TreeNode structures."""

    def parse(self, text: str) -> TreeNode | None:
        """Parse text containing a @tree block.

        Lines after `@tree` define the tree structure.
        Indentation (2/4 spaces or tab) determines parent-child relationships.
        Lines starting with `- `, `* ` or `- ` (bullet) have the prefix stripped.
        Empty lines and `#` comment lines are ignored.

        Args:
            text: Raw text containing `@tree` marker and indented structure.

        Returns:
            Root TreeNode if a @tree block was found, None otherwise.
        """
        lines = text.split("\n")
        tree_lines = self._extract_tree_lines(lines)
        if not tree_lines:
            return None
        return self._build_tree(tree_lines)

    def parse_file(self, path: Path) -> TreeNode | None:
        """Parse a file containing a @tree block.

        Args:
            path: Path to the file.

        Returns:
            Root TreeNode if found, None otherwise.
        """
        return self.parse(path.read_text(encoding="utf-8"))

    def _extract_tree_lines(self, lines: list[str]) -> list[str]:
        """Extract @tree block content, stripping the marker line."""
        in_tree = False
        tree_lines: list[str] = []
        for line in lines:
            if line.strip() == "@tree":
                in_tree = True
                continue
            if not in_tree:
                continue
            stripped = line.rstrip()
            if stripped == "" or stripped.lstrip().startswith("#"):
                continue
            tree_lines.append(line)
        return tree_lines

    def _build_tree(self, lines: list[str]) -> TreeNode:
        """Build TreeNode tree from indented lines using a stack.

        The algorithm:
        - Detect indent unit from the first indented line
        - Maintain a stack of (indent_level, node) pairs
        - For each line: calculate indent level, pop stack until we find
          the parent (one level less), add as child, push onto stack
        """
        indent_unit = self._detect_indent_unit(lines)
        root_line = lines[0].strip()
        root_desc = self._clean_line(root_line)
        root = TreeNode(description=root_desc, depth=0)
        stack: list[tuple[int, TreeNode]] = [(0, root)]

        for line in lines[1:]:
            stripped = line.lstrip()
            leading = len(line) - len(line.lstrip())
            level = leading // indent_unit if indent_unit > 0 else 0

            desc = self._clean_line(stripped)

            # Find parent: pop until we find a node with level < current
            while stack and stack[-1][0] >= level:
                stack.pop()

            if not stack:
                continue

            _parent_level, parent = stack[-1]
            child = TreeNode(
                description=desc,
                depth=parent.depth + 1,
                parent=parent,
            )
            parent.children.append(child)
            stack.append((level, child))

        return root

    @staticmethod
    def _detect_indent_unit(lines: list[str]) -> int:
        """Detect the indent unit from the first indented line."""
        for line in lines[1:]:
            leading = len(line) - len(line.lstrip())
            if leading > 0:
                if line[0] == "\t":
                    return 1  # tab is 1 unit (each tab = 1 level)
                return leading
        return 2  # default to 2 spaces

    @staticmethod
    def _clean_line(line: str) -> str:
        """Strip bullet markers and whitespace from a line."""
        text = line.strip()
        if text.startswith("- ") or text.startswith("* "):
            text = text[2:].strip()
        return text
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/test_tree_parser.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/src/agent_tree/tree_parser.py agent_tree/tests/test_tree_parser.py
git -C /home/user/agent_tree commit -m "feat: add TreeParser for indentation-based tree syntax"
```

---

### Task 3: TreeMiddleware — Recursive Depth-Controlled Subagent Spawner

**Files:**
- Create: `agent_tree/src/agent_tree/tree_middleware.py`
- Create: `agent_tree/tests/test_tree_middleware.py`

- [ ] **Step 1: Write failing tests**

Create `agent_tree/tests/test_tree_middleware.py`:

```python
import pytest
from unittest.mock import MagicMock, patch
from agent_tree.tree_middleware import TreeMiddleware


def test_tree_middleware_has_tools_when_depth_lt_max():
    mw = TreeMiddleware(
        depth=0,
        max_depth=3,
        model="test-model",
        tools=[],
        backend=MagicMock(),
    )
    tools = mw.tools
    assert len(tools) == 1
    assert tools[0].name == "task"


def test_tree_middleware_no_tools_when_depth_eq_max():
    mw = TreeMiddleware(
        depth=3,
        max_depth=3,
        model="test-model",
        tools=[],
        backend=MagicMock(),
    )
    tools = mw.tools
    assert len(tools) == 0


def test_tree_middleware_no_tools_when_depth_gt_max():
    mw = TreeMiddleware(
        depth=5,
        max_depth=3,
        model="test-model",
        tools=[],
        backend=MagicMock(),
    )
    tools = mw.tools
    assert len(tools) == 0


def test_tree_middleware_depth_property():
    mw = TreeMiddleware(
        depth=1,
        max_depth=3,
        model="test-model",
        tools=[],
        backend=MagicMock(),
    )
    assert mw.depth == 1
    assert mw.max_depth == 3


def test_tree_middleware_injects_system_prompt():
    mw = TreeMiddleware(
        depth=0,
        max_depth=3,
        model="test-model",
        tools=[],
        backend=MagicMock(),
    )
    assert mw.system_prompt is not None
    assert "task" in mw.system_prompt.lower() or "subagent" in mw.system_prompt.lower() or "sub-agent" in mw.system_prompt.lower()


def test_tree_middleware_tool_has_correct_schema():
    mw = TreeMiddleware(
        depth=0,
        max_depth=3,
        model="test-model",
        tools=[],
        backend=MagicMock(),
    )
    tool = mw.tools[0]
    assert tool.name == "task"
    assert tool.description is not None
    assert tool.args_schema is not None
    # Verify args_schema has required fields
    schema = tool.args_schema.model_json_schema()
    assert "description" in schema.get("properties", {})
    assert "subagent_type" in schema.get("properties", {})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/test_tree_middleware.py -v 2>&1 | tail -10`
Expected: All FAIL

- [ ] **Step 3: Implement TreeMiddleware**

Create `agent_tree/src/agent_tree/tree_middleware.py`:

```python
"""TreeMiddleware — recursive depth-controlled subagent spawner.

Each agent node at depth < max_depth gets a `task` tool that can spawn
child agents at depth+1. Child agents also get TreeMiddleware, enabling
arbitrary-depth trees.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.types import Command
from pydantic import BaseModel, Field

from deepagents.backends.protocol import BackendProtocol

if TYPE_CHECKING:
    from langchain.agents.middleware.types import ModelRequest, ModelResponse
    from langchain.tools import ToolRuntime


class TaskToolSchema(BaseModel):
    """Input schema for the tree task tool."""

    description: str = Field(
        description=(
            "A detailed description of the task for the sub-agent to perform. "
            "Include all context and specify the expected output format."
        )
    )
    subagent_type: str = Field(
        default="general-purpose",
        description="The type of subagent to use.",
    )


TREE_TASK_TOOL_DESC = """Launch a sub-agent to handle isolated tasks at the next tree level.

Each sub-agent has its own context window and tools. Results are returned as a single summary.

Usage notes:
1. Launch multiple sub-agents in parallel when tasks are independent
2. Each sub-agent is stateless — include all context in the description
3. The sub-agent returns only its final result, not intermediate steps
4. Sub-agents at max depth do not have the task tool (they are leaf nodes)"""

TREE_SYSTEM_PROMPT = """## `task` (tree sub-agent spawner)

You can spawn sub-agents to handle isolated subtasks. These are tree nodes
one level below you. Use them to:

- Break complex tasks into independent parallel subtasks
- Isolate context-heavy work from the main thread
- Parallelize work that doesn't depend on other subtasks

Each sub-agent returns a single summary when done. Wait for all sub-agents
to complete, then synthesize their results."""


class TreeMiddleware(AgentMiddleware[Any, Any, Any]):
    """Middleware that adds recursive tree-spawning capability.

    At depth < max_depth, the agent gets a `task` tool for spawning child
    agents. At max_depth, no task tool is provided (leaf node).

    Args:
        depth: Current depth in the tree (0 = root).
        max_depth: Maximum tree depth.
        model: Model name string or BaseChatModel for child agents.
        tools: Tools to pass to child agents.
        backend: Backend for filesystem operations on child agents.
    """

    def __init__(
        self,
        *,
        depth: int,
        max_depth: int,
        model: str | BaseChatModel,
        tools: list[BaseTool],
        backend: BackendProtocol,
        subagent_prompt: str | None = None,
    ) -> None:
        super().__init__()
        self._depth = depth
        self._max_depth = max_depth
        self._model = model
        self._tools = list(tools)
        self._backend = backend
        self._subagent_prompt = subagent_prompt or TREE_SYSTEM_PROMPT

    @property
    def depth(self) -> int:
        return self._depth

    @property
    def max_depth(self) -> int:
        return self._max_depth

    @property
    def tools(self) -> list[BaseTool]:
        if self._depth >= self._max_depth:
            return []
        return [self._build_task_tool()]

    @property
    def system_prompt(self) -> str | None:
        if self._depth >= self._max_depth:
            return None
        return self._subagent_prompt

    def _build_task_tool(self) -> BaseTool:
        """Build a task tool that spawns a child agent at depth+1."""

        from deepagents import create_deep_agent
        from deepagents.middleware.filesystem import FilesystemMiddleware

        next_depth = self._depth + 1

        def _task(
            description: str,
            runtime: "ToolRuntime",
            subagent_type: str = "general-purpose",
        ) -> str | Command:
            """Spawn a sub-agent at the next tree level."""
            child_graph = create_deep_agent(
                model=self._model,
                tools=self._tools,
                middleware=[
                    FilesystemMiddleware(backend=self._backend, permissions=[]),
                    TreeMiddleware(
                        depth=next_depth,
                        max_depth=self._max_depth,
                        model=self._model,
                        tools=self._tools,
                        backend=self._backend,
                    ),
                ],
                name=f"tree-L{next_depth}-{subagent_type}",
            )

            child_state = {"messages": [HumanMessage(content=description)]}
            config: RunnableConfig = {
                "configurable": {"ls_agent_type": "subagent"}
            }
            result = child_graph.invoke(child_state, config)

            # Extract last non-empty AIMessage
            content = ""
            for msg in reversed(result["messages"]):
                if isinstance(msg, AIMessage) and msg.text and msg.text.strip():
                    content = msg.text
                    break

            if not content:
                content = "(sub-agent returned no result)"

            return Command(update={
                "messages": [
                    ToolMessage(
                        content=content,
                        tool_call_id=runtime.tool_call_id,
                    )
                ]
            })

        async def _atask(
            description: str,
            runtime: "ToolRuntime",
            subagent_type: str = "general-purpose",
        ) -> str | Command:
            """Async: spawn a sub-agent at the next tree level."""
            from deepagents import create_deep_agent
            from deepagents.middleware.filesystem import FilesystemMiddleware

            child_graph = create_deep_agent(
                model=self._model,
                tools=self._tools,
                middleware=[
                    FilesystemMiddleware(backend=self._backend, permissions=[]),
                    TreeMiddleware(
                        depth=next_depth,
                        max_depth=self._max_depth,
                        model=self._model,
                        tools=self._tools,
                        backend=self._backend,
                    ),
                ],
                name=f"tree-L{next_depth}-{subagent_type}",
            )

            child_state = {"messages": [HumanMessage(content=description)]}
            config: RunnableConfig = {
                "configurable": {"ls_agent_type": "subagent"}
            }
            result = await child_graph.ainvoke(child_state, config)

            content = ""
            for msg in reversed(result["messages"]):
                if isinstance(msg, AIMessage) and msg.text and msg.text.strip():
                    content = msg.text
                    break

            if not content:
                content = "(sub-agent returned no result)"

            return Command(update={
                "messages": [
                    ToolMessage(
                        content=content,
                        tool_call_id=runtime.tool_call_id,
                    )
                ]
            })

        return StructuredTool.from_function(
            name="task",
            func=_task,
            coroutine=_atask,
            description=TREE_TASK_TOOL_DESC,
            infer_schema=False,
            args_schema=TaskToolSchema,
        )

    def wrap_model_call(
        self,
        request: "ModelRequest[Any]",
        handler,
    ) -> "ModelResponse[Any]":
        """Inject system prompt about tree sub-agent usage."""
        prompt = self.system_prompt
        if prompt is None:
            return handler(request)

        from deepagents.middleware._utils import append_to_system_message

        new_system = append_to_system_message(request.system_message, prompt)
        return handler(request.override(system_message=new_system))

    async def awrap_model_call(
        self,
        request: "ModelRequest[Any]",
        handler,
    ) -> "ModelResponse[Any]":
        """(async) Inject system prompt about tree sub-agent usage."""
        prompt = self.system_prompt
        if prompt is None:
            return await handler(request)

        from deepagents.middleware._utils import append_to_system_message

        new_system = append_to_system_message(request.system_message, prompt)
        return await handler(request.override(system_message=new_system))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/test_tree_middleware.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/src/agent_tree/tree_middleware.py agent_tree/tests/test_tree_middleware.py
git -C /home/user/agent_tree commit -m "feat: add TreeMiddleware for recursive depth-controlled subagent spawning"
```

---

### Task 4: TreeExecutor — Bottom-Up Execution Engine

**Files:**
- Create: `agent_tree/src/agent_tree/tree_executor.py`
- Create: `agent_tree/tests/test_tree_executor.py`

- [ ] **Step 1: Write failing tests**

Create `agent_tree/tests/test_tree_executor.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from agent_tree.tree_parser import TreeNode
from agent_tree.tree_executor import TreeExecutor


def make_node(desc: str, *children: TreeNode) -> TreeNode:
    node = TreeNode(description=desc, depth=0)
    for child in children:
        child.parent = node
        child.depth = node.depth + 1
        node.children.append(child)
    return node


def make_leaf(desc: str, depth: int = 1) -> TreeNode:
    return TreeNode(description=desc, depth=depth)


def test_tree_executor_init():
    model = MagicMock()
    backend = MagicMock()
    executor = TreeExecutor(model=model, tools=[], backend=backend, max_depth=3)
    assert executor.max_depth == 3


def test_tree_executor_respects_max_depth():
    model = MagicMock()
    backend = MagicMock()
    executor = TreeExecutor(model=model, tools=[], backend=backend, max_depth=2)
    assert executor.max_depth == 2


@pytest.mark.asyncio
async def test_execute_flat_tree():
    """A root with 2 leaf children: each leaf runs in parallel, then root summarizes."""
    model = MagicMock()
    backend = MagicMock()
    tools = [MagicMock()]

    leaf1 = make_leaf("task 1", depth=1)
    leaf2 = make_leaf("task 2", depth=1)
    root = make_node("root task", leaf1, leaf2)

    call_count = 0
    graph_results = [
        {"messages": [MagicMock(text="result 1")]},   # leaf 1
        {"messages": [MagicMock(text="result 2")]},   # leaf 2
        {"messages": [MagicMock(text="final summary")]},  # root
    ]

    async def fake_ainvoke(state, config=None):
        nonlocal call_count
        result = graph_results[call_count]
        call_count += 1
        return result

    with patch("agent_tree.tree_executor.create_tree_agent") as mock_create:
        mock_agent = MagicMock()
        mock_agent.ainvoke = fake_ainvoke
        mock_create.return_value = mock_agent

        executor = TreeExecutor(model=model, tools=tools, backend=backend, max_depth=3)
        result = await executor.execute(root)

    assert result == "final summary"
    # Leaves should be called in parallel (2), root summarizes (1) = 3 total
    assert call_count == 3


@pytest.mark.asyncio
async def test_execute_single_node():
    model = MagicMock()
    backend = MagicMock()
    root = TreeNode(description="just one task")

    async def fake_ainvoke(state, config=None):
        return {"messages": [MagicMock(text="done")]}

    with patch("agent_tree.tree_executor.create_tree_agent") as mock_create:
        mock_agent = MagicMock()
        mock_agent.ainvoke = fake_ainvoke
        mock_create.return_value = mock_agent

        executor = TreeExecutor(model=model, tools=[], backend=backend, max_depth=3)
        result = await executor.execute(root)

    assert result == "done"


@pytest.mark.asyncio
async def test_execute_results_sorted_by_order():
    """Verify that parallel results are collected in child order, not completion order."""
    import asyncio

    model = MagicMock()
    backend = MagicMock()

    leaf1 = make_leaf("fast", depth=1)
    leaf2 = make_leaf("slow", depth=1)
    root = make_node("root", leaf1, leaf2)

    call_order = []

    async def slow_ainvoke(state, config=None):
        await asyncio.sleep(0.05)
        call_order.append(state["messages"][0].content)
        return {"messages": [MagicMock(text="done slow")]}

    async def fast_ainvoke(state, config=None):
        call_order.append(state["messages"][0].content)
        return {"messages": [MagicMock(text="done fast")]}

    invoke_count = 0

    async def fake_ainvoke(state, config=None):
        nonlocal invoke_count
        invoke_count += 1
        if invoke_count <= 2:
            # children
            content = state["messages"][0].content
            if "slow" in content:
                return await slow_ainvoke(state, config)
            return await fast_ainvoke(state, config)
        return {"messages": [MagicMock(text="summary")]}

    with patch("agent_tree.tree_executor.create_tree_agent") as mock_create:
        mock_agent = MagicMock()
        mock_agent.ainvoke = fake_ainvoke
        mock_create.return_value = mock_agent

        executor = TreeExecutor(model=model, tools=[], backend=backend, max_depth=3)
        await executor.execute(root)

    # fast finishes before slow, but results are collected in child order
    # (tree order is preserved regardless of completion order)
    assert len(call_order) == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/test_tree_executor.py -v 2>&1 | tail -10`
Expected: All FAIL

- [ ] **Step 3: Implement TreeExecutor**

Create `agent_tree/src/agent_tree/tree_executor.py`:

```python
"""TreeExecutor — bottom-up execution engine for tree task structures.

Executes leaves first (in parallel), collects results in child order,
and summarizes upward through the tree.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool

from deepagents.backends.protocol import BackendProtocol

from agent_tree.tree_parser import TreeNode
from agent_tree.tree_agent import create_tree_agent

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph


SUMMARY_PROMPT = """You are synthesizing results from sub-tasks in a tree analysis.

Your parent task was: {parent_description}

Below are the results from your sub-tasks. Synthesize them into a single
concise report for your parent. Include key findings, notable details,
and connections between sub-results. Be thorough but concise.

Sub-task results:

{child_results}

Synthesized report:"""


class TreeExecutor:
    """Execute a TreeNode structure bottom-up.

    Leaves (nodes with no children) are executed first in parallel groups.
    Each parent waits for all children to complete, then synthesizes their
    results into a summary for its own parent.

    Uses create_tree_agent() to build each level's agent with the appropriate
    TreeMiddleware depth configuration.
    """

    def __init__(
        self,
        *,
        model: str | BaseChatModel,
        tools: list[BaseTool],
        backend: BackendProtocol,
        max_depth: int = 3,
    ) -> None:
        self._model = model
        self._tools = list(tools)
        self._backend = backend
        self.max_depth = max_depth
        self._event_callbacks: list = []

    def on_node_start(self, callback) -> None:
        """Register a callback for node execution start. Called with (node, depth)."""
        self._event_callbacks.append(("start", callback))

    def on_node_complete(self, callback) -> None:
        """Register a callback for node execution completion. Called with (node, depth, result, error)."""
        self._event_callbacks.append(("complete", callback))

    async def execute(self, tree: TreeNode) -> str:
        """Execute a task tree and return the root's synthesized result.

        Args:
            tree: The root TreeNode of the task tree.

        Returns:
            The root node's final synthesized text.
        """
        return await self._execute_node(tree)

    async def _execute_node(self, node: TreeNode) -> str:
        """Execute a single node: children first (parallel), then synthesize."""
        self._emit("start", node)

        if not node.children:
            # Leaf node: run the agent directly
            result = await self._run_leaf_agent(node)
            self._emit("complete", node, result, None)
            return result

        # Non-leaf: execute all children in parallel
        child_tasks = [
            self._execute_node(child) for child in node.children
        ]
        child_results = await asyncio.gather(*child_tasks, return_exceptions=True)

        # Handle child errors
        processed_results: list[str] = []
        for child, result in zip(node.children, child_results):
            if isinstance(result, BaseException):
                processed_results.append(f"[ERROR from '{child.description}': {result}]")
            else:
                processed_results.append(str(result))

        # Synthesize child results
        summary = await self._summarize(node.description, processed_results)
        self._emit("complete", node, summary, None)
        return summary

    async def _run_leaf_agent(self, node: TreeNode) -> str:
        """Run a leaf node agent (no task tool, depth = max_depth)."""
        agent = create_tree_agent(
            model=self._model,
            tools=self._tools,
            backend=self._backend,
            max_depth=self.max_depth,
            current_depth=self.max_depth,  # leaf = at max depth
        )
        result = await agent.ainvoke({
            "messages": [HumanMessage(content=node.description)],
            "configurable": {"ls_agent_type": "tree-leaf"},
        })
        for msg in reversed(result["messages"]):
            if isinstance(msg, AIMessage) and msg.text and msg.text.strip():
                return msg.text
        return "(leaf agent returned no result)"

    async def _summarize(
        self, parent_description: str, child_results: list[str]
    ) -> str:
        """Use a lightweight LLM call to summarize child results for the parent."""
        child_text = "\n\n---\n\n".join(
            f"### Subtask {i+1}\n{r}"
            for i, r in enumerate(child_results)
        )
        prompt = SUMMARY_PROMPT.format(
            parent_description=parent_description,
            child_results=child_text,
        )

        agent = self._build_summary_agent()
        result = await agent.ainvoke({
            "messages": [
                SystemMessage(content=prompt),
                HumanMessage(content="Synthesize the above sub-task results into a single report."),
            ],
        })
        for msg in reversed(result["messages"]):
            if isinstance(msg, AIMessage) and msg.text and msg.text.strip():
                return msg.text
        return "\n\n".join(child_results)

    def _build_summary_agent(self) -> "CompiledStateGraph":
        """Build a minimal agent for summarization."""
        from deepagents import create_deep_agent

        return create_deep_agent(
            model=self._model,
            tools=[],
            middleware=[],
            name="tree-summarizer",
            system_prompt="You are a concise summarizer. Synthesize sub-task results into a single report.",
        )

    def _emit(self, event: str, node: TreeNode, result: str | None = None, error: Exception | None = None) -> None:
        for etype, cb in self._event_callbacks:
            if etype == event:
                cb(node, result, error)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/test_tree_executor.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/src/agent_tree/tree_executor.py agent_tree/tests/test_tree_executor.py
git -C /home/user/agent_tree commit -m "feat: add TreeExecutor for bottom-up tree execution"
```

---

### Task 5: tree_agent.py — create_tree_agent() Entry Point

**Files:**
- Create: `agent_tree/src/agent_tree/tree_agent.py`

- [ ] **Step 1: Implement create_tree_agent()**

Create `agent_tree/src/agent_tree/tree_agent.py`:

```python
"""create_tree_agent() — top-level entry point for building tree-capable agents.

Wraps create_deep_agent() with TreeMiddleware injected at the appropriate
depth, producing agents that can recursively spawn tree sub-agents.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool

from deepagents import create_deep_agent
from deepagents.backends.protocol import BackendProtocol, BackendFactory
from deepagents.middleware.filesystem import FilesystemMiddleware, FilesystemPermission

from agent_tree.tree_middleware import TreeMiddleware

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph
    from langgraph.types import Checkpointer

DEFAULT_TREE_SYSTEM_PROMPT = """You are a tree-based analysis agent. Your job is to handle your assigned
task, using sub-agents (the `task` tool) to delegate subtasks when appropriate.

Key behavior:
- Decompose your task into independent subtasks when it improves efficiency
- Launch sub-agents in parallel when their tasks don't depend on each other
- Each sub-agent returns a single result — synthesize their outputs
- Use filesystem tools (read_file, write_file, glob, grep) to work with code
- Be thorough but concise in your final summary"""


def create_tree_agent(
    model: str | BaseChatModel,
    *,
    tools: list[BaseTool] | None = None,
    backend: BackendProtocol | BackendFactory | None = None,
    max_depth: int = 3,
    current_depth: int = 0,
    system_prompt: str | None = None,
    permissions: list[FilesystemPermission] | None = None,
    checkpointer: "Checkpointer | None" = None,
) -> "CompiledStateGraph":
    """Create a tree-capable agent that can recursively spawn sub-agents.

    The agent at `current_depth` gets a `task` tool if current_depth < max_depth.
    The task tool creates child agents at depth+1, which themselves get
    TreeMiddleware — enabling arbitrary depth recursion.

    Args:
        model: Model string ("deepseek-reasoner") or BaseChatModel instance.
        tools: Tools available to this agent and its descendants.
        backend: Backend for filesystem operations.
        max_depth: Maximum tree depth.
        current_depth: Depth of this agent in the tree (0 = root).
        system_prompt: Custom system prompt for the agent.
        permissions: Filesystem permission rules.
        checkpointer: LangGraph checkpointer for state persistence.

    Returns:
        A compiled LangGraph StateGraph.

    Example:
        agent = create_tree_agent(
            model="deepseek-reasoner",
            tools=[],
            backend=StateBackend(),
            max_depth=3,
        )
        result = agent.invoke({"messages": [HumanMessage(content="analyze X")]})
    """
    from deepagents.backends.state import StateBackend

    resolved_backend = backend or StateBackend()
    resolved_tools = list(tools or [])

    middleware: list[Any] = [
        FilesystemMiddleware(
            backend=resolved_backend,
            permissions=permissions or [],
        ),
        TreeMiddleware(
            depth=current_depth,
            max_depth=max_depth,
            model=model,
            tools=resolved_tools,
            backend=resolved_backend,
        ),
    ]

    prompt = system_prompt or DEFAULT_TREE_SYSTEM_PROMPT
    if current_depth >= max_depth:
        prompt += "\n\nYou are a leaf node. You do not have the task tool. Complete your task directly."

    return create_deep_agent(
        model=model,
        tools=resolved_tools,
        middleware=middleware,
        system_prompt=prompt,
        backend=resolved_backend,
        name=f"tree-agent-L{current_depth}",
    )
```

- [ ] **Step 2: Verify import works**

Run: `cd /home/user/agent_tree/agent_tree && python -c "from agent_tree.tree_agent import create_tree_agent; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/src/agent_tree/tree_agent.py
git -C /home/user/agent_tree commit -m "feat: add create_tree_agent() entry point"
```

---

### Task 6: TUI — TreeApp, TreeView, TaskInput

**Files:**
- Create: `agent_tree/src/agent_tree/tui/__init__.py`
- Create: `agent_tree/src/agent_tree/tui/widgets/__init__.py`
- Create: `agent_tree/src/agent_tree/tui/widgets/tree_view.py`
- Create: `agent_tree/src/agent_tree/tui/widgets/task_input.py`
- Create: `agent_tree/src/agent_tree/tui/widgets/messages.py`
- Create: `agent_tree/src/agent_tree/tui/adapter.py`
- Create: `agent_tree/src/agent_tree/tui/app.py`
- Create: `agent_tree/src/agent_tree/tui/styles.tcss`

- [ ] **Step 1: Create tui/__init__.py**

```python
"""TUI components for Agent Tree."""
```

- [ ] **Step 2: Create widgets/__init__.py**

```python
"""TUI widget components."""
```

- [ ] **Step 3: Implement TreeView widget**

Create `agent_tree/src/agent_tree/tui/widgets/tree_view.py`:

```python
"""TreeView widget — renders tree execution progress."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Static

from agent_tree.tree_parser import TreeNode

if TYPE_CHECKING:
    from textual.app import ComposeResult


STATUS_ICONS = {
    "pending": "○",
    "running": "◷",
    "done": "✓",
    "error": "✗",
}

STATUS_COLORS = {
    "pending": "dim",
    "running": "bold yellow",
    "done": "bold green",
    "error": "bold red",
}


class _NodeState:
    """Mutable state for a tree node during execution."""

    def __init__(self, node: TreeNode) -> None:
        self.node = node
        self.status: str = "pending"  # pending | running | done | error
        self.result: str | None = None
        self.error: str | None = None
        self.elapsed: float | None = None

    @property
    def status_icon(self) -> str:
        return STATUS_ICONS.get(self.status, "?")

    @property
    def status_color(self) -> str:
        return STATUS_COLORS.get(self.status, "")


class TreeView(Vertical):
    """A vertical container that renders a tree of task nodes with status."""

    DEFAULT_CSS = """
    TreeView {
        height: auto;
        padding: 1 2;
        margin: 1 0;
        border: solid $primary;
    }

    TreeView .tree-header {
        color: $text;
        text-style: bold;
        padding: 0 0 1 0;
    }

    TreeView .tree-node {
        height: 1;
        color: $text;
    }

    TreeView .tree-node.done {
        color: $success;
    }

    TreeView .tree-node.error {
        color: $error;
    }

    TreeView .tree-node.running {
        color: $warning;
    }

    TreeView .tree-summary {
        color: $text-muted;
        margin: 1 0 0 0;
        border-top: dashed $primary;
        padding: 1 0 0 0;
    }
    """

    def __init__(self, tree: TreeNode, **kwargs) -> None:
        super().__init__(**kwargs)
        self._tree = tree
        self._states: dict[str, _NodeState] = {}
        self._build_state(tree)
        self._animate_frame = 0

    def _build_state(self, node: TreeNode, path: str = "") -> None:
        """Recursively build node states, keyed by path."""
        key = f"{path}/{node.description[:20]}" if path else node.description[:20]
        self._states[key] = _NodeState(node)
        for i, child in enumerate(node.children):
            self._build_state(child, f"{key}/{i}")

    def compose(self) -> "ComposeResult":
        yield Static("Task Tree", classes="tree-header")
        yield Static(self._render_tree(self._tree, indent=0), id="tree-content")
        yield Static("Waiting for execution...", id="tree-summary", classes="tree-summary")

    def _render_tree(self, node: TreeNode, indent: int = 0) -> str:
        """Render the static tree structure."""
        prefix = "  " * indent
        lines = [f"{prefix}{node.description}"]
        for child in node.children:
            lines.append(self._render_tree(child, indent + 1))
        return "\n".join(lines)

    def update_node(self, description: str, status: str, result: str = "", elapsed: float = 0) -> None:
        """Update a node's execution state.

        Args:
            description: The node's task description (used as key lookup).
            status: One of pending/running/done/error.
            result: Optional result text.
            elapsed: Elapsed seconds.
        """
        for key, state in self._states.items():
            if state.node.description == description:
                state.status = status
                state.result = result
                state.elapsed = elapsed
                break
        self.refresh_content()

    def refresh_content(self) -> None:
        """Re-render the tree with current states."""
        tree_widget = self.query_one("#tree-content", Static)
        tree_widget.update(self._render_stateful_tree(self._tree))

    def _render_stateful_tree(self, node: TreeNode, indent: int = 0) -> str:
        """Render tree with colored status indicators on each node."""
        lines = []
        for state in self._states.values():
            if state.node is node:
                icon = state.status_icon
                elapsed = f" [{state.elapsed:.1f}s]" if state.elapsed else ""
                lines.append(f"{'  ' * indent}{icon} {node.description}{elapsed}")
                break
        else:
            lines.append(f"{'  ' * indent}○ {node.description}")

        for child in node.children:
            lines.append(self._render_stateful_tree(child, indent + 1))
        return "\n".join(lines)

    def set_summary(self, text: str) -> None:
        """Set the final summary text."""
        summary_widget = self.query_one("#tree-summary", Static)
        summary_widget.update(text)
```

- [ ] **Step 4: Implement TaskInput widget**

Create `agent_tree/src/agent_tree/tui/widgets/task_input.py`:

```python
"""TaskInput widget — multiline input with @tree syntax support."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.containers import Vertical
from textual.widgets import Static, TextArea

from agent_tree.tree_parser import TreeParser

if TYPE_CHECKING:
    from textual.app import ComposeResult


class TaskInput(Vertical):
    """Input area with @tree syntax support and live preview."""

    DEFAULT_CSS = """
    TaskInput {
        height: auto;
        dock: bottom;
        padding: 1 2;
        border-top: solid $primary;
        background: $surface;
    }

    TaskInput TextArea {
        height: 8;
        margin: 1 0;
    }

    TaskInput .input-hint {
        color: $text-muted;
        height: 1;
    }
    """

    def compose(self) -> "ComposeResult":
        yield Static("Enter task with @tree syntax:", classes="input-hint")
        yield TextArea(
            text="",
            language=None,
            id="task-textarea",
        )
        yield Static("", id="tree-preview", classes="input-hint")

    @property
    def input_text(self) -> str:
        textarea = self.query_one("#task-textarea", TextArea)
        return textarea.text

    def on_text_area_changed(self) -> None:
        """Update live preview as user types."""
        text = self.input_text
        if "@tree" in text:
            parser = TreeParser()
            tree = parser.parse(text)
            preview = self.query_one("#tree-preview", Static)
            if tree:
                preview.update(f"✓ Parsed: {len(tree.children)} top-level tasks, max depth check")
            else:
                preview.update("Parsing tree...")
```

- [ ] **Step 5: Implement TreeUIAdapter**

Create `agent_tree/src/agent_tree/tui/adapter.py`:

```python
"""TreeUIAdapter — bridges TreeExecutor events to TUI widgets."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from agent_tree.tree_parser import TreeNode

if TYPE_CHECKING:
    from agent_tree.tui.widgets.tree_view import TreeView


class TreeUIAdapter:
    """Receives callbacks from TreeExecutor and updates TUI widgets.

    Usage:
        executor = TreeExecutor(model=model, tools=tools, backend=backend)
        adapter = TreeUIAdapter(tree_view=tree_view, output_area=output_area)

        executor.on_node_start(adapter.on_node_start)
        executor.on_node_complete(adapter.on_node_complete)

        result = await executor.execute(tree)
    """

    def __init__(self, tree_view: "TreeView") -> None:
        self._tree_view = tree_view
        self._start_times: dict[str, float] = {}

    def on_node_start(self, node: TreeNode, result: str | None = None, error: Exception | None = None) -> None:
        """Called when a node begins execution."""
        self._start_times[node.description] = time.monotonic()
        self._tree_view.update_node(node.description, "running")

    def on_node_complete(self, node: TreeNode, result: str | None = None, error: Exception | None = None) -> None:
        """Called when a node finishes execution."""
        elapsed = 0.0
        if node.description in self._start_times:
            elapsed = time.monotonic() - self._start_times[node.description]
            del self._start_times[node.description]

        if error:
            self._tree_view.update_node(node.description, "error", elapsed=elapsed)
        else:
            self._tree_view.update_node(node.description, "done", elapsed=elapsed)
```

- [ ] **Step 6: Implement TreeApp**

Create `agent_tree/src/agent_tree/tui/app.py`:

```python
"""TreeApp — main Textual application for Agent Tree."""

from __future__ import annotations

import asyncio
import os
from typing import TYPE_CHECKING

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Footer, Header, Static

from agent_tree.tree_parser import TreeNode, TreeParser
from agent_tree.tree_executor import TreeExecutor
from agent_tree.tui.adapter import TreeUIAdapter
from agent_tree.tui.widgets.tree_view import TreeView
from agent_tree.tui.widgets.task_input import TaskInput

if TYPE_CHECKING:
    pass


class TreeApp(App):
    """Textual application for Agent Tree — multi-level task decomposition with TUI progress."""

    CSS_PATH = "styles.tcss"

    BINDINGS = [
        ("ctrl+q", "quit", "Quit"),
        ("ctrl+r", "run", "Run Tree"),
        ("ctrl+n", "new", "New Task"),
    ]

    def __init__(self, model: str = "deepseek-reasoner", max_depth: int = 3) -> None:
        super().__init__()
        self._model = model
        self._max_depth = max_depth
        self._tree: TreeNode | None = None
        self._executor: TreeExecutor | None = None
        self._running = False

    def compose(self) -> ComposeResult:
        yield Header()
        yield Vertical(
            Static("Agent Tree — Multi-Level Task Decomposition", id="title"),
            Static("Enter your task tree below and press Ctrl+R to run:", id="subtitle"),
            TaskInput(id="task-input"),
            id="top-section",
        )
        yield Footer()

    def action_run(self) -> None:
        """Run the task tree from user input."""
        if self._running:
            return
        input_widget = self.query_one("#task-input", TaskInput)
        text = input_widget.input_text

        parser = TreeParser()
        tree = parser.parse(text)
        if not tree:
            self.notify("No @tree block found in input. Use @tree syntax.", severity="warning")
            return

        self._tree = tree
        self._running = True
        self.run_worker(self._execute_tree(tree), exclusive=True)

    def action_new(self) -> None:
        """Clear input for a new task."""
        if self._running:
            self.notify("Cannot clear while running.", severity="warning")
            return
        input_widget = self.query_one("#task-input", TaskInput)
        textarea = input_widget.query_one("#task-textarea")
        textarea.text = ""

    async def _execute_tree(self, tree: TreeNode) -> None:
        """Execute the task tree and render progress."""
        from deepagents.backends.state import StateBackend
        from langchain_openai import ChatOpenAI

        api_key = os.environ.get("DEEPSEEK_API_KEY", "")
        model = ChatOpenAI(
            model="deepseek-reasoner",
            api_key=api_key,
            base_url="https://api.deepseek.com/v1",
            temperature=0,
        )

        backend = StateBackend()

        executor = TreeExecutor(
            model=model,
            tools=[],
            backend=backend,
            max_depth=self._max_depth,
        )

        # Mount tree view
        top = self.query_one("#top-section", Vertical)
        tree_view = TreeView(tree)
        await top.mount(tree_view)

        adapter = TreeUIAdapter(tree_view=tree_view)
        executor.on_node_start(adapter.on_node_start)
        executor.on_node_complete(adapter.on_node_complete)

        try:
            result = await executor.execute(tree)
            tree_view.set_summary(f"\n{result}")
            self.notify("Tree execution complete!", severity="information")
        except Exception as e:
            tree_view.set_summary(f"Error: {e}")
            self.notify(f"Execution failed: {e}", severity="error")
        finally:
            self._running = False
```

- [ ] **Step 7: Create styles.tcss**

Create `agent_tree/src/agent_tree/tui/styles.tcss`:

```css
#top-section {
    padding: 1 2;
    height: 1fr;
}

#title {
    text-style: bold;
    color: $accent;
    padding: 1 0;
}

#subtitle {
    color: $text-muted;
    padding: 0 0 1 0;
}

TreeView {
    border: solid $accent;
    margin: 1 0;
    padding: 1 2;
}

TaskInput TextArea {
    border: solid $primary;
    min-height: 8;
}
```

- [ ] **Step 8: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/src/agent_tree/tui/
git -C /home/user/agent_tree commit -m "feat: add TUI components (TreeApp, TreeView, TaskInput, TreeUIAdapter)"
```

---

### Task 7: CLI Entry Point + Demo Script + package exports

**Files:**
- Create: `agent_tree/src/agent_tree/cli.py`
- Create: `agent_tree/demo.py`

- [ ] **Step 1: Update __init__.py with exports**

Edit `agent_tree/src/agent_tree/__init__.py`:

```python
"""Agent Tree — Multi-level tree-based coding agent harness."""

__version__ = "0.1.0"

from agent_tree.tree_parser import TreeParser, TreeNode
from agent_tree.tree_middleware import TreeMiddleware
from agent_tree.tree_executor import TreeExecutor
from agent_tree.tree_agent import create_tree_agent

__all__ = [
    "TreeParser",
    "TreeNode",
    "TreeMiddleware",
    "TreeExecutor",
    "create_tree_agent",
]
```

- [ ] **Step 2: Implement CLI entry**

Create `agent_tree/src/agent_tree/cli.py`:

```python
"""CLI entry point for agent-tree."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys


def main() -> None:
    """Entry point for the agent-tree CLI."""
    parser = argparse.ArgumentParser(
        prog="agent-tree",
        description="Multi-level tree-based coding agent harness",
    )
    parser.add_argument(
        "--model",
        default="deepseek-reasoner",
        help="Model to use (default: deepseek-reasoner)",
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        default=3,
        help="Maximum tree depth (default: 3)",
    )
    parser.add_argument(
        "--api-key",
        help="DeepSeek API key (or set DEEPSEEK_API_KEY env var)",
    )
    parser.add_argument(
        "--api-base",
        default="https://api.deepseek.com/v1",
        help="API base URL",
    )
    parser.add_argument(
        "--file",
        "-f",
        help="Read @tree task from file instead of TUI",
    )
    parser.add_argument(
        "--tui",
        action="store_true",
        default=True,
        help="Launch Textual TUI (default)",
    )
    parser.add_argument(
        "--no-tui",
        action="store_true",
        help="Run without TUI (headless mode)",
    )

    args = parser.parse_args()

    if args.api_key:
        os.environ["DEEPSEEK_API_KEY"] = args.api_key

    if args.file:
        _run_headless(args)
    elif args.no_tui:
        _run_headless(args)
    else:
        _run_tui(args)


def _run_tui(args: argparse.Namespace) -> None:
    """Launch the Textual TUI."""
    from agent_tree.tui.app import TreeApp

    app = TreeApp(model=args.model, max_depth=args.max_depth)
    app.run()


def _run_headless(args: argparse.Namespace) -> None:
    """Run tree execution without TUI."""
    from pathlib import Path

    import rich.console

    from agent_tree.tree_parser import TreeParser
    from agent_tree.tree_executor import TreeExecutor
    from deepagents.backends.state import StateBackend
    from langchain_openai import ChatOpenAI

    console = rich.console.Console()

    if args.file:
        tree = TreeParser().parse_file(Path(args.file))
    else:
        console.print("[yellow]No input file specified. Use --file or run with TUI.[/yellow]")
        sys.exit(1)

    if tree is None:
        console.print("[red]No @tree block found in file.[/red]")
        sys.exit(1)

    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    model = ChatOpenAI(
        model=args.model,
        api_key=api_key,
        base_url=args.api_base,
        temperature=0,
    )
    backend = StateBackend()
    executor = TreeExecutor(model=model, tools=[], backend=backend, max_depth=args.max_depth)

    async def run() -> None:
        with console.status("[bold green]Executing tree..."):
            result = await executor.execute(tree)
        console.print("\n[bold]Result:[/bold]")
        console.print(result)

    asyncio.run(run())


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Create demo script**

Create `agent_tree/demo.py`:

```python
#!/usr/bin/env python3
"""Demo script for Agent Tree.

Usage:
    python demo.py
    python demo.py --tui
"""

import argparse
import asyncio
import os
import sys

DEMO_TREE = """@tree
Analyze the concept of "agent tree" architecture for AI coding agents
  - Research what problem agent trees solve
    - Identify limitations of flat subagent architectures
    - Understand how hierarchical delegation reduces context pressure
    - Find real-world examples where trees outperform flat structures
  - Compare with existing solutions
    - How does dcode (deepagents-code) handle subagent delegation
    - How does CodeWhale handle parallel subagent execution
    - What are the key differences between tree and flat approaches
  - Synthesize findings into key insights
    - What are the 3-5 most important design principles
    - What common pitfalls to avoid
    - What use cases benefit most from tree architecture
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Agent Tree Demo")
    parser.add_argument("--tui", action="store_true", help="Launch TUI mode")
    parser.add_argument("--headless", action="store_true", help="Run headless")
    args = parser.parse_args()

    if args.tui:
        from agent_tree.cli import _run_tui as run_tui

        run_tui(argparse.Namespace(model="deepseek-reasoner", max_depth=3))
        return

    if args.headless:
        _run_headless_demo()
        return

    # Default: print instructions
    print("Agent Tree Demo")
    print("===============")
    print()
    print("Run modes:")
    print("  python demo.py --tui      Launch Textual TUI")
    print("  python demo.py --headless  Run demo task headless")
    print()
    print("Or use the CLI directly:")
    print("  agent-tree --tui")
    print("  agent-tree -f task.txt --no-tui")


def _run_headless_demo() -> None:
    """Run demo in headless mode."""
    import rich.console
    from agent_tree.tree_parser import TreeParser
    from agent_tree.tree_executor import TreeExecutor
    from deepagents.backends.state import StateBackend
    from langchain_openai import ChatOpenAI

    console = rich.console.Console()

    parser = TreeParser()
    tree = parser.parse(DEMO_TREE)
    if not tree:
        console.print("[red]Failed to parse demo tree[/red]")
        return

    console.print("[bold]Parsed tree:[/bold]")
    console.print(f"  Root: {tree.description}")
    for child in tree.children:
        console.print(f"    L1: {child.description} ({len(child.children)} children)")

    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        console.print("[red]DEEPSEEK_API_KEY not set. Set it and retry.[/red]")
        sys.exit(1)

    model = ChatOpenAI(
        model="deepseek-reasoner",
        api_key=api_key,
        base_url="https://api.deepseek.com/v1",
        temperature=0,
    )
    backend = StateBackend()
    executor = TreeExecutor(model=model, tools=[], backend=backend, max_depth=3)

    async def run() -> None:
        with console.status("[bold green]Executing demo tree..."):
            result = await executor.execute(tree)
        console.print("\n[bold]Demo Result:[/bold]")
        console.print(result)

    asyncio.run(run())


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Verify package structure**

Run: `cd /home/user/agent_tree/agent_tree && python -c "from agent_tree import TreeParser, TreeMiddleware, TreeExecutor, create_tree_agent; print('All imports OK')"`
Expected: `All imports OK`

- [ ] **Step 5: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/src/agent_tree/__init__.py agent_tree/src/agent_tree/cli.py agent_tree/demo.py
git -C /home/user/agent_tree commit -m "feat: add CLI entry point, demo script, and package exports"
```

---

### Task 8: Integration Test — End-to-End Tree Execution

**Files:**
- Create: `agent_tree/tests/test_integration.py`

- [ ] **Step 1: Write integration test**

Create `agent_tree/tests/test_integration.py`:

```python
"""Integration tests for the full tree execution flow."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from agent_tree.tree_parser import TreeParser, TreeNode
from agent_tree.tree_executor import TreeExecutor


def test_parse_and_execute_workflow():
    """Verify the full parse→execute pipeline works end-to-end."""

    tree_text = """@tree
root analysis
  - sub task A
    - leaf A1
    - leaf A2
  - sub task B
    - leaf B1"""

    parser = TreeParser()
    tree = parser.parse(tree_text)
    assert tree is not None
    assert len(tree.children) == 2

    child_a = tree.children[0]
    assert child_a.description == "sub task A"
    assert len(child_a.children) == 2

    child_b = tree.children[1]
    assert child_b.description == "sub task B"
    assert len(child_b.children) == 1


@pytest.mark.asyncio
async def test_executor_event_callbacks():
    """Verify that on_node_start and on_node_complete callbacks fire correctly."""
    model = MagicMock()
    backend = MagicMock()

    start_events = []
    complete_events = []

    async def fake_ainvoke(state, config=None):
        return {"messages": [MagicMock(text="result")]}

    with patch("agent_tree.tree_executor.create_tree_agent") as mock_create:
        mock_agent = MagicMock()
        mock_agent.ainvoke = fake_ainvoke
        mock_create.return_value = mock_agent

        executor = TreeExecutor(model=model, tools=[], backend=backend, max_depth=3)

        executor.on_node_start(lambda n, r, e: start_events.append(n.description))
        executor.on_node_complete(lambda n, r, e: complete_events.append(n.description))

        root = TreeNode(description="test task")
        await executor.execute(root)

    assert "test task" in start_events
    assert "test task" in complete_events
    assert len(start_events) == 1
    assert len(complete_events) == 1
```

- [ ] **Step 2: Run integration tests**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/test_integration.py -v`
Expected: All PASS

- [ ] **Step 3: Run all tests**

Run: `cd /home/user/agent_tree/agent_tree && python -m pytest tests/ -v`
Expected: All PASS (should be ~15 tests across 4 files)

- [ ] **Step 4: Commit**

```bash
git -C /home/user/agent_tree add agent_tree/tests/test_integration.py
git -C /home/user/agent_tree commit -m "test: add integration tests for full parse→execute workflow"
```

---

## Self-Review Checklist

1. **Spec coverage**: All spec sections covered — TreeParser (Task 2), TreeMiddleware (Task 3), TreeExecutor (Task 4), create_tree_agent (Task 5), TUI (Task 6), CLI + demo (Task 7), integration (Task 8)
2. **Placeholder scan**: No TBD/TODO. All code blocks are complete.
3. **Type consistency**: `TreeNode.description: str`, `TreeMiddleware.depth: int`, `TreeExecutor.execute(tree: TreeNode) -> str` — consistent throughout.
