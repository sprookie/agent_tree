"""Forest — 绿色主题。

设计借鉴（awesome-tui-design 源码级研究）：
- btop：深底 + 绿色健康色 #77ca9b 的克制用法，每面板独立强调色；
- lazygit：面板边框/焦点用主绿，其余保持中性；
- TEMPLATE.md：语义角色调色板 + 中性灰阶。

背景刻意不用绿色——冷调深灰蓝承载内容，绿色只出现在
强调元素（状态、焦点、标签前景）上，形成"灰底绿光"的对比。
"""

from textual.theme import Theme

# 像素树调色板（冷调绿，与磷光主题的树色区分）
FOREST_TREE_PALETTE: list[str] = [
    "#000000",
    "#0f2a1c",
    "#16402a",
    "#1f6a3a",
    "#5fd68a",
    "#113622",
    "#185a32",
    "#238a47",
    "#34b060",
    "#6fdc92",
    "#b6f5cb",
    "#d6ffe4",
]

FOREST = Theme(
    name="forest",
    # --- 语义角色（TEMPLATE.md §2） -------------------------------------
    primary="#4ade80",       # 鲜绿 —— 主强调、关键操作
    secondary="#2dd4bf",     # 青绿 —— 运行中状态、派发
    accent="#a3e635",        # 黄绿 —— 焦点标记、链接
    warning="#fbbf24",       # 琥珀 —— 工具调用、警告
    error="#f87171",         # 柔红 —— 错误
    success="#4ade80",       # 与主绿一致的完成态
    # --- 中性层（背景不用绿色） -------------------------------------------
    background="#10141a",    # 冷调近黑灰
    surface="#161c24",       # 面板底
    panel="#1a212b",         # 抬升面板
    boost="#232c38",         # 分隔线 / 相邻提亮
    foreground="#e6ebf2",    # 正文近白灰
    dark=True,
    # --- 自定义变量（styles.tcss 中以 $xxx 引用） ------------------------
    variables={
        "muted": "#6b7280",          # 弱化文本 / 时间戳
        "bright": "#b6f5cb",         # 高亮文本（选中行 / 标题）
        "selected": "#1a2b22",       # 选中行底色
        "border": "#2f4a3a",         # 面板边框
        "raised": "#1a212b",         # 抬升面板（顶栏 / 底栏）
        "running": "#2dd4bf",        # 运行中图标
        "delegation": "#2dd4bf",     # 子任务派发
        "focus-marker": "#a3e635",   # ► 焦点指针
        "tool-call": "#fbbf24",      # 工具调用箭头
        "thinking": "#6b7280",       # 思考块
        "label-tree": "#4ade80",     # 各面板标签条前景（每面板独立强调色，借鉴 btop）
        "label-focus": "#2dd4bf",
        "label-report": "#86efac",
        "label-input": "#a3e635",
        "border-subtle": "#232c38",  # 面板分隔线
        # --- 像素树 logo 配色（splash / 空状态，分四层模拟光影） ---------
        "logo-light": "#86efac",     # 树冠顶部受光
        "logo-main": "#4ade80",      # 树冠主体
        "logo-dark": "#22c55e",      # 树冠底部背光
        "logo-trunk": "#166534",     # 树干
        "logo-star": "#a3e635",      # 点缀星星
    },
)
