"""ETL 匯入服務：來源解析 → 驗證/隔離/去重 → 寫入 state → ImportReport。

- 結構化（orders/inventory/tickets）：CSV/XLSX，錯誤列隔離不中斷整批，
  主鍵去重（同批＋既有資料），成功列寫入 state.imported。
- 知識文件（knowledge）：TXT/MD/PDF（或 CSV/XLSX 的 title/content 欄），
  同標題重匯入取代舊版（version+1、舊版 active=False），匯入後 RAG 可答。
- PDF 抽不到文字回 status=needs_ocr，不匯入空內容。
骨架狀態為 in-memory；正式版落 PostgreSQL（compose 已備 db）。
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

from app.etl import parsers
from app.etl.schemas import STRUCTURED_KINDS, primary_key, validate_row

SUPPORTED_KINDS = STRUCTURED_KINDS + ("knowledge",)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _base_report(state, filename: str, kind: str, fmt: str) -> dict:
    return {
        "job_id": state.next_job_id(),
        "filename": filename,
        "kind": kind,
        "format": fmt,
        "status": "running",
        "total_rows": 0,
        "succeeded": 0,
        "quarantined": [],
        "quarantined_count": 0,
        "duplicates": 0,
        "duration_ms": 0,
        "engine": "",
        "details": {},
        "created_at": _now(),
    }


def _finish(state, report: dict, started: float) -> dict:
    report["quarantined_count"] = len(report["quarantined"])
    if report["status"] == "running":
        report["status"] = ("completed_with_quarantine" if report["quarantined"]
                            else "completed")
    report["duration_ms"] = round((time.perf_counter() - started) * 1000, 1)
    state.import_jobs[report["job_id"]] = report
    return report


def _import_structured(state, report: dict, rows: list[dict]) -> None:
    kind = report["kind"]
    store = state.imported[kind]
    staged: dict[tuple, dict] = {}
    report["total_rows"] = len(rows)
    for index, raw in enumerate(rows, start=2):  # 第 1 列是表頭，資料從第 2 列起
        try:
            cleaned, errors = validate_row(kind, raw)
            if errors:
                report["quarantined"].append(
                    {"row": index, "reasons": errors, "raw": raw})
                continue
            pk = primary_key(kind, cleaned)
        except Exception as exc:
            report["quarantined"].append(
                {"row": index, "reasons": [f"列處理例外：{type(exc).__name__}"],
                 "raw": raw})
            continue
        if pk in store or pk in staged:  # 與既有資料重複或同批重複
            report["duplicates"] += 1
            continue
        staged[pk] = cleaned
        report["succeeded"] += 1
    store.update(staged)
    report["details"] = {"stored_total": len(store)}


def _derive_title(filename: str, text: str) -> tuple[str, str]:
    """知識文件標題：優先 Markdown 一級標題，其次檔名；回傳 (title, content)。"""
    lines = [line.rstrip() for line in text.strip().splitlines()]
    for i, line in enumerate(lines):
        if line.startswith("# "):
            title = line[2:].strip()
            content = "\n".join(lines[i + 1:]).strip()
            return title, content or text.strip()
        if line.strip():
            break
    return Path(filename).stem, text.strip()


def _auto_keywords(title: str, content: str) -> list[str]:
    """粗略關鍵字：標題、去通用後綴的標題主幹、標題四字詞段。

    例：「延長保固方案」→ [延長保固方案, 延長保固]，讓「延長保固一年多少錢」
    這類問法能命中新文件而非只命中 seed 的保固政策。
    """
    keywords = [title]
    stem = re.sub(r"(方案|政策|流程|建議|SOP|說明|規範)$", "", title).strip()
    if len(stem) >= 2 and stem not in keywords:
        keywords.append(stem)
    for i in range(0, max(0, len(title) - 3), 4):
        chunk = title[i:i + 4]
        if chunk not in keywords:
            keywords.append(chunk)
    return keywords


def _import_knowledge_text(state, report: dict, filename: str, text: str) -> None:
    title, content = _derive_title(filename, text)
    report["total_rows"] = 1
    if not content:
        report["status"] = "failed"
        report["details"] = {"reason": "文件內容為空，未匯入"}
        return
    existing = [d for d in state.knowledge_docs
                if d["title"] == title and d.get("active", True)]
    version = 1
    replaced = None
    for doc in existing:
        doc["active"] = False
        version = max(version, doc.get("version", 1) + 1)
        replaced = doc["id"]
    new_doc = {
        "id": state.next_doc_id(),
        "title": title,
        "content": content,
        "keywords": _auto_keywords(title, content),
        "version": version,
        "active": True,
        "origin": f"import:{filename}",
    }
    state.knowledge_docs.append(new_doc)
    report["succeeded"] = 1
    report["details"] = {"doc_id": new_doc["id"], "title": title,
                         "version": version, "replaced_doc_id": replaced}


def import_file(state, filename: str, kind: str, data: bytes) -> dict:
    """匯入入口。kind: orders|inventory|tickets|knowledge；格式依副檔名判斷。"""
    started = time.perf_counter()
    fmt = Path(filename).suffix.lower().lstrip(".") or "unknown"
    report = _base_report(state, filename, kind, fmt)

    if kind not in SUPPORTED_KINDS:
        report["status"] = "failed"
        report["details"] = {"reason": f"不支援的 kind：{kind}（需 {list(SUPPORTED_KINDS)}）"}
        return _finish(state, report, started)

    try:
        if kind in STRUCTURED_KINDS:
            if fmt == "csv":
                rows, report["engine"] = parsers.parse_csv(data), "csv"
            elif fmt in ("xlsx", "xlsm"):
                rows, report["engine"] = parsers.parse_xlsx(data)
            else:
                report["status"] = "failed"
                report["details"] = {"reason": f"結構化匯入需 CSV/XLSX，收到 .{fmt}"}
                return _finish(state, report, started)
            _import_structured(state, report, rows)
        else:  # knowledge
            if fmt in ("txt", "md", "markdown"):
                report["engine"] = "text"
                _import_knowledge_text(state, report, filename, parsers.parse_text(data))
            elif fmt == "pdf":
                text, report["engine"] = parsers.parse_pdf(data)
                if not text:
                    report["status"] = "needs_ocr"
                    report["total_rows"] = 1
                    report["details"] = {
                        "reason": "PDF 抽不到文字（疑似掃描檔），需 OCR 後再匯入，未匯入空內容"}
                    return _finish(state, report, started)
                _import_knowledge_text(state, report, filename, text)
            elif fmt in ("csv", "xlsx", "xlsm"):
                rows = (parsers.parse_csv(data) if fmt == "csv"
                        else parsers.parse_xlsx(data)[0])
                report["engine"] = fmt
                report["total_rows"] = len(rows)
                for index, raw in enumerate(rows, start=2):
                    title = str(raw.get("title") or raw.get("標題") or "").strip()
                    content = str(raw.get("content") or raw.get("內容") or "").strip()
                    if not title or not content:
                        report["quarantined"].append(
                            {"row": index, "reasons": ["知識文件需 title 與 content 欄"],
                             "raw": raw})
                        continue
                    sub: dict = {"succeeded": 0}
                    _import_knowledge_text(state, sub, f"{title}.md",
                                           f"# {title}\n{content}")
                    report["succeeded"] += sub["succeeded"]
                report["details"] = {"documents": report["succeeded"]}
            else:
                report["status"] = "failed"
                report["details"] = {"reason": f"知識文件需 TXT/MD/PDF/CSV/XLSX，收到 .{fmt}"}
                return _finish(state, report, started)
    except Exception as exc:  # 解析層例外也要留下 job 紀錄，不讓 API 500 無跡
        report["status"] = "failed"
        report["details"] = {"reason": f"解析失敗：{type(exc).__name__}: {exc}"}
    return _finish(state, report, started)


def list_jobs(state) -> list[dict]:
    return sorted(state.import_jobs.values(),
                  key=lambda job: job["created_at"], reverse=True)


def get_job(state, job_id: str) -> dict | None:
    return state.import_jobs.get(job_id)
