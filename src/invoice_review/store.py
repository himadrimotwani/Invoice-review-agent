from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from invoice_review.models import ExtractedInvoice, InvoiceRecord, ReconciliationResult


class InvoiceStore:
    """Simple JSON-backed store for invoice review records."""

    def __init__(self, records_dir: Path) -> None:
        self.records_dir = records_dir
        self.records_dir.mkdir(parents=True, exist_ok=True)

    def _record_path(self, record_id: str) -> Path:
        return self.records_dir / f"{record_id}.json"

    def create(
        self,
        *,
        filename: str,
        po_number: str,
        extracted: ExtractedInvoice,
        reconciliation: ReconciliationResult,
    ) -> InvoiceRecord:
        record = InvoiceRecord(
            id=uuid.uuid4().hex[:10],
            filename=filename,
            po_number=po_number,
            extracted=extracted,
            reconciliation=reconciliation,
            approval_status="pending",
            reviewer_note="",
            recorded=False,
            created_at=datetime.now(timezone.utc).isoformat(),
            approved_at=None,
        )
        self.save(record)
        return record

    def save(self, record: InvoiceRecord) -> None:
        self._record_path(record.id).write_text(record.model_dump_json(indent=2), encoding="utf-8")

    def get(self, record_id: str) -> InvoiceRecord | None:
        path = self._record_path(record_id)
        if not path.exists():
            return None
        return InvoiceRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def list_all(self) -> list[InvoiceRecord]:
        records: list[InvoiceRecord] = []
        for path in sorted(self.records_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            records.append(InvoiceRecord.model_validate_json(path.read_text(encoding="utf-8")))
        return records

    def approve(self, record_id: str, note: str = "") -> InvoiceRecord:
        record = self.get(record_id)
        if record is None:
            raise KeyError(f"Invoice record {record_id} not found")
        record.approval_status = "approved"
        record.reviewer_note = note
        record.recorded = True
        record.approved_at = datetime.now(timezone.utc).isoformat()
        self.save(record)
        return record

    def reject(self, record_id: str, note: str = "") -> InvoiceRecord:
        record = self.get(record_id)
        if record is None:
            raise KeyError(f"Invoice record {record_id} not found")
        record.approval_status = "rejected"
        record.reviewer_note = note
        record.recorded = False
        self.save(record)
        return record
