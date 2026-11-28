import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";

const REASONS = [
  { value: "damage", label: "Damage", icon: "broken_image" },
  { value: "count_mismatch", label: "Count Mismatch", icon: "balance" },
  { value: "correction", label: "Correction", icon: "fact_check" },
];

export const ADJUSTMENT_REASON_LABELS = Object.fromEntries(
  REASONS.map((item) => [item.value, item.label]),
);

function newRetryId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === "x" ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

function parseFieldErrors(err) {
  const data = err.response?.data;
  if (!data) return { detail: "Unable to save this adjustment." };
  if (typeof data === "string") return { detail: data };
  const errors = {};
  Object.entries(data).forEach(([field, value]) => {
    errors[field] = Array.isArray(value) ? value.join(" ") : String(value);
    if (field === "detail") errors.detail = String(value);
  });
  return errors;
}

function signed(value) {
  const number = Number(value || 0);
  return number > 0 ? `+${number}` : String(number);
}

export default function StockAdjustmentDrawer({
  open,
  onClose,
  rows,
  branches,
  canViewAll,
  defaultBranch,
  initialRow,
  onSaved,
}) {
  const navigate = useNavigate();
  const user = getStoredUser();
  const initialBranch =
    initialRow?.branch?.code ||
    (!canViewAll ? user?.branch?.code || "" : defaultBranch && defaultBranch !== "all" ? defaultBranch : branches[0]?.code || "");

  const [branch, setBranch] = useState(initialBranch);
  const [itemId, setItemId] = useState(initialRow ? String(initialRow.id) : "");
  const [form, setForm] = useState({ quantity: "-1", reason: "damage", note: "" });
  const [retryId, setRetryId] = useState(newRetryId);
  const [submission, setSubmission] = useState(null);
  const [result, setResult] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [uncertain, setUncertain] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return undefined;
    function onKeyDown(event) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, open]);

  useEffect(() => {
    if (!open || !canViewAll || branch || branches.length === 0) return;
    setBranch(branches[0].code);
  }, [branch, branches, canViewAll, open]);

  const branchRows = useMemo(
    () =>
      rows.filter((row) => !branch || String(row.branch?.code || "") === branch),
    [branch, rows],
  );
  const selectedRow = useMemo(
    () => branchRows.find((row) => String(row.id) === itemId) || null,
    [branchRows, itemId],
  );

  const onHand = Number(selectedRow?.quantity_on_hand || 0);
  const reserved = Number(selectedRow?.quantity_reserved || 0);
  const quantityNumber = Number(form.quantity);
  const quantityValid =
    String(form.quantity).trim() !== "" &&
    Number.isInteger(quantityNumber) &&
    quantityNumber !== 0;
  const projected = quantityValid ? onHand + quantityNumber : onHand;
  const projectedAvailable = quantityValid ? projected - reserved : onHand - reserved;
  const canSave = Boolean(
    open && selectedRow && quantityValid && form.reason && !submitting,
  );

  function clearAttemptState() {
    setFieldErrors({});
    setSubmitError("");
    setResult(null);
    setSubmission(null);
    setUncertain(false);
    setRetryId(newRetryId());
  }

  function mutateForm(patch) {
    setForm((current) => ({ ...current, ...patch }));
    setFieldErrors({});
    setSubmitError("");
    if (result || submission || uncertain) clearAttemptState();
  }

  function selectBranch(value) {
    setBranch(value);
    setItemId("");
    if (result || submission || uncertain) clearAttemptState();
    setFieldErrors({});
    setSubmitError("");
  }

  function selectItem(value) {
    setItemId(value);
    if (result || submission || uncertain) clearAttemptState();
    setFieldErrors({});
    setSubmitError("");
  }

  const postAdjustment = useCallback(
    (payload, key) => {
      setSubmitting(true);
      setSubmitError("");
      setFieldErrors({});
      return api
        .post("/stock/adjustments/", payload)
        .then(({ data }) => {
          setResult({ ...data, used_retry_id: key });
          setSubmission({ payload, key });
          setUncertain(false);
          if (onSaved) onSaved(data);
        })
        .catch((err) => {
          if (err.response?.status === 401) {
            clearSession();
            navigate("/login", { replace: true });
            return;
          }
          const errors = parseFieldErrors(err);
          setFieldErrors(errors);
          setSubmitError(errors.detail || "Unable to save this adjustment.");
          setResult(null);
          setSubmission({ payload, key });
          const status = err.response?.status;
          setUncertain(!err.response || status >= 500 || status === 408);
        })
        .finally(() => setSubmitting(false));
    },
    [navigate, onSaved],
  );

  function saveAdjustment(event) {
    event.preventDefault();
    if (!selectedRow) {
      setFieldErrors({ item: "Select a branch stock item to adjust." });
      return;
    }
    if (!quantityValid) {
      setFieldErrors({
        quantity: "Enter a non-zero whole number quantity change.",
      });
      return;
    }
    const payload = {
      product: selectedRow.product.id,
      quantity: quantityNumber,
      reason: form.reason,
      reference: `ADJ-${selectedRow.item_label}`,
      note: form.note.trim(),
      idempotency_key: retryId,
    };
    if (selectedRow.variant?.id) payload.variant = selectedRow.variant.id;
    if (canViewAll) payload.branch = branch;
    postAdjustment(payload, retryId);
  }

  function retrySameAdjustment() {
    if (!submission || submitting) return;
    postAdjustment(submission.payload, submission.key);
  }

  function startDifferentAdjustment() {
    clearAttemptState();
    setForm({ quantity: "-1", reason: "damage", note: "" });
  }

  if (!open) return null;

  const selectedLabel = selectedRow
    ? `${selectedRow.product?.name || "Item"}${
        selectedRow.variant?.name ? ` · ${selectedRow.variant.name}` : ""
      }`
    : "Select a branch stock item";

  return (
    <div className="sa-overlay">
      <div
        className="sa-backdrop"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside
        className="sa-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="sa-title"
      >
        <header className="sa-drawer-header">
          <div className="sa-drawer-heading">
            <span className="sa-live-dot" aria-hidden="true" />
            <h2 id="sa-title">Record Adjustment</h2>
          </div>
          <div className="sa-header-meta">
            <span className="sa-live-badge">Live Draft</span>
            <button
              type="button"
              className="sa-close"
              onClick={onClose}
              aria-label="Close adjustment drawer"
            >
              ×
            </button>
          </div>
        </header>

        <form className="sa-form" onSubmit={saveAdjustment} noValidate>
          <div className="sa-field-block">
            <label className="sa-label" htmlFor="sa-branch">
              Branch / location <span className="sa-required">*</span>
            </label>
            <select
              id="sa-branch"
              className="sa-select"
              value={branch}
              disabled={!canViewAll}
              onChange={(event) => selectBranch(event.target.value)}
            >
              {canViewAll ? (
                branches.map((item) => (
                  <option key={item.id} value={item.code}>
                    {item.name} ({item.code})
                  </option>
                ))
              ) : (
                <option value={branch}>
                  {user?.branch?.name || "Assigned branch"}
                  {branch ? ` (${branch})` : ""}
                </option>
              )}
            </select>
            {fieldErrors.branch && (
              <p className="sa-field-error">{fieldErrors.branch}</p>
            )}
          </div>

          <div className="sa-field-block">
            <label className="sa-label" htmlFor="sa-item">
              Item / SKU / serial <span className="sa-required">*</span>
            </label>
            <select
              id="sa-item"
              className="sa-select"
              value={itemId}
              onChange={(event) => selectItem(event.target.value)}
            >
              <option value="">Select a stock item…</option>
              {branchRows.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.product?.name}
                  {row.variant?.name ? ` · ${row.variant.name}` : ""} ·{" "}
                  {row.item_label}
                </option>
              ))}
            </select>
            {fieldErrors.item && (
              <p className="sa-field-error">{fieldErrors.item}</p>
            )}
            {(fieldErrors.product || fieldErrors.variant) && (
              <p className="sa-field-error">
                {fieldErrors.product || fieldErrors.variant}
              </p>
            )}
          </div>

          <div className="sa-preview-card">
            <span className="sa-preview-mark" aria-hidden="true">
              {(selectedRow?.product?.name || "?").slice(0, 1).toUpperCase()}
            </span>
            <div className="sa-preview-copy">
              <div className="sa-preview-title">
                <strong>{selectedLabel}</strong>
                <span className="sa-preview-sku">
                  {selectedRow?.item_label || "Select an item"}
                </span>
              </div>
              <div className="sa-preview-metrics">
                <span>
                  On hand <strong>{onHand}</strong>
                </span>
                <span>
                  Reserved <strong>{reserved}</strong>
                </span>
                <span>
                  Available <strong>{onHand - reserved}</strong>
                </span>
              </div>
            </div>
          </div>

          <div className="sa-balance-grid">
            <div className="sa-field-block">
              <label className="sa-label" htmlFor="sa-quantity">
                Quantity delta <span className="sa-required">*</span>
              </label>
              <div className="sa-stepper">
                <button
                  type="button"
                  onClick={() =>
                    mutateForm({
                      quantity: String((quantityValid ? quantityNumber : 0) - 1),
                    })
                  }
                >
                  −
                </button>
                <input
                  id="sa-quantity"
                  className="sa-stepper-input"
                  value={form.quantity}
                  inputMode="numeric"
                  onChange={(event) =>
                    mutateForm({ quantity: event.target.value })
                  }
                />
                <button
                  type="button"
                  onClick={() =>
                    mutateForm({
                      quantity: String((quantityValid ? quantityNumber : 0) + 1),
                    })
                  }
                >
                  +
                </button>
              </div>
              {fieldErrors.quantity && (
                <p className="sa-field-error">{fieldErrors.quantity}</p>
              )}
            </div>
            <div className="sa-field-block">
              <span className="sa-label">New balance</span>
              <div className="sa-projected">
                <span>Projected</span>
                <strong className={projected < 0 ? "sa-negative" : ""}>
                  {projected} units
                </strong>
                <small>
                  Available after: {projectedAvailable < 0 ? 0 : projectedAvailable}
                </small>
              </div>
            </div>
          </div>

          <fieldset className="sa-fieldset">
            <legend className="sa-label">
              Reason code <span className="sa-required">*</span>
            </legend>
            <div className="sa-reason-grid">
              {REASONS.map((reason) => (
                <button
                  key={reason.value}
                  type="button"
                  className={`sa-reason-btn ${
                    form.reason === reason.value ? "sa-reason-active" : ""
                  }`}
                  aria-pressed={form.reason === reason.value}
                  onClick={() => mutateForm({ reason: reason.value })}
                >
                  <span>{reason.label}</span>
                  <span className="material-symbols-outlined sa-reason-icon">
                    {reason.icon}
                  </span>
                </button>
              ))}
            </div>
            {fieldErrors.reason && (
              <p className="sa-field-error">{fieldErrors.reason}</p>
            )}
          </fieldset>

          <div className="sa-field-block">
            <label className="sa-label" htmlFor="sa-note">
              Audit notes &amp; verification
            </label>
            <textarea
              id="sa-note"
              className="sa-textarea"
              rows="2"
              placeholder="Describe the damage, count variance or correction…"
              value={form.note}
              onChange={(event) => mutateForm({ note: event.target.value })}
            />
          </div>

          <div className="sa-auth-badge">
            <div className="sa-auth-person">
              <span className="sa-avatar" aria-hidden="true">
                {(user?.full_name || user?.email || "?")
                  .split(" ")
                  .map((part) => part[0])
                  .join("")
                  .slice(0, 2)
                  .toUpperCase()}
              </span>
              <span>
                <strong>{user?.full_name || user?.email}</strong>
                <small>{user?.role_label || "Active user"}</small>
              </span>
            </div>
            <span className="material-symbols-outlined sa-verified">
              verified_user
            </span>
          </div>

          {submitError && (
            <div className="sa-alert" role="alert">
              {submitError}
            </div>
          )}

          <button
            type="submit"
            className="sa-submit"
            disabled={!canSave}
          >
            <span className="material-symbols-outlined">check</span>
            {submitting ? "Committing…" : "Commit Stock Adjustment"}
          </button>
        </form>

        {submission && (
          <section className="sa-result" aria-live="polite">
            <div className="sa-result-heading">
              <span className="material-symbols-outlined">
                {result ? "check_circle" : "error_outline"}
              </span>
              <strong>
                {result
                  ? result.replayed
                    ? "Retry replayed — one movement only."
                    : "Adjustment recorded."
                  : uncertain
                    ? "Submission status uncertain."
                    : "Adjustment was not saved."}
              </strong>
            </div>
            {result && (
              <div className="sa-result-grid">
                <span>
                  Change <strong className={result.quantity_change < 0 ? "sa-negative" : "sa-positive"}>{signed(result.quantity_change)}</strong>
                </span>
                <span>
                  Reason{" "}
                  <strong>
                    {ADJUSTMENT_REASON_LABELS[result.adjustment_reason] ||
                      result.adjustment_reason}
                  </strong>
                </span>
                <span>
                  Balance <strong>{result.balance_before} → {result.balance_after}</strong>
                </span>
              </div>
            )}
            <p className="sa-retry-id">
              Retry ID <span>{submission.key}</span>
            </p>
            <div className="sa-result-actions">
              <button
                type="button"
                className="sa-secondary-btn"
                onClick={retrySameAdjustment}
                disabled={submitting}
              >
                Retry same adjustment
              </button>
              <button
                type="button"
                className="sa-link-btn"
                onClick={startDifferentAdjustment}
              >
                New adjustment
              </button>
              <Link className="sa-link-btn" to="/stock/history" onClick={onClose}>
                View Stock History
              </Link>
            </div>
          </section>
        )}

        {fieldErrors.idempotency_key && (
          <p className="sa-field-error sa-drawer-error">
            {fieldErrors.idempotency_key}
          </p>
        )}
      </aside>
    </div>
  );
}
