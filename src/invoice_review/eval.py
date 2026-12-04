from __future__ import annotations

import argparse
import os
from pathlib import Path

from invoice_review.extractors import (
    GeminiVLMExtractor,
    InvoiceExtractor,
    OCRRulesExtractor,
    SimulatedVLMExtractor,
)
from invoice_review.reconciler import reconcile_invoice
from invoice_review.synthetic import generate_held_out_dataset


def evaluate_extractor(extractor: InvoiceExtractor, cases_dir: Path) -> dict:
    cases = generate_held_out_dataset(cases_dir)
    total_fields = 0
    correct_fields = 0
    expected_discrepancy_cases = 0
    missed_discrepancies = 0
    latencies: list[float] = []
    is_simulated = False
    per_case: list[dict] = []

    for case in cases:
        extracted = extractor.extract(Path(case.image_path))
        is_simulated = is_simulated or extracted.is_simulated
        latencies.append(extracted.processing_time_ms)
        recon = reconcile_invoice(extracted, case.po)

        gt = case.ground_truth
        checks = {
            "vendor": str(extracted.vendor.value or "").strip().lower() == gt.vendor.strip().lower(),
            "invoice_number": str(extracted.invoice_number.value or "").strip() == gt.invoice_number,
            "total_quantity": extracted.total_quantity.value == gt.total_quantity,
            "total": extracted.total.value is not None and abs(float(extracted.total.value) - gt.total) <= 0.01,
        }
        total_fields += len(checks)
        correct_fields += sum(1 for ok in checks.values() if ok)

        if gt.expected_discrepancy:
            expected_discrepancy_cases += 1
            detected_fields = {d.field for d in recon.discrepancies}
            # A discrepancy is missed if the case wasn't flagged or any expected discrepancy field was missed
            if not recon.needs_review or not set(gt.discrepancy_fields).issubset(detected_fields):
                missed_discrepancies += 1

        per_case.append(
            {
                "case_id": case.case_id,
                "layout": case.layout,
                "correct_fields": sum(1 for ok in checks.values() if ok),
                "total_fields": len(checks),
                "expected_discrepancy": gt.expected_discrepancy,
                "flagged_needs_review": recon.needs_review,
                "processing_time_ms": extracted.processing_time_ms,
            }
        )

    avg_ms = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
    accuracy = round((correct_fields / total_fields) * 100, 1) if total_fields else 0.0
    return {
        "extractor": extractor.name,
        "is_simulated": is_simulated,
        "cases": len(cases),
        "correct_fields": correct_fields,
        "total_fields": total_fields,
        "field_accuracy_pct": accuracy,
        "expected_discrepancy_cases": expected_discrepancy_cases,
        "missed_discrepancies": missed_discrepancies,
        "avg_processing_time_ms": avg_ms,
        "per_case": per_case,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate OCR+rules vs VLM on held-out synthetic invoice layouts.")
    parser.add_argument(
        "--vlm",
        choices=["none", "simulated", "gemini"],
        default="simulated",
        help="Which VLM comparator to run alongside OCR+rules (default: simulated).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data/generated/holdout"),
        help="Directory to write held-out synthetic invoice images.",
    )
    args = parser.parse_args()

    results = [evaluate_extractor(OCRRulesExtractor(), args.data_dir)]

    if args.vlm == "gemini":
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            print("Note: GEMINI_API_KEY not set; skipping live Gemini VLM evaluation.")
        else:
            results.append(evaluate_extractor(GeminiVLMExtractor(), args.data_dir))
    elif args.vlm == "simulated":
        results.append(evaluate_extractor(SimulatedVLMExtractor(), args.data_dir))

    print("\n=== Held-Out Layout Evaluation ===")
    for res in results:
        tag = "[SIMULATED / MOCK]" if res["is_simulated"] else "[MEASURED]"
        print(
            f"{tag} {res['extractor']}: "
            f"field_accuracy={res['field_accuracy_pct']}% ({res['correct_fields']}/{res['total_fields']}), "
            f"missed_discrepancies={res['missed_discrepancies']}/{res['expected_discrepancy_cases']}, "
            f"avg_time={res['avg_processing_time_ms']} ms"
        )


if __name__ == "__main__":
    main()
