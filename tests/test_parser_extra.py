"""Extra TreeParser edge cases beyond the basic suite: tabs, CRLF,
4-space indents, deep nesting, empty trees, parse_file, and leading
whitespace before the @tree marker."""
from __future__ import annotations

from pathlib import Path

from agent_tree import TreeParser


def test_tab_indented_children():
    text = "@tree\nroot\n\t- child a\n\t- child b\n"
    tree = TreeParser().parse(text)
    assert len(tree.children) == 2
    assert tree.children[0].description == "child a"


def test_crlf_line_endings():
    text = "@tree\r\nroot\r\n  - a\r\n  - b\r\n"
    tree = TreeParser().parse(text)
    assert tree.description == "root"
    assert [c.description for c in tree.children] == ["a", "b"]


def test_four_space_indent():
    text = "@tree\nroot\n    - a\n        - a1\n    - b\n"
    tree = TreeParser().parse(text)
    assert len(tree.children) == 2
    assert len(tree.children[0].children) == 1
    assert tree.children[0].children[0].description == "a1"


def test_deeply_nested_three_levels():
    text = "@tree\nr\n  - l1\n    - l2\n      - l3\n"
    tree = TreeParser().parse(text)
    node = tree.children[0].children[0].children[0]
    assert node.description == "l3"
    assert node.node_path == (0, 0, 0)
    assert node.depth == 3


def test_only_marker_yields_empty_tree():
    text = "@tree\n"
    tree = TreeParser().parse(text)
    assert tree.description == "(empty tree)"
    assert tree.children == []


def test_marker_after_blank_lines_and_text():
    text = "Some preamble\n\n@tree\nroot\n  - c\n"
    tree = TreeParser().parse(text)
    assert tree.description == "root"
    assert tree.children[0].description == "c"


def test_mixed_dash_and_star_markers():
    text = "@tree\nroot\n  - a\n  * b\n"
    tree = TreeParser().parse(text)
    assert [c.description for c in tree.children] == ["a", "b"]


def test_plain_text_without_marker_is_single_node():
    tree = TreeParser().parse("just a flat task with no tree")
    assert tree.description == "just a flat task with no tree"
    assert tree.children == []


def test_parse_file_reads_and_parses(tmp_path: Path):
    f = tmp_path / "task.txt"
    f.write_text("@tree\nroot\n  - a\n  - b\n", encoding="utf-8")
    tree = TreeParser().parse_file(f)
    assert tree.description == "root"
    assert len(tree.children) == 2


def test_comment_lines_anywhere_ignored():
    text = "@tree\n# leading comment\nroot\n  - a\n  # mid comment\n  - b\n"
    tree = TreeParser().parse(text)
    assert [c.description for c in tree.children] == ["a", "b"]
