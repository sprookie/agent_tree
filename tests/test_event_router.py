from __future__ import annotations

import pytest

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
)
from agent_tree.tui.router import EventRouter


def test_publish_buffers_per_node():
    r = EventRouter()
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.publish(TokenEvent(node_path=(0,), text="b"))
    r.publish(TokenEvent(node_path=(1,), text="c"))
    buf0 = r.get_history((0,))
    buf1 = r.get_history((1,))
    assert len(buf0) == 2
    assert len(buf1) == 1
    assert buf0[0].text == "a"
    assert buf1[0].text == "c"


def test_auto_follow_focus_on_running():
    r = EventRouter()
    assert r.get_focus() == ()
    r.publish(NodeStatusEvent(node_path=(0,), status="running", description="x"))
    assert r.get_focus() == (0,)
    r.publish(NodeStatusEvent(node_path=(1,), status="running", description="y"))
    assert r.get_focus() == (1,)


def test_auto_follow_off_when_manual_set_focus():
    r = EventRouter()
    r.publish(NodeStatusEvent(node_path=(0,), status="running"))
    r.publish(NodeStatusEvent(node_path=(1,), status="running"))
    assert r.get_focus() == (1,)
    r.set_focus((0,))
    assert r.get_focus() == (0,)
    r.publish(NodeStatusEvent(node_path=(2,), status="running"))
    assert r.get_focus() == (0,)  # stayed, auto_follow off


def test_enable_auto_follow_resumes():
    r = EventRouter()
    r.set_focus((0,))
    r.enable_auto_follow()
    r.publish(NodeStatusEvent(node_path=(5,), status="running"))
    assert r.get_focus() == (5,)


def test_capacity_drops_oldest():
    r = EventRouter(capacity=3)
    for i in range(5):
        r.publish(TokenEvent(node_path=(0,), text=str(i)))
    buf = r.get_history((0,))
    assert len(buf) == 3
    assert [e.text for e in buf] == ["2", "3", "4"]


def test_listener_notified_on_publish():
    r = EventRouter()
    received: list = []
    r.add_listener(received.append)
    r.publish(TokenEvent(node_path=(0,), text="x"))
    assert len(received) == 1
    assert received[0].text == "x"


def test_remove_listener():
    r = EventRouter()
    received: list = []
    r.add_listener(received.append)
    r.remove_listener(received.append)
    r.publish(TokenEvent(node_path=(0,), text="x"))
    assert received == []


def test_get_focus_history_returns_current_focus_buffer():
    r = EventRouter()
    r.publish(NodeStatusEvent(node_path=(0,), status="running"))
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.publish(TokenEvent(node_path=(0,), text="b"))
    # focus is now (0,) via auto-follow
    hist = r.get_focus_history()
    assert len(hist) == 3
    assert hist[0].status == "running"
    assert hist[2].text == "b"


def test_reset_clears_all():
    r = EventRouter()
    r.publish(TokenEvent(node_path=(0,), text="a"))
    r.set_focus((0,))
    r.reset()
    assert r.get_history((0,)) == []
    assert r.get_focus() == ()
    assert r.auto_follow is True


def test_remove_listener_not_registered_is_noop():
    r = EventRouter()
    def cb(ev): pass
    # Should not raise even though never added
    r.remove_listener(cb)
    # Verify normal operation still works
    r.add_listener(cb)
    r.remove_listener(cb)


def test_auto_follow_property_reflects_state():
    r = EventRouter()
    assert r.auto_follow is True
    r.set_focus((0,))
    assert r.auto_follow is False
    r.enable_auto_follow()
    assert r.auto_follow is True
