import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import StockAdjustmentDrawer, {
  ADJUSTMENT_REASON_LABELS,
} from "../components/StockAdjustmentDrawer";

const PAGE_SIZE = 8;

function errorMessage(err, fallback) {
  return err.response?.data?.detail || fallback;
}

function attributeText(attributes) {
  const entries = Object.entries(attributes || {});
  return entries.length
    ? entries.map(([key, value]) => `${key}: ${value}`).join(" · ")
    : "Standard";
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleDateString("en-IN", { dateStyle: "medium" });
}

function signedQuantity(value) {
  const number = Number(value || 0);
  return number > 0 ? `+${number}` : String(number);
}

export default function StockPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const canViewAll = user?.role === "super_admin" || user?.is_superuser;
  const canPost =
    canViewAll || (user?.role === "manager" && Boolean(user?.branch));

  const [branches, setBranches] = useState([]);
  const [branch, setBranch] = useState(
    canViewAll ? "all" : user?.branch?.code || "",
  );
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [reorderFilter, setReorderFilter] = useState("all");
  const [rows, setRows] = useState([]);
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [adjustmentOpen, setAdjustmentOpen] = useState(false);
  const [adjustmentRow, setAdjustmentRow] = useState(null);
  const [lastAdjustment, setLastAdjustment] = useState(null);

  const handleFailure = useCallback(
    (err) => {
      if (err.response?.status === 401) {
        clearSession();
        navigate("/login", { replace: true });
        return;
      }
      setError(errorMessage(err, "Unable to load branch stock."));
    },
    [navigate],
  );

  const loadBranches = useCallback(async () => {
    if (!canViewAll) return;
    try {
      const { data } = await api.get("/branches/");
      setBranches(Array.isArray(data) ? data : []);
    } catch (err) {
      handleFailure(err);
    }
  }, [canViewAll, handleFailure]);

  const loadStock = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = {};
      if (canViewAll && branch && branch !== "all") params.branch = branch;
      const { data } = await api.get("/stock/", { params });
      setRows(Array.isArray(data) ? data : []);
      setPage(1);
    } catch (err) {
      setRows([]);
      handleFailure(err);
    } finally {
      setLoading(false);
    }
  }, [branch, canViewAll, handleFailure]);

  const handleAdjustmentSaved = useCallback(
    (data) => {
      setLastAdjustment(data);
      loadStock();
    },
    [loadStock],
  );

  function openAdjustment(row = null) {
    setAdjustmentRow(row);
    setAdjustmentOpen(true);
  }

  useEffect(() => {
    loadBranches();
  }, [loadBranches]);

  useEffect(() => {
    loadStock();
  }, [loadStock]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  const filteredRows = useMemo(() => {
    const needle = debouncedQuery.toLowerCase();
    return rows.filter((row) => {
      const matchesQuery =
        !needle ||
        [
          row.product?.name,
          row.product?.sku,
          row.product?.barcode,
          row.item_label,
          row.variant?.name,
          row.variant?.sku,
          row.variant?.barcode,
        ]
          .filter(Boolean)
          .some((value) => String(value).toLowerCase().includes(needle));
      if (!matchesQuery) return false;
      if (reorderFilter === "low") {
        return row.reorder_level > 0 && row.quantity_on_hand <= row.reorder_level;
      }
      if (reorderFilter === "out") return row.quantity_on_hand === 0;
      return true;
    });
  }, [debouncedQuery, reorderFilter, rows]);

  const totalUnits = rows.reduce(
    (sum, row) => sum + Number(row.quantity_on_hand || 0),
    0,
  );
  const lowStockCount = rows.filter(
    (row) => row.reorder_level > 0 && row.quantity_on_hand <= row.reorder_level,
  ).length;
  const branchCount = new Set(rows.map((row) => row.branch?.code)).size;

  const totalPages = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const startIndex = (currentPage - 1) * PAGE_SIZE;
  const visibleRows = filteredRows.slice(startIndex, startIndex + PAGE_SIZE);

  function resetFilters() {
    setQuery("");
    setDebouncedQuery("");
    setReorderFilter("all");
  }

  return (
    <AppShell>
      <div className="stock-page">
        <nav className="stock-breadcrumb" aria-label="Breadcrumb">
          <span>Inventory</span>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Branch Stock</span>
        </nav>

        <header className="stock-header">
          <div>
            <p className="stock-eyebrow">Store operations · Inventory</p>
            <h1 className="stock-title">Branch Stock</h1>
            <p className="stock-subtitle">
              Review on-hand quantities, variant specifications and reorder levels
              for the current branch scope. Authorized users can post signed
              stock adjustments here.
            </p>
          </div>
          <div className="stock-actions">
            {canPost && (
              <button
                type="button"
                className="stock-primary stock-adjust-launch"
                onClick={() => openAdjustment()}
              >
                Record Adjustment
              </button>
            )}
            {canPost && (
              <Link className="stock-secondary" to="/stock/add">
                + Add Stock
              </Link>
            )}
            {canPost && (
              <Link className="stock-secondary" to="/stock/import">
                Bulk Import
              </Link>
            )}
            <Link className="stock-secondary" to="/stock/history">
              Stock History
            </Link>
          </div>
        </header>

        <section className="stock-kpis" aria-label="Stock summary">
          <article className="stock-kpi">
            <p className="stock-kpi-label">Stock lines</p>
            <strong className="stock-kpi-value">{rows.length}</strong>
            <p className="stock-kpi-note">
              {filteredRows.length} matching current filters
            </p>
          </article>
          <article className="stock-kpi">
            <p className="stock-kpi-label">Units on hand</p>
            <strong className="stock-kpi-value">{totalUnits}</strong>
            <p className="stock-kpi-note">Across this stock scope</p>
          </article>
          <article className="stock-kpi stock-kpi-alert">
            <p className="stock-kpi-label">At or below reorder</p>
            <strong className="stock-kpi-value">{lowStockCount}</strong>
            <p className="stock-kpi-note">Review replenishment</p>
          </article>
          <article className="stock-kpi">
            <p className="stock-kpi-label">Branches</p>
            <strong className="stock-kpi-value">{canViewAll ? branchCount : 1}</strong>
            <p className="stock-kpi-note">
              {canViewAll ? "Visible to head office" : "Assigned branch only"}
            </p>
          </article>
        </section>

        <section className="stock-toolbar" aria-label="Stock filters">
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

          <label className="stock-field stock-search-field">
            <span>Search by product name, SKU or barcode</span>
            <input
              type="search"
              value={query}
              placeholder="Search stock items…"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>

          <label className="stock-field stock-select-field">
            <span>Stock status</span>
            <select
              value={reorderFilter}
              onChange={(event) => setReorderFilter(event.target.value)}
            >
              <option value="all">All items</option>
              <option value="low">At or below reorder</option>
              <option value="out">Out of stock</option>
            </select>
          </label>

          <button type="button" className="stock-secondary" onClick={loadStock}>
            Refresh
          </button>
        </section>

        {error && (
          <div className="stock-alert" role="alert">
            <span>{error}</span>
            <button type="button" className="stock-link-button" onClick={loadStock}>
              Retry
            </button>
          </div>
        )}

        {lastAdjustment && (
          <section className="stock-adjustment-summary" aria-live="polite">
            <span className="material-symbols-outlined" aria-hidden="true">
              check_circle
            </span>
            <div>
              <strong>
                Adjustment {signedQuantity(lastAdjustment.quantity_change)} ·{" "}
                {ADJUSTMENT_REASON_LABELS[lastAdjustment.adjustment_reason] ||
                  lastAdjustment.adjustment_reason}
              </strong>
              <small>
                Balance {lastAdjustment.balance_before} →{" "}
                {lastAdjustment.balance_after}
                {lastAdjustment.replayed ? " · Replayed retry" : ""}
              </small>
            </div>
            <Link className="stock-link-button" to="/stock/history">
              View in history
            </Link>
          </section>
        )}

        <section className="stock-table-card">
          <div className="stock-table-scroll">
            <table className="stock-table">
              <thead>
                <tr>
                  <th>Product details</th>
                  <th>Variant spec</th>
                  <th>SKU code</th>
                  <th>Barcode / HSN</th>
                  <th className="stock-numeric">On hand</th>
                  <th className="stock-numeric">Reorder</th>
                  <th className="stock-numeric">Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={7} className="stock-empty">Loading stock…</td>
                  </tr>
                ) : visibleRows.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="stock-empty">
                      No stock lines match the current branch and filters.
                    </td>
                  </tr>
                ) : (
                  visibleRows.map((row) => {
                    const quantity = Number(row.quantity_on_hand || 0);
                    const reorder = Number(row.reorder_level || 0);
                    const status = quantity === 0
                      ? "stock-pill-out"
                      : reorder > 0 && quantity <= reorder
                        ? "stock-pill-low"
                        : "stock-pill-ok";
                    return (
                      <tr key={`${row.branch?.code}:${row.id}`}>
                        <td>
                          <div className="stock-product-cell">
                            <span className="stock-product-mark" aria-hidden="true">
                              {(row.product?.name || "?").slice(0, 1).toUpperCase()}
                            </span>
                            <span>
                              <strong>{row.product?.name}</strong>
                              <small>
                                {row.product?.brand || "Unbranded"}
                                {canViewAll && row.branch?.code
                                  ? ` · ${row.branch.code}`
                                  : ""}
                                {` · Updated ${formatDate(row.updated_at)}`}
                              </small>
                            </span>
                          </div>
                        </td>
                        <td>
                          {row.variant ? (
                            <>
                              {row.variant.name}
                              <br />
                              <small className="stock-variant-spec">
                                {attributeText(row.variant.attributes)}
                              </small>
                            </>
                          ) : (
                            <span className="stock-variant-spec">
                              Standard / no variant
                            </span>
                          )}
                        </td>
                        <td className="stock-mono">{row.item_label}</td>
                        <td className="stock-mono">
                          {row.variant?.barcode || row.product?.barcode || "—"}
                        </td>
                        <td className="stock-numeric">
                          <span className={`stock-pill ${status}`}>{quantity}</span>
                        </td>
                        <td className="stock-numeric">{reorder}</td>
                        <td className="stock-numeric">
                          {canPost ? (
                            <button
                              type="button"
                              className="stock-adjust-action"
                              onClick={() => openAdjustment(row)}
                            >
                              Adjust
                            </button>
                          ) : (
                            <span className="stock-variant-spec">Read only</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
          <div className="stock-table-footer">
            <span>
              {filteredRows.length === 0
                ? "No lines to display"
                : `Showing ${startIndex + 1}–${Math.min(
                    startIndex + PAGE_SIZE,
                    filteredRows.length,
                  )} of ${filteredRows.length}`}
            </span>
            <div className="stock-pagination">
              <button
                type="button"
                className="stock-secondary"
                disabled={currentPage <= 1}
                onClick={() => setPage((value) => Math.max(1, value - 1))}
              >
                Previous
              </button>
              <span>
                Page {currentPage} of {totalPages}
              </span>
              <button
                type="button"
                className="stock-secondary"
                disabled={currentPage >= totalPages}
                onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
              >
                Next
              </button>
            </div>
          </div>
        </section>

        <button
          type="button"
          className="stock-link-button stock-reset-filters"
          onClick={resetFilters}
        >
          Clear filters
        </button>

        <p className="stock-footnote">
          {canPost
            ? "Managers post entries and adjustments for their assigned branch; Super Admin selects the destination branch."
            : "Your role has read-only stock access. Entry posting and adjustments are unavailable."}
        </p>

        <StockAdjustmentDrawer
          open={adjustmentOpen}
          onClose={() => setAdjustmentOpen(false)}
          rows={rows}
          branches={branches}
          canViewAll={canViewAll}
          defaultBranch={branch}
          initialRow={adjustmentRow}
          onSaved={handleAdjustmentSaved}
        />
      </div>
    </AppShell>
  );
}
