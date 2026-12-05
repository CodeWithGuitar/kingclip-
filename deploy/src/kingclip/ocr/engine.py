"""OCR 引擎：接口 + RapidOCR 实现。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np

from kingclip.config import OcrConfig

for _name in ("RapidOCR", "rapidocr"):
    logging.getLogger(_name).setLevel(logging.ERROR)


@dataclass
class OcrText:
    text: str
    score: float
    box: list[list[float]] = field(default_factory=list)


@dataclass
class OcrResult:
    items: list[OcrText] = field(default_factory=list)
    elapsed_ms: float = 0.0

    @property
    def texts(self) -> list[str]:
        return [i.text for i in self.items]

    @property
    def best_score(self) -> float:
        return max((i.score for i in self.items), default=0.0)

    def joined(self, sep: str = "") -> str:
        return sep.join(self.texts)


class RapidOcrEngine:
    """RapidOCR(onnxruntime) 封装。首次构造会加载模型，之后复用。

    关键性能点：limit_side_len 默认 736 会把小 ROI 放大再检测，实测慢 13 倍。
    ROI 只有一两百像素宽时设为 320 即可。
    """

    def __init__(self, config: OcrConfig | None = None) -> None:
        self.config = config or OcrConfig()
        self._engine = None
        self.init_elapsed_ms = 0.0

    def _params(self) -> dict:
        params: dict = {
            "Det.limit_side_len": self.config.limit_side_len,
            "Det.limit_type": self.config.limit_type,
            "Global.use_cls": self.config.use_cls,
            "Global.use_det": self.config.use_det,
        }
        if self.config.intra_op_num_threads > 0:
            params["EngineConfig.onnxruntime.intra_op_num_threads"] = (
                self.config.intra_op_num_threads
            )
        return params

    def warmup(self) -> None:
        if self._engine is None:
            start = time.perf_counter()
            from rapidocr import RapidOCR

            self._engine = RapidOCR(params=self._params())
            # RapidOCR 构造时会把 logger 级别重置回 INFO，必须在构造之后再压
            for _name in ("RapidOCR", "rapidocr"):
                logging.getLogger(_name).setLevel(logging.ERROR)
            # 跑一次真实推理，把 onnxruntime 的图初始化开销移出计时区间
            self._engine(np.full((32, 96, 3), 255, dtype=np.uint8))
            self.init_elapsed_ms = round((time.perf_counter() - start) * 1000, 1)

    def recognize(self, image: np.ndarray) -> OcrResult:
        if image.size == 0:
            return OcrResult()
        self.warmup()
        start = time.perf_counter()
        output = self._engine(image)  # type: ignore[misc]
        elapsed = (time.perf_counter() - start) * 1000

        items: list[OcrText] = []
        # 注意：txts/scores/boxes 可能是 numpy 数组，不能用 `or []` 兜底
        txts = getattr(output, "txts", None)
        scores = getattr(output, "scores", None)
        boxes = getattr(output, "boxes", None)
        if txts is None:
            return OcrResult(items=[], elapsed_ms=elapsed)
        for idx, text in enumerate(txts):
            if not text:
                continue
            score = float(scores[idx]) if scores is not None and idx < len(scores) else 0.0
            box = []
            if boxes is not None and idx < len(boxes) and boxes[idx] is not None:
                box = boxes[idx].tolist()
            items.append(OcrText(text=str(text), score=score, box=box))
        return OcrResult(items=items, elapsed_ms=elapsed)
