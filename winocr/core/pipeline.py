# -*- coding: utf-8 -*-
"""管线编排 — 把「捕获 → OCR → 翻译 → AI → 持久化」串成可组合的步骤。

旧版这些步骤是 WinOCR.py 里几十个互相调用、共享全局变量的函数，
调用顺序与状态复位靠人脑维护，漏一个 finally 就死锁。

3.0：每一步都是独立、可单测的服务调用；长任务统一走 run_async 丢到后台线程，
进度与结果只通过事件总线回传，UI 永不阻塞，也没有需要手工复位的全局标志。
"""
from __future__ import annotations

import threading
import time
from typing import Callable, List, Optional

from .event_bus import EventBus, Events
from .types import Attachment, Capture, ChatMessage, OcrResult, TranslateResult


class Pipeline:
    """持有各轴服务实例，对外提供高层动作。"""

    def __init__(self, bus: EventBus, services: dict, config=None) -> None:
        self.bus = bus
        self.services = services
        self.config = config

    # ------------------------------------------------------------------
    # 单步（同步，可被后台线程调用，也可被测试直接调用）
    # ------------------------------------------------------------------
    def ocr(self, capture: Capture) -> OcrResult:
        eng = self.services.get("ocr")
        if eng is None:
            raise RuntimeError("未配置 OCR 引擎")
        if capture.image is None:
            return OcrResult()
        self.bus.publish(Events.OCR_START, capture)
        t0 = time.time()
        res = eng.recognize(capture.image)
        res.elapsed = time.time() - t0
        self.bus.publish(Events.OCR_DONE, res)
        return res

    def translate(self, text: str, target: Optional[str] = None,
                  explicit: bool = False) -> TranslateResult:
        """explicit=True 表示目标语言由用户明确指定，不允许自动纠正方向。"""
        disp = self.services.get("translate")
        if disp is None:
            raise RuntimeError("未配置翻译服务")
        if not text or not text.strip():
            return TranslateResult()
        self.bus.publish(Events.TRANSLATE_START, text)
        t0 = time.time()
        res = disp.translate_detailed(text, target, explicit)
        res.elapsed = time.time() - t0
        self.bus.publish(Events.TRANSLATE_DONE, res)
        return res

    def chat(self, msg: ChatMessage) -> str:
        ai = self.services.get("ai")
        if ai is None:
            raise RuntimeError("未配置 AI 服务")
        if not ai.available():
            raise RuntimeError("AI 未就绪：请先在「API 设置」填入 GLM API Key")
        self.bus.publish(Events.CHAT_START, msg)
        reply = ai.chat(msg)
        self.bus.publish(Events.CHAT_DONE, reply)
        return reply

    def parse_attachment(self, path: str) -> Attachment:
        """交给附件轴解析（图片直接读，文档抽文本）。"""
        parsers = self.services.get("attach") or {}
        for parser in parsers.values():
            if parser.can_handle(path):
                return parser.parse(path)
        return Attachment(kind="text", path=path,
                          error="不支持的文件类型")

    def record(self, ocr_text: str = "", translate_text: str = "", extra: dict = None) -> None:
        store = self.services.get("persistence")
        if store is None:
            return
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"),
               "ocr": ocr_text, "translate": translate_text}
        if extra:
            rec.update(extra)
        try:
            store.append_record(rec)
        except Exception as e:
            print(f"[持久化] 写入失败: {e}")

    # ------------------------------------------------------------------
    # 组合动作
    # ------------------------------------------------------------------
    def extract_and_translate(self, capture: Capture,
                              target: Optional[str] = None,
                              auto_translate: Optional[bool] = None) -> dict:
        """OCR →（可选）翻译 → 记历史。整条链路的唯一实现，UI 只需调它。"""
        if capture.image is None and capture.text:
            ocr_res = OcrResult(text=capture.text, engine="clipboard-text")
            self.bus.publish(Events.OCR_DONE, ocr_res)
        else:
            ocr_res = self.ocr(capture)

        if auto_translate is None:
            auto_translate = bool(getattr(self.config, "auto_translate", True)) \
                if self.config is not None else True

        trans_res = TranslateResult()
        if ocr_res.ok and auto_translate:
            try:
                trans_res = self.translate(ocr_res.text, target)
            except Exception as e:
                self.bus.publish(Events.ERROR, f"翻译失败: {e}")

        self.record(ocr_res.text, trans_res.text)
        return {"ocr": ocr_res, "translate": trans_res}

    # ------------------------------------------------------------------
    # 异步包装：把同步步骤丢到后台线程，异常统一转成事件（绝不静默吞掉）
    # ------------------------------------------------------------------
    def run_async(self, fn: Callable, *args,
                  on_error: Optional[Callable[[Exception], None]] = None,
                  on_done: Optional[Callable] = None, **kwargs) -> threading.Thread:
        def _runner():
            try:
                result = fn(*args, **kwargs)
                if on_done:
                    on_done(result)
            except Exception as e:
                self.bus.publish(Events.ERROR, str(e))
                self.bus.publish(Events.STATUS, f"错误: {e}")
                if on_error:
                    try:
                        on_error(e)
                    except Exception:
                        pass

        t = threading.Thread(target=_runner, daemon=True,
                             name=f"winocr-{getattr(fn, '__name__', 'task')}")
        t.start()
        return t

    def status(self, text: str) -> None:
        self.bus.publish(Events.STATUS, text)
