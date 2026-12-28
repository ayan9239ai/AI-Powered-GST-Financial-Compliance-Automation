import { useState } from "react";
import { X, AlertTriangle, CheckCircle2, FileText, Save } from "lucide-react";
import { getDocumentUrl, patchInvoice, patchMatchAction } from "../api";

export default function ReviewerModal({ match, onClose, onSaved }) {
  const book = match.books_invoice;
  const g2b = match.gstr2b_invoice;

  const [form, setForm] = useState({
    supplier_name: book?.supplier_name || "",
    supplier_gstin: book?.supplier_gstin || "",
    invoice_number: book?.invoice_number || "",
    invoice_date: book?.invoice_date || "",
    taxable_value: book?.taxable_value ?? "",
    cgst: book?.cgst ?? 0,
    sgst: book?.sgst ?? 0,
    igst: book?.igst ?? 0,
    invoice_total: book?.invoice_total ?? "",
  });

  const [action, setAction] = useState(match.reviewer_action || "PENDING");
  const [notes, setNotes] = useState(match.reviewer_notes || "");
  const [saving, setSaving] = useState(false);

  const handleField = (key, val) => setForm((prev) => ({ ...prev, [key]: val }));

  const handleSaveInvoice = async () => {
    if (!book) return;
    setSaving(true);
    try {
      await patchInvoice(book.id, {
        ...form,
        taxable_value: Number(form.taxable_value),
        cgst: Number(form.cgst),
        sgst: Number(form.sgst),
        igst: Number(form.igst),
        invoice_total: Number(form.invoice_total),
        reviewer: "Demo Reviewer",
      });
      await onSaved(true);
    } finally {
      setSaving(false);
    }
  };

  const handleSaveAction = async (newAction) => {
    setAction(newAction);
    setSaving(true);
    try {
      await patchMatchAction(match.id, {
        reviewer_action: newAction,
        reviewer_notes: notes,
      });
      await onSaved(false);
    } finally {
      setSaving(false);
    }
  };

  const docUrl = book?.document_id ? getDocumentUrl(book.document_id) : null;
  const isImage = book?.doc_filename?.toLowerCase().match(/\.(png|jpg|jpeg|webp)$/);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">
              Review Match #{match.id} — {match.match_status.replaceAll("_", " ")}
            </h2>
            <p className="text-xs text-slate-500">
              Basis: {match.matching_basis} | Recommended:{" "}
              <span className="font-medium text-indigo-600">
                {match.discrepancy_details?.recommended_action || "REVIEW"}
              </span>
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="grid flex-1 grid-cols-1 gap-6 overflow-y-auto p-6 lg:grid-cols-2">
          {/* Left Column: Source Document + Validation Issues */}
          <div className="space-y-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="mb-2 flex items-center justify-between text-xs font-semibold text-slate-700">
                <span className="flex items-center gap-1.5">
                  <FileText className="h-4 w-4 text-indigo-600" />
                  Source Document {book?.doc_filename ? `(${book.doc_filename})` : ""}
                </span>
                {book && (
                  <span className="rounded bg-indigo-100 px-2 py-0.5 text-indigo-700">
                    {book.extraction_method} • Conf:{" "}
                    {Math.round((book.extraction_confidence || 0) * 100)}%
                  </span>
                )}
              </div>

              {docUrl ? (
                isImage ? (
                  <img
                    src={docUrl}
                    alt="Invoice Scan"
                    className="max-h-72 w-full rounded border border-slate-200 bg-white object-contain"
                  />
                ) : (
                  <iframe
                    src={docUrl}
                    title="Invoice PDF"
                    className="h-72 w-full rounded border border-slate-200 bg-white"
                  />
                )
              ) : (
                <div className="flex h-40 items-center justify-center text-sm text-slate-400">
                  No purchase invoice document (GSTR-2B only record)
                </div>
              )}
            </div>

            {/* Validation Issues */}
            <div className="rounded-lg border border-slate-200 p-4">
              <h3 className="mb-2 text-sm font-semibold text-slate-800">
                Deterministic Validation Issues ({match.validation_issues?.length || 0})
              </h3>
              {match.validation_issues?.length ? (
                <ul className="space-y-2">
                  {match.validation_issues.map((iss) => (
                    <li
                      key={iss.id}
                      className={`rounded-md border p-2.5 text-xs ${
                        iss.severity === "ERROR"
                          ? "border-rose-200 bg-rose-50 text-rose-800"
                          : "border-amber-200 bg-amber-50 text-amber-800"
                      }`}
                    >
                      <div className="flex items-center gap-1.5 font-semibold">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        [{iss.severity}] {iss.rule_id} ({iss.rule_version})
                      </div>
                      <p className="mt-1">{iss.message}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="flex items-center gap-1.5 text-xs text-emerald-700">
                  <CheckCircle2 className="h-4 w-4" /> All deterministic GST & arithmetic rules passed.
                </p>
              )}
            </div>

            {/* Discrepancy Diffs */}
            {Object.keys(match.discrepancy_details || {}).length > 1 && (
              <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-4">
                <h3 className="mb-2 text-sm font-semibold text-amber-900">
                  Books vs. GSTR-2B Discrepancies
                </h3>
                <pre className="overflow-x-auto rounded bg-white p-2.5 text-xs text-slate-700">
                  {JSON.stringify(match.discrepancy_details, null, 2)}
                </pre>
              </div>
            )}
          </div>

          {/* Right Column: Editable Form + GSTR-2B Reference + Reviewer Actions */}
          <div className="space-y-4">
            {book && (
              <div className="rounded-lg border border-slate-200 p-4">
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-slate-800">
                    Extracted Books Record (Editable)
                  </h3>
                  <span className="text-xs text-slate-400">
                    Raw AI JSON preserved in DB
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-3 text-xs">
                  {[
                    ["supplier_name", "Supplier Name"],
                    ["supplier_gstin", "Supplier GSTIN"],
                    ["invoice_number", "Invoice Number"],
                    ["invoice_date", "Invoice Date (YYYY-MM-DD)"],
                    ["taxable_value", "Taxable Value (INR)"],
                    ["cgst", "CGST (INR)"],
                    ["sgst", "SGST (INR)"],
                    ["igst", "IGST (INR)"],
                    ["invoice_total", "Invoice Total (INR)"],
                  ].map(([key, label]) => (
                    <label key={key} className="block">
                      <span className="font-medium text-slate-600">{label}</span>
                      <input
                        type="text"
                        value={form[key]}
                        onChange={(e) => handleField(key, e.target.value)}
                        className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-slate-900 focus:border-indigo-500 focus:outline-none"
                      />
                    </label>
                  ))}
                </div>

                <button
                  onClick={handleSaveInvoice}
                  disabled={saving}
                  className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Save className="h-3.5 w-3.5" />
                  Save Correction & Re-Validate
                </button>
              </div>
            )}

            {/* GSTR-2B Reference */}
            {g2b && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
                <h3 className="mb-2 text-sm font-semibold text-slate-800">
                  GSTR-2B Portal Reference
                </h3>
                <div className="grid grid-cols-2 gap-2 text-slate-700">
                  <div><span className="text-slate-500">GSTIN:</span> {g2b.supplier_gstin}</div>
                  <div><span className="text-slate-500">Inv No:</span> {g2b.invoice_number}</div>
                  <div><span className="text-slate-500">Date:</span> {g2b.invoice_date}</div>
                  <div><span className="text-slate-500">Taxable:</span> ₹{g2b.taxable_value}</div>
                  <div><span className="text-slate-500">Total Tax:</span> ₹{g2b.total_tax}</div>
                  <div className="font-semibold"><span className="text-slate-500">Total:</span> ₹{g2b.invoice_total}</div>
                </div>
              </div>
            )}

            {/* Reviewer Decision */}
            <div className="rounded-lg border border-slate-200 p-4">
              <h3 className="mb-2 text-sm font-semibold text-slate-800">
                Reviewer Decision
              </h3>
              <textarea
                rows={2}
                placeholder="Add reviewer notes (e.g., 'Emailed supplier for GSTR-1 amendment')..."
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="w-full rounded-md border border-slate-300 p-2 text-xs focus:border-indigo-500 focus:outline-none"
              />
              <div className="mt-3 flex flex-wrap gap-2">
                {[
                  ["ACCEPTED", "Accept ITC", "bg-emerald-600 hover:bg-emerald-700 text-white"],
                  ["FOLLOW_UP", "Mark Follow-Up", "bg-amber-500 hover:bg-amber-600 text-white"],
                  ["REJECTED", "Reject", "bg-rose-600 hover:bg-rose-700 text-white"],
                  ["PENDING", "Reset Pending", "bg-slate-200 hover:bg-slate-300 text-slate-800"],
                ].map(([val, label, cls]) => (
                  <button
                    key={val}
                    disabled={saving}
                    onClick={() => handleSaveAction(val)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${cls} ${
                      action === val ? "ring-2 ring-slate-900 ring-offset-1" : ""
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}