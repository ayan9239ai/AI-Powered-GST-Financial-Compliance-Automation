import csv
import hashlib
import io
import json
import shutil
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.app.db.database import get_connection, init_db
from backend.app.services.extractor import extract_invoice, normalize_invoice_number
from backend.app.services.reconciler import reconcile_invoices
from backend.app.services.reporter import build_period_summary, generate_export_file
from backend.app.services.validator import validate_invoice

UPLOAD_DIR = Path("backend/storage/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="GST AI Reconciliation MVP", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class BusinessCreate(BaseModel):
    legal_name: str
    gstin: str
    state_code: str


class InvoicePatch(BaseModel):
    supplier_name: Optional[str] = None
    supplier_gstin: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    taxable_value: Optional[float] = None
    cgst: Optional[float] = None
    sgst: Optional[float] = None
    igst: Optional[float] = None
    invoice_total: Optional[float] = None
    reviewer: str = "Demo Reviewer"


class MatchActionPatch(BaseModel):
    reviewer_action: str  # PENDING | ACCEPTED | REJECTED | FOLLOW_UP
    reviewer_notes: Optional[str] = ""


@app.on_event("startup")
def on_startup():
    init_db()
    conn = get_connection()
    try:
        existing = conn.execute("SELECT COUNT(*) AS cnt FROM businesses").fetchone()["cnt"]
        if existing == 0:
            conn.execute(
                "INSERT INTO businesses (legal_name, gstin, state_code) VALUES (?, ?, ?)",
                ("Bengal Precision Components Pvt Ltd", "19AABCB1234F1Z5", "19"),
            )
            conn.commit()
    finally:
        conn.close()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run_and_store_validation(conn, business_id: int, period: str, buyer_state_code: str):
    """Re-validate all BOOKS invoices in a workspace/period so duplicate detection stays exact."""
    books = conn.execute(
        "SELECT * FROM invoices WHERE business_id = ? AND period = ? AND source = 'BOOKS' ORDER BY id ASC",
        (business_id, period),
    ).fetchall()
    inv_ids = [r["id"] for r in books]
    if inv_ids:
        placeholders = ",".join("?" for _ in inv_ids)
        conn.execute(f"DELETE FROM validation_issues WHERE invoice_id IN ({placeholders})", inv_ids)

    seen_keys: set[tuple[str, str]] = set()
    for row in books:
        inv_dict = dict(row)
        issues = validate_invoice(inv_dict, buyer_state_code=buyer_state_code, return_period=period, existing_keys=seen_keys)
        for iss in issues:
            conn.execute(
                """
                INSERT INTO validation_issues (invoice_id, rule_id, rule_version, severity, message, observed_values)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (row["id"], iss.rule_id, iss.rule_version, iss.severity, iss.message, json.dumps(iss.observed_values)),
            )


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/businesses")
def list_businesses():
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM businesses ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/businesses")
def create_business(payload: BusinessCreate):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO businesses (legal_name, gstin, state_code) VALUES (?, ?, ?)",
            (payload.legal_name.strip(), payload.gstin.strip().upper(), payload.state_code.strip()),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM businesses WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/workspaces/{business_id}/upload-invoices")
async def upload_invoices(
    business_id: int,
    period: str = Form("2026-11"),
    files: list[UploadFile] = File(...),
):
    conn = get_connection()
    try:
        biz = conn.execute("SELECT * FROM businesses WHERE id = ?", (business_id,)).fetchone()
        if not biz:
            raise HTTPException(status_code=404, detail="Business not found")

        uploaded_ids = []
        for file in files:
            content = await file.read()
            checksum = _sha256_bytes(content)
            save_path = UPLOAD_DIR / f"b{business_id}_{period}_{checksum[:8]}_{file.filename}"
            save_path.write_bytes(content)

            doc_cur = conn.execute(
                """
                INSERT INTO documents (business_id, period, doc_type, filename, storage_ref, checksum, upload_status)
                VALUES (?, ?, 'PURCHASE_INVOICE', ?, ?, ?, 'PROCESSED')
                """,
                (business_id, period, file.filename, str(save_path), checksum),
            )
            doc_id = doc_cur.lastrowid

            res = extract_invoice(save_path)
            inv = res.invoice
            total_tax = round((inv.cgst or 0.0) + (inv.sgst or 0.0) + (inv.igst or 0.0), 2)

            inv_cur = conn.execute(
                """
                INSERT INTO invoices (
                    business_id, document_id, period, source,
                    supplier_gstin, supplier_name, invoice_number, invoice_number_norm,
                    invoice_date, taxable_value, cgst, sgst, igst, total_tax, invoice_total,
                    extraction_confidence, extraction_method, extraction_status, raw_extracted_json
                ) VALUES (?, ?, ?, 'BOOKS', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'EXTRACTED', ?)
                """,
                (
                    business_id, doc_id, period,
                    inv.supplier_gstin, inv.supplier_name, inv.invoice_number, res.invoice_number_norm,
                    inv.invoice_date, inv.taxable_value, inv.cgst, inv.sgst, inv.igst, total_tax, inv.invoice_total,
                    inv.extraction_confidence, res.extraction_method, inv.model_dump_json(),
                ),
            )
            uploaded_ids.append(inv_cur.lastrowid)

        _run_and_store_validation(conn, business_id, period, biz["state_code"])
        conn.commit()
        return {"uploaded_count": len(uploaded_ids), "invoice_ids": uploaded_ids}
    finally:
        conn.close()


@app.post("/api/workspaces/{business_id}/upload-gstr2b")
async def upload_gstr2b(
    business_id: int,
    period: str = Form("2026-11"),
    file: UploadFile = File(...),
):
    conn = get_connection()
    try:
        biz = conn.execute("SELECT * FROM businesses WHERE id = ?", (business_id,)).fetchone()
        if not biz:
            raise HTTPException(status_code=404, detail="Business not found")

        content = await file.read()
        checksum = _sha256_bytes(content)
        save_path = UPLOAD_DIR / f"b{business_id}_{period}_gstr2b_{checksum[:8]}_{file.filename}"
        save_path.write_bytes(content)

        doc_cur = conn.execute(
            """
            INSERT INTO documents (business_id, period, doc_type, filename, storage_ref, checksum, upload_status)
            VALUES (?, ?, 'GSTR2B_EXPORT', ?, ?, ?, 'PROCESSED')
            """,
            (business_id, period, file.filename, str(save_path), checksum),
        )
        doc_id = doc_cur.lastrowid

        # Replace prior GSTR-2B rows for this period to keep re-uploads clean
        conn.execute(
            "DELETE FROM reconciliation_matches WHERE business_id = ? AND period = ?",
            (business_id, period),
        )
        conn.execute(
            "DELETE FROM invoices WHERE business_id = ? AND period = ? AND source = 'GSTR2B'",
            (business_id, period),
        )

        text = content.decode("utf-8-sig")
        if file.filename.lower().endswith(".json"):
            rows = json.loads(text)
        else:
            rows = list(csv.DictReader(io.StringIO(text)))

        inserted = 0
        for r in rows:
            cgst = float(r.get("cgst") or 0.0)
            sgst = float(r.get("sgst") or 0.0)
            igst = float(r.get("igst") or 0.0)
            total_tax = round(cgst + sgst + igst, 2)
            inv_no = (r.get("invoice_number") or "").strip()
            conn.execute(
                """
                INSERT INTO invoices (
                    business_id, document_id, period, source,
                    supplier_gstin, supplier_name, invoice_number, invoice_number_norm,
                    invoice_date, taxable_value, cgst, sgst, igst, total_tax, invoice_total,
                    extraction_confidence, extraction_method, extraction_status, raw_extracted_json
                ) VALUES (?, ?, ?, 'GSTR2B', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1.0, 'CSV_IMPORT', 'EXTRACTED', ?)
                """,
                (
                    business_id, doc_id, period,
                    (r.get("supplier_gstin") or "").strip().upper(),
                    r.get("supplier_name"),
                    inv_no,
                    normalize_invoice_number(inv_no),
                    r.get("invoice_date"),
                    float(r.get("taxable_value") or 0.0),
                    cgst, sgst, igst, total_tax,
                    float(r.get("invoice_total") or 0.0),
                    json.dumps(r),
                ),
            )
            inserted += 1

        conn.commit()
        return {"imported_gstr2b_rows": inserted}
    finally:
        conn.close()


@app.post("/api/workspaces/{business_id}/load-demo-dataset")
def load_demo_dataset(
    business_id: int,
    period: str = Query("2026-11"),
    include_scans: bool = Query(True),
):
    """One-click loader for the synthetic demo dataset (PDFs + optional scans + GSTR-2B)."""
    sample_dir = Path("data/sample_dataset")
    inv_dir = sample_dir / "invoices"
    csv_path = sample_dir / "gstr2b_nov2026.csv"
    if not inv_dir.exists() or not csv_path.exists():
        raise HTTPException(status_code=404, detail="Run data/generate_synthetic.py first.")

    conn = get_connection()
    try:
        biz = conn.execute("SELECT * FROM businesses WHERE id = ?", (business_id,)).fetchone()
        if not biz:
            raise HTTPException(status_code=404, detail="Business not found")

        # Clear existing data for this period
        old_invs = conn.execute(
            "SELECT id FROM invoices WHERE business_id = ? AND period = ?", (business_id, period)
        ).fetchall()
        old_ids = [r["id"] for r in old_invs]
        conn.execute("DELETE FROM reconciliation_matches WHERE business_id = ? AND period = ?", (business_id, period))
        if old_ids:
            ph = ",".join("?" for _ in old_ids)
            conn.execute(f"DELETE FROM validation_issues WHERE invoice_id IN ({ph})", old_ids)
            conn.execute(f"DELETE FROM correction_history WHERE invoice_id IN ({ph})", old_ids)
        conn.execute("DELETE FROM invoices WHERE business_id = ? AND period = ?", (business_id, period))
        conn.execute("DELETE FROM documents WHERE business_id = ? AND period = ?", (business_id, period))

        # 1. Load Purchase Invoices
        files = sorted(inv_dir.iterdir())
        loaded_books = 0
        for fpath in files:
            if not include_scans and fpath.suffix.lower() == ".png":
                continue
            dest = UPLOAD_DIR / f"demo_b{business_id}_{fpath.name}"
            shutil.copy2(fpath, dest)
            checksum = _sha256_bytes(dest.read_bytes())

            doc_id = conn.execute(
                """
                INSERT INTO documents (business_id, period, doc_type, filename, storage_ref, checksum, upload_status)
                VALUES (?, ?, 'PURCHASE_INVOICE', ?, ?, ?, 'PROCESSED')
                """,
                (business_id, period, fpath.name, str(dest), checksum),
            ).lastrowid

            res = extract_invoice(dest)
            inv = res.invoice
            total_tax = round((inv.cgst or 0.0) + (inv.sgst or 0.0) + (inv.igst or 0.0), 2)
            conn.execute(
                """
                INSERT INTO invoices (
                    business_id, document_id, period, source,
                    supplier_gstin, supplier_name, invoice_number, invoice_number_norm,
                    invoice_date, taxable_value, cgst, sgst, igst, total_tax, invoice_total,
                    extraction_confidence, extraction_method, extraction_status, raw_extracted_json
                ) VALUES (?, ?, ?, 'BOOKS', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'EXTRACTED', ?)
                """,
                (
                    business_id, doc_id, period,
                    inv.supplier_gstin, inv.supplier_name, inv.invoice_number, res.invoice_number_norm,
                    inv.invoice_date, inv.taxable_value, inv.cgst, inv.sgst, inv.igst, total_tax, inv.invoice_total,
                    inv.extraction_confidence, res.extraction_method, inv.model_dump_json(),
                ),
            )
            loaded_books += 1

        # 2. Load GSTR-2B CSV
        csv_dest = UPLOAD_DIR / f"demo_b{business_id}_{csv_path.name}"
        shutil.copy2(csv_path, csv_dest)
        csv_doc_id = conn.execute(
            """
            INSERT INTO documents (business_id, period, doc_type, filename, storage_ref, checksum, upload_status)
            VALUES (?, ?, 'GSTR2B_EXPORT', ?, ?, ?, 'PROCESSED')
            """,
            (business_id, period, csv_path.name, str(csv_dest), _sha256_bytes(csv_dest.read_bytes())),
        ).lastrowid

        loaded_2b = 0
        with open(csv_dest, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                cgst = float(r.get("cgst") or 0.0)
                sgst = float(r.get("sgst") or 0.0)
                igst = float(r.get("igst") or 0.0)
                inv_no = (r.get("invoice_number") or "").strip()
                conn.execute(
                    """
                    INSERT INTO invoices (
                        business_id, document_id, period, source,
                        supplier_gstin, supplier_name, invoice_number, invoice_number_norm,
                        invoice_date, taxable_value, cgst, sgst, igst, total_tax, invoice_total,
                        extraction_confidence, extraction_method, extraction_status, raw_extracted_json
                    ) VALUES (?, ?, ?, 'GSTR2B', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1.0, 'CSV_IMPORT', 'EXTRACTED', ?)
                    """,
                    (
                        business_id, csv_doc_id, period,
                        (r.get("supplier_gstin") or "").strip().upper(),
                        r.get("supplier_name"), inv_no, normalize_invoice_number(inv_no),
                        r.get("invoice_date"), float(r.get("taxable_value") or 0.0),
                        cgst, sgst, igst, round(cgst + sgst + igst, 2),
                        float(r.get("invoice_total") or 0.0), json.dumps(r),
                    ),
                )
                loaded_2b += 1

        _run_and_store_validation(conn, business_id, period, biz["state_code"])
        conn.commit()
        return {"loaded_books": loaded_books, "loaded_gstr2b": loaded_2b}
    finally:
        conn.close()


@app.post("/api/workspaces/{business_id}/reconcile")
def run_reconciliation(business_id: int, period: str = Query("2026-11")):
    conn = get_connection()
    try:
        books = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM invoices WHERE business_id = ? AND period = ? AND source = 'BOOKS'",
                (business_id, period),
            ).fetchall()
        ]
        g2b = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM invoices WHERE business_id = ? AND period = ? AND source = 'GSTR2B'",
                (business_id, period),
            ).fetchall()
        ]

        matches = reconcile_invoices(books, g2b)
        conn.execute(
            "DELETE FROM reconciliation_matches WHERE business_id = ? AND period = ?",
            (business_id, period),
        )
        for m in matches:
            details = dict(m.discrepancy_details)
            details["recommended_action"] = m.recommended_action
            conn.execute(
                """
                INSERT INTO reconciliation_matches (
                    business_id, period, books_invoice_id, gstr2b_invoice_id,
                    match_status, matching_basis, discrepancy_details
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    business_id, period, m.books_invoice_id, m.gstr2b_invoice_id,
                    m.match_status, m.matching_basis, json.dumps(details),
                ),
            )
        conn.commit()
        return {"total_matches": len(matches), "summary": build_period_summary(business_id, period)}
    finally:
        conn.close()


@app.get("/api/workspaces/{business_id}/dashboard")
def get_dashboard(business_id: int, period: str = Query("2026-11")):
    conn = get_connection()
    try:
        summary = build_period_summary(business_id, period)
        invs = {
            r["id"]: dict(r)
            for r in conn.execute(
                """
                SELECT i.*, d.filename AS doc_filename
                FROM invoices i
                JOIN documents d ON i.document_id = d.id
                WHERE i.business_id = ? AND i.period = ?
                """,
                (business_id, period),
            ).fetchall()
        }

        issues_by_inv: dict[int, list[dict[str, Any]]] = {}
        for iss in conn.execute(
            """
            SELECT vi.* FROM validation_issues vi
            JOIN invoices i ON vi.invoice_id = i.id
            WHERE i.business_id = ? AND i.period = ?
            """,
            (business_id, period),
        ).fetchall():
            item = dict(iss)
            item["observed_values"] = json.loads(item["observed_values"] or "{}")
            issues_by_inv.setdefault(item["invoice_id"], []).append(item)

        matches_out = []
        for m in conn.execute(
            "SELECT * FROM reconciliation_matches WHERE business_id = ? AND period = ? ORDER BY id ASC",
            (business_id, period),
        ).fetchall():
            md = dict(m)
            md["discrepancy_details"] = json.loads(md["discrepancy_details"] or "{}")
            md["books_invoice"] = invs.get(md["books_invoice_id"])
            md["gstr2b_invoice"] = invs.get(md["gstr2b_invoice_id"])
            md["validation_issues"] = issues_by_inv.get(md["books_invoice_id"], []) if md["books_invoice_id"] else []
            matches_out.append(md)

        history = [
            dict(r)
            for r in conn.execute(
                """
                SELECT ch.*, i.invoice_number
                FROM correction_history ch
                JOIN invoices i ON ch.invoice_id = i.id
                WHERE i.business_id = ? AND i.period = ?
                ORDER BY ch.changed_at DESC
                LIMIT 50
                """,
                (business_id, period),
            ).fetchall()
        ]

        return {"summary": summary, "matches": matches_out, "correction_history": history}
    finally:
        conn.close()


@app.patch("/api/invoices/{invoice_id}")
def update_invoice(invoice_id: int, patch: InvoicePatch):
    """Human reviewer correction: preserves raw_extracted_json, logs diffs, and re-validates."""
    conn = get_connection()
    try:
        inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        biz = conn.execute("SELECT * FROM businesses WHERE id = ?", (inv["business_id"],)).fetchone()

        updates = patch.model_dump(exclude_none=True, exclude={"reviewer"})
        if not updates:
            return dict(inv)

        for field, new_val in updates.items():
            old_val = inv[field]
            if str(old_val) != str(new_val):
                conn.execute(
                    """
                    INSERT INTO correction_history (invoice_id, field_name, old_value, new_value, reviewer)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (invoice_id, field, str(old_val), str(new_val), patch.reviewer),
                )

        merged = dict(inv)
        merged.update(updates)
        merged["invoice_number_norm"] = normalize_invoice_number(merged.get("invoice_number"))
        merged["total_tax"] = round(
            float(merged.get("cgst") or 0.0)
            + float(merged.get("sgst") or 0.0)
            + float(merged.get("igst") or 0.0),
            2,
        )

        conn.execute(
            """
            UPDATE invoices SET
                supplier_name = ?, supplier_gstin = ?, invoice_number = ?, invoice_number_norm = ?,
                invoice_date = ?, taxable_value = ?, cgst = ?, sgst = ?, igst = ?,
                total_tax = ?, invoice_total = ?, extraction_status = 'REVIEWED', corrected_json = ?
            WHERE id = ?
            """,
            (
                merged["supplier_name"], merged["supplier_gstin"], merged["invoice_number"],
                merged["invoice_number_norm"], merged["invoice_date"], merged["taxable_value"],
                merged["cgst"], merged["sgst"], merged["igst"], merged["total_tax"],
                merged["invoice_total"], json.dumps(updates), invoice_id,
            ),
        )

        _run_and_store_validation(conn, inv["business_id"], inv["period"], biz["state_code"])
        conn.commit()
        updated = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        return dict(updated)
    finally:
        conn.close()


@app.patch("/api/matches/{match_id}/action")
def update_match_action(match_id: int, payload: MatchActionPatch):
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE reconciliation_matches SET reviewer_action = ?, reviewer_notes = ? WHERE id = ?",
            (payload.reviewer_action, payload.reviewer_notes, match_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM reconciliation_matches WHERE id = ?", (match_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Match not found")
        return dict(row)
    finally:
        conn.close()


@app.get("/api/documents/{document_id}/file")
def get_document_file(document_id: int):
    conn = get_connection()
    try:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        if not doc or not Path(doc["storage_ref"]).exists():
            raise HTTPException(status_code=404, detail="Document file not found")

        file_path = Path(doc["storage_ref"])
        ext = file_path.suffix.lower()
        media_map = {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }
        media_type = media_map.get(ext, "application/octet-stream")

        return FileResponse(
            file_path,
            media_type=media_type,
            headers={
                "Content-Disposition": f'inline; filename="{doc["filename"]}"',
                "Cache-Control": "no-store",
            },
        )
    finally:
        conn.close()


@app.get("/api/workspaces/{business_id}/export")
def export_report(
    business_id: int,
    period: str = Query("2026-11"),
    fmt: str = Query("xlsx"),
):
    out_path, _ = generate_export_file(business_id, period, fmt=fmt)
    media = (
        "text/csv"
        if fmt.lower() == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return FileResponse(out_path, media_type=media, filename=out_path.name)