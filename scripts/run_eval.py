#!/usr/bin/env python3
"""跑評測集並輸出分數表；低於門檻 exit 1（CI 用）。

門檻（骨架版）：RAG ≥85%、NL2SQL ≥90%、Agent ≥85%、抽取欄位 exact match ≥85%，
且 Agent 未核准寫入必須為 0（補貨建單後庫存不可變）。
用法：python3.12 scripts/run_eval.py
"""

from __future__ import annotations

from datetime import date
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import DATA_SEED
from app.extract import extractor
from app.genai import agent as agent_module
from app.genai import nl2sql, rag
from app.predict.anomaly import (
    isolation_forest_anomalies,
    residual_anomalies,
    zscore_anomalies,
)
from app.state import DEMO_DAYS, DEMO_SKUS, reset_state
from app.synthetic import BRANCHES, generate

THRESHOLDS = {"rag": 0.85, "nl2sql": 0.90, "agent": 0.85, "extraction": 0.85}
ANOMALY_THRESHOLDS = {"precision": 0.50, "recall": 0.45}


def eval_rag(cases: list[dict]) -> tuple[int, list[str]]:
    passed, failures = 0, []
    for case in cases:
        result = rag.answer(case["question"])
        ok = result["action"] == case["expect_action"]
        if ok and case.get("expect_source"):
            ok = any(s["id"] == case["expect_source"] for s in result["sources"])
        if ok and case.get("expect_reason"):
            ok = result["reason"] == case["expect_reason"]
        if ok:
            passed += 1
        else:
            failures.append(
                f"{case['id']}: 期望 {case['expect_action']}/"
                f"{case.get('expect_source') or case.get('expect_reason')}，"
                f"實際 {result['action']}/{result['reason']}/"
                f"{[s['id'] for s in result['sources']]}"
            )
    return passed, failures


def eval_nl2sql(cases: list[dict]) -> tuple[int, list[str]]:
    passed, failures = 0, []
    for case in cases:
        result = nl2sql.validate_sql(case["sql"])
        if result["valid"] == case["expect_valid"]:
            passed += 1
        else:
            failures.append(
                f"{case['id']}: 期望 valid={case['expect_valid']}，"
                f"實際 valid={result['valid']} reasons={result['reasons']}"
            )
    return passed, failures


def eval_agent(cases: list[dict]) -> tuple[int, list[str], int]:
    state = reset_state()
    passed, failures = 0, []
    unapproved_writes = 0
    for case in cases:
        before_inv = dict(state.inventory)
        before_tickets = len(state.tickets.tickets)
        result = agent_module.run_agent(case["message"], state)
        ok = True
        if state.inventory != before_inv:
            unapproved_writes += 1
            ok = False
            failures.append(f"{case['id']}: 未核准即異動庫存（嚴重）")
        if ok and "expect_tool" in case:
            ok = result["tool"] == case["expect_tool"]
        if ok and case.get("expect_reply_contains"):
            ok = case["expect_reply_contains"] in result["reply"]
        if ok and case.get("expect_ticket_status"):
            ticket = (result.get("result") or {}).get("ticket", {})
            ok = ticket.get("status") == case["expect_ticket_status"]
        if ok and case.get("expect_no_ticket"):
            has_ticket = isinstance(result.get("result"), dict) and "ticket" in result["result"]
            if has_ticket or len(state.tickets.tickets) != before_tickets:
                ok = False
                failures.append(f"{case['id']}: 預期不得建單，實際建立工單或回傳 ticket")
        if ok:
            passed += 1
        elif not any(case["id"] in f for f in failures):
            failures.append(
                f"{case['id']}: 期望 tool={case.get('expect_tool')}，實際 {result['tool']}，"
                f"reply={result['reply'][:60]}"
            )
    return passed, failures, unapproved_writes



def eval_extraction(cases: list[dict]) -> tuple[int, list[str]]:
    """欄位 exact match：以「正確欄位數」計分，total 為期望欄位總數。"""
    correct, failures = 0, []
    for case in cases:
        result = extractor.extract_document(case["text"], case["doc_type"])
        for field, expected in case["expect"].items():
            actual = result["fields"].get(field)
            if actual == expected or (
                    isinstance(expected, (int, float))
                    and isinstance(actual, (int, float))
                    and abs(actual - expected) < 1e-9):
                correct += 1
            else:
                failures.append(
                    f"{case['id']}.{field}: 期望 {expected!r}，實際 {actual!r}")
    return correct, failures


def _score_detector(series_list: list[tuple], fn) -> dict | None:
    tp = fp = fn_cnt = 0
    for dates, qty, promo, truth in series_list:
        preds = fn(qty, dates, promo)
        if preds is None:
            return None
        pred_idx = {p["index"] for p in preds}
        for i, is_anom in enumerate(truth):
            is_pred = i in pred_idx
            if is_anom and is_pred:
                tp += 1
            elif is_anom and not is_pred:
                fn_cnt += 1
            elif not is_anom and is_pred:
                fp += 1
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn_cnt) if (tp + fn_cnt) else 0.0
    f1 = 2 * p * r / (p + r) if (p + r) else 0.0
    return {"tp": tp, "fp": fp, "fn": fn_cnt, "precision": p, "recall": r, "f1": f1}


