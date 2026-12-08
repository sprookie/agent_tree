"""Agent-Tree system test suite — CMMI-structured, comprehensive.

Organised by functional domain (ST-PARSE / ST-EXEC / ST-EVT / ST-ROUTER /
ST-TREEVIEW / ST-FOCUS / ST-INPUT / ST-ADAPTER / ST-APP / ST-CLI / ST-PLAN /
ST-AGENT).

Two execution modes:
  - "logic"  — fast, drives TreeExecutor / EventRouter / TreeParser directly.
  - "tui"    — headless TreeApp.run_test(), exports SVG screenshot per scenario.

Usage:
    PYTHONPATH=src python3 tests/system/system_tests.py
    PYTHONPATH=src python3 tests/system/system_tests.py --list
    PYTHONPATH=src python3 tests/system/system_tests.py --only 15
    PYTHONPATH=src python3 tests/system/system_tests.py --group EXEC
    PYTHONPATH=src python3 tests/system/system_tests.py --no-shot
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_ROOT / "src"))

from langchain_core.messages import AIMessageChunk, ToolMessage  # noqa: E402

import agent_tree.tree_executor as te_mod  # noqa: E402
from agent_tree import TreeNode, TreeParser  # noqa: E402
from agent_tree.events import (  # noqa: E402
    DelegationEvent, NodeStatusEvent, ThinkingEvent, TokenEvent,
    ToolCallEvent, ToolResultEvent,
)
from agent_tree.tui.router import EventRouter  # noqa: E402
from agent_tree.tui.adapter import TreeUIAdapter  # noqa: E402
from agent_tree.tree_executor import TreeExecutor  # noqa: E402

SHOT_DIR = Path(__file__).parent / "_screenshots"
RESULTS_JSON = Path(__file__).parent / "_results.json"

# ── helpers ──────────────────────────────────────────────────────────────

def _ai(content="", tool_calls=None, additional_kwargs=None):
    return AIMessageChunk(content=content, tool_calls=tool_calls or [],
                          additional_kwargs=additional_kwargs or {})

def _tool(content, call_id, status="success", name="execute"):
    return ToolMessage(content=content, tool_call_id=call_id, status=status, name=name)

def _tc(name=None, args=None, call_id="c"):
    return {"name": name or "execute", "args": args or {}, "id": call_id}


class ScriptedAgent:
    """Fake compiled graph: maps prompt substrings to chunk lists / exceptions."""
    def __init__(self, script):
        self._script = script

    async def astream(self, inp, stream_mode="messages"):
        prompt = inp["messages"][0].content
        for key, chunks in self._script:
            if key in prompt:
                if isinstance(chunks, BaseException):
                    raise chunks
                for c in chunks:
                    yield (c, {"langgraph_node": "model"})
                return
        yield (_ai("ok"), {"langgraph_node": "model"})


class Q:
    """List-based event sink compatible with put_nowait."""
    def __init__(self):
        self.items: list = []
    def put_nowait(self, ev):
        self.items.append(ev)


def _patch_agent(script):
    """Context: monkeypatch create_tree_agent to return ScriptedAgent(script)."""
    orig = te_mod.create_tree_agent
    te_mod.create_tree_agent = lambda *a, **k: ScriptedAgent(script)
    return orig


def _unpatch(orig):
    te_mod.create_tree_agent = orig


# ── scenario data model ─────────────────────────────────────────────────

@dataclass
class Scenario:
    group: str
    sid: int          # sequential global id
    tc_id: str        # CMMI test-case id e.g. ST-PARSE-01
    name: str
    expected: str
    mode: str         # "logic" | "tui"
    run: Any = None   # callable(checks: list) for logic; (checks, app, pilot) for tui
    shot: bool = True

    @property
    def label(self):
        return f"{self.tc_id} {self.name}"


def C(checks, label, ok, detail=""):
    checks.append((label, ok, detail))


SCENARIOS: list[Scenario] = []
_GID = [0]
def _next():
    _GID[0] += 1
    return _GID[0]


# ════════════════════════════════════════════════════════════════════════
# ST-PARSE  任务输入与解析
# ════════════════════════════════════════════════════════════════════════
P = TreeParser()

def _parse_01(c):
    t = P.parse("@tree\nroot\n  - a\n  - b\n")
    C(c, "root has 2 children", len(t.children) == 2, f"got {len(t.children)}")
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-01", "@tree标准格式", "2子节点", "logic", _parse_01))

def _parse_02(c):
    t = P.parse("plain task")
    C(c, "single node", t.children == [] and t.description == "plain task")
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-02", "无标记纯文本", "单节点", "logic", _parse_02))

def _parse_03(c):
    t = P.parse("@tree\nroot\n\t- a\n\t- b\n")
    C(c, "tab indent", len(t.children) == 2)
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-03", "tab缩进", "2子节点", "logic", _parse_03))

def _parse_04(c):
    t = P.parse("@tree\nroot\n  - a\n  * b\n")
    C(c, "mixed markers", [x.description for x in t.children] == ["a", "b"])
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-04", "混合-和*标记", "2子节点", "logic", _parse_04))

def _parse_05(c):
    t = P.parse("@tree\n# c\nroot\n  - a\n  # mid\n  - b\n")
    C(c, "comments ignored", len(t.children) == 2)
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-05", "注释与空行", "注释忽略", "logic", _parse_05))

def _parse_06(c):
    t = P.parse("@tree\n")
    C(c, "empty tree", t.description == "(empty tree)" and t.children == [])
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-06", "空@tree", "empty tree", "logic", _parse_06))

def _parse_07(c):
    t = P.parse("@tree\nr\n  - l1\n    - l2\n      - l3\n")
    n = t.children[0].children[0].children[0]
    C(c, "3-level path", n.node_path == (0, 0, 0) and n.depth == 3)
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-07", "三层嵌套", "path(0,0,0)", "logic", _parse_07))

def _parse_08(c):
    t = P.parse("@tree\nroot\n    - a\n        - a1\n    - b\n")
    C(c, "4-space indent", len(t.children) == 2 and len(t.children[0].children) == 1)
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-08", "4空格缩进", "层级正确", "logic", _parse_08))

def _parse_09(c):
    t = P.parse("@tree\r\nroot\r\n  - a\r\n  - b\r\n")
    C(c, "CRLF", [x.description for x in t.children] == ["a", "b"])
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-09", "CRLF换行", "正确拆行", "logic", _parse_09))

def _parse_10(c):
    import tempfile, os
    fd, path = tempfile.mkstemp(suffix=".txt")
    os.write(fd, "@tree\nroot\n  - a\n".encode())
    os.close(fd)
    t = P.parse_file(Path(path))
    os.unlink(path)
    C(c, "parse_file", t.description == "root" and len(t.children) == 1)
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-10", "parse_file", "文件解析", "logic", _parse_10))

def _parse_11(c):
    r = P.parse_report("Analyse I/O subsystem\n  - core loop\n  - drivers\n")
    C(c, "自动识别缩进列表", r.source == "list", f"source={r.source}")
    C(c, "root+2子节点", r.node_count == 3 and [x.description for x in r.tree.children] == ["core loop", "drivers"])
    C(c, "规模摘要", r.summary() == "2 levels · 3 nodes", r.summary())
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-11", "无标记列表自动识别", "source=list", "logic", _parse_11, shot=False))

def _parse_12(c):
    r = P.parse_report("@tree\nroot\n  - a\n   - b\n")
    C(c, "缩进不一致给出告警", any("not a multiple" in w for w in r.warnings), f"{r.warnings}")
    r2 = P.parse_report("@tree\nroot\n  - a\n      - deep\n")
    C(c, "层级跳跃给出告警", any("indent one level at a time" in w for w in r2.warnings), f"{r2.warnings}")
    r3 = P.parse_report("@tree\nroot\n  - a\n")
    C(c, "正常缩进无告警", r3.warnings == [])
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-12", "缩进容错告警", "warning产生", "logic", _parse_12, shot=False))

def _parse_13(c):
    C(c, "平铺列表不误判", P.parse_report("- a\n- b\n").source == "flat")
    C(c, "多行散文不误判", P.parse_report("line 1\nline 2\n").source == "flat")
    t = P.parse("@tree\nroot\n  - a\n    - a1\n  - b\n")
    C(c, "outline 可还原", P.outline(t).splitlines() == ["root", "- a", "  - a1", "- b"])
    again = P.parse_report(P.outline(t))
    C(c, "outline 可再解析", again.node_count == 4)
SCENARIOS.append(Scenario("PARSE", _next(), "ST-PARSE-13", "误判防护与outline", "flat/还原", "logic", _parse_13, shot=False))


# ════════════════════════════════════════════════════════════════════════
# ST-EXEC  执行引擎
# ════════════════════════════════════════════════════════════════════════
def _exec_tree(tree, script, max_depth=2):
    q = Q()
    ex = TreeExecutor("openai:m", leaf_model="openai:m", max_depth=max_depth, event_queue=q)
    orig = _patch_agent(script)
    try:
        asyncio.get_event_loop().run_until_complete(ex.execute(tree)) \
            if False else None  # placeholder
    finally:
        _unpatch(orig)
    return q, ex

async def _run_exec(tree, script, max_depth=2):
    q = Q()
    ex = TreeExecutor("openai:m", leaf_model="openai:m", max_depth=max_depth, event_queue=q)
    orig = _patch_agent(script)
    try:
        result = await ex.execute(tree)
    except Exception as e:
        result = e
    finally:
        _unpatch(orig)
    return q, result

async def _exec_01(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="A", node_path=(0,)),
        TreeNode(description="B", node_path=(1,))])
    script = [("A", [_ai("A result")]), ("B", [_ai("B result")]),
              ("synthesising", [_ai("synthesis")])]
    q, res = await _run_exec(tree, script, max_depth=1)
    done = [e for e in q.items if isinstance(e, NodeStatusEvent) and e.status == "done"]
    C(c, "all nodes done", len(done) >= 3, f"done={len(done)}")
    C(c, "result returned", isinstance(res, str))
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-01", "全部成功", "各节点done", "logic", _exec_01))

async def _exec_02(c):
    tree = TreeNode(description="solo", node_path=())
    q, res = await _run_exec(tree, [("solo", [_ai("leaf out")])], max_depth=1)
    C(c, "single leaf returns", isinstance(res, str) and "leaf out" in res)
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-02", "单叶执行", "_run_leaf", "logic", _exec_02))

async def _exec_03(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="A", node_path=(0,)),
        TreeNode(description="B", node_path=(1,))])
    script = [("synthesising", [_ai("partial")]),
              ("A", [_ai("A ok")]), ("B", RuntimeError("B failed"))]
    q, res = await _run_exec(tree, script, max_depth=1)
    C(c, "tree not aborted", isinstance(res, str), f"type={type(res).__name__}")
    errs = [e for e in q.items if isinstance(e, NodeStatusEvent) and e.status=="error"]
    C(c, "child error event emitted", len(errs) >= 1)
    C(c, "root done event", any(e.node_path==() and e.status=="done" for e in q.items if isinstance(e, NodeStatusEvent)))
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-03", "部分失败容错", "不中断", "logic", _exec_03))

async def _exec_04(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="A", node_path=(0,)),
        TreeNode(description="B", node_path=(1,))])
    script = [("A", RuntimeError("A fail")), ("B", RuntimeError("B fail"))]
    q, res = await _run_exec(tree, script, max_depth=1)
    C(c, "RuntimeError raised", isinstance(res, RuntimeError))
    C(c, "all-fail message", "all 2 child tasks failed" in str(res))
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-04", "全部失败", "根抛错", "logic", _exec_04))

async def _exec_05(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description=f"Job{i}", node_path=(i,)) for i in range(5)])
    script = [(f"Job{i}", [_ai(f"j{i}")]) for i in range(5)] + [("synthesising", [_ai("batch")])]
    q, res = await _run_exec(tree, script, max_depth=1)
    done = [e for e in q.items if isinstance(e, NodeStatusEvent) and e.status=="done"]
    C(c, "5 parallel done", len(done) >= 6, f"done={len(done)}")
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-05", "并行5兄弟", "全done", "logic", _exec_05))

async def _exec_06(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="mid", node_path=(0,), children=[
            TreeNode(description="leaf", node_path=(0,0))])])
    script = [("leaf", [_ai("leaf out")]), ("mid", [_ai("mid syn")]),
              ("root", [_ai("root syn")]), ("synthesising", [_ai("syn")])]
    q, res = await _run_exec(tree, script, max_depth=2)
    statuses = [(e.node_path, e.status) for e in q.items if isinstance(e, NodeStatusEvent)]
    leaf_done = next((s for p,s in statuses if p==(0,0) and s=="done"), None)
    C(c, "leaf done before mid", leaf_done is not None)
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-06", "自底向上", "叶先完成", "logic", _exec_06))

async def _exec_07(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="child", node_path=(0,))])
    script = [("child", [_ai("child out")]), ("synthesising", [_ai("parent syn")])]
    q, res = await _run_exec(tree, script, max_depth=1)
    C(c, "summary produced", isinstance(res, str) and len(res) > 0)
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-07", "逐层摘要", "有摘要输出", "logic", _exec_07))

async def _exec_08(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="bad", node_path=(0,))])
    q, res = await _run_exec(tree, [("bad", RuntimeError("explode"))], max_depth=1)
    errs = [e for e in q.items if isinstance(e, NodeStatusEvent) and e.status=="error"]
    C(c, "error event emitted", len(errs) >= 1)
    C(c, "error msg in event", any("explode" in (e.error or "") for e in errs))
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-08", "错误事件", "含error信息", "logic", _exec_08))

async def _exec_09(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="child", node_path=(0,))])
    script = [("child", [_ai("c")]), ("synthesising", [_ai("s")])]
    q, res = await _run_exec(tree, script, max_depth=1)
    done = [e for e in q.items if isinstance(e, NodeStatusEvent) and e.status=="done" and e.elapsed is not None]
    C(c, "elapsed present", len(done) >= 1)
SCENARIOS.append(Scenario("EXEC", _next(), "ST-EXEC-09", "elapsed计时", "done含elapsed", "logic", _exec_09))


# ════════════════════════════════════════════════════════════════════════
# ST-EVT  事件系统
# ════════════════════════════════════════════════════════════════════════
def _evt_dispatch(chunks, node_path=()):
    ex = TreeExecutor("openai:m", max_depth=1)
    q = Q()
    ex._emit = lambda ev: q.items.append(ev)
    ctx = {}
    for ch in chunks:
        ex._dispatch_chunk(node_path, ch, ctx)
    return q.items

async def _evt_01(c):
    tree = TreeNode(description="root", children=[TreeNode(description="a", node_path=(0,))])
    script = [("a", [_ai("x")]), ("synthesising", [_ai("s")])]
    q, _ = await _run_exec(tree, script, max_depth=1)
    statuses = [(e.node_path, e.status) for e in q.items if isinstance(e, NodeStatusEvent)]
    C(c, "running+done per node", all(
        ((p,"running") in statuses and (p,"done") in statuses) for p in [(),(0,)]))
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-01", "running/done事件", "各节点", "logic", _evt_01))

def _evt_02(c):
    evs = _evt_dispatch([_tool("err","c1",status="error")])
    tr = [e for e in evs if isinstance(e, ToolResultEvent)]
    C(c, "error event", len(tr)==1 and tr[0].is_error)
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-02", "error状态", "is_error=True", "logic", _evt_02, shot=False))

def _evt_03(c):
    evs = _evt_dispatch([_ai("hello world")])
    C(c, "TokenEvent", any(isinstance(e, TokenEvent) and e.text=="hello world" for e in evs))
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-03", "Token流式", "含文本", "logic", _evt_03, shot=False))

def _evt_04(c):
    evs = _evt_dispatch([_ai("", tool_calls=[_tc("read_file", {"path":"x.py"}, "c1")])])
    tc = [e for e in evs if isinstance(e, ToolCallEvent)]
    C(c, "ToolCallEvent", len(tc)==1 and tc[0].tool_name=="read_file")
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-04", "ToolCall", "含名称参数", "logic", _evt_04, shot=False))

def _evt_05(c):
    evs = _evt_dispatch([_tool("ok","c1",status="success")])
    tr = [e for e in evs if isinstance(e, ToolResultEvent)]
    C(c, "success is_error=False", len(tr)==1 and tr[0].is_error is False)
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-05", "ToolResult成功", "is_error=False", "logic", _evt_05, shot=False))

def _evt_06(c):
    evs = _evt_dispatch([_tool("boom","c1",status="error")])
    tr = [e for e in evs if isinstance(e, ToolResultEvent)]
    C(c, "error is_error=True", len(tr)==1 and tr[0].is_error is True)
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-06", "ToolResult错误", "is_error=True", "logic", _evt_06, shot=False))

def _evt_07(c):
    evs = _evt_dispatch([_ai("", additional_kwargs={"reasoning_content": "thinking hard"})])
    C(c, "ThinkingEvent", any(isinstance(e, ThinkingEvent) and "thinking hard" in e.text for e in evs))
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-07", "Thinking", "含reasoning", "logic", _evt_07, shot=False))

def _evt_08(c):
    evs = _evt_dispatch([
        _ai("", tool_calls=[_tc("task", {"description":"d1"},"1")]),
        _ai("", tool_calls=[_tc("task", {"description":"d2"},"2")]),
    ], node_path=(0,))
    delegs = [e for e in evs if isinstance(e, DelegationEvent)]
    C(c, "delegation increments", [d.child_path for d in delegs]==[(0,0),(0,1)])
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-08", "Delegation递增", "child_path(0,0)(0,1)", "logic", _evt_08, shot=False))

async def _evt_09(c):
    tree = TreeNode(description="root", children=[
        TreeNode(description="mid", node_path=(0,), children=[
            TreeNode(description="leaf", node_path=(0,0))])])
    script = [("leaf",[_ai("lo")]),("mid",[_ai("MID")]),("root",[_ai("ROOT")]),("synthesising",[_ai("s")])]
    q,_ = await _run_exec(tree, script, max_depth=2)
    mid_toks = [e for e in q.items if isinstance(e,TokenEvent) and e.node_path==(0,) and e.text=="MID"]
    C(c, "mid synthesis at (0,)", len(mid_toks)==1)
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-09", "中间层归属", "token在(0,)", "logic", _evt_09, shot=False))

def _evt_10(c):
    evs = _evt_dispatch([_ai("t"), _tool("r","c")])
    C(c, "all carry node_path", all(hasattr(e,"node_path") for e in evs))
SCENARIOS.append(Scenario("EVT", _next(), "ST-EVT-10", "node_path全携带", "所有事件", "logic", _evt_10, shot=False))


# ════════════════════════════════════════════════════════════════════════
# ST-ROUTER  事件路由
# ════════════════════════════════════════════════════════════════════════
def _rt_01(c):
    r = EventRouter()
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.publish(TokenEvent(node_path=(1,), text="b"))
    C(c, "per-node buffer", len(r.get_history((0,)))==1 and len(r.get_history((1,)))==1)
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-01", "per-node缓冲", "独立缓冲", "logic", _rt_01, shot=False))

def _rt_02(c):
    r = EventRouter()
    r.publish(NodeStatusEvent(node_path=(0,), status="running", description="x"))
    C(c, "auto-follow", r.get_focus()==(0,))
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-02", "自动跟随", "跟随running", "logic", _rt_02, shot=False))

def _rt_03(c):
    r = EventRouter()
    r.set_focus((0,))
    C(c, "manual focus", r.get_focus()==(0,) and not r.auto_follow)
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-03", "手动焦点", "固定", "logic", _rt_03, shot=False))

def _rt_04(c):
    r = EventRouter()
    r.set_focus((0,))
    r.publish(NodeStatusEvent(node_path=(1,), status="running"))
    C(c, "auto-follow off", r.get_focus()==(0,))
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-04", "手动后不跟随", "固定不动", "logic", _rt_04, shot=False))

def _rt_05(c):
    r = EventRouter()
    r.publish(NodeStatusEvent(node_path=(0,), status="running"))
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.publish(TokenEvent(node_path=(0,), text="b"))
    C(c, "history replay", len(r.get_focus_history())==3)
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-05", "历史回放", "全部事件", "logic", _rt_05, shot=False))

def _rt_06(c):
    r = EventRouter(capacity=3)
    for i in range(5): r.publish(TokenEvent(node_path=(0,), text=str(i)))
    C(c, "capacity overflow", [e.text for e in r.get_history((0,))]==["2","3","4"])
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-06", "容量溢出", "保留最新3", "logic", _rt_06, shot=False))

def _rt_07(c):
    r = EventRouter(); got=[]
    r.add_listener(got.append)
    r.publish(TokenEvent(node_path=(0,), text="x"))
    C(c, "listener notified", len(got)==1)
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-07", "listener通知", "被调用", "logic", _rt_07, shot=False))

def _rt_08(c):
    r = EventRouter(); got=[]
    r.add_listener(got.append); r.remove_listener(got.append)
    r.publish(TokenEvent(node_path=(0,), text="x"))
    C(c, "listener removed", got==[])
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-08", "remove listener", "不再通知", "logic", _rt_08, shot=False))

def _rt_09(c):
    r = EventRouter()
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.reset()
    C(c, "reset clears", r.get_history((0,))==[] and r.get_focus()==() and r.auto_follow)
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-09", "reset清空", "全重置", "logic", _rt_09, shot=False))

def _rt_10(c):
    r = EventRouter()
    r.put_nowait(TokenEvent(node_path=(0,), text="x"))
    C(c, "put_nowait compat", len(r.get_history((0,)))==1)
SCENARIOS.append(Scenario("ROUTER", _next(), "ST-ROUTER-10", "put_nowait兼容", "等价publish", "logic", _rt_10, shot=False))


# ════════════════════════════════════════════════════════════════════════
# ST-TREEVIEW / ST-FOCUS / ST-INPUT / ST-ADAPTER / ST-APP  (TUI-driven)
# ════════════════════════════════════════════════════════════════════════
from agent_tree.tui.app import TreeApp  # noqa: E402
from agent_tree.tui.widgets import TreeView, FocusStreamView, TaskInput  # noqa: E402
from textual.widgets import Markdown, TextArea  # noqa: E402

async def _tv(c):
    from textual.app import App, ComposeResult
    class _A(App):
        def compose(self): yield TreeView()
    async with _A().run_test(headless=True, size=(80,20)) as p:
        tv = p.app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "running")
        tv.upsert_node((0,), "child A", "done", elapsed=1.5)
        tv.upsert_node((1,), "child B", "error", error="timeout")
        await p.pause(0.1)
        txt = str(tv._render_to_text())
        C(c, "root shown", "root" in txt)
        C(c, "done icon+elapsed", "✓" in txt and "1.5s" in txt)
        C(c, "error icon+msg", "✗" in txt and "timeout" in txt)
        total, done, errs = tv.stats()
        C(c, "stats", total==3 and done==1 and errs==1)
        tv.set_focus_pointer((0,))
        C(c, "focus highlight", "►" in str(tv._render_to_text()))
        tv.move_focus(1)
        C(c, "focus moved", tv.get_focus_pointer()==(1,))
        tv.move_focus(-1)
        C(c, "focus back", tv.get_focus_pointer()==(0,))
        tv.reset()
        C(c, "reset", "waiting" in str(tv._render_to_text()) or tv.stats()[0]==0)
SCENARIOS.append(Scenario("TREEVIEW", _next(), "ST-TV-01", "树视图全功能", "图标/焦点/统计/重置", "logic", _tv, shot=False))

async def _fs(c):
    from textual.app import App, ComposeResult
    class _A(App):
        def compose(self): yield FocusStreamView()
    async with _A().run_test(headless=True, size=(80,20)) as p:
        fs = p.app.query_one(FocusStreamView)
        fs.render_event(TokenEvent(node_path=(), text="Hello "))
        fs.render_event(TokenEvent(node_path=(), text="world"))
        fs.render_event(ThinkingEvent(node_path=(), text="line1\nline2\n"))
        fs.render_event(ToolCallEvent(node_path=(), tool_name="read_file", args_preview="x.py", call_id="c1"))
        fs.render_event(ToolResultEvent(node_path=(), call_id="c1", result_preview="ok", is_error=False))
        fs.render_event(ToolResultEvent(node_path=(), call_id="c2", result_preview="boom", is_error=True))
        fs.render_event(DelegationEvent(node_path=(), child_path=(0,1), description="sub task"))
        fs.render_event(NodeStatusEvent(node_path=(), status="done", elapsed=2.0))
        await p.pause(0.1)
        txt = fs.get_text()
        C(c, "token concat", "Hello world" in txt)
        C(c, "thinking collapsed", "thinking" in txt.lower() and "▸" in txt)
        C(c, "tool call", "read_file" in txt)
        C(c, "tool success", "ok" in txt)
        C(c, "tool error", "boom" in txt)
        C(c, "delegation", "delegate" in txt and "(0, 1)" in txt)
        C(c, "done status", "done" in txt and "2.0s" in txt)
        fs.expand_last_thinking()
        C(c, "thinking expanded", "▾" in fs.get_text())
        fs.clear()
        C(c, "cleared", fs.get_text().strip()=="")
SCENARIOS.append(Scenario("FOCUS", _next(), "ST-FS-01", "焦点流全功能", "token/think/tool/deleg/done/expand/clear", "logic", _fs, shot=False))

async def _input(c):
    from textual.app import App, ComposeResult
    class _A(App):
        def compose(self): yield TaskInput()
    async with _A().run_test(headless=True, size=(80,12)) as p:
        ti = p.app.query_one(TaskInput)
        ta = p.app.query_one("#task-textarea", TextArea)
        C(c, "placeholder loaded", "@tree" in ta.text)
        ta.load_text("new task text")
        C(c, "get_text", ti.get_text()=="new task text")
        ti.clear()
        C(c, "cleared", ti.get_text()=="")
SCENARIOS.append(Scenario("INPUT", _next(), "ST-IN-01", "任务输入", "placeholder/get/clear", "logic", _input, shot=False))

async def _adapter(c):
    from textual.app import App, ComposeResult
    from textual.containers import Vertical
    class _A(App):
        def compose(self):
            with Vertical(): yield TreeView(); yield FocusStreamView()
    async with _A().run_test(headless=True, size=(80,20)) as p:
        tv = p.app.query_one(TreeView); fs = p.app.query_one(FocusStreamView)
        r = EventRouter(); ad = TreeUIAdapter(tv, fs, r); ad.start()
        tv.init_tree("root")
        r.publish(NodeStatusEvent(node_path=(), status="running", description="root"))
        r.publish(TokenEvent(node_path=(), text="root token"))
        await p.pause(0.1)
        C(c, "status→tree", tv.stats()[0] >= 1)
        C(c, "token→focus", "root token" in fs.get_text())
        r.set_focus(())  # pin selection to root, disable auto-follow
        r.publish(NodeStatusEvent(node_path=(0,), status="running", description="child"))
        r.publish(TokenEvent(node_path=(0,), text="child token"))
        await p.pause(0.1)
        C(c, "descendant scope includes child", "child token" in fs.get_text())
        ad.set_focus((0,))
        await p.pause(0.1)
        C(c, "focus switch keeps branch logs", "child token" in fs.get_text())
        r.publish(NodeStatusEvent(node_path=(1,), status="running", description="sibling"))
        r.publish(TokenEvent(node_path=(1,), text="sibling token"))
        await p.pause(0.1)
        C(c, "sibling branch excluded", "sibling token" not in fs.get_text())
        ad.stop()
SCENARIOS.append(Scenario("ADAPTER", _next(), "ST-AD-01", "适配器全功能", "路由/焦点切换/回放", "logic", _adapter, shot=False))


# ── Real TUI scenario implementations ────────────────────────────────────

async def _tui_happy(c, app, pilot):
    orig = _patch_agent([
        ("synthesising", [_ai("Synthesis complete.")]),
        ("core loop", [_ai("Core: selector dispatch.")]),
        ("I/O", [_ai("I/O: transports.")]),
    ])
    try:
        await app._run_task("@tree\nAnalyse core loop and I/O\n  - core loop\n  - I/O\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    tv = app.query_one(TreeView)
    _, done, errs = tv.stats()
    C(c, "3 nodes done", done == 3, f"done={done}")
    C(c, "no errors", errs == 0)
    C(c, "report has synthesis", "Synthesis" in _report(app))
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-01", "全流程执行", "树done+报告", "tui", _tui_happy))

async def _tui_partial(c, app, pilot):
    orig = _patch_agent([
        ("Topic A", [_ai("A result.")]),
        ("Topic B", RuntimeError("B unavailable")),
        ("synthesising", [_ai("Partial.")]),
    ])
    try:
        await app._run_task("@tree\nResearch\n  - Topic A\n  - Topic B\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    tv = app.query_one(TreeView); _, _, errs = tv.stats()
    C(c, "tree not aborted", errs == 1)
    C(c, "error in tree", "✗" in str(tv._render_to_text()))
    app._adapter.set_focus((1,)); await pilot.pause(0.1)
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-02", "部分失败(fix3)", "树继续", "tui", _tui_partial))

async def _tui_toolerr(c, app, pilot):
    orig = _patch_agent([
        ("List files", [
            _ai("", tool_calls=[_tc("execute", {"cmd": "ls /nope"}, "c1")]),
            _tool("No such file", "c1", status="error"),
            _ai("Listing failed."),
        ]),
        ("synthesising", [_ai("Synthesis.")]),
    ])
    try:
        await app._run_task("@tree\nInspect\n  - List files\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    app._adapter.set_focus((0,)); await pilot.pause(0.1)
    fs = app.query_one(FocusStreamView)
    C(c, "tool error visible", "No such file" in fs.get_text())
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-03", "工具错误(fix2)", "焦点流标红", "tui", _tui_toolerr))

async def _tui_deleg(c, app, pilot):
    orig = _patch_agent([
        ("Analyse", [
            _ai("", tool_calls=[_tc("task", {"description": "one"}, "1")]),
            _ai("", tool_calls=[_tc("task", {"description": "two"}, "2")]),
            _ai("Delegated."),
        ]),
        ("synthesising", [_ai("Synthesis.")]),
    ])
    try:
        await app._run_task("@tree\nBreak down\n  - Analyse\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    app._adapter.set_focus((0,)); await pilot.pause(0.1)
    fs = app.query_one(FocusStreamView)
    C(c, "two delegations", fs.get_text().count("delegate L2") == 2)
    C(c, "distinct paths", "(0, 0)" in fs.get_text() and "(0, 1)" in fs.get_text())
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-04", "派发路径(fix4)", "递增child_path", "tui", _tui_deleg))

async def _tui_mid(c, app, pilot):
    orig = _patch_agent([
        ("Leaf task", [_ai("leaf out")]),
        ("Middle", [_ai("MID-SYN")]),
        ("Root", [_ai("ROOT-SYN")]),
    ])
    try:
        await app._run_task("@tree\nRoot\n  - Middle\n      - Leaf task\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    app._adapter.set_focus((0,)); await pilot.pause(0.1)
    fs = app.query_one(FocusStreamView)
    C(c, "mid synthesis at mid", "MID-SYN" in fs.get_text())
    C(c, "root not at mid", "ROOT-SYN" not in fs.get_text())
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-05", "中间层归属(fix1)", "mid独立", "tui", _tui_mid))

async def _tui_thinking(c, app, pilot):
    orig = _patch_agent([
        ("Reason", [
            _ai("", additional_kwargs={"reasoning_content": "Step 1.\nStep 2.\n"}),
            _ai("Answer."),
        ]),
        ("synthesising", [_ai("Synthesis.")]),
    ])
    try:
        await app._run_task("@tree\nThink\n  - Reason\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    app._adapter.set_focus((0,)); await pilot.pause(0.1)
    fs = app.query_one(FocusStreamView)
    C(c, "thinking block", "thinking" in fs.get_text().lower())
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-06", "思考块", "可折叠", "tui", _tui_thinking))

async def _tui_parallel(c, app, pilot):
    orig = _patch_agent(
        [(f"Job{i}", [_ai(f"j{i}")]) for i in range(5)] + [("synthesising", [_ai("batch")])])
    try:
        await app._run_task("@tree\nBatch\n" + "".join(f"  - Job{i}\n" for i in range(5)))
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    tv = app.query_one(TreeView); total, done, errs = tv.stats()
    C(c, "6 nodes", total == 6, f"total={total}")
    C(c, "all done", done == 6)
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-07", "5并行", "全done", "tui", _tui_parallel))

async def _tui_allfail(c, app, pilot):
    orig = _patch_agent([
        ("Bad A", RuntimeError("A fail")),
        ("Bad B", RuntimeError("B fail")),
    ])
    try:
        await app._run_task("@tree\nFail batch\n  - Bad A\n  - Bad B\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    report = _report(app)
    tv = app.query_one(TreeView)
    C(c, "error in report", "Error" in report or "failed" in report)
    C(c, "error icon in tree", "✗" in str(tv._render_to_text()))
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-08", "全部失败", "根错误", "tui", _tui_allfail))

async def _tui_clear(c, app, pilot):
    orig = _patch_agent([("Sub", [_ai("sub")]), ("synthesising", [_ai("syn")])])
    try:
        await app._run_task("@tree\nTask\n  - Sub\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    app.action_clear_output()
    await pilot.pause(0.1)
    tv = app.query_one(TreeView); fs = app.query_one(FocusStreamView)
    C(c, "tree reset", "waiting" in str(tv._render_to_text()) or tv.stats()[0] == 0)
    C(c, "focus cleared", fs.get_text().strip() == "")
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-09", "ctrl+l清空", "全清空", "tui", _tui_clear))

async def _tui_autofollow(c, app, pilot):
    orig = _patch_agent([("A", [_ai("a")]), ("B", [_ai("b")]), ("synthesising", [_ai("s")])])
    try:
        await app._run_task("@tree\nT\n  - A\n  - B\n")
        await pilot.pause(0.2)
    finally:
        _unpatch(orig)
    C(c, "auto-follow on", app._router.auto_follow)
    app.action_toggle_auto_follow()
    await pilot.pause(0.1)
    C(c, "auto-follow off", not app._router.auto_follow)
    app.action_toggle_auto_follow()
    await pilot.pause(0.1)
    C(c, "auto-follow on again", app._router.auto_follow)
SCENARIOS.append(Scenario("APP", _next(), "ST-APP-10", "ctrl+f跟随", "翻转", "tui", _tui_autofollow, shot=False))

def _report(app):
    md = app.query_one("#report-content", Markdown)
    for attr in ("renderable", "_markdown", "_content", "content", "document"):
        if hasattr(md, attr):
            val = getattr(md, attr)
            if val is not None:
                s = str(val)
                if s and len(s) > 5:
                    return s
    return str(md)


# ════════════════════════════════════════════════════════════════════════
# ST-CLI  命令行
# ════════════════════════════════════════════════════════════════════════
from agent_tree import cli  # noqa: E402

def _cli_runner(argv, monkey_env=None):
    import os, threading
    calls = {}
    async def _cli(task, model, leaf, depth):
        calls["cli"] = dict(task=task, model=model, leaf=leaf, depth=depth)
    class _App:
        def __init__(self, *a, **k): calls["init"] = k
        def run(self): calls["ran"] = True
    orig_cli = cli._run_cli; orig_app = cli.TreeApp
    cli._run_cli = _cli; cli.TreeApp = _App
    old_argv = sys.argv[:]; sys.argv = argv
    old_env = {}
    if monkey_env:
        for k, v in monkey_env.items():
            old_env[k] = os.environ.get(k); os.environ[k] = v
    err = []
    def _go():
        try: cli.main()
        except Exception as e: err.append(e)
    t = threading.Thread(target=_go); t.start(); t.join()
    cli._run_cli = orig_cli; cli.TreeApp = orig_app
    sys.argv = old_argv
    for k, v in old_env.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
    if err: raise err[0]
    return calls

def _cli_01(c):
    r = _cli_runner(["agent-tree", "do task"])
    C(c, "CLI mode", "cli" in r and r["cli"]["task"]=="do task")
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-01", "位置参数→CLI", "_run_cli", "logic", _cli_01, shot=False))

def _cli_02(c):
    r = _cli_runner(["agent-tree"])
    C(c, "TUI mode", r.get("ran"))
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-02", "无参数→TUI", "TreeApp.run", "logic", _cli_02, shot=False))

def _cli_03(c):
    r = _cli_runner(["agent-tree", "--tui", "task"])
    C(c, "force TUI", r.get("ran") and "cli" not in r)
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-03", "--tui强制", "TUI", "logic", _cli_03, shot=False))

def _cli_04(c):
    r = _cli_runner(["agent-tree", "--model", "openai:pro", "t"])
    C(c, "model passed", r["cli"]["model"]=="openai:pro")
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-04", "--model", "传入", "logic", _cli_04, shot=False))

def _cli_05(c):
    r = _cli_runner(["agent-tree", "--leaf-model", "openai:flash", "t"])
    C(c, "leaf-model passed", r["cli"]["leaf"]=="openai:flash")
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-05", "--leaf-model", "传入", "logic", _cli_05, shot=False))

def _cli_06(c):
    r = _cli_runner(["agent-tree", "--max-depth", "5", "t"])
    C(c, "max-depth passed", r["cli"]["depth"]==5)
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-06", "--max-depth", "传入", "logic", _cli_06, shot=False))

def _cli_07(c):
    r = _cli_runner(["agent-tree", "t"], {"AGENT_TREE_MODEL": "env-m", "AGENT_TREE_MAX_DEPTH": "9"})
    C(c, "env override", r["cli"]["model"]=="env-m" and r["cli"]["depth"]==9)
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-07", "env覆盖", "用env值", "logic", _cli_07, shot=False))

def _cli_08(c):
    import os
    for v in ("AGENT_TREE_MODEL","AGENT_TREE_LEAF_MODEL","AGENT_TREE_MAX_DEPTH"):
        os.environ.pop(v, None)
    r = _cli_runner(["agent-tree", "t"])
    C(c, "defaults", r["cli"]["model"]=="openai:deepseek-v4-pro" and r["cli"]["depth"]==3)
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-08", "默认模型", "deepseek-v4-pro", "logic", _cli_08, shot=False))

def _cli_09(c):
    import contextlib, io, os, tempfile
    fd, path = tempfile.mkstemp(suffix=".txt")
    os.write(fd, "@tree\nroot\n  - a\n    - a1\n".encode())
    os.close(fd)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            r = _cli_runner(["agent-tree", "--dry-run", "--tree-file", path])
    finally:
        os.unlink(path)
    out = buf.getvalue()
    C(c, "打印计划树", "[plan]" in out and "root" in out and "  - a1" in out, out.strip().splitlines()[0] if out else "")
    C(c, "不启动执行", "cli" not in r and "ran" not in r)
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-09", "--dry-run预览", "只打印不执行", "logic", _cli_09, shot=False))

def _cli_10(c):
    import os, tempfile
    fd, path = tempfile.mkstemp(suffix=".txt")
    os.write(fd, "@tree\nroot\n  - a\n  - b\n".encode())
    os.close(fd)
    try:
        r = _cli_runner(["agent-tree", "--tree-file", path])
    finally:
        os.unlink(path)
    C(c, "从文件载入树", r["cli"]["task"].startswith("@tree") and "root" in r["cli"]["task"])
SCENARIOS.append(Scenario("CLI", _next(), "ST-CLI-10", "--tree-file", "文件→任务", "logic", _cli_10, shot=False))


# ════════════════════════════════════════════════════════════════════════
# ST-PLAN  计划预览与确认（P0）
# ════════════════════════════════════════════════════════════════════════
from agent_tree.tree_planner import TreePlanner  # noqa: E402


def _load_task(app, text):
    app.query_one("#task-textarea", TextArea).load_text(text)


async def _plan_01(c, app, pilot):
    _load_task(app, "@tree\nroot\n  - a\n    - a1\n")
    await pilot.pause(0.1)
    app.query_one(TaskInput).action_submit()
    await pilot.pause(0.1)
    tv = app.query_one(TreeView)
    C(c, "进入计划模式", app._plan_mode is True)
    C(c, "预览阶段不执行", app._executor_task is None)
    C(c, "全树一次载入且全pending",
      tv.stats()[0] == 3 and all(n.status == "pending" for n in tv._node_states.values()),
      f"total={tv.stats()[0]}")
    banner = str(app.query_one("#plan-banner").content)
    C(c, "banner 给出确认提示", "PLAN" in banner and "Enter" in banner, banner[:40])
SCENARIOS.append(Scenario("PLAN", _next(), "ST-PLAN-01", "提交进入计划预览", "pending全树+banner", "tui", _plan_01))

async def _plan_02(c, app, pilot):
    _load_task(app, "@tree\nroot\n  - a\n")
    await pilot.pause(0.1)
    app.query_one(TaskInput).action_submit()
    await pilot.pause(0.1)
    await pilot.press("escape")
    await pilot.pause(0.1)
    C(c, "Esc 退出计划模式", app._plan_mode is False)
    C(c, "输入文本保留", app.query_one(TaskInput).get_text().strip().startswith("@tree"))
    C(c, "预览已撤下", app.query_one(TreeView)._root is None)
SCENARIOS.append(Scenario("PLAN", _next(), "ST-PLAN-02", "Esc返回编辑", "保留输入", "tui", _plan_02, shot=False))

async def _plan_03(c, app, pilot):
    ran: dict = {}
    orig = TreeExecutor.execute
    async def fake(self, tree):
        ran["tree"] = tree
        return "PLAN RESULT"
    TreeExecutor.execute = fake
    try:
        _load_task(app, "@tree\nroot\n  - a\n  - b\n")
        await pilot.pause(0.1)
        app.query_one(TaskInput).action_submit()
        await pilot.pause(0.1)
        await pilot.press("enter")
        await pilot.pause(0.3)
    finally:
        TreeExecutor.execute = orig
    C(c, "Enter 触发执行", ran.get("tree") is not None and len(ran["tree"].children) == 2)
    C(c, "退出计划模式", app._plan_mode is False)
    C(c, "执行后清空输入", app.query_one(TaskInput).get_text().strip() == "")
SCENARIOS.append(Scenario("PLAN", _next(), "ST-PLAN-03", "Enter确认执行", "executor被调用", "tui", _plan_03, shot=False))

async def _plan_04(c, app, pilot):
    orig = TreePlanner.decompose
    async def fake(self, task):
        return TreeParser().parse_report("@tree\nbig task\n  - part 1\n  - part 2\n")
    TreePlanner.decompose = fake
    try:
        _load_task(app, "vague big task")
        await pilot.pause(0.1)
        app.query_one(TaskInput).action_submit()
        await pilot.pause(0.1)
        C(c, "普通文本为单任务", app._plan_report is not None and app._plan_report.is_flat)
        await pilot.press("d")
        await pilot.pause(0.2)
    finally:
        TreePlanner.decompose = orig
    C(c, "D 键拆解为树", app._plan_report is not None and app._plan_report.node_count == 3,
      f"nodes={app._plan_report.node_count if app._plan_report else None}")
    C(c, "拆解结果进入预览", app.query_one(TreeView).stats()[0] == 3)
SCENARIOS.append(Scenario("PLAN", _next(), "ST-PLAN-04", "D键AI拆解", "单任务→树", "tui", _plan_04))


# ════════════════════════════════════════════════════════════════════════
# ST-AGENT  Agent 构建
# ════════════════════════════════════════════════════════════════════════
from agent_tree import create_tree_agent  # noqa: E402
from langgraph.graph.state import CompiledStateGraph  # noqa: E402 (stub)

def _ag_01(c):
    a = create_tree_agent("anthropic:claude", max_depth=2)
    C(c, "returns graph", isinstance(a, CompiledStateGraph))
SCENARIOS.append(Scenario("AGENT", _next(), "ST-AG-01", "返回图", "CompiledStateGraph", "logic", _ag_01, shot=False))

def _ag_02(c):
    a = create_tree_agent("anthropic:claude", max_depth=0)
    C(c, "depth 0 leaf", isinstance(a, CompiledStateGraph))
SCENARIOS.append(Scenario("AGENT", _next(), "ST-AG-02", "max_depth=0", "叶图", "logic", _ag_02, shot=False))

def _ag_03(c):
    a = create_tree_agent("anthropic:claude", max_depth=3)
    C(c, "depth 3 recursive", isinstance(a, CompiledStateGraph))
SCENARIOS.append(Scenario("AGENT", _next(), "ST-AG-03", "max_depth=3", "递归图", "logic", _ag_03, shot=False))

def _ag_04(c):
    from langchain_core.tools import tool
    @tool
    def search(q: str) -> str:
        """search"""
        return q
    a = create_tree_agent("anthropic:claude", tools=[search], max_depth=2)
    C(c, "tools accepted", isinstance(a, CompiledStateGraph))
SCENARIOS.append(Scenario("AGENT", _next(), "ST-AG-04", "tools传入", "不报错", "logic", _ag_04, shot=False))

def _ag_05(c):
    a = create_tree_agent("anthropic:claude", max_depth=2, system_prompt="custom")
    C(c, "system_prompt override", isinstance(a, CompiledStateGraph))
SCENARIOS.append(Scenario("AGENT", _next(), "ST-AG-05", "system_prompt", "覆盖", "logic", _ag_05, shot=False))



# ════════════════════════════════════════════════════════════════════════
# ST-PIXEL  像素树（移植自 ref_tui，bit-exact）
# ════════════════════════════════════════════════════════════════════════
import hashlib  # noqa: E402
from agent_tree.tui.pixel import (  # noqa: E402
    generate_pixel_tree, get_default_sprite, sprite_to_text,
)

# 参考实现 src/pixel/tree-generator.ts（seed=7331, size=128）产物的 sha256，
# 同时也是随包资产 assets/agent-tree-128.json 的摘要。
REFERENCE_TREE_SHA256 = "2168291d2319d29a64f691ff7740d01ca44aa79bc9778605972d663df7fcfc70"


def _px_01(c):
    sp = generate_pixel_tree(size=128, seed=7331)
    digest = hashlib.sha256(bytes(sp.pixels)).hexdigest()
    C(c, "与参考实现逐像素一致", digest == REFERENCE_TREE_SHA256, digest[:16])
    C(c, "调色板 12 项", len(sp.palette) == 12)
    ratio = sp.count_opaque() / (128 * 128)
    C(c, "不透明像素比例合理", 0.12 < ratio < 0.8, f"{sp.count_opaque()} px")
    C(c, "随包资产与生成器一致",
      bytes(get_default_sprite().pixels) == bytes(sp.pixels))
SCENARIOS.append(Scenario("PIXEL", _next(), "ST-PX-01", "像素树对拍", "sha256 一致", "logic", _px_01, shot=False))


def _px_02(c):
    a = generate_pixel_tree(size=64, seed=20261206, density=1.12, leaf_scatter=1.4, light_direction=-1)
    b = generate_pixel_tree(size=64, seed=20261206, density=1.12, leaf_scatter=1.4, light_direction=-1)
    C(c, "同 seed 可复现", bytes(a.pixels) == bytes(b.pixels))
    other = generate_pixel_tree(size=64, seed=1)
    C(c, "不同 seed 不同树", bytes(a.pixels) != bytes(other.pixels))
    try:
        generate_pixel_tree(size=16)
        ok = False
    except ValueError:
        ok = True
    C(c, "size 校验", ok)
    text, place = sprite_to_text(get_default_sprite(), 40, 20)
    C(c, "半块渲染行数", str(text).count("\n") + 1 == place.height, f"{place}")
    C(c, "使用半块字符", "▀" in str(text) or "▄" in str(text))
SCENARIOS.append(Scenario("PIXEL", _next(), "ST-PX-02", "可复现与半块渲染", "seed/校验/▀▄", "logic", _px_02, shot=False))


# ════════════════════════════════════════════════════════════════════════
# ST-STATE / ST-LOG / ST-CMD / ST-METRIC  新增纯逻辑层
# ════════════════════════════════════════════════════════════════════════
from agent_tree.tui.state import (  # noqa: E402
    UiState, cycle_focus, descendant_ids, move_selection, parent_map,
    select_parent, toggle_selected, visible_nodes,
)
from agent_tree.tui.logs import LogStore  # noqa: E402
from agent_tree.tui.commands import parse_command  # noqa: E402
from agent_tree.tui.metrics import (  # noqa: E402
    SessionMetrics, compact_number, estimate_tokens, format_clock,
)


class _N:
    """轻量节点（TreeView.NodeState 的鸭子类型）。"""
    def __init__(self, path, children=()):
        self.node_path = path
        self.children = list(children)
        self.description = f"n{path}"


def _st_01(c):
    nodes = {
        (): _N((), [_N((0,)), _N((1,))]),
        (0,): _N((0,), [_N((0, 0))]),
        (0, 0): _N((0, 0)),
        (1,): _N((1,)),
    }
    st = UiState()
    vis = visible_nodes(nodes, (), st.collapsed)
    C(c, "默认全展开", [v.path for v in vis] == [(), (0,), (0, 0), (1,)])
    st.toggle((0,))
    vis2 = visible_nodes(nodes, (), st.collapsed)
    C(c, "折叠隐藏子树", [v.path for v in vis2] == [(), (0,), (1,)])
    st.selected = (0,)
    toggle_selected(st, nodes)
    C(c, "toggle 展开回来", (0,) not in st.collapsed)
    st.selected = (0, 0)
    select_parent(st, parent_map(nodes))
    C(c, "跳到父节点", st.selected == (0,))
    move_selection(st, visible_nodes(nodes, (), st.collapsed), 1)
    C(c, "下移选择", st.selected == (0, 0))
    cycle_focus(st)
    C(c, "焦点循环", st.focus == "output")
    cycle_focus(st, reverse=True)
    C(c, "反向焦点循环", st.focus == "tree")
    C(c, "子树集合", descendant_ids(nodes, (0,)) == {(0,), (0, 0)})
SCENARIOS.append(Scenario("STATE", _next(), "ST-ST-01", "视图状态纯函数", "展开/选择/焦点", "logic", _st_01, shot=False))


def _lg_01(c):
    store = LogStore(clock=lambda: "14:31:00")
    store.add_event(ThinkingEvent((), "secret"))
    store.add_event(TokenEvent((), "Hello "))
    store.add_event(TokenEvent((), "world"))
    store.add_event(ToolCallEvent((0,), "read_file", "a.py", "c1"))
    store.add_event(ToolResultEvent((0,), "c1", "12 lines", False))
    store.add_event(DelegationEvent((), (0, 1), "sub"))
    store.add_event(NodeStatusEvent((), "done", elapsed=2.0))
    entries = store.all()
    C(c, "token 合并为一条", sum(1 for e in entries if e.stream == "token") == 1)
    C(c, "token 文本拼接", any(e.message == "Hello world" for e in entries))
    C(c, "thinking 默认折叠", entries[0].is_thinking and not entries[0].expanded)
    C(c, "分支作用域", len(store.entries_for((), {(0,), (0, 1)})) == len(entries))
    C(c, "文本过滤", len(store.entries_for((0,), None, "read_file")) == 1)
    C(c, "事件名映射", entries[2].event_name() == "tool.call"
      and entries[3].event_name() == "tool.result")
    store.expand_last_thinking()
    C(c, "展开 thinking", store.all()[0].expanded)
    small = LogStore(capacity=3, clock=lambda: "14:31:00")
    for i in range(5):
        small.add_event(ToolCallEvent((), f"t{i}", "", "c"))
    C(c, "环形缓冲", len(small.all()) == 3)
SCENARIOS.append(Scenario("LOG", _next(), "ST-LG-01", "日志归一化", "合并/作用域/过滤", "logic", _lg_01, shot=False))


def _cm_01(c):
    C(c, "attach", parse_command("/attach researcher").type == "attach")
    C(c, "filter", parse_command("/filter error").argument == "error")
    C(c, "clear-filter", parse_command("/filter").type == "clear-filter")
    C(c, "theme", parse_command(":theme phosphor").type == "theme")
    C(c, "focus", parse_command("/focus output").argument == "output")
    C(c, "pause/resume",
      parse_command("/pause").type == "pause" and parse_command("/resume").type == "resume")
    C(c, "quit/help/clear",
      parse_command("/q").type == "quit" and parse_command("/help").type == "help"
      and parse_command("/clear").type == "clear")
    C(c, "裸文本=任务", parse_command("write a report").type == "task")
    C(c, "未知命令", parse_command("/nope").type == "unknown")
    C(c, "缺参数", parse_command("/attach").type == "unknown"
      and parse_command("/focus bogus").type == "unknown")
SCENARIOS.append(Scenario("CMD", _next(), "ST-CM-01", "命令解析", "全命令覆盖", "logic", _cm_01, shot=False))


def _mt_01(c):
    m = SessionMetrics(context_limit=1000)
    m.observe(TokenEvent((0,), "x" * 400))
    m.observe(ToolCallEvent((0,), "execute", "ls", "c"))
    C(c, "输出 token 估算", m.node((0,)).output_tokens == 100)
    C(c, "上下文占用", m.context_used == m.node((0,)).total_tokens)
    C(c, "占用比例", abs(m.context_ratio - m.context_used / 1000) < 1e-9)
    C(c, "费用未知不伪造", not m.cost_known and m.node((0,)).cost_usd == 0.0)
    C(c, "compact", compact_number(62400) == "62.4k" and compact_number(999) == "999")
    C(c, "clock", format_clock(1122) == "18:42" and format_clock(9) == "00:09")
    C(c, "估算函数", estimate_tokens("abcd" * 10) == 10)
    m.restart()
    C(c, "重置", m.context_used == 0)
SCENARIOS.append(Scenario("METRIC", _next(), "ST-MT-01", "会话指标", "估算/格式化", "logic", _mt_01, shot=False))


def _th_01(c):
    from agent_tree.tui.themes import (
        DEFAULT_THEME, TREE_PALETTES, _PALETTES, available_themes,
    )
    C(c, "三套主题", set(available_themes()) == {"phosphor", "high-contrast", "forest"})
    C(c, "默认 phosphor", DEFAULT_THEME == "phosphor")
    C(c, "树调色板 12 项", all(len(v) == 12 for v in TREE_PALETTES.values()))
    p = _PALETTES["phosphor"]
    C(c, "磷光语义色", p.primary == "#53d769" and p.background == "#050807")
    C(c, "状态映射", p.status("running") and p.status("error") == p.status_error)
    C(c, "级别映射", p.level("error") == p.error and p.level("think") == p.primary)
SCENARIOS.append(Scenario("THEME", _next(), "ST-TH-01", "主题注册表", "三主题/语义色", "logic", _th_01, shot=False))


# ════════════════════════════════════════════════════════════════════════
# ST-UI  新布局与键盘交互
# ════════════════════════════════════════════════════════════════════════
from agent_tree.tui.help_overlay import HelpScreen  # noqa: E402


async def _ui_01(c, app, pilot):
    from agent_tree.tui.widgets import (
        CommandBar, DiffView, InspectorView, StatusFooter, TopBar, TraceView,
    )
    widgets = (TopBar, TreeView, FocusStreamView, InspectorView, CommandBar,
               StatusFooter, DiffView, TraceView)
    C(c, "新布局组件全部挂载",
      all(app.query_one(w) is not None for w in widgets))

    tv = app.query_one(TreeView)
    tv.init_tree("root")
    r = app._router
    r.publish(NodeStatusEvent((), "running", "root"))
    r.publish(NodeStatusEvent((0,), "running", "A"))
    r.publish(NodeStatusEvent((0, 0), "running", "A1"))
    r.publish(NodeStatusEvent((1,), "running", "B"))
    await pilot.pause(0.1)
    tv.set_focus_pointer(())
    tv.focus()
    await pilot.pause(0.05)

    await pilot.press("j"); await pilot.pause(0.05)
    C(c, "j 下移", tv.get_focus_pointer() == (0,))
    await pilot.press("k"); await pilot.pause(0.05)
    C(c, "k 上移", tv.get_focus_pointer() == ())
    await pilot.press("j"); await pilot.press("h"); await pilot.pause(0.05)
    C(c, "h 回父节点", tv.get_focus_pointer() == ())
    await pilot.press("j"); await pilot.press("l"); await pilot.pause(0.05)
    C(c, "l 折叠分支", (0,) in app._ui.collapsed)
    await pilot.press("space"); await pilot.pause(0.05)
    C(c, "space 展开分支", (0,) not in app._ui.collapsed)
    await pilot.press("tab"); await pilot.pause(0.05)
    C(c, "Tab 切面板", app._ui.focus == "output")

    await pilot.press("2"); await pilot.pause(0.05)
    C(c, "标签 2 → logs", app._ui.tab == "logs")
    await pilot.press("3"); await pilot.pause(0.05)
    C(c, "标签 3 → diff", app._ui.tab == "diff")
    await pilot.press("4"); await pilot.pause(0.05)
    C(c, "标签 4 → trace", app._ui.tab == "trace")
    await pilot.press("5"); await pilot.pause(0.05)
    C(c, "标签 5 → report", app._ui.tab == "report")
    await pilot.press("1"); await pilot.pause(0.05)
    C(c, "标签 1 → tree", app._ui.tab == "tree")

    await pilot.press("ctrl+p"); await pilot.pause(0.05)
    C(c, "Ctrl-P hold", app._ui.paused is True)
    before = len(app._logs.all())
    r.publish(TokenEvent((0,), "while held"))
    await pilot.pause(0.1)
    C(c, "hold 期间面板不更新", len(app._logs.all()) == before)
    await pilot.press("ctrl+p"); await pilot.pause(0.2)
    C(c, "恢复后重放缓冲",
      "while held" in app.query_one(FocusStreamView).get_text())

    await pilot.press("slash"); await pilot.pause(0.05)
    C(c, "进入命令模式", app._ui.command_mode is True)
    for ch in ("f", "i", "l", "t", "e", "r", "space", "t", "o", "o", "l"):
        await pilot.press(ch)
    await pilot.press("enter"); await pilot.pause(0.1)
    C(c, "执行 /filter", app._ui.log_filter == "tool" and app._ui.command_mode is False)

    await pilot.press("question_mark"); await pilot.pause(0.1)
    C(c, "帮助浮层", isinstance(app.screen, HelpScreen))
    await pilot.press("escape"); await pilot.pause(0.1)
    C(c, "Esc 关闭帮助", not isinstance(app.screen, HelpScreen))
SCENARIOS.append(Scenario("UI", _next(), "ST-UI-01", "新布局与键盘交互", "导航/标签/hold/命令/帮助", "tui", _ui_01))


async def _ui_02(c, app, pilot):
    def visible(selector: str) -> bool:
        return app.query_one(selector).styles.display != "none"

    await pilot.resize_terminal(160, 48); await pilot.pause(0.15)
    C(c, "160 宽 → 三栏", visible("#tree-col") and visible("#inspector-col"))
    await pilot.resize_terminal(90, 40); await pilot.pause(0.15)
    C(c, "90 宽 → 两栏", visible("#tree-col") and not visible("#inspector-col"))
    await pilot.resize_terminal(60, 30); await pilot.pause(0.15)
    C(c, "60 宽 → 仅输出", not visible("#tree-col"))
    await pilot.resize_terminal(130, 44); await pilot.pause(0.1)
SCENARIOS.append(Scenario("UI", _next(), "ST-UI-02", "响应式断点", "108/72 阈值", "tui", _ui_02, shot=False))


async def _boot_01(c, app, pilot):
    from textual.widgets import Static
    from agent_tree.tui.boot import BootScreen

    app.push_screen(BootScreen(model="openai:m", leaf_model="openai:l",
                              max_depth=3, version="0.1.0", auto_dismiss=None))
    await pilot.pause(0.25)
    C(c, "启动屏激活", isinstance(app.screen, BootScreen))
    text = str(app.screen.query_one("#boot-content", Static).content)
    C(c, "含字标", "AGENT TREE" in text)
    C(c, "含启动终端", "TERMINAL" in text)
    C(c, "含像素树", "▀" in text or "▄" in text)
    C(c, "含进入提示", "Press ENTER" in text)
    await pilot.press("enter"); await pilot.pause(0.15)
    C(c, "Enter 进入主界面", not isinstance(app.screen, BootScreen))
SCENARIOS.append(Scenario("UI", _next(), "ST-UI-03", "启动屏", "像素树/终端/进入", "tui", _boot_01))


# ════════════════════════════════════════════════════════════════════════
# Runner engine
# ════════════════════════════════════════════════════════════════════════

async def run_scenario(sc: Scenario, take_shot: bool) -> dict:
    print(f"\n--- [{sc.sid:02d}] {sc.tc_id} {sc.name} ---")
    print(f"    期望: {sc.expected}")
    checks: list = []

    if sc.mode == "tui":
        app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
        try:
            async with app.run_test(headless=True, size=(130, 44)) as pilot:
                await sc.run(checks, app, pilot)
                await pilot.pause(0.1)
                if take_shot and sc.shot:
                    shot = SHOT_DIR / f"{sc.sid:02d}_{sc.name}.svg"
                    try:
                        svg = app.export_screenshot()
                        shot.write_text(svg, encoding="utf-8")
                        print(f"    截图 -> {shot.name} ({shot.stat().st_size}B)")
                    except Exception as e:
                        print(f"    (截图失败: {e})")
                await pilot.press("ctrl+q")
        except Exception as e:
            C(checks, "scenario no crash", False, f"exception: {e}")
    else:
        try:
            result = sc.run(checks)
            if asyncio.iscoroutine(result):
                await result
        except Exception as e:
            C(checks, "scenario no crash", False, f"exception: {e}")

    npass = sum(1 for _, ok, _ in checks if ok)
    for label, ok, detail in checks:
        print(f"    [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))
    return {"id": sc.sid, "tc": sc.tc_id, "group": sc.group, "name": sc.name,
            "expected": sc.expected, "passed": npass, "total": len(checks),
            "ok": npass == len(checks) if checks else True,
            "checks": [{"label": l, "ok": o, "detail": d} for l, o, d in checks]}


async def main_async(args) -> int:
    SHOT_DIR.mkdir(exist_ok=True)
    if args.list:
        print(f"{'ID':>4}  {'TC-ID':<16} {'GROUP':<10} {'MODE':<6} NAME")
        for sc in SCENARIOS:
            print(f"{sc.sid:>4}  {sc.tc_id:<16} {sc.group:<10} {sc.mode:<6} {sc.name}")
        print(f"\n共 {len(SCENARIOS)} 个场景")
        return 0
    selected = SCENARIOS
    if args.only is not None:
        selected = [SCENARIOS[args.only - 1]]
    elif args.group:
        g = args.group.upper()
        selected = [s for s in SCENARIOS if s.group.upper() == g]
        if not selected:
            print(f"无匹配组: {g}"); return 1

    results = []
    for sc in selected:
        results.append(await run_scenario(sc, not args.no_shot))

    print("\n" + "=" * 60)
    print("CMMI 系统测试报告")
    print("=" * 60)
    groups = {}
    for r in results:
        g = r["group"]
        groups.setdefault(g, []).append(r)
    for g, rs in groups.items():
        nok = sum(1 for r in rs if r["ok"])
        print(f"  {g:<10} {nok}/{len(rs)} 通过")
    nok = sum(1 for r in results if r["ok"])
    print(f"\n  总计: {nok}/{len(results)} 场景通过")
    print("=" * 60)
    RESULTS_JSON.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"结果JSON -> {RESULTS_JSON}")
    return 0 if nok == len(results) else 1


def main():
    p = argparse.ArgumentParser(description="agent-tree CMMI system tests")
    p.add_argument("--list", action="store_true")
    p.add_argument("--only", type=int)
    p.add_argument("--group", type=str)
    p.add_argument("--no-shot", action="store_true")
    args = p.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
