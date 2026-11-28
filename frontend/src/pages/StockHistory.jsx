import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import { ADJUSTMENT_REASON_LABELS } from "../components/StockAdjustmentDrawer";

function errorMessage(err, fallback) {
  return err.response?.data?.detail || fallback;
}

function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}

function signedQuantity(value) {
  const number = Number(value || 0);
  return number > 0 ? `+${number}` : String(number);
}

export default function StockHistoryPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const canViewAll = user?.role === "super_admin" || user?.is_superuser;
  const canPost =
    canViewAll || (user?.role === "manager" && Boolean(user?.branch));

  const [branches, setBranches] = useState([]);
  const [branch, setBranch] = useState(
    canViewAll ? "all" : user?.branch?.code || "",
  );
  const [entryType, setEntryType] = useState("");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [rows, setRows] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const handleFailure = useCallback(
    (err) => {
      if (err.response?.status === 401) {
        clearSession();
        navigate("/login", { replace: true });
        return;
      }
      setError(errorMessage(err, "Unable to load stock history."));
    },
    [navigate],
  );

  useEffect(() => {
    if (!canViewAll) return;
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
  }, [canViewAll, handleFailure]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  const loadHistory = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = {};
      if (canViewAll && branch && branch !== "all") params.branch = branch;
      if (entryType) params.entry_type = entryType;
      if (debouncedQuery) params.q = debouncedQuery;
      const { data } = await api.get("/stock/movements/", { params });
      setRows(Array.isArray(data) ? data : []);
    } catch (err) {
      setRows([]);
      handleFailure(err);
    } finally {
      setLoading(false);
    }
  }, [branch, canViewAll, debouncedQuery, entryType, handleFailure]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const stats = useMemo(() => {
    const units = rows.reduce(
      (sum, row) => sum + Number(row.quantity_change ?? row.quantity_added ?? 0),
      0,
    );
    const items = new Set(rows.map((row) => row.item || row.product?.name));
    const branches = new Set(rows.map((row) => row.branch?.code));
    const latest = rows.reduce(
      (value, row) => (!value || row.posted_at > value ? row.posted_at : value),
      "",
    );
    return {
      units,
      items: items.size,
      branches: branches.size,
      latest,
    };
  }, [rows]);

  function resetFilters() {
    setQuery("");
    setDebouncedQuery("");
    setEntryType("");
    if (canViewAll) setBranch("all");
  }

  return (
    <AppShell>
      <div className="stock-page">
        <nav className="stock-breadcrumb" aria-label="Breadcrumb">
          <span>Inventory</span>
          <span aria-hidden="true">›</span>
          <Link to="/stock">Branch Stock</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Stock History</span>
        </nav>

        <header className="stock-header">
          <div>
            <p className="stock-eyebrow">Store operations · Inventory</p>
            <h1 className="stock-title">Stock History</h1>
            <p className="stock-subtitle">
              Audit trail of stock entries and signed adjustments, with reason,
              actor, reference and before/after balances for each movement.
            </p>
          </div>
          <div className="stock-actions">
            {canPost && (
              <Link className="stock-primary" to="/stock/add">
                + Add Stock
              </Link>
            )}
            <Link className="stock-secondary" to="/stock">
              Back to Branch Stock
            </Link>
          </div>
        </header>

        <section className="stock-kpis" aria-label="Movement summary">
          <article className="stock-kpi">
            <p className="stock-kpi-label">Movements</p>
            <strong className="stock-kpi-value">{rows.length}</strong>
            <p className="stock-kpi-note">Matching audit entries</p>
          </article>
          <article className="stock-kpi">
            <p className="stock-kpi-label">Net units</p>
            <strong className="stock-kpi-value">{stats.units}</strong>
            <p className="stock-kpi-note">Signed change across listed movements</p>
          </article>
          <article className="stock-kpi">
            <p className="stock-kpi-label">Items affected</p>
            <strong className="stock-kpi-value">{stats.items}</strong>
            <p className="stock-kpi-note">Unique product variants</p>
          </article>
          <article className="stock-kpi">
            <p className="stock-kpi-label">Branches</p>
            <strong className="stock-kpi-value">
              {canViewAll ? stats.branches : 1}
            </strong>
            <p className="stock-kpi-note">
              {stats.latest ? `Latest ${formatDateTime(stats.latest)}` : "No entries yet"}
            </p>
          </article>
        </section>

        <section className="stock-toolbar" aria-label="History filters">
          <label className="stock-field stock-select-field">
            <span>Branch / location</span>
            <select
              value={branch}
              disabled={!canViewAll}
              onChange={(event) => setBranch(event.target.value)}
            >
              {canViewAll ? (
                <>
                  <option value="all">All branches</option>
                  {branches.map((item) => (
                    <option key={item.id} value={item.code}>
                      {item.name} ({item.code})
                    </option>
                  ))}
                </>
              ) : (
                <option value={branch || "assigned"}>
                  {user?.branch?.name || "No branch assigned"}
                  {user?.branch?.code ? ` (${user.branch.code})` : ""}
                </option>
              )}
            </select>
          </label>

          <label className="stock-field stock-select-field">
            <span>Entry type</span>
            <select
              value={entryType}
              onChange={(event) => setEntryType(event.target.value)}
            >
              <option value="">All entry types</option>
              <option value="opening_stock">Opening Stock</option>
              <option value="stock_received">Stock Received</option>
              <option value="stock_adjustment">Stock Adjustment</option>
            </select>
          </label>

          <label className="stock-field stock-search-field">
            <span>Search item, reference or note</span>
            <input
              type="search"
              value={query}
              placeholder="Search history…"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>

          <button type="button" className="stock-secondary" onClick={loadHistory}>
            Refresh
          </button>
        </section>

        {error && (
          <div className="stock-alert" role="alert">
            <span>{error}</span>
            <button type="button" className="stock-link-button" onClick={loadHistory}>
              Retry
            </button>
          </div>
        )}

        <section className="stock-history-list" aria-live="polite">
          {loading ? (
            <div className="stock-table-card">
              <p className="stock-empty">Loading stock history…</p>
            </div>
          ) : rows.length === 0 ? (
            <div className="stock-table-card">
              <p className="stock-empty">
                No stock movements match this branch and filter.
              </p>
            </div>
          ) : (
            rows.map((row) => (
              <article className="stock-movement" key={row.id}>
                <div className="stock-movement-item">
                  <strong>{row.item}</strong>
                  <small>
                    {row.product?.name}
                    {row.variant ? ` · ${row.variant.name}` : ""}
                  </small>
                  <div className="stock-result-meta">
                    <span className="stock-pill stock-pill-ok">
                      {row.entry_type_label}
                    </span>
                    <span className="stock-mono">{row.branch?.code}</span>
                  </div>
                </div>
                <div className="stock-movement-metric">
                  <span>Change</span>
                  <strong
                    className={`stock-movement-change ${
                      Number(row.quantity_change ?? 0) < 0
                        ? "stock-movement-change-negative"
                        : Number(row.quantity_change ?? 0) > 0
                          ? "stock-movement-change-positive"
                          : ""
                    }`}
                  >
                    {signedQuantity(row.quantity_change ?? row.quantity_added)}
                  </strong>
                </div>
                <div className="stock-movement-metric">
                  <span>Reason</span>
                  <strong>
                    {row.adjustment_reason
                      ? ADJUSTMENT_REASON_LABELS[row.adjustment_reason] ||
                        row.adjustment_reason
                      : "—"}
                  </strong>
                </div>
                <div className="stock-movement-metric">
                  <span>Balance</span>
                  <strong className="stock-movement-balance">
                    {row.entry_type === "stock_adjustment"
                      ? `${row.balance_before} → ${row.balance_after}`
                      : row.balance_after}
                  </strong>
                </div>
                <div className="stock-movement-metric">
                  <span>Actor</span>
                  <strong>{row.actor_name || row.actor}</strong>
                  <small>{formatDateTime(row.posted_at)}</small>
                </div>
                <div className="stock-movement-metric stock-movement-reference">
                  <span>Reference / note</span>
                  <strong>{row.reference || "—"}</strong>
                  <small>{row.note || "No note"}</small>
                  <small className="stock-mono">Retry {row.idempotency_key}</small>
                </div>
              </article>
            ))
          )}
        </section>

        <div className="stock-table-footer">
          <span>
            {loading
              ? "Loading entries…"
              : `${rows.length} movement${rows.length === 1 ? "" : "s"} shown`}
          </span>
          <button type="button" className="stock-link-button" onClick={resetFilters}>
            Clear filters
          </button>
        </div>

        <p className="stock-footnote">
          History is read-only to Staff. Adjustments show the signed change, reason
          code and before/after balances. Managers see their assigned branch; Super
          Admin can select any active branch or all branches.
        </p>
      </div>
    </AppShell>
  );
}
