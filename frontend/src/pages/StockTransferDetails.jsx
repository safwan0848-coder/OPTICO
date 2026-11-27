import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  allowedActions,
  branchLabel,
  clearPersistedRetryUuid,
  eventDetail,
  formatApiError,
  formatDateTime,
  formatShortDateTime,
  getPersistedRetryUuid,
  handleUnauthorized,
  newRetryUuid,
  persistRetryUuid,
  shortBranchLabel,
  statusTone,
} from "../transferHelpers";

const ACTION_TITLES = {
  approve: "Approve Transfer",
  dispatch: "Dispatch Stock",
  receive: "Receive Stock",
  cancel: "Cancel Transfer",
};

function findStockRow(rows, line) {
  if (!line || !Array.isArray(rows)) return null;
  return (
    rows.find((row) => {
      const productMatch = String(row.product?.id ?? "") === String(line.product?.id ?? "");
      const variantMatch = String(row.variant?.id ?? "") === String(line.variant?.id ?? "");
      return productMatch && variantMatch;
    }) || null
  );
}

function Metric({ label, value, icon, tone = "", unit = "units" }) {
  return (
    <div className={`transfer-detail-metric ${tone}`}>
      <span className="transfer-detail-metric-label">
        {label}
        <span className="material-symbols-outlined">{icon}</span>
      </span>
      <span className="transfer-detail-metric-value">
        {value ?? 0}
        <span>{unit}</span>
      </span>
    </div>
  );
}

function EventTitle({ action }) {
  const titles = {
    approve: "Transfer approved",
    dispatch: "Consignment dispatched",
    receive: "Stock received",
    cancel: "Transfer cancelled",
  };
  return titles[action] || "Transfer requested";
}

