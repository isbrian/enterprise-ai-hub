"""LLM provider 抽象：mock（預設）/ azure_openai / gemini，env 切換。

- LLM_PROVIDER=mock：不呼叫外部服務，RAG 以檢索片段組裝回答（標示 mock）。
- LLM_PROVIDER=azure_openai：需 AZURE_OPENAI_ENDPOINT / AZURE_OPENAI_API_KEY /
  AZURE_OPENAI_DEPLOYMENT；缺任一自動降級 mock 並在 status 標示原因。
- LLM_PROVIDER=gemini：需 GEMINI_API_KEY；缺 key 同樣降級 mock。
金鑰只讀環境變數，程式碼不硬編。外部呼叫用 stdlib urllib，不加依賴。
"""

from __future__ import annotations

import json
import urllib.request

from app import config

STRICT_SYSTEM_PROMPT = (
    "你是企業客服助理。只能根據提供的知識片段回答，片段沒明寫的事實一律回答"
    "「知識庫查無此資訊，已轉人工處理」，不可推論、不可編造數字或期限。"
    "回答須附上來源文件標題。"
)


class MockProvider:
    name = "mock"
    degraded = False
    degrade_reason = ""

    def complete(self, system: str, user: str) -> str:
        # mock 不生成新內容：由 RAG 層直接以檢索片段組裝，確保不亂答。
        return ""


class AzureOpenAIProvider:
    name = "azure_openai"
    degraded = False
    degrade_reason = ""

    def __init__(self, endpoint: str, api_key: str, deployment: str) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.deployment = deployment

    def complete(self, system: str, user: str) -> str:
        url = (
            f"{self.endpoint}/openai/deployments/{self.deployment}"
            "/chat/completions?api-version=2024-10-21"
        )
        payload = json.dumps({
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
        }).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload,
            headers={"Content-Type": "application/json", "api-key": self.api_key},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (endpoint 由 env 設定)
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]


class GeminiProvider:
    name = "gemini"
    degraded = False
    degrade_reason = ""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key
        self.model = model

    def complete(self, system: str, user: str) -> str:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        payload = json.dumps({
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0},
        }).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload,
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]


def get_provider():
    """依 env 回傳 provider；設定不完整時降級 mock 並標示原因。"""
    wanted = config.llm_provider_name()
    if wanted == "azure_openai":
        endpoint = config.env("AZURE_OPENAI_ENDPOINT")
        key = config.env("AZURE_OPENAI_API_KEY")
        deployment = config.env("AZURE_OPENAI_DEPLOYMENT")
        if endpoint and key and deployment:
            return AzureOpenAIProvider(endpoint, key, deployment)
        mock = MockProvider()
        mock.degraded = True
        mock.degrade_reason = "LLM_PROVIDER=azure_openai 但 AZURE_OPENAI_* 環境變數未齊全，降級 mock"
        return mock
    if wanted == "gemini":
        key = config.env("GEMINI_API_KEY")
        if key:
            return GeminiProvider(key, config.env("GEMINI_MODEL", "gemini-2.5-flash"))
        mock = MockProvider()
        mock.degraded = True
        mock.degrade_reason = "LLM_PROVIDER=gemini 但 GEMINI_API_KEY 未設定，降級 mock"
        return mock
    return MockProvider()
