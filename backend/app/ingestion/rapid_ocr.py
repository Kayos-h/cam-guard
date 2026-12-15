"""RapidOCR (ONNX Runtime) adapter for serverless deployments.

Tesseract is a system binary and cannot be installed on Vercel. RapidOCR ships
PP-OCR models as a Python package, runs on CPU through ONNX Runtime, and needs
no API key or network call once the bundle is built.
"""

from __future__ import annotations

import threading
from typing import Any


_engine: Any | None = None
_engine_lock = threading.Lock()
_run_lock = threading.Lock()


def available() -> bool:
    """Return whether the Python packages needed for RapidOCR are importable."""
    try:
        import rapidocr  # noqa: F401
        import onnxruntime  # noqa: F401

        return True
    except Exception:
        return False


def _create_engine() -> Any:
    from rapidocr import RapidOCR

    # Prefer ONNX Runtime; fall back to the package default when the parameter
    # name changes between RapidOCR releases.
    try:
        return RapidOCR(params={"EngineType": "onnxruntime"})
    except Exception:
        try:
            return RapidOCR(engine_type="onnxruntime")
        except Exception:
            return RapidOCR()


def _get_engine() -> Any:
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                _engine = _create_engine()
    return _engine


def _box_key(box: Any) -> tuple[float, float]:
    """Return (top, left) for a quadrilateral box so lines read top-to-bottom."""
    try:
        points = list(box)
        ys = [float(point[1]) for point in points]
        xs = [float(point[0]) for point in points]
        return (min(ys), min(xs))
    except Exception:
        return (0.0, 0.0)


def _extract_texts(result: Any) -> list[tuple[str, tuple[float, float]]]:
    """Normalise RapidOCR v1/v2/v3 result shapes into (text, position) pairs."""
    # v3 returns an object with .txts and .boxes
    txts = getattr(result, "txts", None)
    boxes = getattr(result, "boxes", None)
    if txts is not None:
        box_list = list(boxes) if boxes is not None else [None] * len(txts)
        return [
            (str(text), _box_key(box) if box is not None else (0.0, 0.0))
            for text, box in zip(txts, box_list)
        ]

    # v1/v2 return (list[[box, text, score], ...], elapsed)
    entries = result[0] if isinstance(result, tuple) and result else result
    if isinstance(entries, list):
        pairs: list[tuple[str, tuple[float, float]]] = []
        for entry in entries:
            if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                pairs.append((str(entry[1]), _box_key(entry[0])))
        return pairs
    return []


def recognize(png_bytes: bytes) -> str:
    """OCR a PNG page and return its text in reading order."""
    engine = _get_engine()
    # RapidOCR's engine holds mutable state; serialize calls per process.
    with _run_lock:
        result = engine(png_bytes)

    pairs = _extract_texts(result)
    pairs.sort(key=lambda item: item[1])
    return "\n".join(text.strip() for text, _ in pairs if text.strip())
