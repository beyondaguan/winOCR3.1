# -*- coding: utf-8 -*-
"""捕获源：剪贴板（优先图片，其次文本）。"""
from __future__ import annotations

from .base import CaptureSource
from ...core.types import Capture


class ClipboardSource(CaptureSource):
    name = "clipboard"
    display_name = "剪贴板"

    def capture(self) -> Capture:
        img = self._grab_image()
        if img is not None:
            return Capture(kind="image", image=img, source_label="剪贴板图片")

        text = self._grab_text()
        if text:
            # 剪贴板里是文字：跳过 OCR 直接进翻译，比「先截图再识别」快得多
            return Capture(kind="text", text=text, source_label="剪贴板文本")
        return Capture(kind="empty", source_label="剪贴板为空")

    @staticmethod
    def _grab_image():
        try:
            from PIL import Image, ImageGrab
            data = ImageGrab.grabclipboard()
            if isinstance(data, Image.Image):
                return data
            # Windows 复制文件时返回路径列表，取第一张图片
            if isinstance(data, list) and data:
                first = str(data[0])
                if first.lower().endswith((".png", ".jpg", ".jpeg", ".bmp",
                                           ".gif", ".tiff", ".webp")):
                    return Image.open(first)
        except Exception:
            pass
        return None

    @staticmethod
    def _grab_text() -> str:
        """读剪贴板文本。

        2.0 硬依赖 pyperclip；这里改成三级回退，少一个第三方依赖也照样能用：
        pyperclip → Windows 原生 API → Tk 自带剪贴板。
        """
        try:
            import pyperclip
            return (pyperclip.paste() or "").strip()
        except Exception:
            pass
        try:
            import ctypes
            from ctypes import wintypes
            CF_UNICODETEXT = 13
            u32 = ctypes.windll.user32
            k32 = ctypes.windll.kernel32
            if not u32.OpenClipboard(0):
                return ""
            try:
                handle = u32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                k32.GlobalLock.restype = ctypes.c_void_p
                ptr = k32.GlobalLock(ctypes.c_void_p(handle))
                if not ptr:
                    return ""
                try:
                    return ctypes.c_wchar_p(ptr).value.strip()
                finally:
                    k32.GlobalUnlock(ctypes.c_void_p(handle))
            finally:
                u32.CloseClipboard()
        except Exception:
            pass
        try:
            import tkinter as tk
            r = tk.Tk()
            r.withdraw()
            try:
                return (r.clipboard_get() or "").strip()
            finally:
                r.destroy()
        except Exception:
            return ""
