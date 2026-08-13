# -*- coding: utf-8 -*-
"""MyMemory 免费在线翻译（免 Key，单次请求有长度限制，作为最后兜底）。"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

from .base import TranslateEngine


class MyMemoryEngine(TranslateEngine):
    name = "mymemory"
    display_name = "MyMemory（免 Key 兜底）"
    online = True

    def __init__(self) -> None:
        self.url = "https://api.mymemory.translated.net/get"
        self.max_chunk = 480
        self._lang_map = {"zh-CN": "zh-CN", "zh": "zh-CN", "en": "en",
                          "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
                          "es": "es", "ru": "ru"}

    def available(self) -> bool:
        return True

    def translate(self, text: str, source: str, target: str) -> str:
        params = urllib.parse.urlencode({
            "q": text[:self.max_chunk],
            "langpair": f"{self._lang_map.get(source, source)}|"
                        f"{self._lang_map.get(target, target)}",
        })
        last_err = None
        for attempt in range(2):                 # 免费接口偶发超时，重试一次
            try:
                req = urllib.request.Request(f"{self.url}?{params}")
                req.add_header("User-Agent", "Mozilla/5.0")
                with urllib.request.urlopen(req, timeout=20 if attempt == 0 else 30) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
                if result.get("responseStatus") != 200:
                    raise RuntimeError(
                        f"MyMemory 错误: {result.get('responseDetails', 'unknown')}")
                return result.get("responseData", {}).get("translatedText", "").strip()
            except Exception as e:
                last_err = e
        raise last_err
