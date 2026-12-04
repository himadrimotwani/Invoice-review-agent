from __future__ import annotations

from invoice_review.models import (
    Discrepancy,
    ExtractedInvoice,
    PurchaseOrder,
    ReconciliationResult,
)


def reconcile_invoice(extracted: ExtractedInvoice, po: PurchaseOrder) -> ReconciliationResult:
    """Compare extracted invoice fields against the selected PO and flag mismatches or unsupported values."""
    discrepancies: list[Discrepancy] = []
    unsupported_fields: list[str] = []

    required_fields = {
        "vendor": extracted.vendor,
        "invoice_number": extracted.invoice_number,
        "total_quantity": extracted.total_quantity,
        "total": extracted.total,
    }
    for name, field in required_fields.items():
        if not field.supported or field.value is None or str(field.value).strip() == "":
            unsupported_fields.append(name)

    # Compare vendor
    if extracted.vendor.value is not None:
        inv_vendor = str(extracted.vendor.value).strip().lower()
        po_vendor = po.vendor.strip().lower()
        if inv_vendor != po_vendor:
            discrepancies.append(
                Discrepancy(
                    field="vendor",
                    invoice_value=extracted.vendor.value,
                    po_value=po.vendor,
                    reason="Vendor name does not match purchase order",
                )
            )

    # Compare total quantity
    if extracted.total_quantity.value is not None:
        try:
            inv_qty = int(extracted.total_quantity.value)
            if inv_qty != po.total_quantity:
                discrepancies.append(
                    Discrepancy(
                        field="total_quantity",
                        invoice_value=inv_qty,
                        po_value=po.total_quantity,
                        reason=f"Extracted quantity ({inv_qty}) differs from PO quantity ({po.total_quantity})",
                    )
                )
        except (TypeError, ValueError):
            unsupported_fields.append("total_quantity")

    # Compare total amount
    if extracted.total.value is not None:
        try:
            inv_total = float(extracted.total.value)
            if abs(inv_total - po.total) > 0.01:
                discrepancies.append(
                    Discrepancy(
                        field="total",
                        invoice_value=inv_total,
                        po_value=po.total,
                        reason=f"Extracted total (${inv_total:.2f}) differs from PO total (${po.total:.2f})",
                    )
                )
        except (TypeError, ValueError):
            unsupported_fields.append("total")

    needs_review = bool(discrepancies or unsupported_fields)
    status = "needs_review" if needs_review else "ready_for_approval"
    return ReconciliationResult(
        status=status,
        discrepancies=discrepancies,
        unsupported_fields=sorted(set(unsupported_fields)),
        needs_review=needs_review,
    )
