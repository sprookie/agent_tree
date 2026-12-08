"""命令解析 —— 参考 ``src/core/commands.ts``，纯函数、易测试。

参考实现用 ``/`` 或 ``:`` 前缀进入命令模式；本项目额外支持**裸文本直接作为任务提交**
（命令栏同时是快速任务入口），其余命令与参考保持一致。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

CommandType = Literal[
    "quit",
    "pause",
    "resume",
    "help",
    "clear",
    "clear-filter",
    "filter",
    "theme",
    "focus",
    "attach",
    "task",
    "unknown",
]

PANES = ("tree", "output", "inspector")
_LEADING = re.compile(r"^[/:\s]+")


@dataclass(frozen=True)
class Command:
    type: CommandType
    argument: str = ""
    raw: str = ""


def parse_command(raw: str) -> Command:
    """把命令栏输入解析成 ``Command``。

    - ``/attach researcher``、``:filter error`` → 对应命令
    - 裸文本（无 ``/`` ``:`` 前缀）→ ``task``（快速提交任务）
    - 未知命令 → ``unknown``
    """
    text = raw.strip()
    if not text:
        return Command("unknown", raw=raw)

    bare = not text.startswith(("/", ":"))
    stripped = _LEADING.sub("", text) if not bare else text
    parts = stripped.split()
    head = parts[0].lower() if parts else ""
    argument = " ".join(parts[1:]).strip()

    if bare:
        return Command("task", argument=text, raw=raw)

    match head:
        case "q" | "quit" | "exit":
            return Command("quit", raw=raw)
        case "pause":
            return Command("pause", raw=raw)
        case "resume" | "continue":
            return Command("resume", raw=raw)
        case "help" | "?":
            return Command("help", raw=raw)
        case "clear" | "cls":
            return Command("clear", raw=raw)
        case "attach" | "a":
            if not argument:
                return Command("unknown", raw=raw)
            return Command("attach", argument=argument, raw=raw)
        case "filter" | "f":
            if not argument:
                return Command("clear-filter", raw=raw)
            return Command("filter", argument=argument, raw=raw)
        case "theme":
            if not argument:
                return Command("unknown", raw=raw)
            return Command("theme", argument=argument, raw=raw)
        case "focus":
            if argument not in PANES:
                return Command("unknown", raw=raw)
            return Command("focus", argument=argument, raw=raw)
        case "task" | "t":
            if not argument:
                return Command("unknown", raw=raw)
            return Command("task", argument=argument, raw=raw)
        case _:
            return Command("unknown", raw=raw)
