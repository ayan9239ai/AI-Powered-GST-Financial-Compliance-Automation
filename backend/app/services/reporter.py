import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from backend.app.db.database import get_connection

EXPORT_DIR = Path("backend/storage/exports")
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def build_period_summary(business_id: int, period: str) -> dict[str, Any]:
    conn = get_connection()
    try:
        biz = conn.execute("SELECT * FROM businesses WHERE id = ?", (business_id,)).fetchone()
        books = conn.execute(
            "SELECT * FROM invoices WHERE business_id = ? AND period = ? AND source = 'BOOKS'",
            (business_id, period),
        ).fetchall()
        g2b = conn.execute(
            "SELECT * FROM invoices WHERE business_id = ? AND period = ? AND source = 'GSTR2B'",
            (business_id, period),
        ).fetchall()
        matches = conn.execute(
            "SELECT * FROM reconciliation_matches WHERE business_id = ? AND period = ?",
            (business_id, period),
        ).fetchall()
        open_issues = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM validation_issues vi
            JOIN invoices i ON vi.invoice_id = i.id
            WHERE i.business_id = ? AND i.period = ? AND vi.resolution_status = 'OPEN'
            """,
            (business_id, period),
        ).fetchone()["cnt"]

        books_by_id = {row["id"]: dict(row) for row in books}
        status_counts: dict[str, int] = {}
        reviewer_counts: dict[str, int] = {}
        eligible_itc = 0.0
        at_risk_itc = 0.0

        for m in matches:
            st = m["match_status"]
            status_counts[st] = status_counts.get(st, 0) + 1
            act = m["reviewer_action"] or "PENDING"
            reviewer_counts[act] = reviewer_counts.get(act, 0) + 1

            b_inv = books_by_id.get(m["books_invoice_id"])
            inv_tax = float(b_inv["total_tax"] or 0.0) if b_inv else 0.0
            if st in ("EXACT_MATCH", "FUZZY_MATCH"):
                eligible_itc += inv_tax
            elif st in ("VALUE_MISMATCH", "MISSING_IN_2B"):
                at_risk_itc += inv_tax

        books_total_taxable = round(sum(float(r["taxable_value"] or 0.0) for r in books), 2)
        books_total_tax = round(sum(float(r["total_tax"] or 0.0) for r in books), 2)
        books_grand_total = round(sum(float(r["invoice_total"] or 0.0) for r in books), 2)
        g2b_grand_total = round(sum(float(r["invoice_total"] or 0.0) for r in g2b), 2)

        return {
            "business_name": biz["legal_name"] if biz else "Unknown",
            "business_gstin": biz["gstin"] if biz else "",
            "period": period,
            "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
            "books_invoice_count": len(books),
            "gstr2b_invoice_count": len(g2b),
            "books_total_taxable": books_total_taxable,
            "books_total_tax": books_total_tax,
            "books_grand_total": books_grand_total,
            "gstr2b_grand_total": g2b_grand_total,
            "eligible_itc": round(eligible_itc, 2),
            "at_risk_itc": round(at_risk_itc, 2),
            "open_validation_issues": open_issues,
            "match_status_counts": status_counts,
            "reviewer_action_counts": reviewer_counts,
            "disclaimer": "Draft reconciliation summary for human/CA review only. Not a certified GST filing.",
        }
    finally:
        conn.close()


def _fetch_export_rows(business_id: int, period: str) -> tuple[list[dict], list[dict], list[dict]]:
    conn = get_connection()
    try:
        match_rows = conn.execute(
            """
            SELECT
                rm.id AS match_id,
                rm.match_status,
                rm.matching_basis,
                rm.reviewer_action,
                rm.reviewer_notes,
                rm.discrepancy_details,
                b.supplier_name AS books_supplier,
                b.supplier_gstin AS books_gstin,
                b.invoice_number AS books_inv_no,
                b.invoice_date AS books_date,
                b.taxable_value AS books_taxable,
                b.total_tax AS books_tax,
                b.invoice_total AS books_total,
                g.supplier_gstin AS g2b_gstin,
                g.invoice_number AS g2b_inv_no,
                g.invoice_date AS g2b_date,
                g.taxable_value AS g2b_taxable,
                g.total_tax AS g2b_tax,
                g.invoice_total AS g2b_total
            FROM reconciliation_matches rm
            LEFT JOIN invoices b ON rm.books_invoice_id = b.id
            LEFT JOIN invoices g ON rm.gstr2b_invoice_id = g.id
            WHERE rm.business_id = ? AND rm.period = ?
            ORDER BY rm.id ASC
            """,
            (business_id, period),
        ).fetchall()

        issue_rows = conn.execute(
            """
            SELECT
                vi.id, vi.invoice_id, i.invoice_number, i.supplier_gstin,
                vi.rule_id, vi.rule_version, vi.severity, vi.message, vi.resolution_status
            FROM validation_issues vi
            JOIN invoices i ON vi.invoice_id = i.id
            WHERE i.business_id = ? AND i.period = ?
            ORDER BY vi.id ASC
            """,
            (business_id, period),
        ).fetchall()

        audit_rows = conn.execute(
            """
            SELECT
                ch.id, ch.invoice_id, i.invoice_number, ch.field_name,
                ch.old_value, ch.new_value, ch.reviewer, ch.changed_at
            FROM correction_history ch
            JOIN invoices i ON ch.invoice_id = i.id
            WHERE i.business_id = ? AND i.period = ?
            ORDER BY ch.changed_at DESC
            """,
            (business_id, period),
        ).fetchall()

        return [dict(r) for r in match_rows], [dict(r) for r in issue_rows], [dict(r) for r in audit_rows]
    finally:
        conn.close()


def generate_export_file(business_id: int, period: str, fmt: str = "xlsx") -> tuple[Path, dict[str, Any]]:
    summary = build_period_summary(business_id, period)
    matches, issues, audits = _fetch_export_rows(business_id, period)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    if fmt.lower() == "csv":
        out_path = EXPORT_DIR / f"gst_reconcile_b{business_id}_{period}_{ts}.csv"
        fieldnames = list(matches[0].keys()) if matches else ["match_id", "match_status"]
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(matches)
    else:
        out_path = EXPORT_DIR / f"gst_reconcile_b{business_id}_{period}_{ts}.xlsx"
        wb = Workbook()

        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)

        def style_sheet(ws, headers: list[str], rows: list[list[Any]]):
            ws.append(headers)
            for col_idx in range(1, len(headers) + 1):
                cell = ws.cell(row=1, column=col_idx)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center")
            for row in rows:
                ws.append(row)
            ws.freeze_panes = "A2"
            for col in ws.columns:
                max_len = max((len(str(c.value or "")) for c in col), default=10)
                ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)

        # Sheet 1: Summary
        ws_sum = wb.active
        ws_sum.title = "Summary"
        sum_rows = [
            ["Business Legal Name", summary["business_name"]],
            ["Business GSTIN", summary["business_gstin"]],
            ["Return Period", summary["period"]],
            ["Generated At (UTC)", summary["generated_at"]],
            ["Books Invoices", summary["books_invoice_count"]],
            ["GSTR-2B Invoices", summary["gstr2b_invoice_count"]],
            ["Books Taxable Value (INR)", summary["books_total_taxable"]],
            ["Books Total Tax (INR)", summary["books_total_tax"]],
            ["Eligible ITC - Matched (INR)", summary["eligible_itc"]],
            ["ITC At Risk - Mismatch/Missing (INR)", summary["at_risk_itc"]],
            ["Open Validation Issues", summary["open_validation_issues"]],
            ["Status Breakdown", json.dumps(summary["match_status_counts"])],
            ["Disclaimer", summary["disclaimer"]],
        ]
        style_sheet(ws_sum, ["Metric", "Value"], sum_rows)

        # Sheet 2: Reconciliation
        ws_rec = wb.create_sheet("Reconciliation")
        rec_headers = [
            "Match ID", "Status", "Basis", "Reviewer Action", "Notes",
            "Books Supplier", "Books GSTIN", "Books Inv No", "Books Date", "Books Total",
            "2B Inv No", "2B Date", "2B Total", "Discrepancy JSON",
        ]
        rec_rows = [
            [
                r["match_id"], r["match_status"], r["matching_basis"], r["reviewer_action"], r["reviewer_notes"],
                r["books_supplier"], r["books_gstin"], r["books_inv_no"], r["books_date"], r["books_total"],
                r["g2b_inv_no"], r["g2b_date"], r["g2b_total"], r["discrepancy_details"],
            ]
            for r in matches
        ]
        style_sheet(ws_rec, rec_headers, rec_rows)

        # Sheet 3: Validation Issues
        ws_val = wb.create_sheet("Validation_Issues")
        val_headers = ["Issue ID", "Invoice ID", "Invoice No", "GSTIN", "Rule ID", "Version", "Severity", "Message", "Status"]
        val_rows = [
            [r["id"], r["invoice_id"], r["invoice_number"], r["supplier_gstin"], r["rule_id"], r["rule_version"], r["severity"], r["message"], r["resolution_status"]]
            for r in issues
        ]
        style_sheet(ws_val, val_headers, val_rows)

        # Sheet 4: Correction Audit
        ws_aud = wb.create_sheet("Correction_Audit")
        aud_headers = ["Log ID", "Invoice ID", "Invoice No", "Field", "Old Value", "New Value", "Reviewer", "Timestamp"]
        aud_rows = [
            [r["id"], r["invoice_id"], r["invoice_number"], r["field_name"], r["old_value"], r["new_value"], r["reviewer"], r["changed_at"]]
            for r in audits
        ]
        style_sheet(ws_aud, aud_headers, aud_rows)

        wb.save(out_path)

    # Save report record in DB
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO reports (business_id, period, summary_json, export_ref) VALUES (?, ?, ?, ?)",
            (business_id, period, json.dumps(summary), str(out_path)),
        )
        conn.commit()
    finally:
        conn.close()

    return out_path, summary