"""Demo 狀態：啟動時產生小型合成資料快照，供 API/Agent 查詢。

骨架版用 in-memory；正式版改讀 PostgreSQL（docker-compose 已備 db 服務）。
庫存快照只在工單核准後才被調整，示範「未核准寫入 = 0」。
"""

from __future__ import annotations

from app.config import DATA_SEED
from app.genai.knowledge import KNOWLEDGE_DOCS
from app.genai.tickets import TicketStore
from app.synthetic import SyntheticData, generate

DEMO_DAYS = 400
DEMO_SKUS = 24


class DemoState:
    def __init__(self) -> None:
        self.data: SyntheticData = generate(seed=DATA_SEED, days=DEMO_DAYS, sku_count=DEMO_SKUS)
        self.tickets = TicketStore()
        # 最新一日庫存快照：{(branch, sku): on_hand}
        self.inventory: dict[tuple[str, str], float] = {}
        latest = max(r["date"] for r in self.data.inventory)
        for row in self.data.inventory:
            if row["date"] == latest:
                self.inventory[(row["branch"], row["sku"])] = float(row["on_hand"])
        self.snapshot_date = latest
        # --- ETL / 抽取狀態（骨架 in-memory；正式版落 PostgreSQL）---
        # 結構化匯入結果：{kind: {pk_tuple: row}}
        self.imported: dict[str, dict[tuple, dict]] = {
            "orders": {}, "inventory": {}, "tickets": {}}
        self.import_jobs: dict[str, dict] = {}
        self._job_seq = 0
        # 知識庫：seed 文件複本＋匯入文件；同標題重匯入取代舊版（active=False）
        self.knowledge_docs: list[dict] = [
            {**doc, "version": 1, "active": True, "origin": "seed"}
            for doc in KNOWLEDGE_DOCS]
        self._doc_seq = 0
        # 文件抽取人工確認佇列
        self.extract_queue: list[dict] = []
        self._extract_seq = 0

    def next_job_id(self) -> str:
        self._job_seq += 1
        return f"JOB-{self._job_seq:04d}"

    def next_doc_id(self) -> str:
        self._doc_seq += 1
        return f"KB-IMP-{self._doc_seq:03d}"

    def next_extract_id(self) -> str:
        self._extract_seq += 1
        return f"EXT-{self._extract_seq:04d}"

    def active_knowledge_docs(self) -> list[dict]:
        return [doc for doc in self.knowledge_docs if doc.get("active", True)]

    def get_inventory(self, branch: str, sku: str) -> float | None:
        return self.inventory.get((branch, sku))

    def apply_approved_ticket(self, ticket: dict) -> tuple[bool, str]:
        """核准後才生效：補貨工單增加庫存快照，回傳 (applied, detail)。"""
        kind = ticket.get("kind", "")
        if kind != "replenishment":
            return False, f"未套用：不支援的工單類型 {kind}"
        payload = ticket.get("payload", {})
        branch, sku = payload.get("branch"), payload.get("sku")
        key = (branch, sku)
        if key not in self.inventory:
            return False, f"未套用：查無 {branch} {sku} 的庫存資料"
        before = self.inventory[key]
        qty = float(payload.get("qty", 0))
        after = before + qty
        self.inventory[key] = after
        return True, f"已套用：{branch} {sku} 庫存 {before:g} → {after:g}"


_state: DemoState | None = None


def get_state() -> DemoState:
    global _state
    if _state is None:
        _state = DemoState()
    return _state


def reset_state() -> DemoState:
    global _state
    _state = DemoState()
    return _state
