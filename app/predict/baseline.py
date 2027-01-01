"""季節性 naive baseline：預測值 = 7 天前同星期幾的實際值。

這是需求預測的及格線：ML 模型打不贏它，就不該上線。
"""

from __future__ import annotations

SEASON = 7


def seasonal_naive_one(history: list[float], season: int = SEASON) -> float:
    """用 history 預測下一天（history 為由舊到新的實際值）。"""
    if len(history) >= season:
        return float(history[-season])
    if history:
        return float(sum(history) / len(history))
    return 0.0


def seasonal_naive_forecast(history: list[float], horizon: int, season: int = SEASON) -> list[float]:
    """遞迴多步預測：超過 season 的步數用先前預測值墊。"""
    ext = list(history)
    out: list[float] = []
    for _ in range(horizon):
        nxt = seasonal_naive_one(ext, season)
        out.append(nxt)
        ext.append(nxt)
    return out
