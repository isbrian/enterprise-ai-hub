"""異常偵測：因果式殘差 MAD（預設，無外部依賴）；保留 z-score 與 IsolationForest 作對照。"""

from __future__ import annotations

import math
import statistics
from datetime import date


def zscore_anomalies(values: list[float], window: int = 28, threshold: float = 3.0) -> list[dict]:
    """以滾動視窗均值/標準差偵測異常點，回傳 index/value/z。"""
    out = []
    for i, v in enumerate(values):
        hist = values[max(0, i - window):i]
        if len(hist) < 14:
            continue
        mean = sum(hist) / len(hist)
        sd = math.sqrt(sum((x - mean) ** 2 for x in hist) / len(hist)) or 1.0
        z = (v - mean) / sd
        if abs(z) >= threshold:
            out.append({"index": i, "value": v, "z": round(z, 2), "method": "zscore"})
    return out


def isolation_forest_anomalies(values: list[float]) -> list[dict] | None:
    """sklearn 可用時回傳異常清單，否則回 None（呼叫端降級 z-score）。"""
    try:
        from sklearn.ensemble import IsolationForest
    except ImportError:
        return None
    if len(values) < 30:
        return []
    model = IsolationForest(contamination=0.02, random_state=20261229)
    labels = model.fit_predict([[v] for v in values])
    return [
        {"index": i, "value": v, "method": "isolation-forest"}
        for i, (v, lab) in enumerate(zip(values, labels)) if lab == -1
    ]


def residual_anomalies(
    values: list[float],
    dates: list[date],
    promo: list[bool],
    threshold: float = 3.6,
    min_history: int = 21,
    window: int = 84,
    scale_offset: float = 4.0,
    mad_floor: float = 0.10,
) -> list[dict]:
    """因果式殘差 MAD 異常偵測（僅用 stdlib，不看未來資料）。

    對第 i 天：
    1. 以過去 window 天內同星期幾非促銷日的中位數作基準期望值；
    2. 促銷日以過去促銷日相對同星期幾基準的中位倍率調整（累積至少 2 次促銷後才判定）；
    3. 計算阻尼相對殘差 (v - expected) / (expected + scale_offset)，
       再以過去殘差的 MAD 計算 robust z；|z| >= threshold 判為異常。
    """
    n = len(values)
    if len(dates) != n or len(promo) != n:
        raise ValueError("values、dates、promo 長度必須一致")
    if n < min_history:
        return []

    out: list[dict] = []
    past_norm_res: list[float] = []
    past_promo_ratios: list[float] = []

    for i in range(n):
        v = float(values[i])
        dow = dates[i].weekday()
        is_p = bool(promo[i])

        start = max(0, i - window)
        same_dow = [
            float(values[j])
            for j in range(start, i)
            if dates[j].weekday() == dow and not promo[j]
        ]
        if len(same_dow) < 2:
            continue

        base = statistics.median(same_dow)

        if is_p:
            if len(past_promo_ratios) >= 2:
                mult = statistics.median(past_promo_ratios[-12:])
                expected = base * mult
                can_judge = True
            else:
                expected = base
                can_judge = False
            if base > 0:
                past_promo_ratios.append(v / base)
        else:
            expected = base
            can_judge = True

        norm_res = (v - expected) / (expected + scale_offset)

        if i >= min_history and can_judge and len(past_norm_res) >= 14:
            hist_res = past_norm_res[-window:]
            med_res = statistics.median(hist_res)
            mad = statistics.median(abs(x - med_res) for x in hist_res)
            denom = max(1.4826 * mad, mad_floor)
            z = (norm_res - med_res) / denom
            if abs(z) >= threshold:
                out.append({
                    "index": i,
                    "value": v,
                    "z": round(z, 2),
                    "expected": round(expected, 2),
                    "method": "residual-mad",
                })
                # 異常點不寫回殘差基準，避免極端值撐大後續 MAD
                continue

        if can_judge:
            past_norm_res.append(norm_res)

    return out
