# -*- coding: utf-8 -*-
"""翻译侧大模型接口配置（连接抽象版）：跟随 AI 连接 / 独立连接覆盖 / 字段级继承。

这块最容易出的错是「改了配置不生效」和「清空后回不去默认」，
所以三条语义都要有测试盯着。连接抽象下：
- 翻译连接留空 → 完全跟随 AI 文本连接；
- 翻译连接只填部分字段 → 空字段逐项继承 AI 文本连接；
- 旧版散落字段（glm_api_key 等）→ 加载时自动迁移成连接（见 test_legacy_migration）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from winocr.core import App, AppConfig                     # noqa: E402
from winocr.services.translate.glm import GlmEngine        # noqa: E402


def _app(**fields):
    cfg = AppConfig()
    for k, v in fields.items():
        axis, _, field = k.partition("__")
        setattr(getattr(cfg, axis), field, v)
    return App(cfg).build()


def _set_conn(cfg, name, **kw):
    conn = cfg.api.ensure(name)
    for k, v in kw.items():
        setattr(conn, k, v)
    return conn


# ----------------------------------------------------------------------
# 引擎层：空串必须回落默认，而不是保留旧值
# ----------------------------------------------------------------------
def test_engine_defaults():
    e = GlmEngine()
    assert e._client().cfg.base_url == GlmEngine.DEFAULT_URL
    assert e._client().cfg.model == GlmEngine.DEFAULT_MODEL
    assert not e.available()


def test_engine_override_then_reset():
    e = GlmEngine()
    e.set_config(glm_api_key="k", base_url="https://api.siliconflow.cn/v1/chat/completions",
                 model="Qwen/Qwen3-8B")
    assert e._client().cfg.base_url.endswith("siliconflow.cn/v1/chat/completions")
    assert e._client().cfg.model == "Qwen/Qwen3-8B"
    assert e.available()

    # 用户把两个框清空 → 必须回到默认，不能残留上一次的值
    e.set_config(glm_api_key="k", base_url="", model="")
    assert e._client().cfg.base_url == GlmEngine.DEFAULT_URL
    assert e._client().cfg.model == GlmEngine.DEFAULT_MODEL


def test_engine_display_name_tracks_model():
    e = GlmEngine()
    e.set_config(model="glm-4-flash")
    assert "glm-4-flash" in e.display_name


# ----------------------------------------------------------------------
# 装配层：翻译连接留空 → 跟随 AI 文本连接
# ----------------------------------------------------------------------
def test_translate_inherits_ai_connection():
    cfg = AppConfig()
    _set_conn(cfg, "glm", api_key="AI-KEY",
              base_url="https://api.siliconflow.cn/v1/chat/completions",
              text_model="Qwen/Qwen3-8B")
    app = App(cfg).build()
    eng = app.translate_engines["glm"]
    assert eng.api_key == "AI-KEY"
    assert eng._client().cfg.base_url.endswith("siliconflow.cn/v1/chat/completions")
    assert eng._client().cfg.model == "Qwen/Qwen3-8B"

    eff = app.effective_translate_llm()
    assert eff["follow_ai"] is True
    assert eff["has_key"] is True


def test_translate_overrides_with_dedicated_connection():
    """对话用 Qwen，翻译用 glm-4-flash —— 翻译指向独立连接，AI 不受影响。"""
    cfg = AppConfig()
    _set_conn(cfg, "glm", api_key="AI-KEY",
              base_url="https://api.siliconflow.cn/v1/chat/completions",
              text_model="Qwen/Qwen3-8B")
    _set_conn(cfg, "glm-translate", api_key="T-KEY",
              base_url="https://open.bigmodel.cn/api/paas/v4/chat/completions",
              text_model="glm-4-flash")
    cfg.translate.llm_connection = "glm-translate"
    app = App(cfg).build()

    eng = app.translate_engines["glm"]
    assert eng.api_key == "T-KEY"
    assert eng._client().cfg.base_url.startswith("https://open.bigmodel.cn")
    assert eng._client().cfg.model == "glm-4-flash"

    # AI 对话侧不受翻译页影响
    ai = app.services.get("ai")
    if ai is not None:
        assert ai.text_client.cfg.model == "Qwen/Qwen3-8B"
        assert ai.text_client.cfg.base_url.endswith("siliconflow.cn/v1/chat/completions")

    assert app.effective_translate_llm()["follow_ai"] is False


def test_partial_override_falls_back_per_field():
    """翻译连接只覆盖模型名时，URL 与 Key 逐字段继承 AI 文本连接。"""
    cfg = AppConfig()
    _set_conn(cfg, "glm", api_key="AI-KEY",
              base_url="https://api.siliconflow.cn/v1/chat/completions",
              text_model="Qwen/Qwen3-8B")
    _set_conn(cfg, "glm-translate", text_model="Qwen/Qwen2.5-7B-Instruct")
    cfg.translate.llm_connection = "glm-translate"
    app = App(cfg).build()

    eng = app.translate_engines["glm"]
    assert eng._client().cfg.model == "Qwen/Qwen2.5-7B-Instruct"
    assert eng._client().cfg.base_url.endswith("siliconflow.cn/v1/chat/completions")   # 继承
    assert eng.api_key == "AI-KEY"                                   # 继承


def test_apply_config_reinjects_at_runtime():
    """运行期改连接必须立刻生效，且清空能回到默认。"""
    cfg = AppConfig()
    _set_conn(cfg, "glm", api_key="AI-KEY")
    cfg.translate.llm_connection = "glm-translate"
    _set_conn(cfg, "glm-translate", text_model="THUDM/GLM-Z1-9B-0414",
              base_url="https://api.siliconflow.cn/v1/chat/completions")
    app = App(cfg).build()
    eng = app.translate_engines["glm"]
    assert eng._client().cfg.model == "THUDM/GLM-Z1-9B-0414"

    # 清空翻译连接的模型与 URL → 回到主连接（AI-KEY / 无 URL → 引擎默认）
    conn = cfg.api.get("glm-translate")
    conn.text_model = ""
    conn.base_url = ""
    app.apply_config(save=False)
    assert eng._client().cfg.model == GlmEngine.DEFAULT_MODEL
    assert eng._client().cfg.base_url == GlmEngine.DEFAULT_URL


# ----------------------------------------------------------------------
# 配置持久化：连接字段要能存能读
# ----------------------------------------------------------------------
def test_connection_roundtrip(tmp_path):
    cfg = AppConfig()
    _set_conn(cfg, "glm", base_url="https://api.siliconflow.cn/v1/chat/completions",
              text_model="Qwen/Qwen3-8B", api_key="sk-abc",
              temperature=0.3, top_p=0.95)
    p = tmp_path / "config.toml"
    cfg.save(p)

    back = AppConfig.load(p)
    conn = back.api.get("glm")
    assert conn.base_url.endswith("/v1/chat/completions")
    assert conn.text_model == "Qwen/Qwen3-8B"
    assert conn.api_key == "sk-abc"
    assert conn.temperature == 0.3
    assert conn.top_p == 0.95


def test_hunyuan_key_not_clobbered_by_translate_override():
    """翻译页的 Key 只影响 glm 引擎，不能串到混元去。"""
    cfg = AppConfig()
    _set_conn(cfg, "hunyuan", api_key="HY-KEY")
    _set_conn(cfg, "glm-translate", api_key="T-KEY")
    cfg.translate.llm_connection = "glm-translate"
    app = App(cfg).build()
    assert app.translate_engines["hunyuan"].api_key == "HY-KEY"
    assert app.translate_engines["glm"].api_key == "T-KEY"


# ----------------------------------------------------------------------
# 旧配置自动迁移（3.0 → 3.1）
# ----------------------------------------------------------------------
def test_legacy_fields_migrate_to_connections():
    """3.0 的散落字段（glm_api_key / glm_base_url / cloud_* 等）加载时自动迁移成连接。"""
    cfg = AppConfig.from_dict({
        "ai": {"glm_api_key": "AI-KEY",
               "glm_base_url": "https://api.siliconflow.cn/v1/chat/completions",
               "glm_text_model": "Qwen/Qwen3-8B",
               "glm_vision_model": "glm-4v-flash",
               "glm_vision_base_url": "https://v/v1/chat/completions",
               "glm_vision_api_key": "VK",
               "hunyuan_api_key": "HY-KEY",
               "max_output_tokens": 999},
        "translate": {"glm_model": "t-model"},
        "ocr": {"cloud_api_key": "CK", "cloud_base_url": "https://c/v1/chat/completions"},
    })
    g = cfg.api.get("glm")
    assert g.api_key == "AI-KEY"
    assert g.text_model == "Qwen/Qwen3-8B"
    assert g.vision_model == "glm-4v-flash"
    assert g.max_output_tokens == 999
    assert cfg.ai.vision_connection == "glm-vision"
    assert cfg.api.get("glm-vision").api_key == "VK"
    assert cfg.translate.llm_connection == "glm-translate"
    assert cfg.api.get("glm-translate").text_model == "t-model"
    assert cfg.ocr.cloud_connection == "cloud-ocr"
    assert cfg.api.get("cloud-ocr").api_key == "CK"
    assert cfg.api.get("hunyuan").api_key == "HY-KEY"

    # 迁移结果保存后加载，连接保持（幂等）
    import tempfile
    p = tempfile.mktemp(suffix=".toml")
    try:
        cfg.save(p)
        back = AppConfig.load(p)
        assert back.api.get("glm").api_key == "AI-KEY"
        assert back.translate.llm_connection == "glm-translate"
        assert back.ocr.cloud_connection == "cloud-ocr"
    finally:
        os.remove(p)
