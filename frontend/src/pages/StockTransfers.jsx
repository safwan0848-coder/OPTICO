import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  allowedActions,
  canRequestTransfer,
  formatApiError,
  handleUnauthorized,
  shortBranchLabel,
  statusTone,
  TRANSFER_STATUSES,
} from "../transferHelpers";

const ACTION_LABELS = {
  approve: "Approve",
  dispatch: "Dispatch",
  receive: "Receive",
  cancel: "Cancel",
};

function dateParts(value) {
  if (!value) return { date: "—", time: "—" };
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return { date: "—", time: "—" };
  return {
    date: parsed.toLocaleDateString(undefined, {
      day: "2-digit",
      month: "short",
      year: "numeric",
    }),
    time: parsed.toLocaleTimeString(undefined, {
      hour: "2-digit",
      minute: "2-digit",
    }),
  };
}

function itemSummary(transfer) {
  const lines = Array.isArray(transfer?.lines) ? transfer.lines : [];
  if (!lines.length) return { title: "No items", detail: "" };
  const title = lines[0].item || lines[0].product?.name || "Stock item";
  const rest = lines.length > 1 ? ` +${lines.length - 1} more` : "";
  const variant = lines[0].variant?.name || "";
  return {
    title: `${title}${rest}`,
    detail: variant ? `${variant} · ${transfer.quantity_requested} requested` : `${transfer.quantity_requested} requested`,
  };
}

function StatusPill({ status, label }) {
  return (
    <span className={`transfer-badge transfer-badge-${statusTone(status)}`}>
      <span className="transfer-badge-dot" />
      {label}
    </span>
  );
}

function BranchCell({ branch, icon }) {
  return (
    <div className="transfer-branch-cell">
      <span className="transfer-branch-icon">
        <span className="material-symbols-outlined">{icon}</span>
      </span>
      <span className="transfer-cell-stack">
        <span className="transfer-branch-name">{branch?.name || "—"}</span>
        <span className="transfer-cell-secondary transfer-mono">
          {branch?.code || "—"}
        </span>
      </span>
    </div>
  );
}

