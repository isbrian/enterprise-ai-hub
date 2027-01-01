"""GenAI 測試：RAG 引用/拒答/規則攔截、SQL 驗證器、provider 降級。"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.genai import nl2sql, rag
from app.genai.providers import get_provider


class TestRag(unittest.TestCase):
    def test_answer_with_source(self):
        result = rag.answer("設備保固期是多久？")
        self.assertEqual(result["action"], "answer")
        self.assertTrue(any(s["id"] == "KB-001" for s in result["sources"]))
        self.assertIn("來源", result["answer"])

    def test_no_knowledge_refuses_and_hands_off(self):
        result = rag.answer("公司股票代號是多少？")
        self.assertEqual(result["action"], "handoff")
        self.assertEqual(result["reason"], "no-knowledge")
        self.assertEqual(result["sources"], [])

    def test_rule_intercepts_refund(self):
        result = rag.answer("我要退款")
        self.assertEqual(result["action"], "handoff")
        self.assertEqual(result["reason"], "rule:refund")

    def test_rule_beats_retrieval(self):
        # 即使問題含知識關鍵字，敏感承諾類一律先轉人工
        result = rag.answer("保固期內可以退款嗎？")
        self.assertEqual(result["action"], "handoff")
        self.assertEqual(result["reason"], "rule:refund")

    def test_llm_exception_degrades_to_grounded_fallback(self):
        class FailingProvider:
            name = "azure_openai"
            degraded = False
            degrade_reason = ""

            def complete(self, system, user):
                raise TimeoutError("simulated timeout")

        result = rag.answer("設備保固期是多久？", provider=FailingProvider())
        self.assertEqual(result["action"], "answer")
        self.assertTrue(result["degraded"])
        self.assertEqual(result["degrade_reason"], "LLM 呼叫失敗降級：TimeoutError")
        self.assertTrue(any(s["id"] == "KB-001" for s in result["sources"]))
        self.assertIn("來源", result["answer"])
        # 規則攔截與查無知識不受影響，不呼叫 LLM
        self.assertEqual(rag.answer("我要退款", provider=FailingProvider())["action"], "handoff")
        self.assertEqual(
            rag.answer("公司股票代號是多少？", provider=FailingProvider())["reason"],
            "no-knowledge",
        )

    def test_llm_empty_reply_degrades_to_grounded_fallback(self):
        class EmptyProvider:
            name = "gemini"
            degraded = False
            degrade_reason = ""

            def __init__(self, reply):
                self._reply = reply

            def complete(self, system, user):
                return self._reply

        for empty in ("", "   \n\t "):
            with self.subTest(empty=empty):
                result = rag.answer("設備保固期是多久？", provider=EmptyProvider(empty))
                self.assertEqual(result["action"], "answer")
                self.assertTrue(result["degraded"])
                self.assertEqual(result["degrade_reason"], "LLM 呼叫失敗降級：空回應")
                self.assertTrue(result["sources"])
                self.assertIn("來源", result["answer"])


class TestSqlValidator(unittest.TestCase):
    def test_valid_select(self):
        result = nl2sql.validate_sql(
            "SELECT branch, COUNT(*) FROM inventory_daily WHERE stockout = 1 "
            "GROUP BY branch LIMIT 10"
        )
        self.assertTrue(result["valid"], result["reasons"])

    def test_rejects_delete(self):
        self.assertFalse(nl2sql.validate_sql("DELETE FROM demand_daily")["valid"])

    def test_rejects_multi_statement(self):
        self.assertFalse(
            nl2sql.validate_sql("SELECT * FROM demand_daily; DROP TABLE demand_daily")["valid"]
        )

    def test_rejects_non_whitelist_table(self):
        result = nl2sql.validate_sql("SELECT * FROM users")
        self.assertFalse(result["valid"])
        self.assertTrue(any("白名單" in r for r in result["reasons"]))

    def test_rejects_union_and_injection(self):
        self.assertFalse(nl2sql.validate_sql(
            "SELECT sku FROM demand_daily UNION SELECT password FROM users")["valid"])
        self.assertFalse(nl2sql.validate_sql(
            "SELECT * FROM inventory_daily WHERE branch = 'x' OR 1=1")["valid"])

    def test_generate_sql_passes_validator(self):
        result = nl2sql.generate_sql("上個月哪個據點缺貨最嚴重？")
        self.assertTrue(result["valid"], result)


class TestProviderDegrade(unittest.TestCase):
    def test_default_is_mock(self):
        with patch.dict(os.environ, {}, clear=True):
            provider = get_provider()
        self.assertEqual(provider.name, "mock")
        self.assertFalse(provider.degraded)

    def test_azure_without_key_degrades_to_mock_with_reason(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "azure_openai"}, clear=True):
            provider = get_provider()
        self.assertEqual(provider.name, "mock")
        self.assertTrue(provider.degraded)
        self.assertIn("azure_openai", provider.degrade_reason)

    def test_gemini_without_key_degrades(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "gemini"}, clear=True):
            provider = get_provider()
        self.assertEqual(provider.name, "mock")
        self.assertTrue(provider.degraded)


if __name__ == "__main__":
    unittest.main()
