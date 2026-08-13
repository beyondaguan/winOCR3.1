# -*- coding: utf-8 -*-
"""Tkinter UI 适配器 — 表现层与业务的唯一接缝。

它做三件事，别的都不做：
  1. 建 Tk 主循环，组装窗口部件；
  2. 把用户操作翻译成 Pipeline 调用（一律丢后台线程，UI 永不阻塞）；
  3. 订阅事件总线，把结果经 after(0) 送回主线程刷新界面。

线程安全铁律：任何非主线程都不得直接碰 Tk 部件。
所有回写统一走 self.post()，这是 2.0「偶发卡死 / 控件状态错乱」的根治办法。
"""
from __future__ import annotations

import threading

from ..base import UiAdapter
from ...core.event_bus import Events
from ...core.types import Capture


class TkUi(UiAdapter):
    def __init__(self) -> None:
        self.app = None
        self.root = None
        self.window = None
        self._busy = threading.Event()      # 仅用于避免重复触发，不是状态机
        self._translate_note = ""           # 本次翻译的方向说明，用完即清

    # ------------------------------------------------------------------
    def bind(self, app) -> None:
        self.app = app

    def run(self) -> None:
        # AI 对话面板的「拖拽文件进附件」依赖 tkinterdnd2，而它要求根窗口必须是
        # TkinterDnD.Tk()（普通 tk.Tk() 没有 drop_target_register）。
        # 装了 tkinterdnd2 就用它（拖放生效）；没装回退普通 Tk（拖放不可用但程序照常）。
        try:
            from tkinterdnd2 import TkinterDnD
            self.root = TkinterDnD.Tk()
        except Exception:
            import tkinter as tk
            self.root = tk.Tk()

        self._setup_style()

        from .main_window import MainWindow
        self.window = MainWindow(self)

        self._wire_events()
        self._wire_hotkeys()
        self._warmup_async()

        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)
        self.root.mainloop()

    def _setup_style(self) -> None:
        cfg = self.app.config
        from ...version import __version__
        self.root.title(f"WinOCR {__version__} — 截图识字 · 翻译 · AI")
        self.root.geometry(cfg.ui.window_size)
        self.root.minsize(640, 460)
        try:
            from tkinter import ttk
            style = ttk.Style()
            if "vista" in style.theme_names():
                style.theme_use("vista")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 线程安全回写
    # ------------------------------------------------------------------
    def post(self, fn, *args, **kwargs) -> None:
        """把一次 UI 更新排进主线程事件队列。"""
        if self.root is None:
            return
        try:
            self.root.after(0, lambda: fn(*args, **kwargs))
        except Exception:
            pass                              # 窗口已销毁，安静丢弃

    def status(self, text: str) -> None:
        self.post(self.window.set_status, text)

    def _take_translate_note(self) -> str:
        note, self._translate_note = self._translate_note, ""
        return note

    # ------------------------------------------------------------------
    # 事件订阅：业务只管 publish，界面在这里统一响应
    # ------------------------------------------------------------------
    def _wire_events(self) -> None:
        bus = self.app.bus
        bus.subscribe(Events.STATUS, lambda t: self.post(self.window.set_status, t))
        bus.subscribe(Events.ERROR, lambda t: self.post(self.window.set_status, f"❌ {t}"))
        bus.subscribe(Events.OCR_START, lambda _: self.post(
            self.window.set_status, "识别中…"))
        bus.subscribe(Events.OCR_DONE, lambda r: self.post(self.window.show_original, r.text))
        bus.subscribe(Events.TRANSLATE_START, lambda _: self.post(
            self.window.set_status, "翻译中…" + self._take_translate_note()))
        bus.subscribe(Events.TRANSLATE_DONE, lambda r: self.post(
            self.window.show_translation, r))

    def _wire_hotkeys(self) -> None:
        """全局热键回调必须切回主线程，否则 Tk 会在别的线程里画界面。"""
        handlers = {
            "snap_extract": lambda: self.post(self.do_snap),
            "extract": lambda: self.post(self.do_clipboard),
            "translate": lambda: self.post(self.do_translate),
            "switch_engine": lambda: self.post(self.do_switch_engine),
            "quit": lambda: self.post(self.quit_app),
        }
        ok = self.app.start_hotkeys(handlers)
        summary = self.app.hotkeys.summary()
        self.window.set_status(("就绪 — " + summary) if ok else ("就绪（" + summary + "）"))

    def _warmup_async(self) -> None:
        """后台预热 OCR 模型，避免第一次识别干等 1-3 秒。"""
        def _work():
            ocr = self.app.services.get("ocr")
            if ocr is not None and ocr.available():
                ocr.warmup()
        threading.Thread(target=_work, daemon=True, name="winocr-warmup").start()

    # ==================================================================
    # 业务动作
    # ==================================================================
    def do_snap(self) -> None:
        """框选截图 → OCR → 翻译。必须在主线程发起（框选窗口是 Tk 部件）。"""
        sources = self.app.services.get("capture") or {}
        src = sources.get("screenshot")
        if src is None:
            self.status("未找到截图捕获源")
            return
        src.configure(parent=self.root)
        self.root.withdraw()                       # 让主窗口先让开
        self.root.after(160, lambda: self._snap_stage2(src))

    def _snap_stage2(self, src) -> None:
        try:
            capture = src.capture()
        except Exception as e:
            self.show_window()
            self.status(f"截图失败: {e}")
            return
        self.show_window()
        if capture.is_empty:
            self.status("已取消截图")
            return
        self._process_capture(capture)

    def do_clipboard(self) -> None:
        src = (self.app.services.get("capture") or {}).get("clipboard")
        if src is None:
            return
        capture = src.capture()
        if capture.is_empty:
            self.status("剪贴板里没有图片或文字")
            return
        self.show_window()
        self._process_capture(capture)

    def do_open_file(self) -> None:
        src = (self.app.services.get("capture") or {}).get("file")
        if src is None:
            return
        src.configure(parent=self.root)
        capture = src.capture()
        if capture.is_empty:
            self.status(capture.source_label or "未选择文件")
            return
        self._process_capture(capture)

    def _process_capture(self, capture: Capture) -> None:
        """统一入口：后台跑「OCR→翻译→存历史」，全程只靠事件回传。"""
        if self._busy.is_set():
            self.status("上一次识别还在进行中…")
            return
        # 留给 AI 面板当可选上下文（用户勾选「带上最近截图」时才会真的发出去）
        self.window.last_image = capture.image
        self._busy.set()
        self.window.set_busy(True)

        def _done(_result):
            self._busy.clear()
            self.post(self.window.set_busy, False)
            self.post(self.window.set_status, "完成")

        def _err(_e):
            self._busy.clear()
            self.post(self.window.set_busy, False)

        self.app.pipeline.run_async(
            self.app.pipeline.extract_and_translate,
            capture, self.app.config.translate.target,
            on_done=_done, on_error=_err)

    def do_translate(self, target: str = None) -> None:
        """翻译。target 由按钮显式传入时（译中/译英），方向不再被自动纠正。

        源文本按「用户当下最可能的意图」挑，优先级：
          1. 有选中文字 → 只翻选中的那段（长文里挑一句看，比整篇重翻实用）
          2. 原文区（常规路径）
          3. 原文已经是目标语种 → 改翻译文区，即「译回来」
        第 3 条正是「中文原文 → 译英 → 再点译中」这个场景，
        以前这里直接原地重翻中文，看起来就像按钮失灵。
        """
        explicit = target is not None
        target = target or self.app.config.translate.target
        disp = self.app.services.get("translate")

        text = self.window.get_selected_text()
        origin = "选中片段"
        if not text:
            orig = self.window.get_original().strip()
            trans = self.window.get_translation().strip()
            same = disp.is_same_language if disp else (lambda *_: False)
            if orig and not (explicit and same(orig, target)):
                text, origin = orig, "原文"
            elif trans and not same(trans, target):
                text, origin = trans, "译文"
            else:
                lang = self.window.lang_label(target)
                self.status(f"原文已经是{lang}了，无需翻译" if orig
                            else "没有可翻译的文字")
                return

        # 交给 TRANSLATE_START 事件统一显示，避免我这条被事件回调覆盖掉
        self._translate_note = f"（{origin} → {self.window.lang_label(target)}）"
        self.app.pipeline.run_async(self.app.pipeline.translate, text, target,
                                    explicit=explicit)

    def do_switch_engine(self) -> None:
        disp = self.app.services.get("translate")
        new = disp.cycle_engine()
        self.app.config.translate.engine = new
        self.app.apply_config()
        self.window.refresh_engine_label()
        self.status(f"翻译引擎已切换为：{disp.engine_display(new) if new != 'auto' else '自动回退链'}")

    # ------------------------------------------------------------------
    def show_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def hide_window(self) -> None:
        """关闭按钮只隐藏，程序留在后台等热键（与 2.0 行为一致）。"""
        try:
            self.root.withdraw()
        except Exception:
            pass

    def quit_app(self) -> None:
        """退出整个程序。幂等：全局库与应用内绑定可能同时触发，重复调用安全。"""
        if getattr(self, "_exiting", False):
            return
        self._exiting = True
        try:
            self.app.shutdown()
        finally:
            try:
                self.root.quit()
                self.root.destroy()
            except Exception:
                pass
