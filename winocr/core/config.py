# -*- coding: utf-8 -*-
"""单一配置模型 — 取代 WinOCR2.0 四散的配置机制。

旧版问题：config_local.py（可执行的 Python！）、config_v6.yaml、api_settings.py、
hotkey_settings.py 四套机制并存，字段分散、无类型约束、互相覆盖顺序全靠记忆。
更糟的是 config_local.py 会被 exec 执行 —— 配置文件拥有任意代码执行权限。

3.0：一个强 schema 的 AppConfig，从单一 TOML 加载（纯数据，不可执行），
全程类型化，UI 与 CLI 共用，改一处即可。缺字段自动回落默认值，永不因配置崩溃。

3.1（连接抽象）：把「API 连接」从功能字段里抽出来 —— 每个平台（智谱/混元/
SiliconFlow/自建 vLLM…）是一个 ``[api.<name>]`` 连接，AI 对话 / 大模型翻译 /
云端视觉 OCR 只通过连接名引用它。旧配置的散落字段（glm_api_key 等）在加载时
自动迁移成连接，无需用户手改。
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from typing import Any, Dict, List, Optional


# ======================================================================
# API 连接 —— 一个可复用的 OpenAI 兼容接口
# ======================================================================
@dataclass
class ApiConnection:
    """一个 OpenAI 兼容接口连接：地址/密钥/模型/参数一次定义，多处引用。

    语义约定：
    - ``base_url`` / ``text_model`` / ``vision_model`` 留空 → 由引擎内置默认兜底
      （glm 引擎默认智谱官方地址与 glm-4-flash，视觉连接留空自动跟随文本连接）。
    - 翻译 / 云端 OCR 引用连接时，连接里没填的字符串字段会自动继承
      「主连接」（AI 文本对话用的连接）的对应字段，见 ``ApiConfig.merged``。
    """
    name: str = ""                # 连接名（TOML 里的 [api.<name>] 键，不落盘字段）
    base_url: str = ""            # 完整 chat/completions 地址；空 → 引擎默认
    api_key: str = ""
    text_model: str = ""          # 文本任务：AI 文本对话 / 大模型翻译
    vision_model: str = ""        # 视觉任务：AI 带图对话 / 云端视觉 OCR
    # --- 限流 / 上下文保护（AI 对话主用；翻译与 OCR 可在功能页单独覆盖）---
    max_output_tokens: int = 2048
    max_context_tokens: int = 32768
    max_turns: int = 12
    retry_attempts: int = 3
    retry_backoff: float = 1.5
    timeout: int = 60
    temperature: float = 0.7
    top_p: float = 0.9

    def to_dict(self) -> dict:
        """不含 name —— name 是连接在 [api.<name>] 里的键。"""
        return {f.name: getattr(self, f.name) for f in fields(ApiConnection)
                if f.name != "name"}

    @classmethod
    def from_dict(cls, name: str, raw: dict) -> "ApiConnection":
        raw = raw or {}
        kwargs: Dict[str, Any] = {"name": name}
        for f in fields(ApiConnection):
            if f.name == "name":
                continue
            if f.name in raw:
                kwargs[f.name] = _coerce(raw[f.name], f.type)
        return cls(**kwargs)


class ApiConfig:
    """所有连接的集合。功能通过连接名引用；缺失连接绝不抛错（回落默认）。"""

    def __init__(self, default_connection: str = "glm",
                 connections: Optional[Dict[str, ApiConnection]] = None) -> None:
        self.default_connection = default_connection or "glm"
        self.connections: Dict[str, ApiConnection] = connections or {}

    # ---- 默认：预置 glm 与 hunyuan 两个空连接（字段留空由引擎兜底）----
    @classmethod
    def defaults(cls) -> "ApiConfig":
        return cls(connections={
            "glm": ApiConnection(name="glm"),
            "hunyuan": ApiConnection(name="hunyuan"),
        })

    def names(self) -> List[str]:
        return list(self.connections.keys())

    def get(self, name: str) -> Optional[ApiConnection]:
        return self.connections.get(name or "")

    def ensure(self, name: str) -> ApiConnection:
        conn = self.connections.get(name or "")
        if conn is None:
            conn = ApiConnection(name=name)
            self.connections[name] = conn
        return conn

    def resolve(self, name: str = "") -> Optional[ApiConnection]:
        """按引用解析：空名 → default_connection → 第一个连接；都没有 → None。"""
        name = (name or "").strip() or self.default_connection
        conn = self.get(name)
        if conn is not None:
            return conn
        for c in self.connections.values():
            return c
        return None

    def merged(self, name: str = "", fallback: str = "") -> Optional[ApiConnection]:
        """连接 + 字段级继承：name 连接没填的字符串字段，用 fallback 连接的补上。

        name 为空 → 直接等于 fallback 连接（「跟随」语义）；fallback 为空 → 无继承。
        用于翻译 / 云端 OCR / AI 视觉连接：显式连接只管自己特化的字段，
        地址 / 密钥等没写就继承主连接，避免重复配置。
        """
        if not (name or "").strip():
            name = fallback
        if not (name or "").strip():
            return None
        conn = self.get(name)
        base = self.get(fallback) if fallback and fallback != name else None
        if conn is None:
            return base
        if base is None:
            return conn
        kwargs: Dict[str, Any] = {"name": conn.name}
        for f in fields(ApiConnection):
            if f.name == "name":
                continue
            v = getattr(conn, f.name)
            if _is_str_field(f) and not str(v or "").strip():
                v = getattr(base, f.name)      # 字符串空 → 继承主连接
            kwargs[f.name] = v
        return ApiConnection(**kwargs)

    # ---- 序列化 ----
    def to_dict(self) -> dict:
        out: Dict[str, Any] = {"default_connection": self.default_connection}
        for name, conn in self.connections.items():
            out[name] = conn.to_dict()
        return out

    @classmethod
    def from_dict(cls, raw: Optional[dict]) -> "ApiConfig":
        raw = raw or {}
        default_cn = str(raw.get("default_connection", "")).strip() or "glm"
        conns: Dict[str, ApiConnection] = {}
        for k, v in raw.items():
            if k == "default_connection":
                continue
            if isinstance(v, dict):
                conns[k] = ApiConnection.from_dict(k, v)
        if not conns:
            return cls.defaults()
        return cls(default_connection=default_cn, connections=conns)

    def merge_legacy(self, legacy: Dict[str, ApiConnection]) -> None:
        """旧字段迁移进连接：不存在的连接直接添加；已存在的只补空缺。

        字符串字段：现有为空才补（默认预置连接是空的，迁移填上用户旧值；
        新配置显式写过的非空值保持优先）。
        数字字段：legacy 里为 None 表示旧配置没写这一项，跳过不覆盖。
        """
        for name, conn in legacy.items():
            existing = self.connections.get(name)
            if existing is None:
                self.connections[name] = _normalize_conn(conn)
                continue
            for f in fields(ApiConnection):
                if f.name == "name":
                    continue
                new_v = getattr(conn, f.name)
                if new_v is None:
                    continue
                if _is_str_field(f):
                    if not str(getattr(existing, f.name) or "").strip():
                        setattr(existing, f.name, new_v)
                else:
                    setattr(existing, f.name, new_v)


# ======================================================================
# 功能配置 —— 不再直接存 API 字段，只引用连接名
# ======================================================================
@dataclass
class OcrConfig:
    engine: str = "rapidocr"
    preprocess: bool = True           # 小图放大/对比度增强（代码截图智能保留彩色）
    model_type: str = "tiny"          # tiny / small / medium
    # --- 云端视觉 OCR（引用 [api.*] 连接；留空 = 关闭云端 OCR）---
    cloud_connection: str = ""        # 例："glm" —— 用 glm 连接的视觉模型
    cloud_max_output_tokens: int = 4096
    cloud_retry_attempts: int = 3
    cloud_retry_backoff: float = 1.5
    cloud_timeout: int = 60


@dataclass
class TranslateConfig:
    engine: str = "auto"              # auto=回退链 / 指定单引擎
    target: str = "en"                # 默认译向（中→英）
    auto_translate: bool = True       # OCR 完成后自动翻译
    fallback_order: List[str] = field(
        default_factory=lambda: ["argos", "glm", "hunyuan", "bing", "mymemory"]
    )
    # --- 大模型翻译（glm 引擎）用哪个连接；留空 = 跟随 AI 文本连接 ---
    # 常见诉求：对话用贵而强的模型（Qwen3-8B），翻译用快而便宜的（glm-4-flash）。
    # 各自指向不同连接即可；连接里没填的字段自动继承主连接。
    llm_connection: str = ""          # 例："glm-translate" / "glm"
    llm_max_output_tokens: int = 1024
    llm_retry_attempts: int = 3
    llm_retry_backoff: float = 1.5


@dataclass
class AiConfig:
    provider: str = "glm"
    # 对话用哪些连接：文本连接是「主连接」，视觉连接留空 = 跟随文本连接。
    text_connection: str = "glm"
    vision_connection: str = ""       # 留空 → 跟随 text_connection


@dataclass
class HotkeyConfig:
    snap_extract: str = "ctrl+shift+a"
    extract: str = "ctrl+shift+x"
    translate: str = "ctrl+shift+t"
    switch_engine: str = "ctrl+shift+e"
    quit: str = "ctrl+shift+q"
    enabled: bool = True


@dataclass
class UiConfig:
    mode: str = "simple"              # simple / advanced
    theme: str = "light"
    font_size: int = 10
    window_size: str = "820x600"


@dataclass
class AppConfig:
    ocr: OcrConfig = field(default_factory=OcrConfig)
    translate: TranslateConfig = field(default_factory=TranslateConfig)
    ai: AiConfig = field(default_factory=AiConfig)
    api: ApiConfig = field(default_factory=ApiConfig.defaults)
    hotkey: HotkeyConfig = field(default_factory=HotkeyConfig)
    ui: UiConfig = field(default_factory=UiConfig)

    # 运行期记录来源文件，save() 无参即可回写
    _source_path: Optional[str] = field(default=None, repr=False, compare=False)

    # ---------------- 构造 ----------------
    @classmethod
    def defaults(cls) -> "AppConfig":
        return cls()

    def sections(self):
        return [("ocr", self.ocr), ("translate", self.translate), ("ai", self.ai),
                ("api", self.api), ("hotkey", self.hotkey), ("ui", self.ui)]

    def to_dict(self) -> dict:
        d: Dict[str, Any] = {}
        for name, obj in self.sections():
            if name == "api":
                d[name] = obj.to_dict()
            else:
                d[name] = asdict(obj)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "AppConfig":
        """按字段名安全构造：未知键忽略、类型不符自动纠正，坏配置不会让程序崩溃。"""
        def build(dc_cls, raw):
            raw = raw or {}
            kwargs = {}
            for f in fields(dc_cls):
                if f.name not in raw:
                    continue
                val = raw[f.name]
                kwargs[f.name] = _coerce(val, f.type)
            return dc_cls(**kwargs)

        cfg = cls(
            ocr=build(OcrConfig, d.get("ocr")),
            translate=build(TranslateConfig, d.get("translate")),
            ai=build(AiConfig, d.get("ai")),
            api=ApiConfig.from_dict(d.get("api")),
            hotkey=build(HotkeyConfig, d.get("hotkey")),
            ui=build(UiConfig, d.get("ui")),
        )
        cfg._apply_legacy_migration(d)
        return cfg

    # ---------------- 旧配置自动迁移（3.0 → 3.1） ----------------
    def _apply_legacy_migration(self, d: dict) -> None:
        """把 3.0 散落的 API 字段（glm_api_key / cloud_* 等）迁移成连接。

        只补空缺：新格式显式写的字段 / 连接一律优先，迁移不覆盖。
        迁移出的连接：glm（主）、glm-vision（AI 视觉独立）、glm-translate
        （翻译独立）、cloud-ocr（云端 OCR）、hunyuan（混元）。
        """
        ai_raw = d.get("ai") or {}
        tr_raw = d.get("translate") or {}
        oc_raw = d.get("ocr") or {}
        legacy: Dict[str, ApiConnection] = {}

        # --- 主连接：glm（地址/Key/模型/限流）---
        glm = ApiConnection(
            name="glm",
            base_url=_s(ai_raw.get("glm_base_url")),
            api_key=_s(ai_raw.get("glm_api_key")),
            text_model=_s(ai_raw.get("glm_text_model")),
            vision_model=_s(ai_raw.get("glm_vision_model")),
            max_output_tokens=_i_opt(ai_raw.get("max_output_tokens"), 2048),
            max_context_tokens=_i_opt(ai_raw.get("max_context_tokens"), 32768),
            max_turns=_i_opt(ai_raw.get("max_turns"), 12),
            retry_attempts=_i_opt(ai_raw.get("retry_attempts"), 3),
            retry_backoff=_f_opt(ai_raw.get("retry_backoff"), 1.5),
            timeout=_i_opt(ai_raw.get("timeout"), 60),
            temperature=_f_opt(ai_raw.get("temperature"), 0.7),
            top_p=_f_opt(ai_raw.get("top_p"), 0.9),
        )
        legacy["glm"] = glm

        # --- AI 视觉独立连接 ---
        if _s(ai_raw.get("glm_vision_base_url")) or _s(ai_raw.get("glm_vision_api_key")):
            legacy["glm-vision"] = ApiConnection(
                name="glm-vision",
                base_url=_s(ai_raw.get("glm_vision_base_url")),
                api_key=_s(ai_raw.get("glm_vision_api_key")),
                vision_model=_s(ai_raw.get("glm_vision_model")),
            )
            if not _s(getattr(self.ai, "vision_connection", "")):
                self.ai.vision_connection = "glm-vision"

        # --- 翻译独立连接 ---
        if (_s(tr_raw.get("glm_base_url")) or _s(tr_raw.get("glm_model"))
                or _s(tr_raw.get("glm_api_key"))):
            legacy["glm-translate"] = ApiConnection(
                name="glm-translate",
                base_url=_s(tr_raw.get("glm_base_url")),
                api_key=_s(tr_raw.get("glm_api_key")),
                text_model=_s(tr_raw.get("glm_model")),
            )
            if not _s(getattr(self.translate, "llm_connection", "")):
                self.translate.llm_connection = "glm-translate"

        # --- 云端 OCR 连接 ---
        if _s(oc_raw.get("cloud_api_key")):
            legacy["cloud-ocr"] = ApiConnection(
                name="cloud-ocr",
                base_url=_s(oc_raw.get("cloud_base_url")),
                api_key=_s(oc_raw.get("cloud_api_key")),
                vision_model=_s(oc_raw.get("cloud_model")),
                max_output_tokens=_i_opt(oc_raw.get("cloud_max_output_tokens"), 4096),
                retry_attempts=_i_opt(oc_raw.get("cloud_retry_attempts"), 3),
                retry_backoff=_f_opt(oc_raw.get("cloud_retry_backoff"), 1.5),
                timeout=_i_opt(oc_raw.get("cloud_timeout"), 60),
            )
            if not _s(getattr(self.ocr, "cloud_connection", "")):
                self.ocr.cloud_connection = "cloud-ocr"

        # --- 混元 ---
        if _s(ai_raw.get("hunyuan_api_key")):
            legacy["hunyuan"] = ApiConnection(
                name="hunyuan", api_key=_s(ai_raw.get("hunyuan_api_key")))

        self.api.merge_legacy(legacy)

    # ---------------- 加载 ----------------
    @classmethod
    def load(cls, path: Optional[str] = None) -> "AppConfig":
        from .paths import config_path
        p = path or str(config_path())
        if not os.path.isfile(p):
            cfg = cls.defaults()
            cfg._source_path = p
            return cfg
        try:
            raw = _read_toml(p)
            cfg = cls.from_dict(raw)
        except Exception as e:
            print(f"[配置] 解析失败，使用默认值：{e}")
            cfg = cls.defaults()
        cfg._source_path = p
        cfg._apply_env_overrides()
        return cfg

    def _apply_env_overrides(self) -> None:
        """环境变量覆盖（CI / 临时调试友好，且 API Key 不必落盘）。"""
        env_key = os.environ.get("GLM_API_KEY") or os.environ.get("WINOCR_GLM_API_KEY")
        if env_key:
            conn = self.api.get("glm")
            if conn is not None:
                conn.api_key = env_key.strip()
            else:
                self.api.connections["glm"] = ApiConnection(
                    name="glm", api_key=env_key.strip())
        mt = os.environ.get("WINOCR_MODEL_TYPE")
        if mt:
            self.ocr.model_type = mt.strip()

    # ---------------- 保存 ----------------
    def save(self, path: Optional[str] = None) -> str:
        """写出可读 TOML。字面量严格按 TOML 规范（bool 小写、数字裸写）。"""
        from .paths import config_path
        p = path or self._source_path or str(config_path())
        lines = ["# WinOCR 3.0 配置文件（纯数据，程序不会执行它）", ""]
        for name, obj in self.sections():
            if name == "api":
                lines.append("[api]")
                lines.append(f"default_connection = {_toml_literal(obj.default_connection)}")
                lines.append("")
                for cname, conn in obj.connections.items():
                    lines.append(f"[api.{cname}]")
                    for k, v in conn.to_dict().items():
                        lines.append(f"{k} = {_toml_literal(v)}")
                    lines.append("")
            else:
                lines.append(f"[{name}]")
                for k, v in asdict(obj).items():
                    lines.append(f"{k} = {_toml_literal(v)}")
                lines.append("")
        os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        self._source_path = p
        return p


# ---------------- 工具函数 ----------------

def _normalize_conn(conn: ApiConnection) -> ApiConnection:
    """把迁移产生的连接里的 None 字段归一为 dataclass 默认值。"""
    for f in fields(ApiConnection):
        if f.name == "name":
            continue
        if getattr(conn, f.name) is None:
            setattr(conn, f.name, f.default)
    return conn


def _is_str_field(f) -> bool:
    """字段类型是否为 str（兼容 from __future__ import annotations 的字符串注解）。"""
    return f.type is str or str(f.type) in ("str", "'str'", "Optional[str]")


def _s(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _i(v: Any, default: int) -> int:
    try:
        return int(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _f(v: Any, default: float) -> float:
    try:
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _i_opt(v: Any, default: int) -> Optional[int]:
    """旧配置没写数字字段 → None（迁移时跳过该项，保留目标连接现有值）。"""
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _f_opt(v: Any, default: float) -> Optional[float]:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _toml_literal(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"          # 关键：不能写成 Python 的 True
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_literal(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _coerce(val: Any, type_hint: Any) -> Any:
    """把 TOML 读出来的值纠正为字段声明的类型（字符串化的 true/1 也能吃下）。"""
    hint = str(type_hint)
    if "bool" in hint:
        if isinstance(val, bool):
            return val
        return str(val).strip().lower() in ("true", "1", "yes", "on")
    if "int" in hint and "List" not in hint:
        try:
            return int(val)
        except (TypeError, ValueError):
            return 0
    if "float" in hint and "List" not in hint:
        try:
            return float(val)
        except (TypeError, ValueError):
            return 0.0
    if "List" in hint or "list" in hint:
        if isinstance(val, list):
            return [str(x) for x in val]
        return [s.strip() for s in str(val).strip("[]").split(",") if s.strip()]
    return str(val)


def _read_toml(path: str) -> dict:
    try:
        import tomllib                      # Python 3.11+
        with open(path, "rb") as f:
            return tomllib.load(f)
    except ModuleNotFoundError:
        return _read_minimal_toml(path)


def _read_minimal_toml(path: str) -> dict:
    """<3.11 回退：浅层 [section] + 标量/数组，支持 [a.b] 嵌套表，覆盖本配置足矣。"""
    import re
    out: Dict[str, Any] = {}

    def _ensure_table(d: dict, parts: list) -> dict:
        node = d
        for part in parts:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        return node

    with open(path, "r", encoding="utf-8") as f:
        section: Optional[list] = None
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^\[(.+)\]$", line)
            if m:
                section = [s.strip() for s in m.group(1).split(".")]
                _ensure_table(out, section)
                continue
            if "=" in line and section:
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if v.startswith("[") and v.endswith("]"):
                    parsed: Any = [x.strip().strip('"').strip("'")
                                   for x in v[1:-1].split(",") if x.strip()]
                elif v.lower() in ("true", "false"):
                    parsed = v.lower() == "true"
                elif re.fullmatch(r"-?\d+", v):
                    parsed = int(v)
                else:
                    parsed = v.strip('"').strip("'")
                node = _ensure_table(out, section[:-1])
                node[section[-1]][k] = parsed
    return out
