import { useEffect, useState } from "react";
import {
  Building2,
  Upload,
  RefreshCw,
  Download,
  CheckCircle2,
  AlertTriangle,
  Sparkles,
  History,
  FileSpreadsheet,
} from "lucide-react";
import {
  getBusinesses,
  getDashboard,
  loadDemoDataset,
  uploadInvoices,
  uploadGstr2b,
  runReconcile,
  getExportUrl,
} from "./api";
import ReviewerModal from "./components/ReviewerModal";

const STATUS_BADGE = {
  EXACT_MATCH: "bg-emerald-100 text-emerald-800",
  FUZZY_MATCH: "bg-sky-100 text-sky-800",
  VALUE_MISMATCH: "bg-amber-100 text-amber-800",
  MISSING_IN_2B: "bg-rose-100 text-rose-800",
  MISSING_IN_BOOKS: "bg-purple-100 text-purple-800",
};

const ACTION_BADGE = {
  ACCEPTED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  FOLLOW_UP: "bg-amber-50 text-amber-700 border-amber-200",
  REJECTED: "bg-rose-50 text-rose-700 border-rose-200",
  PENDING: "bg-slate-100 text-slate-600 border-slate-200",
};

export default function App() {
  const [businesses, setBusinesses] = useState([]);
  const [selectedBiz, setSelectedBiz] = useState(1);
  const [period, setPeriod] = useState("2026-11");
  const [dashboard, setDashboard] = useState(null);
  const [filter, setFilter] = useState("ALL");
  const [includeScans, setIncludeScans] = useState(false);
  const [loadingMsg, setLoadingMsg] = useState("");
  const [activeMatch, setActiveMatch] = useState(null);

  const refreshDashboard = async (bizId = selectedBiz, per = period) => {
    const data = await getDashboard(bizId, per);
    setDashboard(data);
  };

  useEffect(() => {
    getBusinesses().then((list) => {
      setBusinesses(list);
      if (list.length) {
        setSelectedBiz(list[0].id);
        refreshDashboard(list[0].id, period);
      }
    });
  }, []);

  useEffect(() => {
    if (selectedBiz) refreshDashboard(selectedBiz, period);
  }, [selectedBiz, period]);

  const withLoading = async (msg, fn) => {
    setLoadingMsg(msg);
    try {
      await fn();
      await refreshDashboard();
    } catch (err) {
      alert(err?.response?.data?.detail || err.message || "Operation failed");
    } finally {
      setLoadingMsg("");
    }
  };

  const handleLoadDemo = () =>
    withLoading(
      includeScans
        ? "Loading 30 invoices (including 5 Gemini Vision scans) & reconciling..."
        : "Loading 27 native PDFs + GSTR-2B & reconciling...",
      async () => {
        await loadDemoDataset(selectedBiz, period, includeScans);
        await runReconcile(selectedBiz, period);
      }
    );

  const handleInvoiceUpload = (e) => {
    const files = e.target.files;
    if (!files?.length) return;
    withLoading(`Extracting & validating ${files.length} invoice(s)...`, async () => {
      await uploadInvoices(selectedBiz, period, files);
    });
    e.target.value = "";
  };

  const handleGstr2bUpload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    withLoading(`Importing GSTR-2B (${file.name})...`, async () => {
      await uploadGstr2b(selectedBiz, period, file);
    });
    e.target.value = "";
  };

  const handleReconcile = () =>
    withLoading("Running deterministic + RapidFuzz reconciliation...", async () => {
      await runReconcile(selectedBiz, period);
    });

  const summary = dashboard?.summary;
  const matches = dashboard?.matches || [];
  const history = dashboard?.correction_history || [];

  const filteredMatches =
    filter === "ALL" ? matches : matches.filter((m) => m.match_status === filter);

  const fmtINR = (n) =>
    `₹${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Top Navbar */}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              <FileSpreadsheet className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-slate-900">
                GST-Recon AI
              </h1>
              <p className="text-xs text-slate-500">
                Assisted Purchase Invoice Extraction & GSTR-2B Reconciliation
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs">
              <Building2 className="h-4 w-4 text-slate-500" />
              <select
                value={selectedBiz}
                onChange={(e) => setSelectedBiz(Number(e.target.value))}
                className="bg-transparent font-medium text-slate-800 focus:outline-none"
              >
                {businesses.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.legal_name} ({b.gstin})
                  </option>
                ))}
              </select>
            </div>

            <input
              type="month"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-800"
            />
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-6">
        {/* Action Bar */}
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex flex-wrap items-center gap-2.5">
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              <Upload className="h-3.5 w-3.5 text-indigo-600" />
              Upload Invoices (PDF/Img)
              <input
                type="file"
                multiple
                accept=".pdf,.png,.jpg,.jpeg"
                onChange={handleInvoiceUpload}
                className="hidden"
              />
            </label>

            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              <Upload className="h-3.5 w-3.5 text-emerald-600" />
              Upload GSTR-2B (CSV/JSON)
              <input
                type="file"
                accept=".csv,.json"
                onChange={handleGstr2bUpload}
                className="hidden"
              />
            </label>

            <button
              onClick={handleReconcile}
              disabled={!!loadingMsg}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Reconcile
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1.5 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={includeScans}
                onChange={(e) => setIncludeScans(e.target.checked)}
                className="rounded border-slate-300"
              />
              Include 5 Gemini Scans
            </label>

            <button
              onClick={handleLoadDemo}
              disabled={!!loadingMsg}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5 text-amber-400" />
              Load Demo Dataset
            </button>

            <a
              href={getExportUrl(selectedBiz, period, "xlsx")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-600 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
            >
              <Download className="h-3.5 w-3.5" />
              Export Excel
            </a>

            <a
              href={getExportUrl(selectedBiz, period, "csv")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              CSV
            </a>
          </div>
        </section>

        {loadingMsg && (
          <div className="flex items-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs font-medium text-indigo-800">
            <RefreshCw className="h-4 w-4 animate-spin" />
            {loadingMsg}
          </div>
        )}

        {/* KPI Cards */}
        {summary && (
          <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <p className="text-xs font-medium text-slate-500">Records Loaded</p>
              <p className="mt-1 text-2xl font-bold text-slate-900">
                {summary.books_invoice_count}{" "}
                <span className="text-sm font-normal text-slate-400">
                  vs {summary.gstr2b_invoice_count} in 2B
                </span>
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Books Total: {fmtINR(summary.books_grand_total)}
              </p>
            </div>

            <div className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-4 shadow-xs">
              <p className="text-xs font-medium text-emerald-700">Eligible ITC (Matched)</p>
              <p className="mt-1 text-2xl font-bold text-emerald-800">
                {fmtINR(summary.eligible_itc)}
              </p>
              <p className="mt-1 text-xs text-emerald-600">
                Exact: {summary.match_status_counts?.EXACT_MATCH || 0} • Fuzzy:{" "}
                {summary.match_status_counts?.FUZZY_MATCH || 0}
              </p>
            </div>

            <div className="rounded-xl border border-rose-200 bg-rose-50/40 p-4 shadow-xs">
              <p className="text-xs font-medium text-rose-700">ITC At Risk</p>
              <p className="mt-1 text-2xl font-bold text-rose-800">
                {fmtINR(summary.at_risk_itc)}
              </p>
              <p className="mt-1 text-xs text-rose-600">
                Mismatch: {summary.match_status_counts?.VALUE_MISMATCH || 0} • Missing 2B:{" "}
                {summary.match_status_counts?.MISSING_IN_2B || 0}
              </p>
            </div>

            <div className="rounded-xl border border-amber-200 bg-amber-50/40 p-4 shadow-xs">
              <p className="text-xs font-medium text-amber-700">Open Validation Issues</p>
              <p className="mt-1 text-2xl font-bold text-amber-800">
                {summary.open_validation_issues}
              </p>
              <p className="mt-1 text-xs text-amber-600">
                Deterministic Rule Engine v1.0-gst2026
              </p>
            </div>
          </section>
        )}

        {/* Filter Tabs + Reconciliation Table */}
        <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
            <div className="flex flex-wrap gap-1.5">
              {[
                ["ALL", "All"],
                ["EXACT_MATCH", "Exact Match"],
                ["FUZZY_MATCH", "Fuzzy Match"],
                ["VALUE_MISMATCH", "Value Mismatch"],
                ["MISSING_IN_2B", "Missing in 2B"],
                ["MISSING_IN_BOOKS", "Missing in Books"],
              ].map(([key, label]) => (
                <button
                  key={key}
                  onClick={() => setFilter(key)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    filter === key
                      ? "bg-slate-900 text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <span className="text-xs text-slate-500">
              Showing {filteredMatches.length} of {matches.length} records
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <tr>
                  <th className="px-4 py-3 font-semibold">Supplier</th>
                  <th className="px-4 py-3 font-semibold">Books Inv #</th>
                  <th className="px-4 py-3 font-semibold">GSTR-2B Inv #</th>
                  <th className="px-4 py-3 font-semibold text-right">Books Total</th>
                  <th className="px-4 py-3 font-semibold text-right">2B Total</th>
                  <th className="px-4 py-3 font-semibold">Status</th>
                  <th className="px-4 py-3 font-semibold">Validation</th>
                  <th className="px-4 py-3 font-semibold">Decision</th>
                  <th className="px-4 py-3 font-semibold text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredMatches.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-10 text-center text-slate-400">
                      No records yet. Click <strong>Load Demo Dataset</strong> or upload invoices + GSTR-2B.
                    </td>
                  </tr>
                ) : (
                  filteredMatches.map((m) => {
                    const b = m.books_invoice;
                    const g = m.gstr2b_invoice;
                    const issueCount = m.validation_issues?.length || 0;
                    return (
                      <tr key={m.id} className="hover:bg-slate-50/80">
                        <td className="px-4 py-3">
                          <div className="font-medium text-slate-900">
                            {b?.supplier_name || g?.supplier_name || "—"}
                          </div>
                          <div className="font-mono text-[11px] text-slate-500">
                            {b?.supplier_gstin || g?.supplier_gstin}
                          </div>
                        </td>
                        <td className="px-4 py-3 font-mono">{b?.invoice_number || "—"}</td>
                        <td className="px-4 py-3 font-mono">{g?.invoice_number || "—"}</td>
                        <td className="px-4 py-3 text-right font-medium">
                          {b ? fmtINR(b.invoice_total) : "—"}
                        </td>
                        <td className="px-4 py-3 text-right font-medium">
                          {g ? fmtINR(g.invoice_total) : "—"}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`inline-block rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                              STATUS_BADGE[m.match_status] || "bg-slate-100"
                            }`}
                          >
                            {m.match_status.replaceAll("_", " ")}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          {issueCount > 0 ? (
                            <span className="inline-flex items-center gap-1 text-rose-600 font-semibold">
                              <AlertTriangle className="h-3.5 w-3.5" /> {issueCount} issue(s)
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-emerald-600">
                              <CheckCircle2 className="h-3.5 w-3.5" /> Clean
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`inline-block rounded border px-2 py-0.5 text-[11px] font-medium ${
                              ACTION_BADGE[m.reviewer_action] || ACTION_BADGE.PENDING
                            }`}
                          >
                            {m.reviewer_action || "PENDING"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            onClick={() => setActiveMatch(m)}
                            className="rounded-md bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                          >
                            Inspect / Edit
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Correction Audit History */}
        {history.length > 0 && (
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
            <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <History className="h-4 w-4 text-indigo-600" />
              Human Correction Audit Log ({history.length})
            </h2>
            <div className="space-y-1.5 text-xs">
              {history.map((h) => (
                <div
                  key={h.id}
                  className="flex flex-wrap items-center justify-between rounded-md bg-slate-50 px-3 py-2 text-slate-700"
                >
                  <span>
                    <strong>{h.invoice_number}</strong> • changed{" "}
                    <code className="rounded bg-slate-200 px-1">{h.field_name}</code> from{" "}
                    <span className="text-rose-600 line-through">{h.old_value}</span> →{" "}
                    <span className="font-semibold text-emerald-700">{h.new_value}</span>
                  </span>
                  <span className="text-slate-400">
                    {h.reviewer} • {h.changed_at}
                  </span>
                </div>
              ))}
            </div>
          </section>
        )}

        <footer className="pb-6 text-center text-[11px] text-slate-400">
          Draft reconciliation workflow for MSME & CA review only. Does not autonomously file GST returns.
        </footer>
      </main>

      {activeMatch && (
        <ReviewerModal
          match={activeMatch}
          onClose={() => setActiveMatch(null)}
          onSaved={async (shouldReconcile) => {
            if (shouldReconcile) await runReconcile(selectedBiz, period);
            await refreshDashboard();
            setActiveMatch(null);
          }}
        />
      )}
    </div>
  );
}