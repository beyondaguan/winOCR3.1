# -*- coding: utf-8 -*-
"""Bing 翻译引擎（免 Key，从 bing.com/translator 页面提取临时令牌）。

令牌有效期约 10 分钟，这里缓存 9 分钟后自动重取。
逐行翻译以保留原文换行结构（整段提交会被 Bing 合并成一段）。
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request

from .base import TranslateEngine

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 Edg/151.0.0.0")


class BingEngine(TranslateEngine):
    name = "bing"
    display_name = "Bing 翻译（免 Key）"
    online = True

    def __init__(self) -> None:
        self._config = {}
        self._website_url = "https://bing.com/translator"
        self._api = "/ttranslatev3?isVertical=1&&IG={IG}&IID={IID}"
        self._lang_map = {"zh-CN": "zh-Hans", "zh": "zh-Hans", "en": "en",
                          "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
                          "es": "es", "ru": "ru"}

    def available(self) -> bool:
        return True                      # 免 Key，是否真的通由调度器试了才知道

    def translate(self, text: str, source: str, target: str) -> str:
        cfg = self._get_config()
        url = f"https://{cfg['subdomain']}.bing.com" + \
            self._api.format(IG=cfg["IG"], IID=cfg["IID"])
        src = self._lang_map.get(source, source)
        tgt = self._lang_map.get(target, target)

        out = []
        for line in text.split("\n"):
            if not line.strip():
                out.append(line)
                continue
            data = urllib.parse.urlencode({
                "fromLang": src, "text": line, "to": tgt,
                "token": cfg["token"], "key": cfg["key"],
            }).encode("utf-8")
            req = urllib.request.Request(url, data=data, method="POST")
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
            req.add_header("User-Agent", _UA)
            req.add_header("Referer", f"https://{cfg['subdomain']}.bing.com/translator")
            req.add_header("Origin", f"https://{cfg['subdomain']}.bing.com")
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            translated = line
            if isinstance(result, list) and result:
                items = result[0].get("translations", [])
                if items:
                    translated = items[0].get("text", line)
            out.append(translated)
        return "\n".join(out)

    def _get_config(self) -> dict:
        if self._config and (time.time() - self._config.get("ts", 0)) < 540:
            return self._config
        req = urllib.request.Request(self._website_url)
        req.add_header("User-Agent", _UA)
        req.add_header("Accept-Language", "en-US,en;q=0.9")
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="replace")
            final_url = getattr(resp, "url", self._website_url)

        ig = re.search(r'IG:"([^"]+)"', html)
        iid = re.search(r'data-iid="([^"]+)"', html)
        abuse = re.search(r'params_AbusePreventionHelper\s?=\s?(\[[^\]]+\])', html)
        if not (ig and iid and abuse):
            raise RuntimeError("Bing: 无法从页面提取翻译令牌（页面结构可能已变更）")
        key, token, _expiry = json.loads(abuse.group(1))
        sub = re.search(r"https?://(\w+)\.bing\.com", final_url)
        self._config = {"key": key, "token": token,
                        "IG": ig.group(1), "IID": iid.group(1),
                        "subdomain": sub.group(1) if sub else "www",
                        "ts": time.time()}
        return self._config
