import csv
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from pydantic import BaseModel
from rapidfuzz import fuzz

AMOUNT_TOLERANCE = 1.0  # INR rounding tolerance
FUZZY_THRESHOLD = 75.0  # Minimum RapidFuzz ratio (0-100)
DATE_TOLERANCE_DAYS = 15


class ReconciliationMatchOut(BaseModel):
    books_invoice_id: int | None = None
    gstr2b_invoice_id: int | None = None
    match_status: str  # EXACT_MATCH | FUZZY_MATCH | VALUE_MISMATCH | MISSING_IN_2B | MISSING_IN_BOOKS
    matching_basis: str
    discrepancy_details: dict[str, Any] = {}
    recommended_action: str


def normalize_inv_no(inv_no: str | None) -> str:
    if not inv_no:
        return ""
    return re.sub(r"[^A-Z0-9]", "", inv_no.upper())


def _days_apart(d1: str | None, d2: str | None) -> int | None:
    if not d1 or not d2:
        return None
    try:
        dt1 = datetime.strptime(d1.strip(), "%Y-%m-%d")
        dt2 = datetime.strptime(d2.strip(), "%Y-%m-%d")
        return abs((dt1 - dt2).days)
    except ValueError:
        return None


def _compute_field_diffs(book: dict[str, Any], g2b: dict[str, Any]) -> dict[str, Any]:
    diffs: dict[str, Any] = {}
    for field in ("taxable_value", "cgst", "sgst", "igst", "invoice_total"):
        b_val = round(float(book.get(field) or 0.0), 2)
        g_val = round(float(g2b.get(field) or 0.0), 2)
        delta = round(b_val - g_val, 2)
        if abs(delta) > AMOUNT_TOLERANCE:
            diffs[field] = {"books": b_val, "gstr2b": g_val, "diff": delta}

    if (book.get("invoice_number") or "").strip() != (g2b.get("invoice_number") or "").strip():
        diffs["invoice_number"] = {
            "books": book.get("invoice_number"),
            "gstr2b": g2b.get("invoice_number"),
        }

    days = _days_apart(book.get("invoice_date"), g2b.get("invoice_date"))
    if days is not None and days > 0:
        diffs["invoice_date"] = {
            "books": book.get("invoice_date"),
            "gstr2b": g2b.get("invoice_date"),
            "days_apart": days,
        }
    return diffs


