"""集中設定：版本、feature marker、環境變數讀取。

原則：金鑰只從環境變數讀，程式碼不硬編任何金鑰；沒設定就降級 mock 並標示。
"""

from __future__ import annotations

import os

APP_NAME = "enterprise-ai-hub"
APP_VERSION = "0.3.0"
# feature marker：/health 回傳，方便確認部署的是哪一版骨架
FEATURE_MARKER = "v0.3.0:predict(ridge-by-backtest)+rag(llm-degrade)+nl2sql(tokenizer)+agent-approval(verified-apply)+etl(row-isolation)+extract"
MODEL_VERSION = "demand-forecast-v0.2.0"
DATA_SEED = 20261229


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def llm_provider_name() -> str:
    """LLM_PROVIDER: mock（預設）| azure_openai | gemini。"""
    return env("LLM_PROVIDER", "mock").lower() or "mock"
