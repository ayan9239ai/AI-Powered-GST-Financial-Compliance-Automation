# Evaluation Report — GST-Recon AI (PS 7)

## 1. Benchmark Dataset
We generated a controlled **30-invoice synthetic benchmark** (`data/sample_dataset/`) with ground-truth labels (`ground_truth.json`) and a matching `GSTR-2B` CSV export (`gstr2b_nov2026.csv`), injecting 6 real-world MSME scenarios:
* **15 Exact Matches** (digital PDFs)
* **5 Fuzzy Matches** (invoice-number delimiter/zero drift, e.g. `INV/26-27/016` vs `INV-26-27-16`)
* **4 Missing in GSTR-2B** (supplier non-filing / ITC at risk)
* **3 Value Mismatches** (₹450.00 taxable/total drift)
* **2 Duplicate Invoices** (duplicate PDFs uploaded in the same period)
* **1 Invalid GSTIN** (corrupted Mod-36 check digit)
* **Format Mix:** 25 native digital PDFs + 5 rotated, Gaussian-blurred PNG scans

## 2. Quantitative Results (`eval/run_eval.py`)

| Metric | Result | Notes |
|---|---|---|
| **Invoices Evaluated** | 30 | 25 Native PDF + 5 Scanned PNG |
| **LLM Call Avoidance** | **83.33%** | Native PDFs routed to `PyMuPDF` (0 LLM tokens) |
| **Field-Level Extraction Accuracy** | **100.0%** | 240 / 240 fields matched ground truth (`±₹0.05`) |
| **Average Latency per Document** | **797.27 ms** | Blended across native PDFs (~5ms) & Gemini Vision |
| **GSTIN Checksum Errors Caught** | **1 / 1** | Caught deterministically via Mod-36 (`v1.0-gst2026`) |
| **Reconciliation Status Accuracy** | **100.0%** | 30 / 30 matched expected reconciliation bucket |
| **Discrepancy Precision / Recall / F1** | **1.00 / 1.00 / 1.00** | Zero false positives, zero missed discrepancies |

## 3. Sample Input → Output Trace
* **Noisy Scan (`inv_026_scan.png`)** → Routed to Gemini Vision with strict Pydantic schema + automatic retry/model fallback → Extracted all 9 fields with `0.99` confidence → Verified by `validator.py` → Reconciled against GSTR-2B.
* **Invalid GSTIN (`inv_030_scan.png`)** → Flagged `[ERROR] GSTIN_CHECKSUM` with exact observed vs. expected check digit and routed to the exception queue.

## 4. Known Failure Modes & Production Gaps
A 100% score on a clean synthetic benchmark does not mean zero errors in production. Known edge cases to address next:
* **Handwritten / low-DPI thermal bills:** May drop below the `0.85` confidence gate, which triggers our `LOW_CONFIDENCE` warning for mandatory human review.
* **Multi-page HSN line-item tables:** Current schema extracts header-level totals; multi-rate invoices with 20+ line items require table-level extraction.
* **API availability spikes:** Handled in the MVP via automatic retry + fallback across Gemini models (`gemini-3.5-flash-lite` → `gemini-helium` → `gemini-3.8-flash`).