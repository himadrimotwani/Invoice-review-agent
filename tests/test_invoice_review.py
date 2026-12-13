from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from invoice_review.app import create_app
from invoice_review.eval import evaluate_extractor
from invoice_review.extractors import OCRRulesExtractor
from invoice_review.models import ExtractedField, ExtractedInvoice, SourceEvidence
from invoice_review.reconciler import reconcile_invoice
from invoice_review.store import InvoiceStore
from invoice_review.synthetic import generate_demo_fixtures, get_sample_purchase_orders


def test_demo_fixtures_ocr_and_reconciliation(tmp_path: Path) -> None:
    fixtures = generate_demo_fixtures(tmp_path / "demo")
    pos = {po.po_number: po for po in get_sample_purchase_orders()}
    extractor = OCRRulesExtractor()

    # 1. Reconciles cleanly
    ext_ok = extractor.extract(fixtures["reconciles"])
    assert ext_ok.vendor.value == "Acme Office Supplies"
    assert ext_ok.invoice_number.value == "INV-2026-001"
    assert ext_ok.total_quantity.value == 12
    assert ext_ok.total.value == 420.0
    assert ext_ok.vendor.evidence.crop_base64 is not None
    assert ext_ok.total.evidence.crop_base64 is not None

    recon_ok = reconcile_invoice(ext_ok, pos["PO-1001"])
    assert recon_ok.status == "ready_for_approval"
    assert recon_ok.needs_review is False
    assert recon_ok.discrepancies == []

    # 2. Needs review due to qty & total mismatch (plus line-item quantity mismatch)
    ext_bad = extractor.extract(fixtures["needs_review"])
    recon_bad = reconcile_invoice(ext_bad, pos["PO-1002"])
    assert recon_bad.status == "needs_review"
    assert recon_bad.needs_review is True
    bad_fields = {d.field for d in recon_bad.discrepancies}
    assert {"total_quantity", "total"}.issubset(bad_fields)
    assert "line_item:Shipping Boxes:quantity" in bad_fields


def test_line_item_extraction_and_mismatch_detection(tmp_path: Path) -> None:
    fixtures = generate_demo_fixtures(tmp_path / "demo")
    pos = {po.po_number: po for po in get_sample_purchase_orders()}
    extractor = OCRRulesExtractor()

    ext_ok = extractor.extract(fixtures["reconciles"])
    assert len(ext_ok.line_items) == 2
    assert ext_ok.line_items[0]["description"] == "Printer Paper"
    assert ext_ok.line_items[0]["quantity"] == 10
    assert ext_ok.line_items[0]["crop_base64"] is not None

    # Even if aggregate total_quantity and total match, a line-level unit_price mismatch is caught
    po = pos["PO-1001"]
    swapped = ExtractedInvoice(
        extractor="test",
        vendor=ExtractedField(value=po.vendor, supported=True, evidence=SourceEvidence(text=po.vendor)),
        invoice_number=ExtractedField(value="INV-999", supported=True, evidence=SourceEvidence(text="INV-999")),
        total_quantity=ExtractedField(value=po.total_quantity, supported=True, evidence=SourceEvidence(text="12")),
        total=ExtractedField(value=po.total, supported=True, evidence=SourceEvidence(text="420.00")),
        line_items=[
            {"description": "Printer Paper", "quantity": 10, "unit_price": 26.00, "line_total": 260.00},
            {"description": "Toner Cartridge", "quantity": 2, "unit_price": 80.00, "line_total": 160.00},
        ],
    )
    recon = reconcile_invoice(swapped, po)
    assert recon.needs_review is True
    assert {d.field for d in recon.discrepancies} == {
        "line_item:Printer Paper:unit_price",
        "line_item:Toner Cartridge:unit_price",
    }


def test_unsupported_fields_route_to_review() -> None:
    po = get_sample_purchase_orders()[0]
    extracted = ExtractedInvoice(
        extractor="test",
        vendor=ExtractedField(value=po.vendor, supported=True, evidence=SourceEvidence(text=po.vendor)),
        invoice_number=ExtractedField(value=None, supported=False),
        total_quantity=ExtractedField(value=po.total_quantity, supported=True, evidence=SourceEvidence(text="12")),
        total=ExtractedField(value=po.total, supported=True, evidence=SourceEvidence(text="420.00")),
    )
    recon = reconcile_invoice(extracted, po)
    assert recon.needs_review is True
    assert "invoice_number" in recon.unsupported_fields


def test_approval_required_before_recording(tmp_path: Path) -> None:
    po = get_sample_purchase_orders()[0]
    extracted = ExtractedInvoice(
        extractor="test",
        vendor=ExtractedField(value=po.vendor, supported=True, evidence=SourceEvidence(text=po.vendor)),
        invoice_number=ExtractedField(value="INV-1", supported=True, evidence=SourceEvidence(text="INV-1")),
        total_quantity=ExtractedField(value=po.total_quantity, supported=True, evidence=SourceEvidence(text="12")),
        total=ExtractedField(value=po.total, supported=True, evidence=SourceEvidence(text="420.00")),
    )
    recon = reconcile_invoice(extracted, po)
    store = InvoiceStore(tmp_path / "records")
    rec = store.create(filename="inv.png", po_number=po.po_number, extracted=extracted, reconciliation=recon)
    assert rec.approval_status == "pending"
    assert rec.recorded is False

    rejected = store.reject(rec.id, note="Bad scan")
    assert rejected.approval_status == "rejected"
    assert rejected.recorded is False

    approved = store.approve(rec.id, note="Verified")
    assert approved.approval_status == "approved"
    assert approved.recorded is True


def test_fastapi_end_to_end(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)

    res = client.get("/")
    assert res.status_code == 200
    assert "Invoice Review Agent" in res.text

    seed = client.post("/api/demo/seed")
    assert seed.status_code == 200
    records = seed.json()
    assert len(records) == 2
    assert records[0]["reconciliation"]["needs_review"] is False
    assert records[0]["recorded"] is False
    assert records[1]["reconciliation"]["needs_review"] is True

    approve = client.post(f"/api/invoices/{records[0]['id']}/approve", data={"note": "LGTM"})
    assert approve.status_code == 200
    assert approve.json()["recorded"] is True


def test_held_out_eval_runs(tmp_path: Path) -> None:
    res = evaluate_extractor(OCRRulesExtractor(), tmp_path / "holdout")
    assert res["cases"] == 6
    assert res["total_fields"] == 24
    assert res["is_simulated"] is False
    assert res["field_accuracy_pct"] > 0
