"""API 層整合測試：覆蓋主服務（app.main:app）與預測核心（app.predictor_main:app）全部端點。

環境未安裝 fastapi 或 httpx2/httpx 時自動 skip，確保系統 Python 仍可跑完其他測試。
"""

import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import __version__, config
from app.state import reset_state


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


HAS_FASTAPI = _has_module("fastapi")
HAS_HTTP_CLIENT = _has_module("httpx2") or _has_module("httpx")
HAS_API_DEPS = HAS_FASTAPI and HAS_HTTP_CLIENT
HAS_NUMPY = _has_module("numpy")

if HAS_API_DEPS:
    from fastapi.testclient import TestClient

    from app.main import app as main_app
    from app.predictor_main import app as predictor_app

INVOICE_SAMPLE = """統一發票
發票號碼：AB-12345678
開立日期：2026-12-21
據點：branch-b
品號：SKU-003
數量：2
單價：NT$ 42,500
小計：NT$ 85,000
稅額：NT$ 4,250
總計：NT$ 89,250
"""

ORDERS_CSV_SAMPLE = (
    "order_id,date,branch,sku,qty,unit_price,amount\n"
    "ORD-7001,2026-12-01,branch-a,SKU-001,5,1000,5000\n"
    "ORD-7002,2026-13-99,branch-a,SKU-001,2,1000,2000\n"
).encode("utf-8")


