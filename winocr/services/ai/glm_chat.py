# -*- coding: utf-8 -*-
"""GLM 对话提供方（移植自 WinOCR2.0/engines/glm_chat.py，含多模态）。

只用标准库，不引入 SDK。底层请求统一走
``winocr.services.openai_compatible`` 的共享客户端，因此：
- 文本 / 视觉可分别使用任意 OpenAI 兼容接口（URL、Key、模型名独立）；
- 自动 429 退避重试、超时、max_tokens 全部只实现一次。

相比 2.0 的实质改进：
- 历史里不保留图片的 base64，只留一句占位描述（避免请求体随轮次膨胀到几 MB）；
- 历史按「对话轮次」+「上下文 token 上限」双阈值裁剪，防触发长度上限被关；
- 视觉连接可独立于文本连接配置（不同平台 / 不同 Key）。
"""
from __future__ import annotations

from typing import List

from .base import AiProvider
from ...core.types import ChatMessage
from ..openai_compatible import (
    OpenAIClientConfig,
    OpenAICompatibleClient,
)

_DEFAULT_SYSTEM = (
    "你是 WinOCR 的 AI 助手，帮助用户理解截图识别出的文字、文档与图片内容。"
    "请用用户使用的语言作答，简洁、准确、直接给结论。"
)


