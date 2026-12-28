import csv
import json
import time
from pathlib import Path

from backend.app.services.extractor import extract_invoice
from backend.app.services.reconciler import reconcile_invoices
from backend.app.services.validator import validate_invoice

DATA_DIR = Path("data/sample_dataset")
INV_DIR = DATA_DIR / "invoices"
GT_PATH = DATA_DIR / "ground_truth.json"
GSTR2B_PATH = DATA_DIR / "gstr2b_nov2026.csv"
REPORT_OUT = Path("eval/eval_results.json")

EVAL_FIELDS = [
    "supplier_gstin",
    "invoice_number",
    "invoice_date",
    "taxable_value",
    "cgst",
    "sgst",
    "igst",
    "invoice_total",
]


def _fields_match(field: str, expected, observed) -> bool:
    if field in ("taxable_value", "cgst", "sgst", "igst", "invoice_total"):
        return abs(float(expected or 0.0) - float(observed or 0.0)) <= 0.05
    return str(expected or "").strip().upper() == str(observed or "").strip().upper()


def run_evaluation():
    gt_records = json.loads(GT_PATH.read_text(encoding="utf-8"))

    extracted_books = []
    field_correct = 0
    field_total = 0
    native_count = 0
    vision_count = 0
    latencies_ms = []
    extraction_failures = []

    print(f"Running extraction eval on {len(gt_records)} ground-truth invoices...")
    for idx, gt in enumerate(gt_records, start=1):
        fpath = INV_DIR / gt["filename"]
        t0 = time.perf_counter()
        res = extract_invoice(fpath)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        latencies_ms.append(elapsed_ms)

        if res.extraction_method == "NATIVE_PDF":
            native_count += 1
        else:
            vision_count += 1

        inv_dict = res.invoice.model_dump()
        inv_dict["id"] = idx
        inv_dict["invoice_number_norm"] = res.invoice_number_norm
        extracted_books.append(inv_dict)

        for field in EVAL_FIELDS:
            field_total += 1
            if _fields_match(field, gt.get(field), inv_dict.get(field)):
                field_correct += 1
            else:
                extraction_failures.append(
                    {
                        "filename": gt["filename"],
                        "method": res.extraction_method,
                        "field": field,
                        "expected": gt.get(field),
                        "observed": inv_dict.get(field),
                    }
                )

    # Validation check (verify INVALID_GSTIN is caught)
    seen_keys: set[tuple[str, str]] = set()
    gstin_errors_caught = 0
    for inv in extracted_books:
        issues = validate_invoice(inv, buyer_state_code="19", return_period="2026-11", existing_keys=seen_keys)
        if any(i.rule_id == "GSTIN_CHECKSUM" for i in issues):
            gstin_errors_caught += 1

    # Reconciliation check against GSTR-2B
    g2b_rows = []
    with open(GSTR2B_PATH, "r", encoding="utf-8") as f:
        for idx, row in enumerate(csv.DictReader(f), start=1):
            row["id"] = idx
            g2b_rows.append(row)

    matches = reconcile_invoices(extracted_books, g2b_rows)
    match_by_book_id = {m.books_invoice_id: m.match_status for m in matches if m.books_invoice_id}

    expected_map = {
        "EXACT_MATCH": "EXACT_MATCH",
        "DUPLICATE": "EXACT_MATCH",
        "FUZZY_MATCH": "FUZZY_MATCH",
        "VALUE_MISMATCH": "VALUE_MISMATCH",
        "MISSING_IN_2B": "MISSING_IN_2B",
        "INVALID_GSTIN": "MISSING_IN_2B",
    }

    recon_correct = 0
    tp_discrepancy = fp_discrepancy = fn_discrepancy = 0
    recon_failures = []

    for idx, gt in enumerate(gt_records, start=1):
        exp_status = expected_map[gt["scenario"]]
        obs_status = match_by_book_id.get(idx, "NONE")
        if obs_status == exp_status:
            recon_correct += 1
        else:
            recon_failures.append(
                {"invoice": gt["invoice_number"], "expected": exp_status, "observed": obs_status}
            )

        is_exp_disc = exp_status != "EXACT_MATCH"
        is_obs_disc = obs_status != "EXACT_MATCH"
        if is_exp_disc and is_obs_disc:
            tp_discrepancy += 1
        elif not is_exp_disc and is_obs_disc:
            fp_discrepancy += 1
        elif is_exp_disc and not is_obs_disc:
            fn_discrepancy += 1

    precision = tp_discrepancy / (tp_discrepancy + fp_discrepancy) if (tp_discrepancy + fp_discrepancy) else 0.0
    recall = tp_discrepancy / (tp_discrepancy + fn_discrepancy) if (tp_discrepancy + fn_discrepancy) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    summary = {
        "total_invoices_evaluated": len(gt_records),
        "native_pdf_routed": native_count,
        "gemini_vision_routed": vision_count,
        "llm_call_avoidance_pct": round((native_count / len(gt_records)) * 100, 2),
        "field_extraction_accuracy_pct": round((field_correct / field_total) * 100, 2),
        "avg_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 2),
        "gstin_checksum_errors_caught": gstin_errors_caught,
        "reconciliation_exact_status_accuracy_pct": round((recon_correct / len(gt_records)) * 100, 2),
        "discrepancy_precision": round(precision, 4),
        "discrepancy_recall": round(recall, 4),
        "discrepancy_f1": round(f1, 4),
        "extraction_failures": extraction_failures,
        "reconciliation_failures": recon_failures,
    }

    REPORT_OUT.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== EVALUATION SUMMARY ===")
    print(json.dumps(summary, indent=2))
    print(f"\nSaved full results to {REPORT_OUT}")


if __name__ == "__main__":
    run_evaluation()