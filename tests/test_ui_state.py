"""UiState / 视图纯函数测试（参考 core/store.ts + core/tree.ts）。"""
from __future__ import annotations

from agent_tree.tui.state import (
    TABS,
    UiState,
    cycle_focus,
    cycle_tab,
    descendant_ids,
    move_selection,
    node_path_labels,
    parent_map,
    select_parent,
    toggle_selected,
    visible_nodes,
)


class N:
    def __init__(self, path, children=()):
        self.node_path = path
        self.children = list(children)
        self.description = f"node{path}"


def _tree():
    return {
        (): N((), [N((0,)), N((1,))]),
        (0,): N((0,), [N((0, 0))]),
        (0, 0): N((0, 0)),
        (1,): N((1,)),
    }


def test_visible_nodes_default_expanded():
    rows = visible_nodes(_tree(), (), ())
    assert [r.path for r in rows] == [(), (0,), (0, 0), (1,)]
    assert rows[0].prefix == ""
    assert rows[2].is_last is True


def test_visible_nodes_respects_collapsed():
    rows = visible_nodes(_tree(), (), {(0,)})
    assert [r.path for r in rows] == [(), (0,), (1,)]


def test_prefixes_use_box_drawing():
    rows = visible_nodes(_tree(), (), ())
    by_path = {r.path: r for r in rows}
    assert by_path[(0,)].prefix == ""
    assert by_path[(0, 0)].prefix == "│  "


def test_move_selection_clamps():
    state = UiState()
    rows = visible_nodes(_tree(), (), state.collapsed)
    state.selected = ()
    move_selection(state, rows, -1)
    assert state.selected == ()
    move_selection(state, rows, 1)
    assert state.selected == (0,)
    move_selection(state, rows, 99)
    assert state.selected == (1,)


def test_toggle_and_select_parent():
    nodes = _tree()
    state = UiState(selected=(0,))
    toggle_selected(state, nodes)
    assert (0,) in state.collapsed
    toggle_selected(state, nodes)
    assert (0,) not in state.collapsed
    state.selected = (0, 0)
    select_parent(state, parent_map(nodes))
    assert state.selected == (0,)


def test_toggle_leaf_is_noop():
    state = UiState(selected=(1,))
    toggle_selected(state, _tree())
    assert state.collapsed == set()


def test_cycle_focus_and_tab():
    state = UiState()
    cycle_focus(state)
    assert state.focus == "output"
    cycle_focus(state, reverse=True)
    assert state.focus == "tree"
    cycle_focus(state, inspector_visible=False)
    assert state.focus == "output"
    cycle_tab(state)
    assert state.tab == TABS[1]
    cycle_tab(state, reverse=True)
    assert state.tab == TABS[0]


def test_descendant_ids_and_labels():
    nodes = _tree()
    assert descendant_ids(nodes, (0,)) == {(0,), (0, 0)}
    assert node_path_labels(nodes, (0, 0)) == "node() / node(0,) / node(0, 0)"


def test_expand_collapse_all():
    state = UiState()
    state.collapse_all({(0,), (1,)})
    assert state.collapsed == {(0,), (1,)}
    state.expand_all()
    assert state.collapsed == set()
    assert state.is_expanded((0,)) is True
