# -*- coding: utf-8 -*-
"""视觉常量集中地。

2.0 把颜色字面量（"#0b6bff"、"#f7f9fc"…）散在 WinOCR.py 各处，
改一次配色要全文搜索替换，且总有漏网之鱼。
3.0 全部收拢到这里：换肤只改这一个文件。
"""
from __future__ import annotations

# ---- WorkBuddy 品牌配色（浅色主题） ----
ACCENT = "#0b6bff"          # 主强调色
ACCENT_HOVER = "#0a5ce0"
ACCENT_DISABLED = "#c3cad6"

CANVAS_BG = "#f7f9fc"       # 对话区背景
CARD_BG = "#ffffff"
TEXT_MAIN = "#1f2329"
TEXT_MUTED = "#8a94a6"
TEXT_HINT = "#b6bdc9"
BORDER = "#d0d7e2"

USER_BG = ACCENT
USER_FG = "#ffffff"
ASSIST_BG = "#ffffff"
ASSIST_FG = TEXT_MAIN
ASSIST_BORDER = "#d3e0ff"
SYSTEM_BG = "#fff8e1"
SYSTEM_FG = "#8a6d1a"
SYSTEM_BORDER = "#f0e2b0"

BUBBLE = {
    "user": {"bg": USER_BG, "fg": USER_FG, "border": USER_BG},
    "assistant": {"bg": ASSIST_BG, "fg": ASSIST_FG, "border": ASSIST_BORDER},
    "system": {"bg": SYSTEM_BG, "fg": SYSTEM_FG, "border": SYSTEM_BORDER},
}

# ---- 字体 ----
UI_FONT = ("Microsoft YaHei", 10)
UI_FONT_BOLD = ("Microsoft YaHei", 10, "bold")
UI_FONT_SMALL = ("Microsoft YaHei", 8)
TITLE_FONT = ("Microsoft YaHei", 11, "bold")
MONO_FONT = ("Consolas", 10)

# ---- 尺寸 ----
BUBBLE_PAD = 10
BUBBLE_MARGIN = 8
TEXT_AREA_MIN_H = 180       # 原文/译文区最小高度
CHAT_PANEL_MIN_H = 260      # 对话面板最小高度


def accent_button(parent, text, command, **kw):
    """统一风格的主按钮（tk.Button，ttk 无法直接染色）。"""
    import tkinter as tk
    opts = dict(bg=ACCENT, fg="white", activebackground=ACCENT_HOVER,
                activeforeground="white", relief=tk.FLAT, bd=0,
                font=UI_FONT_BOLD, padx=10, cursor="hand2")
    opts.update(kw)
    return tk.Button(parent, text=text, command=command, **opts)


def set_button_enabled(btn, enabled: bool) -> None:
    import tkinter as tk
    try:
        btn.config(state=tk.NORMAL if enabled else tk.DISABLED,
                   bg=ACCENT if enabled else ACCENT_DISABLED,
                   cursor="hand2" if enabled else "arrow")
    except Exception:
        pass
