"""Unit tests for the CLI entry point — argument parsing, env defaults,
and dispatch between one-shot CLI mode and TUI mode.

We never actually run a tree; _run_cli and TreeApp.run are monkeypatched
to record what the CLI decided to invoke.
"""
from __future__ import annotations

import asyncio

import pytest

from agent_tree import cli


def _patch_targets(monkeypatch, *, run_cli=None, app_run=None):
    calls: dict = {}

    async def _cli(task, model, leaf_model, max_depth):
        calls["cli"] = dict(task=task, model=model, leaf_model=leaf_model,
                            max_depth=max_depth)

    class _FakeApp:
        def __init__(self, *a, **kw):
            calls["app_init"] = kw

        def run(self):
            calls["ran"] = "tui"

    if run_cli is not False:
        monkeypatch.setattr(cli, "_run_cli", _cli)
    if app_run is not False:
        monkeypatch.setattr(cli, "TreeApp", _FakeApp)
    return calls


def test_positional_task_runs_cli_mode(monkeypatch):
    calls = _patch_targets(monkeypatch)
    monkeypatch.setattr("sys.argv", ["agent-tree", "do something"])
    cli.main()
    assert calls.get("cli") is not None
    assert calls["cli"]["task"] == "do something"
    assert "ran" not in calls  # TUI not started


def test_no_task_opens_tui(monkeypatch):
    calls = _patch_targets(monkeypatch)
    monkeypatch.setattr("sys.argv", ["agent-tree"])
    cli.main()
    assert calls.get("ran") == "tui"


def test_tui_flag_forces_tui_even_with_task(monkeypatch):
    calls = _patch_targets(monkeypatch)
    monkeypatch.setattr("sys.argv", ["agent-tree", "--tui", "a task"])
    cli.main()
    assert calls.get("ran") == "tui"
    assert "cli" not in calls


def test_explicit_model_and_leaf_model(monkeypatch):
    calls = _patch_targets(monkeypatch)
    monkeypatch.setattr(
        "sys.argv",
        ["agent-tree", "--model", "openai:pro", "--leaf-model", "openai:flash", "t"],
    )
    cli.main()
    assert calls["cli"]["model"] == "openai:pro"
    assert calls["cli"]["leaf_model"] == "openai:flash"


def test_max_depth_override(monkeypatch):
    calls = _patch_targets(monkeypatch)
    monkeypatch.setattr("sys.argv", ["agent-tree", "--max-depth", "5", "t"])
    cli.main()
    assert calls["cli"]["max_depth"] == 5


def test_env_overrides_defaults(monkeypatch):
    calls = _patch_targets(monkeypatch)
    monkeypatch.setenv("AGENT_TREE_MODEL", "env-model")
    monkeypatch.setenv("AGENT_TREE_LEAF_MODEL", "env-leaf")
    monkeypatch.setenv("AGENT_TREE_MAX_DEPTH", "7")
    monkeypatch.setattr("sys.argv", ["agent-tree", "t"])
    cli.main()
    assert calls["cli"]["model"] == "env-model"
    assert calls["cli"]["leaf_model"] == "env-leaf"
    assert calls["cli"]["max_depth"] == 7


def test_cli_default_models_when_no_env(monkeypatch):
    for var in ("AGENT_TREE_MODEL", "AGENT_TREE_LEAF_MODEL", "AGENT_TREE_MAX_DEPTH"):
        monkeypatch.delenv(var, raising=False)
    calls = _patch_targets(monkeypatch)
    monkeypatch.setattr("sys.argv", ["agent-tree", "t"])
    cli.main()
    assert calls["cli"]["model"] == "openai:deepseek-v4-pro"
    assert calls["cli"]["leaf_model"] == "openai:deepseek-v4-flash"
    assert calls["cli"]["max_depth"] == 3


def test_tree_file_loads_task_from_disk(monkeypatch, tmp_path):
    calls = _patch_targets(monkeypatch)
    plan = tmp_path / "plan.txt"
    plan.write_text("@tree\nroot\n  - a\n  - b\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["agent-tree", "--tree-file", str(plan)])
    cli.main()
    assert calls["cli"]["task"].startswith("@tree")
    assert "root" in calls["cli"]["task"]


def test_tree_file_missing_exits(monkeypatch, tmp_path):
    _patch_targets(monkeypatch)
    monkeypatch.setattr(
        "sys.argv", ["agent-tree", "--tree-file", str(tmp_path / "nope.txt")]
    )
    with pytest.raises(SystemExit):
        cli.main()


def test_dry_run_prints_plan_without_executing(monkeypatch, tmp_path, capsys):
    calls = _patch_targets(monkeypatch)
    plan = tmp_path / "plan.txt"
    plan.write_text("@tree\nroot\n  - a\n    - a1\n", encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv", ["agent-tree", "--dry-run", "--tree-file", str(plan)]
    )
    cli.main()
    out = capsys.readouterr().out
    assert "[plan]" in out
    assert "root" in out and "- a" in out and "  - a1" in out
    assert "cli" not in calls and "ran" not in calls


def test_dry_run_plain_text_reports_flat(monkeypatch, capsys):
    _patch_targets(monkeypatch)
    monkeypatch.setattr("sys.argv", ["agent-tree", "--dry-run", "a single task"])
    cli.main()
    out = capsys.readouterr().out
    assert "single task" in out
    assert "plain task" in out


def test_dry_run_without_task_errors(monkeypatch):
    _patch_targets(monkeypatch)
    monkeypatch.setattr("sys.argv", ["agent-tree", "--dry-run"])
    with pytest.raises(SystemExit):
        cli.main()


@pytest.mark.asyncio
async def test_run_cli_prints_result(monkeypatch, capsys):
    """_run_cli drives the executor and prints the final result line."""
    from agent_tree.tree_node import TreeNode
    from agent_tree.tree_executor import TreeExecutor

    async def fake_execute(self, tree):
        return "FINAL OUTPUT"

    monkeypatch.setattr(TreeExecutor, "execute", fake_execute)
    # Silence the event drain loop by giving an immediately-empty queue path
    monkeypatch.setattr("sys.argv", ["agent-tree", "x"])
    await cli._run_cli("x", "openai:m", "openai:leaf", 1)
    out = capsys.readouterr().out
    assert "FINAL OUTPUT" in out
