"""Unit tests for the TreeNode dataclass (currently only exercised via the
parser). Covers defaults, leaf detection, and both traversal helpers."""
from __future__ import annotations

from agent_tree.tree_node import TreeNode


def _sample_tree() -> TreeNode:
    return TreeNode(
        description="root",
        children=[
            TreeNode(description="a", children=[
                TreeNode(description="a1"),
                TreeNode(description="a2"),
            ]),
            TreeNode(description="b"),
        ],
    )


def test_defaults():
    n = TreeNode(description="x")
    assert n.children == []
    assert n.depth == 0
    assert n.node_path == ()


def test_is_leaf():
    root = _sample_tree()
    assert not root.is_leaf()
    assert root.children[0].is_leaf() is False  # "a" has children
    assert root.children[1].is_leaf() is True    # "b" is a leaf
    assert root.children[0].children[0].is_leaf() is True


def test_iter_leaves_returns_only_leaves():
    leaves = _sample_tree().iter_leaves()
    assert [n.description for n in leaves] == ["a1", "a2", "b"]


def test_iter_all_includes_root_and_every_node():
    all_nodes = _sample_tree().iter_all()
    assert [n.description for n in all_nodes] == ["root", "a", "a1", "a2", "b"]


def test_iter_leaves_single_leaf():
    n = TreeNode(description="solo")
    assert n.iter_leaves() == [n]


def test_iter_all_single_node():
    n = TreeNode(description="solo")
    assert n.iter_all() == [n]


def test_node_path_is_explicit_tuple():
    child = TreeNode(description="c", depth=2, node_path=(0, 1))
    assert child.node_path == (0, 1)
    assert child.depth == 2
