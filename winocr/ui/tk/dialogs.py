# -*- coding: utf-8 -*-
"""设置对话框：热键 / API 与引擎 / 关于。

2.0 的两个设置窗口各自把值写回不同的 .py 文件（hotkey_settings.py、api_settings.py），
写法是「重新生成一份源码」——既不安全也容易写坏。
3.0 统一：改内存里的 AppConfig → app.apply_config() 一次性生效并落盘 TOML。

3.1（连接抽象）：远程大模型能力（AI 对话 / 大模型翻译 / 云端视觉 OCR）统一走
「连接」——每个平台（智谱 / 混元 / SiliconFlow / 自建 vLLM…）是一个连接，
地址、密钥、模型、限流、采样参数在一个地方定义一次；功能页只选「用哪个连接」。
"""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk

from . import theme
from ...services.hotkey import ACTIONS
from ...services.translate.glm import GlmEngine

_MOD_ORDER = ["ctrl", "alt", "shift", "win"]
_IGNORE_KEYS = {"control_l", "control_r", "alt_l", "alt_r", "shift_l", "shift_r",
                "win_l", "win_r", "super_l", "super_r", "caps_lock", "??"}


def _center(win, parent) -> None:
    win.update_idletasks()
    try:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        w, h = win.winfo_width(), win.winfo_height()
        win.geometry(f"+{px + (pw - w) // 2}+{py + (ph - h) // 3}")
    except Exception:
        pass


def _modal(parent, title: str, size: str) -> tk.Toplevel:
    win = tk.Toplevel(parent)
    win.title(title)
    win.resizable(False, False)
    win.transient(parent)
    win.grab_set()
    return win


# ======================================================================
# 热键设置
# ======================================================================
def open_hotkey_settings(window) -> None:
    app = window.app
    root = window.root
    cfg = app.config.hotkey

    win = _modal(root, "热键设置", "460x360")
    ttk.Label(win, text="点进输入框后直接按组合键即可录制", padding=(12, 10),
              foreground=theme.TEXT_MUTED).pack(anchor=tk.W)

    body = ttk.Frame(win, padding=(12, 0))
    body.pack(fill=tk.BOTH, expand=True)

    entries = {}
    for i, (action, label) in enumerate(ACTIONS.items()):
        ttk.Label(body, text=label + "：").grid(row=i, column=0, sticky=tk.W, pady=5)
        var = tk.StringVar(value=getattr(cfg, action, ""))
        ent = ttk.Entry(body, textvariable=var, width=26)
        ent.grid(row=i, column=1, sticky=tk.W, pady=5, padx=(6, 6))
        ent.bind("<KeyPress>", lambda e, v=var: _record_key(e, v))
        ttk.Button(body, text="清除", width=5,
                   command=lambda v=var: v.set("")).grid(row=i, column=2)
        entries[action] = var

    enabled = tk.BooleanVar(value=cfg.enabled)
    ttk.Checkbutton(body, text="启用全局热键（关闭后仅窗口内快捷键可用）",
                    variable=enabled).grid(row=len(ACTIONS), column=0, columnspan=3,
                                           sticky=tk.W, pady=(10, 0))

    status = ttk.Label(win, text=_hotkey_status(app), foreground=theme.TEXT_MUTED,
                       padding=(12, 4), wraplength=430, justify=tk.LEFT)
    status.pack(fill=tk.X)

    def _save():
        seen = {}
        for action, var in entries.items():
            combo = var.get().strip().lower()
            if combo and combo in seen:
                messagebox.showwarning(
                    "热键冲突",
                    f"「{ACTIONS[action]}」与「{ACTIONS[seen[combo]]}」都用了 {combo}",
                    parent=win)
                return
            if combo:
                seen[combo] = action
            setattr(cfg, action, combo)
        cfg.enabled = enabled.get()
        app.apply_config()
        ok = app.hotkeys.reload() if app.hotkeys else False
        window.set_status(("热键已更新 — " if ok else "热键已保存（") +
                          app.hotkeys.summary() + ("" if ok else "）"))
        win.destroy()

    def _restore():
        from ...core.config import HotkeyConfig
        d = HotkeyConfig()
        for action, var in entries.items():
            var.set(getattr(d, action))
        enabled.set(d.enabled)

    bar = ttk.Frame(win, padding=(12, 8))
    bar.pack(fill=tk.X, side=tk.BOTTOM)
    theme.accent_button(bar, "保存并生效", _save).pack(side=tk.RIGHT)
    ttk.Button(bar, text="取消", command=win.destroy).pack(side=tk.RIGHT, padx=6)
    ttk.Button(bar, text="恢复默认", command=_restore).pack(side=tk.LEFT)

    _center(win, root)


def _record_key(event, var) -> str:
    key = event.keysym.lower()
    if key in _IGNORE_KEYS:
        return "break"
    mods = []
    if event.state & 0x4:
        mods.append("ctrl")
    if event.state & 0x20000 or event.state & 0x8:
        mods.append("alt")
    if event.state & 0x1:
        mods.append("shift")
    mods.sort(key=_MOD_ORDER.index)
    name = {"escape": "esc", "return": "enter", "prior": "page up",
            "next": "page down"}.get(key, key)
    var.set("+".join(mods + [name]))
    return "break"


