"""待核准工單與稽核日誌（in-memory 骨架版，介面預留換 DB）。

核心把關：Agent 只能建「待核准」工單；核准前不改變任何庫存/訂單狀態；
核准/駁回都寫稽核日誌。
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TicketStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self.tickets: dict[str, dict] = {}
        self.audit_log: list[dict] = []

    def _audit(self, action: str, ticket_id: str, actor: str, detail: str = "") -> None:
        self.audit_log.append({
            "at": _now(), "action": action, "ticket_id": ticket_id,
            "actor": actor, "detail": detail,
        })

    def create_pending(self, kind: str, payload: dict, requested_by: str = "agent") -> dict:
        with self._lock:
            self._seq += 1
            ticket_id = f"APR-{self._seq:04d}"
            ticket = {
                "id": ticket_id, "kind": kind, "payload": payload,
                "status": "pending_approval", "requested_by": requested_by,
                "created_at": _now(), "decided_by": None, "decided_at": None,
            }
            self.tickets[ticket_id] = ticket
            self._audit("create_pending", ticket_id, requested_by, kind)
            return dict(ticket)

    def approve(self, ticket_id: str, actor: str = "manager") -> dict:
        with self._lock:
            ticket = self.tickets.get(ticket_id)
            if ticket is None:
                raise KeyError(f"工單不存在：{ticket_id}")
            if ticket["status"] != "pending_approval":
                raise ValueError(f"工單狀態為 {ticket['status']}，不可重複核准")
            ticket["status"] = "approved"
            ticket["decided_by"] = actor
            ticket["decided_at"] = _now()
            self._audit("approve", ticket_id, actor)
            return dict(ticket)

    def reject(self, ticket_id: str, actor: str = "manager", reason: str = "") -> dict:
        with self._lock:
            ticket = self.tickets.get(ticket_id)
            if ticket is None:
                raise KeyError(f"工單不存在：{ticket_id}")
            if ticket["status"] != "pending_approval":
                raise ValueError(f"工單狀態為 {ticket['status']}，不可駁回")
            ticket["status"] = "rejected"
            ticket["decided_by"] = actor
            ticket["decided_at"] = _now()
            self._audit("reject", ticket_id, actor, reason)
            return dict(ticket)

    def record_apply(self, ticket_id: str, applied: bool, detail: str = "",
                     actor: str = "system") -> None:
        with self._lock:
            action = "apply" if applied else "apply_failed"
            self._audit(action, ticket_id, actor, detail)

    def list_tickets(self, status: str | None = None) -> list[dict]:
        items = list(self.tickets.values())
        if status:
            items = [t for t in items if t["status"] == status]
        return [dict(t) for t in items]
