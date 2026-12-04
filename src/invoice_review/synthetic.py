from __future__ import annotations

import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from invoice_review.models import (
    LineItem,
    PurchaseOrder,
    SyntheticCase,
    SyntheticGroundTruth,
)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def get_sample_purchase_orders() -> list[PurchaseOrder]:
    return [
        PurchaseOrder(
            po_number="PO-1001",
            vendor="Acme Office Supplies",
            items=[
                LineItem(description="Printer Paper", quantity=10, unit_price=25.00, line_total=250.00),
                LineItem(description="Toner Cartridge", quantity=2, unit_price=85.00, line_total=170.00),
            ],
            total=420.00,
        ),
        PurchaseOrder(
            po_number="PO-1002",
            vendor="Northwind Logistics",
            items=[
                LineItem(description="Shipping Boxes", quantity=50, unit_price=4.00, line_total=200.00),
                LineItem(description="Packing Tape", quantity=20, unit_price=3.50, line_total=70.00),
            ],
            total=270.00,
        ),
        PurchaseOrder(
            po_number="PO-1003",
            vendor="BlueRidge Hardware",
            items=[
                LineItem(description="Ethernet Cables", quantity=15, unit_price=12.00, line_total=180.00),
                LineItem(description="Patch Panels", quantity=3, unit_price=60.00, line_total=180.00),
            ],
            total=360.00,
        ),
        PurchaseOrder(
            po_number="PO-1004",
            vendor="Cascade Cloud Corp",
            items=[
                LineItem(description="Rack Mount Kit", quantity=4, unit_price=45.00, line_total=180.00),
                LineItem(description="Cooling Fan Unit", quantity=6, unit_price=30.00, line_total=180.00),
            ],
            total=360.00,
        ),
    ]


def _add_scan_artifacts(img: Image.Image, seed: int, rotate_deg: float = 0.0, noise_points: int = 80) -> Image.Image:
    rng = random.Random(seed)
    draw = ImageDraw.Draw(img)
    w, h = img.size
    for _ in range(noise_points):
        x = rng.randint(0, w - 1)
        y = rng.randint(0, h - 1)
        tone = rng.randint(150, 220)
        draw.point((x, y), fill=(tone, tone, tone))
    if rotate_deg:
        img = img.rotate(rotate_deg, expand=False, fillcolor=(248, 248, 245))
    return img


