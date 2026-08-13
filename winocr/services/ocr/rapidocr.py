# -*- coding: utf-8 -*-
"""RapidOCR + PP-OCRv6 引擎（完整移植自 WinOCR2.0/ocr_engine.py，纯离线）。

保留 2.0 里所有踩过坑换来的逻辑，一条不少：
  - rapidocr 3.x 的 engine_type/ocr_version/model_type 必须传枚举，传字符串会被拒；
  - 仓库里出现过 72 字节的占位 .onnx，必须按体积挡掉，否则报难懂的 protobuf 错误；
  - 返回值有两种形态（3.x 的 RapidOCROutput 数据类 / 1.x 的 (result, elapse) 元组），
    按属性探测自适应，不依赖版本号判断；
  - 按 Y 坐标聚类分行、行内按 X 排序，还原真实排版；
  - 预处理区分「代码截图」与「普通照片」：代码截图只锐化以保留高亮色，
    灰度化会破坏符号识别。

相比 2.0 的改进：不再有模块级全局 ENGINE_NAME / ENABLE_PREPROCESSING，
状态收敛为实例属性，可同时存在多个不同配置的实例（测试友好）。
"""
from __future__ import annotations

import threading
from collections import Counter
from typing import Optional, Tuple

from .base import OcrEngine
from ...core.paths import ocr_model_dir
from ...core.types import OcrResult

# 低于此体积的 .onnx 视为占位符 / 下载残缺
_MIN_VALID_MODEL_SIZE = 100 * 1024