class GlmChatProvider(AiProvider):
    name = "glm"
    display_name = "智谱 GLM-4（文本 + 视觉）"
    supports_vision = True

    DEFAULT_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    DEFAULT_TEXT_MODEL = "glm-4-flash"
    DEFAULT_VISION_MODEL = "glm-4v-flash"

    def __init__(self) -> None:
        self.api_key = ""
        # 文本侧连接配置（跟随「AI / 密钥」页）
        self._text_cfg = OpenAIClientConfig(
            api_key="", base_url=self.DEFAULT_URL, model=self.DEFAULT_TEXT_MODEL)
        # 视觉侧连接配置：默认地址/Key 复用文本侧，仅模型名不同（见 _sync_vision）
        self._vision_cfg = OpenAIClientConfig(
            api_key="", base_url="", model=self.DEFAULT_VISION_MODEL)
        self.text_client = OpenAICompatibleClient(self._text_cfg)
        self.vision_client = OpenAICompatibleClient(self._vision_cfg)
        self.system_prompt = _DEFAULT_SYSTEM
        self._messages: List[dict] = []

        # 视觉侧哪些字段是用户「显式」指定的。
        # 没显式指定的字段才继承文本侧（URL / Key 各自独立判定，
        # 因此「只填视觉 Key、URL 仍跟随文本」这类部分覆盖也成立）。
        self._vision_explicit_url = False
        self._vision_explicit_key = False

        # ---- 限流 / 上下文保护（可被用户配置覆盖）----
        self.max_output_tokens = 2048
        self.max_context_tokens = 32768       # 粗略上限，超了就裁剪历史
        self.max_turns = 12                    # 保留的最大对话轮次
        self.temperature = 0.7                 # 采样温度（可经连接配置）
        self.top_p = 0.9                       # 核采样（可经连接配置）
        self._sync_vision_defaults()

    # ------------------------------------------------------------------
    # 配置
    # ------------------------------------------------------------------
    def set_api_key(self, key: str) -> None:
        self.api_key = (key or "").strip()
        self._text_cfg.api_key = self.api_key
        # 重新同步视觉侧（仅继承未显式指定的字段，不会锁定视觉专属 URL/Key）。
        self._sync_vision_defaults()

    def set_models(self, text_model: str = "", vision_model: str = "") -> None:
        """模型名开放填写。留空回落内置默认。"""
        if text_model and text_model.strip():
            self._text_cfg.model = text_model.strip()
        if vision_model and vision_model.strip():
            self._vision_cfg.model = vision_model.strip()

    def set_base_url(self, url: str = "") -> None:
        """文本侧 Base URL。留空回落智谱官方。"""
        self._text_cfg.base_url = (url or "").strip() or self.DEFAULT_URL
        self._sync_vision_defaults()

    def set_vision_config(self, base_url: str = "", api_key: str = "",
                          model: str = "") -> None:
        """视觉侧可独立指定接口（不同平台 / 不同 Key）。

        未显式填写的字段（URL / Key 各自独立判定）继续复用文本侧当前值；
        只有用户真正写过的字段才会锁定为视觉专属。模型名同理。
        """
        if base_url is not None and base_url.strip():
            self._vision_cfg.base_url = base_url.strip()
            self._vision_explicit_url = True
        if api_key is not None and api_key.strip():
            self._vision_cfg.api_key = api_key.strip()
            self._vision_explicit_key = True
        if model and model.strip():
            self._vision_cfg.model = model.strip()
        self._sync_vision_defaults()

    def _sync_vision_defaults(self) -> None:
        """视觉未显式指定的字段 → 复用文本侧当前值（每次调用都重新跟随，
        因此后改文本 URL / Key 也能正确同步）。"""
        if not self._vision_explicit_url:
            self._vision_cfg.base_url = self._text_cfg.base_url
        if not self._vision_explicit_key:
            self._vision_cfg.api_key = self._text_cfg.api_key
        # 限流参数：视觉侧与文本侧保持一致（一处调控全局）
        for attr in ("timeout", "max_output_tokens", "retry_attempts",
                     "retry_backoff", "max_image_side"):
            setattr(self._vision_cfg, attr, getattr(self._text_cfg, attr))

    def set_limits(self, max_output_tokens=None, max_context_tokens=None,
                   max_turns=None, retry_attempts=None, retry_backoff=None,
                   timeout=None, max_image_side=None, temperature=None,
                   top_p=None) -> None:
        """统一注入限流 / 上下文保护参数。"""
        if max_output_tokens is not None:
            self.max_output_tokens = max_output_tokens
            self._text_cfg.max_output_tokens = max_output_tokens
            self._vision_cfg.max_output_tokens = max_output_tokens
        if max_context_tokens is not None:
            self.max_context_tokens = max_context_tokens
        if max_turns is not None:
            self.max_turns = max_turns
        if retry_attempts is not None:
            self._text_cfg.retry_attempts = retry_attempts
            self._vision_cfg.retry_attempts = retry_attempts
        if retry_backoff is not None:
            self._text_cfg.retry_backoff = retry_backoff
            self._vision_cfg.retry_backoff = retry_backoff
        if timeout is not None:
            self._text_cfg.timeout = timeout
            self._vision_cfg.timeout = timeout
        if max_image_side is not None:
            self._text_cfg.max_image_side = max_image_side
            self._vision_cfg.max_image_side = max_image_side
        if temperature is not None:
            self.temperature = float(temperature)
        if top_p is not None:
            self.top_p = float(top_p)

    # ------------------------------------------------------------------
    # 运行时
    # ------------------------------------------------------------------
    def available(self) -> bool:
        return bool(self.api_key)

    def clear_history(self) -> None:
        self._messages.clear()

    def get_history(self) -> List[dict]:
        return list(self._messages)

    def chat(self, msg: ChatMessage) -> str:
        if not self.api_key:
            raise RuntimeError("GLM API Key 未配置，请在「API 设置」中填写")

        images = [i for i in (msg.images or []) if i is not None]
        docs = [t for t in (msg.attachments_text or []) if t and t.strip()]

        full_text = msg.text or ""
        if docs:
            blob = "\n\n".join(docs)
            full_text = (f"{msg.text or ''}\n\n"
                         f"以下是用户附加的文件内容，请结合它回答：\n\n{blob}")

        if images:
            client = self.vision_client
            user_msg = OpenAICompatibleClient.multimodal_user_message(full_text, images)
            history_entry = {"role": "user",
                             "content": f"[图片 x{len(images)}] {full_text}"}
        else:
            client = self.text_client
            user_msg = {"role": "user", "content": full_text}
            history_entry = {"role": "user", "content": full_text}

        request_messages = self._history_for_request() + [user_msg]
        reply = client.complete(request_messages, system_prompt=self.system_prompt,
                                temperature=self.temperature, top_p=self.top_p)
        self._messages.append(history_entry)
        self._messages.append({"role": "assistant", "content": reply})
        self._trim_history()
        return reply

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _history_for_request(self) -> List[dict]:
        return list(self._messages)

    def _trim_history(self) -> None:
        """双阈值裁剪：先按轮次，再按上下文 token 估算（字符数 / 4）。

        既防止对话无限变长触发长度上限，也避免一轮超长把历史撑爆。
        """
        if len(self._messages) > self.max_turns * 2:
            self._messages = self._messages[-self.max_turns * 2:]
        limit = int(self.max_context_tokens * 4 * 0.8)   # 留 20% 余量给输出
        total = sum(len(m.get("content") or "")
                    for m in self._messages
                    if isinstance(m.get("content"), str))
        while total > limit and len(self._messages) > 2:
            removed = self._messages.pop(0)
            if isinstance(removed.get("content"), str):
                total -= len(removed["content"])
