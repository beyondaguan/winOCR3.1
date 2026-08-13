# -*- coding: utf-8 -*-
"""组合根（Composition Root）— 全应用唯一的「接线」处。

WinOCR2.0 的接线散落在 WinOCR.py 顶部 import、translator.set_config()、
run.py、各 dialog 的保存函数里，改一处极易漏一处（配置改了引擎没重载，是常见 bug）。

3.0：App 负责且只负责四件事
  1. 加载单一配置
  2. 用注册表发现各轴插件（含用户 plugins/ 目录）
  3. 实例化并注入配置 —— 依赖注入，全程没有模块级单例
  4. 组装 Pipeline / 事件总线 / UI 适配器
此后任何扩展只需往 services/<轴>/ 丢文件，这里一行都不用改。
"""
from __future__ import annotations

from typing import Dict, Optional

from .config import AppConfig
from .event_bus import EventBus, Events
from .paths import plugins_dir
from .pipeline import Pipeline
from .registry import PluginRegistry, default_registry, register_plugin_dir


class App:
    """应用容器。构造后调用 build() 完成装配。"""

    def __init__(self, config: Optional[AppConfig] = None,
                 registry: Optional[PluginRegistry] = None) -> None:
        self.config = config or AppConfig.load()
        self.registry = registry or default_registry
        self.bus = EventBus()
        self.services: Dict[str, object] = {}
        self.discovered: Dict[str, dict] = {}
        self.pipeline: Optional[Pipeline] = None
        self.hotkeys = None
        self.ui = None

        # 用户插件目录：丢一个 .py 就能新增引擎，无需改动本体
        pd = plugins_dir()
        if pd.is_dir():
            register_plugin_dir(str(pd))

    # ------------------------------------------------------------------
    # 装配
    # ------------------------------------------------------------------
    def build(self) -> "App":
        from ..services.ai.base import AiProvider
        from ..services.attach.base import AttachParser
        from ..services.capture.base import CaptureSource
        from ..services.ocr.base import OcrEngine
        from ..services.persistence.base import Persistence
        from ..services.translate.base import TranslateEngine
        from ..services.translate.dispatcher import TranslateDispatcher

        self.discovered = {
            "ocr": self._discover("ocr", OcrEngine),
            "translate": self._discover("translate", TranslateEngine),
            "ai": self._discover("ai", AiProvider),
            "capture": self._discover("capture", CaptureSource),
            "attach": self._discover("attach", AttachParser),
            "persistence": self._discover("persistence", Persistence),
        }

        # --- 翻译：全部实例化并注入密钥，交给调度器做回退链 ---
        translate_engines = {}
        for name, cls in self.discovered["translate"].items():
            inst = cls()
            inst.set_config(**self._translate_llm_kwargs())
            translate_engines[name] = inst
        self.translate_engines = translate_engines

        # --- OCR：按配置选定，注入预处理开关 ---
        ocr_inst = self._make_ocr()

        # --- AI：按配置选定提供方并注入密钥 ---
        ai_inst = self._make_ai()

        # --- 捕获源：全部实例化，UI 按需取用 ---
        capture_sources = {n: c() for n, c in self.discovered["capture"].items()}

        # --- 附件解析器：全部实例化 ---
        attach_parsers = {n: c() for n, c in self.discovered["attach"].items()}

        # --- 持久化：默认 JSON 历史 ---
        persistence = None
        pcls = self.discovered["persistence"].get("json_history")
        if pcls:
            persistence = pcls()

        self.services = {
            "ocr": ocr_inst,
            "translate": TranslateDispatcher(translate_engines, self.config.translate),
            "ai": ai_inst,
            "capture": capture_sources,
            "attach": attach_parsers,
            "persistence": persistence,
        }
        self.pipeline = Pipeline(self.bus, self.services, self.config.translate)
        return self

    def _discover(self, axis: str, base):
        return self.registry.discover(base, f"winocr.services.{axis}")

    # ------------------------------------------------------------------
    def _translate_llm_kwargs(self) -> dict:
        """大模型翻译引擎要注入的接口参数。

        单一真相：翻译连接（llm_connection）填了就优先，没填就跟随 AI 文本连接；
        连接里没填的字符串字段再继承主连接（ApiConfig.merged 已合并）。
        混元引擎用独立的 hunyuan 连接密钥。
        """
        t, a = self.config.translate, self.config.ai
        api = self.config.api
        conn = api.merged(t.llm_connection, a.text_connection)
        hun = api.get("hunyuan")
        return {
            "glm_api_key": conn.api_key if conn else "",
            "base_url": conn.base_url if conn else "",
            "model": conn.text_model if conn else "",
            "api_key": hun.api_key if hun else "",   # 混元用的是自己的密钥
            "max_output_tokens": t.llm_max_output_tokens,
            "retry_attempts": t.llm_retry_attempts,
            "retry_backoff": t.llm_retry_backoff,
        }

    def effective_translate_llm(self) -> dict:
        """UI 用：把「最终真正生效」的接口参数摊开给用户看，免得靠猜。"""
        kw = self._translate_llm_kwargs()
        return {
            "url": kw["base_url"],
            "model": kw["model"],
            "has_key": bool(kw["glm_api_key"]),
            "follow_ai": not bool(self.config.translate.llm_connection),
        }

    def _make_ocr(self):
        cls = self.discovered["ocr"].get(self.config.ocr.engine)
        if cls is None:                      # 配置写错了也要能启动
            for name, c in self.discovered["ocr"].items():
                cls = c
                print(f"[App] OCR 引擎 '{self.config.ocr.engine}' 未找到，回退到 '{name}'")
                break
        if cls is None:
            return None
        inst = cls()
        self._configure_ocr(inst)
        return inst

    def _cloud_ocr_kwargs(self) -> dict:
        """云端视觉 OCR 当前生效的接口参数（按 cloud_connection 解析连接）。

        注入与 UI 测试共用：唯一真相来源，避免「测试用的参数」和
        「实际请求用的参数」不一致。
        """
        o = self.config.ocr
        conn = self.config.api.merged(o.cloud_connection, "")
        return {
            "api_key": conn.api_key if conn else "",
            "base_url": conn.base_url if conn else "",
            "model": conn.vision_model if conn else "",
            "max_output_tokens": o.cloud_max_output_tokens,
            "retry_attempts": o.cloud_retry_attempts,
            "retry_backoff": o.cloud_retry_backoff,
            "timeout": o.cloud_timeout,
        }

    def _configure_ocr(self, inst) -> None:
        """按连接解析云端 OCR 参数并注入（cloud_connection 留空 = 关闭）。"""
        kw = self._cloud_ocr_kwargs()
        o = self.config.ocr
        inst.configure(preprocess=o.preprocess, model_type=o.model_type,
                       cloud_api_key=kw["api_key"], cloud_base_url=kw["base_url"],
                       cloud_model=kw["model"],
                       cloud_max_output_tokens=kw["max_output_tokens"],
                       cloud_retry_attempts=kw["retry_attempts"],
                       cloud_retry_backoff=kw["retry_backoff"],
                       cloud_timeout=kw["timeout"])

    def _ai_connections(self) -> dict:
        """按 AI 配置解析文本/视觉两个连接（视觉缺字段继承文本主连接）。"""
        a = self.config.ai
        api = self.config.api
        text = api.resolve(a.text_connection)
        vision = api.merged(a.vision_connection, a.text_connection)
        return {"text": text, "vision": vision}

    def _make_ai(self):
        cls = self.discovered["ai"].get(self.config.ai.provider)
        if cls is None:
            return None
        inst = cls()
        self._configure_ai(inst)
        return inst

    def _configure_ai(self, inst) -> None:
        a = self.config.ai
        conns = self._ai_connections()
        text = conns["text"]
        vision = conns["vision"] or text
        if text is not None:
            inst.set_api_key(text.api_key)
            inst.set_base_url(text.base_url)
        inst.set_models(text_model=(text.text_model if text else ""),
                        vision_model=(vision.vision_model if vision else ""))
        inst.set_vision_config(base_url=(vision.base_url if vision else ""),
                               api_key=(vision.api_key if vision else ""),
                               model=(vision.vision_model if vision else ""))
        if text is not None:
            inst.set_limits(max_output_tokens=text.max_output_tokens,
                            max_context_tokens=text.max_context_tokens,
                            max_turns=text.max_turns,
                            retry_attempts=text.retry_attempts,
                            retry_backoff=text.retry_backoff,
                            timeout=text.timeout,
                            temperature=text.temperature,
                            top_p=text.top_p)

    # ------------------------------------------------------------------
    # 运行期变更（配置改了必须一处生效，杜绝「改了没重载」）
    # ------------------------------------------------------------------
    def apply_config(self, save: bool = True) -> None:
        """把当前 self.config 重新注入所有已实例化的服务。"""
        ai = self.services.get("ai")
        if ai is not None:
            self._configure_ai(ai)

        kw = self._translate_llm_kwargs()
        for eng in getattr(self, "translate_engines", {}).values():
            eng.set_config(**kw)
        disp = self.services.get("translate")
        if disp is not None:
            disp.config = self.config.translate
        ocr = self.services.get("ocr")
        if ocr is not None:
            self._configure_ocr(ocr)
        if save:
            try:
                self.config.save()
            except Exception as e:
                print(f"[配置] 保存失败: {e}")
        self.bus.publish(Events.CONFIG_CHANGED, self.config)

    def start_hotkeys(self, handlers: dict) -> bool:
        """注册全局热键。handlers: {动作名: 回调}。失败不影响程序运行。"""
        from ..services.hotkey import HotkeyService
        self.hotkeys = HotkeyService(self.config.hotkey, self.bus)
        return self.hotkeys.register(handlers)

    # ------------------------------------------------------------------
    # 自检（doctor）：一眼看清哪一轴缺依赖
    # ------------------------------------------------------------------
    def describe(self) -> dict:
        out = {}
        for axis, classes in self.discovered.items():
            items = []
            for name, cls in classes.items():
                inst = None
                if axis == "translate":
                    inst = self.translate_engines.get(name)
                elif axis == "ocr" and self.services.get("ocr") is not None \
                        and getattr(self.services["ocr"], "name", None) == name:
                    inst = self.services["ocr"]
                elif axis == "ai":
                    inst = self.services.get("ai")
                elif axis == "capture":
                    inst = (self.services.get("capture") or {}).get(name)
                elif axis == "attach":
                    inst = (self.services.get("attach") or {}).get(name)
                ok = None
                if inst is not None and hasattr(inst, "available"):
                    try:
                        ok = bool(inst.available())
                    except Exception:
                        ok = False
                items.append({"name": name,
                              "display": getattr(cls, "display_name", name),
                              "available": ok})
            out[axis] = items
        return out

    # ------------------------------------------------------------------
    def attach_ui(self, ui_adapter) -> None:
        self.ui = ui_adapter
        ui_adapter.bind(self)

    def start(self) -> None:
        if self.ui is not None:
            self.ui.run()
        else:
            print("[App] 未挂载 UI 适配器（无界面模式）")

    def shutdown(self) -> None:
        if self.hotkeys is not None:
            self.hotkeys.unregister_all()
        self.bus.clear()
