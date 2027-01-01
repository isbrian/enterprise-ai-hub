"""缺貨風險評分：可解釋的規則式機率（骨架版，之後可換分類模型）。

輸入：現有庫存、未來 7 天預測需求、歷史需求變異、補貨前置期。
輸出：缺貨機率、風險等級、主要驅動因子（給主管看得懂的理由）。
"""

from __future__ import annotations

import math


def stockout_risk(
    on_hand: float,
    forecast_7d: list[float],
    history: list[float],
    lead_time_days: int = 3,
) -> dict:
    demand_7d = sum(forecast_7d[:7])
    daily_mean = demand_7d / 7 if demand_7d else 0.0
    cover_days = on_hand / daily_mean if daily_mean > 0 else 999.0

    recent = history[-28:] if history else [0.0]
    mean = sum(recent) / len(recent)
    var = sum((v - mean) ** 2 for v in recent) / len(recent)
    cv = (math.sqrt(var) / mean) if mean > 0 else 0.0  # 變異係數

    # logistic：覆蓋天數越低於前置期、變異越大，風險越高
    z = 1.6 * (lead_time_days + 2 - cover_days) / max(1.0, lead_time_days) + 1.1 * (cv - 0.6)
    prob = 1.0 / (1.0 + math.exp(-z))
    level = "high" if prob >= 0.66 else "medium" if prob >= 0.33 else "low"

    drivers = []
    if cover_days < lead_time_days + 2:
        drivers.append(f"庫存覆蓋僅 {cover_days:.1f} 天，低於補貨前置期 {lead_time_days} 天加安全邊際")
    if cv > 0.6:
        drivers.append(f"近 28 天需求變異係數 {cv:.2f} 偏高，預測不確定性大")
    if demand_7d > mean * 7 * 1.25:
        drivers.append("未來 7 天預測需求高於近期平均 25% 以上（可能含促銷）")
    if not drivers:
        drivers.append("庫存覆蓋充足且需求穩定")

    return {
        "stockout_probability": round(prob, 4),
        "risk_level": level,
        "cover_days": round(cover_days, 2),
        "demand_7d": round(demand_7d, 2),
        "drivers": drivers,
        "method": "rule-based-logistic(v0.1, 待換分類模型)",
    }
