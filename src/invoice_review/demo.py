from __future__ import annotations

from pathlib import Path

from invoice_review.extractors import OCRRulesExtractor
from invoice_review.reconciler import reconcile_invoice
from invoice_review.store import InvoiceStore
from invoice_review.synthetic import generate_demo_fixtures, get_sample_purchase_orders


def run_demo(data_dir: Path = Path("data")) -> None:
    fixtures = generate_demo_fixtures(data_dir / "generated" / "demo")
    pos = {po.po_number: po for po in get_sample_purchase_orders()}
    extractor = OCRRulesExtractor()
    store = InvoiceStore(data_dir / "records_demo")

    print("=== Invoice Review End-to-End Demo ===")

    # 1. Invoice that reconciles cleanly
    po1 = pos["PO-1001"]
    ext1 = extractor.extract(fixtures["reconciles"])
    recon1 = reconcile_invoice(ext1, po1)
    rec1 = store.create(
        filename="demo_reconciles.png",
        po_number=po1.po_number,
        extracted=ext1,
        reconciliation=recon1,
    )
    print(f"\n[1] {rec1.filename} vs {po1.po_number} ({po1.vendor})")
    print(f"    Extracted: vendor={ext1.vendor.value!r}, inv={ext1.invoice_number.value!r}, "
          f"qty={ext1.total_quantity.value}, total={ext1.total.value}")
    print(f"    Source text (total): {ext1.total.evidence.text!r} | crop_present={bool(ext1.total.evidence.crop_base64)}")
    print(f"    Reconciliation: status={recon1.status}, needs_review={recon1.needs_review}")
    print(f"    Before approval -> approval_status={rec1.approval_status}, recorded={rec1.recorded}")
    approved1 = store.approve(rec1.id, note="Auto-verified match; human approved")
    print(f"    After approval  -> approval_status={approved1.approval_status}, recorded={approved1.recorded}")

    # 2. Invoice that needs review
    po2 = pos["PO-1002"]
    ext2 = extractor.extract(fixtures["needs_review"])
    recon2 = reconcile_invoice(ext2, po2)
    rec2 = store.create(
        filename="demo_needs_review.png",
        po_number=po2.po_number,
        extracted=ext2,
        reconciliation=recon2,
    )
    print(f"\n[2] {rec2.filename} vs {po2.po_number} ({po2.vendor})")
    print(f"    Extracted: vendor={ext2.vendor.value!r}, inv={ext2.invoice_number.value!r}, "
          f"qty={ext2.total_quantity.value}, total={ext2.total.value}")
    print(f"    Source text (qty): {ext2.total_quantity.evidence.text!r} | crop_present={bool(ext2.total_quantity.evidence.crop_base64)}")
    print(f"    Reconciliation: status={recon2.status}, needs_review={recon2.needs_review}")
    for d in recon2.discrepancies:
        print(f"    Discrepancy [{d.field}]: invoice={d.invoice_value!r} vs po={d.po_value!r} ({d.reason})")
    print(f"    Routed to reviewer -> approval_status={rec2.approval_status}, recorded={rec2.recorded}")


if __name__ == "__main__":
    run_demo()
