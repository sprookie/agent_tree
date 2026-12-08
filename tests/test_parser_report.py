"""P1 解析报告测试：来源识别、缩进告警、规模统计、outline 还原。"""
from __future__ import annotations

from agent_tree import ParseReport, TreeParser


def test_report_flat_source():
    report = TreeParser().parse_report("just a plain task")
    assert report.source == "flat"
    assert report.is_flat
    assert report.node_count == 1
    assert report.max_depth == 0
    assert report.summary() == "single task · not decomposed"


def test_report_explicit_source_and_size():
    report = TreeParser().parse_report("@tree\nroot\n  - a\n    - a1\n  - b\n")
    assert report.source == "explicit"
    assert report.node_count == 4
    assert report.max_depth == 2
    assert report.summary() == "3 levels · 4 nodes"
    assert report.warnings == []


def test_report_autodetects_indented_list_without_marker():
    report = TreeParser().parse_report("Analyse core loop and I/O\n  - core loop\n  - I/O\n")
    assert report.source == "list"
    assert report.tree.description == "Analyse core loop and I/O"
    assert [c.description for c in report.tree.children] == ["core loop", "I/O"]


def test_flat_bullet_list_is_not_treated_as_tree():
    """没有缩进层级信号时保持单任务，避免把普通文本误判成树。"""
    report = TreeParser().parse_report("- a\n- b\n- c\n")
    assert report.source == "flat"


def test_multi_line_prose_stays_flat():
    report = TreeParser().parse_report("first line\nsecond line\n")
    assert report.source == "flat"


def test_odd_indent_produces_warning():
    report = TreeParser().parse_report("@tree\nroot\n  - a\n   - b\n")
    assert any("not a multiple" in w for w in report.warnings)


def test_level_jump_produces_warning():
    report = TreeParser().parse_report("@tree\nroot\n  - a\n      - deep\n")
    assert any("indent one level at a time" in w for w in report.warnings)


def test_no_warning_for_consistent_four_space_indent():
    report = TreeParser().parse_report("@tree\nroot\n    - a\n        - a1\n    - b\n")
    assert report.warnings == []
    assert report.max_depth == 2


def test_outline_round_trip():
    tree = TreeParser().parse("@tree\nroot\n  - a\n    - a1\n  - b\n")
    text = TreeParser.outline(tree)
    assert text.splitlines() == ["root", "- a", "  - a1", "- b"]
    # outline 的输出可以被重新解析回同一结构
    again = TreeParser().parse_report(text)
    assert again.tree.description == "root"
    assert [c.description for c in again.tree.children] == ["a", "b"]


def test_report_is_parse_report_instance():
    assert isinstance(TreeParser().parse_report("x"), ParseReport)