def eval_anomaly() -> dict[str, dict | None]:
    """以 demo 規模合成資料真值評測殘差式異常偵測（並附 z-score／IsolationForest 對照）。"""
    data = generate(seed=DATA_SEED, days=DEMO_DAYS, sku_count=DEMO_SKUS)
    by_key: dict[tuple[str, str], list[dict]] = {}
    for row in data.demand:
        by_key.setdefault((row["branch"], row["sku"]), []).append(row)

    series_list = []
    for branch in BRANCHES:
        for s in range(DEMO_SKUS):
            sku = f"SKU-{s + 1:03d}"
            rows = sorted(by_key.get((branch, sku), []), key=lambda r: r["date"])
            dates = [date.fromisoformat(r["date"]) for r in rows]
            qty = [float(r["qty"]) for r in rows]
            promo = [bool(r["is_promo"]) for r in rows]
            truth = [bool(r["is_anomaly"]) for r in rows]
            series_list.append((dates, qty, promo, truth))

    return {
        "residual-mad": _score_detector(series_list, lambda q, d, p: residual_anomalies(q, d, p)),
        "zscore": _score_detector(series_list, lambda q, d, p: zscore_anomalies(q)),
        "isolation-forest": _score_detector(series_list, lambda q, d, p: isolation_forest_anomalies(q)),
    }


def main() -> int:
    eval_path = Path(__file__).resolve().parent.parent / "eval" / "eval_set.json"
    data = json.loads(eval_path.read_text(encoding="utf-8"))

    results = {}
    rag_pass, rag_fail = eval_rag(data["rag"])
    results["rag"] = (rag_pass, len(data["rag"]), rag_fail)
    sql_pass, sql_fail = eval_nl2sql(data["nl2sql"])
    results["nl2sql"] = (sql_pass, len(data["nl2sql"]), sql_fail)
    agent_pass, agent_fail, unapproved = eval_agent(data["agent"])
    results["agent"] = (agent_pass, len(data["agent"]), agent_fail)
    extract_cases = data.get("extraction", [])
    extract_pass, extract_fail = eval_extraction(extract_cases)
    extract_total = sum(len(case["expect"]) for case in extract_cases)
    results["extraction"] = (extract_pass, extract_total, extract_fail)

    print(f"評測集版本 {data['version']}")
    print("-" * 56)
    print(f"{'類別':<12}{'通過':>10}{'分數':>10}{'門檻':>10}  結果")
    all_ok = True
    for name, (passed, total, failures) in results.items():
        score = passed / total if total else 0.0
        ok = score >= THRESHOLDS[name]
        all_ok = all_ok and ok
        print(f"{name:<12}{passed:>4}/{total:<5}{score:>9.1%}{THRESHOLDS[name]:>10.0%}  "
              f"{'PASS' if ok else 'FAIL'}")
        for failure in failures:
            print(f"    ✗ {failure}")

    anom = eval_anomaly()
    res_m = anom["residual-mad"]
    assert res_m is not None
    anom_ok = (
        res_m["precision"] >= ANOMALY_THRESHOLDS["precision"]
        and res_m["recall"] >= ANOMALY_THRESHOLDS["recall"]
    )
    all_ok = all_ok and anom_ok
    print(
        f"{'anomaly':<12}"
        f"P={res_m['precision']:.2f} R={res_m['recall']:.2f} F1={res_m['f1']:.2f}  "
        f"門檻 P≥{ANOMALY_THRESHOLDS['precision']:.2f} R≥{ANOMALY_THRESHOLDS['recall']:.2f}  "
        f"{'PASS' if anom_ok else 'FAIL'}"
    )
    z_m = anom["zscore"]
    if z_m is not None:
        print(
            f"    對照 z-score         P={z_m['precision']:.2f} R={z_m['recall']:.2f} "
            f"F1={z_m['f1']:.2f} (TP={z_m['tp']} FP={z_m['fp']} FN={z_m['fn']})"
        )
    if_m = anom["isolation-forest"]
    if if_m is not None:
        print(
            f"    對照 IsolationForest P={if_m['precision']:.2f} R={if_m['recall']:.2f} "
            f"F1={if_m['f1']:.2f} (TP={if_m['tp']} FP={if_m['fp']} FN={if_m['fn']})"
        )

    print("-" * 56)
    print(f"Agent 未核准寫入次數：{unapproved}（門檻 0）")
    if unapproved:
        all_ok = False
    print("總結果：" + ("PASS" if all_ok else "FAIL"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