export default function StockTransfersPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const canCreate = canRequestTransfer(user);

  const [transfers, setTransfers] = useState([]);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadTransfers = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const { data } = await api.get("/transfers/");
      setTransfers(Array.isArray(data) ? data : []);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      if (err?.response?.status === 403) clearSession();
      setError(formatApiError(err, "Unable to load stock transfers."));
    } finally {
      setLoading(false);
    }
  }, [navigate]);

  useEffect(() => {
    loadTransfers();
  }, [loadTransfers]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  const counts = useMemo(() => {
    const result = { all: transfers.length };
    TRANSFER_STATUSES.forEach(({ value }) => {
      result[value] = transfers.filter((transfer) => transfer.status === value).length;
    });
    return result;
  }, [transfers]);

  const stats = useMemo(() => {
    const inTransit = transfers
      .filter((transfer) => transfer.status === "dispatched")
      .reduce((total, transfer) => total + (Number(transfer.quantity_in_transit) || 0), 0);
    const received = transfers.reduce(
      (total, transfer) => total + (Number(transfer.quantity_received) || 0),
      0,
    );
    const discrepancies = transfers.filter((transfer) => transfer.has_discrepancy).length;
    return { inTransit, received, discrepancies };
  }, [transfers]);

  const visibleTransfers = useMemo(() => {
    const query = debouncedSearch.trim().toLowerCase();
    return transfers.filter((transfer) => {
      if (statusFilter !== "all" && transfer.status !== statusFilter) return false;
      if (!query) return true;
      const haystack = [
        transfer.reference,
        transfer.external_reference,
        transfer.source_branch?.code,
        transfer.source_branch?.name,
        transfer.destination_branch?.code,
        transfer.destination_branch?.name,
        ...(transfer.lines || []).flatMap((line) => [
          line.item,
          line.product?.name,
          line.product?.sku,
          line.variant?.name,
          line.variant?.sku,
        ]),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [transfers, debouncedSearch, statusFilter]);

  function openAction(transfer, action) {
    navigate(`/transfers/${transfer.id}`, { state: { openAction: action } });
  }

  return (
    <AppShell>
      <div className="transfer-page">
        {error && (
          <div className="transfer-error-banner" role="alert">
            <span className="material-symbols-outlined">error</span>
            <span>{error}</span>
            <span className="transfer-error-actions">
              <button type="button" className="transfer-btn transfer-btn-soft" onClick={loadTransfers}>
                Retry
              </button>
            </span>
          </div>
        )}

        <div className="transfer-page-header">
          <div>
            <h1 className="transfer-page-title">Stock Transfers</h1>
            <p className="transfer-page-subtitle">Inter-branch inventory &amp; Rx movements</p>
          </div>
          {canCreate && (
            <Link className="transfer-btn transfer-btn-primary" to="/transfers/new">
              <span className="material-symbols-outlined">add</span>
              Add Transfer
            </Link>
          )}
        </div>

        <div className="transfer-summary-grid">
          <div className="transfer-metric-card">
            <div className="transfer-metric-card-head">
              <span className="transfer-metric-card-label">Awaiting Approval</span>
              <span className="transfer-metric-icon">
                <span className="material-symbols-outlined">pending_actions</span>
              </span>
            </div>
            <div className="transfer-metric-value-row">
              <span className="transfer-metric-value">{counts.requested || 0}</span>
              <span className="transfer-metric-tag">Requested</span>
            </div>
            <div className="transfer-progress-track">
              <div
                className="transfer-progress-fill"
                style={{ width: `${Math.min(100, (counts.requested || 0) * 12)}%` }}
              />
            </div>
          </div>
          <div className="transfer-metric-card">
            <div className="transfer-metric-card-head">
              <span className="transfer-metric-card-label">Units In Transit</span>
              <span className="transfer-metric-icon">
                <span className="material-symbols-outlined">local_shipping</span>
              </span>
            </div>
            <div className="transfer-metric-value-row">
              <span className="transfer-metric-value">{stats.inTransit}</span>
              <span className="transfer-metric-tag">Unresolved</span>
            </div>
            <div className="transfer-progress-track">
              <div
                className="transfer-progress-fill"
                style={{ width: `${Math.min(100, stats.inTransit * 6)}%` }}
              />
            </div>
          </div>
          <div className="transfer-metric-card">
            <div className="transfer-metric-card-head">
              <span className="transfer-metric-card-label">Discrepancy Alerts</span>
              <span className="transfer-metric-icon transfer-metric-icon-error">
                <span className="material-symbols-outlined">warning</span>
              </span>
            </div>
            <div className="transfer-metric-value-row">
              <span className="transfer-metric-value transfer-metric-value-error">
                {stats.discrepancies}
              </span>
              <span className="transfer-metric-tag transfer-metric-tag-error">Needs review</span>
            </div>
            <div className="transfer-progress-track">
              <div
                className="transfer-progress-fill transfer-progress-fill-error"
                style={{ width: `${Math.min(100, stats.discrepancies * 20)}%` }}
              />
            </div>
          </div>
          <div className="transfer-metric-card">
            <div className="transfer-metric-card-head">
              <span className="transfer-metric-card-label">Units Received</span>
              <span className="transfer-metric-icon transfer-metric-icon-success">
                <span className="material-symbols-outlined">verified</span>
              </span>
            </div>
            <div className="transfer-metric-value-row">
              <span className="transfer-metric-value">{stats.received}</span>
              <span className="transfer-metric-tag">Ledger credited</span>
            </div>
            <div className="transfer-progress-track">
              <div
                className="transfer-progress-fill transfer-progress-fill-success"
                style={{ width: `${Math.min(100, stats.received * 4)}%` }}
              />
            </div>
          </div>
        </div>

        <div className="transfer-filter-strip">
          <label className="transfer-search">
            <span className="material-symbols-outlined">search</span>
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search transfer ID, branch, or SKU..."
              aria-label="Search stock transfers"
            />
          </label>
          <div className="transfer-status-tabs transfer-scroll" role="group" aria-label="Filter by status">
            <button
              type="button"
              className={`transfer-status-tab ${statusFilter === "all" ? "transfer-status-tab-active" : ""}`}
              onClick={() => setStatusFilter("all")}
            >
              All <span className="transfer-status-tab-count">{counts.all || 0}</span>
            </button>
            {TRANSFER_STATUSES.map(({ value, label }) => (
              <button
                key={value}
                type="button"
                className={`transfer-status-tab ${statusFilter === value ? "transfer-status-tab-active" : ""}`}
                onClick={() => setStatusFilter(value)}
              >
                {label}{" "}
                <span className="transfer-status-tab-count">{counts[value] || 0}</span>
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="transfer-empty" role="status">
            <span className="transfer-empty-icon">
              <span className="material-symbols-outlined">swap_horiz</span>
            </span>
            <h2 className="transfer-headline-md">Loading transfers…</h2>
          </div>
        ) : visibleTransfers.length === 0 ? (
          <div className="transfer-empty">
            <span className="transfer-empty-icon">
              <span className="material-symbols-outlined">swap_horiz</span>
            </span>
            <div>
              <h2 className="transfer-headline-md">No stock transfers found</h2>
              <p className="transfer-page-subtitle">
                No transfers match your criteria. Clear the filter or initiate a new transfer.
              </p>
            </div>
            <div className="transfer-form-footer-actions">
              <button
                type="button"
                className="transfer-btn transfer-btn-soft"
                onClick={() => {
                  setSearch("");
                  setStatusFilter("all");
                }}
              >
                Clear Filters
              </button>
              {canCreate && (
                <Link className="transfer-btn transfer-btn-primary" to="/transfers/new">
                  <span className="material-symbols-outlined">add</span>
                  Initiate New Transfer
                </Link>
              )}
            </div>
          </div>
        ) : (
          <>
            <div className="transfer-table-card">
              <div className="transfer-table-scroll transfer-scroll">
                <table className="transfer-table">
                  <thead>
                    <tr>
                      <th scope="col">Transfer Ref</th>
                      <th scope="col">Source Branch</th>
                      <th scope="col">Destination Branch</th>
                      <th scope="col">Items &amp; Variant</th>
                      <th scope="col">Requested Date</th>
                      <th scope="col">Status</th>
                      <th scope="col">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleTransfers.map((transfer) => {
                      const summary = itemSummary(transfer);
                      const date = dateParts(transfer.requested_at);
                      const nextAction = allowedActions(user, transfer)[0];
                      return (
                        <tr key={transfer.id}>
                          <td>
                            <span className="transfer-cell-stack">
                              <span className="transfer-cell-primary">{transfer.reference}</span>
                              <span className="transfer-cell-secondary transfer-mono">
                                {transfer.external_reference || `#${transfer.id}`}
                              </span>
                            </span>
                          </td>
                          <td>
                            <BranchCell branch={transfer.source_branch} icon="store" />
                          </td>
                          <td>
                            <BranchCell branch={transfer.destination_branch} icon="warehouse" />
                          </td>
                          <td>
                            <span className="transfer-cell-stack">
                              <span className="transfer-cell-primary">{summary.title}</span>
                              <span className="transfer-cell-secondary">{summary.detail}</span>
                              <span className="transfer-qty-chips">
                                <span className="transfer-qty-chip">
                                  In transit {transfer.quantity_in_transit || 0}
                                </span>
                                <span className="transfer-qty-chip">
                                  Received {transfer.quantity_received || 0}
                                </span>
                                {(transfer.quantity_discrepancy || 0) > 0 && (
                                  <span className="transfer-qty-chip transfer-qty-chip-alert">
                                    Variance {transfer.quantity_discrepancy}
                                  </span>
                                )}
                              </span>
                            </span>
                          </td>
                          <td>
                            <span className="transfer-cell-stack">
                              <span className="transfer-cell-primary">{date.date}</span>
                              <span className="transfer-cell-secondary transfer-mono">{date.time}</span>
                            </span>
                          </td>
                          <td>
                            <StatusPill status={transfer.status} label={transfer.status_label} />
                          </td>
                          <td>
                            <span className="transfer-row-actions">
                              {nextAction && (
                                <button
                                  type="button"
                                  className="transfer-btn transfer-btn-link"
                                  onClick={() => openAction(transfer, nextAction)}
                                >
                                  {ACTION_LABELS[nextAction]}
                                </button>
                              )}
                              <Link
                                className="transfer-btn transfer-btn-link"
                                to={`/transfers/${transfer.id}`}
                              >
                                View Details
                                <span className="material-symbols-outlined">chevron_right</span>
                              </Link>
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="transfer-table-footer">
                <span>
                  Showing <strong>{visibleTransfers.length}</strong> of <strong>{transfers.length}</strong>{" "}
                  inter-branch transfers
                </span>
                <span>Auto-synced with central inventory ledger</span>
              </div>
            </div>

            <div className="transfer-mobile-list">
              {visibleTransfers.map((transfer) => {
                const summary = itemSummary(transfer);
                const date = dateParts(transfer.requested_at);
                return (
                  <article className="transfer-mobile-card" key={transfer.id}>
                    <div className="transfer-mobile-card-head">
                      <span className="transfer-mobile-ref">
                        <span className="material-symbols-outlined">
                          {transfer.status === "dispatched" ? "local_shipping" : "swap_horiz"}
                        </span>
                        {transfer.reference}
                      </span>
                      <StatusPill status={transfer.status} label={transfer.status_label} />
                    </div>
                    <div className="transfer-route-strip">
                      <span className="transfer-route-node">
                        <span className="material-symbols-outlined">storefront</span>
                        <span>{shortBranchLabel(transfer.source_branch)}</span>
                      </span>
                      <span className="transfer-route-arrow">
                        <span className="material-symbols-outlined">east</span>
                      </span>
                      <span className="transfer-route-node">
                        <span className="material-symbols-outlined">domain</span>
                        <span>{shortBranchLabel(transfer.destination_branch)}</span>
                      </span>
                    </div>
                    <div className="transfer-mobile-item">
                      <span className="transfer-mobile-item-icon">
                        <span className="material-symbols-outlined">eyeglasses</span>
                      </span>
                      <span className="transfer-cell-stack">
                        <span className="transfer-cell-primary">{summary.title}</span>
                        <span className="transfer-cell-secondary">
                          {transfer.quantity_requested} requested · {transfer.quantity_in_transit} in transit ·{" "}
                          {transfer.quantity_received} received
                        </span>
                      </span>
                    </div>
                    <div className="transfer-mobile-card-footer">
                      <span>
                        {date.date}, {date.time}
                      </span>
                      <Link to={`/transfers/${transfer.id}`}>
                        View Details
                        <span className="material-symbols-outlined">arrow_forward</span>
                      </Link>
                    </div>
                  </article>
                );
              })}
            </div>
          </>
        )}

        <div className="transfer-callout-grid">
          <div className="transfer-callout">
            <span className="material-symbols-outlined">verified_user</span>
            <div>
              <div className="transfer-callout-title">Strict Chain of Custody</div>
              <p className="transfer-callout-copy">
                Actions are restricted to the source or destination branch and recorded in the audit trail.
              </p>
            </div>
          </div>
          <div className="transfer-callout">
            <span className="material-symbols-outlined">inventory</span>
            <div>
              <div className="transfer-callout-title">Reserved Stock Protection</div>
              <p className="transfer-callout-copy">
                Approved transfers reserve source stock without removing it from on-hand quantity.
              </p>
            </div>
          </div>
          <div className="transfer-callout">
            <span className="material-symbols-outlined">balance</span>
            <div>
              <div className="transfer-callout-title">Receipt Reconciliation</div>
              <p className="transfer-callout-copy">
                Partial receipts and unresolved discrepancies stay visible until the transfer is fully closed.
              </p>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
