# -*- coding: utf-8 -*-
"""持久化：JSON 历史记录 + Markdown / 纯文本导出。

存放位置由 core.paths 决定（便携模式放项目内，常规模式放 ~/.winocr）。
写入采用「先写临时文件再替换」，避免进程被强杀时把历史文件写成半截 JSON。
"""
from __future__ import annotations

import json
import os
import threading
from typing import List, Optional

from .base import Persistence

_MAX_RECORDS = 500          # 只保留最近 N 条，防止文件无限膨胀


class JsonHistory(Persistence):
    name = "json_history"
    display_name = "JSON 历史记录"

    def __init__(self, path: Optional[str] = None) -> None:
        if path is None:
            from ...core.paths import history_path
            path = str(history_path())
        self.path = path
        self._lock = threading.Lock()

    def append_record(self, record: dict) -> None:
        if not (record.get("ocr") or record.get("translate")):
            return                                   # 空记录不写
        with self._lock:
            records = self.load_records()
            records.append(record)
            if len(records) > _MAX_RECORDS:
                records = records[-_MAX_RECORDS:]
            self._atomic_write(records)

    def load_records(self) -> List[dict]:
        if not os.path.isfile(self.path):
            return []
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception:
            return []                                # 文件损坏就当空历史，别让程序崩

    def clear(self) -> None:
        with self._lock:
            self._atomic_write([])

    def _atomic_write(self, records: list) -> None:
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(records, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            print(f"[历史] 写入失败: {e}")
            try:
                os.remove(tmp)
            except OSError:
                pass


def export_markdown(records: list, path: str) -> None:
    lines = ["# WinOCR 识别记录导出", ""]
    for i, r in enumerate(records, 1):
        lines.append(f"## {i}. {r.get('time', '')}")
        if r.get("ocr"):
            lines.append(f"**原文**\n\n```\n{r['ocr']}\n```\n")
        if r.get("translate"):
            lines.append(f"**译文**\n\n{r['translate']}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def export_text(records: list, path: str) -> None:
    blocks = []
    for r in records:
        blocks.append(f"[{r.get('time', '')}]\n{r.get('ocr', '')}\n"
                      f"--- 译文 ---\n{r.get('translate', '')}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(blocks))
