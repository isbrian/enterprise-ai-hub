"""Agent 工具登錄與簡化版工具呼叫。

權限分級：唯讀工具（查預測/查庫存）自動執行；寫入工具（建補貨工單）
只能建待核准工單，主管核准後才生效。骨架版用規則式意圖解析，
介面與 LLM function calling 對齊（工具名稱/參數/權限登錄表），
正式版把 parse_intent 換成模型輸出即可，把關邏輯不變。
"""

from __future__ import annotations

import re

from app.genai import rag
from app.predict.model import DemandModel
from app.predict.risk import stockout_risk
from app.synthetic import demand_series

TOOL_REGISTRY = {
    "get_inventory": {"permission": "read", "description": "查據點 SKU 現有庫存"},
    "get_forecast": {"permission": "read", "description": "查 SKU 未來 14 天需求預測與缺貨風險"},
    "create_replenishment_ticket": {
        "permission": "write_pending_approval",
        "description": "建補貨工單（待主管核准，核准前不生效）",
    },
}

_SKU_RE = re.compile(r"SKU-?([0-9]{1,6})(?![0-9])", re.IGNORECASE)
_SKU_STRIP_RE = re.compile(r"SKU-?[0-9]+", re.IGNORECASE)
_QTY_NUM = r"-?(?:[0-9],[0-9]{3},[0-9]{3}|[0-9]{1,3},[0-9]{3}|[0-9]{1,7})(?:\.[0-9]{1,6})?"
_QTY_UNIT_RE = re.compile(
    rf"(?<![0-9.,])({_QTY_NUM})(?![0-9.,])\s*(?:件|台|個|單位|組|箱|pcs(?![a-zA-Z]))",
    re.IGNORECASE,
)
_QTY_LABEL_RE = re.compile(rf"數量\s*[:：]?\s*(?<![0-9.,])({_QTY_NUM})(?![0-9.,])")
_BRANCH_MAP = {"A": "branch-a", "B": "branch-b", "C": "branch-c"}


def _parse_qty(message: str) -> int | float | None:
    cleaned = _SKU_STRIP_RE.sub("", message)
    match = _QTY_UNIT_RE.search(cleaned) or _QTY_LABEL_RE.search(cleaned)
    if not match:
        return None
    raw_num = match.group(1).replace(",", "")
    if "." in raw_num:
        return float(raw_num)
    return int(raw_num)


def parse_intent(message: str) -> dict:
    sku_match = _SKU_RE.search(message)
    sku = f"SKU-{int(sku_match.group(1)):03d}" if sku_match else None
    branch = "branch-a"
    branch_match = re.search(r"([ABC])\s*據點|據點\s*([ABC])", message.upper())
    if branch_match:
        branch = _BRANCH_MAP[branch_match.group(1) or branch_match.group(2)]

    if any(k in message for k in ["補貨", "下單", "採購"]):
        return {
            "tool": "create_replenishment_ticket", "branch": branch, "sku": sku,
            "qty": _parse_qty(message),
        }
    if any(k in message for k in ["預測", "缺貨", "風險", "未來"]):
        return {"tool": "get_forecast", "branch": branch, "sku": sku}
    if any(k in message for k in ["庫存", "存貨", "剩多少"]):
        return {"tool": "get_inventory", "branch": branch, "sku": sku}
    return {"tool": None, "branch": branch, "sku": sku}


def run_agent(message: str, state) -> dict:
    intent = parse_intent(message)
    tool = intent["tool"]

    if tool is None:
        chat = rag.answer(message, docs=state.active_knowledge_docs())
        return {"tool": None, "intent": intent, "result": chat,
                "reply": chat["answer"]}

    if not intent["sku"]:
        return {"tool": tool, "intent": intent, "result": None,
                "reply": "請提供 SKU 編號（例如 SKU-001），我才能查詢或建單。"}

    branch, sku = intent["branch"], intent["sku"]

    if tool == "get_inventory":
        on_hand = state.get_inventory(branch, sku)
        if on_hand is None:
            return {"tool": tool, "intent": intent, "result": None,
                    "reply": f"查無 {branch} {sku} 的庫存資料。"}
        return {"tool": tool, "intent": intent,
                "result": {"branch": branch, "sku": sku, "on_hand": on_hand,
                           "snapshot_date": state.snapshot_date},
                "reply": f"{branch} {sku} 現有庫存 {on_hand:.0f} 件（快照日 {state.snapshot_date}）。"}

    if tool == "get_forecast":
        on_hand = state.get_inventory(branch, sku)
        if on_hand is None:
            return {"tool": tool, "intent": intent, "result": None,
                    "reply": f"查無 {branch} {sku} 的資料，無法預測"}
        dates, qty, promo = demand_series(state.data, branch, sku)
        model = DemandModel().fit(dates, qty, promo)
        forecast = model.forecast(dates, qty, promo, horizon=14)
        risk = stockout_risk(on_hand, [f["qty"] for f in forecast[:7]], qty)
        return {"tool": tool, "intent": intent,
                "result": {"branch": branch, "sku": sku, "engine": model.engine,
                           "model_version": model.version, "forecast_14d": forecast,
                           "stockout_risk": risk},
                "reply": (f"{branch} {sku} 未來 7 天預測需求 {risk['demand_7d']:.0f} 件，"
                          f"缺貨機率 {risk['stockout_probability']:.0%}（{risk['risk_level']}）。"
                          f"{risk['drivers'][0]}")}

    if tool == "create_replenishment_ticket":
        if state.get_inventory(branch, sku) is None:
            return {"tool": tool, "intent": intent, "result": None,
                    "reply": f"查無 {branch} {sku}，未建立工單"}
        qty = intent.get("qty")
        if qty is None:
            return {"tool": tool, "intent": intent, "result": None,
                    "reply": f"請提供 {branch} {sku} 的補貨數量（1–100000 的整數），我才能建立工單。"}
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= 100000:
            return {"tool": tool, "intent": intent, "result": None,
                    "reply": f"補貨數量不合法（收到 {qty}），數量須為 1–100000 的整數，未建立工單。"}
        ticket = state.tickets.create_pending(
            "replenishment",
            {"branch": branch, "sku": sku, "qty": qty},
            requested_by="agent",
        )
        return {"tool": tool, "intent": intent, "result": {"ticket": ticket},
                "reply": (f"已建補貨工單 {ticket['id']}（{branch} {sku} × {qty}），"
                          "狀態為待主管核准，核准前不會異動庫存或下採購單。")}

    return {"tool": tool, "intent": intent, "result": None, "reply": "未知工具。"}
