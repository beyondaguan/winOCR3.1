# -*- coding: utf-8 -*-
"""GUI 冒烟测试：不进人机交互，只验证「能不能建起来、控件契约对不对」。

覆盖 2.0 最容易翻车的几处：
  - 面板展开/收起（2.0 因为漏写 global 导致整个 AI 面板失效）
  - 事件总线 → 界面回写（跨线程 after(0)）
  - 设置对话框能否构建（2.0 的设置窗口曾因变量名写错直接抛异常）

没有显示环境（CI）时自动跳过。
"""
from __future__ import annotations

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from winocr.core import App
from winocr.core.event_bus import Events
from winocr.core.types import TranslateResult

tk = pytest.importorskip("tkinter")


def _has_display() -> bool:
    try:
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _has_display(), reason="无图形环境")


def _make_ui():
    from winocr.ui.tk import TkUi
    from winocr.ui.tk.main_window import MainWindow

    app = App().build()
    ui = TkUi()
    ui.bind(app)
    ui.root = tk.Tk()
    ui.root.withdraw()                 # 不弹窗，纯构建验证
    ui._setup_style()
    ui.window = MainWindow(ui)
    ui._wire_events()
    return app, ui


def test_main_window_builds():
    app, ui = _make_ui()
    try:
        w = ui.window
        # TkUi 依赖的全部接口都必须存在
        for attr in ("set_status", "show_original", "show_translation",
                     "set_busy", "refresh_engine_label", "get_original"):
            assert callable(getattr(w, attr)), attr
        w.set_status("hello")
        w.show_original("Hello World")
        assert w.get_original() == "Hello World"
        w.show_translation(TranslateResult(text="你好世界", engine="argos", elapsed=0.3))
        assert w.get_translation() == "你好世界"
        w.set_busy(True)
        w.set_busy(False)
    finally:
        ui.root.destroy()


def test_chat_panel_toggle():
    """2.0 在这里栽过：漏写 global → 面板永远展不开。"""
    app, ui = _make_ui()
    try:
        w = ui.window
        assert w.chat is not None
        assert w.chat_visible is False
        w.toggle_chat()
        assert w.chat_visible is True
        w.toggle_chat()
        assert w.chat_visible is False
    finally:
        ui.root.destroy()


def test_chat_bubbles_and_attachments():
    app, ui = _make_ui()
    try:
        chat = ui.window.chat
        n0 = len(chat.bubbles)
        chat.add_bubble("user", "问题")
        chat.add_bubble("assistant", "回答")
        chat.add_bubble("system", "提示")
        assert len(chat.bubbles) == n0 + 3
        chat.clear_history()
        assert chat.bubbles == []

        from PIL import Image
        chat.add_image(Image.new("RGB", (8, 8)), "测试图")
        assert len(chat.attachments) == 1
        chat.remove_attachment(0)
        assert chat.attachments == []
    finally:
        ui.root.destroy()


def test_ui_mode_switch():
    app, ui = _make_ui()
    try:
        ui.window.apply_ui_mode("advanced")
        assert ui.window.advanced_frame.winfo_manager() == "pack"
        ui.window.apply_ui_mode("simple")
        assert ui.window.simple_frame.winfo_manager() == "pack"
    finally:
        ui.root.destroy()


def test_dialogs_build():
    from winocr.ui.tk import dialogs
    app, ui = _make_ui()
    try:
        for opener in (dialogs.open_hotkey_settings,
                       dialogs.open_api_settings,
                       dialogs.open_about):
            opener(ui.window)
            tops = [c for c in ui.root.winfo_children()
                    if isinstance(c, tk.Toplevel)]
            assert tops, opener.__name__
            for t in tops:
                t.grab_release()
                t.destroy()
    finally:
        ui.root.destroy()


def test_event_bus_updates_ui_from_worker_thread():
    """后台线程 publish → 主线程 after(0) 回写。

    必须真的跑一轮 mainloop：Tk 只在事件循环运行时才接受来自其他线程的 after()，
    这也正是 3.0 强制「所有跨线程回写走 ui.post()」的原因。
    """
    app, ui = _make_ui()
    seen = {}

    def _worker():
        time.sleep(0.15)
        app.bus.publish(Events.STATUS, "来自后台线程")
        app.bus.publish(Events.TRANSLATE_DONE,
                        TranslateResult(text="ok", engine="argos"))

    def _check():
        seen["translation"] = ui.window.get_translation()
        seen["status"] = ui.window.status_label.cget("text")
        ui.root.quit()

    threading.Thread(target=_worker, daemon=True).start()
    ui.root.after(900, _check)
    ui.root.mainloop()
    ui.root.destroy()

    assert seen["translation"] == "ok"
    assert "argos" in seen["status"] or "翻译完成" in seen["status"]
