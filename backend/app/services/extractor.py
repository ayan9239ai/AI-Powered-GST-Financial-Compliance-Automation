import os
import re
import time
from pathlib import Path
import fitz  # PyMuPDF
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image

from backend.app.models.schemas import ExtractedInvoice, ExtractionResult

load_dotenv(Path("backend/.env"))

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-helium")


def normalize_invoice_number(inv_no: str | None) -> str:
    """Strip spaces, slashes, hyphens, and uppercase for deterministic matching."""
    if not inv_no:
        return ""
    return re.sub(r"[^A-Z0-9]", "", inv_no.upper())


def _parse_native_pdf_text(text: str) -> ExtractedInvoice | None:
    """Fast deterministic parser for digital/native PDF invoices."""
    def find(pattern: str) -> str | None:
        m = re.search(pattern, text, re.IGNORECASE)
        return m.group(1).strip() if m else None

    def to_float(val: str | None, default: float | None = None) -> float | None:
        if not val:
            return default
        cleaned = re.sub(r"[^\d.]", "", val)
        return float(cleaned) if cleaned else default

    supplier_name = find(r"Supplier:\s*(.+)")
    supplier_gstin = find(r"Supplier GSTIN:\s*([A-Z0-9]{15})")
    invoice_number = find(r"Invoice Number:\s*([^\n]+)")
    invoice_date = find(r"Invoice Date:\s*(\d{4}-\d{2}-\d{2})")
    taxable_value = to_float(find(r"Taxable Value:\s*(?:INR|Rs\.?)?\s*([\d,]+\.\d{2})"))
    cgst = to_float(find(r"CGST:\s*(?:INR|Rs\.?)?\s*([\d,]+\.\d{2})"), 0.0)
    sgst = to_float(find(r"SGST:\s*(?:INR|Rs\.?)?\s*([\d,]+\.\d{2})"), 0.0)
    igst = to_float(find(r"IGST:\s*(?:INR|Rs\.?)?\s*([\d,]+\.\d{2})"), 0.0)
    invoice_total = to_float(find(r"Invoice Total:\s*(?:INR|Rs\.?)?\s*([\d,]+\.\d{2})"))

    # Require core fields to consider native extraction successful
    if not all([supplier_gstin, invoice_number, invoice_date, taxable_value is not None, invoice_total is not None]):
        return None

    snippets = [line.strip() for line in text.splitlines() if line.strip()][:12]
    return ExtractedInvoice(
        supplier_name=supplier_name,
        supplier_gstin=supplier_gstin,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        taxable_value=taxable_value,
        cgst=cgst or 0.0,
        sgst=sgst or 0.0,
        igst=igst or 0.0,
        invoice_total=invoice_total,
        extraction_confidence=0.98,
        source_snippets=snippets,
    )


FALLBACK_MODELS = [
    GEMINI_MODEL,
    "gemini-3.5-flash-lite",
    "gemini-helium",
    "gemini-3.8-flash",
]


def _extract_with_gemini(filepath: Path) -> ExtractedInvoice:
    """Multimodal structured extraction with automatic retry and model fallback."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing in backend/.env")

    client = genai.Client(api_key=api_key)
    prompt = (
        "Extract Indian GST purchase invoice fields accurately from this document. "
        "Return dates strictly as YYYY-MM-DD. Do not calculate or invent missing numbers—"
        "extract only what is printed. Set extraction_confidence between 0.0 and 1.0 based on "
        "legibility, and include the exact source text lines in source_snippets."
    )

    ext = filepath.suffix.lower()
    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        content_part = Image.open(filepath)
    elif ext == ".pdf":
        content_part = types.Part.from_bytes(
            data=filepath.read_bytes(), mime_type="application/pdf"
        )
    else:
        raise ValueError(f"Unsupported file type: {ext}")

    # Deduplicate while preserving order
    models_to_try = list(dict.fromkeys(FALLBACK_MODELS))
    last_err = None

    for model_name in models_to_try:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[content_part, prompt],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=ExtractedInvoice,
                        temperature=0.0,
                    ),
                )
                return ExtractedInvoice.model_validate_json(response.text)
            except Exception as e:
                last_err = e
                err_str = str(e)
                if "503" in err_str or "429" in err_str or "UNAVAILABLE" in err_str:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise

    raise RuntimeError(f"All Gemini models failed for {filepath.name}: {last_err}")


def extract_invoice(filepath: str | Path) -> ExtractionResult:
    """Main hybrid entrypoint: Native PDF first, Gemini Vision fallback."""
    path = Path(filepath)
    raw_text = ""

    if path.suffix.lower() == ".pdf":
        with fitz.open(path) as doc:
            raw_text = "\n".join(page.get_text("text") for page in doc)
        if len(raw_text.strip()) > 50:
            parsed = _parse_native_pdf_text(raw_text)
            if parsed:
                return ExtractionResult(
                    invoice=parsed,
                    extraction_method="NATIVE_PDF",
                    invoice_number_norm=normalize_invoice_number(parsed.invoice_number),
                    raw_text_preview=raw_text[:400],
                )

    # Fallback to Gemini Vision for images or unreadable/complex PDFs
    parsed = _extract_with_gemini(path)
    return ExtractionResult(
        invoice=parsed,
        extraction_method="GEMINI_VISION",
        invoice_number_norm=normalize_invoice_number(parsed.invoice_number),
        raw_text_preview="\n".join(parsed.source_snippets),
    )


if __name__ == "__main__":
    # Quick smoke test on 1 native PDF and 1 noisy scan
    for sample in [
        Path("data/sample_dataset/invoices/inv_001.pdf"),
        Path("data/sample_dataset/invoices/inv_026_scan.png"),
    ]:
        print(f"\n--- Testing: {sample.name} ---")
        res = extract_invoice(sample)
        print(f"Method: {res.extraction_method} | Confidence: {res.invoice.extraction_confidence}")
        print(res.invoice.model_dump_json(indent=2))