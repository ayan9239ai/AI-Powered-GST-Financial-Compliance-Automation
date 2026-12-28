# GST-Recon AI — Assisted GST Invoice Extraction & GSTR-2B Reconciliation

An end-to-end, human-in-the-loop MVP built for the **IGPT Applied AI Club — Industry-Driven AI Hackathon (Problem Statement 07)**. It converts MSME purchase invoices (native PDFs and noisy scans) into validated transaction records, reconciles them against GSTR-2B exports, and generates audit-ready Excel and CSV reports.

> **Compliance Disclaimer:** This prototype assists financial document preparation and reconciliation review only. It does **not** autonomously file GST returns, initiate tax payments, or provide certified tax advice.

---

## Key Features
* **Business Workspace & Period Management:** Multi-business SQLite schema supporting return-period selection and isolated document tracking.
* **Hybrid Document Extraction:** Routes digital PDFs to a zero-cost deterministic parser (`PyMuPDF`) and falls back to **Gemini Vision** (strict Pydantic structured JSON output with automatic retry and model fallback) for scanned/image invoices.
* **Deterministic Validation Engine (`v1.0-gst2026`):** Enforces GSTIN regex + Mod-36 checksum verification, intra-state vs. inter-state tax split checks (CGST/SGST vs. IGST), line-item arithmetic consistency (`±₹1.00` tolerance), standard GST slab checks, duplicate invoice detection, and low-confidence flagging—with **zero LLM arithmetic**.
* **3-Pass Reconciliation Engine (Books vs. GSTR-2B):**
  1. **Exact Match:** Matches on `(supplier_gstin, normalized_invoice_number)` and totals.
  2. **Fuzzy Fallback:** Uses `RapidFuzz` (`>= 75%` similarity within a 15-day window) to catch delimiter/zero-padding drift (e.g., `INV/26-27/016` vs. `INV-26-27-16`).
  3. **Exception Queue:** Buckets unmatched records into `VALUE_MISMATCH`, `MISSING_IN_2B`, and `MISSING_IN_BOOKS` with field-level diffs and recommended actions.
* **Human-in-the-Loop Reviewer UI:** Side-by-side inline PDF/image viewer, editable extracted fields, immutable raw AI JSON preservation, full `correction_history` audit logging, and reviewer decision tracking (`ACCEPTED`, `FOLLOW_UP`, `REJECTED`, `PENDING`).
* **Draft Period Summary & Exports:** One-click downloadable **4-sheet Excel (`.xlsx`)** workbook (`Summary`, `Reconciliation`, `Validation_Issues`, `Correction_Audit`) and flat **CSV** export.

---

## System Architecture

```mermaid
flowchart LR
    A[Upload Purchase Invoices<br/>PDF / PNG / JPG] --> B{Hybrid Router}
    B -->|Digital PDF| C[PyMuPDF Deterministic Parser<br/>0 LLM Tokens]
    B -->|Scan / Image| D[Gemini Vision API<br/>Strict Pydantic JSON + Fallback]
    C --> E[(SQLite Storage<br/>Immutable Raw JSON + Corrected JSON)]
    D --> E
    F[Upload GSTR-2B<br/>CSV / JSON] --> E
    E --> G[Deterministic Validation Engine<br/>v1.0-gst2026]
    G --> H[3-Pass Reconciliation Engine<br/>Exact + RapidFuzz]
    H --> I[React Reviewer Dashboard<br/>Side-by-Side Viewer + Inline Edits]
    I --> J[Audit Log & Draft Export<br/>4-Sheet Excel / CSV]
```

---

## Tech Stack
* **Backend:** Python 3.10+, FastAPI, Pydantic v2, SQLite
* **Extraction & Matching:** `PyMuPDF` (`fitz`), `google-genai` (Gemini Vision), `RapidFuzz`, `Pillow`
* **Reporting:** `openpyxl` (Excel), `csv`
* **Frontend:** React, Vite, Tailwind CSS v4, Axios, Lucide React

