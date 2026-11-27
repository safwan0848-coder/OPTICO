import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  assignedBranchId,
  branchLabel,
  canRequestTransfer,
  clearPersistedRetryUuid,
  formatApiError,
  getPersistedRetryUuid,
  handleUnauthorized,
  isHeadOffice,
  newRetryUuid,
  parsePositiveInt,
  persistRetryUuid,
  shortBranchLabel,
} from "../transferHelpers";

function variantOptions(product) {
  if (!product) return [];
  if (product.has_variants) {
    return (product.variants || []).map((variant) => ({
      id: variant.id,
      label: variant.name || variant.sku || `Variant #${variant.id}`,
      sku: variant.sku || "",
      available: Number(variant.current_quantity) || 0,
      disabled: variant.selectable === false,
    }));
  }
  const item = product.product_item || product.legacy_stock;
  if (!item) return [];
  return [
    {
      id: null,
      label: "Standard item (no variant)",
      sku: product.sku || "",
      available: Number(item.current_quantity) || 0,
      disabled: item.selectable === false || Number(item.current_quantity) <= 0,
    },
  ];
}

function StockFact({ label, value, tone = "" }) {
  return (
    <span className={tone ? `transfer-qty-chip ${tone}` : "transfer-qty-chip"}>
      {label}: {value}
    </span>
  );
}

