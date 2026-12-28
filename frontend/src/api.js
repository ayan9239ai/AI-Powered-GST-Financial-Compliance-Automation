import axios from "axios";

export const API_BASE = "http://127.0.0.1:8000";

const client = axios.create({
  baseURL: API_BASE,
});

export const getBusinesses = () => client.get("/api/businesses").then((r) => r.data);

export const createBusiness = (payload) =>
  client.post("/api/businesses", payload).then((r) => r.data);

export const getDashboard = (businessId, period) =>
  client
    .get(`/api/workspaces/${businessId}/dashboard`, { params: { period } })
    .then((r) => r.data);

export const loadDemoDataset = (businessId, period, includeScans = true) =>
  client
    .post(`/api/workspaces/${businessId}/load-demo-dataset`, null, {
      params: { period, include_scans: includeScans },
    })
    .then((r) => r.data);

export const uploadInvoices = (businessId, period, files) => {
  const form = new FormData();
  form.append("period", period);
  for (const file of files) {
    form.append("files", file);
  }
  return client
    .post(`/api/workspaces/${businessId}/upload-invoices`, form)
    .then((r) => r.data);
};

export const uploadGstr2b = (businessId, period, file) => {
  const form = new FormData();
  form.append("period", period);
  form.append("file", file);
  return client
    .post(`/api/workspaces/${businessId}/upload-gstr2b`, form)
    .then((r) => r.data);
};

export const runReconcile = (businessId, period) =>
  client
    .post(`/api/workspaces/${businessId}/reconcile`, null, { params: { period } })
    .then((r) => r.data);

export const patchInvoice = (invoiceId, payload) =>
  client.patch(`/api/invoices/${invoiceId}`, payload).then((r) => r.data);

export const patchMatchAction = (matchId, payload) =>
  client.patch(`/api/matches/${matchId}/action`, payload).then((r) => r.data);

export const getDocumentUrl = (documentId) =>
  `${API_BASE}/api/documents/${documentId}/file`;

export const getExportUrl = (businessId, period, fmt = "xlsx") =>
  `${API_BASE}/api/workspaces/${businessId}/export?period=${encodeURIComponent(
    period
  )}&fmt=${fmt}`;