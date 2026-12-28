PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS businesses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    legal_name TEXT NOT NULL,
    gstin TEXT NOT NULL UNIQUE,
    state_code TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL,
    period TEXT NOT NULL,               -- e.g., '2026-11' (Nov 2026)
    doc_type TEXT NOT NULL,             -- 'PURCHASE_INVOICE' | 'GSTR2B_EXPORT'
    filename TEXT NOT NULL,
    storage_ref TEXT NOT NULL,
    checksum TEXT NOT NULL,
    upload_status TEXT DEFAULT 'UPLOADED',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (business_id) REFERENCES businesses(id)
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL,
    document_id INTEGER NOT NULL,
    period TEXT NOT NULL,
    source TEXT NOT NULL,               -- 'BOOKS' | 'GSTR2B'
    supplier_gstin TEXT,
    supplier_name TEXT,
    invoice_number TEXT,
    invoice_number_norm TEXT,
    invoice_date TEXT,                  -- YYYY-MM-DD
    taxable_value REAL,
    cgst REAL DEFAULT 0.0,
    sgst REAL DEFAULT 0.0,
    igst REAL DEFAULT 0.0,
    total_tax REAL DEFAULT 0.0,
    invoice_total REAL,
    extraction_confidence REAL,         -- 0.0 to 1.0
    extraction_method TEXT,             -- 'NATIVE_PDF' | 'GEMINI_VISION' | 'CSV_IMPORT'
    extraction_status TEXT DEFAULT 'PENDING', -- 'EXTRACTED' | 'REVIEWED' | 'FAILED'
    raw_extracted_json TEXT NOT NULL,   -- Immutable raw AI/parser output
    corrected_json TEXT,                -- Updated only when reviewer edits
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (business_id) REFERENCES businesses(id),
    FOREIGN KEY (document_id) REFERENCES documents(id)
);

CREATE TABLE IF NOT EXISTS validation_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL,
    rule_id TEXT NOT NULL,              -- e.g., 'GSTIN_CHECKSUM', 'ARITHMETIC_MISMATCH'
    rule_version TEXT NOT NULL,         -- e.g., 'v1.0'
    severity TEXT NOT NULL,             -- 'ERROR' | 'WARNING'
    message TEXT NOT NULL,
    observed_values TEXT,               -- JSON string of expected vs observed
    resolution_status TEXT DEFAULT 'OPEN', -- 'OPEN' | 'RESOLVED' | 'IGNORED'
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (invoice_id) REFERENCES invoices(id)
);

CREATE TABLE IF NOT EXISTS reconciliation_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL,
    period TEXT NOT NULL,
    books_invoice_id INTEGER,
    gstr2b_invoice_id INTEGER,
    match_status TEXT NOT NULL,         -- 'EXACT_MATCH' | 'FUZZY_MATCH' | 'VALUE_MISMATCH' | 'MISSING_IN_2B' | 'MISSING_IN_BOOKS'
    matching_basis TEXT,                -- e.g., 'GSTIN+NORM_INV_NO+TOTAL' or 'FUZZY_INV_NO(92%)'
    discrepancy_details TEXT,           -- JSON string detailing exact field diffs
    reviewer_action TEXT DEFAULT 'PENDING', -- 'PENDING' | 'ACCEPTED' | 'REJECTED' | 'FOLLOW_UP'
    reviewer_notes TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (business_id) REFERENCES businesses(id),
    FOREIGN KEY (books_invoice_id) REFERENCES invoices(id),
    FOREIGN KEY (gstr2b_invoice_id) REFERENCES invoices(id)
);

CREATE TABLE IF NOT EXISTS correction_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL,
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    reviewer TEXT DEFAULT 'Demo Reviewer',
    changed_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (invoice_id) REFERENCES invoices(id)
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL,
    period TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    export_ref TEXT,
    reviewer TEXT DEFAULT 'Demo Reviewer',
    generated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (business_id) REFERENCES businesses(id)
);