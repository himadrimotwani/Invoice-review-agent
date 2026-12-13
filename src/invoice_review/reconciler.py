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

    # Compare line items when extracted
    if extracted.line_items:
        po_by_desc = {item.description.strip().lower(): item for item in po.items}
        seen_descs: set[str] = set()
        for inv_item in extracted.line_items:
            desc = str(inv_item.get("description", "")).strip()
            key = desc.lower()
            seen_descs.add(key)
            po_item = po_by_desc.get(key)
            if po_item is None:
                discrepancies.append(
                    Discrepancy(
                        field=f"line_item:{desc}",
                        invoice_value=inv_item,
                        po_value=None,
                        reason=f"Line item '{desc}' not found on purchase order {po.po_number}",
                    )
                )
                continue
            if int(inv_item.get("quantity", -1)) != po_item.quantity:
                discrepancies.append(
                    Discrepancy(
                        field=f"line_item:{desc}:quantity",
                        invoice_value=inv_item.get("quantity"),
                        po_value=po_item.quantity,
                        reason=f"Line '{desc}' quantity ({inv_item.get('quantity')}) differs from PO ({po_item.quantity})",
                    )
                )
            if abs(float(inv_item.get("unit_price", -1)) - po_item.unit_price) > 0.01:
                discrepancies.append(
                    Discrepancy(
                        field=f"line_item:{desc}:unit_price",
                        invoice_value=inv_item.get("unit_price"),
                        po_value=po_item.unit_price,
                        reason=f"Line '{desc}' unit price (${inv_item.get('unit_price')}) differs from PO (${po_item.unit_price:.2f})",
                    )
                )
        for key, po_item in po_by_desc.items():
            if key not in seen_descs:
                discrepancies.append(
                    Discrepancy(
                        field=f"line_item:{po_item.description}",
                        invoice_value=None,
                        po_value=po_item.model_dump(),
                        reason=f"PO line item '{po_item.description}' missing from invoice",
                    )
                )

    needs_review = bool(discrepancies or unsupported_fields)
    status = "needs_review" if needs_review else "ready_for_approval"
    return ReconciliationResult(
        status=status,
        discrepancies=discrepancies,
        unsupported_fields=sorted(set(unsupported_fields)),
        needs_review=needs_review,
    )
