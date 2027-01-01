"""Agent 待核准把關與資料產生器可重現性測試。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.etl import service as etl_service
from app.genai import agent as agent_module
from app.state import reset_state
from app.synthetic import generate


class TestAgentApprovalGate(unittest.TestCase):
    def setUp(self):
        self.state = reset_state()

    def test_replenishment_only_creates_pending_and_does_not_change_inventory(self):
        before = dict(self.state.inventory)
        result = agent_module.run_agent("幫 A 據點 SKU-001 補貨 80 件", self.state)
        self.assertEqual(result["tool"], "create_replenishment_ticket")
        ticket = result["result"]["ticket"]
        self.assertEqual(ticket["status"], "pending_approval")
        self.assertEqual(self.state.inventory, before)  # 未核准寫入 = 0

    def test_approval_applies_inventory_change(self):
        result = agent_module.run_agent("幫 A 據點 SKU-001 補貨 80 件", self.state)
        ticket_id = result["result"]["ticket"]["id"]
        before = self.state.get_inventory("branch-a", "SKU-001")
        approved = self.state.tickets.approve(ticket_id, actor="manager")
        self.state.apply_approved_ticket(approved)
        self.assertEqual(self.state.get_inventory("branch-a", "SKU-001"), before + 80)

    def test_double_approve_rejected(self):
        result = agent_module.run_agent("幫 A 據點 SKU-001 補貨 10 件", self.state)
        ticket_id = result["result"]["ticket"]["id"]
        self.state.tickets.approve(ticket_id)
        with self.assertRaises(ValueError):
            self.state.tickets.approve(ticket_id)

    def test_read_tools_execute_directly(self):
        result = agent_module.run_agent("查 A 據點 SKU-001 的庫存", self.state)
        self.assertEqual(result["tool"], "get_inventory")
        self.assertIsNotNone(result["result"]["on_hand"])

    def test_audit_log_records_create_and_approve(self):
        result = agent_module.run_agent("幫 B 據點 SKU-002 補貨 30 件", self.state)
        ticket_id = result["result"]["ticket"]["id"]
        self.state.tickets.approve(ticket_id)
        actions = [e["action"] for e in self.state.tickets.audit_log]
        self.assertIn("create_pending", actions)
        self.assertIn("approve", actions)

    def test_quantity_parsing_explicit_units_label_and_rejection(self):
        # 明確單位（含千分位、pcs 不分大小寫、數量標籤）
        self.assertEqual(agent_module.parse_intent("幫 SKU-001 補貨 1,000 件")["qty"], 1000)
        self.assertEqual(agent_module.parse_intent("幫 SKU-001 補貨 25 PCS")["qty"], 25)
        self.assertEqual(agent_module.parse_intent("幫 SKU-001 補貨 數量：12")["qty"], 12)
        self.assertEqual(agent_module.parse_intent("幫 SKU-001 建補貨單 50 台")["qty"], 50)
        # 缺少明確數量（含「3 天內到」、全形數字）
        for msg in ("幫 A 據點 SKU-002 補貨", "幫 A 據點 SKU-002 補貨，3 天內到",
                    "幫 A 據點 SKU-002 補貨 １０ 件"):
            with self.subTest(msg=msg):
                res = agent_module.run_agent(msg, self.state)
                self.assertEqual(res["tool"], "create_replenishment_ticket")
                self.assertIsNone(res["intent"]["qty"])
                self.assertIsNone(res["result"])
                self.assertIn("數量", res["reply"])
        # 非法數量（0、負數、小數、超上限）
        for msg in ("幫 A 據點 SKU-002 補貨 0 件", "幫 A 據點 SKU-002 補貨 -5 件",
                    "幫 A 據點 SKU-002 補貨 2.5 件", "幫 A 據點 SKU-002 補貨 100001 件"):
            with self.subTest(msg=msg):
                res = agent_module.run_agent(msg, self.state)
                self.assertIsNone(res["result"])
                self.assertIn("數量", res["reply"])
        self.assertEqual(self.state.tickets.tickets, {})

    def test_overlong_and_malformed_comma_quantities_ask_for_qty(self):
        huge = "9" * 5000
        for msg in (
            f"幫 A 據點 SKU-001 補貨 {huge} 件",
            f"幫 A 據點 SKU-001 補貨 數量：{huge}",
            "幫 A 據點 SKU-001 補貨 1,0000 件",
            "幫 A 據點 SKU-001 補貨 數量：1,0000",
        ):
            with self.subTest(msg=msg[:40]):
                res = agent_module.run_agent(msg, self.state)
                self.assertEqual(res["tool"], "create_replenishment_ticket")
                self.assertIsNone(res["intent"]["qty"])
                self.assertIsNone(res["result"])
                self.assertIn("數量", res["reply"])
        self.assertEqual(self.state.tickets.tickets, {})

    def test_sku_normalization_and_over_six_digits_rejected(self):
        self.assertEqual(agent_module.parse_intent("查 A 據點 SKU-0001 的庫存")["sku"], "SKU-001")
        self.assertEqual(agent_module.parse_intent("查 A 據點 sku1234 的庫存")["sku"], "SKU-1234")
        res = agent_module.run_agent("查 A 據點 SKU-0001 的庫存", self.state)
        self.assertEqual(res["tool"], "get_inventory")
        self.assertIn("SKU-001", res["reply"])
        # 超過 6 位數不視為 SKU
        over = agent_module.run_agent("幫 A 據點 SKU-1234567 補貨 10 件", self.state)
        self.assertIsNone(over["intent"]["sku"])
        self.assertIsNone(over["result"])
        self.assertIn("SKU", over["reply"])

    def test_nonexistent_sku_blocked_for_replenishment_and_forecast(self):
        rep = agent_module.run_agent("幫 A 據點 SKU-999 補貨 10 件", self.state)
        self.assertEqual(rep["tool"], "create_replenishment_ticket")
        self.assertIsNone(rep["result"])
        self.assertEqual(rep["reply"], "查無 branch-a SKU-999，未建立工單")
        self.assertEqual(self.state.tickets.tickets, {})

        fc = agent_module.run_agent("B 據點 SKU-999 未來缺貨風險如何？", self.state)
        self.assertEqual(fc["tool"], "get_forecast")
        self.assertIsNone(fc["result"])
        self.assertEqual(fc["reply"], "查無 branch-b SKU-999 的資料，無法預測")

    def test_apply_approved_ticket_returns_status_and_audits(self):
        # 正常套用
        res = agent_module.run_agent("幫 A 據點 SKU-001 補貨 15 件", self.state)
        tid = res["result"]["ticket"]["id"]
        before = self.state.get_inventory("branch-a", "SKU-001")
        approved = self.state.tickets.approve(tid, actor="manager")
        applied, detail = self.state.apply_approved_ticket(approved)
        self.state.tickets.record_apply(tid, applied, detail, actor="manager")
        self.assertTrue(applied)
        self.assertIn(f"{before:g}", detail)
        self.assertIn(f"{before + 15:g}", detail)
        self.assertEqual(self.state.tickets.audit_log[-1]["action"], "apply")

        # 查無庫存鍵 → applied=False 並記錄 apply_failed
        ghost = self.state.tickets.create_pending(
            "replenishment", {"branch": "branch-a", "sku": "SKU-999", "qty": 10})
        ghost_ok = self.state.tickets.approve(ghost["id"], actor="manager")
        applied2, detail2 = self.state.apply_approved_ticket(ghost_ok)
        self.state.tickets.record_apply(ghost["id"], applied2, detail2, actor="manager")
        self.assertFalse(applied2)
        self.assertEqual(detail2, "未套用：查無 branch-a SKU-999 的庫存資料")
        self.assertEqual(self.state.tickets.audit_log[-1]["action"], "apply_failed")

        # 不支援的工單類型
        other = self.state.tickets.create_pending("other_kind", {})
        other_ok = self.state.tickets.approve(other["id"], actor="manager")
        applied3, detail3 = self.state.apply_approved_ticket(other_ok)
        self.assertFalse(applied3)
        self.assertEqual(detail3, "未套用：不支援的工單類型 other_kind")

    def test_agent_rag_fallback_uses_active_replaced_knowledge(self):
        etl_service.import_file(
            self.state, "保固政策.md", "knowledge",
            "# 保固政策\n全系列設備保固期為購買日起 3 年（新版）。".encode("utf-8"),
        )
        etl_service.import_file(
            self.state, "保固政策.md", "knowledge",
            "# 保固政策\n全系列設備保固期為購買日起 5 年（最新版）。".encode("utf-8"),
        )
        res = agent_module.run_agent("保固期是多久？", self.state)
        self.assertIsNone(res["tool"])
        self.assertIn("5 年", res["reply"])
        self.assertNotIn("3 年", res["reply"])
        self.assertEqual(res["result"]["sources"][0]["id"], "KB-IMP-002")


class TestDataGenerator(unittest.TestCase):
    def test_same_seed_same_result(self):
        a = generate(seed=123, days=90, sku_count=5)
        b = generate(seed=123, days=90, sku_count=5)
        self.assertEqual(a.demand, b.demand)
        self.assertEqual(a.inventory, b.inventory)

    def test_different_seed_differs(self):
        a = generate(seed=123, days=90, sku_count=5)
        b = generate(seed=456, days=90, sku_count=5)
        self.assertNotEqual(a.demand, b.demand)

    def test_shape_and_promo_flag(self):
        data = generate(seed=1, days=60, sku_count=4)
        self.assertEqual(len(data.demand), 60 * 4 * 3)  # 3 據點
        promo_rows = [r for r in data.demand if r["is_promo"]]
        self.assertTrue(promo_rows)
        self.assertTrue(all(r["date"][8:] in ("01", "15") for r in promo_rows))


if __name__ == "__main__":
    unittest.main()
