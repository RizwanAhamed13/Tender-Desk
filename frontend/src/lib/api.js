const BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export async function fetchDocuments(docType = null, tag = null, dimension = null, value = null) {
  const params = new URLSearchParams();
  if (docType) params.set('type', docType);
  if (tag) params.set('tag', tag);
  if (dimension) params.set('dimension', dimension);
  if (value) params.set('value', value);
  const qs = params.toString() ? '?' + params.toString() : '';
  const r = await fetch(`${BASE}/documents${qs}`);
  if (!r.ok) throw new Error('Failed to load documents');
  return r.json();
}

export async function fetchTags() {
  const r = await fetch(`${BASE}/tags`);
  if (!r.ok) throw new Error('Failed to load tags');
  return r.json();
}

export async function fetchTagsConfig() {
  const r = await fetch(`${BASE}/tags/config`);
  if (!r.ok) throw new Error('Failed to load tags config');
  return r.json();
}

export async function fetchPerspectives() {
  const r = await fetch(`${BASE}/tags/perspectives`);
  if (!r.ok) throw new Error('Failed to load perspectives');
  return r.json();
}

export async function fetchCounts() {
  const r = await fetch(`${BASE}/documents/counts`);
  if (!r.ok) throw new Error('Failed to load counts');
  return r.json();
}

export async function uploadFile(file) {
  const fd = new FormData();
  fd.append('file', file);
  const r = await fetch(`${BASE}/upload`, { method: 'POST', body: fd });
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: `HTTP ${r.status}` }));
    throw new Error(err.detail || 'Upload failed');
  }
  return r.json();
}

export async function searchDocuments(query, limit = 10) {
  const r = await fetch(`${BASE}/search`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit }),
  });
  if (!r.ok) throw new Error('Search failed');
  return r.json();
}

export async function deleteDocument(id) {
  const r = await fetch(`${BASE}/documents/${id}`, { method: 'DELETE' });
  if (!r.ok) throw new Error('Delete failed');
}

export async function fetchDocumentText(id) {
  const r = await fetch(`${BASE}/documents/${id}/text`);
  if (!r.ok) throw new Error('Could not retrieve document text');
  return r.json();
}

export async function fetchDocumentStatus(id) {
  const r = await fetch(`${BASE}/documents/${id}/status`);
  if (!r.ok) throw new Error('Status fetch failed');
  return r.json();
}

export async function fetchDocumentInsights(id) {
  const r = await fetch(`${BASE}/documents/${id}/insights`);
  if (!r.ok) throw new Error('Insights fetch failed');
  return r.json();
}

export function downloadUrl(id) {
  return `${BASE}/documents/${id}/download`;
}

async function tenderRequest(path, { method = 'GET', body, apiKey } = {}) {
  const headers = {};
  if (body) headers['Content-Type'] = 'application/json';
  if (apiKey) headers['X-Gemini-API-Key'] = apiKey;
  const response = await fetch(`${BASE}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: `Request failed (${response.status})` }));
    const detail = typeof error.detail === 'string' ? error.detail : error.detail?.message;
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return response.json();
}

export function fetchTenderConfig() {
  return tenderRequest('/tender/config');
}

export function analyseTenderIntake(message, details, apiKey) {
  return tenderRequest('/tender/intake', {
    method: 'POST',
    body: { message, details },
    apiKey,
  });
}

export async function analyseTenderPdf(file, details, apiKey) {
  const form = new FormData();
  form.append('file', file);
  form.append('details_json', JSON.stringify(details || {}));
  const headers = {};
  if (apiKey) headers['X-Gemini-API-Key'] = apiKey;
  const response = await fetch(`${BASE}/tender/intake/pdf`, {
    method: 'POST',
    headers,
    body: form,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: `Request failed (${response.status})` }));
    const detail = typeof error.detail === 'string' ? error.detail : error.detail?.message;
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return response.json();
}

export function validateTenderDetails(details) {
  return tenderRequest('/tender/validate', {
    method: 'POST',
    body: { details },
  });
}

export function generateTender(details, apiKey) {
  return tenderRequest('/tender/generate', {
    method: 'POST',
    body: { details },
    apiKey,
  });
}

export async function downloadTenderPdf(tender) {
  const response = await fetch(`${BASE}/tender/export/pdf`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tender }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || 'Could not create PDF');
  }
  return response.blob();
}