---

## Project Structure

```text
gst-reconcile-mvp/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI routes & orchestration
│   │   ├── db/
│   │   │   ├── schema.sql       # SQLite schema (6 core entities + audit log)
│   │   │   └── database.py      # DB connection & initializer
│   │   ├── models/
│   │   │   └── schemas.py       # Strict Pydantic extraction schemas
│   │   └── services/
│   │       ├── extractor.py     # Hybrid PyMuPDF + Gemini Vision extractor
│   │       ├── validator.py     # Versioned deterministic GST rules (v1.0-gst2026)
│   │       ├── reconciler.py    # 3-pass exact + RapidFuzz reconciliation engine
│   │       └── reporter.py      # Period summary + 4-sheet Excel/CSV exporter
│   ├── requirements.txt
│   └── .env.example
├── frontend/                    # React + Vite + Tailwind reviewer dashboard
├── data/
│   ├── generate_synthetic.py    # Synthetic 30-invoice + GSTR-2B benchmark generator
│   └── sample_dataset/          # Generated PDFs, noisy scans, GSTR-2B CSV, ground truth
├── eval/
│   ├── run_eval.py              # Automated precision/recall/F1 & latency benchmark
│   └── eval_results.json        # Recorded benchmark metrics
├── EVALUATION_REPORT.md
└── README.md
```

---

## Setup & Run Locally

### 1. Environment Variables
Copy `backend/.env.example` to `backend/.env` and add your Gemini API key:

```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
DB_PATH=backend/storage/gst_mvp.db
```

### 2. Backend Setup (FastAPI + SQLite)
```bash
python -m venv .venv

# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r backend/requirements.txt

# Initialize SQLite database & generate synthetic benchmark dataset
python backend/app/db/database.py
python data/generate_synthetic.py

# Start FastAPI server
uvicorn backend.app.main:app --reload --port 8000
```

### 3. Frontend Setup (React + Vite + Tailwind)
In a second terminal:
```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser:
1. Click **Load Demo Dataset** (optionally toggle *Include 5 Gemini Scans*) or upload your own invoices + GSTR-2B CSV/JSON.
2. Filter discrepancies (`Value Mismatch`, `Missing in 2B`, `Fuzzy Match`) and click **Inspect / Edit** to review source documents side-by-side and log human corrections.
3. Click **Export Excel** or **CSV** to download the draft reconciliation report.

### 4. Run Automated Evaluation
```bash
python -m eval.run_eval
```

---

## Evaluation Results (30-Invoice Synthetic Benchmark)

Tested against `data/sample_dataset/ground_truth.json` (25 native PDFs + 5 rotated, blurred PNG scans across 6 injected fault scenarios). Full details are in [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md).

| Metric | Result |
|---|---|
| **Total Invoices Evaluated** | 30 (25 Native PDF + 5 Scanned PNG) |
| **LLM Call Avoidance (Hybrid Routing)** | **83.33%** |
| **Field-Level Extraction Accuracy** | **100.0%** (240 / 240 fields) |
| **Average Latency per Document** | **797.27 ms** |
| **Deterministic GSTIN Checksum Errors Caught** | **1 / 1** |
| **Reconciliation Status Accuracy** | **100.0%** (30 / 30) |
| **Discrepancy Precision / Recall / F1** | **1.00 / 1.00 / 1.00** |

---

## Known Limitations & Next Steps
* **Scoped Workflow:** Currently focused on **Purchase Invoices vs. GSTR-2B**; extending to GSTR-1/3B liability checks and bank statement reconciliation is planned for future phases.
* **Complex Layouts:** Header-level totals are extracted in the MVP; multi-page invoices with mixed HSN tax slabs will require line-item table extraction.
* **Production Hardening:** Uses local SQLite and local disk storage for hackathon portability; production deployment would migrate to PostgreSQL, encrypted cloud object storage (S3/GCS), and role-based access control (RBAC).