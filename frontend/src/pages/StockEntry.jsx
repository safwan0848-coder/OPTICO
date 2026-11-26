import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";

function newRetryId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === "x" ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

function initialForm() {
  return {
    query: "",
    product: null,
    variant: null,
    quantity: "1",
    entryType: "stock_received",
    reference: "",
    note: "",
  };
}

function errorMessage(err, fallback) {
  const data = err.response?.data;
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

function variantLabel(variant) {
  if (!variant) return "Standard / no variant";
  const attributes = Object.entries(variant.attributes || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join(" · ");
  return attributes ? `${variant.name} · ${attributes}` : variant.name;
}

export default function StockEntryPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const isSuperAdmin = user?.role === "super_admin" || user?.is_superuser;
  const canPost =
    isSuperAdmin || (user?.role === "manager" && Boolean(user?.branch));

  const [branches, setBranches] = useState([]);
  const [branch, setBranch] = useState("");
  const [form, setForm] = useState(initialForm);
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [lookupRows, setLookupRows] = useState([]);
  const [lookupLoading, setLookupLoading] = useState(false);
  const [lookupMessage, setLookupMessage] = useState(
    "Enter a product name, SKU or barcode to search.",
  );
  const [preview, setPreview] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewRevision, setPreviewRevision] = useState(0);
  const [retryId, setRetryId] = useState(newRetryId);
  const [lastSubmission, setLastSubmission] = useState(null);
  const [result, setResult] = useState(null);
  const [submitError, setSubmitError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [lookupError, setLookupError] = useState(false);
  const [lookupRevision, setLookupRevision] = useState(0);
  const [previewError, setPreviewError] = useState("");
  const [failedSubmission, setFailedSubmission] = useState(null);

  const branchCode = isSuperAdmin ? branch : user?.branch?.code || "";
  const quantityNumber = Number(form.quantity);
  const quantityValid =
    String(form.quantity).trim() !== "" &&
    Number.isInteger(quantityNumber) &&
    quantityNumber > 0;
  const itemReady = Boolean(
    form.product &&
      (!form.product.has_variants || form.variant) &&
      branchCode &&
      canPost &&
      quantityValid,
  );

  const handleFailure = useCallback(
    (err) => {
      if (err.response?.status === 401) {
        clearSession();
        navigate("/login", { replace: true });
        return;
      }
      setLoadError(errorMessage(err, "Unable to load stock data."));
    },
    [navigate],
  );

  const branchParams = useCallback(
    (params = {}) => (isSuperAdmin ? { branch: branchCode, ...params } : params),
    [branchCode, isSuperAdmin],
  );

  useEffect(() => {
    if (!isSuperAdmin) return;
    let active = true;
    api
      .get("/branches/")
      .then(({ data }) => {
        if (active) setBranches(Array.isArray(data) ? data : []);
      })
      .catch(handleFailure);
    return () => {
      active = false;
    };
  }, [handleFailure, isSuperAdmin]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(form.query.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [form.query]);

  useEffect(() => {
    let active = true;
    if (!canPost || !branchCode || !debouncedQuery) {
      setLookupRows([]);
      setLookupLoading(false);
      setLookupError(false);
      setLookupMessage(
        !canPost
          ? "Stock search is unavailable for your role."
          : !branchCode
            ? "Select a branch before searching stock items."
            : "Enter a product name, SKU or barcode to search.",
      );
      return () => {
        active = false;
      };
    }
    setLookupLoading(true);
    setLookupError(false);
    setLookupMessage("");
    api
      .get("/stock/items/", { params: branchParams({ q: debouncedQuery }) })
      .then(({ data }) => {
        if (!active) return;
        const products = Array.isArray(data.products) ? data.products : [];
        setLookupRows(products);
        setLookupMessage(
          products.length ? "" : "No active catalog items matched that search.",
        );
      })
      .catch((err) => {
        if (!active) return;
        if (err.response?.status === 401) {
          clearSession();
          navigate("/login", { replace: true });
          return;
        }
        setLookupRows([]);
        setLookupError(true);
        setLookupMessage(errorMessage(err, "Unable to search stock items."));
      })
      .finally(() => {
        if (active) setLookupLoading(false);
      });
    return () => {
      active = false;
    };
  }, [branchCode, branchParams, canPost, debouncedQuery, lookupRevision, navigate]);

  useEffect(() => {
    let active = true;
    if (!itemReady) {
      setPreview(null);
      setPreviewLoading(false);
      setPreviewError("");
      return () => {
        active = false;
      };
    }
    setPreviewLoading(true);
    setPreviewError("");
    api
      .get(
        "/stock/balance/",
        {
          params: branchParams({
            product: form.product.id,
            ...(form.variant?.id ? { variant: form.variant.id } : {}),
            quantity: quantityNumber,
          }),
        },
      )
      .then(({ data }) => {
        if (active) setPreview(data);
      })
      .catch((err) => {
        if (!active) return;
        if (err.response?.status === 401) {
          clearSession();
          navigate("/login", { replace: true });
          return;
        }
        setPreview(null);
        setPreviewError(errorMessage(err, "Unable to preview the new balance."));
      })
      .finally(() => {
        if (active) setPreviewLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    branchParams,
    form.product,
    form.variant,
    itemReady,
    navigate,
    previewRevision,
    quantityNumber,
  ]);

  function mutateForm(patch) {
    setForm((current) => ({ ...current, ...patch }));
    setSubmitError("");
    if (result || lastSubmission || failedSubmission) {
      setResult(null);
      setLastSubmission(null);
      setFailedSubmission(null);
      setRetryId(newRetryId());
    }
  }

  function clearSelection() {
    mutateForm({
      product: null,
      variant: null,
      quantity: "1",
      reference: "",
      note: "",
    });
    setPreview(null);
    setPreviewError("");
  }

  function startNewEntry() {
    setForm(initialForm());
    setDebouncedQuery("");
    setLookupRows([]);
    setLookupMessage("Enter a product name, SKU or barcode to search.");
    setLookupError(false);
    setLookupRevision((value) => value + 1);
    setPreview(null);
    setPreviewError("");
    setRetryId(newRetryId());
    setLastSubmission(null);
    setFailedSubmission(null);
    setResult(null);
    setSubmitError("");
    setLoadError("");
  }

  function selectProduct(product) {
    mutateForm({ product, variant: null });
    setPreview(null);
    setPreviewError("");
  }

  function postEntry(payload, key) {
    setSubmitting(true);
    setSubmitError("");
    return api
      .post("/stock/entries/", payload)
      .then(({ data }) => {
        setResult({ ...data, used_retry_id: key });
        setLastSubmission({ payload, key });
        setFailedSubmission(null);
        setPreviewRevision((value) => value + 1);
      })
      .catch((err) => {
        const status = err.response?.status;
        const message = errorMessage(err, "Unable to post this stock entry.");
        if (status === 401) {
          clearSession();
          navigate("/login", { replace: true });
          return;
        }
        setResult(null);
        setSubmitError(message);
        const uncertain = !err.response || status >= 500 || status === 408;
        setFailedSubmission(uncertain ? { payload, key, message } : null);
      })
      .finally(() => setSubmitting(false));
  }

  function saveEntry(event) {
    event.preventDefault();
    if (!canSave || !itemReady) return;
    const payload = {
      product: form.product.id,
      entry_type: form.entryType,
      quantity: quantityNumber,
      reference: form.reference.trim(),
      note: form.note.trim(),
      idempotency_key: retryId,
    };
    if (isSuperAdmin) payload.branch = branchCode;
    if (form.variant?.id) payload.variant = form.variant.id;
    postEntry(payload, retryId);
  }

  function retrySameEntry() {
    if (!lastSubmission || submitting) return;
    postEntry(lastSubmission.payload, lastSubmission.key);
  }

  function retryFailedSubmission() {
    if (!failedSubmission || submitting) return;
    postEntry(failedSubmission.payload, failedSubmission.key);
  }

  const openingBlocked = Boolean(preview && !preview.opening_stock_allowed);
  const canSave = Boolean(
    canPost &&
      itemReady &&
      !submitting &&
      preview &&
      !previewError &&
      (form.entryType !== "opening_stock" || preview.opening_stock_allowed),
  );

  const selectedVariant = useMemo(() => form.variant, [form.variant]);
  const branchLabel = isSuperAdmin
    ? branchCode
      ? `Selected branch · ${branchCode}`
      : "Select a branch"
    : user?.branch?.code
      ? `${user.branch.code} · ${user.branch.name}`
      : "No branch assigned";

  return (
    <AppShell>
      <div className="stock-page">
        <nav className="stock-breadcrumb" aria-label="Breadcrumb">
          <span>Inventory</span>
          <span aria-hidden="true">›</span>
          <Link to="/stock">Branch Stock</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Add Stock</span>
        </nav>

        <header className="stock-header">
          <div>
            <p className="stock-eyebrow">Store operations · Inventory</p>
            <h1 className="stock-title">Add Stock</h1>
            <p className="stock-subtitle">
              Search the shared catalog, preview the exact item balance, then post
              an auditable opening or received-stock entry.
            </p>
          </div>
          <div className="stock-actions">
            <Link className="stock-secondary" to="/stock/history">
              Stock History
            </Link>
            <Link className="stock-secondary" to="/stock">
              Back to Branch Stock
            </Link>
          </div>
        </header>

        {!canPost && (
          <div className="stock-permission" role="status">
            <span aria-hidden="true">●</span>
            <span>
              <strong>Read-only access.</strong> Billing Staff can review stock and
              history but cannot post entries. Ask a Shop Manager or Super Admin to
              receive stock.
            </span>
          </div>
        )}

        {loadError && <div className="stock-alert" role="alert">{loadError}</div>}
        {submitError && <div className="stock-alert" role="alert">{submitError}</div>}

        {failedSubmission && !result && (
          <div className="stock-pending" role="alert">
            <span>
              <strong>Submission status uncertain.</strong> The server may have saved
              this entry. Retrying with retry ID{" "}
              <span className="stock-mono">{failedSubmission.key}</span> will not add
              stock twice.
            </span>
            <div className="stock-actions">
              <button
                type="button"
                className="stock-secondary"
                onClick={retryFailedSubmission}
                disabled={submitting}
              >
                {submitting ? "Retrying…" : "Retry same entry"}
              </button>
              <button
                type="button"
                className="stock-link-button"
                onClick={startNewEntry}
              >
                Start a different entry
              </button>
            </div>
          </div>
        )}

        {result && (
          <div className="stock-success" role="status">
            <span>
              <strong>
                {result.replayed
                  ? "Retry replayed — no duplicate movement was created."
                  : "Stock entry posted successfully."}
              </strong>{" "}
              Balance after: {result.balance_after} units · Retry ID{" "}
              <span className="stock-mono">{result.used_retry_id}</span>
            </span>
            <div className="stock-actions">
              <button
                type="button"
                className="stock-secondary"
                onClick={retrySameEntry}
                disabled={submitting}
              >
                Retry same entry
              </button>
              <Link className="stock-secondary" to="/stock/history">
                View history
              </Link>
              <button
                type="button"
                className="stock-primary"
                onClick={startNewEntry}
              >
                New entry
              </button>
            </div>
          </div>
        )}

        <form className="stock-entry-layout" onSubmit={saveEntry}>
          <div className="stock-entry-main">
            <section className="stock-card">
              <h2>Branch &amp; transaction scope</h2>
              <p className="stock-card-hint">
                The destination branch is enforced by the server for branch users.
              </p>
              <div className="stock-entry-grid">
                <label className="stock-field">
                  <span>Destination branch</span>
                  <select
                    value={branch}
                    disabled={!isSuperAdmin || !canPost}
                    onChange={(event) => {
                      setBranch(event.target.value);
                      clearSelection();
                    }}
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
                      <option value={branchCode || "assigned"}>
                        {branchLabel}
                      </option>
                    )}
                  </select>
                </label>
                <div className="stock-field">
                  <span>Access</span>
                  <span className="stock-chip">
                    {isSuperAdmin
                      ? "Super Admin · branch selection"
                      : user?.role === "manager"
                        ? "Manager · assigned branch"
                        : "Staff · read-only"}
                  </span>
                </div>
              </div>
              <div className="stock-tabs" role="group" aria-label="Transaction type">
                <button
                  type="button"
                  className={
                    form.entryType === "opening_stock"
                      ? "stock-tab stock-tab-active"
                      : "stock-tab"
                  }
                  disabled={!canPost || openingBlocked}
                  onClick={() => mutateForm({ entryType: "opening_stock" })}
                >
                  Opening Stock
                </button>
                <button
                  type="button"
                  className={
                    form.entryType === "stock_received"
                      ? "stock-tab stock-tab-active"
                      : "stock-tab"
                  }
                  disabled={!canPost}
                  onClick={() => mutateForm({ entryType: "stock_received" })}
                >
                  Stock Received
                </button>
              </div>
              {openingBlocked && (
                <p className="stock-card-hint">
                  Opening Stock is only available before this branch item has stock
                  history. Use Stock Received.
                </p>
              )}
            </section>

            <section className="stock-card">
              <h2>Item &amp; variant</h2>
              <p className="stock-card-hint">
                Search by product name, SKU, barcode or variant code.
              </p>
              <label className="stock-field">
                <span>Stock item lookup</span>
                <input
                  type="search"
                  value={form.query}
                  disabled={!canPost}
                  placeholder="Search catalog items…"
                  onChange={(event) => mutateForm({ query: event.target.value })}
                />
              </label>

              <div className="stock-results" aria-live="polite">
                {lookupLoading && <p className="stock-card-hint">Searching catalog…</p>}
                {!lookupLoading && lookupMessage && (
                  <p className="stock-card-hint">
                    {lookupMessage}
                    {lookupError && (
                      <>
                        {" "}
                        <button
                          type="button"
                          className="stock-link-button"
                          onClick={() =>
                            setLookupRevision((value) => value + 1)
                          }
                        >
                          Retry search
                        </button>
                      </>
                    )}
                  </p>
                )}
                {lookupRows.map((product) => (
                  <div
                    key={product.id}
                    className={
                      form.product?.id === product.id
                        ? "stock-result stock-result-selected"
                        : "stock-result"
                    }
                  >
                    <button
                      type="button"
                      className="stock-result-button"
                      disabled={!canPost}
                      onClick={() => selectProduct(product)}
                    >
                      <strong>{product.name}</strong>
                      <small>
                        {product.sku}
                        {product.brand ? ` · ${product.brand}` : ""}
                        {` · ${product.stock_on_hand} units on hand`}
                      </small>
                    </button>
                    {form.product?.id === product.id && (
                      <>
                        <div className="stock-variant-list">
                          {product.has_variants ? (
                            product.variants.map((variant) => (
                              <button
                                key={variant.id}
                                type="button"
                                className={
                                  form.variant?.id === variant.id
                                    ? "stock-variant stock-variant-selected"
                                    : "stock-variant"
                                }
                                disabled={!variant.selectable || !canPost}
                                onClick={() => mutateForm({ variant })}
                              >
                                {variantLabel(variant)} · {variant.sku} · {variant.current_quantity}
                              </button>
                            ))
                          ) : (
                            <span className="stock-variant-spec">
                              Standard item — no variant selection required
                            </span>
                          )}
                        </div>
                      </>
                    )}
                  </div>
                ))}
              </div>

              {form.product && (
                <div className="stock-selection">
                  <span>
                    <strong>Selected: {form.product.name}</strong>
                    <small>{form.product.sku}</small>
                    <small>{variantLabel(selectedVariant)}</small>
                  </span>
                  <button
                    type="button"
                    className="stock-link-button"
                    onClick={clearSelection}
                  >
                    Change
                  </button>
                </div>
              )}
            </section>

            <section className="stock-card">
              <h2>Entry details</h2>
              <p className="stock-card-hint">
                Quantities must be positive whole units. Reference and notes are
                recorded in the stock audit trail.
              </p>
              <div className="stock-entry-grid">
                <label className="stock-field">
                  <span>Quantity to add</span>
                  <input
                    type="number"
                    min="1"
                    step="1"
                    value={form.quantity}
                    disabled={!canPost}
                    aria-invalid={!quantityValid}
                    onChange={(event) => mutateForm({ quantity: event.target.value })}
                  />
                </label>
                <label className="stock-field">
                  <span>Reference / document</span>
                  <input
                    type="text"
                    maxLength={120}
                    value={form.reference}
                    disabled={!canPost}
                    placeholder="e.g. GRN-1042"
                    onChange={(event) => mutateForm({ reference: event.target.value })}
                  />
                </label>
                <label className="stock-field stock-field-wide">
                  <span>Documentation notes</span>
                  <textarea
                    value={form.note}
                    disabled={!canPost}
                    placeholder="Optional receiving note"
                    onChange={(event) => mutateForm({ note: event.target.value })}
                  />
                </label>
              </div>
            </section>
          </div>

          <aside className="stock-entry-side">
            <section className="stock-card">
              <h2>Stock summary</h2>
              <p className="stock-card-hint">
                Preview is calculated by the server for the selected branch item.
              </p>
              <div className="stock-summary-row">
                <span>Branch</span>
                <strong>{branchCode || "—"}</strong>
              </div>
              <div className="stock-summary-row">
                <span>Current balance</span>
                <strong>{preview ? preview.current_quantity : "—"}</strong>
              </div>
              <div className="stock-summary-row">
                <span>Quantity to add</span>
                <strong>{quantityValid ? quantityNumber : "—"}</strong>
              </div>
              <div className="stock-summary-row">
                <span>Proposed balance</span>
                <strong className="stock-summary-proposed">
                  {preview ? preview.proposed_balance : "—"}
                </strong>
              </div>
              {previewLoading && (
                <p className="stock-card-hint">Refreshing balance preview…</p>
              )}
              {previewError && (
                <div className="stock-inline-error" role="alert">
                  <span>{previewError}</span>
                  <button
                    type="button"
                    className="stock-link-button"
                    onClick={() => setPreviewRevision((value) => value + 1)}
                  >
                    Retry preview
                  </button>
                </div>
              )}
              {!itemReady && (
                <p className="stock-card-hint">
                  Select a branch, item and valid quantity to preview the balance.
                </p>
              )}
              <div className="stock-summary-row">
                <span>Retry ID</span>
                <strong className="stock-mono">{retryId}</strong>
              </div>
            </section>

            <section className="stock-card">
              <h2>Save entry</h2>
              <p className="stock-card-hint">
                Retrying the same submission reuses this retry ID, so the server
                returns the original movement instead of adding stock again.
              </p>
              <div className="stock-actions">
                <button
                  type="submit"
                  className="stock-primary"
                  disabled={!canSave}
                >
                  {submitting ? "Saving…" : "Save entry"}
                </button>
                <Link className="stock-secondary" to="/stock">
                  Cancel
                </Link>
              </div>
            </section>
          </aside>
        </form>

        <p className="stock-footnote">
          Staff access is read-only. Managers can only post to their assigned
          branch; Super Admin must explicitly choose an active branch.
        </p>
      </div>
    </AppShell>
  );
}
