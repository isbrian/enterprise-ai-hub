"""結構化匯入 schema：orders / inventory / tickets 的欄位驗證與主鍵。

原則：錯誤列進隔離清單（含原因）不中斷整批；驗證在程式碼做，
不交給模型。表頭支援中英文別名（舊系統匯出常是中文表頭）。
"""

from __future__ import annotations

import math
import re
from datetime import date

BRANCHES = {"branch-a", "branch-b", "branch-c"}
BRANCH_ALIASES = {"A 據點": "branch-a", "B 據點": "branch-b", "C 據點": "branch-c",
                  "a": "branch-a", "b": "branch-b", "c": "branch-c"}
SKU_RE = re.compile(r"^SKU-\d{3}$")

# 欄位定義：(型別, 必填, 範圍/格式說明)；型別: str/int/float/date/branch/sku/enum
SCHEMAS: dict[str, dict] = {
    "orders": {
        "pk": ["order_id"],
        "fields": {
            "order_id": ("str", True, re.compile(r"^ORD-\d{4,}$")),
            "date": ("date", True, None),
            "branch": ("branch", True, None),
            "sku": ("sku", True, None),
            "qty": ("int", True, (1, 100000)),
            "unit_price": ("float", True, (0, 10_000_000)),
            "amount": ("float", False, (0, 1_000_000_000)),
        },
        "aliases": {"訂單編號": "order_id", "日期": "date", "據點": "branch",
                    "品號": "sku", "數量": "qty", "單價": "unit_price", "金額": "amount"},
    },
    "inventory": {
        "pk": ["date", "branch", "sku"],
        "fields": {
            "date": ("date", True, None),
            "branch": ("branch", True, None),
            "sku": ("sku", True, None),
            "on_hand": ("float", True, (0, 1_000_000)),
            "reorder_point": ("float", False, (0, 1_000_000)),
        },
        "aliases": {"日期": "date", "據點": "branch", "品號": "sku",
                    "庫存量": "on_hand", "補貨點": "reorder_point"},
    },
    "tickets": {
        "pk": ["ticket_id"],
        "fields": {
            "ticket_id": ("str", True, re.compile(r"^T-\d{4,}$")),
            "date": ("date", True, None),
            "branch": ("branch", True, None),
            "sku": ("sku", True, None),
            "type": ("enum", True, {"repair", "maintenance", "install"}),
            "sla_hours": ("float", True, (0.1, 720)),
            "handle_hours": ("float", False, (0, 720)),
            "breached": ("int", False, (0, 1)),
        },
        "aliases": {"工單編號": "ticket_id", "日期": "date", "據點": "branch",
                    "品號": "sku", "類型": "type", "SLA小時": "sla_hours",
                    "處理小時": "handle_hours", "是否逾時": "breached"},
    },
}

STRUCTURED_KINDS = tuple(SCHEMAS.keys())


def normalize_headers(kind: str, row: dict) -> dict:
    aliases = SCHEMAS[kind]["aliases"]
    return {aliases.get(str(k).strip(), str(k).strip()): v for k, v in row.items()}


def _convert(field: str, spec: tuple, value) -> tuple[object, str | None]:
    kind, _required, rule = spec
    text = str(value).strip()
    if kind == "str":
        if rule is not None and not rule.match(text):
            return None, f"{field} 格式不符：{text!r}"
        return text, None
    if kind == "date":
        try:
            # 容忍 2026/12/29 舊系統格式，統一輸出 ISO
            return date.fromisoformat(text.replace("/", "-")).isoformat(), None
        except ValueError:
            return None, f"{field} 日期格式錯誤：{text!r}（需 YYYY-MM-DD）"
    if kind == "branch":
        branch = BRANCH_ALIASES.get(text, text.lower())
        if branch not in BRANCHES:
            return None, f"{field} 據點不存在：{text!r}"
        return branch, None
    if kind == "sku":
        if not SKU_RE.match(text):
            return None, f"{field} SKU 格式錯誤：{text!r}（需 SKU-###）"
        return text, None
    if kind == "enum":
        if text not in rule:
            return None, f"{field} 值不在允許清單 {sorted(rule)}：{text!r}"
        return text, None
    if kind in ("int", "float"):
        cleaned = text.replace(",", "").replace("NT$", "").strip()
        if not cleaned or not cleaned.isascii() or "_" in cleaned:
            return None, f"{field} 不是數字：{text!r}"
        try:
            raw_float = float(cleaned)
        except ValueError:
            return None, f"{field} 不是數字：{text!r}"
        except OverflowError:
            return None, f"{field} 不是有限數字：{text!r}"
        if not math.isfinite(raw_float):
            return None, f"{field} 不是有限數字：{text!r}"
        if kind == "int":
            try:
                number = int(raw_float)
            except (ValueError, OverflowError):
                return None, f"{field} 不是有限數字：{text!r}"
            if raw_float != number:
                return None, f"{field} 需為整數：{text!r}"
        else:
            number = raw_float
        low, high = rule
        if not low <= number <= high:
            return None, f"{field} 超出範圍 [{low}, {high}]：{number}"
        return number, None
    return text, None


def validate_row(kind: str, raw_row: dict) -> tuple[dict | None, list[str]]:
    """驗證單列；成功回傳型別轉換後的 dict，失敗回傳 (None, 錯誤清單)。"""
    schema = SCHEMAS[kind]
    row = normalize_headers(kind, raw_row)
    cleaned: dict = {}
    errors: list[str] = []
    for field, spec in schema["fields"].items():
        _type, required, _rule = spec
        value = row.get(field)
        if value is None or str(value).strip() == "":
            if required:
                errors.append(f"必填欄位缺失：{field}")
            continue
        converted, error = _convert(field, spec, value)
        if error:
            errors.append(error)
        else:
            cleaned[field] = converted
    # 跨欄位一致性：訂單金額應約等於數量×單價（容忍四捨五入 1 元）
    if kind == "orders" and not errors and "amount" in cleaned:
        expected = cleaned["qty"] * cleaned["unit_price"]
        if abs(cleaned["amount"] - expected) > 1.0:
            errors.append(f"amount 與 qty×unit_price 不一致：{cleaned['amount']} vs {expected}")
    if errors:
        return None, errors
    return cleaned, []


def primary_key(kind: str, row: dict) -> tuple:
    return tuple(row[field] for field in SCHEMAS[kind]["pk"])
