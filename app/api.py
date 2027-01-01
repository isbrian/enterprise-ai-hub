"""FastAPI 路由：主服務與預測核心共用 predict router。

統一錯誤格式：{"error": {"code", "message", "request_id"}}
每個回應帶 X-Request-Id header。
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import config
from app.genai import agent as agent_module
from app.genai import nl2sql, rag
from app.genai.providers import get_provider
from app.predict.anomaly import residual_anomalies
from app.predict.model import DemandModel
from app.predict.risk import stockout_risk
from app.state import get_state
from app.synthetic import demand_series


class PredictRequest(BaseModel):
    branch: str = "branch-a"
    sku: str = "SKU-001"
    horizon: int = Field(default=14, ge=1, le=60)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)


class SqlValidateRequest(BaseModel):
    sql: str = Field(min_length=1)


class AgentRequest(BaseModel):
    message: str = Field(min_length=1)


def health_payload(service: str) -> dict:
    provider = get_provider()
    return {
        "status": "ok",
        "service": service,
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "feature_marker": config.FEATURE_MARKER,
        "model_version": config.MODEL_VERSION,
        "llm_provider": provider.name,
        "llm_degraded": bool(getattr(provider, "degraded", False)),
        "llm_degrade_reason": getattr(provider, "degrade_reason", ""),
        "data": "synthetic-only",
    }


def _forecast_for(branch: str, sku: str, horizon: int) -> dict:
    state = get_state()
    dates, qty, promo = demand_series(state.data, branch, sku)
    if not qty:
        raise StarletteHTTPException(status_code=404, detail=f"查無序列：{branch} {sku}")
    model = DemandModel().fit(dates, qty, promo)
    forecast = model.forecast(dates, qty, promo, horizon=horizon)
    return {
        "branch": branch, "sku": sku, "horizon": horizon,
        "engine": model.engine, "model_version": model.version,
        "forecast": forecast,
        "history_tail": qty[-14:],
    }


predict_router = APIRouter(tags=["predict"])


@predict_router.post("/predict/demand")
def predict_demand(req: PredictRequest) -> dict:
    return _forecast_for(req.branch, req.sku, req.horizon)


@predict_router.post("/predict/stockout-risk")
def predict_stockout_risk(req: PredictRequest) -> dict:
    state = get_state()
    result = _forecast_for(req.branch, req.sku, horizon=7)
    dates, qty, promo = demand_series(state.data, req.branch, req.sku)
    on_hand = state.get_inventory(req.branch, req.sku)
    if on_hand is None:
        raise StarletteHTTPException(status_code=404, detail=f"查無庫存：{req.branch} {req.sku}")
    risk = stockout_risk(on_hand, [f["qty"] for f in result["forecast"]], qty)
    anomalies = residual_anomalies(qty, dates, promo)
    return {
        "branch": req.branch, "sku": req.sku, "on_hand": on_hand,
        "snapshot_date": state.snapshot_date,
        "engine": result["engine"], "model_version": result["model_version"],
        "stockout_risk": risk,
        "recent_anomalies": anomalies[-5:],
    }


def install_common(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {
                "code": f"http_{exc.status_code}", "message": str(exc.detail),
                "request_id": getattr(request.state, "request_id", ""),
            }},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"error": {
                "code": "validation_error", "message": str(exc.errors()),
                "request_id": getattr(request.state, "request_id", ""),
            }},
        )
