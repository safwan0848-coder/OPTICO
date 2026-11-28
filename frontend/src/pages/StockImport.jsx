import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";

const PAGE_SIZE = 8;

function newRetryId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === "x" ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

function errorMessage(err, fallback) {
  const data = err.response?.data;
  if (data instanceof Blob && data.type.includes("application/json")) return fallback;
  if (!data) return fallback;
  if (typeof data === "string") return data;
  if (data.detail) return data.detail;
  const messages = Object.entries(data)
    .map(([field, value]) => {
      const text = Array.isArray(value) ? value.join(" ") : String(value);
      return `${field}: ${text}`;
    })
    .filter(Boolean);
  return messages.length ? messages.join(" · ") : fallback;
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function escapeCsv(value) {
  return `"${String(value ?? "").replace(/"/g, '""')}"`;
}

function rowStatus(row) {
  return row.errors?.length ? "Needs Fix" : "Valid";
}

export default function StockImportPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const isSuperAdmin = user?.role === "super_admin" || user?.is_superuser;
  const canPost =
    isSuperAdmin || (user?.role === "manager" && Boolean(user?.branch));

  const [branches, setBranches] = useState([]);
  const [branch, setBranch] = useState(
    isSuperAdmin ? "" : user?.branch?.code || "",
  );
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(null);
  const [retryId, setRetryId] = useState(newRetryId);
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [lastConfirm, setLastConfirm] = useState(null);
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [guidelinesOpen, setGuidelinesOpen] = useState(false);
  const fileInputRef = useRef(null);

  const effectiveBranch = isSuperAdmin ? branch : user?.branch?.code || "";
  const canAct = canPost && Boolean(effectiveBranch);
  const canConfirm = Boolean(
    preview?.can_confirm && file && canAct && !previewing && !confirming,
  );

  const handleFailure = useCallback(
    (err, fallback) => {
      if (err.response?.status === 401) {
        clearSession();
        navigate("/login", { replace: true });
        return;
      }
      setError(errorMessage(err, fallback));
    },
    [navigate],
  );

  useEffect(() => {
    if (!isSuperAdmin) return undefined;
    let active = true;
    api
      .get("/branches/")
      .then(({ data }) => {
        if (active) setBranches(Array.isArray(data) ? data : []);
      })
      .catch((err) => handleFailure(err, "Unable to load active branches."));
    return () => {
      active = false;
    };
  }, [handleFailure, isSuperAdmin]);

  const rows = useMemo(() => preview?.rows || [], [preview]);
  const filteredRows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return rows.filter((row) => {
      if (filter === "valid" && row.errors?.length) return false;
      if (filter === "errors" && !row.errors?.length) return false;
      if (!needle) return true;
      return [
        row.identifier,
        row.variant_identifier,
        row.item,
        row.product?.sku,
        row.product?.name,
        row.variant?.sku,
        row.variant?.name,
      ]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(needle));
    });
  }, [filter, query, rows]);

  const totalPages = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const startIndex = (currentPage - 1) * PAGE_SIZE;
  const visibleRows = filteredRows.slice(startIndex, startIndex + PAGE_SIZE);

  useEffect(() => {
    setPage(1);
  }, [filter, query, preview]);

  function resetImport() {
    if (fileInputRef.current) fileInputRef.current.value = "";
    setFile(null);
    setPreview(null);
    setPreviewing(false);
    setConfirming(false);
    setError("");
    setSuccess(null);
    setRetryId(newRetryId());
    setReference("");
    setNote("");
    setLastConfirm(null);
    setFilter("all");
    setQuery("");
    setPage(1);
  }

  function chooseFile(event) {
    const selected = event.target.files?.[0];
    if (!selected) return;
    if (!selected.name.toLowerCase().endsWith(".xlsx")) {
      setError("Choose an .xlsx workbook. Other spreadsheet formats are not supported.");
      event.target.value = "";
      return;
    }
    if (success || lastConfirm) {
      setRetryId(newRetryId());
      setSuccess(null);
      setLastConfirm(null);
      setReference("");
      setNote("");
    }
    setFile(selected);
    setPreview(null);
    setError("");
    setFilter("all");
    setQuery("");
    setPage(1);
  }

  async function downloadTemplate() {
    if (!canAct) {
      setError("Select an active branch before downloading a template.");
      return;
    }
    setDownloading(true);
    setError("");
    try {
      const { data } = await api.get("/stock/imports/template/", {
        params: { branch: effectiveBranch },
        responseType: "blob",
      });
      if (data instanceof Blob && data.type.includes("application/json")) {
        const text = await data.text();
        let message = "Unable to download the template.";
        try {
          message = JSON.parse(text).detail || message;
        } catch {
          // Keep the fallback when the error body is not JSON.
        }
        throw new Error(message);
      }
      downloadBlob(data, `opening-stock-${effectiveBranch}.xlsx`);
    } catch (err) {
      handleFailure(err, "Unable to download the template.");
    } finally {
      setDownloading(false);
    }
  }

  async function runPreview() {
    if (!file || !canAct || previewing) return;
    setPreviewing(true);
    setError("");
    setSuccess(null);
    setLastConfirm(null);
    const form = new FormData();
    if (isSuperAdmin) form.append("branch", effectiveBranch);
    form.append("retry_uuid", retryId);
    form.append("file", file);
    try {
      const { data } = await api.post("/stock/imports/preview/", form);
      setPreview(data);
      if (data.retry_uuid) setRetryId(data.retry_uuid);
      setFilter("all");
      setQuery("");
      setPage(1);
    } catch (err) {
      setPreview(null);
      handleFailure(err, "Unable to validate this workbook.");
    } finally {
      setPreviewing(false);
    }
  }

  const confirmPayload = useCallback(
    () => ({
      ...(isSuperAdmin ? { branch: effectiveBranch } : {}),
      retry_uuid: preview?.retry_uuid || retryId,
      reference: reference.trim(),
      note: note.trim(),
      rows: (preview?.rows || []).map((row) => ({
        row_number: row.row_number,
        identifier: row.identifier,
        variant_identifier: row.variant_identifier || "",
        quantity: row.quantity,
      })),
    }),
    [effectiveBranch, isSuperAdmin, note, preview, reference, retryId],
  );

  async function postConfirm(payload) {
    if (!canAct || confirming || !payload.rows?.length) return;
    setConfirming(true);
    setError("");
    try {
      const { data } = await api.post("/stock/imports/confirm/", payload);
      setSuccess(data);
      setLastConfirm(payload);
    } catch (err) {
      setSuccess(null);
      handleFailure(err, "Unable to confirm this import.");
    } finally {
      setConfirming(false);
    }
  }

  function exportErrors() {
    if (!preview?.errors?.length) return;
    const header = ["Row", "Field", "Message"];
    const lines = [header, ...preview.errors.map((item) => [item.row, item.field, item.message])]
      .map((values) => values.map(escapeCsv).join(","))
      .join("\r\n");
    downloadBlob(
      new Blob([lines], { type: "text/csv;charset=utf-8" }),
      "opening-stock-validation-errors.csv",
    );
  }

  const activeStep = success ? 3 : preview ? 2 : file ? 1 : 0;
  const steps = [
    { label: "Upload File", caption: "Step 01" },
    { label: "Preview & Validation", caption: "Current Step" },
    { label: "Mapping & Rules (Exact Lookup)", caption: "Step 03" },
    { label: "Import Confirmation", caption: "Step 04" },
  ];
  const branchLabel = preview?.branch
    ? `${preview.branch.code} · ${preview.branch.name}`
    : effectiveBranch
      ? `${effectiveBranch}${user?.branch?.name ? ` · ${user.branch.name}` : ""}`
      : "Select an active branch";
  const totalRows = preview?.row_count || 0;
  const validRows = preview?.valid_rows || 0;
  const errorCount = preview?.error_count || 0;
  const validPercent = totalRows ? Math.round((validRows / totalRows) * 100) : 0;
  const errorPercent = totalRows ? Math.round((errorCount / totalRows) * 100) : 0;

  return (
    <AppShell contentClassName="app-content-excel-import">
      <div className="excel-import-page" data-testid="excel-import-page">
        <nav className="ei-breadcrumb" aria-label="Breadcrumb">
          <span>Inventory</span>
          <span className="material-symbols-outlined" aria-hidden="true">chevron_right</span>
          <Link to="/stock">Product Catalog</Link>
          <span className="material-symbols-outlined" aria-hidden="true">chevron_right</span>
          <span aria-current="page">Bulk Excel Import</span>
        </nav>

        <header className="ei-header">
          <div className="ei-header-copy">
            <div className="ei-title-row">
              <h1>Bulk Optical Inventory Import</h1>
              <span className="ei-batch-chip">
                {success ? `Batch #${success.id}` : "Opening stock"}
              </span>
            </div>
            <p>
              Upload a workbook of existing catalog items, validate every row, then
              post opening stock in one auditable batch.
            </p>
          </div>
          <div className="ei-header-actions">
            <button
              type="button"
              className="ei-btn ei-btn-quiet"
              onClick={downloadTemplate}
              disabled={!canAct || downloading}
              data-testid="download-template"
            >
              <span className="material-symbols-outlined" aria-hidden="true">download</span>
              <span>{downloading ? "Preparing…" : "Download Sample Template (.xlsx)"}</span>
            </button>
            <button
              type="button"
              className="ei-btn ei-btn-neutral"
              onClick={() => setGuidelinesOpen((open) => !open)}
              aria-expanded={guidelinesOpen}
            >
              <span className="material-symbols-outlined" aria-hidden="true">help</span>
              <span>Import Guidelines</span>
            </button>
          </div>
        </header>

        {guidelinesOpen && (
          <section className="ei-card ei-guidelines" aria-label="Import guidelines">
            <h2>Opening-stock rules</h2>
            <ul>
              <li>Use exact product or variant SKU/barcode values; identifiers are text, so leading zeros stay intact.</li>
              <li>Variant products require the exact Variant SKU / Barcode column.</li>
              <li>Quantities must be positive whole units. Duplicates, unknown items and existing opening stock are rejected.</li>
              <li>Confirmation revalidates every row and posts one auditable stock movement per row. Reusing the retry ID never posts twice.</li>
            </ul>
          </section>
        )}

        {!canPost && (
          <div className="ei-alert ei-alert-warning" role="status">
            <span className="material-symbols-outlined" aria-hidden="true">lock</span>
            <span>
              <strong>Read-only access.</strong> Billing Staff can review the screen but
              cannot download, preview or post an opening-stock batch.
            </span>
          </div>
        )}
        {isSuperAdmin && canPost && !effectiveBranch && (
          <div className="ei-alert ei-alert-warning" role="status">
            <span className="material-symbols-outlined" aria-hidden="true">storefront</span>
            <span>Select an active target branch before downloading or validating a workbook.</span>
          </div>
        )}
        {error && (
          <div className="ei-alert ei-alert-error" role="alert" data-testid="import-error">
            <span className="material-symbols-outlined" aria-hidden="true">error</span>
            <span>{error}</span>
          </div>
        )}
        {success && (
          <div className="ei-alert ei-alert-success" role="status" data-testid="import-success">
            <span className="material-symbols-outlined" aria-hidden="true">cloud_done</span>
            <span>
              <strong>
                {success.replayed
                  ? "Retry replayed — no duplicate stock movement was created."
                  : `Imported ${success.row_count} ${success.row_count === 1 ? "row" : "rows"} into ${success.branch?.code || effectiveBranch}.`}
              </strong>{" "}
              Batch #{success.id} · Retry ID <code>{success.retry_uuid}</code>
            </span>
            <div className="ei-alert-actions">
              <button
                type="button"
                className="ei-btn ei-btn-quiet ei-btn-small"
                onClick={() => postConfirm(lastConfirm || confirmPayload())}
                disabled={confirming || !lastConfirm}
                data-testid="retry-same-import"
              >
                Retry same import
              </button>
              <button
                type="button"
                className="ei-btn ei-btn-quiet ei-btn-small"
                onClick={resetImport}
              >
                Start a new import
              </button>
            </div>
          </div>
        )}

        <section className="ei-card ei-stepper" aria-label="Import progress">
          {steps.map((step, index) => {
            const state = index < activeStep ? "done" : index === activeStep ? "active" : "upcoming";
            return (
              <div key={step.label} className={`ei-step ei-step-${state}`}>
                <span className="ei-step-icon" aria-hidden="true">
                  {state === "done" ? (
                    <span className="material-symbols-outlined">check</span>
                  ) : state === "active" && index === 2 ? (
                    <span className="material-symbols-outlined">verified</span>
                  ) : (
                    index + 1
                  )}
                </span>
                <span className="ei-step-copy">
                  <small>{state === "active" ? step.caption : index === 2 && state === "done" ? "Step 03" : step.caption}</small>
                  <strong>{step.label}</strong>
                </span>
                {state === "active" && <span className="ei-step-sheen" aria-hidden="true" />}
              </div>
            );
          })}
        </section>

        <section className="ei-card ei-scope-card">
          <div>
            <h2>Import scope</h2>
            <p>
              The destination branch is resolved by the server. Branch users can only
              post to their assigned branch.
            </p>
          </div>
          <label className="ei-scope-field">
            <span>Target branch</span>
            <select
              value={branch}
              disabled={!isSuperAdmin || !canPost}
              onChange={(event) => {
                setBranch(event.target.value);
                setPreview(null);
                setError("");
                setSuccess(null);
                setLastConfirm(null);
              }}
              data-testid="branch-select"
            >
              {isSuperAdmin ? (
                <>
                  <option value="">Select an active branch…</option>
                  {branches.map((item) => (
                    <option key={item.id} value={item.code}>
                      {item.name} ({item.code})
                    </option>
                  ))}
                </>
              ) : (
                <option value={effectiveBranch || "assigned"}>
                  {branchLabel}
                </option>
              )}
            </select>
          </label>
          <span className="ei-scope-chip">
            <span className="material-symbols-outlined" aria-hidden="true">storefront</span>
            {isSuperAdmin ? "Super Admin · branch selection" : "Manager · assigned branch"}
          </span>
        </section>

        <section className="ei-intake-grid">
          <article className="ei-card ei-file-card">
            <div className="ei-file-main">
              <span className={`ei-file-icon ${preview ? "ei-file-icon-valid" : ""}`} aria-hidden="true">
                <span className="material-symbols-outlined">description</span>
              </span>
              <div className="ei-file-copy">
                <div className="ei-file-status-row">
                  <span className="ei-label-sm">Uploaded file</span>
                  <span className="ei-dot" aria-hidden="true" />
                  <span className="ei-label-sm ei-muted">
                    {preview ? "Validated" : file ? "Ready to validate" : "Awaiting file"}
                  </span>
                </div>
                <strong className="ei-file-name" title={file?.name || ""} data-testid="uploaded-file-name">
                  {file?.name || "No workbook selected"}
                </strong>
                <span className="ei-file-meta">
                  {file ? formatBytes(file.size) : "Download the sample template to begin"}
                  {" · "}
                  Target Store: <strong>{branchLabel}</strong>
                </span>
              </div>
            </div>
            <div className="ei-file-footer">
              <span className="ei-file-target">
                <span className="material-symbols-outlined" aria-hidden="true">storefront</span>
                <span>{branchLabel}</span>
              </span>
              <div className="ei-file-actions">
                <button
                  type="button"
                  className="ei-btn ei-btn-small ei-btn-neutral"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={!canAct}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">sync</span>
                  {file ? "Replace File" : "Choose File"}
                </button>
                <button
                  type="button"
                  className="ei-btn ei-btn-small ei-btn-primary"
                  onClick={runPreview}
                  disabled={!file || !canAct || previewing}
                  data-testid="preview-workbook"
                >
                  {previewing ? "Validating…" : "Preview workbook"}
                </button>
              </div>
            </div>
            <input
              ref={fileInputRef}
              className="ei-file-input"
              type="file"
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={chooseFile}
              data-testid="file-input"
            />
            <p className="ei-retry-line">
              Retry ID <code data-testid="retry-id">{retryId}</code> · reused for preview
              and confirmation
            </p>
          </article>

          <div className="ei-metrics" aria-label="Validation metrics">
            <article className="ei-card ei-metric">
              <div className="ei-metric-head">
                <span className="ei-label-sm">Total rows parsed</span>
                <span className="ei-metric-icon" aria-hidden="true">
                  <span className="material-symbols-outlined">table_rows</span>
                </span>
              </div>
              <div className="ei-metric-value-row">
                <strong data-testid="total-rows">{totalRows}</strong>
                <span>items in spreadsheet</span>
              </div>
              <div className="ei-progress"><span style={{ width: totalRows ? "100%" : "0%" }} /></div>
            </article>
            <article className="ei-card ei-metric">
              <div className="ei-metric-head">
                <span className="ei-label-sm ei-ready-label">Ready to import</span>
                <span className="ei-metric-icon ei-metric-icon-ready" aria-hidden="true">
                  <span className="material-symbols-outlined">check</span>
                </span>
              </div>
              <div className="ei-metric-value-row">
                <strong data-testid="valid-rows">{validRows}</strong>
                <span className="ei-clean-badge">{validPercent}% clean</span>
              </div>
              <div className="ei-progress"><span className="ei-progress-ready" style={{ width: `${validPercent}%` }} /></div>
            </article>
            <article className="ei-card ei-metric">
              <div className="ei-metric-head">
                <span className="ei-label-sm ei-error-label">Action required</span>
                <span className="ei-metric-icon ei-metric-icon-error" aria-hidden="true">
                  <span className="material-symbols-outlined">warning</span>
                </span>
              </div>
              <div className="ei-metric-value-row">
                <strong className="ei-error-text" data-testid="error-count">{errorCount}</strong>
                <span className="ei-error-text">{errorCount ? `${errorCount} issue${errorCount === 1 ? "" : "s"}` : "No issues"}</span>
              </div>
              <div className="ei-progress"><span className="ei-progress-error" style={{ width: `${errorPercent}%` }} /></div>
            </article>
          </div>
        </section>

        <section className="ei-card ei-table-card">
          <div className="ei-table-toolbar">
            <div className="ei-filter-group">
              <span className="ei-label-md">Filter view:</span>
              <button
                type="button"
                className={`ei-filter-btn ${filter === "all" ? "ei-filter-btn-active" : ""}`}
                onClick={() => setFilter("all")}
              >
                All Rows ({rows.length})
              </button>
              <button
                type="button"
                className={`ei-filter-btn ${filter === "valid" ? "ei-filter-btn-active" : ""}`}
                onClick={() => setFilter("valid")}
              >
                <span className="ei-status-dot" aria-hidden="true" />
                Valid Only ({validRows})
              </button>
              <button
                type="button"
                className={`ei-filter-btn ei-filter-btn-error ${filter === "errors" ? "ei-filter-btn-active" : ""}`}
                onClick={() => setFilter("errors")}
              >
                <span className="material-symbols-outlined" aria-hidden="true">error</span>
                Needs Fix ({errorCount})
              </button>
            </div>
            <div className="ei-table-tools">
              <label className="ei-search">
                <span className="material-symbols-outlined" aria-hidden="true">filter_list</span>
                <input
                  type="search"
                  value={query}
                  placeholder="Filter by SKU, item or variant…"
                  onChange={(event) => setQuery(event.target.value)}
                  aria-label="Filter preview rows"
                  data-testid="row-search"
                />
              </label>
            </div>
          </div>

          <div className="ei-table-scroll">
            <table className="ei-table">
              <thead>
                <tr>
                  <th className="ei-col-row">Row</th>
                  <th className="ei-col-status">Status</th>
                  <th>Product / Model / SKU</th>
                  <th>Variant</th>
                  <th className="ei-col-qty">Qty</th>
                  <th className="ei-col-balance">Current → Proposed</th>
                  <th>Validation diagnostics</th>
                </tr>
              </thead>
              <tbody>
                {!preview && (
                  <tr>
                    <td colSpan={7}>
                      <div className="ei-empty" data-testid="preview-empty">
                        <span className="material-symbols-outlined" aria-hidden="true">upload_file</span>
                        <strong>No workbook preview yet</strong>
                        <span>Choose an .xlsx file and select “Preview workbook” to validate rows without writing stock.</span>
                      </div>
                    </td>
                  </tr>
                )}
                {preview && !visibleRows.length && (
                  <tr>
                    <td colSpan={7}>
                      <div className="ei-empty">No rows match the current filter.</div>
                    </td>
                  </tr>
                )}
                {visibleRows.map((row) => {
                  const invalid = Boolean(row.errors?.length);
                  return (
                    <tr
                      key={row.row_number}
                      className={invalid ? "ei-row-invalid" : ""}
                      data-testid={`preview-row-${row.row_number}`}
                    >
                      <td className="ei-row-number">#{String(row.row_number).padStart(2, "0")}</td>
                      <td>
                        <span className={`ei-status-pill ${invalid ? "ei-status-error" : "ei-status-valid"}`}>
                          <span className="material-symbols-outlined" aria-hidden="true">
                            {invalid ? "error" : "check_circle"}
                          </span>
                          {rowStatus(row)}
                        </span>
                      </td>
                      <td>
                        <div className="ei-cell-stack">
                          <strong>{row.item || "Unresolved catalog item"}</strong>
                          <span className="ei-mono">{row.identifier || "—"}</span>
                        </div>
                      </td>
                      <td>
                        {row.variant ? (
                          <div className="ei-cell-stack">
                            <strong>{row.variant.name}</strong>
                            <span className="ei-mono">{row.variant.sku}</span>
                          </div>
                        ) : row.variant_identifier ? (
                          <span className="ei-mono">{row.variant_identifier}</span>
                        ) : (
                          <span className="ei-muted">Standard / no variant</span>
                        )}
                      </td>
                      <td className="ei-qty">{row.quantity ?? "—"}</td>
                      <td className="ei-mono ei-balance">
                        {row.current_quantity ?? 0} → {row.proposed_quantity ?? "—"}
                      </td>
                      <td>
                        {invalid ? (
                          <div className="ei-diagnostics" data-testid={`row-errors-${row.row_number}`}>
                            {row.errors.map((item, index) => (
                              <div key={`${item.field}-${index}`} className="ei-diagnostic">
                                <span className="material-symbols-outlined" aria-hidden="true">error</span>
                                <span>{item.message}</span>
                                <small>{item.field}</small>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <span className="ei-diagnostic-ok">
                            <span className="material-symbols-outlined" aria-hidden="true">task_alt</span>
                            Opening stock ready for this branch item
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="ei-table-footer">
            <span>
              {filteredRows.length
                ? `Showing ${startIndex + 1}–${Math.min(startIndex + PAGE_SIZE, filteredRows.length)} of ${filteredRows.length} rows`
                : `Showing 0 of ${rows.length} rows`}
            </span>
            <div className="ei-pagination">
              <button
                type="button"
                onClick={() => setPage((value) => Math.max(1, value - 1))}
                disabled={currentPage === 1}
                aria-label="Previous page"
              >
                <span className="material-symbols-outlined" aria-hidden="true">chevron_left</span>
              </button>
              <span className="ei-page-current">{currentPage}</span>
              <button
                type="button"
                onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
                disabled={currentPage === totalPages}
                aria-label="Next page"
              >
                <span className="material-symbols-outlined" aria-hidden="true">chevron_right</span>
              </button>
            </div>
          </div>
        </section>

        <section className="ei-card ei-confirm-card">
          <div className="ei-confirm-left">
            <div className="ei-confirm-title">
              <span className="material-symbols-outlined" aria-hidden="true">tune</span>
              <div>
                <h2>Post-import rules</h2>
                <p>These rules are enforced by the server during confirmation.</p>
              </div>
            </div>
            <div className="ei-rule-grid">
              <div className="ei-rule">
                <span className="material-symbols-outlined" aria-hidden="true">check_box</span>
                <span>Exact catalog SKU / barcode lookup</span>
              </div>
              <div className="ei-rule">
                <span className="material-symbols-outlined" aria-hidden="true">check_box</span>
                <span>One audited movement per row</span>
              </div>
              <div className="ei-rule">
                <span className="material-symbols-outlined" aria-hidden="true">check_box</span>
                <span>Whole-batch rejection on any row error</span>
              </div>
              <div className="ei-rule">
                <span className="material-symbols-outlined" aria-hidden="true">check_box</span>
                <span>Retry-safe posting with one batch ID</span>
              </div>
            </div>
            <div className="ei-detail-grid">
              <label className="ei-field">
                <span>Reference / document</span>
                <input
                  type="text"
                  maxLength={120}
                  value={reference}
                  placeholder="e.g. OPENING-2026-11"
                  onChange={(event) => setReference(event.target.value)}
                  disabled={!canAct}
                />
              </label>
              <label className="ei-field">
                <span>Audit note</span>
                <input
                  type="text"
                  value={note}
                  placeholder="Optional note for this batch"
                  onChange={(event) => setNote(event.target.value)}
                  disabled={!canAct}
                />
              </label>
            </div>
          </div>
          <div className="ei-confirm-actions">
            <button type="button" className="ei-btn ei-btn-neutral" onClick={resetImport}>
              Cancel &amp; Discard
            </button>
            <button
              type="button"
              className="ei-btn ei-btn-neutral"
              onClick={exportErrors}
              disabled={!errorCount}
            >
              <span className="material-symbols-outlined" aria-hidden="true">file_download</span>
              Export error rows
            </button>
            <button
              type="button"
              className="ei-btn ei-btn-primary ei-btn-confirm"
              onClick={() => postConfirm(confirmPayload())}
              disabled={!canConfirm}
              aria-disabled={!canConfirm}
              data-testid="confirm-import"
            >
              <span className="material-symbols-outlined" aria-hidden="true">cloud_done</span>
              <span>
                {confirming
                  ? "Posting…"
                  : `Confirm & Import ${validRows} ${validRows === 1 ? "Product" : "Products"}`}
              </span>
            </button>
            {!canConfirm && preview && (
              <p className="ei-confirm-hint">Fix every validation error before confirming.</p>
            )}
          </div>
        </section>
      </div>
    </AppShell>
  );
}
