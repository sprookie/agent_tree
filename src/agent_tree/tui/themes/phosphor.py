"""Phosphor —— 磷光生长终端主题（新设计的默认主题）。

设计来源：``ref_tui`` 的「磷光生长终端（Phosphor Growth Terminal）」规范：
近黑绿背景 + 五级绿色建立信息层级，直角细线、等宽字体、ASCII 语义，
不使用网页式圆角卡片；像素树既是品牌符号，也是根节点/分支/子任务的视觉隐喻。

角色映射（参考 ``src/theme.ts`` → Textual Theme）：

============  ==========  ============================================
参考角色       色值        Textual 位置
============  ==========  ============================================
background    #050807     ``background``
panel         #080D0A     ``panel``
raised        #0B120D     ``surface``
selected      #102417     ``variables["selected"]`` / ``boost``
border        #1D4B2D     ``variables["border"]``
dim           #53665A     ``variables["muted"]``
text          #A5B9A9     ``foreground``
primary       #53D769     ``primary`` / ``success``
bright        #B7F7BF     ``variables["bright"]`` / ``accent``
warning       #D7C65B     ``warning``
error         #E06C60     ``error``
============  ==========  ============================================
"""

from __future__ import annotations

from textual.theme import Theme

# 像素树调色板：0 号透明 + 树皮 1–4 + 叶片 5–11（与参考 assets/agent-tree-128.json 一致）
PHOSPHOR_TREE_PALETTE: list[str] = [
    "#000000",
    "#102a19",
    "#173e23",
    "#237035",
    "#67d873",
    "#12341e",
    "#1c5b2d",
    "#2b813e",
    "#3fb553",
    "#79db82",
    "#b7f7bf",
    "#d0ffd3",
]

PHOSPHOR = Theme(
    name="phosphor",
    primary="#53d769",
    secondary="#3fb553",
    accent="#b7f7bf",
    warning="#d7c65b",
    error="#e06c60",
    success="#53d769",
    background="#050807",
    surface="#0b120d",
    panel="#080d0a",
    boost="#102417",
    foreground="#a5b9a9",
    dark=True,
    variables={
        # ── 新设计语义角色 ────────────────────────────────────────────
        "muted": "#53665a",
        "bright": "#b7f7bf",
        "selected": "#102417",
        "border": "#1d4b2d",
        "raised": "#0b120d",
        # ── 兼容旧 widgets 的语义变量 ─────────────────────────────────
        "running": "#53d769",
        "delegation": "#53d769",
        "focus-marker": "#b7f7bf",
        "tool-call": "#b7f7bf",
        "thinking": "#53665a",
        "label-tree": "#53d769",
        "label-focus": "#53d769",
        "label-report": "#79db82",
        "label-input": "#b7f7bf",
        "border-subtle": "#1d4b2d",
        # ── 像素树 logo 配色（启动屏 / 空状态） ───────────────────────
        "logo-light": "#b7f7bf",
        "logo-main": "#53d769",
        "logo-dark": "#2b813e",
        "logo-trunk": "#173e23",
        "logo-star": "#d0ffd3",
    },
)
