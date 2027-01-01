"""文件抽取：維修報告 / 發票 → 結構化 JSON＋每欄信心＋人工確認佇列。

抽取策略（把關邏輯不交給模型）：
- mock 模式：規則/regex 抽取（標籤欄位優先），可完整驗證、零外部呼叫。
- 正式模式（Azure OpenAI / Gemini 已設定）：LLM 抽取 JSON 後仍走同一套
  欄位驗證；LLM 失敗或 JSON 不合法時降級規則抽取並標示 degraded。
- 每欄位附信心分數；整體信心低、必填缺失或驗證失敗 → 進人工確認佇列
  （附原文片段與原因），不丟棄、不假裝成功。

Schema：
- repair_report: report_id, date, branch, sku, issue, action, result,
  labor_hours, parts_amount, total_amount（必填：report_id/date/branch/sku/total_amount）
- invoice: invoice_no, date, branch, sku, item, qty, unit_price,
  subtotal, tax, total_amount（必填：invoice_no/date/total_amount）
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timezone

from app.genai.providers import get_provider

CONFIDENCE_THRESHOLD = 0.75
DOC_TYPES = ("repair_report", "invoice")
DOC_TYPE_ALIASES = {"維修報告": "repair_report", "repair": "repair_report",
                    "發票": "invoice"}

# 欄位定義：labels（中文標籤候選）、type、required
FIELD_SPECS: dict[str, dict[str, dict]] = {
    "repair_report": {
        "report_id": {"labels": ["維修單號", "報告編號", "單號"], "type": "id",
                      "pattern": r"RPT-\d{4,}", "required": True},
        "date": {"labels": ["維修日期", "日期"], "type": "date", "required": True},
        "branch": {"labels": ["據點", "服務據點"], "type": "branch", "required": True},
        "sku": {"labels": ["品號", "設備型號", "SKU"], "type": "sku", "required": True},
        "issue": {"labels": ["故障描述", "問題描述", "故障現象"], "type": "text"},
        "action": {"labels": ["處理方式", "維修內容", "處理內容"], "type": "text"},
        "result": {"labels": ["處理結果", "結果"], "type": "text"},
        "labor_hours": {"labels": ["工時", "維修工時"], "type": "float",
                        "range": (0, 72)},
        "parts_amount": {"labels": ["零件費", "零件金額"], "type": "money"},
        "total_amount": {"labels": ["總金額", "合計", "應收金額"], "type": "money",
                         "required": True},
    },
    "invoice": {
        "invoice_no": {"labels": ["發票號碼", "發票編號"], "type": "id",
                       "pattern": r"(?:[A-Z]{2}-\d{8}|INV-\d{4,})", "required": True},
        "date": {"labels": ["開立日期", "日期"], "type": "date", "required": True},
        "branch": {"labels": ["據點", "銷售據點"], "type": "branch"},
        "sku": {"labels": ["品號", "SKU"], "type": "sku"},
        "item": {"labels": ["品名", "項目"], "type": "text"},
        "qty": {"labels": ["數量"], "type": "int", "range": (1, 100000)},
        "unit_price": {"labels": ["單價"], "type": "money"},
        "subtotal": {"labels": ["小計", "銷售額"], "type": "money"},
        "tax": {"labels": ["稅額", "營業稅"], "type": "money"},
        "total_amount": {"labels": ["總計", "總金額", "含稅總額"], "type": "money",
                         "required": True},
    },
}

BRANCH_ALIASES = {"A 據點": "branch-a", "B 據點": "branch-b", "C 據點": "branch-c",
                  "branch-a": "branch-a", "branch-b": "branch-b",
                  "branch-c": "branch-c"}


def normalize_doc_type(doc_type: str) -> str | None:
    key = (doc_type or "").strip()
    if key in DOC_TYPES:
        return key
    return DOC_TYPE_ALIASES.get(key)


def _labeled_value(text: str, labels: list[str]) -> str | None:
    for label in labels:
        match = re.search(rf"{re.escape(label)}\s*[:：]\s*(.+)", text)
        if match:
            return match.group(1).strip().rstrip("。；;")
    return None


def _convert(spec: dict, raw: str) -> tuple[object, str | None]:
    kind = spec["type"]
    if kind == "text":
        return raw, None
    if kind == "id":
        match = re.search(spec["pattern"], raw)
        if not match:
            return None, f"單號格式不符：{raw!r}"
        return match.group(0), None
    if kind == "sku":
        match = re.search(r"SKU-\d{3}", raw)
        if not match:
            return None, f"SKU 格式錯誤：{raw!r}（需 SKU-###）"
        return match.group(0), None
    if kind == "branch":
        for alias, branch in BRANCH_ALIASES.items():
            if alias in raw:
                return branch, None
        return None, f"據點無法辨識：{raw!r}"
    if kind == "date":
        match = re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", raw)
        if not match:
            return None, f"日期格式錯誤：{raw!r}（需 YYYY-MM-DD）"
        try:
            return date.fromisoformat(match.group(0).replace("/", "-")).isoformat(), None
        except ValueError:
            return None, f"日期不存在：{match.group(0)!r}"
    if kind in ("int", "float", "money"):
        cleaned = re.sub(r"(NT\$|新台幣|元|小時|hr|,|\s)", "", raw, flags=re.I)
        if not cleaned or not cleaned.isascii() or "_" in cleaned:
            return None, f"不是數字：{raw!r}"
        try:
            number = float(cleaned)
        except ValueError:
            return None, f"不是數字：{raw!r}"
        except OverflowError:
            return None, f"不是有限數字：{raw!r}"
        if not math.isfinite(number):
            return None, f"不是有限數字：{raw!r}"
        if kind == "int":
            try:
                int_val = int(number)
            except (ValueError, OverflowError):
                return None, f"不是有限數字：{raw!r}"
            if number != int_val:
                return None, f"需為整數：{raw!r}"
            number = int_val
        if kind == "money" and number < 0:
            return None, f"金額不可為負：{number}"
        low, high = spec.get("range", (None, None))
        if low is not None and not low <= number <= high:
            return None, f"超出範圍 [{low}, {high}]：{number}"
        return number, None
    return raw, None


def extract_with_rules(text: str, doc_type: str) -> dict:
    """規則抽取：回傳 fields / confidence / field_errors（未做佇列決策）。"""
    specs = FIELD_SPECS[doc_type]
    fields: dict = {}
    confidence: dict[str, float] = {}
    errors: dict[str, str] = {}
    for field, spec in specs.items():
        raw = _labeled_value(text, spec["labels"])
        if raw is None and spec["type"] in ("id", "sku"):
            # 無標籤時退而求其次：全文找格式相符的識別碼（信心較低）
            pattern = spec.get("pattern") or r"SKU-\d{3}"
            match = re.search(pattern, text)
            if match:
                raw = match.group(0)
                value, error = _convert(spec, raw)
                if error:
                    errors[field] = error
                    confidence[field] = 0.4
                else:
                    fields[field] = value
                    confidence[field] = 0.8
                continue
        if raw is None:
            confidence[field] = 0.0
            if spec.get("required"):
                errors[field] = "必填欄位缺失"
            continue
        value, error = _convert(spec, raw)
        if error:
            errors[field] = error
            confidence[field] = 0.4
        else:
            fields[field] = value
            confidence[field] = 0.95
    # 跨欄位一致性（標記不丟棄）
    if doc_type == "invoice" and all(
            k in fields for k in ("subtotal", "tax", "total_amount")):
        if abs(fields["subtotal"] + fields["tax"] - fields["total_amount"]) > 1.0:
            errors["total_amount"] = (
                f"總計與小計+稅額不一致：{fields['total_amount']} vs "
                f"{fields['subtotal'] + fields['tax']}")
            confidence["total_amount"] = min(confidence.get("total_amount", 0), 0.4)
    if doc_type == "invoice" and all(
            k in fields for k in ("qty", "unit_price", "subtotal")):
        if abs(fields["qty"] * fields["unit_price"] - fields["subtotal"]) > 1.0:
            errors["subtotal"] = (
                f"小計與數量×單價不一致：{fields['subtotal']} vs "
                f"{fields['qty'] * fields['unit_price']}")
            confidence["subtotal"] = min(confidence.get("subtotal", 0), 0.4)
    return {"fields": fields, "confidence": confidence, "field_errors": errors}


def _extract_with_llm(text: str, doc_type: str, provider) -> dict:
    """LLM 抽取路徑（正式模式）：產出仍過同一套欄位驗證。"""
    specs = FIELD_SPECS[doc_type]
    system = ("你是文件抽取器。只輸出 JSON 物件，鍵為指定欄位，"
              "文件中沒有的欄位填 null，不可推論或編造。")
    user = f"欄位：{list(specs.keys())}\n\n文件內容：\n{text}"
    raw_reply = provider.complete(system, user)
    parsed = json.loads(re.search(r"\{.*\}", raw_reply, re.S).group(0))
    # 把 LLM 結果轉成標籤文字再走規則驗證，確保把關一致
    lines = []
    for field, spec in specs.items():
        value = parsed.get(field)
        if value is not None:
            lines.append(f"{spec['labels'][0]}：{value}")
    result = extract_with_rules("\n".join(lines), doc_type)
    result["confidence"] = {k: (0.85 if v >= 0.95 else v)
                            for k, v in result["confidence"].items()}
    return result


def extract_document(text: str, doc_type: str, state=None, provider=None) -> dict:
    """抽取入口。低信心/必填缺失/驗證失敗 → 進人工確認佇列（若提供 state）。"""
    normalized = normalize_doc_type(doc_type)
    if normalized is None:
        raise ValueError(f"不支援的 doc_type：{doc_type}（需 {list(DOC_TYPES)}）")
    provider = provider or get_provider()
    method = "rules"
    degraded = bool(getattr(provider, "degraded", False))
    degrade_reason = getattr(provider, "degrade_reason", "")
    if provider.name != "mock":
        try:
            result = _extract_with_llm(text, normalized, provider)
            method = f"llm:{provider.name}"
        except Exception as exc:  # LLM 失敗降級規則，不讓抽取整體失敗
            result = extract_with_rules(text, normalized)
            degraded = True
            degrade_reason = f"LLM 抽取失敗降級規則：{type(exc).__name__}"
    else:
        result = extract_with_rules(text, normalized)

    specs = FIELD_SPECS[normalized]
    required = [f for f, s in specs.items() if s.get("required")]
    overall = (round(sum(result["confidence"].get(f, 0.0) for f in required)
                     / len(required), 3) if required else 0.0)
    queue_reasons = []
    if overall < CONFIDENCE_THRESHOLD:
        queue_reasons.append(f"整體信心 {overall} 低於門檻 {CONFIDENCE_THRESHOLD}")
    for field in required:
        if field not in result["fields"]:
            queue_reasons.append(f"必填欄位缺失或無效：{field}")
    if result["field_errors"]:
        queue_reasons.append(f"欄位驗證失敗：{sorted(result['field_errors'])}")

    output = {
        "doc_type": normalized,
        "method": method,
        "provider": provider.name,
        "degraded": degraded,
        "degrade_reason": degrade_reason,
        "fields": result["fields"],
        "confidence": result["confidence"],
        "overall_confidence": overall,
        "field_errors": result["field_errors"],
        "needs_review": bool(queue_reasons),
        "queue_id": None,
    }
    if queue_reasons and state is not None:
        item = {
            "queue_id": state.next_extract_id(),
            "doc_type": normalized,
            "status": "pending_review",
            "reasons": queue_reasons,
            "fields": result["fields"],
            "field_errors": result["field_errors"],
            "overall_confidence": overall,
            "raw_excerpt": text[:500],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        state.extract_queue.append(item)
        output["queue_id"] = item["queue_id"]
        output["queue_reasons"] = queue_reasons
    return output


def list_queue(state) -> list[dict]:
    return list(state.extract_queue)
