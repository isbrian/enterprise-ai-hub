"""主服務 entrypoint：GenAI（chat/nl2sql/agent/tickets）＋預測路由＋ETL/抽取＋靜態頁。

啟動：uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import base64
import binascii
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import config
from app.api import (
    AgentRequest,
    ChatRequest,
    SqlValidateRequest,
    health_payload,
    install_common,
    predict_router,
)
from app.etl import parsers as etl_parsers
from app.etl import service as etl_service
from app.extract import extractor
from app.genai import agent as agent_module
from app.genai import nl2sql, rag
from app.state import get_state

app = FastAPI(title="企業營運智慧中台", version=config.APP_VERSION)
install_common(app)
app.include_router(predict_router)


@app.get("/", include_in_schema=False)
def root_redirect() -> RedirectResponse:
    return RedirectResponse(url="/static/admin/", status_code=307)


@app.get("/health")
def health() -> dict:
    return health_payload("api")


@app.post("/chat")
def chat(req: ChatRequest) -> dict:
    return rag.answer(req.message, docs=get_state().active_knowledge_docs())


@app.post("/nl2sql/validate")
def nl2sql_validate(req: SqlValidateRequest) -> dict:
    return nl2sql.validate_sql(req.sql)


@app.post("/nl2sql/generate")
def nl2sql_generate(req: ChatRequest) -> dict:
    return nl2sql.generate_sql(req.message)


@app.post("/agent/run")
def agent_run(req: AgentRequest) -> dict:
    return agent_module.run_agent(req.message, get_state())


@app.get("/agent/tools")
def agent_tools() -> dict:
    return {"tools": agent_module.TOOL_REGISTRY}


@app.get("/tickets")
def list_tickets(status: str | None = None) -> dict:
    state = get_state()
    return {"tickets": state.tickets.list_tickets(status),
            "audit_log": state.tickets.audit_log[-20:]}


@app.post("/tickets/{ticket_id}/approve")
def approve_ticket(ticket_id: str) -> dict:
    state = get_state()
    try:
        ticket = state.tickets.approve(ticket_id, actor="manager")
    except KeyError as exc:
        raise StarletteHTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise StarletteHTTPException(status_code=409, detail=str(exc)) from exc
    applied, apply_detail = state.apply_approved_ticket(ticket)
    state.tickets.record_apply(ticket_id, applied, apply_detail, actor="manager")
    return {"ticket": ticket, "applied": applied, "apply_detail": apply_detail}


@app.post("/tickets/{ticket_id}/reject")
def reject_ticket(ticket_id: str) -> dict:
    state = get_state()
    try:
        ticket = state.tickets.reject(ticket_id, actor="manager")
    except KeyError as exc:
        raise StarletteHTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise StarletteHTTPException(status_code=409, detail=str(exc)) from exc
    return {"ticket": ticket, "applied": False}



class EtlImportRequest(BaseModel):
    filename: str = Field(min_length=1)
    kind: str = Field(min_length=1)  # orders|inventory|tickets|knowledge
    content_base64: str = Field(min_length=1)


class ExtractRequest(BaseModel):
    doc_type: str = Field(min_length=1)  # repair_report|invoice
    text: str | None = None
    filename: str | None = None
    content_base64: str | None = None


def _decode_base64(content: str) -> bytes:
    try:
        return base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise StarletteHTTPException(
            status_code=400, detail="content_base64 不是合法 base64") from exc


@app.post("/etl/import")
def etl_import(req: EtlImportRequest) -> dict:
    """ETL 匯入（JSON+base64，避免 multipart 相依）：回 ImportReport。"""
    data = _decode_base64(req.content_base64)
    return etl_service.import_file(get_state(), req.filename, req.kind, data)


@app.get("/etl/jobs")
def etl_jobs() -> dict:
    return {"jobs": etl_service.list_jobs(get_state())}


@app.get("/etl/jobs/{job_id}")
def etl_job(job_id: str) -> dict:
    job = etl_service.get_job(get_state(), job_id)
    if job is None:
        raise StarletteHTTPException(status_code=404, detail=f"查無匯入工作：{job_id}")
    return job


@app.post("/extract/document")
def extract_document(req: ExtractRequest) -> dict:
    """文件抽取：text 直傳，或 content_base64+filename（txt/md/pdf）。"""
    text = req.text
    if not text:
        if not req.content_base64 or not req.filename:
            raise StarletteHTTPException(
                status_code=400,
                detail="需提供 text，或 content_base64＋filename")
        data = _decode_base64(req.content_base64)
        suffix = Path(req.filename).suffix.lower()
        if suffix == ".pdf":
            text, _engine = etl_parsers.parse_pdf(data)
            if not text:
                raise StarletteHTTPException(
                    status_code=422,
                    detail="PDF 抽不到文字（疑似掃描檔），需 OCR 後再抽取")
        else:
            text = etl_parsers.parse_text(data)
    try:
        return extractor.extract_document(text, req.doc_type, state=get_state())
    except ValueError as exc:
        raise StarletteHTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/extract/queue")
def extract_queue() -> dict:
    return {"queue": extractor.list_queue(get_state())}


_static_dir = Path(__file__).resolve().parent.parent / "static"
if _static_dir.is_dir():
    # html=True：/static/admin/ 目錄自動回 Vue 後台 index.html
    app.mount("/static", StaticFiles(directory=str(_static_dir), html=True), name="static")
