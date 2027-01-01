"""預測核心 entrypoint：獨立容器、同一 codebase，只掛預測路由。

啟動：uvicorn app.predictor_main:app --host 0.0.0.0 --port 8001
拆分理由見 docs/ADR-001：預測核心可獨立擴縮、換模型不動主服務。
"""

from __future__ import annotations

from fastapi import FastAPI

from app import config
from app.api import health_payload, install_common, predict_router

app = FastAPI(title="企業營運智慧中台 — 預測核心", version=config.APP_VERSION)
install_common(app)
app.include_router(predict_router)


@app.get("/health")
def health() -> dict:
    return health_payload("predictor")