def render_invoice_image(
    output_path: Path,
    *,
    layout: str,
    vendor: str,
    invoice_number: str,
    po_number: str,
    items: list[LineItem],
    total: float,
    seed: int = 42,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (900, 1050), color=(252, 252, 250))
    draw = ImageDraw.Draw(img)

    title_font = _load_font(34)
    header_font = _load_font(22)
    body_font = _load_font(20)
    small_font = _load_font(18)

    total_qty = sum(item.quantity for item in items)

    if layout == "standard":
        draw.text((60, 50), "INVOICE", fill=(20, 20, 20), font=title_font)
        draw.text((60, 120), f"Vendor: {vendor}", fill=(20, 20, 20), font=header_font)
        draw.text((60, 160), f"Invoice #: {invoice_number}", fill=(20, 20, 20), font=header_font)
        draw.text((60, 200), f"PO Reference: {po_number}", fill=(20, 20, 20), font=body_font)
        draw.line([(60, 250), (840, 250)], fill=(80, 80, 80), width=2)
        draw.text((60, 270), "Description", fill=(20, 20, 20), font=header_font)
        draw.text((430, 270), "Qty", fill=(20, 20, 20), font=header_font)
        draw.text((550, 270), "Unit Price", fill=(20, 20, 20), font=header_font)
        draw.text((710, 270), "Line Total", fill=(20, 20, 20), font=header_font)
        draw.line([(60, 310), (840, 310)], fill=(150, 150, 150), width=1)

        y = 335
        for item in items:
            draw.text((60, y), item.description, fill=(30, 30, 30), font=body_font)
            draw.text((435, y), str(item.quantity), fill=(30, 30, 30), font=body_font)
            draw.text((555, y), f"${item.unit_price:.2f}", fill=(30, 30, 30), font=body_font)
            draw.text((715, y), f"${item.line_total:.2f}", fill=(30, 30, 30), font=body_font)
            y += 50

        draw.line([(60, y + 20), (840, y + 20)], fill=(80, 80, 80), width=2)
        draw.text((60, y + 50), f"Total Quantity: {total_qty}", fill=(20, 20, 20), font=header_font)
        draw.text((550, y + 50), f"Total: ${total:.2f}", fill=(20, 20, 20), font=header_font)
        img = _add_scan_artifacts(img, seed=seed, rotate_deg=0.3, noise_points=60)

    elif layout == "compact_header":
        # Held-out layout 1: two-column header, "From:", "Inv No:", "Amount Due:"
        draw.text((60, 45), "BILLING STATEMENT", fill=(15, 25, 45), font=title_font)
        draw.text((60, 115), f"From: {vendor}", fill=(20, 20, 20), font=header_font)
        draw.text((520, 115), f"Inv No: {invoice_number}", fill=(20, 20, 20), font=header_font)
        draw.text((520, 155), f"Order: {po_number}", fill=(40, 40, 40), font=body_font)
        draw.rectangle([(55, 220), (845, 265)], outline=(60, 60, 60), width=2)
        draw.text((70, 230), "Item", fill=(20, 20, 20), font=body_font)
        draw.text((440, 230), "Quantity", fill=(20, 20, 20), font=body_font)
        draw.text((600, 230), "Rate", fill=(20, 20, 20), font=body_font)
        draw.text((730, 230), "Amount", fill=(20, 20, 20), font=body_font)

        y = 290
        for item in items:
            draw.text((70, y), item.description, fill=(30, 30, 30), font=body_font)
            draw.text((455, y), str(item.quantity), fill=(30, 30, 30), font=body_font)
            draw.text((600, y), f"${item.unit_price:.2f}", fill=(30, 30, 30), font=body_font)
            draw.text((730, y), f"${item.line_total:.2f}", fill=(30, 30, 30), font=body_font)
            y += 50

        draw.line([(55, y + 30), (845, y + 30)], fill=(60, 60, 60), width=2)
        draw.text((70, y + 55), f"Total Units: {total_qty}", fill=(20, 20, 20), font=header_font)
        draw.text((520, y + 55), f"Amount Due: ${total:.2f}", fill=(20, 20, 20), font=header_font)
        img = _add_scan_artifacts(img, seed=seed, rotate_deg=-0.5, noise_points=90)

    elif layout == "modern_table":
        # Held-out layout 2: "Supplier:", "Bill No:", "Grand Total:"
        draw.rectangle([(0, 0), (900, 95)], fill=(235, 240, 248))
        draw.text((60, 28), "TAX INVOICE", fill=(20, 35, 60), font=title_font)
        draw.text((60, 130), f"Supplier: {vendor}", fill=(20, 20, 20), font=header_font)
        draw.text((60, 170), f"Bill No: {invoice_number}", fill=(20, 20, 20), font=header_font)
        draw.text((60, 210), f"Ref PO: {po_number}", fill=(40, 40, 40), font=small_font)

        y = 290
        draw.text((60, y), "Line Description", fill=(20, 20, 20), font=header_font)
        draw.text((440, y), "Qty", fill=(20, 20, 20), font=header_font)
        draw.text((570, y), "Unit", fill=(20, 20, 20), font=header_font)
        draw.text((710, y), "Subtotal", fill=(20, 20, 20), font=header_font)
        y += 45
        for item in items:
            draw.text((60, y), item.description, fill=(30, 30, 30), font=body_font)
            draw.text((445, y), str(item.quantity), fill=(30, 30, 30), font=body_font)
            draw.text((570, y), f"${item.unit_price:.2f}", fill=(30, 30, 30), font=body_font)
            draw.text((710, y), f"${item.line_total:.2f}", fill=(30, 30, 30), font=body_font)
            y += 48

        draw.text((60, y + 50), f"Total Qty: {total_qty}", fill=(20, 20, 20), font=header_font)
        draw.text((520, y + 50), f"Grand Total: ${total:.2f}", fill=(20, 20, 20), font=header_font)
        img = _add_scan_artifacts(img, seed=seed, rotate_deg=0.4, noise_points=70)

    elif layout == "noisy_scan":
        # Held-out layout 3: slightly rotated, more scan noise, "Payable:" and "Items Count:"
        draw.text((70, 60), "COMMERCIAL INVOICE", fill=(25, 25, 25), font=title_font)
        draw.text((70, 130), f"Vendor: {vendor}", fill=(25, 25, 25), font=header_font)
        draw.text((70, 170), f"Invoice Number: {invoice_number}", fill=(25, 25, 25), font=header_font)
        draw.text((70, 210), f"PO: {po_number}", fill=(25, 25, 25), font=body_font)

        y = 285
        for item in items:
            draw.text(
                (70, y),
                f"{item.description}  |  Qty: {item.quantity}  |  ${item.unit_price:.2f}  |  ${item.line_total:.2f}",
                fill=(30, 30, 30),
                font=body_font,
            )
            y += 52

        draw.line([(70, y + 20), (830, y + 20)], fill=(70, 70, 70), width=2)
        draw.text((70, y + 50), f"Items Count: {total_qty}", fill=(20, 20, 20), font=header_font)
        draw.text((520, y + 50), f"Payable: ${total:.2f}", fill=(20, 20, 20), font=header_font)
        img = _add_scan_artifacts(img, seed=seed, rotate_deg=-1.1, noise_points=180)
    else:
        raise ValueError(f"Unknown layout: {layout}")

    img.save(output_path)
    return output_path