export default function StockTransferDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const user = getStoredUser();

  const [transfer, setTransfer] = useState(null);
  const [sourceStock, setSourceStock] = useState(null);
  const [destinationStock, setDestinationStock] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(location.state?.notice || "");
  const [dialog, setDialog] = useState(null);

  const lines = useMemo(
    () => (Array.isArray(transfer?.lines) ? transfer.lines : []),
    [transfer],
  );
  const firstLine = lines[0] || null;
  const actions = useMemo(
    () => allowedActions(user, transfer),
    [transfer, user],
  );

  const loadStockSnapshots = useCallback(async (currentTransfer) => {
    if (!currentTransfer) return;
    const line = Array.isArray(currentTransfer.lines)
      ? currentTransfer.lines[0] || null
      : null;
    const branchId = currentTransfer.source_branch?.id;
    const destinationId = currentTransfer.destination_branch?.id;
    const requests = [
      branchId
        ? api.get("/stock/", { params: { branch: branchId } }).catch(() => ({ data: [] }))
        : Promise.resolve({ data: [] }),
      destinationId
        ? api.get("/stock/", { params: { branch: destinationId } }).catch(() => ({ data: [] }))
        : Promise.resolve({ data: [] }),
    ];
    const [sourceResponse, destinationResponse] = await Promise.all(requests);
    setSourceStock(
      findStockRow(Array.isArray(sourceResponse.data) ? sourceResponse.data : [], line),
    );
    setDestinationStock(
      findStockRow(
        Array.isArray(destinationResponse.data) ? destinationResponse.data : [],
        line,
      ),
    );
  }, []);

  const loadTransfer = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const { data } = await api.get(`/transfers/${id}/`);
      setTransfer(data);
      await loadStockSnapshots(data);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setError(
        err?.response?.status === 404
          ? "This stock transfer was not found or is outside your branch scope."
          : formatApiError(err, "Unable to load this stock transfer."),
      );
    } finally {
      setLoading(false);
    }
  }, [id, loadStockSnapshots, navigate]);

  useEffect(() => {
    loadTransfer();
  }, [loadTransfer]);

  const openDialog = useCallback(
    (kind) => {
      const key = `${id}:${kind}`;
      const retryUuid = getPersistedRetryUuid(key);
      const payload = { retry_uuid: retryUuid };
      if (kind === "approve") {
        payload.quantity_approved = firstLine?.quantity_requested || 1;
        payload.reference = "";
        payload.note = "";
      } else if (kind === "dispatch" || kind === "cancel") {
        payload.reference = "";
        payload.note = "";
      } else if (kind === "receive") {
        payload.lines = lines
          .filter((line) => Number(line.quantity_outstanding) > 0)
          .map((line) => ({
            line: line.id,
            received_quantity: Number(line.quantity_outstanding),
            discrepancy_quantity: 0,
            note: "",
          }));
      }
      setDialog({ kind, retryUuid, payload, error: "", conflict: false, busy: false });
    },
    [firstLine, id, lines],
  );

  useEffect(() => {
    const requestedAction = location.state?.openAction;
    if (!transfer || !requestedAction || !actions.includes(requestedAction)) return;
    openDialog(requestedAction);
    navigate(location.pathname, {
      replace: true,
      state: { notice: location.state?.notice || "" },
    });
  }, [actions, location.pathname, location.state, navigate, openDialog, transfer]);

  function updatePayload(patch) {
    setDialog((current) =>
      current ? { ...current, payload: { ...current.payload, ...patch } } : current,
    );
  }

  function updateReceiveLine(lineId, patch) {
    setDialog((current) => {
      if (!current) return current;
      const currentLines = Array.isArray(current.payload.lines) ? current.payload.lines : [];
      return {
        ...current,
        payload: {
          ...current.payload,
          lines: currentLines.map((line) =>
            String(line.line) === String(lineId) ? { ...line, ...patch } : line,
          ),
        },
      };
    });
  }

  function validateDialog() {
    if (!dialog || !transfer) return false;
    if (dialog.kind === "approve") {
      const quantity = Number(dialog.payload.quantity_approved);
      const requested = Number(firstLine?.quantity_requested) || 0;
      return Number.isInteger(quantity) && quantity >= 1 && quantity <= requested;
    }
    if (dialog.kind === "receive") {
      const receiptLines = Array.isArray(dialog.payload.lines) ? dialog.payload.lines : [];
      if (!receiptLines.length) return false;
      return receiptLines.every((receipt) => {
        const line = lines.find((item) => String(item.id) === String(receipt.line));
        const received = Number(receipt.received_quantity);
        const discrepancy = Number(receipt.discrepancy_quantity);
        const outstanding = Number(line?.quantity_outstanding) || 0;
        const total = received + discrepancy;
        if (!Number.isInteger(received) || !Number.isInteger(discrepancy)) return false;
        if (received < 0 || discrepancy < 0 || total < 1 || total > outstanding) return false;
        if (discrepancy > 0 && !String(receipt.note || "").trim()) return false;
        return true;
      });
    }
    return true;
  }

  function regenerateKey() {
    if (!dialog) return;
    const next = persistRetryUuid(`${id}:${dialog.kind}`, newRetryUuid());
    setDialog((current) => ({
      ...current,
      retryUuid: next,
      payload: { ...current.payload, retry_uuid: next },
      error: "",
      conflict: false,
    }));
  }

  async function runAction(retryUuidToUse = dialog?.retryUuid) {
    if (!dialog || dialog.busy) return;
    const kind = dialog.kind;
    const payload = { ...dialog.payload, retry_uuid: retryUuidToUse };
    setDialog((current) => ({ ...current, busy: true, error: "", conflict: false }));
    try {
      const { data, status } = await api.post(`/transfers/${id}/${kind}/`, payload);
      clearPersistedRetryUuid(`${id}:${kind}`);
      setTransfer(data);
      setNotice(
        status === 200
          ? "This action was already recorded. Showing the current transfer state."
          : `${ACTION_TITLES[kind]} completed successfully.`,
      );
      setDialog(null);
      await loadStockSnapshots(data);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      const conflict = err?.response?.status === 409;
      setDialog((current) => ({
        ...current,
        busy: false,
        conflict,
        error: formatApiError(err, `Unable to ${kind} this transfer.`),
      }));
    }
  }

  if (loading) {
    return (
      <AppShell>
        <div className="transfer-page">
          <div className="transfer-empty" role="status">
            <span className="transfer-empty-icon">
              <span className="material-symbols-outlined">local_shipping</span>
            </span>
            <h2 className="transfer-headline-md">Loading transfer…</h2>
          </div>
        </div>
      </AppShell>
    );
  }

  if (error || !transfer) {
    return (
      <AppShell>
        <div className="transfer-page">
          <div className="transfer-error-banner" role="alert">
            <span className="material-symbols-outlined">error</span>
            <span>{error || "This stock transfer is unavailable."}</span>
          </div>
          <div className="transfer-form-footer-actions">
            <Link className="transfer-btn transfer-btn-soft" to="/transfers">
              Back to Transfers
            </Link>
            <button type="button" className="transfer-btn transfer-btn-primary" onClick={loadTransfer}>
              Retry
            </button>
          </div>
        </div>
      </AppShell>
    );
  }

  const unresolved = Number(transfer.quantity_in_transit) || 0;
  const discrepancyQuantity = Number(transfer.quantity_discrepancy) || 0;
  const sourceOnHand = Number(sourceStock?.quantity_on_hand) || 0;
  const sourceReserved = Number(sourceStock?.quantity_reserved) || 0;
  const sourceAvailable = Number(sourceStock?.quantity_available) || 0;
  const sourceInTransit = Number(sourceStock?.quantity_in_transit) || 0;
  const destinationOnHand = Number(destinationStock?.quantity_on_hand) || 0;
  const stockLabel = (row, value) =>
    row ? `${value} units` : "Not visible for this branch";

  return (
    <AppShell>
      <div className="transfer-page">
        {notice && (
          <div className="transfer-notice" role="status">
            <span className="material-symbols-outlined">check_circle</span>
            <span>{notice}</span>
            <span className="transfer-error-actions">
              <button
                type="button"
                className="transfer-btn transfer-btn-soft"
                onClick={() => setNotice("")}
              >
                Dismiss
              </button>
            </span>
          </div>
        )}

        <div className="transfer-page-header">
          <div>
            <Link className="transfer-back-link" to="/transfers">
              <span className="material-symbols-outlined">arrow_back</span>
              Back to Transfers
            </Link>
            <h1 className="transfer-page-title">{transfer.reference}</h1>
            <p className="transfer-page-subtitle">
              Inter-branch consignment · requested {formatDateTime(transfer.requested_at)}
            </p>
          </div>
          <div className="transfer-detail-actions">
            {actions.map((action) => (
              <button
                key={action}
                type="button"
                className={`transfer-btn ${action === "receive" || action === "dispatch" ? "transfer-btn-secondary" : "transfer-btn-soft"}`}
                onClick={() => openDialog(action)}
              >
                <span className="material-symbols-outlined">
                  {action === "approve"
                    ? "check_circle"
                    : action === "dispatch"
                      ? "local_shipping"
                      : action === "receive"
                        ? "inventory"
                        : "block"}
                </span>
                {ACTION_TITLES[action]}
              </button>
            ))}
            <span className={`transfer-badge transfer-badge-${statusTone(transfer.status)}`}>
              <span className="transfer-badge-dot" />
              {transfer.status_label}
            </span>
          </div>
        </div>

        {transfer.has_discrepancy && (
          <div className="transfer-alert">
            <div className="transfer-alert-main">
              <span className="transfer-alert-icon">
                <span className="material-symbols-outlined">warning</span>
              </span>
              <div>
                <h2 className="transfer-alert-title">
                  Unresolved transit discrepancy ({discrepancyQuantity}{" "}
                  {discrepancyQuantity === 1 ? "unit" : "units"} logged)
                </h2>
                <p className="transfer-alert-copy">
                  {unresolved} units remain in transit across {lines.length} line
                  {lines.length === 1 ? "" : "s"}. Receipts and variance notes are recorded in the audit log.
                </p>
              </div>
            </div>
            <span className="transfer-alert-tag">Variance open</span>
          </div>
        )}

        <div className="transfer-detail-grid">
          <div className="transfer-detail-main">
            <section className="transfer-side-card">
              <div className="transfer-section-head">
                <span className="transfer-section-heading">
                  <span className="material-symbols-outlined">alt_route</span>
                  <h2 className="transfer-headline-md">Inter-Branch Route &amp; Logistics</h2>
                </span>
                <span className="transfer-section-tag">
                  {transfer.external_reference || "Direct transfer"}
                </span>
              </div>
              <div className="transfer-route-grid">
                <div className="transfer-route-node-card">
                  <span className="transfer-route-node-label">
                    Source Branch
                    <span className="transfer-route-dot" />
                  </span>
                  <p className="transfer-route-node-name">
                    {branchLabel(transfer.source_branch)}
                  </p>
                  <p className="transfer-route-node-sub">Requested by {transfer.requested_by || "—"}</p>
                </div>
                <div className="transfer-route-connector">
                  <span className="transfer-connector-line">
                    <span className="material-symbols-outlined">local_shipping</span>
                  </span>
                  <span className="transfer-connector-label">
                    {transfer.status === "dispatched" || transfer.status === "received"
                      ? "In transit / delivered"
                      : "Awaiting dispatch"}
                  </span>
                  <span className="transfer-connector-mono transfer-mono">
                    {formatShortDateTime(transfer.dispatched_at)}
                  </span>
                </div>
                <div className="transfer-route-node-card">
                  <span className="transfer-route-node-label">
                    Destination Branch
                    <span className="transfer-route-dot transfer-route-dot-destination" />
                  </span>
                  <p className="transfer-route-node-name">
                    {branchLabel(transfer.destination_branch)}
                  </p>
                  <p className="transfer-route-node-sub">
                    Received by {transfer.received_by || "—"}
                  </p>
                </div>
              </div>
            </section>

            <section className="transfer-side-card">
              <div className="transfer-section-head">
                <span className="transfer-section-heading">
                  <span className="material-symbols-outlined">eyeglasses</span>
                  <h2 className="transfer-headline-md">Transferred Item &amp; Variant Manifest</h2>
                </span>
                <span className="transfer-section-tag transfer-mono">
                  {firstLine?.product?.sku || firstLine?.variant?.sku || "SKU —"}
                </span>
              </div>
              <div className="transfer-line-list">
                {lines.map((line) => (
                  <div className="transfer-line-row" key={line.id}>
                    <div className="transfer-line-main">
                      <span className="transfer-line-icon">
                        <span className="material-symbols-outlined">eyeglasses</span>
                      </span>
                      <span className="transfer-cell-stack">
                        <span className="transfer-line-title">{line.item}</span>
                        <span className="transfer-line-sub">
                          {line.variant?.name || "Standard item"} · {line.product?.sku || "SKU —"}
                        </span>
                      </span>
                    </div>
                    <div className="transfer-line-metrics">
                      <div className="transfer-line-metric">
                        <div className="transfer-line-metric-label">Outstanding</div>
                        <div className="transfer-line-metric-value">
                          {line.quantity_outstanding}
                        </div>
                      </div>
                      <div
                        className={`transfer-line-metric ${line.has_discrepancy ? "transfer-line-metric-alert" : ""}`}
                      >
                        <div className="transfer-line-metric-label">Variance</div>
                        <div className="transfer-line-metric-value">
                          {line.quantity_discrepancy}
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section className="transfer-side-card">
              <div className="transfer-section-head">
                <span className="transfer-section-heading">
                  <span className="material-symbols-outlined">balance</span>
                  <h2 className="transfer-headline-md">Quantity Reconciled Breakdown</h2>
                </span>
                <span className="transfer-field-error-label">
                  Net variance: {discrepancyQuantity} {discrepancyQuantity === 1 ? "unit" : "units"}
                </span>
              </div>
              <div className="transfer-detail-metric-grid">
                <Metric label="Requested" value={transfer.quantity_requested} icon="assignment" />
                <Metric
                  label="Approved"
                  value={transfer.quantity_approved}
                  icon="check_circle"
                  tone="transfer-detail-metric-info"
                />
                <Metric
                  label="Dispatched"
                  value={transfer.quantity_dispatched}
                  icon="local_shipping"
                  tone="transfer-detail-metric-info"
                />
                <Metric
                  label="Received"
                  value={transfer.quantity_received}
                  icon="check_circle"
                  tone="transfer-detail-metric-success"
                />
                <Metric
                  label="Discrepancy"
                  value={transfer.quantity_discrepancy}
                  icon="error"
                  tone="transfer-detail-metric-error"
                />
                <Metric
                  label="In transit"
                  value={transfer.quantity_in_transit}
                  icon="local_shipping"
                />
              </div>
              <div className="transfer-ledger">
                <div className="transfer-ledger-head">
                  <span>Ledger balance impact</span>
                  <span>{shortBranchLabel(transfer.destination_branch)} base ledger</span>
                </div>
                <div className="transfer-ledger-body">
                  <div className="transfer-ledger-row">
                    <span>Source on hand</span>
                    <span className="transfer-mono">{stockLabel(sourceStock, sourceOnHand)}</span>
                  </div>
                  <div className="transfer-ledger-row">
                    <span>Source reserved for transfers</span>
                    <span className="transfer-mono">{stockLabel(sourceStock, sourceReserved)}</span>
                  </div>
                  <div className="transfer-ledger-row">
                    <span>Source available to sell</span>
                    <span className="transfer-mono">{stockLabel(sourceStock, sourceAvailable)}</span>
                  </div>
                  <div className="transfer-ledger-row">
                    <span>Source in transit (unresolved)</span>
                    <span className="transfer-mono">{stockLabel(sourceStock, sourceInTransit)}</span>
                  </div>
                  <div className="transfer-ledger-row">
                    <span>Destination physical received</span>
                    <span className="transfer-mono">{transfer.quantity_received} units</span>
                  </div>
                  <div className="transfer-ledger-row">
                    <span>Current destination on hand</span>
                    <span className="transfer-mono">
                      {stockLabel(destinationStock, destinationOnHand)}
                    </span>
                  </div>
                  {discrepancyQuantity > 0 && (
                    <div className="transfer-ledger-row alert">
                      <span>Discrepancy held for investigation</span>
                      <span className="transfer-mono">{discrepancyQuantity} units</span>
                    </div>
                  )}
                </div>
              </div>
            </section>
          </div>

          <aside className="transfer-detail-side">
            <section className="transfer-side-card">
              <div className="transfer-section-head">
                <span className="transfer-section-heading">
                  <span className="material-symbols-outlined">history</span>
                  <h2 className="transfer-headline-md">Audit &amp; Custody Log</h2>
                </span>
                <span className="material-symbols-outlined">lock_clock</span>
              </div>
              <div className="transfer-timeline">
                {(transfer.events || []).map((event, index) => (
                  <div
                    className={`transfer-timeline-item ${index === (transfer.events || []).length - 1 ? "transfer-timeline-item-current" : ""}`}
                    key={event.id}
                  >
                    <div className="transfer-timeline-head">
                      <span className="transfer-timeline-title">
                        <EventTitle action={event.action} />
                      </span>
                      <span className="transfer-timeline-time">
                        {formatShortDateTime(event.created_at)}
                      </span>
                    </div>
                    <p className="transfer-timeline-actor">
                      {event.actor_name || event.actor || "System"}
                    </p>
                    <p className="transfer-timeline-detail">{eventDetail(event)}</p>
                  </div>
                ))}
              </div>
            </section>

            <section className="transfer-support-card">
              <h3 className="transfer-headline-md">Workflow Control</h3>
              <p>
                Actions are limited to the current status and your branch assignment. Reserved source
                stock is released automatically when a request is cancelled before dispatch.
              </p>
              <div className="transfer-impact-row" style={{ marginTop: 12 }}>
                <span>Requested by</span>
                <strong>{transfer.requested_by || "—"}</strong>
              </div>
              <div className="transfer-impact-row">
                <span>Approved by</span>
                <strong>{transfer.approved_by || "—"}</strong>
              </div>
              <div className="transfer-impact-row">
                <span>Dispatched by</span>
                <strong>{transfer.dispatched_by || "—"}</strong>
              </div>
              <div className="transfer-impact-row">
                <span>Cancelled by</span>
                <strong>{transfer.cancelled_by || "—"}</strong>
              </div>
            </section>
          </aside>
        </div>

        {dialog && (
          <div
            className="transfer-dialog-backdrop"
            role="presentation"
            onMouseDown={(event) => {
              if (event.target === event.currentTarget && !dialog.busy) setDialog(null);
            }}
          >
            <div className="transfer-dialog" role="dialog" aria-modal="true" aria-labelledby="transfer-dialog-title">
              <div className="transfer-dialog-head">
                <div className="transfer-dialog-title-wrap">
                  <span className="transfer-dialog-icon">
                    <span className="material-symbols-outlined">
                      {dialog.kind === "receive" ? "inventory" : "assignment"}
                    </span>
                  </span>
                  <div>
                    <div className="transfer-dialog-title-row">
                      <h3 id="transfer-dialog-title" className="transfer-headline-md">
                        {ACTION_TITLES[dialog.kind]}
                      </h3>
                      <span className="transfer-section-tag transfer-mono">{transfer.reference}</span>
                    </div>
                    <p className="transfer-dialog-subtitle">
                      Inward inspection &amp; ledger confirmation
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  className="transfer-icon-button"
                  aria-label="Close dialog"
                  disabled={dialog.busy}
                  onClick={() => setDialog(null)}
                >
                  <span className="material-symbols-outlined">close</span>
                </button>
              </div>

              <div className="transfer-dialog-body">
                {dialog.error && (
                  <div className="transfer-error-banner" role="alert">
                    <span className="material-symbols-outlined">error</span>
                    <span>
                      {dialog.error}
                      {dialog.conflict
                        ? " Generate a new action key if you changed the details."
                        : " Retrying with the same key is safe."}
                    </span>
                  </div>
                )}

                {dialog.kind === "approve" && (
                  <>
                    <div className="transfer-receive-summary">
                      <span className="transfer-cell-stack">
                        <span className="transfer-field-hint">Requested quantity</span>
                        <span className="transfer-cell-primary">
                          {firstLine?.item || "Stock item"}
                        </span>
                      </span>
                      <span className="transfer-numeric">{firstLine?.quantity_requested || 0}</span>
                    </div>
                    <div className="transfer-receive-fields">
                      <div className="transfer-receive-field">
                        <label htmlFor="approve-quantity">Quantity to approve</label>
                        <input
                          id="approve-quantity"
                          type="number"
                          min="1"
                          max={firstLine?.quantity_requested || 1}
                          value={dialog.payload.quantity_approved ?? 1}
                          onChange={(event) =>
                            updatePayload({ quantity_approved: Number(event.target.value) })
                          }
                        />
                      </div>
                      <div className="transfer-receive-field">
                        <label htmlFor="approve-reference">Reference (optional)</label>
                        <input
                          id="approve-reference"
                          className="transfer-input"
                          style={{ textAlign: "left", fontSize: 13, fontWeight: 400 }}
                          maxLength={120}
                          value={dialog.payload.reference || ""}
                          onChange={(event) => updatePayload({ reference: event.target.value })}
                          placeholder="Approval reference"
                        />
                      </div>
                    </div>
                    <div className="transfer-field">
                      <label className="transfer-field-label" htmlFor="approve-note">
                        Approval note
                      </label>
                      <textarea
                        id="approve-note"
                        className="transfer-textarea"
                        rows={3}
                        value={dialog.payload.note || ""}
                        onChange={(event) => updatePayload({ note: event.target.value })}
                      />
                    </div>
                  </>
                )}

                {(dialog.kind === "dispatch" || dialog.kind === "cancel") && (
                  <>
                    <div className="transfer-receive-summary">
                      <span className="transfer-cell-stack">
                        <span className="transfer-field-hint">Transfer</span>
                        <span className="transfer-cell-primary">
                          {shortBranchLabel(transfer.source_branch)} →{" "}
                          {shortBranchLabel(transfer.destination_branch)}
                        </span>
                      </span>
                      <span className="transfer-numeric">
                        {dialog.kind === "dispatch"
                          ? transfer.quantity_approved
                          : transfer.quantity_in_transit}
                      </span>
                    </div>
                    <div className="transfer-receive-fields">
                      <div className="transfer-receive-field">
                        <label htmlFor="action-reference">Reference (optional)</label>
                        <input
                          id="action-reference"
                          className="transfer-input"
                          style={{ textAlign: "left", fontSize: 13, fontWeight: 400 }}
                          maxLength={120}
                          value={dialog.payload.reference || ""}
                          onChange={(event) => updatePayload({ reference: event.target.value })}
                          placeholder="Waybill or gate pass"
                        />
                      </div>
                      <div className="transfer-receive-field">
                        <label htmlFor="action-note">Note (optional)</label>
                        <input
                          id="action-note"
                          className="transfer-input"
                          style={{ textAlign: "left", fontSize: 13, fontWeight: 400 }}
                          value={dialog.payload.note || ""}
                          onChange={(event) => updatePayload({ note: event.target.value })}
                          placeholder="Audit note"
                        />
                      </div>
                    </div>
                    {dialog.kind === "cancel" && (
                      <div className="transfer-receive-warning">
                        <span className="material-symbols-outlined">warning</span>
                        <span>
                          Cancelling releases the approved reservation at the source branch. This cannot be
                          undone.
                        </span>
                      </div>
                    )}
                  </>
                )}

                {dialog.kind === "receive" && (
                  <>
                    <div className="transfer-receive-summary">
                      <span className="transfer-cell-stack">
                        <span className="transfer-field-hint">SKU / item</span>
                        <span className="transfer-cell-primary">{firstLine?.item || "Stock item"}</span>
                        <span className="transfer-cell-secondary">
                          {firstLine?.variant?.name || "Standard item"}
                        </span>
                      </span>
                      <span className="transfer-receive-summary-stats">
                        <span className="transfer-qty-chip">
                          Dispatched {transfer.quantity_dispatched}
                        </span>
                        <span className="transfer-qty-chip">
                          Outstanding {unresolved}
                        </span>
                      </span>
                    </div>
                    {(dialog.payload.lines || []).map((receipt) => {
                      const line = lines.find((item) => String(item.id) === String(receipt.line));
                      const outstanding = Number(line?.quantity_outstanding) || 0;
                      const received = Number(receipt.received_quantity) || 0;
                      const discrepancy = Number(receipt.discrepancy_quantity) || 0;
                      const variance = Math.max(0, outstanding - received - discrepancy);
                      return (
                        <div className="transfer-receive-line" key={receipt.line}>
                          <div className="transfer-receive-line-head">
                            <span className="transfer-cell-primary">{line?.item || `Line ${receipt.line}`}</span>
                            <span className="transfer-qty-chip">{outstanding} outstanding</span>
                          </div>
                          <div className="transfer-receive-fields">
                            <div className="transfer-receive-field">
                              <label htmlFor={`received-${receipt.line}`}>Physical received</label>
                              <input
                                id={`received-${receipt.line}`}
                                type="number"
                                min="0"
                                max={outstanding}
                                value={receipt.received_quantity}
                                onChange={(event) => {
                                  const next = Math.min(
                                    Math.max(0, Number(event.target.value) || 0),
                                    outstanding,
                                  );
                                  updateReceiveLine(receipt.line, {
                                    received_quantity: next,
                                    discrepancy_quantity: Math.min(
                                      Number(receipt.discrepancy_quantity) || 0,
                                      Math.max(0, outstanding - next),
                                    ),
                                  });
                                }}
                              />
                            </div>
                            <div className="transfer-receive-field">
                              <label htmlFor={`variance-${receipt.line}`}>Discrepancy qty</label>
                              <input
                                id={`variance-${receipt.line}`}
                                type="number"
                                min="0"
                                max={outstanding}
                                value={receipt.discrepancy_quantity}
                                onChange={(event) => {
                                  const next = Math.min(
                                    Math.max(0, Number(event.target.value) || 0),
                                    Math.max(0, outstanding - received),
                                  );
                                  updateReceiveLine(receipt.line, { discrepancy_quantity: next });
                                }}
                              />
                            </div>
                          </div>
                          <div className="transfer-validation-actions">
                            <button
                              type="button"
                              onClick={() =>
                                updateReceiveLine(receipt.line, {
                                  received_quantity: outstanding,
                                  discrepancy_quantity: 0,
                                })
                              }
                            >
                              Full receipt
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                updateReceiveLine(receipt.line, {
                                  received_quantity: received,
                                  discrepancy_quantity: Math.max(0, outstanding - received),
                                })
                              }
                            >
                              Flag remainder
                            </button>
                          </div>
                          {(discrepancy > 0 || variance > 0) && (
                            <div className="transfer-receive-warning">
                              <span className="material-symbols-outlined">warning</span>
                              <span>
                                {discrepancy > 0
                                  ? `${discrepancy} ${discrepancy === 1 ? "unit" : "units"} will be logged as a discrepancy.`
                                 : `${variance} ${variance === 1 ? "unit" : "units"} remain unresolved in transit.`}
                              </span>
                            </div>
                          )}
                          <div className="transfer-field">
                            <label
                              className="transfer-field-label"
                              htmlFor={`receipt-note-${receipt.line}`}
                            >
                              Discrepancy / intake note
                              {discrepancy > 0 && (
                                <span className="transfer-field-error-label">Required for variance</span>
                              )}
                            </label>
                            <textarea
                              id={`receipt-note-${receipt.line}`}
                              className="transfer-textarea"
                              rows={2}
                              value={receipt.note || ""}
                              onChange={(event) =>
                                updateReceiveLine(receipt.line, { note: event.target.value })
                              }
                              placeholder="Record physical count or parcel condition..."
                            />
                          </div>
                        </div>
                      );
                    })}
                  </>
                )}
              </div>

              <div className="transfer-dialog-foot">
                <span className="transfer-field-hint transfer-mono">
                  Retry key: {dialog.retryUuid.slice(0, 8)}…
                </span>
                <div className="transfer-form-footer-actions">
                  {dialog.conflict && (
                    <button type="button" className="transfer-btn transfer-btn-soft" onClick={regenerateKey}>
                      New action key
                    </button>
                  )}
                  {dialog.error && !dialog.conflict && (
                    <button
                      type="button"
                      className="transfer-btn transfer-btn-soft"
                      disabled={dialog.busy}
                      onClick={() => runAction(dialog.retryUuid)}
                    >
                      Retry same key
                    </button>
                  )}
                  <button
                    type="button"
                    className="transfer-btn transfer-btn-soft"
                    disabled={dialog.busy}
                    onClick={() => setDialog(null)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className={`transfer-btn ${dialog.kind === "receive" && (Array.isArray(dialog.payload.lines) ? dialog.payload.lines : []).some((line) => Number(line.discrepancy_quantity) > 0) ? "transfer-btn-warn" : "transfer-btn-secondary"}`}
                    disabled={dialog.busy || !validateDialog()}
                    onClick={() => runAction(dialog.retryUuid)}
                  >
                    <span className="material-symbols-outlined">verified</span>
                    {dialog.busy
                      ? "Working…"
                      : dialog.kind === "receive"
                        ? "Confirm Receipt"
                        : `Confirm ${ACTION_TITLES[dialog.kind]}`}
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}
