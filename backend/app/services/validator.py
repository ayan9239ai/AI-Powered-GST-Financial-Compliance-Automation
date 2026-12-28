import json
import re
from datetime import datetime
from typing import Any
from pydantic import BaseModel

RULE_VERSION = "v1.0-gst2026"
GSTIN_REGEX = re.compile(r"^[0-3][0-9][A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
VALID_GST_SLABS = {0.0, 0.25, 3.0, 5.0, 12.0, 18.0, 28.0, 40.0}
AMOUNT_TOLERANCE = 1.0  # INR rounding tolerance


class ValidationIssueOut(BaseModel):
    rule_id: str
    rule_version: str = RULE_VERSION
    severity: str  # 'ERROR' | 'WARNING'
    message: str
    observed_values: dict[str, Any]


def compute_gstin_checksum(gstin14: str) -> str:
    total = 0
    for i, ch in enumerate(gstin14):
        val = GSTIN_CHARS.index(ch)
        prod = val * (2 if i % 2 == 1 else 1)
        total += (prod // 36) + (prod % 36)
    rem = (36 - (total % 36)) % 36
    return GSTIN_CHARS[rem]


def validate_invoice(
    invoice: dict[str, Any],
    buyer_state_code: str,
    return_period: str | None = None,
    existing_keys: set[tuple[str, str]] | None = None,
) -> list[ValidationIssueOut]:
    """
    Run deterministic, versioned GST & arithmetic validation rules on a single invoice dict.
    `existing_keys` is a set of (supplier_gstin, invoice_number_norm) already seen in this batch.
    """
    issues: list[ValidationIssueOut] = []

    gstin = (invoice.get("supplier_gstin") or "").strip().upper()
    inv_no = (invoice.get("invoice_number") or "").strip()
    inv_no_norm = (invoice.get("invoice_number_norm") or re.sub(r"[^A-Z0-9]", "", inv_no.upper()))
    inv_date = (invoice.get("invoice_date") or "").strip()
    taxable = invoice.get("taxable_value")
    cgst = float(invoice.get("cgst") or 0.0)
    sgst = float(invoice.get("sgst") or 0.0)
    igst = float(invoice.get("igst") or 0.0)
    total = invoice.get("invoice_total")
    confidence = invoice.get("extraction_confidence")

    # 1. Required Fields
    missing = [
        k for k in ("supplier_gstin", "invoice_number", "invoice_date", "taxable_value", "invoice_total")
        if invoice.get(k) in (None, "")
    ]
    if missing:
        issues.append(
            ValidationIssueOut(
                rule_id="REQUIRED_FIELDS",
                severity="ERROR",
                message=f"Missing required invoice fields: {', '.join(missing)}",
                observed_values={"missing_fields": missing},
            )
        )

    # 2. GSTIN Format & Mod-36 Checksum (two-stage)
    if gstin:
        if not GSTIN_REGEX.match(gstin):
            issues.append(
                ValidationIssueOut(
                    rule_id="GSTIN_FORMAT",
                    severity="ERROR",
                    message=f"Supplier GSTIN '{gstin}' does not match 15-character GSTIN format.",
                    observed_values={"supplier_gstin": gstin},
                )
            )
        else:
            expected_check = compute_gstin_checksum(gstin[:14])
            if gstin[14] != expected_check:
                issues.append(
                    ValidationIssueOut(
                        rule_id="GSTIN_CHECKSUM",
                        severity="ERROR",
                        message=f"Supplier GSTIN checksum failed (found '{gstin[14]}', expected '{expected_check}').",
                        observed_values={
                            "supplier_gstin": gstin,
                            "found_check_digit": gstin[14],
                            "expected_check_digit": expected_check,
                        },
                    )
                )

    # 3. Date Format & Period Check
    if inv_date:
        try:
            dt = datetime.strptime(inv_date, "%Y-%m-%d")
            if return_period and dt.strftime("%Y-%m") != return_period:
                issues.append(
                    ValidationIssueOut(
                        rule_id="PERIOD_MISMATCH",
                        severity="WARNING",
                        message=f"Invoice date {inv_date} falls outside selected period {return_period}.",
                        observed_values={"invoice_date": inv_date, "return_period": return_period},
                    )
                )
        except ValueError:
            issues.append(
                ValidationIssueOut(
                    rule_id="DATE_FORMAT",
                    severity="ERROR",
                    message=f"Invalid date format '{inv_date}'; expected YYYY-MM-DD.",
                    observed_values={"invoice_date": inv_date},
                )
            )

    # 4. Tax Split & State Logic
    if igst > 0 and (cgst > 0 or sgst > 0):
        issues.append(
            ValidationIssueOut(
                rule_id="TAX_SPLIT_CONFLICT",
                severity="ERROR",
                message="Invoice cannot charge both IGST and CGST/SGST simultaneously.",
                observed_values={"cgst": cgst, "sgst": sgst, "igst": igst},
            )
        )

    if abs(cgst - sgst) > 0.05:
        issues.append(
            ValidationIssueOut(
                rule_id="CGST_SGST_UNEQUAL",
                severity="ERROR",
                message=f"CGST ({cgst:.2f}) and SGST ({sgst:.2f}) must be equal.",
                observed_values={"cgst": cgst, "sgst": sgst},
            )
        )

    if len(gstin) >= 2 and gstin[:2].isdigit():
        supplier_state = gstin[:2]
        if supplier_state == buyer_state_code and igst > 0:
            issues.append(
                ValidationIssueOut(
                    rule_id="STATE_TAX_MISMATCH",
                    severity="WARNING",
                    message=f"Intra-state supply (state {supplier_state}) charged IGST instead of CGST+SGST.",
                    observed_values={"supplier_state": supplier_state, "buyer_state": buyer_state_code, "igst": igst},
                )
            )
        elif supplier_state != buyer_state_code and (cgst > 0 or sgst > 0):
            issues.append(
                ValidationIssueOut(
                    rule_id="STATE_TAX_MISMATCH",
                    severity="WARNING",
                    message=f"Inter-state supply ({supplier_state} -> {buyer_state_code}) charged CGST/SGST instead of IGST.",
                    observed_values={"supplier_state": supplier_state, "buyer_state": buyer_state_code, "cgst": cgst, "sgst": sgst},
                )
            )

    # 5. Arithmetic Total & Effective Tax Rate Check
    if taxable is not None and total is not None:
        total_tax = round(cgst + sgst + igst, 2)
        expected_total = round(float(taxable) + total_tax, 2)
        diff = round(float(total) - expected_total, 2)
        if abs(diff) > AMOUNT_TOLERANCE:
            issues.append(
                ValidationIssueOut(
                    rule_id="ARITHMETIC_TOTAL",
                    severity="ERROR",
                    message=f"Invoice total ({total:.2f}) does not match Taxable + Tax ({expected_total:.2f}); diff = {diff:+.2f}.",
                    observed_values={
                        "taxable_value": taxable,
                        "total_tax": total_tax,
                        "expected_total": expected_total,
                        "observed_total": total,
                        "difference": diff,
                    },
                )
            )

        if float(taxable) > 0:
            effective_rate = round((total_tax / float(taxable)) * 100, 2)
            nearest_slab = min(VALID_GST_SLABS, key=lambda s: abs(s - effective_rate))
            if abs(effective_rate - nearest_slab) > 0.5:
                issues.append(
                    ValidationIssueOut(
                        rule_id="NON_STANDARD_RATE",
                        severity="WARNING",
                        message=f"Effective GST rate ({effective_rate}%) does not match standard GST slabs.",
                        observed_values={"effective_rate_pct": effective_rate, "nearest_slab_pct": nearest_slab},
                    )
                )

    # 6. Duplicate Detection
    if existing_keys is not None and gstin and inv_no_norm:
        key = (gstin, inv_no_norm)
        if key in existing_keys:
            issues.append(
                ValidationIssueOut(
                    rule_id="DUPLICATE_INVOICE",
                    severity="ERROR",
                    message=f"Duplicate invoice detected for supplier {gstin} and invoice '{inv_no}'.",
                    observed_values={"supplier_gstin": gstin, "invoice_number": inv_no, "invoice_number_norm": inv_no_norm},
                )
            )
        else:
            existing_keys.add(key)

    # 7. Extraction Confidence Gate
    if confidence is not None and float(confidence) < 0.85:
        issues.append(
            ValidationIssueOut(
                rule_id="LOW_CONFIDENCE",
                severity="WARNING",
                message=f"Extraction confidence ({confidence:.2f}) is below 0.85 threshold; manual review recommended.",
                observed_values={"extraction_confidence": confidence},
            )
        )

    return issues


if __name__ == "__main__":
    # Smoke test against ground_truth.json (checks valid, duplicate, and invalid GSTIN)
    from pathlib import Path

    gt = json.loads(Path("data/sample_dataset/ground_truth.json").read_text(encoding="utf-8"))
    seen: set[tuple[str, str]] = set()

    # Test first invoice, a simulated duplicate of it, and the INVALID_GSTIN invoice
    invalid_inv = next(x for x in gt if x["scenario"] == "INVALID_GSTIN")
    test_cases = [
        ("Valid Invoice", gt[0]),
        ("Duplicate Invoice", gt[0]),
        ("Invalid GSTIN Invoice", invalid_inv),
    ]

    for label, inv in test_cases:
        found = validate_invoice(inv, buyer_state_code="19", return_period="2026-11", existing_keys=seen)
        print(f"\n--- {label} ({inv['invoice_number']}) -> {len(found)} issue(s) ---")
        for iss in found:
            print(f"  [{iss.severity}] {iss.rule_id}: {iss.message}")