def generate_demo_fixtures(base_dir: Path) -> dict[str, Path]:
    """Generate the two required demo invoices: one that reconciles and one that needs review."""
    pos = {po.po_number: po for po in get_sample_purchase_orders()}
    po1 = pos["PO-1001"]
    po2 = pos["PO-1002"]

    reconcile_path = render_invoice_image(
        base_dir / "demo_reconciles.png",
        layout="standard",
        vendor=po1.vendor,
        invoice_number="INV-2026-001",
        po_number=po1.po_number,
        items=po1.items,
        total=po1.total,
        seed=101,
    )

    # Discrepancy invoice: wrong quantity (60 instead of 50 -> total_qty 80 vs 70) and wrong total ($310 vs $270)
    bad_items = [
        LineItem(description="Shipping Boxes", quantity=60, unit_price=4.00, line_total=240.00),
        LineItem(description="Packing Tape", quantity=20, unit_price=3.50, line_total=70.00),
    ]
    review_path = render_invoice_image(
        base_dir / "demo_needs_review.png",
        layout="standard",
        vendor=po2.vendor,
        invoice_number="INV-2026-002",
        po_number=po2.po_number,
        items=bad_items,
        total=310.00,
        seed=102,
    )
    return {"reconciles": reconcile_path, "needs_review": review_path}


def generate_held_out_dataset(base_dir: Path) -> list[SyntheticCase]:
    """Generate held-out layout evaluation cases (never used in the standard demo layout)."""
    pos = get_sample_purchase_orders()
    cases_spec = [
        # (case_id, layout, po, inv_num, vendor_override, qty_delta, total_override)
        ("holdout-01", "compact_header", pos[0], "INV-3001", None, 0, None),
        ("holdout-02", "compact_header", pos[1], "INV-3002", None, 5, 290.00),
        ("holdout-03", "modern_table", pos[2], "INV-3003", None, 0, None),
        ("holdout-04", "modern_table", pos[3], "INV-3004", "Cascade Cloud Ltd", 0, None),
        ("holdout-05", "noisy_scan", pos[0], "INV-3005", None, 0, None),
        ("holdout-06", "noisy_scan", pos[2], "INV-3006", None, 2, 384.00),
    ]

    cases: list[SyntheticCase] = []
    for idx, (case_id, layout, po, inv_num, vendor_override, qty_delta, total_override) in enumerate(cases_spec):
        vendor = vendor_override or po.vendor
        items = [item.model_copy() for item in po.items]
        if qty_delta != 0:
            items[0].quantity += qty_delta
            items[0].line_total = round(items[0].quantity * items[0].unit_price, 2)
        total = total_override if total_override is not None else po.total

        discrepancy_fields: list[str] = []
        if vendor != po.vendor:
            discrepancy_fields.append("vendor")
        if sum(i.quantity for i in items) != po.total_quantity:
            discrepancy_fields.append("total_quantity")
        if abs(total - po.total) > 0.01:
            discrepancy_fields.append("total")

        img_path = render_invoice_image(
            base_dir / f"{case_id}.png",
            layout=layout,
            vendor=vendor,
            invoice_number=inv_num,
            po_number=po.po_number,
            items=items,
            total=total,
            seed=200 + idx,
        )
        cases.append(
            SyntheticCase(
                case_id=case_id,
                layout=layout,
                image_path=str(img_path),
                po=po,
                ground_truth=SyntheticGroundTruth(
                    vendor=vendor,
                    invoice_number=inv_num,
                    total_quantity=sum(i.quantity for i in items),
                    total=total,
                    expected_discrepancy=bool(discrepancy_fields),
                    discrepancy_fields=discrepancy_fields,
                ),
            )
        )
    return cases