class RapidOcrEngine(OcrEngine):
    name = "rapidocr"
    display_name = "RapidOCR (PP-OCRv6, 本地内置模型)"
    offline = True

    def __init__(self) -> None:
        self._engine = None
        self._lock = threading.Lock()
        self.preprocess: bool = True
        self.model_type: str = "tiny"

    # ------------------------------------------------------------------
    # 依赖 / 模型
    # ------------------------------------------------------------------
    def available(self) -> bool:
        try:
            import rapidocr  # noqa: F401
            return True
        except Exception:
            return False

    @staticmethod
    def _valid_model(path) -> bool:
        try:
            return path.is_file() and path.stat().st_size >= _MIN_VALID_MODEL_SIZE
        except OSError:
            return False

    def _local_models(self) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """返回本地 (det, rec, cls) 路径；det/rec 缺一即视为不可用（cls 可选）。"""
        d = ocr_model_dir()
        det = d / "PP-OCRv6_tiny_det_infer.onnx"
        rec = d / "PP-OCRv6_tiny_rec_infer.onnx"
        cls = d / "PP-OCRv6_tiny_cls_infer.onnx"
        if self._valid_model(det) and self._valid_model(rec):
            return str(det), str(rec), (str(cls) if self._valid_model(cls) else None)
        return None, None, None

    def _build_params(self) -> dict:
        from rapidocr import EngineType, ModelType, OCRVersion

        try:
            model_type = ModelType(self.model_type)
        except ValueError:
            model_type = ModelType.TINY

        params = {
            "Global.log_level": "error",              # 屏蔽加载期 info 刷屏
            "Det.engine_type": EngineType.ONNXRUNTIME,
            "Det.ocr_version": OCRVersion.PPOCRV6,
            "Det.model_type": model_type,
            "Rec.engine_type": EngineType.ONNXRUNTIME,
            "Rec.ocr_version": OCRVersion.PPOCRV6,
            "Rec.model_type": model_type,
        }
        det, rec, cls = self._local_models()
        if det and rec:                                # 本地模型优先，彻底零联网
            params["Det.model_path"] = det
            params["Rec.model_path"] = rec
            if cls:
                params["Cls.model_path"] = cls
        return params

    def _get_engine(self):
        if self._engine is not None:
            return self._engine
        with self._lock:
            if self._engine is not None:
                return self._engine
            try:
                from rapidocr import RapidOCR
            except ImportError as e:
                raise ImportError(
                    "未安装 rapidocr。请运行 setup.bat 或 "
                    "`pip install rapidocr onnxruntime`。"
                ) from e
            try:
                self._engine = RapidOCR(params=self._build_params())
            except Exception as e:
                print(f"[RapidOCR] {self.model_type} 规格加载失败，回退官方默认: {e}")
                self._engine = RapidOCR()
        return self._engine

    def warmup(self) -> bool:
        try:
            self._get_engine()
            return True
        except Exception as e:
            print(f"[RapidOCR 预热失败] {e}")
            return False

    # ------------------------------------------------------------------
    # 识别
    # ------------------------------------------------------------------
    def recognize(self, image) -> OcrResult:
        if image is None:
            return OcrResult(engine=self.name)
        if self.preprocess:
            image = self._preprocess_image(image)
        try:
            items = self._run(image)
        except Exception as e:
            print(f"[RapidOCR 识别失败] {e}")
            return OcrResult(engine=self.name)

        lines = self._group_by_lines(items)
        scores = [s for _, _, s in items if s]
        return OcrResult(
            text="\n".join(lines),
            lines=lines,
            boxes=[b for b, _, _ in items],
            engine=self.name,
            confidence=(sum(scores) / len(scores)) if scores else 0.0,
        )

    def _run(self, image):
        """调用引擎并把两种返回形态统一成 [(box, text, score), ...]。"""
        import numpy as np

        engine = self._get_engine()
        if image.mode != "RGB":                 # RapidOCR 的加载器按 3 通道处理
            image = image.convert("RGB")
        output = engine(np.array(image))

        if hasattr(output, "txts"):             # rapidocr 3.x
            txts = output.txts
            if not txts:
                return []
            boxes, scores = output.boxes, output.scores
            items = []
            for i, text in enumerate(txts):
                box = boxes[i].tolist() if boxes is not None else None
                score = float(scores[i]) if scores is not None else 0.0
                items.append((box, text, score))
            return items

        result, _ = output                      # rapidocr-onnxruntime 1.x
        return result or []

    @staticmethod
    def _group_by_lines(items, y_threshold: int = 12):
        """按 Y 坐标聚类分行，行内按 X 排序，还原阅读顺序。"""
        parsed = []
        for box, text, _score in items:
            if box is None or text is None:
                continue
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            parsed.append({"text": text,
                           "cx": sum(xs) / len(xs),
                           "cy": sum(ys) / len(ys)})
        if not parsed:
            return []

        parsed.sort(key=lambda x: x["cy"])
        lines, current = [], [parsed[0]]
        for item in parsed[1:]:
            if abs(item["cy"] - current[-1]["cy"]) < y_threshold:
                current.append(item)
            else:
                lines.append(current)
                current = [item]
        lines.append(current)

        out = []
        for line in lines:
            line.sort(key=lambda x: x["cx"])
            out.append(" ".join(x["text"] for x in line))
        return out

    # ------------------------------------------------------------------
    # 预处理
    # ------------------------------------------------------------------
    def _preprocess_image(self, image):
        """小图放大 + 按图片类型选择增强策略。失败时原样返回，绝不阻断识别。"""
        try:
            from PIL import Image, ImageEnhance, ImageFilter

            w, h = image.size
            processed = image
            if w < 600 or h < 600:
                scale = 2 if min(w, h) < 300 else 1.5
                processed = processed.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

            if self._is_code_screenshot(processed):
                # 代码截图：只锐化。灰度+强对比会毁掉语法高亮里的符号
                if processed.mode == "RGBA":
                    processed = processed.convert("RGB")
                processed = processed.filter(ImageFilter.SHARPEN)
            else:
                if processed.mode != "L":
                    processed = processed.convert("L")
                processed = ImageEnhance.Contrast(processed).enhance(1.3)
                processed = processed.filter(ImageFilter.SHARPEN)
            return processed
        except Exception:
            return image

    @staticmethod
    def _is_code_screenshot(image) -> bool:
        """量化采样判断背景色占比：>40% 认为是代码/文档截图。"""
        try:
            small = image.resize((64, 64))
            pixels = list(small.getdata())
            if small.mode in ("RGB", "RGBA"):
                colors = [p[:3] for p in pixels]
            elif small.mode == "L":
                colors = [(p, p, p) for p in pixels]
            else:
                return False
            quantized = [(r // 32, g // 32, b // 32) for r, g, b in colors]
            most_common = Counter(quantized).most_common(1)[0][1]
            return (most_common / len(quantized)) > 0.4
        except Exception:
            return False
