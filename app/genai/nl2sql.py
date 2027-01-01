"""NL2SQL 把關：SQL 驗證器（唯讀、白名單、擋多語句與危險關鍵字）。

自然語言產生 SQL 可以換 LLM，但「能不能執行」永遠由這個驗證器決定，
不信任模型輸出。骨架附規則式產生器示範常見問題；正式版由 LLM 產生後
同樣先過驗證器、附 SQL 原文供人核對。
"""

from __future__ import annotations

import re

ALLOWED_TABLES = {"demand_daily", "inventory_daily", "repair_tickets", "sku", "branch"}
ALLOWED_FUNCTIONS = {
    "count", "sum", "avg", "min", "max", "round", "coalesce",
    "nullif", "abs", "lower", "upper", "date_trunc", "cast",
}
_FUNCTION_KEYWORDS = {
    "select", "from", "where", "and", "or", "not", "in", "exists", "any", "all",
    "some", "on", "using", "join", "over", "as", "values", "when", "then", "else",
    "case", "by", "distinct", "between", "like", "ilike", "is", "filter", "having",
    "limit", "offset", "lateral",
}
_FROM_EXIT_KEYWORDS = {
    "where", "group", "order", "having", "limit", "offset",
    "union", "window", "for", "fetch",
}
FORBIDDEN_KEYWORDS = [
    "insert", "update", "delete", "drop", "alter", "create", "truncate",
    "grant", "revoke", "copy", "execute", "call", "union", "into",
    "pg_sleep", "dblink", "vacuum", "analyze",
]
MAX_LIMIT = 1000
_BACKSLASH = chr(92)


