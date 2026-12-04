from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str
    quantity: int
    unit_price: float
    line_total: float


class PurchaseOrder(BaseModel):
    po_number: str
    vendor: str
    items: list[LineItem]
    total: float

    @property
    def total_quantity(self) -> int:
        return sum(item.quantity for item in self.items)


class SourceEvidence(BaseModel):
    text: str = ""
    bbox: tuple[int, int, int, int] | None = None
    crop_base64: str | None = None


class ExtractedField(BaseModel):
    value: Any = None
    evidence: SourceEvidence = Field(default_factory=SourceEvidence)
    supported: bool = False


class ExtractedInvoice(BaseModel):
    extractor: str
    vendor: ExtractedField
    invoice_number: ExtractedField
    total_quantity: ExtractedField
    total: ExtractedField
    line_items: list[dict[str, Any]] = Field(default_factory=list)
    processing_time_ms: float = 0.0
    is_simulated: bool = False


class Discrepancy(BaseModel):
    field: str
    invoice_value: Any
    po_value: Any
    reason: str


class ReconciliationResult(BaseModel):
    status: Literal["ready_for_approval", "needs_review"]
    discrepancies: list[Discrepancy] = Field(default_factory=list)
    unsupported_fields: list[str] = Field(default_factory=list)
    needs_review: bool


class InvoiceRecord(BaseModel):
    id: str
    filename: str
    po_number: str
    extracted: ExtractedInvoice
    reconciliation: ReconciliationResult
    approval_status: Literal["pending", "approved", "rejected"] = "pending"
    reviewer_note: str = ""
    recorded: bool = False
    created_at: str
    approved_at: str | None = None


class SyntheticGroundTruth(BaseModel):
    vendor: str
    invoice_number: str
    total_quantity: int
    total: float
    expected_discrepancy: bool
    discrepancy_fields: list[str] = Field(default_factory=list)


class SyntheticCase(BaseModel):
    case_id: str
    layout: str
    image_path: str
    po: PurchaseOrder
    ground_truth: SyntheticGroundTruth
