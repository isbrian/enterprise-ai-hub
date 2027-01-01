"""嚴格 RAG（骨架版）：關鍵字檢索 → 附來源回答 / 查無拒答 / 規則攔截轉人工。

骨架用關鍵字（中文 bigram＋文件 keywords）檢索，介面預留換向量檢索
（PostgreSQL pgvector）。規則攔截優先於檢索：退款/換貨/折扣/投訴/找真人
一律轉人工，不讓模型即興處理敏感承諾。
"""

from __future__ import annotations

import re

from app.genai.knowledge import KNOWLEDGE_DOCS
from app.genai.providers import STRICT_SYSTEM_PROMPT, get_provider

HANDOFF_RULES: list[tuple[str, list[str]]] = [
    ("refund", ["退款", "退錢", "退費"]),
    ("exchange", ["換貨", "退貨", "換新"]),
    ("discount", ["折扣", "優惠價", "打折", "殺價", "便宜一點"]),
    ("complaint", ["投訴", "客訴", "申訴", "檢舉"]),
    ("human", ["找真人", "真人客服", "轉人工", "找主管", "找經理"]),
]

SCORE_THRESHOLD = 2.0


def _bigrams(text: str) -> set[str]:
    cleaned = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]", "", text)
    return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)}


def retrieve(question: str, docs: list[dict] | None = None, top_k: int = 3) -> list[tuple[dict, float]]:
    docs = docs if docs is not None else KNOWLEDGE_DOCS
    q_grams = _bigrams(question)
    scored = []
    for doc in docs:
        score = 0.0
        for kw in doc.get("keywords", []):
            if kw.lower() in question.lower():
                score += 2.0
        doc_grams = _bigrams(doc["title"] + doc["content"])
        score += len(q_grams & doc_grams) * 0.35
        scored.append((doc, score))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [(doc, round(score, 3)) for doc, score in scored[:top_k] if score >= SCORE_THRESHOLD]


def check_handoff_rule(question: str) -> str | None:
    for reason, keywords in HANDOFF_RULES:
        if any(kw in question for kw in keywords):
            return reason
    return None


def answer(question: str, provider=None, docs: list[dict] | None = None) -> dict:
    """回傳 {action: answer|handoff, answer, sources, reason, provider, degraded}。"""
    provider = provider or get_provider()
    base = {
        "provider": provider.name,
        "degraded": bool(getattr(provider, "degraded", False)),
        "degrade_reason": getattr(provider, "degrade_reason", ""),
    }

    rule = check_handoff_rule(question)
    if rule:
        return {
            **base, "action": "handoff", "reason": f"rule:{rule}", "sources": [],
            "answer": "這類需求需要由專人處理，已為您轉接人工客服並建立工單。",
        }

    hits = retrieve(question, docs=docs)
    if not hits:
        return {
            **base, "action": "handoff", "reason": "no-knowledge", "sources": [],
            "answer": "知識庫查無此資訊，已轉人工處理。",
        }

    sources = [
        {"id": doc["id"], "title": doc["title"], "score": score}
        for doc, score in hits
    ]
    top = hits[0][0]
    fallback_text = f"{top['content']}（來源：{top['title']}）"
    if provider.name == "mock":
        # mock：直接以最高分片段組裝，保證內容完全來自知識庫
        text = fallback_text
    else:
        context = "\n\n".join(
            f"[{doc['title']}]\n{doc['content']}" for doc, _ in hits
        )
        try:
            reply = provider.complete(
                STRICT_SYSTEM_PROMPT, f"知識片段：\n{context}\n\n問題：{question}"
            )
            if not isinstance(reply, str) or not reply.strip():
                base["degraded"] = True
                base["degrade_reason"] = "LLM 呼叫失敗降級：空回應"
                text = fallback_text
            else:
                text = reply
        except Exception as exc:
            base["degraded"] = True
            base["degrade_reason"] = f"LLM 呼叫失敗降級：{type(exc).__name__}"
            text = fallback_text
    return {**base, "action": "answer", "reason": "grounded", "sources": sources, "answer": text}
