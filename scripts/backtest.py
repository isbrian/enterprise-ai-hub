#!/usr/bin/env python3
"""時間切分回測：四線候選比較（naive、移動平均、ridge、HGB）與雙口徑門檻。

口徑：
- 單步（1d）：測試期每天用截至前一天的實際歷史預測當天。
- 7 天遞迴（7d）：測試期每 7 天一個起點，遞迴預測未來 7 天（與 API forecast 相同）。

門檻（依 docs/ADR-002-預測引擎依回測選用.md）：
服務引擎（依 FORECAST_ENGINE 解析，預設 ridge）在單步與 7 天遞迴兩種口徑下，
都必須同時滿足：
1. 比 naive 改善 ≥15%：改善率 = (naive - 服務) / naive
2. WAPE 低於移動平均（非 ML 基線）

用法：
  python3.12 scripts/backtest.py [--days 730] [--skus 24] [--test-days 90] [--report-only] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import DATA_SEED
from app.predict.baseline import seasonal_naive_forecast, seasonal_naive_one
from app.predict.metrics import wape
from app.predict.model import DemandModel
from app.synthetic import BRANCHES, demand_series, generate

CANDIDATE_LABELS = {
    "naive": "季節性 naive baseline",
    "ma": "移動平均（非 ML）",
    "ridge": "ridge（numpy）",
    "hgb": "HGB（sklearn 候選）",
}


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def resolve_service_candidate(has_numpy: bool, has_sklearn: bool) -> tuple[str, str]:
    """依 FORECAST_ENGINE 與環境套件解析實際服務候選鍵與 engine 標示。"""
    requested = os.environ.get("FORECAST_ENGINE", "").strip().lower() or "ridge"
    if requested == "ma":
        return "ma", "baseline:seasonal-moving-average(configured)"
    if not has_numpy:
        return "ma", "fallback:seasonal-moving-average(no-numpy)"
    if requested == "hgb":
        if has_sklearn:
            return "hgb", "sklearn:HistGradientBoostingRegressor(candidate)"
        return "ridge", "numpy:ridge(hgb-unavailable)"
    if requested == "ridge":
        return "ridge", "numpy:ridge"
    return "ridge", "numpy:ridge(unknown-engine)"


def evaluate_gate(
    candidates: dict[str, dict],
    service_key: str,
    min_improvement: float = 0.15,
) -> dict:
    """檢查服務引擎在單步與 7 天遞迴兩種口徑下是否同時通過兩條門檻。"""
    naive = candidates.get("naive", {})
    ma = candidates.get("ma", {})
    svc = candidates.get(service_key, {})

    checks: list[dict] = []
    for horizon, key in (("1d", "wape_1d"), ("7d", "wape_7d")):
        n_val = naive.get(key)
        m_val = ma.get(key)
        s_val = svc.get(key) if svc.get("available") else None

        if s_val is None or n_val is None or n_val == 0:
            checks.append({
                "name": f"{horizon}_vs_naive",
                "horizon": horizon,
                "rule": f"比 naive 改善 ≥{min_improvement:.0%}",
                "passed": False,
                "detail": "服務引擎無法評估或 naive 為 0",
            })
        else:
            imp = (n_val - s_val) / n_val
            checks.append({
                "name": f"{horizon}_vs_naive",
                "horizon": horizon,
                "rule": f"比 naive 改善 ≥{min_improvement:.0%}",
                "passed": imp >= min_improvement,
                "improvement_pct": round(imp * 100, 2),
                "detail": f"改善 {imp * 100:.2f}%（naive={n_val:.4f}, 服務={s_val:.4f}）",
            })

        if s_val is None or m_val is None:
            checks.append({
                "name": f"{horizon}_vs_ma",
                "horizon": horizon,
                "rule": "WAPE 低於移動平均",
                "passed": False,
                "detail": "服務引擎或移動平均無法評估",
            })
        else:
            imp_ma = (m_val - s_val) / m_val if m_val else 0.0
            checks.append({
                "name": f"{horizon}_vs_ma",
                "horizon": horizon,
                "rule": "WAPE 低於移動平均",
                "passed": s_val < m_val,
                "improvement_vs_ma_pct": round(imp_ma * 100, 2),
                "detail": f"服務={s_val:.4f} vs 移動平均={m_val:.4f}（差 {imp_ma * 100:+.2f}%）",
            })

    return {
        "pass": all(c["passed"] for c in checks),
        "checks": checks,
    }


def _eval_model_candidate(
    series: list[tuple[list, list[float], list[bool]]],
    test_days: int,
    horizon: int,
    engine_cfg: str,
) -> dict:
    t0 = time.perf_counter()
    a1: list[float] = []
    p1: list[float] = []
    ah: list[float] = []
    ph: list[float] = []
    engine_label = ""
    for dates, qty, promo in series:
        split = len(qty) - test_days
        model = DemandModel().fit(dates[:split], qty[:split], promo[:split], engine=engine_cfg)
        engine_label = model.engine
        for t in range(split, len(qty)):
            a1.append(qty[t])
            p1.append(model.predict_one(qty[:t], dates[t], promo[t], t))
        for o in range(split, len(qty) - horizon + 1, horizon):
            fc = model.forecast(dates[:o], qty[:o], promo[:o], horizon=horizon)
            ah.extend(qty[o:o + horizon])
            ph.extend(f["qty"] for f in fc)
    return {
        "available": True,
        "engine": engine_label,
        "wape_1d": round(wape(a1, p1), 4),
        "wape_7d": round(wape(ah, ph), 4),
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }


def run_backtest(
    days: int = 730,
    skus: int = 24,
    test_days: int = 90,
    seed: int = DATA_SEED,
    horizon: int = 7,
) -> dict:
    data = generate(seed=seed, days=days, sku_count=skus)
    series = [
        demand_series(data, branch, f"SKU-{s + 1:03d}")
        for branch in BRANCHES
        for s in range(skus)
    ]

    # naive baseline（單步與 7 天遞迴）
    a1_n, p1_n, ah_n, ph_n = [], [], [], []
    for _dates, qty, _promo in series:
        split = len(qty) - test_days
        for t in range(split, len(qty)):
            a1_n.append(qty[t])
            p1_n.append(seasonal_naive_one(qty[:t]))
        for o in range(split, len(qty) - horizon + 1, horizon):
            ah_n.extend(qty[o:o + horizon])
            ph_n.extend(seasonal_naive_forecast(qty[:o], horizon))

    has_numpy = _has_module("numpy")
    has_sklearn = has_numpy and _has_module("sklearn.ensemble")
    service_key, service_engine = resolve_service_candidate(has_numpy, has_sklearn)

    candidates: dict[str, dict] = {
        "naive": {
            "label": CANDIDATE_LABELS["naive"],
            "available": True,
            "engine": "baseline:seasonal-naive",
            "wape_1d": round(wape(a1_n, p1_n), 4),
            "wape_7d": round(wape(ah_n, ph_n), 4),
            "elapsed_sec": 0.0,
        },
        "ma": {
            "label": CANDIDATE_LABELS["ma"],
            **_eval_model_candidate(series, test_days, horizon, "ma"),
        },
    }

    if has_numpy:
        candidates["ridge"] = {
            "label": CANDIDATE_LABELS["ridge"],
            **_eval_model_candidate(series, test_days, horizon, "ridge"),
        }
    else:
        candidates["ridge"] = {
            "label": CANDIDATE_LABELS["ridge"],
            "available": False,
            "engine": "unavailable(no-numpy)",
            "wape_1d": None,
            "wape_7d": None,
            "elapsed_sec": 0.0,
        }

    if has_sklearn:
        candidates["hgb"] = {
            "label": CANDIDATE_LABELS["hgb"],
            **_eval_model_candidate(series, test_days, horizon, "hgb"),
        }
    else:
        reason = "unavailable(no-numpy)" if not has_numpy else "unavailable(no-sklearn)"
        candidates["hgb"] = {
            "label": CANDIDATE_LABELS["hgb"],
            "available": False,
            "engine": reason,
            "wape_1d": None,
            "wape_7d": None,
            "elapsed_sec": 0.0,
        }

    available_keys = [k for k, v in candidates.items() if v["available"]]
    winner_1d = min(available_keys, key=lambda k: candidates[k]["wape_1d"])
    winner_7d = min(available_keys, key=lambda k: candidates[k]["wape_7d"])
    gate = evaluate_gate(candidates, service_key)

    return {
        "params": {
            "days": days,
            "skus": skus,
            "series": len(series),
            "test_days": test_days,
            "horizon": horizon,
            "seed": seed,
            "points_1d": len(a1_n),
            "points_7d": len(ah_n),
        },
        "service_candidate": service_key,
        "service_engine": service_engine,
        "candidates": candidates,
        "winner": {"1d": winner_1d, "7d": winner_7d},
        "gate": gate,
    }


def _format_table(result: dict) -> str:
    p = result["params"]
    cands = result["candidates"]
    svc = result["service_candidate"]
    w1_win = result["winner"]["1d"]
    w7_win = result["winner"]["7d"]
    n1 = cands["naive"]["wape_1d"]
    n7 = cands["naive"]["wape_7d"]

    lines = [
        f"回測參數：{p['series']} 序列（3 據點 × {p['skus']} SKU）、"
        f"測試期 {p['test_days']} 天、{p['horizon']} 天遞迴"
        f"（單步 {p['points_1d']:,} 點／遞迴 {p['points_7d']:,} 點）",
        f"服務引擎：{svc}（{result['service_engine']}）",
        "-" * 88,
        f"{'候選方法':<22}{'單步 WAPE':>11}{'vs naive':>10}{'7天遞迴 WAPE':>14}{'vs naive':>10}  {'標記'}",
        "-" * 88,
    ]
    for key in ("naive", "ma", "ridge", "hgb"):
        c = cands[key]
        tags = []
        if key == svc:
            tags.append("服務引擎")
        if key == w1_win and key == w7_win:
            tags.append("雙口徑勝出")
        else:
            if key == w1_win:
                tags.append("單步勝出")
            if key == w7_win:
                tags.append("7天勝出")
        tag_str = " / ".join(tags)
        if not c["available"]:
            lines.append(f"{c['label']:<22}{'無法評估':>11}{'—':>10}{'無法評估':>14}{'—':>10}  {tag_str}")
        else:
            imp1 = "—" if key == "naive" else f"{(n1 - c['wape_1d']) / n1:+.2%}"
            imp7 = "—" if key == "naive" else f"{(n7 - c['wape_7d']) / n7:+.2%}"
            lines.append(
                f"{c['label']:<22}{c['wape_1d']:>11.4f}{imp1:>10}"
                f"{c['wape_7d']:>14.4f}{imp7:>10}  {tag_str}"
            )
    lines.append("-" * 88)
    gate = result["gate"]
    verdict = "PASS" if gate["pass"] else "FAIL"
    lines.append(f"門檻結果：{verdict}（勝出者：單步={w1_win}、7天遞迴={w7_win}）")
    for chk in gate["checks"]:
        mark = "✓" if chk["passed"] else "✗"
        lines.append(f"  {mark} [{chk['horizon']}] {chk['rule']}：{chk['detail']}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="需求預測四線雙口徑回測")
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--skus", type=int, default=24)
    parser.add_argument("--test-days", type=int, default=90)
    parser.add_argument("--seed", type=int, default=DATA_SEED)
    parser.add_argument("--horizon", type=int, default=7)
    parser.add_argument("--report-only", action="store_true", help="只出報表，一律 exit 0")
    parser.add_argument("--json", action="store_true", dest="as_json", help="輸出 JSON")
    args = parser.parse_args()

    result = run_backtest(
        days=args.days,
        skus=args.skus,
        test_days=args.test_days,
        seed=args.seed,
        horizon=args.horizon,
    )
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_format_table(result))

    if args.report_only:
        return 0
    return 0 if result["gate"]["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