# ponytail: minimum: 自寫 tokenizer＋規則走訪（只涵蓋本專案需要的 SELECT 子集） | upgrade if: 需要支援 CTE、window、UNION 等完整語法，或要直接執行 LLM 產生的複雜查詢時，改用 sqlglot 解析 AST
def _tokenize(body: str) -> tuple[list[tuple[str, str]], list[str]]:
    """將去掉結尾分號後的 SQL 拆成 token 串列，同時收集詞法錯誤。"""
    tokens: list[tuple[str, str]] = []
    errors: list[str] = []
    n = len(body)
    i = 0

    while i < n:
        ch = body[i]

        if ch in (_BACKSLASH, "$"):
            errors.append("禁止反斜線與 $（跳脫字串、dollar-quoted 字串）")
            i += 1
            continue

        if ch == "'":
            start = i
            i += 1
            closed = False
            while i < n:
                c = body[i]
                if c in (_BACKSLASH, "$"):
                    errors.append("禁止反斜線與 $（跳脫字串、dollar-quoted 字串）")
                    i += 1
                    continue
                if c == "'":
                    if i + 1 < n and body[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                errors.append("字串未閉合")
            tokens.append(("STRING", body[start:i]))
            continue

        if ch in (" ", "\t", "\n", "\r"):
            i += 1
            continue

        if ord(ch) > 127 or ord(ch) < 32 or ord(ch) == 127:
            errors.append("字串以外只允許 ASCII 字元")
            i += 1
            continue

        if ch in ('"', "`", "[", "]"):
            errors.append("禁止引號識別字")
            i += 1
            continue

        if "0" <= ch <= "9":
            start = i
            i += 1
            while i < n and (body[i].isascii() and (body[i].isalnum() or body[i] in ("_", "."))):
                i += 1
            tokens.append(("NUMBER", body[start:i]))
            continue

        if ch.isascii() and (ch.isalpha() or ch == "_"):
            start = i
            i += 1
            while i < n and (body[i].isascii() and (body[i].isalnum() or body[i] == "_")):
                i += 1
            tokens.append(("IDENT", body[start:i].lower()))
            continue

        if ch == "(":
            tokens.append(("LPAREN", ch))
        elif ch == ")":
            tokens.append(("RPAREN", ch))
        elif ch == ",":
            tokens.append(("COMMA", ch))
        elif ch == ".":
            tokens.append(("DOT", ch))
        else:
            tokens.append(("OP", ch))
        i += 1

    return tokens, errors


def validate_sql(sql: str) -> dict:
    """回傳 {valid, reasons[], tables[], normalized}。"""
    reasons: list[str] = []
    if not sql or not sql.strip():
        return {"valid": False, "reasons": ["SQL 為空"], "tables": [], "normalized": ""}

    raw = sql.strip()
    if "--" in raw or "/*" in raw or "*/" in raw:
        reasons.append("禁止 SQL 註解（-- 或 /* */）")

    body = raw[:-1].strip() if raw.endswith(";") else raw
    if ";" in body:
        reasons.append("禁止多語句（;）")

    lowered = re.sub(r"'[^']*'", "''", body.lower())  # 字串字面值不參與關鍵字檢查
    if not re.match(r"^select\b", lowered):
        reasons.append("只允許 SELECT 查詢")
    for kw in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{kw}\b", lowered):
            reasons.append(f"禁止關鍵字：{kw}")
    if re.search(r"\bor\s+1\s*=\s*1\b", lowered) or re.search(r"\bor\s+'1'\s*=\s*'1'", lowered):
        reasons.append("疑似注入條件 OR 1=1")

    tokens, tok_errors = _tokenize(body)
    reasons.extend(tok_errors)

    tables: list[str] = []
    has_from = False
    has_depth0_limit = False
    depth = 0
    from_clause_depths: set[int] = set()

    for idx, (kind, val) in enumerate(tokens):
        nxt = tokens[idx + 1] if idx + 1 < len(tokens) else None

        if kind == "LPAREN":
            depth += 1
            continue
        if kind == "RPAREN":
            if depth == 0:
                reasons.append("括號不成對")
            else:
                from_clause_depths.discard(depth)
                depth -= 1
            continue
        if kind == "COMMA" and depth in from_clause_depths:
            reasons.append("禁止逗號 join，請改用 JOIN … ON")
            continue
        if kind != "IDENT":
            continue

        if val == "table":
            reasons.append("禁止 TABLE 指令")

        if depth in from_clause_depths and val in _FROM_EXIT_KEYWORDS:
            from_clause_depths.discard(depth)

        if val in ("from", "join"):
            if val == "from":
                has_from = True
                from_clause_depths.add(depth)
            if nxt is not None and nxt[0] == "LPAREN":
                after = tokens[idx + 2] if idx + 2 < len(tokens) else None
                if after is None or after != ("IDENT", "select"):
                    reasons.append("FROM／JOIN 後的括號只允許子查詢（SELECT …）")
            elif nxt is not None and nxt[0] == "IDENT":
                table_name = nxt[1]
                tables.append(table_name)
                if table_name not in ALLOWED_TABLES:
                    reasons.append(f"資料表不在白名單：{table_name}")
                after = tokens[idx + 2] if idx + 2 < len(tokens) else None
                if after is not None and after[0] == "DOT":
                    reasons.append(f"禁止 schema 限定名稱：{table_name}")
            else:
                reasons.append("FROM／JOIN 後必須是白名單資料表或子查詢")

        if nxt is not None and nxt[0] == "LPAREN" and val not in _FUNCTION_KEYWORDS:
            if val not in ALLOWED_FUNCTIONS:
                reasons.append(f"函式不在白名單：{val}")

        if val == "limit" and depth == 0:
            has_depth0_limit = True
            if nxt is not None and nxt[0] == "NUMBER" and nxt[1].isascii() and nxt[1].isdigit():
                if int(nxt[1]) > MAX_LIMIT:
                    reasons.append(f"LIMIT 不可超過 {MAX_LIMIT}")
            else:
                reasons.append("LIMIT 必須是整數常數")

    if depth != 0:
        reasons.append("括號不成對")
    if not has_from:
        reasons.append("找不到 FROM 資料表")
    if not has_depth0_limit:
        reasons.append("必須指定 LIMIT（防全表掃描）")

    dedup_reasons = list(dict.fromkeys(reasons))

    return {
        "valid": not dedup_reasons,
        "reasons": dedup_reasons,
        "tables": tables,
        "normalized": body,
    }


def generate_sql(question: str) -> dict:
    """規則式 NL2SQL 示範（骨架）：常見查數問題 → 唯讀 SQL，先過驗證器。"""
    q = question
    if "缺貨" in q and ("據點" in q or "分店" in q):
        sql = (
            "SELECT branch, COUNT(*) AS stockout_days FROM inventory_daily "
            "WHERE stockout = 1 GROUP BY branch ORDER BY stockout_days DESC LIMIT 10"
        )
    elif "需求" in q and "SKU" in q.upper():
        sql = (
            "SELECT sku, SUM(qty) AS total_qty FROM demand_daily "
            "GROUP BY sku ORDER BY total_qty DESC LIMIT 10"
        )
    elif "工單" in q and ("逾時" in q or "SLA" in q.upper()):
        sql = (
            "SELECT branch, COUNT(*) AS breached FROM repair_tickets "
            "WHERE breached = 1 GROUP BY branch ORDER BY breached DESC LIMIT 10"
        )
    else:
        return {
            "sql": None, "valid": False,
            "reasons": ["規則式產生器無法對應此問題（正式版由 LLM 產生後過驗證器）"],
            "generator": "rule-based-demo",
        }
    result = validate_sql(sql)
    return {"sql": sql, "generator": "rule-based-demo", **result}
