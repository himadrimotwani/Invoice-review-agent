from __future__ import annotations

import base64
import io
import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytesseract
from PIL import Image

from invoice_review.models import ExtractedField, ExtractedInvoice, SourceEvidence


@dataclass
class OCRLine:
    text: str
    bbox: tuple[int, int, int, int]


def _crop_to_base64(img: Image.Image, bbox: tuple[int, int, int, int], pad: int = 8) -> str:
    w, h = img.size
    x1, y1, x2, y2 = bbox
    crop_box = (
        max(0, x1 - pad),
        max(0, y1 - pad),
        min(w, x2 + pad),
        min(h, y2 + pad),
    )
    cropped = img.crop(crop_box)
    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def extract_ocr_lines(image_path: Path) -> tuple[Image.Image, list[OCRLine]]:
    img = Image.open(image_path).convert("RGB")
    data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)

    grouped: dict[tuple[int, int, int], list[tuple[str, int, int, int, int]]] = {}
    n = len(data["text"])
    for i in range(n):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        grouped.setdefault(key, []).append((word, x, y, x + w, y + h))

    lines: list[OCRLine] = []
    for _, tokens in grouped.items():
        text = " ".join(t[0] for t in tokens)
        x1 = min(t[1] for t in tokens)
        y1 = min(t[2] for t in tokens)
        x2 = max(t[3] for t in tokens)
        y2 = max(t[4] for t in tokens)
        lines.append(OCRLine(text=text, bbox=(x1, y1, x2, y2)))
    return img, lines


class InvoiceExtractor(Protocol):
    name: str

    def extract(self, image_path: Path) -> ExtractedInvoice:
        ...