export default function StockTransferFormPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const headOffice = isHeadOffice(user);
  const assigned = assignedBranchId(user);
  const allowed = canRequestTransfer(user);

  const [branches, setBranches] = useState([]);
  const [sourceBranchId, setSourceBranchId] = useState(
    headOffice ? "" : String(assigned ?? ""),
  );
  const [destinationBranchId, setDestinationBranchId] = useState("");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [stockRows, setStockRows] = useState([]);
  const [selectedProduct, setSelectedProduct] = useState(null);
  const [selectedVariantId, setSelectedVariantId] = useState(null);
  const [quantity, setQuantity] = useState("1");
  const [externalReference, setExternalReference] = useState("");
  const [note, setNote] = useState("");
  const [retryUuid, setRetryUuid] = useState(() => getPersistedRetryUuid("create"));
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [submitConflict, setSubmitConflict] = useState(false);
  const [loadError, setLoadError] = useState("");

  const sourceBranch = useMemo(() => {
    const fromList = branches.find((branch) => String(branch.id) === String(sourceBranchId));
    if (fromList) return fromList;
    if (!headOffice && String(assigned) === String(sourceBranchId)) return user?.branch || null;
    return null;
  }, [assigned, branches, headOffice, sourceBranchId, user]);

  const destinationBranch = useMemo(() => {
    const match = branches.find((branch) => String(branch.id) === String(destinationBranchId));
    if (match) return match;
    const code = String(destinationBranchId || "").trim();
    return code ? { id: code, code, name: code } : null;
  }, [branches, destinationBranchId]);

  const destinationConflict = Boolean(
    destinationBranchId &&
      (String(destinationBranchId) === String(sourceBranchId) ||
        (sourceBranch?.code &&
          String(destinationBranchId).toUpperCase() === String(sourceBranch.code).toUpperCase())),
  );

  const branchOptions = useMemo(() => {
    if (headOffice) return branches;
    return branches.filter((branch) => String(branch.id) === String(assigned));
  }, [assigned, branches, headOffice]);

  const destinationOptions = useMemo(
    () => branchOptions.filter((branch) => String(branch.id) !== String(sourceBranchId)),
    [branchOptions, sourceBranchId],
  );

  const options = useMemo(
    () => variantOptions(selectedProduct),
    [selectedProduct],
  );

  const selectedOption = useMemo(
    () =>
      options.find(
        (option) => String(option.id ?? "") === String(selectedVariantId ?? ""),
      ) || null,
    [options, selectedVariantId],
  );

  const stockRow = useMemo(() => {
    if (!selectedProduct) return null;
    return (
      stockRows.find((row) => {
        const productMatch = String(row.product?.id ?? "") === String(selectedProduct.id ?? "");
        const variantMatch =
          String(row.variant?.id ?? "") === String(selectedVariantId ?? "");
        return productMatch && variantMatch;
      }) || null
    );
  }, [selectedProduct, selectedVariantId, stockRows]);

  const available = Number(
    stockRow?.quantity_available ?? selectedOption?.available ?? 0,
  );
  const onHand = Number(stockRow?.quantity_on_hand ?? available);
  const reserved = Number(stockRow?.quantity_reserved ?? 0);
  const inTransit = Number(stockRow?.quantity_in_transit ?? 0);
  const parsedQuantity = parsePositiveInt(quantity);
  const routeValid = Boolean(sourceBranchId && destinationBranchId && sourceBranchId !== destinationBranchId);
  const itemValid = Boolean(selectedProduct && selectedOption && !selectedOption.disabled);
  const quantityValid = Boolean(parsedQuantity && parsedQuantity > 0 && parsedQuantity <= available);
  const canSubmit = allowed && routeValid && itemValid && quantityValid && !submitting;

  const loadBranches = useCallback(async () => {
    try {
      const { data } = await api.get("/branches/", { params: { include_inactive: false } });
      const rows = Array.isArray(data) ? data : [];
      setBranches((current) => {
        const known = new Set(rows.map((branch) => String(branch.id)));
        const extras = current.filter(
          (branch) => !known.has(String(branch.id)) && String(branch.id) === String(assigned),
        );
        return [...rows, ...extras];
      });
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setLoadError(formatApiError(err, "Unable to load branches."));
    }
  }, [assigned, navigate]);

  const loadStock = useCallback(async () => {
    if (!sourceBranchId) {
      setStockRows([]);
      return;
    }
    try {
      const { data } = await api.get("/stock/", { params: { branch: sourceBranchId } });
      setStockRows(Array.isArray(data) ? data : []);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setLoadError(formatApiError(err, "Unable to load source stock."));
    }
  }, [navigate, sourceBranchId]);

  const runSearch = useCallback(async () => {
    const term = debouncedQuery.trim();
    if (!term || !sourceBranchId) {
      setSearchResults([]);
      return;
    }
    setSearching(true);
    try {
      const { data } = await api.get("/stock/items/", {
        params: { branch: sourceBranchId, q: term },
      });
      setSearchResults(Array.isArray(data?.products) ? data.products : []);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setLoadError(formatApiError(err, "Unable to search stock items."));
    } finally {
      setSearching(false);
    }
  }, [debouncedQuery, navigate, sourceBranchId]);

  useEffect(() => {
    loadBranches();
  }, [loadBranches]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query), 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    loadStock();
  }, [loadStock]);

  useEffect(() => {
    runSearch();
  }, [runSearch]);

  function chooseOption(product, option) {
    setSelectedProduct(product);
    setSelectedVariantId(option?.id ?? null);
    setQuantity("1");
    setSubmitError("");
    setSubmitConflict(false);
  }

  function updateQuantity(next) {
    const numeric = Number(next);
    if (Number.isFinite(numeric) && numeric >= 0) {
      setQuantity(String(Math.floor(numeric)));
    } else {
      setQuantity(String(next));
    }
    setSubmitError("");
  }

  function regenerateKey() {
    const next = persistRetryUuid("create", newRetryUuid());
    setRetryUuid(next);
    setSubmitError("");
    setSubmitConflict(false);
  }

  async function submitTransfer(retryUuidToUse = retryUuid) {
    if (!canSubmit && retryUuidToUse === retryUuid) return;
    setSubmitting(true);
    setSubmitError("");
    setSubmitConflict(false);
    const payload = {
      source_branch: sourceBranchId,
      destination_branch: destinationBranchId,
      product: selectedProduct?.id,
      variant: selectedVariantId ?? null,
      quantity: parsedQuantity,
      external_reference: externalReference.trim(),
      note: note.trim(),
      retry_uuid: retryUuidToUse,
    };
    try {
      const { data, status } = await api.post("/transfers/", payload);
      clearPersistedRetryUuid("create");
      navigate(`/transfers/${data.id}`, {
        replace: true,
        state: {
          notice:
            status === 200
              ? "This request was already submitted. Showing the original transfer."
              : "Stock transfer requested successfully.",
        },
      });
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setSubmitConflict(err?.response?.status === 409);
      setSubmitError(formatApiError(err, "Unable to request this transfer."));
    } finally {
      setSubmitting(false);
    }
  }

  if (!allowed) {
    return (
      <AppShell>
        <div className="transfer-page">
          <div className="transfer-error-banner" role="alert">
            <span className="material-symbols-outlined">lock</span>
            <span>Your account cannot request stock transfers.</span>
          </div>
          <Link className="transfer-btn transfer-btn-soft" to="/transfers">
            Back to Transfers
          </Link>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell>
      <div className="transfer-page">
        {loadError && (
          <div className="transfer-error-banner" role="alert">
            <span className="material-symbols-outlined">error</span>
            <span>{loadError}</span>
          </div>
        )}

        <div className="transfer-page-header">
          <div>
            <Link className="transfer-back-link" to="/transfers">
              <span className="material-symbols-outlined">arrow_back</span>
              Back to Transfers
            </Link>
            <h1 className="transfer-page-title">Add Stock Transfer</h1>
            <p className="transfer-page-subtitle">Inter-branch inventory logistics</p>
          </div>
          <span className="transfer-section-tag">Requisition route · Review before request</span>
        </div>

        {submitError && (
          <div className="transfer-error-banner" role="alert">
            <span className="material-symbols-outlined">error</span>
            <span>
              {submitError}
              {submitConflict
                ? " Keep the details unchanged for a safe retry, or start a new request."
                : " Keep the details unchanged when retrying the same request."}
            </span>
            <span className="transfer-error-actions">
              {!submitConflict && (
                <button
                  type="button"
                  className="transfer-btn transfer-btn-soft"
                  disabled={submitting}
                  onClick={() => submitTransfer(retryUuid)}
                >
                  Retry same key
                </button>
              )}
              <button type="button" className="transfer-btn transfer-btn-soft" onClick={regenerateKey}>
                New request key
              </button>
            </span>
          </div>
        )}

        <div className="transfer-form-grid">
          <div className="transfer-form-main">
            <section className="transfer-section">
              <div className="transfer-section-head">
                <span className="transfer-section-heading">
                  <span className="transfer-step-dot" />
                  <h2 className="transfer-headline-md">1. Branch Routing &amp; Scope</h2>
                </span>
                <span className="transfer-section-tag">Requisition Route</span>
              </div>
              <div className="transfer-field-grid two-col">
                <div className="transfer-field">
                  <label className="transfer-field-label" htmlFor="source-branch">
                    Source Location
                    <span className="transfer-field-hint">Active &amp; verified</span>
                  </label>
                  <div className="transfer-select-wrap">
                    <select
                      id="source-branch"
                      className="transfer-select"
                      value={sourceBranchId}
                      disabled={!headOffice}
                      onChange={(event) => {
                        setSourceBranchId(event.target.value);
                        if (event.target.value === destinationBranchId) setDestinationBranchId("");
                        setSelectedProduct(null);
                        setSelectedVariantId(null);
                      }}
                    >
                      <option value="">Select source branch</option>
                      {branchOptions.map((branch) => (
                        <option key={branch.id} value={branch.id}>
                          {branchLabel(branch)}
                        </option>
                      ))}
                    </select>
                    <span className="material-symbols-outlined">store</span>
                  </div>
                </div>
                <div className="transfer-field">
                  <label className="transfer-field-label" htmlFor="destination-branch">
                    Destination Location
                    <span className="transfer-field-hint">
                      {headOffice ? "Active & verified" : "Enter an active branch code"}
                    </span>
                    {destinationConflict && (
                      <span className="transfer-field-error-label">Conflict detected</span>
                    )}
                  </label>
                  {headOffice ? (
                    <div className="transfer-select-wrap">
                      <select
                        id="destination-branch"
                        className={`transfer-select ${destinationConflict ? "transfer-select-invalid" : ""}`}
                        value={destinationBranchId}
                        onChange={(event) => setDestinationBranchId(event.target.value)}
                      >
                        <option value="">Select destination branch</option>
                        {destinationOptions.map((branch) => (
                          <option key={branch.id} value={branch.id}>
                            {branchLabel(branch)}
                          </option>
                        ))}
                      </select>
                      <span className="material-symbols-outlined">
                        {destinationConflict ? "error" : "warehouse"}
                      </span>
                    </div>
                  ) : (
                    <input
                      id="destination-branch"
                      className={`transfer-input ${destinationConflict ? "transfer-select-invalid" : ""}`}
                      value={destinationBranchId}
                      onChange={(event) => setDestinationBranchId(event.target.value.trim())}
                      placeholder="e.g. BR-002"
                      autoComplete="off"
                    />
                  )}
                  {destinationConflict && (
                    <div className="transfer-validation">
                      <span className="material-symbols-outlined">cancel</span>
                      <div>
                        Source and destination branch cannot be the same. Choose a different destination.
                        {headOffice && (
                          <div className="transfer-validation-actions">
                            {destinationOptions.slice(0, 2).map((branch) => (
                              <button
                                key={branch.id}
                                type="button"
                                onClick={() => setDestinationBranchId(String(branch.id))}
                              >
                                {shortBranchLabel(branch)}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </section>

            <section className="transfer-section">
              <div className="transfer-section-head">
                <span className="transfer-section-heading">
                  <span className="transfer-step-dot" />
                  <h2 className="transfer-headline-md">2. Optical Product &amp; Variant Selection</h2>
                </span>
                <span className="transfer-section-tag">SKU Matrix</span>
              </div>
              <div className="transfer-field">
                <label className="transfer-field-label" htmlFor="product-search">
                  Search source stock
                  <span className="transfer-field-hint">
                    {sourceBranch ? `At ${shortBranchLabel(sourceBranch)}` : "Select a source branch first"}
                  </span>
                </label>
                <div className="transfer-search">
                  <span className="material-symbols-outlined">search</span>
                  <input
                    id="product-search"
                    type="search"
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="Search by product name, SKU, or barcode..."
                    disabled={!sourceBranchId}
                  />
                </div>
                {query.trim() && (
                  <div className="transfer-search-results transfer-scroll">
                    {searching && (
                      <div className="transfer-result-row">
                        <span className="transfer-cell-secondary">Searching stock…</span>
                      </div>
                    )}
                    {!searching && searchResults.length === 0 && (
                      <div className="transfer-result-row">
                        <span className="transfer-cell-secondary">No selectable stock items found.</span>
                      </div>
                    )}
                    {!searching &&
                      searchResults.map((product) => (
                        <div key={product.id} className="transfer-result-row">
                          <span className="transfer-cell-stack">
                            <span className="transfer-cell-primary">{product.name || product.sku}</span>
                            <span className="transfer-cell-secondary transfer-mono">
                              {product.sku || "—"}
                            </span>
                          </span>
                          <span className="transfer-cell-secondary">
                            {product.has_variants ? `${product.variants?.length || 0} variants` : "Standard item"}
                          </span>
                        </div>
                      ))}
                  </div>
                )}
              </div>

              {(selectedProduct || searchResults.length > 0) && (
                <div className="transfer-product-card">
                  <span className="transfer-product-thumb">
                    <span className="material-symbols-outlined">eyeglasses</span>
                  </span>
                  <div className="transfer-product-meta">
                    <div className="transfer-product-tags">
                      <span className="transfer-product-tag transfer-product-tag-accent">
                        {selectedProduct ? "Selected item" : "Search results"}
                      </span>
                      <span className="transfer-product-tag">
                        {selectedProduct?.brand?.name || "Optical stock"}
                      </span>
                    </div>
                    <h3 className="transfer-headline-md">
                      {selectedProduct?.name || "Choose a product below"}
                    </h3>
                    <p className="transfer-field-hint">
                      {selectedProduct?.sku || "Select a search result, then choose an exact variant."}
                    </p>
                  </div>
                </div>
              )}

              {searchResults.length > 0 && (
                <div className="transfer-field">
                  <span className="transfer-field-label">
                    Select item &amp; specification
                    <span className="transfer-field-hint">Availability at source branch</span>
                  </span>
                  <div className="transfer-variant-grid">
                    {searchResults.flatMap((product) =>
                      variantOptions(product).map((option) => {
                        const active =
                          selectedProduct?.id === product.id &&
                          String(selectedVariantId ?? "") === String(option.id ?? "");
                        return (
                          <button
                            type="button"
                            key={`${product.id}-${option.id ?? "standard"}`}
                            disabled={option.disabled}
                            className={`transfer-variant-card ${active ? "transfer-variant-card-active" : ""}`}
                            onClick={() => chooseOption(product, option)}
                          >
                            <span className="transfer-variant-head">
                              {option.label}
                              {active ? (
                                <span className="material-symbols-outlined">check_circle</span>
                              ) : option.available < 3 ? (
                                <span className="transfer-variant-tag">Low stock</span>
                              ) : null}
                            </span>
                            <span className="transfer-cell-secondary transfer-mono">
                              {option.sku || product.sku || "SKU —"}
                            </span>
                            <span className="transfer-variant-stock">
                              Available
                              <strong className={option.available <= 0 ? "transfer-mono" : "transfer-mono"}>
                                {option.available} units
                              </strong>
                            </span>
                          </button>
                        );
                      }),
                    )}
                  </div>
                </div>
              )}

              {selectedProduct && (
                <div className="transfer-stock-banner">
                  <span className="transfer-stock-banner-main">
                    <span className="material-symbols-outlined">inventory</span>
                    <span>
                      Available at source: <strong>{available} units</strong>
                    </span>
                  </span>
                  <span className="transfer-stock-banner-side">
                    <StockFact label="On hand" value={onHand} />
                    <StockFact label="Reserved" value={reserved} />
                    <StockFact label="In transit" value={inTransit} />
                  </span>
                </div>
              )}
            </section>

            <section className="transfer-section">
              <div className="transfer-section-head">
                <span className="transfer-section-heading">
                  <span className="transfer-step-dot" />
                  <h2 className="transfer-headline-md">3. Transfer Quantity &amp; Consignment Notes</h2>
                </span>
                {!quantityValid && (
                  <span className="transfer-field-error-label">Check quantity</span>
                )}
              </div>
              <div className="transfer-field-grid two-col">
                <div className="transfer-field">
                  <label className="transfer-field-label" htmlFor="quantity">
                    Quantity to Transfer
                    <span className="transfer-field-hint">Units</span>
                  </label>
                  <div className="transfer-stepper">
                    <button
                      type="button"
                      aria-label="Decrease quantity"
                      onClick={() => updateQuantity(Math.max(1, parsedQuantity || 1) - 1)}
                    >
                      <span className="material-symbols-outlined">remove</span>
                    </button>
                    <input
                      id="quantity"
                      type="number"
                      min="1"
                      step="1"
                      className={!quantityValid ? "transfer-qty-invalid" : ""}
                      value={quantity}
                      onChange={(event) => updateQuantity(event.target.value)}
                    />
                    <button
                      type="button"
                      aria-label="Increase quantity"
                      onClick={() => updateQuantity((parsedQuantity || 0) + 1)}
                    >
                      <span className="material-symbols-outlined">add</span>
                    </button>
                    <button
                      type="button"
                      className="transfer-btn transfer-btn-soft"
                      disabled={!selectedProduct || available <= 0}
                      onClick={() => updateQuantity(Math.max(1, available))}
                    >
                      Max {available}
                    </button>
                  </div>
                  {!quantityValid && (
                    <div className="transfer-validation">
                      <span className="material-symbols-outlined">warning</span>
                      <div>
                        {!parsedQuantity
                          ? "Enter a positive whole number of units."
                          : `Requested ${parsedQuantity} units, but only ${available} units are available at the source branch.`}
                      </div>
                    </div>
                  )}
                </div>
                <div className="transfer-field">
                  <label className="transfer-field-label" htmlFor="external-reference">
                    External Reference
                    <span className="transfer-field-hint">Optional consignment or requisition ID</span>
                  </label>
                  <input
                    id="external-reference"
                    className="transfer-input"
                    maxLength={120}
                    value={externalReference}
                    onChange={(event) => setExternalReference(event.target.value)}
                    placeholder="e.g. PR-8821"
                  />
                </div>
              </div>
              <div className="transfer-field">
                <label className="transfer-field-label" htmlFor="note">
                  Consignment &amp; Dispatch Notes
                  <span className="transfer-field-hint">Recorded on the transfer audit trail</span>
                </label>
                <textarea
                  id="note"
                  className="transfer-textarea"
                  rows={3}
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                  placeholder="Provide reason or requisition cross-reference..."
                />
              </div>
            </section>

            <div className="transfer-form-footer">
              <span className="transfer-form-footer-hint">
                <span className="material-symbols-outlined">lock</span>
                Retry key is kept on this device for safe resubmission.
              </span>
              <div className="transfer-form-footer-actions">
                <Link className="transfer-btn transfer-btn-soft" to="/transfers">
                  Cancel
                </Link>
                <button
                  type="button"
                  className="transfer-btn transfer-btn-secondary"
                  disabled={!canSubmit}
                  onClick={() => submitTransfer(retryUuid)}
                >
                  <span className="material-symbols-outlined">send</span>
                  {submitting ? "Requesting…" : "Request Transfer"}
                </button>
              </div>
            </div>
          </div>

          <aside className="transfer-form-side">
            <div className="transfer-side-card">
              <div className="transfer-side-card-title">
                <span className="material-symbols-outlined">assignment</span>
                Manifest Preview
                <span className="transfer-side-badge">PRE-DISPATCH</span>
              </div>
              <div className="transfer-route-visual">
                <div className="transfer-route-visual-row">
                  <span className="transfer-route-side">
                    <span className="transfer-route-side-label">From source</span>
                    <span className="transfer-route-side-name">
                      {shortBranchLabel(sourceBranch)}
                    </span>
                    <span className="transfer-route-side-sub">{sourceBranch?.name || "Not selected"}</span>
                  </span>
                  <span className="transfer-route-circle">
                    <span className="material-symbols-outlined">east</span>
                  </span>
                  <span className="transfer-route-side transfer-route-side-right">
                    <span className="transfer-route-side-label">To destination</span>
                    <span className="transfer-route-side-name">
                      {shortBranchLabel(destinationBranch)}
                    </span>
                    <span className="transfer-route-side-sub">
                      {destinationBranch?.name || "Not selected"}
                    </span>
                  </span>
                </div>
                <div className="transfer-progress-track">
                  <div className="transfer-progress-fill" style={{ width: routeValid ? "66%" : "18%" }} />
                </div>
              </div>
              <div className="transfer-impact-row">
                <span>Item</span>
                <strong>{selectedProduct?.name || "—"}</strong>
              </div>
              <div className="transfer-impact-row">
                <span>Specification</span>
                <strong>{selectedOption?.label || "—"}</strong>
              </div>
              <div className="transfer-impact-divider" />
              <div className="transfer-impact-row">
                <span>Source on hand</span>
                <strong>{onHand}</strong>
              </div>
              <div className="transfer-impact-row">
                <span>Reserved</span>
                <strong>{reserved}</strong>
              </div>
              <div className="transfer-impact-row">
                <span>Available now</span>
                <strong>{available}</strong>
              </div>
              <div className="transfer-impact-row">
                <span>In transit out</span>
                <strong>{inTransit}</strong>
              </div>
              <div className="transfer-impact-divider" />
              <div className="transfer-impact-row transfer-impact-total">
                <span>Requested allocation</span>
                <strong className={quantityValid ? "" : "transfer-negative"}>
                  {parsedQuantity || 0} units
                </strong>
              </div>
              <div className="transfer-impact-row transfer-impact-total">
                <span>Projected available</span>
                <strong className={quantityValid ? "" : "transfer-negative"}>
                  {available - (parsedQuantity || 0)} units
                </strong>
              </div>
              <div className="transfer-policy-note">
                <span className="material-symbols-outlined">gavel</span>
                <p>
                  Approval reserves source stock; dispatch deducts it. Received units are credited at the
                  destination with a separate inventory movement.
                </p>
              </div>
            </div>
          </aside>
        </div>
      </div>
    </AppShell>
  );
}
