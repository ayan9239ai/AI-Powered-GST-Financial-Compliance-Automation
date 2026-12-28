from typing import Optional
from pydantic import BaseModel, Field


class ExtractedInvoice(BaseModel):
    supplier_name: Optional[str] = Field(None, description="Legal or trade name of the supplier")
    supplier_gstin: Optional[str] = Field(None, description="15-character supplier GSTIN")
    invoice_number: Optional[str] = Field(None, description="Invoice number as printed")
    invoice_date: Optional[str] = Field(None, description="Invoice date in YYYY-MM-DD format")
    taxable_value: Optional[float] = Field(None, description="Total taxable value before GST")
    cgst: float = Field(0.0, description="Central GST amount")
    sgst: float = Field(0.0, description="State GST amount")
    igst: float = Field(0.0, description="Integrated GST amount")
    invoice_total: Optional[float] = Field(None, description="Grand total invoice amount")
    extraction_confidence: float = Field(
        0.0, ge=0.0, le=1.0, description="Self-assessed extraction confidence from 0.0 to 1.0"
    )
    source_snippets: list[str] = Field(
        default_factory=list,
        description="Exact raw text lines from the invoice supporting the extracted values",
    )


class ExtractionResult(BaseModel):
    invoice: ExtractedInvoice
    extraction_method: str  # 'NATIVE_PDF' | 'GEMINI_VISION'
    invoice_number_norm: str
    raw_text_preview: str = ""