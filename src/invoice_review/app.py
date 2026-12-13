from __future__ import annotations

import html
import os
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from invoice_review.extractors import (
    GeminiVLMExtractor,
    OCRRulesExtractor,
    SimulatedVLMExtractor,
)
from invoice_review.models import InvoiceRecord, PurchaseOrder
from invoice_review.reconciler import reconcile_invoice
from invoice_review.store import InvoiceStore
from invoice_review.synthetic import generate_demo_fixtures, get_sample_purchase_orders

BASE_DIR = Path(os.environ.get("INVOICE_REVIEW_DATA_DIR", "data"))
UPLOAD_DIR = BASE_DIR / "uploads"
RECORDS_DIR = BASE_DIR / "records"
DEMO_DIR = BASE_DIR / "generated" / "demo"


def create_app(data_dir: Path | None = None) -> FastAPI:
    root = data_dir or BASE_DIR
    upload_dir = root / "uploads"
    records_dir = root / "records"
    demo_dir = root / "generated" / "demo"
    upload_dir.mkdir(parents=True, exist_ok=True)

    store = InvoiceStore(records_dir)
    pos = {po.po_number: po for po in get_sample_purchase_orders()}
    app = FastAPI(title="Invoice Review Agent", version="0.1.0")

    def _get_extractor(name: str):
        if name == "vlm-gemini":
            return GeminiVLMExtractor()
        if name == "vlm-simulated":
            return SimulatedVLMExtractor()
        return OCRRulesExtractor()

    @app.get("/api/pos", response_model=list[PurchaseOrder])
    def list_pos() -> list[PurchaseOrder]:
        return list(pos.values())

    @app.get("/api/invoices", response_model=list[InvoiceRecord])
    def list_invoices() -> list[InvoiceRecord]:
        return store.list_all()

    @app.post("/api/invoices/review", response_model=InvoiceRecord)
    async def review_invoice(
        file: UploadFile = File(...),
        po_number: str = Form(...),
        extractor: str = Form("ocr+rules"),
    ) -> InvoiceRecord:
        if po_number not in pos:
            raise HTTPException(status_code=404, detail=f"Purchase order {po_number} not found")

        suffix = Path(file.filename or "invoice.png").suffix or ".png"
        saved_path = upload_dir / f"{uuid.uuid4().hex[:8]}{suffix}"
        saved_path.write_bytes(await file.read())

        ext = _get_extractor(extractor)
        extracted = ext.extract(saved_path)
        reconciliation = reconcile_invoice(extracted, pos[po_number])
        return store.create(
            filename=file.filename or saved_path.name,
            po_number=po_number,
            extracted=extracted,
            reconciliation=reconciliation,
        )

    @app.post("/api/invoices/{record_id}/approve", response_model=InvoiceRecord)
    def approve_invoice(record_id: str, note: str = Form("")) -> InvoiceRecord:
        try:
            return store.approve(record_id, note=note)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/invoices/{record_id}/reject", response_model=InvoiceRecord)
    def reject_invoice(record_id: str, note: str = Form("")) -> InvoiceRecord:
        try:
            return store.reject(record_id, note=note)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/demo/seed", response_model=list[InvoiceRecord])
    def seed_demo() -> list[InvoiceRecord]:
        fixtures = generate_demo_fixtures(demo_dir)
        ext = OCRRulesExtractor()

        rec_ok = ext.extract(fixtures["reconciles"])
        rec_ok_recon = reconcile_invoice(rec_ok, pos["PO-1001"])
        r1 = store.create(
            filename="demo_reconciles.png",
            po_number="PO-1001",
            extracted=rec_ok,
            reconciliation=rec_ok_recon,
        )

        rec_bad = ext.extract(fixtures["needs_review"])
        rec_bad_recon = reconcile_invoice(rec_bad, pos["PO-1002"])
        r2 = store.create(
            filename="demo_needs_review.png",
            po_number="PO-1002",
            extracted=rec_bad,
            reconciliation=rec_bad_recon,
        )
        return [r1, r2]

    @app.post("/ui/upload")
    async def ui_upload(
        file: UploadFile = File(...),
        po_number: str = Form(...),
        extractor: str = Form("ocr+rules"),
    ):
        await review_invoice(file=file, po_number=po_number, extractor=extractor)
        return RedirectResponse(url="/", status_code=303)

    @app.post("/ui/demo")
    def ui_demo():
        seed_demo()
        return RedirectResponse(url="/", status_code=303)

    @app.post("/ui/approve/{record_id}")
    def ui_approve(record_id: str, note: str = Form("")):
        approve_invoice(record_id, note=note)
        return RedirectResponse(url="/", status_code=303)

    @app.post("/ui/reject/{record_id}")
    def ui_reject(record_id: str, note: str = Form("")):
        reject_invoice(record_id, note=note)
        return RedirectResponse(url="/", status_code=303)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        records = store.list_all()
        po_options = "".join(
            f'<option value="{html.escape(p.po_number)}">{html.escape(p.po_number)} — {html.escape(p.vendor)} '
            f'(Qty: {p.total_quantity}, Total: ${p.total:.2f})</option>'
            for p in pos.values()
        )
        cards_html = ""
        for rec in records:
            badge_cls = "badge-warn" if rec.reconciliation.needs_review else "badge-ok"
            badge_txt = "Needs Review" if rec.reconciliation.needs_review else "Ready for Approval"
            rec_badge = (
                '<span class="badge badge-recorded">Recorded</span>'
                if rec.recorded
                else f'<span class="badge badge-pending">{html.escape(rec.approval_status.title())} (Not Recorded)</span>'
            )

            fields_rows = ""
            for label, fld in [
                ("Vendor", rec.extracted.vendor),
                ("Invoice #", rec.extracted.invoice_number),
                ("Total Qty", rec.extracted.total_quantity),
                ("Total", rec.extracted.total),
            ]:
                crop_html = (
                    f'<img class="crop" src="{fld.evidence.crop_base64}" alt="{html.escape(label)} crop"/>'
                    if fld.evidence.crop_base64
                    else '<span class="muted">No crop</span>'
                )
                val_str = html.escape(str(fld.value)) if fld.value is not None else '<span class="muted">Missing</span>'
                sup_str = "Supported" if fld.supported else "Unsupported"
                fields_rows += (
                    f"<tr>"
                    f"<td><strong>{html.escape(label)}</strong></td>"
                    f"<td>{val_str} <small class='muted'>({sup_str})</small></td>"
                    f"<td><code>{html.escape(fld.evidence.text or '-')}</code></td>"
                    f"<td>{crop_html}</td>"
                    f"</tr>"
                )

            disc_html = ""
            if rec.reconciliation.discrepancies or rec.reconciliation.unsupported_fields:
                items_li = "".join(
                    f"<li><strong>{html.escape(d.field)}</strong>: {html.escape(d.reason)} "
                    f"(Invoice: <code>{html.escape(str(d.invoice_value))}</code> vs PO: <code>{html.escape(str(d.po_value))}</code>)</li>"
                    for d in rec.reconciliation.discrepancies
                )
                if rec.reconciliation.unsupported_fields:
                    items_li += (
                        f"<li><strong>Unsupported fields</strong>: "
                        f"{html.escape(', '.join(rec.reconciliation.unsupported_fields))}</li>"
                    )
                disc_html = f'<div class="alert"><strong>Routed to Reviewer:</strong><ul>{items_li}</ul></div>'

            line_items_html = ""
            if rec.extracted.line_items:
                li_rows = ""
                for item in rec.extracted.line_items:
                    li_crop = (
                        f'<img class="crop" src="{item["crop_base64"]}" alt="line crop"/>'
                        if item.get("crop_base64")
                        else '<span class="muted">No crop</span>'
                    )
                    li_rows += (
                        f"<tr>"
                        f"<td>{html.escape(str(item.get('description', '')))}</td>"
                        f"<td>{html.escape(str(item.get('quantity', '')))}</td>"
                        f"<td>${float(item.get('unit_price', 0)):.2f}</td>"
                        f"<td>${float(item.get('line_total', 0)):.2f}</td>"
                        f"<td>{li_crop}</td>"
                        f"</tr>"
                    )
                line_items_html = (
                    "<details style='margin-top:0.75rem;'><summary><strong>Line Items "
                    f"({len(rec.extracted.line_items)})</strong></summary>"
                    "<table><thead><tr><th>Description</th><th>Qty</th><th>Unit Price</th><th>Line Total</th><th>Source Crop</th></tr></thead>"
                    f"<tbody>{li_rows}</tbody></table></details>"
                )

            actions_html = ""
            if rec.approval_status == "pending":
                actions_html = f"""
                <div class="actions">
                  <form method="post" action="/ui/approve/{rec.id}">
                    <input type="text" name="note" placeholder="Optional reviewer note"/>
                    <button type="submit" class="btn btn-approve">Approve &amp; Record</button>
                  </form>
                  <form method="post" action="/ui/reject/{rec.id}">
                    <input type="text" name="note" placeholder="Rejection reason"/>
                    <button type="submit" class="btn btn-reject">Reject</button>
                  </form>
                </div>
                """

            cards_html += f"""
            <div class="card">
              <div class="card-header">
                <div>
                  <strong>{html.escape(rec.filename)}</strong> &rarr; PO <code>{html.escape(rec.po_number)}</code>
                  <span class="muted">({html.escape(rec.extracted.extractor)}, {rec.extracted.processing_time_ms} ms)</span>
                </div>
                <div>
                  <span class="badge {badge_cls}">{badge_txt}</span>
                  {rec_badge}
                </div>
              </div>
              {disc_html}
              <table>
                <thead><tr><th>Field</th><th>Extracted Value</th><th>Source Text</th><th>Source Crop</th></tr></thead>
                <tbody>{fields_rows}</tbody>
              </table>
              {line_items_html}
              {actions_html}
            </div>
            """

        if not cards_html:
            cards_html = '<p class="muted">No invoices reviewed yet. Upload an invoice above or click "Run Built-in Demo".</p>'

        return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>Invoice Review Agent</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 1050px; margin: 2rem auto; padding: 0 1rem; color: #1f2937; background: #f9fafb; }}
    h1 {{ margin-bottom: 0.25rem; }}
    .subtitle {{ color: #4b5563; margin-bottom: 1.5rem; }}
    .panel {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 1.25rem; margin-bottom: 1.5rem; }}
    .form-row {{ display: flex; gap: 0.75rem; flex-wrap: wrap; align-items: center; }}
    .card {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 1.25rem; margin-bottom: 1.25rem; }}
    .card-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem; flex-wrap: wrap; gap: 0.5rem; }}
    .badge {{ display: inline-block; padding: 0.2rem 0.6rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; }}
    .badge-ok {{ background: #d1fae5; color: #065f46; }}
    .badge-warn {{ background: #fef3c7; color: #92400e; }}
    .badge-recorded {{ background: #dbeafe; color: #1e40af; }}
    .badge-pending {{ background: #f3f4f6; color: #374151; }}
    .alert {{ background: #fffbeb; border: 1px solid #fcd34d; border-radius: 6px; padding: 0.75rem 1rem; margin-bottom: 0.75rem; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 0.5rem; }}
    th, td {{ text-align: left; padding: 0.5rem; border-bottom: 1px solid #e5e7eb; vertical-align: middle; }}
    img.crop {{ max-height: 44px; border: 1px solid #d1d5db; border-radius: 4px; background: #fff; }}
    .actions {{ display: flex; gap: 1rem; margin-top: 1rem; flex-wrap: wrap; }}
    .actions form {{ display: flex; gap: 0.5rem; }}
    input[type=text], select {{ padding: 0.45rem 0.6rem; border: 1px solid #d1d5db; border-radius: 6px; }}
    .btn {{ padding: 0.5rem 0.9rem; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; }}
    .btn-primary {{ background: #2563eb; color: #fff; }}
    .btn-demo {{ background: #0f766e; color: #fff; }}
    .btn-approve {{ background: #059669; color: #fff; }}
    .btn-reject {{ background: #dc2626; color: #fff; }}
    .muted {{ color: #6b7280; font-size: 0.9rem; }}
  </style>
</head>
<body>
  <h1>Invoice Review Agent</h1>
  <p class="subtitle">Upload a scanned invoice, match it to a Purchase Order, inspect source crops, and approve before recording.</p>

  <div class="panel">
    <div class="form-row" style="justify-content: space-between;">
      <form method="post" action="/ui/upload" enctype="multipart/form-data" class="form-row">
        <input type="file" name="file" accept="image/*" required/>
        <select name="po_number">{po_options}</select>
        <select name="extractor">
          <option value="ocr+rules">OCR + Rules (Tesseract)</option>
          <option value="vlm-simulated">VLM (Simulated Offline)</option>
        </select>
        <button type="submit" class="btn btn-primary">Upload &amp; Review</button>
      </form>
      <form method="post" action="/ui/demo">
        <button type="submit" class="btn btn-demo">Run Built-in Demo (2 Invoices)</button>
      </form>
    </div>
  </div>

  {cards_html}
</body>
</html>"""

    return app


app = create_app()