@unittest.skipUnless(HAS_API_DEPS, "需要 fastapi 與 httpx2/httpx")
class TestMainApi(unittest.TestCase):
    def setUp(self):
        self.state = reset_state()
        self.client = TestClient(main_app)

    def test_root_redirects_to_admin_and_hidden_from_openapi(self):
        resp = self.client.get("/", follow_redirects=False)
        self.assertEqual(resp.status_code, 307)
        self.assertEqual(resp.headers["location"], "/static/admin/")

        evil = self.client.get("/?next=https://evil.example", follow_redirects=False)
        self.assertEqual(evil.status_code, 307)
        self.assertEqual(evil.headers["location"], "/static/admin/")

        schema = self.client.get("/openapi.json")
        self.assertEqual(schema.status_code, 200)
        self.assertNotIn("/", schema.json()["paths"])

    def test_health_version_and_feature_marker(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["service"], "api")
        self.assertEqual(body["version"], "0.3.0")
        self.assertEqual(__version__, "0.3.0")
        self.assertEqual(body["feature_marker"], config.FEATURE_MARKER)
        self.assertEqual(body["data"], "synthetic-only")

    def test_chat_grounded_answer_with_sources(self):
        resp = self.client.post("/chat", json={"message": "設備保固期是多久？"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["action"], "answer")
        self.assertTrue(body["sources"])

    def test_chat_no_knowledge_handoff(self):
        resp = self.client.post("/chat", json={"message": "執行長是誰？"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["action"], "handoff")
        self.assertEqual(body["reason"], "no-knowledge")

    def test_chat_rule_intercept_handoff(self):
        resp = self.client.post("/chat", json={"message": "我要退款"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["action"], "handoff")
        self.assertEqual(body["reason"], "rule:refund")

    def test_nl2sql_validate_accepts_legal_select(self):
        resp = self.client.post(
            "/nl2sql/validate",
            json={"sql": "SELECT sku, SUM(qty) FROM demand_daily GROUP BY sku LIMIT 10"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["valid"])

    def test_nl2sql_validate_rejects_dangerous_sql(self):
        resp = self.client.post("/nl2sql/validate", json={"sql": "DELETE FROM sku"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["valid"])

    def test_nl2sql_generate_returns_valid_sql(self):
        resp = self.client.post("/nl2sql/generate", json={"message": "哪個據點缺貨最多"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["valid"])

    def test_agent_tools_lists_registry(self):
        resp = self.client.get("/agent/tools")
        self.assertEqual(resp.status_code, 200)
        tools = resp.json()["tools"]
        self.assertIn("get_inventory", tools)
        self.assertIn("create_replenishment_ticket", tools)

    def test_agent_run_get_inventory(self):
        resp = self.client.post("/agent/run", json={"message": "查 A 據點 SKU-001 的庫存"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["tool"], "get_inventory")
        self.assertIsNotNone(body["result"]["on_hand"])

    def test_agent_run_creates_pending_ticket(self):
        before = dict(self.state.inventory)
        resp = self.client.post("/agent/run", json={"message": "幫 A 據點 SKU-001 補貨 80 件"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["tool"], "create_replenishment_ticket")
        self.assertEqual(body["result"]["ticket"]["status"], "pending_approval")
        self.assertEqual(self.state.inventory, before)

    def test_agent_run_missing_qty_does_not_create_ticket(self):
        resp = self.client.post("/agent/run", json={"message": "幫 A 據點 SKU-002 補貨"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIsNone(body["result"])
        self.assertIn("數量", body["reply"])
        self.assertEqual(self.state.tickets.tickets, {})

    def test_tickets_list_filters_pending(self):
        created = self.client.post("/agent/run", json={"message": "幫 A 據點 SKU-001 補貨 20 件"})
        tid = created.json()["result"]["ticket"]["id"]
        resp = self.client.get("/tickets", params={"status": "pending_approval"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(any(t["id"] == tid for t in resp.json()["tickets"]))

    def test_approve_ticket_applies_inventory_and_returns_detail(self):
        before = self.state.get_inventory("branch-a", "SKU-001")
        created = self.client.post("/agent/run", json={"message": "幫 A 據點 SKU-001 補貨 25 件"})
        tid = created.json()["result"]["ticket"]["id"]
        resp = self.client.post(f"/tickets/{tid}/approve")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["applied"])
        self.assertIn("apply_detail", body)
        self.assertIn("已套用", body["apply_detail"])
        self.assertEqual(self.state.get_inventory("branch-a", "SKU-001"), before + 25)

    def test_approve_ghost_ticket_returns_applied_false(self):
        ghost = self.state.tickets.create_pending(
            "replenishment", {"branch": "branch-a", "sku": "SKU-999", "qty": 10}
        )
        resp = self.client.post(f"/tickets/{ghost['id']}/approve")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["applied"])
        self.assertIn("未套用", body["apply_detail"])

    def test_double_approve_returns_409(self):
        created = self.client.post("/agent/run", json={"message": "幫 A 據點 SKU-001 補貨 10 件"})
        tid = created.json()["result"]["ticket"]["id"]
        self.assertEqual(self.client.post(f"/tickets/{tid}/approve").status_code, 200)
        again = self.client.post(f"/tickets/{tid}/approve")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(set(again.json()["error"]), {"code", "message", "request_id"})

    def test_approve_nonexistent_ticket_returns_404(self):
        resp = self.client.post("/tickets/APR-9999/approve")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(set(resp.json()["error"]), {"code", "message", "request_id"})

    def test_reject_ticket_marks_rejected_and_not_applied(self):
        before = dict(self.state.inventory)
        created = self.client.post("/agent/run", json={"message": "幫 A 據點 SKU-001 補貨 10 件"})
        tid = created.json()["result"]["ticket"]["id"]
        resp = self.client.post(f"/tickets/{tid}/reject")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["applied"])
        self.assertEqual(body["ticket"]["status"], "rejected")
        self.assertEqual(self.state.inventory, before)

    def test_predict_demand_returns_14_day_forecast(self):
        resp = self.client.post(
            "/predict/demand",
            json={"branch": "branch-a", "sku": "SKU-001", "horizon": 14},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["forecast"]), 14)

    @unittest.skipUnless(HAS_NUMPY, "需要 numpy")
    def test_predict_demand_uses_numpy_ridge_engine(self):
        resp = self.client.post(
            "/predict/demand",
            json={"branch": "branch-a", "sku": "SKU-001", "horizon": 7},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["engine"], "numpy:ridge")

    @unittest.skipUnless(HAS_NUMPY, "需要 numpy")
    def test_predict_stockout_risk_uses_numpy_ridge_engine(self):
        resp = self.client.post(
            "/predict/stockout-risk",
            json={"branch": "branch-a", "sku": "SKU-001"},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["engine"], "numpy:ridge")
        self.assertIn("risk_level", body["stockout_risk"])

    def test_predict_demand_missing_series_returns_404_unified_error(self):
        resp = self.client.post("/predict/demand", json={"sku": "SKU-999"})
        self.assertEqual(resp.status_code, 404)
        err = resp.json()["error"]
        self.assertEqual(set(err), {"code", "message", "request_id"})
        self.assertEqual(err["code"], "http_404")

    def test_predict_demand_invalid_horizon_returns_422_unified_error(self):
        resp = self.client.post("/predict/demand", json={"horizon": 0})
        self.assertEqual(resp.status_code, 422)
        err = resp.json()["error"]
        self.assertEqual(set(err), {"code", "message", "request_id"})
        self.assertEqual(err["code"], "validation_error")

    def test_etl_import_csv_succeeded_and_quarantined(self):
        b64 = base64.b64encode(ORDERS_CSV_SAMPLE).decode("ascii")
        resp = self.client.post(
            "/etl/import",
            json={"filename": "orders.csv", "kind": "orders", "content_base64": b64},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "completed_with_quarantine")
        self.assertEqual(body["succeeded"], 1)
        self.assertEqual(body["quarantined_count"], 1)

    def test_etl_import_invalid_base64_returns_400(self):
        resp = self.client.post(
            "/etl/import",
            json={"filename": "a.csv", "kind": "orders", "content_base64": "@@@"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(set(resp.json()["error"]), {"code", "message", "request_id"})

    def test_etl_jobs_list_and_missing_job_returns_404(self):
        b64 = base64.b64encode(ORDERS_CSV_SAMPLE).decode("ascii")
        imp = self.client.post(
            "/etl/import",
            json={"filename": "orders.csv", "kind": "orders", "content_base64": b64},
        )
        job_id = imp.json()["job_id"]
        jobs = self.client.get("/etl/jobs")
        self.assertEqual(jobs.status_code, 200)
        self.assertTrue(any(j["job_id"] == job_id for j in jobs.json()["jobs"]))

        missing = self.client.get("/etl/jobs/JOB-9999")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(set(missing.json()["error"]), {"code", "message", "request_id"})

    def test_extract_document_invoice_fields(self):
        resp = self.client.post(
            "/extract/document",
            json={"doc_type": "invoice", "text": INVOICE_SAMPLE},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["needs_review"])
        self.assertEqual(body["fields"]["invoice_no"], "AB-12345678")
        self.assertEqual(body["fields"]["total_amount"], 89250.0)

    def test_extract_document_400_digit_amount_returns_200_and_queues(self):
        huge_inv = INVOICE_SAMPLE.replace("89,250", "9" * 400)
        resp = self.client.post(
            "/extract/document",
            json={"doc_type": "invoice", "text": huge_inv},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["needs_review"])
        self.assertIn("total_amount", body["field_errors"])

        q = self.client.get("/extract/queue")
        self.assertEqual(q.status_code, 200)
        self.assertEqual(len(q.json()["queue"]), 1)

    def test_extract_document_invalid_doc_type_returns_400(self):
        resp = self.client.post(
            "/extract/document",
            json={"doc_type": "contract", "text": "x"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(set(resp.json()["error"]), {"code", "message", "request_id"})

    def test_x_request_id_echoed_and_generated(self):
        r1 = self.client.get("/health", headers={"X-Request-Id": "req-custom-123"})
        self.assertEqual(r1.headers.get("X-Request-Id"), "req-custom-123")

        r2 = self.client.get("/health")
        rid = r2.headers.get("X-Request-Id", "")
        self.assertTrue(len(rid) >= 8, rid)


@unittest.skipUnless(HAS_API_DEPS, "需要 fastapi 與 httpx2/httpx")
class TestPredictorApi(unittest.TestCase):
    def setUp(self):
        reset_state()
        self.client = TestClient(predictor_app)

    def test_predictor_health(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["service"], "predictor")
        self.assertEqual(body["version"], "0.3.0")

    def test_predictor_demand_and_stockout_risk(self):
        d = self.client.post(
            "/predict/demand",
            json={"branch": "branch-a", "sku": "SKU-001", "horizon": 7},
        )
        self.assertEqual(d.status_code, 200)
        self.assertEqual(len(d.json()["forecast"]), 7)

        r = self.client.post(
            "/predict/stockout-risk",
            json={"branch": "branch-a", "sku": "SKU-001"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("stockout_risk", r.json())
        if HAS_NUMPY:
            self.assertEqual(d.json()["engine"], "numpy:ridge")
            self.assertEqual(r.json()["engine"], "numpy:ridge")


if __name__ == "__main__":
    unittest.main()