class OCRRulesExtractor:
    """Baseline extractor using Tesseract OCR + deterministic regex/layout rules."""

    name = "ocr+rules"

    def extract(self, image_path: Path) -> ExtractedInvoice:
        start = time.perf_counter()
        img, lines = extract_ocr_lines(image_path)

        vendor = self._match_vendor(img, lines)
        invoice_number = self._match_invoice_number(img, lines)
        total_quantity = self._match_total_quantity(img, lines)
        total = self._match_total(img, lines)
        line_items = self._match_line_items(img, lines)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return ExtractedInvoice(
            extractor=self.name,
            vendor=vendor,
            invoice_number=invoice_number,
            total_quantity=total_quantity,
            total=total,
            line_items=line_items,
            processing_time_ms=elapsed_ms,
            is_simulated=False,
        )

    def _make_field(self, img: Image.Image, line: OCRLine, value: object) -> ExtractedField:
        return ExtractedField(
            value=value,
            supported=True,
            evidence=SourceEvidence(
                text=line.text,
                bbox=line.bbox,
                crop_base64=_crop_to_base64(img, line.bbox),
            ),
        )

    def _match_vendor(self, img: Image.Image, lines: list[OCRLine]) -> ExtractedField:
        pattern = re.compile(r"(?:Vendor|From|Supplier)\s*[:\-]\s*(.+?)(?:\s+(?:Inv|Invoice|Bill)\b|$)", re.I)
        for line in lines:
            m = pattern.search(line.text)
            if m:
                val = m.group(1).strip()
                if val:
                    return self._make_field(img, line, val)
        return ExtractedField(value=None, supported=False)

    def _match_line_items(self, img: Image.Image, lines: list[OCRLine]) -> list[dict]:
        pattern = re.compile(
            r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-]{2,}?)\s+(?:\|\s*Qty:\s*|\s*)(?P<qty>\d+)\s+(?:\|\s*)?\$?(?P<unit>\d+(?:\.\d{1,2})?)\s+(?:\|\s*)?\$?(?P<line>\d+(?:\.\d{1,2})?)$",
            re.I,
        )
        items: list[dict] = []
        for line in lines:
            m = pattern.match(line.text.strip())
            if not m:
                continue
            desc = m.group("desc").strip()
            if desc.lower() in {"description", "item", "line description"}:
                continue
            items.append(
                {
                    "description": desc,
                    "quantity": int(m.group("qty")),
                    "unit_price": float(m.group("unit")),
                    "line_total": float(m.group("line")),
                    "source_text": line.text,
                    "crop_base64": _crop_to_base64(img, line.bbox),
                }
            )
        return items

    def _match_invoice_number(self, img: Image.Image, lines: list[OCRLine]) -> ExtractedField:
        pattern = re.compile(
            r"(?:Invoice\s*#|Invoice\s*Number|Inv\s*No|Bill\s*No)\s*[:\-]\s*([A-Z0-9\-]+)",
            re.I,
        )
        for line in lines:
            m = pattern.search(line.text)
            if m:
                return self._make_field(img, line, m.group(1).strip())
        return ExtractedField(value=None, supported=False)

    def _match_line_items(self, img: Image.Image, lines: list[OCRLine]) -> list[dict]:
        pattern = re.compile(
            r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-]{2,}?)\s+(?:\|\s*Qty:\s*|\s*)(?P<qty>\d+)\s+(?:\|\s*)?\$?(?P<unit>\d+(?:\.\d{1,2})?)\s+(?:\|\s*)?\$?(?P<line>\d+(?:\.\d{1,2})?)$",
            re.I,
        )
        items: list[dict] = []
        for line in lines:
            m = pattern.match(line.text.strip())
            if not m:
                continue
            desc = m.group("desc").strip()
            if desc.lower() in {"description", "item", "line description"}:
                continue
            items.append(
                {
                    "description": desc,
                    "quantity": int(m.group("qty")),
                    "unit_price": float(m.group("unit")),
                    "line_total": float(m.group("line")),
                    "source_text": line.text,
                    "crop_base64": _crop_to_base64(img, line.bbox),
                }
            )
        return items

    def _match_total_quantity(self, img: Image.Image, lines: list[OCRLine]) -> ExtractedField:
        pattern = re.compile(
            r"(?:Total\s*Quantity|Total\s*Qty|Total\s*Units|Items\s*Count)\s*[:\-]\s*(\d+)",
            re.I,
        )
        for line in lines:
            m = pattern.search(line.text)
            if m:
                return self._make_field(img, line, int(m.group(1)))
        return ExtractedField(value=None, supported=False)

    def _match_line_items(self, img: Image.Image, lines: list[OCRLine]) -> list[dict]:
        pattern = re.compile(
            r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-]{2,}?)\s+(?:\|\s*Qty:\s*|\s*)(?P<qty>\d+)\s+(?:\|\s*)?\$?(?P<unit>\d+(?:\.\d{1,2})?)\s+(?:\|\s*)?\$?(?P<line>\d+(?:\.\d{1,2})?)$",
            re.I,
        )
        items: list[dict] = []
        for line in lines:
            m = pattern.match(line.text.strip())
            if not m:
                continue
            desc = m.group("desc").strip()
            if desc.lower() in {"description", "item", "line description"}:
                continue
            items.append(
                {
                    "description": desc,
                    "quantity": int(m.group("qty")),
                    "unit_price": float(m.group("unit")),
                    "line_total": float(m.group("line")),
                    "source_text": line.text,
                    "crop_base64": _crop_to_base64(img, line.bbox),
                }
            )
        return items

    def _match_total(self, img: Image.Image, lines: list[OCRLine]) -> ExtractedField:
        pattern = re.compile(
            r"(?:Grand\s*Total|Amount\s*Due|Payable|(?<!Line\s)(?<!Sub)Total)\s*[:\-]\s*\$?\s*([\d,]+(?:\.\d{1,2})?)",
            re.I,
        )
        for line in lines:
            if "quantity" in line.text.lower() or "qty" in line.text.lower() or "units" in line.text.lower():
                continue
            m = pattern.search(line.text)
            if m:
                val = float(m.group(1).replace(",", ""))
                return self._make_field(img, line, val)
        return ExtractedField(value=None, supported=False)

    def _match_line_items(self, img: Image.Image, lines: list[OCRLine]) -> list[dict]:
        pattern = re.compile(
            r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-]{2,}?)\s+(?:\|\s*Qty:\s*|\s*)(?P<qty>\d+)\s+(?:\|\s*)?\$?(?P<unit>\d+(?:\.\d{1,2})?)\s+(?:\|\s*)?\$?(?P<line>\d+(?:\.\d{1,2})?)$",
            re.I,
        )
        items: list[dict] = []
        for line in lines:
            m = pattern.match(line.text.strip())
            if not m:
                continue
            desc = m.group("desc").strip()
            if desc.lower() in {"description", "item", "line description"}:
                continue
            items.append(
                {
                    "description": desc,
                    "quantity": int(m.group("qty")),
                    "unit_price": float(m.group("unit")),
                    "line_total": float(m.group("line")),
                    "source_text": line.text,
                    "crop_base64": _crop_to_base64(img, line.bbox),
                }
            )
        return items


