import csv
import json
import random
from pathlib import Path
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFilter

OUT_DIR = Path("data/sample_dataset")
INV_DIR = OUT_DIR / "invoices"
INV_DIR.mkdir(parents=True, exist_ok=True)

# Valid GSTINs with proper Mod-36 checksums (West Bengal = 19, Maharashtra = 27, Karnataka = 29)
BUYER = {
    "name": "Bengal Precision Components Pvt Ltd",
    "gstin": "19AABCB1234F1Z5",
    "state_code": "19",
}

VENDORS = [
    ("Howrah Steel Works", "19AAACH1111A1Z1", "19"),
    ("Kolkata Packaging Co", "19AABCK2222B1Z9", "19"),
    ("Mumbai Electronics Hub", "27AAACM3333C1Z3", "27"),
    ("Bengaluru Cloud Systems", "29AAACB4444D1Z7", "29"),
    ("Durgapur Logistics LLP", "19AAACD5555E1Z2", "19"),
]

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

def compute_gstin_checksum(gstin14: str) -> str:
    total = 0
    for i, ch in enumerate(gstin14):
        val = GSTIN_CHARS.index(ch)
        prod = val * (2 if i % 2 == 1 else 1)
        total += (prod // 36) + (prod % 36)
    rem = (36 - (total % 36)) % 36
    return GSTIN_CHARS[rem]

def make_valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum(prefix14)

VALID_VENDORS = [(n, make_valid_gstin(g[:14]), sc) for n, g, sc in VENDORS]

def render_pdf_invoice(inv: dict, filepath: Path):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, "TAX INVOICE", ln=True, align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.ln(4)
    pdf.cell(0, 6, f"Supplier: {inv['supplier_name']}", ln=True)
    pdf.cell(0, 6, f"Supplier GSTIN: {inv['supplier_gstin']}", ln=True)
    pdf.cell(0, 6, f"Buyer: {BUYER['name']} (GSTIN: {BUYER['gstin']})", ln=True)
    pdf.ln(4)
    pdf.cell(0, 6, f"Invoice Number: {inv['invoice_number']}", ln=True)
    pdf.cell(0, 6, f"Invoice Date: {inv['invoice_date']}", ln=True)
    pdf.ln(6)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, f"Taxable Value: INR {inv['taxable_value']:.2f}", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"CGST: INR {inv['cgst']:.2f}", ln=True)
    pdf.cell(0, 6, f"SGST: INR {inv['sgst']:.2f}", ln=True)
    pdf.cell(0, 6, f"IGST: INR {inv['igst']:.2f}", ln=True)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, f"Invoice Total: INR {inv['invoice_total']:.2f}", ln=True)
    pdf.output(str(filepath))

def render_noisy_scan(inv: dict, filepath: Path):
    img = Image.new("RGB", (800, 520), color=(248, 246, 240))
    draw = ImageDraw.Draw(img)
    lines = [
        "TAX INVOICE (SCANNED COPY)",
        f"Supplier: {inv['supplier_name']}",
        f"Supplier GSTIN: {inv['supplier_gstin']}",
        f"Buyer: {BUYER['name']} ({BUYER['gstin']})",
        f"Invoice No: {inv['invoice_number']}",
        f"Date: {inv['invoice_date']}",
        f"Taxable Value: {inv['taxable_value']:.2f}",
        f"CGST: {inv['cgst']:.2f}   SGST: {inv['sgst']:.2f}   IGST: {inv['igst']:.2f}",
        f"Grand Total: {inv['invoice_total']:.2f}",
    ]
    y = 40
    for line in lines:
        draw.text((50, y), line, fill=(25, 25, 25))
        y += 42
    # Add slight rotation & blur to simulate a real phone scan
    img = img.rotate(random.uniform(-1.8, 1.8), expand=True, fillcolor=(240, 240, 240))
    img = img.filter(ImageFilter.GaussianBlur(radius=0.6))
    img.save(filepath)

def generate():
    random.seed(42)
    gstr2b_rows = []
    ground_truth = []

    scenarios = (
        ["EXACT_MATCH"] * 15
        + ["FUZZY_MATCH"] * 5
        + ["MISSING_IN_2B"] * 4
        + ["VALUE_MISMATCH"] * 3
        + ["DUPLICATE"] * 2
        + ["INVALID_GSTIN"] * 1
    )

    for idx, scenario in enumerate(scenarios, start=1):
        v_name, v_gstin, v_state = random.choice(VALID_VENDORS)
        taxable = round(random.uniform(5000, 95000), 2)
        rate = random.choice([0.05, 0.12, 0.18])
        interstate = v_state != BUYER["state_code"]
        igst = round(taxable * rate, 2) if interstate else 0.0
        cgst = 0.0 if interstate else round(taxable * (rate / 2), 2)
        sgst = 0.0 if interstate else round(taxable * (rate / 2), 2)
        total = round(taxable + cgst + sgst + igst, 2)

        inv_no = f"INV/26-27/{idx:03d}"
        inv_date = f"2026-11-{random.randint(1, 28):02d}"

        if scenario == "INVALID_GSTIN":
            v_gstin = v_gstin[:-1] + ("0" if v_gstin[-1] != "0" else "1")

        inv = {
            "id": idx,
            "scenario": scenario,
            "supplier_name": v_name,
            "supplier_gstin": v_gstin,
            "invoice_number": inv_no,
            "invoice_date": inv_date,
            "taxable_value": taxable,
            "cgst": cgst,
            "sgst": sgst,
            "igst": igst,
            "invoice_total": total,
        }

        # Render last 5 as noisy scans, first 25 as native PDFs
        if idx > 25:
            fname = f"inv_{idx:03d}_scan.png"
            render_noisy_scan(inv, INV_DIR / fname)
        else:
            fname = f"inv_{idx:03d}.pdf"
            render_pdf_invoice(inv, INV_DIR / fname)

        inv["filename"] = fname
        ground_truth.append(inv)

        # Build corresponding GSTR-2B entry
        if scenario == "EXACT_MATCH":
            gstr2b_rows.append(inv.copy())
        elif scenario == "FUZZY_MATCH":
            row = inv.copy()
            row["invoice_number"] = inv_no.replace("/", "-").replace("0", "")
            gstr2b_rows.append(row)
        elif scenario == "VALUE_MISMATCH":
            row = inv.copy()
            row["taxable_value"] = round(taxable - 450.0, 2)
            row["invoice_total"] = round(total - 450.0, 2)
            gstr2b_rows.append(row)
        elif scenario == "DUPLICATE":
            # Add duplicate PDF file with same invoice number
            dup_fname = f"inv_{idx:03d}_dup.pdf"
            render_pdf_invoice(inv, INV_DIR / dup_fname)
            gstr2b_rows.append(inv.copy())
        # MISSING_IN_2B and INVALID_GSTIN are omitted from GSTR-2B

    # Write GSTR-2B CSV
    csv_path = OUT_DIR / "gstr2b_nov2026.csv"
    fields = ["supplier_gstin", "supplier_name", "invoice_number", "invoice_date",
              "taxable_value", "cgst", "sgst", "igst", "invoice_total"]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(gstr2b_rows)

    with open(OUT_DIR / "ground_truth.json", "w", encoding="utf-8") as f:
        json.dump(ground_truth, f, indent=2)

    print(f"Generated {len(ground_truth)} invoices in {INV_DIR} and GSTR-2B at {csv_path}")

if __name__ == "__main__":
    generate()