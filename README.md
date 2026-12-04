# Invoice Review Agent

A small, human-in-the-loop invoice review application. A user uploads a scanned invoice, selects its matching Purchase Order (PO), inspects extracted fields (`vendor`, `invoice_number`, `total_quantity`, `total`) alongside their source image crops and OCR text, and approves or rejects the invoice before it is recorded.

## The Problem

Accounts payable teams receive scanned invoices across varying vendor layouts. Blindly trusting extracted values risks recording over-billed quantities, wrong totals, or mismatched vendors, while manual data entry is slow. This app:

1. Extracts `vendor`, `invoice_number`, `total_quantity`, and `total` from scanned invoice images.
2. Attaches a **source crop** and **source text** for every extracted value.
3. Reconciles extracted values against the selected PO and routes any mismatch or unsupported field to a human reviewer.
4. Requires explicit human approval before marking an invoice as `recorded = True`.

## Quickstart

### Prerequisites
- Python 3.11+
- `tesseract` OCR installed on your system (e.g., `brew install tesseract` on macOS)

### Setup

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

### Run the End-to-End CLI Demo

Shows one invoice that reconciles (`demo_reconciles.png` vs `PO-1001`) and one that needs review (`demo_needs_review.png` vs `PO-1002`):

```bash
PYTHONPATH=src python -m invoice_review.demo
```

### Run the Web UI

```bash
PYTHONPATH=src uvicorn invoice_review.app:app --reload
```

Open `http://127.0.0.1:8000` in your browser. Click **Run Built-in Demo (2 Invoices)** or upload your own scanned invoice image and select a PO.

### Run Tests

```bash
pytest -v
```

## Example Output

Running `PYTHONPATH=src python -m invoice_review.demo` produces:

```text
=== Invoice Review End-to-End Demo ===

[1] demo_reconciles.png vs PO-1001 (Acme Office Supplies)
    Extracted: vendor='Acme Office Supplies', inv='INV-2026-001', qty=12, total=420.0
    Source text (total): 'Total: $420.00' | crop_present=True
    Reconciliation: status=ready_for_approval, needs_review=False
    Before approval -> approval_status=pending, recorded=False
    After approval  -> approval_status=approved, recorded=True

[2] demo_needs_review.png vs PO-1002 (Northwind Logistics)
    Extracted: vendor='Northwind Logistics', inv='INV-2026-002', qty=80, total=310.0
    Source text (qty): 'Total Quantity: 80' | crop_present=True
    Reconciliation: status=needs_review, needs_review=True
    Discrepancy [total_quantity]: invoice=80 vs po=70 (Extracted quantity (80) differs from PO quantity (70))
    Discrepancy [total]: invoice=310.0 vs po=270.0 (Extracted total ($310.00) differs from PO total ($270.00))
    Routed to reviewer -> approval_status=pending, recorded=False
```

## Reproducible Evaluation

Run the held-out layout evaluation across 6 synthetic invoices spanning 3 held-out layouts (`compact_header`, `modern_table`, `noisy_scan`):

```bash
PYTHONPATH=src python -m invoice_review.eval --vlm simulated
```

To compare against a live Gemini Vision-Language Model when `GEMINI_API_KEY` is set:

```bash
GEMINI_API_KEY=your_key PYTHONPATH=src python -m invoice_review.eval --vlm gemini
```

### Measured Results (Local Run)

Measured locally on macOS (Python 3.11.7, Tesseract 5.5.1) across 6 held-out synthetic invoices (24 total fields, 3 discrepancy cases):

| Extractor | Type | Field Accuracy | Missed Discrepancies | Avg Processing Time |
| --- | --- | --- | --- | --- |
| `ocr+rules` (Tesseract + regex) | **Measured** | 83.3% (20/24) | 0/3 | 241.47 ms |

### Simulated / Mock Results (Separate from Measured)

No live VLM API key was configured in the local environment. The offline `vlm-simulated` baseline is a mock/simulated comparator only and must not be interpreted as live VLM accuracy or latency:

| Extractor | Type | Field Accuracy | Missed Discrepancies | Avg Processing Time |
| --- | --- | --- | --- | --- |
| `vlm-simulated` | **Simulated / Mock** | 83.3% (20/24) | 0/3 | 635.07 ms |

## Known Limitations

- **Synthetic data only**: Invoices and purchase orders are synthetically generated; real-world scanned PDFs, multi-page invoices, handwritten notes, and complex line-item tables are not yet supported.
- **Line-item reconciliation**: Reconciliation currently compares aggregate `total_quantity`, `total`, and `vendor` against the PO rather than matching individual line items.
- **Rule brittleness on unseen layouts**: The `ocr+rules` baseline relies on label patterns (`Vendor:`, `From:`, `Supplier:`, etc.) and drops accuracy on layouts with rotated/noisy scans or unfamiliar labels.
- **Live VLM not measured locally**: `GeminiVLMExtractor` is implemented via the Gemini REST API, but live VLM evaluation requires setting `GEMINI_API_KEY`.
- **Single-user JSON storage**: Records are persisted as local JSON files under `data/records/` without authentication or multi-user concurrency control.