def _hotkey_status(app) -> str:
    if app.hotkeys is None:
        return ""
    if app.hotkeys.errors:
        return "⚠ " + "；".join(app.hotkeys.errors[:2])
    return "当前生效：" + app.hotkeys.summary()


# ======================================================================
# API 与引擎设置（连接抽象版）
# ======================================================================
def open_api_settings(window) -> None:
    """API 与引擎设置 — 连接抽象版。

    远程大模型能力（AI 对话 / 大模型翻译 / 云端视觉 OCR）统一走「连接」：
    每个平台（智谱 / 混元 / SiliconFlow / 自建 vLLM…）是一个连接，
    地址、密钥、模型、限流、采样参数在一个地方定义一次；
    功能页（翻译 / OCR）只选「用哪个连接」，不再各自散落字段。
    """
    app = window.app
    root = window.root
    cfg = app.config
    api = cfg.api

    win = _modal(root, "API 与引擎设置", "640x820")
    nb = ttk.Notebook(win)
    nb.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

    from tkinter import simpledialog

    NEW_LABEL = "＋ 新建连接…"
    FOLLOW_LABEL = "跟随 AI 文本连接"
    CLOSED_LABEL = "关闭（仅本地 OCR）"

    def _names() -> list:
        return list(api.connections.keys())

    # ---------------- 连接编辑区变量 ----------------
    conn_sel = tk.StringVar()
    conn_vars = {
        "base_url": tk.StringVar(), "api_key": tk.StringVar(),
        "text_model": tk.StringVar(), "vision_model": tk.StringVar(),
        "temperature": tk.StringVar(), "top_p": tk.StringVar(),
        "max_output_tokens": tk.StringVar(), "max_context_tokens": tk.StringVar(),
        "max_turns": tk.StringVar(), "timeout": tk.StringVar(),
        "retry_attempts": tk.StringVar(), "retry_backoff": tk.StringVar(),
    }

    def _load_conn(name: str) -> None:
        conn = api.get(name)
        if conn is None:
            return
        conn_vars["base_url"].set(conn.base_url)
        conn_vars["api_key"].set(conn.api_key)
        conn_vars["text_model"].set(conn.text_model)
        conn_vars["vision_model"].set(conn.vision_model)
        conn_vars["temperature"].set(str(conn.temperature))
        conn_vars["top_p"].set(str(conn.top_p))
        conn_vars["max_output_tokens"].set(str(conn.max_output_tokens))
        conn_vars["max_context_tokens"].set(str(conn.max_context_tokens))
        conn_vars["max_turns"].set(str(conn.max_turns))
        conn_vars["timeout"].set(str(conn.timeout))
        conn_vars["retry_attempts"].set(str(conn.retry_attempts))
        conn_vars["retry_backoff"].set(str(conn.retry_backoff))

    def _store_conn(name: str) -> None:
        """把编辑区写回连接；数字解析失败抛 ValueError。"""
        conn = api.ensure(name)
        conn.base_url = conn_vars["base_url"].get().strip()
        conn.api_key = conn_vars["api_key"].get().strip()
        conn.text_model = conn_vars["text_model"].get().strip()
        conn.vision_model = conn_vars["vision_model"].get().strip()
        conn.temperature = float(conn_vars["temperature"].get() or 0.7)
        conn.top_p = float(conn_vars["top_p"].get() or 0.9)
        conn.max_output_tokens = int(conn_vars["max_output_tokens"].get() or 2048)
        conn.max_context_tokens = int(conn_vars["max_context_tokens"].get() or 32768)
        conn.max_turns = int(conn_vars["max_turns"].get() or 12)
        conn.timeout = int(conn_vars["timeout"].get() or 60)
        conn.retry_attempts = int(conn_vars["retry_attempts"].get() or 3)
        conn.retry_backoff = float(conn_vars["retry_backoff"].get() or 1.5)

    # ================= 页签 1：AI / 密钥（连接编辑） =================
    p1 = ttk.Frame(nb, padding=12)
    nb.add(p1, text="AI / 密钥")

    ttk.Label(p1, text="连接（一个平台一条；AI 对话 / 翻译 / 云端 OCR 都从这里选）"
              ).grid(row=0, column=0, columnspan=4, sticky=tk.W)
    conn_cb = ttk.Combobox(p1, textvariable=conn_sel, state="readonly", width=30)
    conn_cb.grid(row=1, column=0, sticky=tk.W, pady=(2, 4))
    conn_cb.bind("<<ComboboxSelected>>", lambda *_: _select_conn())
    ttk.Button(p1, text="删除", width=5, command=lambda: _del_conn()
               ).grid(row=1, column=2, sticky=tk.W, padx=(6, 0))
    ttk.Label(p1, text="密钥只保存在本机配置文件。",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL
              ).grid(row=1, column=3, sticky=tk.W, padx=(8, 0))

    ttk.Separator(p1, orient=tk.HORIZONTAL).grid(row=2, column=0, columnspan=4,
                                                 sticky=tk.EW, pady=8)

    ttk.Label(p1, text="Base URL（留空 = 平台官方默认）"
              ).grid(row=3, column=0, columnspan=4, sticky=tk.W)
    ttk.Entry(p1, textvariable=conn_vars["base_url"], width=52
              ).grid(row=4, column=0, columnspan=4, sticky=tk.W, pady=(2, 0))
    ttk.Label(p1, text="例：https://open.bigmodel.cn/api/paas/v4/chat/completions\n"
                       "    https://api.siliconflow.cn/v1/chat/completions",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL, justify=tk.LEFT
              ).grid(row=5, column=0, columnspan=4, sticky=tk.W, pady=(2, 0))

    ttk.Label(p1, text="API Key").grid(row=6, column=0, sticky=tk.W, pady=(8, 0))
    e_key = ttk.Entry(p1, textvariable=conn_vars["api_key"], width=42, show="•")
    e_key.grid(row=7, column=0, columnspan=2, sticky=tk.W)
    show_key = tk.BooleanVar(value=False)
    ttk.Checkbutton(p1, text="显示", variable=show_key,
                    command=lambda: e_key.config(show="" if show_key.get() else "•")
                    ).grid(row=7, column=2, sticky=tk.W, padx=(6, 0))

    ttk.Label(p1, text="文本模型（AI 对话 / 大模型翻译用）"
              ).grid(row=8, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Entry(p1, textvariable=conn_vars["text_model"], width=30
              ).grid(row=9, column=0, sticky=tk.W)
    ttk.Label(p1, text="例：glm-4-flash / Qwen/Qwen2.5-Coder-7B-Instruct",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL
              ).grid(row=9, column=1, columnspan=3, sticky=tk.W, padx=(8, 0))

    ttk.Label(p1, text="视觉模型（AI 带图对话 / 云端 OCR 用，留空跟随文本模型）"
              ).grid(row=10, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Entry(p1, textvariable=conn_vars["vision_model"], width=30
              ).grid(row=11, column=0, sticky=tk.W)
    ttk.Label(p1, text="例：glm-4v-flash / GLM-4.1V-9B-Thinking",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL
              ).grid(row=11, column=1, columnspan=3, sticky=tk.W, padx=(8, 0))

    lf_samp = ttk.LabelFrame(p1, text="采样参数", padding=8)
    lf_samp.grid(row=12, column=0, columnspan=4, sticky=tk.EW, pady=(10, 0))
    ttk.Label(lf_samp, text="Temperature").grid(row=0, column=0, sticky=tk.W)
    ttk.Entry(lf_samp, textvariable=conn_vars["temperature"], width=8
              ).grid(row=0, column=1, sticky=tk.W, padx=(6, 16))
    ttk.Label(lf_samp, text="Top P").grid(row=0, column=2, sticky=tk.W)
    ttk.Entry(lf_samp, textvariable=conn_vars["top_p"], width=8
              ).grid(row=0, column=3, sticky=tk.W, padx=(6, 0))

    lf_lim = ttk.LabelFrame(p1, text="限流 / 上下文保护（AI 对话）", padding=8)
    lf_lim.grid(row=13, column=0, columnspan=4, sticky=tk.EW, pady=(8, 0))

    def _lim_row(parent, r, label, var, note=""):
        ttk.Label(parent, text=label).grid(row=r, column=0, sticky=tk.W, pady=(4, 0))
        ttk.Entry(parent, textvariable=var, width=8).grid(row=r, column=1,
                                                          sticky=tk.W, padx=(6, 0))
        if note:
            ttk.Label(parent, text=note, foreground=theme.TEXT_MUTED,
                      font=theme.UI_FONT_SMALL).grid(row=r, column=2, sticky=tk.W,
                                                     padx=(10, 0))

    _lim_row(lf_lim, 0, "上下文窗口上限 (token)", conn_vars["max_context_tokens"],
             "超长自动裁剪历史")
    _lim_row(lf_lim, 1, "每轮最大输出 (token)", conn_vars["max_output_tokens"])
    _lim_row(lf_lim, 2, "最大对话轮次", conn_vars["max_turns"], "超出只保留最近 N 轮")
    _lim_row(lf_lim, 3, "请求超时 (秒)", conn_vars["timeout"])
    _lim_row(lf_lim, 4, "429 重试次数", conn_vars["retry_attempts"])
    _lim_row(lf_lim, 5, "重试退避基数 (秒)", conn_vars["retry_backoff"], "指数增长")

    lf_ref = ttk.LabelFrame(p1, text="AI 对话用哪个连接", padding=8)
    lf_ref.grid(row=14, column=0, columnspan=4, sticky=tk.EW, pady=(8, 0))
    ai_text_v = tk.StringVar()
    ai_text_cb = ttk.Combobox(lf_ref, textvariable=ai_text_v, state="readonly", width=26)
    ai_text_cb.grid(row=0, column=0, sticky=tk.W)
    ttk.Label(lf_ref, text="文本对话", foreground=theme.TEXT_MUTED,
              font=theme.UI_FONT_SMALL).grid(row=0, column=1, sticky=tk.W, padx=(8, 0))
    ai_vision_v = tk.StringVar()
    ai_vision_cb = ttk.Combobox(lf_ref, textvariable=ai_vision_v, state="readonly",
                                width=26)
    ai_vision_cb.grid(row=1, column=0, sticky=tk.W, pady=(6, 0))
    ttk.Label(lf_ref, text="带图对话（缺字段自动继承文本连接）",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL
              ).grid(row=1, column=1, sticky=tk.W, padx=(8, 0))

    test_lbl = ttk.Label(p1, text="", foreground=theme.TEXT_MUTED, wraplength=520,
                         justify=tk.LEFT)
    test_lbl.grid(row=15, column=0, columnspan=4, sticky=tk.W, pady=(6, 0))
    ttk.Button(p1, text="测试文本连接", command=lambda: _test_ai(
        app, conn_vars["api_key"].get(), conn_vars["base_url"].get(),
        conn_vars["text_model"].get(), conn_vars["vision_model"].get(),
        "", "", "text", test_lbl)
               ).grid(row=16, column=0, sticky=tk.W, pady=(4, 0))
    ttk.Button(p1, text="测试视觉连接", command=lambda: _test_ai(
        app, conn_vars["api_key"].get(), conn_vars["base_url"].get(),
        conn_vars["text_model"].get(), conn_vars["vision_model"].get(),
        "", "", "vision", test_lbl)
               ).grid(row=16, column=1, sticky=tk.W, pady=(4, 0))

    # ================= 页签 2：翻译 =================
    p2 = ttk.Frame(nb, padding=12)
    nb.add(p2, text="翻译")

    disp = app.services.get("translate")
    engines = ["auto"] + list(disp.engines.keys()) if disp else ["auto"]
    labels = {"auto": "auto — 自动回退链"}
    if disp:
        for n in disp.engines:
            mark = "" if n in disp.available_engines() else "（不可用）"
            labels[n] = f"{n} — {disp.engine_display(n)}{mark}"

    ttk.Label(p2, text="翻译引擎").grid(row=0, column=0, sticky=tk.W)
    eng = tk.StringVar(value=labels.get(cfg.translate.engine, cfg.translate.engine))
    ttk.Combobox(p2, textvariable=eng, state="readonly", width=38,
                 values=[labels[n] for n in engines]).grid(row=1, column=0,
                                                           sticky=tk.W, pady=(2, 10))

    from ...core.types import Lang
    lang_codes = [l.value for l in Lang]
    ttk.Label(p2, text="默认译向").grid(row=2, column=0, sticky=tk.W)
    tgt = tk.StringVar(value=f"{cfg.translate.target} — {Lang.label(cfg.translate.target)}")
    ttk.Combobox(p2, textvariable=tgt, state="readonly", width=38,
                 values=[f"{c} — {Lang.label(c)}" for c in lang_codes]
                 ).grid(row=3, column=0, sticky=tk.W, pady=(2, 10))

    auto_t = tk.BooleanVar(value=cfg.translate.auto_translate)
    ttk.Checkbutton(p2, text="识别完成后自动翻译", variable=auto_t
                    ).grid(row=4, column=0, sticky=tk.W)

    ttk.Label(p2, text="回退顺序（auto 模式下从左到右依次尝试）",
              foreground=theme.TEXT_MUTED).grid(row=5, column=0, sticky=tk.W, pady=(14, 2))
    order = tk.StringVar(value=", ".join(cfg.translate.fallback_order))
    ttk.Entry(p2, textvariable=order, width=42).grid(row=6, column=0, sticky=tk.W)
    ttk.Label(p2, text=f"可用引擎：{', '.join(disp.available_engines()) if disp else '无'}",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL
              ).grid(row=7, column=0, sticky=tk.W, pady=(6, 0))

    ttk.Separator(p2, orient=tk.HORIZONTAL).grid(row=8, column=0, sticky=tk.EW, pady=12)
    ttk.Label(p2, text="大模型翻译（glm 引擎）用哪个连接 — 想让对话用强模型、"
                       "翻译用快模型时，在这里单独指定即可",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL, wraplength=480,
              justify=tk.LEFT).grid(row=9, column=0, sticky=tk.W, pady=(0, 6))
    tr_conn_v = tk.StringVar()
    tr_conn_cb = ttk.Combobox(p2, textvariable=tr_conn_v, state="readonly", width=38)
    tr_conn_cb.grid(row=10, column=0, sticky=tk.W)

    tr_out = tk.StringVar(value=str(cfg.translate.llm_max_output_tokens))
    tr_ret = tk.StringVar(value=str(cfg.translate.llm_retry_attempts))
    tr_back = tk.StringVar(value=str(cfg.translate.llm_retry_backoff))
    ttk.Label(p2, text="每轮最大输出 (token)").grid(row=11, column=0, sticky=tk.W,
                                                    pady=(10, 0))
    ttk.Entry(p2, textvariable=tr_out, width=10).grid(row=12, column=0, sticky=tk.W,
                                                       pady=(2, 0))
    ttk.Label(p2, text="429 重试次数").grid(row=13, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Entry(p2, textvariable=tr_ret, width=10).grid(row=14, column=0, sticky=tk.W,
                                                       pady=(2, 0))
    ttk.Label(p2, text="重试退避基数 (秒)").grid(row=15, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Entry(p2, textvariable=tr_back, width=10).grid(row=16, column=0, sticky=tk.W,
                                                        pady=(2, 0))

    trans_test_lbl = ttk.Label(p2, text="", foreground=theme.TEXT_MUTED,
                               font=theme.UI_FONT_SMALL, wraplength=500, justify=tk.LEFT)
    trans_test_lbl.grid(row=17, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Button(p2, text="测试翻译连接",
               command=lambda: _test_translate(app, "", "", "", trans_test_lbl)
               ).grid(row=18, column=0, sticky=tk.W, pady=(6, 0))

    eff_lbl = ttk.Label(p2, text="", foreground=theme.TEXT_MUTED,
                        font=theme.UI_FONT_SMALL, wraplength=500, justify=tk.LEFT)
    eff_lbl.grid(row=19, column=0, sticky=tk.W, pady=(8, 0))

    # ================= 页签 3：OCR / 界面 =================
    p3 = ttk.Frame(nb, padding=12)
    nb.add(p3, text="OCR / 界面")

    o = cfg.ocr
    ttk.Label(p3, text="OCR 引擎").grid(row=0, column=0, sticky=tk.W)
    ocr_eng = tk.StringVar(value=o.engine)
    ttk.Combobox(p3, textvariable=ocr_eng, state="readonly", width=38,
                 values=["rapidocr", "vision_ocr"]).grid(row=1, column=0,
                                                          sticky=tk.W, pady=(2, 10))

    ttk.Label(p3, text="本地 RapidOCR 设置",
              font=theme.UI_FONT_BOLD).grid(row=2, column=0, sticky=tk.W, pady=(4, 2))
    ttk.Label(p3, text="模型档位（越大越准也越慢）").grid(row=3, column=0, sticky=tk.W)
    mt = tk.StringVar(value=o.model_type)
    ttk.Combobox(p3, textvariable=mt, state="readonly", width=18,
                 values=["tiny", "small", "medium"]).grid(row=4, column=0,
                                                          sticky=tk.W, pady=(2, 6))
    pre = tk.BooleanVar(value=o.preprocess)
    ttk.Checkbutton(p3, text="智能预处理（小图放大 / 增强对比，代码截图自动保留原色）",
                    variable=pre).grid(row=5, column=0, sticky=tk.W)

    ttk.Separator(p3, orient=tk.HORIZONTAL).grid(row=6, column=0, sticky=tk.EW, pady=12)
    ttk.Label(p3, text="云端视觉 OCR（OpenAI 兼容视觉模型，可选）",
              font=theme.UI_FONT_BOLD).grid(row=7, column=0, sticky=tk.W, pady=(2, 4))
    ttk.Label(p3, text="用哪个连接（留空 = 关闭云端 OCR，仅本地识别）",
              foreground=theme.TEXT_MUTED, font=theme.UI_FONT_SMALL
              ).grid(row=8, column=0, sticky=tk.W)
    ocr_conn_v = tk.StringVar()
    ocr_conn_cb = ttk.Combobox(p3, textvariable=ocr_conn_v, state="readonly", width=38)
    ocr_conn_cb.grid(row=9, column=0, sticky=tk.W, pady=(2, 6))

    oc_out = tk.StringVar(value=str(o.cloud_max_output_tokens))
    oc_ret = tk.StringVar(value=str(o.cloud_retry_attempts))
    oc_back = tk.StringVar(value=str(o.cloud_retry_backoff))
    oc_to = tk.StringVar(value=str(o.cloud_timeout))
    ttk.Label(p3, text="每轮最大输出 (token)").grid(row=10, column=0, sticky=tk.W)
    ttk.Entry(p3, textvariable=oc_out, width=10).grid(row=11, column=0, sticky=tk.W,
                                                       pady=(2, 0))
    ttk.Label(p3, text="429 重试次数").grid(row=12, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Entry(p3, textvariable=oc_ret, width=10).grid(row=13, column=0, sticky=tk.W,
                                                       pady=(2, 0))
    ttk.Label(p3, text="重试退避基数 (秒)").grid(row=14, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Entry(p3, textvariable=oc_back, width=10).grid(row=15, column=0, sticky=tk.W,
                                                        pady=(2, 0))
    ttk.Label(p3, text="请求超时 (秒)").grid(row=16, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Entry(p3, textvariable=oc_to, width=10).grid(row=17, column=0, sticky=tk.W,
                                                      pady=(2, 0))
    ocr_test_lbl = ttk.Label(p3, text="", foreground=theme.TEXT_MUTED,
                             font=theme.UI_FONT_SMALL, wraplength=500, justify=tk.LEFT)
    ocr_test_lbl.grid(row=18, column=0, sticky=tk.W, pady=(8, 0))
    ttk.Button(p3, text="测试视觉 OCR 连接",
               command=lambda: _test_ocr(app, "", "", "", ocr_test_lbl)
               ).grid(row=19, column=0, sticky=tk.W, pady=(6, 0))

    ocr_eff_lbl = ttk.Label(p3, text="", foreground=theme.TEXT_MUTED,
                            font=theme.UI_FONT_SMALL, wraplength=500, justify=tk.LEFT)
    ocr_eff_lbl.grid(row=20, column=0, sticky=tk.W, pady=(8, 0))

    def _refresh_ocr_eff(*_) -> None:
        sel = ocr_conn_v.get()
        if not sel or sel == CLOSED_LABEL:
            ocr_eff_lbl.config(text="云端 OCR：关闭（仅本地识别）")
            return
        conn = app.config.api.merged(sel, "")
        has_key = bool(conn and conn.api_key)
        model = (conn.vision_model if conn else "") or "（内置默认）"
        state = "已填写" if has_key else "未填写，云端 OCR 不可用"
        ocr_eff_lbl.config(
            text=f"当前生效（连接 {sel}）：\n  视觉模型：{model}\n  API Key：{state}")
    ocr_conn_v.trace_add("write", _refresh_ocr_eff)
    _refresh_ocr_eff()

    ttk.Separator(p3, orient=tk.HORIZONTAL).grid(row=21, column=0, sticky=tk.EW, pady=12)
    ttk.Label(p3, text="启动界面模式").grid(row=22, column=0, sticky=tk.W)
    mode = tk.StringVar(value=cfg.ui.mode)
    ttk.Combobox(p3, textvariable=mode, state="readonly", width=18,
                 values=["simple", "advanced"]).grid(row=23, column=0, sticky=tk.W,
                                                     pady=(2, 0))
    from ...core.paths import config_path
    ttk.Label(p3, text=f"配置文件：{config_path()}", foreground=theme.TEXT_MUTED,
              font=theme.UI_FONT_SMALL, wraplength=500, justify=tk.LEFT
              ).grid(row=24, column=0, sticky=tk.W, pady=(14, 0))

    # ================= 组合框刷新 / 选中 / 删除连接 =================
    def _refresh_combos() -> None:
        names = _names()
        conn_cb["values"] = names + [NEW_LABEL]
        ai_text_cb["values"] = names
        ai_vision_cb["values"] = [FOLLOW_LABEL] + names
        tr_conn_cb["values"] = [FOLLOW_LABEL] + names
        ocr_conn_cb["values"] = [CLOSED_LABEL] + names

    def _select_conn(*_) -> None:
        name = conn_sel.get().strip()
        if name == NEW_LABEL:
            new = simpledialog.askstring("新建连接", "连接名（如 siliconflow）:",
                                         parent=win)
            if not new or not new.strip():
                conn_sel.set(api.default_connection)
                _load_conn(api.default_connection)
                return
            new = new.strip()
            if new not in api.connections:
                api.ensure(new)
                _refresh_combos()
            conn_sel.set(new)
            _load_conn(new)
            return
        if name:
            _load_conn(name)

    def _del_conn() -> None:
        name = conn_sel.get().strip()
        if name in ("glm", "hunyuan") or not name:
            messagebox.showinfo("提示", "内置连接（glm / hunyuan）不可删除，可留空字段。",
                                parent=win)
            return
        refs = []
        if cfg.ai.text_connection == name:
            refs.append("AI 文本对话")
        if cfg.ai.vision_connection == name:
            refs.append("AI 带图对话")
        if cfg.translate.llm_connection == name:
            refs.append("大模型翻译")
        if cfg.ocr.cloud_connection == name:
            refs.append("云端 OCR")
        if refs:
            messagebox.showwarning(
                "连接被引用",
                f"「{name}」正被 {', '.join(refs)} 使用，请先在对应页面改引用。",
                parent=win)
            return
        if not messagebox.askyesno("删除连接", f"确定删除连接「{name}」？", parent=win):
            return
        api.connections.pop(name, None)
        _refresh_combos()
        conn_sel.set(cfg.ai.text_connection or api.default_connection)
        _load_conn(conn_sel.get())

    def _refresh_eff(*_) -> None:
        eff = app.effective_translate_llm()
        over = f"（来源：{'本页指定连接' if not eff['follow_ai'] else '跟随 AI 文本连接'}）"
        eff_lbl.config(text=(f"当前生效{over}：\n"
                             f"  模型：{eff['model'] or '（内置默认）'}\n"
                             f"  URL：{eff['url'] or '（内置默认）'}\n"
                             f"  API Key：{'已填写' if eff['has_key'] else '未填写，glm 引擎不可用'}"))

    # 初始载入
    _refresh_combos()
    conn_sel.set(api.default_connection)
    _load_conn(api.default_connection)
    ai_text_v.set(cfg.ai.text_connection or api.default_connection)
    ai_vision_v.set(cfg.ai.vision_connection or FOLLOW_LABEL)
    tr_conn_v.set(cfg.translate.llm_connection or FOLLOW_LABEL)
    ocr_conn_v.set(cfg.ocr.cloud_connection or CLOSED_LABEL)
    for v in (tr_conn_v, tr_out, tr_ret, tr_back):
        v.trace_add("write", _refresh_eff)
    _refresh_eff()

    # ================= 保存 =================
    def _save():
        cur = conn_sel.get().strip() or api.default_connection
        try:
            _store_conn(cur)
        except ValueError:
            messagebox.showwarning("参数错误", "采样 / 限流参数必须是数字", parent=win)
            return
        try:
            cfg.ai.text_connection = ai_text_v.get().strip() or api.default_connection
            cfg.ai.vision_connection = ("" if ai_vision_v.get() == FOLLOW_LABEL
                                        else ai_vision_v.get().strip())
            t = cfg.translate
            t.engine = eng.get().split(" — ")[0].strip()
            t.target = tgt.get().split(" — ")[0].strip()
            t.auto_translate = auto_t.get()
            t.llm_connection = ("" if tr_conn_v.get() == FOLLOW_LABEL
                                else tr_conn_v.get().strip())
            t.llm_max_output_tokens = int(tr_out.get() or 0) or 1024
            t.llm_retry_attempts = int(tr_ret.get() or 0) or 3
            t.llm_retry_backoff = float(tr_back.get() or 0) or 1.5
            parsed = [s.strip() for s in order.get().split(",") if s.strip()]
            if parsed:
                t.fallback_order = parsed

            o.engine = ocr_eng.get().strip()
            o.preprocess = pre.get()
            o.model_type = mt.get()
            o.cloud_connection = ("" if ocr_conn_v.get() == CLOSED_LABEL
                                  else ocr_conn_v.get().strip())
            o.cloud_max_output_tokens = int(oc_out.get() or 0) or 4096
            o.cloud_retry_attempts = int(oc_ret.get() or 0) or 3
            o.cloud_retry_backoff = float(oc_back.get() or 0) or 1.5
            o.cloud_timeout = int(oc_to.get() or 0) or 60
        except ValueError:
            messagebox.showwarning("参数错误", "翻译 / OCR 参数必须是数字", parent=win)
            return

        cfg.ui.mode = mode.get()

        app.apply_config()                 # 一处生效：重新注入所有服务并落盘
        window.refresh_engine_label()
        window.apply_ui_mode(cfg.ui.mode)
        window.set_status("设置已保存并生效")
        win.destroy()

    bar = ttk.Frame(win, padding=(12, 0, 12, 12))
    bar.pack(fill=tk.X, side=tk.BOTTOM)
    theme.accent_button(bar, "保存", lambda: _save()).pack(side=tk.RIGHT)
    ttk.Button(bar, text="取消", command=win.destroy).pack(side=tk.RIGHT, padx=6)

    _center(win, root)


# ======================================================================
# 连接测试（各自后台跑，结果回写 label）
# ======================================================================
def _test_ai(app, key, base_url, text_model, vision_model,
              vision_base_url, vision_key, which, label) -> None:
    key = (key or "").strip()
    if not key:
        label.config(text="请先填入 API Key", foreground="#c0392b")
        return
    label.config(text="测试中…", foreground=theme.TEXT_MUTED)

    def _work():
        from ...core.types import ChatMessage
        try:
            cls = app.discovered.get("ai", {}).get("glm")
            if cls is None:
                raise RuntimeError("未发现 GLM 提供方插件")
            probe = cls()                    # 临时实例，不污染主对话历史
            probe.set_api_key(key)
            probe.set_base_url(base_url)
            probe.set_models(text_model=text_model.strip(),
                             vision_model=vision_model.strip())
            probe.set_vision_config(base_url=vision_base_url.strip(),
                                    api_key=vision_key.strip(),
                                    model=vision_model.strip())
            if which == "vision":
                from PIL import Image
                img = Image.new("RGB", (64, 64), "white")
                reply = probe.chat(ChatMessage(
                    text="用两个字描述这张图：空白", images=[img]))
                model = probe.vision_client.cfg.model
                url = probe.vision_client.cfg.effective_url()
            else:
                reply = probe.chat(ChatMessage(text="回复两个字：可用"))
                model = probe.text_client.cfg.model
                url = probe.text_client.cfg.effective_url()
            msg = f"连接正常（{model}）:\n{url}\n{reply[:40]}"
            color = "#1e8e3e"
        except Exception as e:
            msg, color = f"连接失败: {e}", "#c0392b"

        def _show():
            try:
                label.config(text=msg, foreground=color)
            except Exception:
                pass
        try:
            label.after(0, _show)
        except Exception:
            pass

    threading.Thread(target=_work, daemon=True, name="ai-test").start()


def _test_translate(app, base_url, model, api_key, label) -> None:
    kw = app._translate_llm_kwargs()
    if not (api_key or kw["glm_api_key"]):
        label.config(text="请先填入 API Key（连接页或本页）", foreground="#c0392b")
        return
    label.config(text="测试中…", foreground=theme.TEXT_MUTED)

    def _work():
        try:
            cls = app.discovered.get("translate", {}).get("glm")
            if cls is None:
                raise RuntimeError("未发现 GLM 翻译引擎")
            probe = cls()
            probe.set_config(
                glm_api_key=(api_key or "").strip() or kw["glm_api_key"],
                base_url=(base_url or "").strip() or kw["base_url"],
                model=(model or "").strip() or kw["model"],
                max_output_tokens=kw["max_output_tokens"],
                retry_attempts=kw["retry_attempts"],
                retry_backoff=kw["retry_backoff"],
            )
            if not probe.available():
                raise RuntimeError("翻译 API Key 仍为空")
            out = probe.translate("Hello, world.", "en", "zh-CN")
            msg = f"翻译正常: Hello, world. → {out}"
            color = "#1e8e3e"
        except Exception as e:
            msg, color = f"连接失败: {e}", "#c0392b"

        def _show():
            try:
                label.config(text=msg, foreground=color)
            except Exception:
                pass
        try:
            label.after(0, _show)
        except Exception:
            pass

    threading.Thread(target=_work, daemon=True, name="translate-test").start()


def _test_ocr(app, base_url, model, api_key, label) -> None:
    """按 ocr.cloud_connection 解析当前生效参数发真实测试请求。

    旧版这里收到的是空字符串，永远报「请先填入云端 OCR 的 API Key」，
    跟用户实际配置无关 —— 现在从连接解析（手填的参数仍可优先覆盖）。
    """
    kw = app._cloud_ocr_kwargs()
    api_key = (api_key or "").strip() or kw["api_key"]
    base_url = (base_url or "").strip() or kw["base_url"]
    model = (model or "").strip() or kw["model"]
    if not app.config.ocr.cloud_connection:
        label.config(text="云端 OCR 已关闭：请先在「OCR / 界面」页选择连接",
                     foreground="#c0392b")
        return
    if not api_key:
        label.config(text="该连接尚未填写 API Key：请先在「AI / 密钥」页给连接填 Key",
                     foreground="#c0392b")
        return
    label.config(text="测试中…", foreground=theme.TEXT_MUTED)

    def _work():
        try:
            cls = app.discovered.get("ocr", {}).get("vision_ocr")
            if cls is None:
                raise RuntimeError("未发现云端视觉 OCR 引擎")
            probe = cls()
            probe.configure(cloud_api_key=api_key,
                            cloud_base_url=base_url,
                            cloud_model=model,
                            cloud_max_output_tokens=kw["max_output_tokens"],
                            cloud_retry_attempts=kw["retry_attempts"],
                            cloud_retry_backoff=kw["retry_backoff"],
                            cloud_timeout=kw["timeout"])
            if not probe.available():
                raise RuntimeError("云端 OCR API Key 为空")
            from PIL import Image
            img = Image.new("RGB", (80, 40), "white")
            res = probe.recognize(img)
            if not res.ok:
                raise RuntimeError(res.text or "返回为空")
            msg = f"视觉 OCR 正常（{probe._model}）:\n{res.text[:60]}"
            color = "#1e8e3e"
        except Exception as e:
            msg, color = f"连接失败: {e}", "#c0392b"

        def _show():
            try:
                label.config(text=msg, foreground=color)
            except Exception:
                pass
        try:
            label.after(0, _show)
        except Exception:
            pass

    threading.Thread(target=_work, daemon=True, name="ocr-test").start()


# ======================================================================
# 关于
# ======================================================================
def open_about(window) -> None:
    from ...version import __version__
    app = window.app
    win = _modal(window.root, "关于 WinOCR", "460x430")

    head = tk.Frame(win, bg=theme.ACCENT, height=70)
    head.pack(fill=tk.X)
    head.pack_propagate(False)
    tk.Label(head, text=f"WinOCR {__version__}", font=("Microsoft YaHei", 15, "bold"),
             bg=theme.ACCENT, fg="white").pack(anchor=tk.W, padx=14, pady=(12, 0))
    tk.Label(head, text="插件化架构 · 截图识字 · 离线翻译 · AI 解读",
             font=theme.UI_FONT_SMALL, bg=theme.ACCENT, fg="#dbe7ff"
             ).pack(anchor=tk.W, padx=14)

    body = ttk.Frame(win, padding=12)
    body.pack(fill=tk.BOTH, expand=True)
    txt = tk.Text(body, wrap=tk.WORD, font=theme.UI_FONT_SMALL, relief=tk.FLAT,
                  bg=theme.CANVAS_BG, height=14)
    txt.pack(fill=tk.BOTH, expand=True)

    lines = ["已装载的插件：\n"]
    axis_name = {"ocr": "OCR 引擎", "translate": "翻译引擎", "ai": "AI 提供方",
                 "capture": "捕获源", "attach": "附件解析", "persistence": "持久化"}
    for axis, items in app.describe().items():
        names = []
        for it in items:
            flag = {True: "✓", False: "✗", None: "·"}[it["available"]]
            names.append(f"{flag} {it['name']}")
        lines.append(f"  {axis_name.get(axis, axis)}: " + "  ".join(names))
    lines.append("\n✓ 可用   ✗ 缺依赖或未配置   · 未实例化")
    lines.append("\n扩展方式：往 services/<轴>/ 或用户插件目录丢一个 .py 文件即可，"
                 "程序本体无需改动。")
    txt.insert("1.0", "\n".join(lines))
    txt.configure(state=tk.DISABLED)

    ttk.Button(win, text="关闭", command=win.destroy).pack(pady=(0, 12))
    _center(win, window.root)
