# -*- coding: utf-8 -*-
"""翻译调度器 — 插件化的自动回退链（移植并泛化自 WinOCR2.0/translator.py）。

旧版把回退顺序硬编码在 _do_translate 里，加引擎要改调度代码。
3.0 把「引擎实例表」和「回退顺序」都注入进来：调度器不认识任何具体引擎，
新增引擎 = 往 services/translate/ 丢一个文件 + 在配置的 fallback_order 里写个名字。
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional

from .base import TranslateEngine
from ...core.types import Lang, TranslateResult


class TranslateDispatcher:
    def __init__(self, engines: Dict[str, TranslateEngine], config) -> None:
        self.engines = engines
        self.config = config              # TranslateConfig
        self.last_engine = ""

    # ---- 语言方向自动检测（移植自 translator._detect_direction） ----
    @staticmethod
    def _has_chinese(text: str) -> bool:
        return any("\u4e00" <= ch <= "\u9fff" for ch in text)

    def detect(self, text: str, target: str, explicit: bool = False):
        """推断源语言；仅在「未显式指定目标」时才纠正 target。

        explicit=False（一键翻译 / 热键）：含中文 → 中译外，否则外译中，
        自动躲开「中文翻中文」的空转。

        explicit=True（用户点了「译中」「译英」）：**只推断 source，绝不动 target**。
        这里曾是个真 bug —— 早期无条件纠正，导致中文原文点「译中」被偷偷改成
        译英，译文区内容跟上一次一模一样，看起来像「按钮没反应」。
        用户明确表达的意图，任何时候都不该被程序悄悄改写。
        """
        target = Lang.normalize(target)
        source = "zh-CN" if self._has_chinese(text) else "en"
        if explicit:
            return source, target
        if source == "zh-CN" and target == "zh-CN":
            target = "en"
        elif source == "en" and target == "en":
            target = "zh-CN"
        return source, target

    @classmethod
    def is_same_language(cls, text: str, lang: str) -> bool:
        """文本是否已经就是 lang 语种（只对中/英给准话，其余一律返回 False）。

        UI 用它决定「该翻原文区还是译文区」。语言知识留在翻译轴里，
        不外泄到界面层 —— 否则将来加语种就得两处改。
        """
        if not text or not text.strip():
            return False
        lang = Lang.normalize(lang)
        zh = cls._has_chinese(text)
        if lang == "zh-CN":
            return zh
        if lang == "en":
            return not zh
        return False

    # ---- 引擎清单 ----
    def available_engines(self) -> List[str]:
        out = []
        for name, eng in self.engines.items():
            try:
                if eng.available():
                    out.append(name)
            except Exception:
                pass
        return out

    def engine_display(self, name: str) -> str:
        eng = self.engines.get(name)
        return getattr(eng, "display_name", name) if eng else name

    def cycle_engine(self) -> str:
        """在「auto + 各可用引擎」间轮转（对应 2.0 的 Ctrl+Shift+E）。"""
        options = ["auto"] + self.available_engines()
        try:
            idx = options.index(self.config.engine)
        except ValueError:
            idx = -1
        self.config.engine = options[(idx + 1) % len(options)]
        return self.config.engine

    # ---- 翻译 ----
    def translate(self, text: str, target: Optional[str] = None,
                  explicit: bool = False) -> str:
        return self.translate_detailed(text, target, explicit).text

    def translate_detailed(self, text: str, target: Optional[str] = None,
                           explicit: bool = False) -> TranslateResult:
        if not text or not text.strip():
            return TranslateResult(text=text or "")
        source, tgt = self.detect(text, target or self.config.target, explicit)
        t0 = time.time()

        # 指定单引擎：失败就报错，不静默回退（用户明确选了它，掩盖失败反而更糟）
        if self.config.engine and self.config.engine != "auto":
            eng = self.engines.get(self.config.engine)
            if eng is None:
                raise RuntimeError(f"翻译引擎 '{self.config.engine}' 未找到")
            if not eng.available():
                raise RuntimeError(f"翻译引擎 '{eng.display_name}' 不可用（缺模型或未配置 Key）")
            out = eng.translate(text, source, tgt)
            self.last_engine = eng.name
            return TranslateResult(text=out, source_lang=source, target_lang=tgt,
                                   engine=eng.name, elapsed=time.time() - t0)

        # auto：按配置顺序逐个尝试，首个成功即返回
        errors = []
        for name in self.config.fallback_order:
            eng = self.engines.get(name)
            if eng is None:
                continue
            try:
                if not eng.available():
                    continue
                out = eng.translate(text, source, tgt)
                if out and out.strip():
                    self.last_engine = eng.name
                    return TranslateResult(text=out, source_lang=source, target_lang=tgt,
                                           engine=eng.name, elapsed=time.time() - t0)
            except Exception as e:
                errors.append(f"{eng.display_name}: {e}")
                print(f"[翻译回退] {eng.display_name} 失败：{e}")

        # 全线失败：返回原文并把原因带出去，UI 可以告诉用户到底怎么了
        return TranslateResult(text=text, source_lang=source, target_lang=tgt,
                               engine="(全部失败) " + "; ".join(errors[:2]),
                               elapsed=time.time() - t0)

    def warmup(self) -> None:
        for eng in self.engines.values():
            try:
                if eng.available():
                    eng.warmup()
            except Exception:
                pass