def reconcile_invoices(
    books_invoices: list[dict[str, Any]],
    gstr2b_invoices: list[dict[str, Any]],
) -> list[ReconciliationMatchOut]:
    """
    Reconcile purchase register (BOOKS) against GSTR-2B export.
    Each dict should include `id`, `supplier_gstin`, `invoice_number`, `invoice_date`,
    `taxable_value`, `cgst`, `sgst`, `igst`, `invoice_total`.
    """
    results: list[ReconciliationMatchOut] = []
    matched_book_ids: set[int] = set()
    matched_g2b_ids: set[int] = set()

    # Index GSTR-2B by (supplier_gstin, invoice_number_norm) for O(1) exact lookup
    g2b_by_exact: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for g in gstr2b_invoices:
        key = (
            (g.get("supplier_gstin") or "").strip().upper(),
            g.get("invoice_number_norm") or normalize_inv_no(g.get("invoice_number")),
        )
        g2b_by_exact.setdefault(key, []).append(g)

    # --- PASS 1: EXACT IDENTIFIER MATCH ---
    for b in books_invoices:
        b_id = b["id"]
        key = (
            (b.get("supplier_gstin") or "").strip().upper(),
            b.get("invoice_number_norm") or normalize_inv_no(b.get("invoice_number")),
        )
        candidates = [c for c in g2b_by_exact.get(key, []) if c["id"] not in matched_g2b_ids]
        if not candidates:
            continue

        g = candidates[0]
        matched_book_ids.add(b_id)
        matched_g2b_ids.add(g["id"])

        diffs = _compute_field_diffs(b, g)
        amount_diffs = {k: v for k, v in diffs.items() if k in ("taxable_value", "cgst", "sgst", "igst", "invoice_total")}

        if not amount_diffs:
            results.append(
                ReconciliationMatchOut(
                    books_invoice_id=b_id,
                    gstr2b_invoice_id=g["id"],
                    match_status="EXACT_MATCH",
                    matching_basis="GSTIN + NORM_INV_NO + TOTAL",
                    discrepancy_details=diffs,
                    recommended_action="ACCEPT_ITC",
                )
            )
        else:
            results.append(
                ReconciliationMatchOut(
                    books_invoice_id=b_id,
                    gstr2b_invoice_id=g["id"],
                    match_status="VALUE_MISMATCH",
                    matching_basis="GSTIN + NORM_INV_NO (AMOUNT DIFF)",
                    discrepancy_details=diffs,
                    recommended_action="KEEP_PENDING_AND_VERIFY",
                )
            )

    # --- PASS 2: FUZZY FALLBACK MATCH (SAME SUPPLIER GSTIN) ---
    unmatched_books = [b for b in books_invoices if b["id"] not in matched_book_ids]
    unmatched_g2b = [g for g in gstr2b_invoices if g["id"] not in matched_g2b_ids]

    for b in unmatched_books:
        b_gstin = (b.get("supplier_gstin") or "").strip().upper()
        b_norm = b.get("invoice_number_norm") or normalize_inv_no(b.get("invoice_number"))
        if not b_gstin or not b_norm:
            continue

        best_candidate = None
        best_score = 0.0

        for g in unmatched_g2b:
            if g["id"] in matched_g2b_ids:
                continue
            g_gstin = (g.get("supplier_gstin") or "").strip().upper()
            if g_gstin != b_gstin:
                continue

            days = _days_apart(b.get("invoice_date"), g.get("invoice_date"))
            if days is not None and days > DATE_TOLERANCE_DAYS:
                continue

            g_norm = g.get("invoice_number_norm") or normalize_inv_no(g.get("invoice_number"))
            score = fuzz.ratio(b_norm, g_norm)
            if score >= FUZZY_THRESHOLD and score > best_score:
                best_score = score
                best_candidate = g

        if best_candidate is not None:
            matched_book_ids.add(b["id"])
            matched_g2b_ids.add(best_candidate["id"])
            diffs = _compute_field_diffs(b, best_candidate)
            amount_diffs = {k: v for k, v in diffs.items() if k in ("taxable_value", "cgst", "sgst", "igst", "invoice_total")}

            status = "FUZZY_MATCH" if not amount_diffs else "VALUE_MISMATCH"
            action = "REVIEW_AND_ACCEPT" if status == "FUZZY_MATCH" else "KEEP_PENDING_AND_VERIFY"

            results.append(
                ReconciliationMatchOut(
                    books_invoice_id=b["id"],
                    gstr2b_invoice_id=best_candidate["id"],
                    match_status=status,
                    matching_basis=f"GSTIN + FUZZY_INV_NO ({best_score:.0f}%)",
                    discrepancy_details=diffs,
                    recommended_action=action,
                )
            )

    # --- PASS 3: UNMATCHED EXCEPTIONS ---
    for b in books_invoices:
        if b["id"] not in matched_book_ids:
            results.append(
                ReconciliationMatchOut(
                    books_invoice_id=b["id"],
                    gstr2b_invoice_id=None,
                    match_status="MISSING_IN_2B",
                    matching_basis="UNMATCHED_BOOKS_RECORD",
                    discrepancy_details={
                        "reason": "Invoice recorded in books but not found in GSTR-2B.",
                        "invoice_number": b.get("invoice_number"),
                        "invoice_total": b.get("invoice_total"),
                    },
                    recommended_action="FOLLOW_UP_WITH_SUPPLIER",
                )
            )

    for g in gstr2b_invoices:
        if g["id"] not in matched_g2b_ids:
            results.append(
                ReconciliationMatchOut(
                    books_invoice_id=None,
                    gstr2b_invoice_id=g["id"],
                    match_status="MISSING_IN_BOOKS",
                    matching_basis="UNMATCHED_GSTR2B_RECORD",
                    discrepancy_details={
                        "reason": "Invoice appears in GSTR-2B but is missing from purchase register.",
                        "invoice_number": g.get("invoice_number"),
                        "invoice_total": g.get("invoice_total"),
                    },
                    recommended_action="VERIFY_AND_BOOK_OR_REJECT",
                )
            )

    return results


if __name__ == "__main__":
    # Smoke test against synthetic dataset
    gt_path = Path("data/sample_dataset/ground_truth.json")
    csv_path = Path("data/sample_dataset/gstr2b_nov2026.csv")

    books = json.loads(gt_path.read_text(encoding="utf-8"))
    gstr2b = []
    with open(csv_path, "r", encoding="utf-8") as f:
        for idx, row in enumerate(csv.DictReader(f), start=1):
            row["id"] = idx
            gstr2b.append(row)

    matches = reconcile_invoices(books, gstr2b)
    counts: dict[str, int] = {}
    for m in matches:
        counts[m.match_status] = counts.get(m.match_status, 0) + 1

    print("=== Reconciliation Summary ===")
    for status, cnt in sorted(counts.items()):
        print(f"  {status}: {cnt}")

    print("\n=== Sample Discrepancies ===")
    for m in matches:
        if m.match_status != "EXACT_MATCH":
            print(f"  [{m.match_status}] Book#{m.books_invoice_id} <-> 2B#{m.gstr2b_invoice_id} | {m.matching_basis}")
            if m.discrepancy_details:
                print(f"     Diff: {m.discrepancy_details}")