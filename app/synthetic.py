"""合成資料產生器核心：虛構「多據點設備銷售與維修企業」。

固定種子可重現。需求序列含：SKU 基礎量、據點係數、週季節性、長期趨勢、
促銷尖峰（每月固定促銷日，屬已知行事曆）、隨機噪聲與異常注入。
同時模擬庫存（補貨點策略）與維修工單。全部為合成資料。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

BRANCHES = ["branch-a", "branch-b", "branch-c"]
BRANCH_FACTOR = {"branch-a": 1.25, "branch-b": 1.0, "branch-c": 0.7}
# 週一..週日係數（設備銷售：平日高、週末低）
DOW_FACTOR = [1.15, 1.1, 1.05, 1.1, 1.2, 0.55, 0.35]
PROMO_DAYS = {1, 15}  # 每月 1 日、15 日促銷（已知行事曆，特徵可用）
PROMO_MULTIPLIER = 1.8


@dataclass
class SyntheticData:
    demand: list[dict] = field(default_factory=list)    # date, branch, sku, qty, is_promo, is_anomaly
    inventory: list[dict] = field(default_factory=list)  # date, branch, sku, on_hand, stockout
    tickets: list[dict] = field(default_factory=list)    # ticket_id, date, branch, sku, type, sla_hours, breached


def is_promo_day(d: date) -> bool:
    return d.day in PROMO_DAYS


def sku_base(sku_index: int) -> float:
    """SKU 基礎日需求：長尾分布，少數熱門品項量大。"""
    return 26.0 / (1.0 + sku_index * 0.55)


def generate(
    seed: int = 20261229,
    days: int = 730,
    sku_count: int = 80,
    branches: list[str] | None = None,
    start: date = date(2025, 1, 1),
) -> SyntheticData:
    rng = random.Random(seed)
    branches = branches or BRANCHES
    data = SyntheticData()
    ticket_seq = 0

    for branch in branches:
        for s in range(sku_count):
            sku = f"SKU-{s + 1:03d}"
            base = sku_base(s) * BRANCH_FACTOR.get(branch, 1.0)
            phase = rng.uniform(0, math.tau)  # 各品項的年度季節相位
            on_hand = base * 14  # 初始庫存約兩週量
            reorder_point = base * 5
            order_up_to = base * 16
            pending: list[tuple[int, float]] = []  # (到貨日 offset, 數量)

            for t in range(days):
                d = start + timedelta(days=t)
                trend = 1.0 + 0.00045 * t  # 約年增 17%
                annual = 1.0 + 0.18 * math.sin(math.tau * t / 365.0 + phase)
                promo = is_promo_day(d)
                mean = base * DOW_FACTOR[d.weekday()] * trend * annual
                if promo:
                    mean *= PROMO_MULTIPLIER
                qty = max(0.0, rng.gauss(mean, max(1.0, mean * 0.22)))

                # 異常注入：約 0.6% 的日子出現尖峰或歸零（資料品質/突發事件）
                is_anomaly = False
                r = rng.random()
                if r < 0.003:
                    qty *= rng.uniform(3.0, 5.0)
                    is_anomaly = True
                elif r < 0.006:
                    qty = 0.0
                    is_anomaly = True
                qty = round(qty)

                # 庫存模擬：到貨入庫、需求扣庫、跌破補貨點下單（前置期 3 天）
                arrived = sum(q for eta, q in pending if eta == t)
                pending = [(eta, q) for eta, q in pending if eta != t]
                on_hand += arrived
                stockout = qty > on_hand
                on_hand = max(0.0, on_hand - qty)
                if on_hand < reorder_point and not pending:
                    pending.append((t + 3, max(0.0, order_up_to - on_hand)))

                data.demand.append({
                    "date": d.isoformat(), "branch": branch, "sku": sku,
                    "qty": qty, "is_promo": int(promo), "is_anomaly": int(is_anomaly),
                })
                data.inventory.append({
                    "date": d.isoformat(), "branch": branch, "sku": sku,
                    "on_hand": round(on_hand, 1), "stockout": int(stockout),
                })

                # 維修工單：與銷量弱相關的隨機產生
                if rng.random() < min(0.5, base * 0.012):
                    ticket_seq += 1
                    sla = rng.choice([24, 48, 72])
                    handle = max(1.0, rng.gauss(sla * 0.62, sla * 0.3))
                    data.tickets.append({
                        "ticket_id": f"T-{ticket_seq:05d}", "date": d.isoformat(),
                        "branch": branch, "sku": sku, "type": "repair",
                        "sla_hours": sla, "handle_hours": round(handle, 1),
                        "breached": int(handle > sla),
                    })
    return data


def demand_series(data: SyntheticData, branch: str, sku: str) -> tuple[list[date], list[float], list[bool]]:
    rows = [r for r in data.demand if r["branch"] == branch and r["sku"] == sku]
    rows.sort(key=lambda r: r["date"])
    dates = [date.fromisoformat(r["date"]) for r in rows]
    qty = [float(r["qty"]) for r in rows]
    promo = [bool(r["is_promo"]) for r in rows]
    return dates, qty, promo
