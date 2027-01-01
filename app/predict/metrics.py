"""預測指標。WAPE = Σ|actual-pred| / Σ|actual|，對零值穩健，適合需求預測。"""

from __future__ import annotations


def wape(actual: list[float], pred: list[float]) -> float:
    if len(actual) != len(pred):
        raise ValueError("actual/pred 長度不一致")
    denom = sum(abs(a) for a in actual)
    if denom == 0:
        return 0.0
    return sum(abs(a - p) for a, p in zip(actual, pred)) / denom


def mae(actual: list[float], pred: list[float]) -> float:
    if not actual:
        return 0.0
    return sum(abs(a - p) for a, p in zip(actual, pred)) / len(actual)