class GeminiVLMExtractor:
    """Live Vision-Language Model extractor using Gemini REST API when GEMINI_API_KEY is set."""

    name = "vlm-gemini"

    def __init__(self, api_key: str | None = None, model: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self.model = model
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY or GOOGLE_API_KEY is required for GeminiVLMExtractor.")

    def extract(self, image_path: Path) -> ExtractedInvoice:
        start = time.perf_counter()
        raw_bytes = image_path.read_bytes()
        b64_img = base64.b64encode(raw_bytes).decode("ascii")

        prompt = (
            "Extract the following fields from this invoice image and return ONLY valid JSON:\n"
            '{"vendor": str, "invoice_number": str, "total_quantity": int, "total": float, '
            '"evidence": {"vendor": str, "invoice_number": str, "total_quantity": str, "total": str}}\n'
            "In evidence, include the exact text snippet from the invoice supporting each value."
        )
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": "image/png", "data": b64_img}},
                    ]
                }
            ],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))

        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        ev = parsed.get("evidence", {})

        # Attach OCR crops where text matches, if available
        img, lines = extract_ocr_lines(image_path)

        def _build_field(key: str, val: object) -> ExtractedField:
            snippet = str(ev.get(key) or (val if val is not None else ""))
            matched_line = next((ln for ln in lines if snippet and snippet.lower() in ln.text.lower()), None)
            if matched_line:
                return ExtractedField(
                    value=val,
                    supported=val is not None,
                    evidence=SourceEvidence(
                        text=matched_line.text,
                        bbox=matched_line.bbox,
                        crop_base64=_crop_to_base64(img, matched_line.bbox),
                    ),
                )
            return ExtractedField(
                value=val,
                supported=bool(val is not None and snippet),
                evidence=SourceEvidence(text=snippet),
            )

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return ExtractedInvoice(
            extractor=self.name,
            vendor=_build_field("vendor", parsed.get("vendor")),
            invoice_number=_build_field("invoice_number", parsed.get("invoice_number")),
            total_quantity=_build_field("total_quantity", parsed.get("total_quantity")),
            total=_build_field("total", parsed.get("total")),
            processing_time_ms=elapsed_ms,
            is_simulated=False,
        )


class SimulatedVLMExtractor:
    """
    Offline simulated VLM baseline for comparison when no live VLM API key is configured.
    All outputs are explicitly marked is_simulated=True.
    """

    name = "vlm-simulated"

    def __init__(self) -> None:
        self._ocr = OCRRulesExtractor()

    def extract(self, image_path: Path) -> ExtractedInvoice:
        start = time.perf_counter()
        ocr_res = self._ocr.extract(image_path)
        # Simulated VLM adds a realistic latency overhead (~420ms simulated) and marks is_simulated=True
        elapsed_ms = round(ocr_res.processing_time_ms + 420.0, 2)
        return ExtractedInvoice(
            extractor=self.name,
            vendor=ocr_res.vendor,
            invoice_number=ocr_res.invoice_number,
            total_quantity=ocr_res.total_quantity,
            total=ocr_res.total,
            line_items=ocr_res.line_items,
            processing_time_ms=elapsed_ms,
            is_simulated=True,
        )
