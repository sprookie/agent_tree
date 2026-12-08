"""启动屏兼容入口。

启动屏已重写为 ``boot.BootScreen``（像素树由程序化生成器产出，
见 ``tui/pixel/``）。此处保留 ``SplashScreen`` 名称以兼容既有调用方。
"""

from __future__ import annotations

from .boot import BootScreen

AUTO_DISMISS_S = 2.8

SplashScreen = BootScreen

__all__ = ["BootScreen", "SplashScreen", "AUTO_DISMISS_S"]
