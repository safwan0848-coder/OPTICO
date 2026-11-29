import { useCallback, useEffect, useMemo, useState } from "react";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import "../reportsDashboard.css";

const currency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const shortDate = new Intl.DateTimeFormat("en-IN", {
  day: "2-digit",
  month: "short",
  year: "numeric",
});

function money(value) {
  return currency.format(Number(value || 0));
}

function formatIsoDate(value) {
  if (!value) return "—";
  const [year, month, day] = value.split("-").map(Number);
  if (!year || !month || !day) return value;
  return shortDate.format(new Date(year, month - 1, day));
}

function formatPeriod(period) {
  if (!period) return "—";
  if (period.start_date === period.end_date) {
    return `${formatIsoDate(period.start_date)} · ${period.timezone}`;
  }
  return `${formatIsoDate(period.start_date)} – ${formatIsoDate(period.end_date)} · ${period.timezone}`;
}

function messageFrom(error, fallback) {
  const data = error.response?.data;
  if (typeof data?.detail === "string") return data.detail;
  if (data && typeof data === "object") {
    const first = Object.values(data)[0];
    if (Array.isArray(first) && first.length) return String(first[0]);
    if (typeof first === "string") return first;
  }
  return fallback;
}

function EmptyState({ title, detail }) {
  return (
    <div className="dash-empty">
      <span className="dash-empty-mark" aria-hidden="true">✓</span>
      <div>
        <strong>{title}</strong>
        <p>{detail}</p>
      </div>
    </div>
  );
}

export default function DashboardPage() {
  const user = getStoredUser();
  const canSelectBranch = Boolean(
    user?.is_superuser || user?.role === "super_admin",
  );
  const [preset, setPreset] = useState("today");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [branch, setBranch] = useState("");
  const [branches, setBranches] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!canSelectBranch) return;
    api
      .get("/branches/")
      .then(({ data }) => {
        setBranches((data || []).filter((item) => item.is_active));
      })
      .catch(() => setBranches([]));
  }, [canSelectBranch]);

  const load = useCallback(async () => {
    setError("");
    if (preset === "custom" && (!start || !end)) {
      setLoading(false);
      return;
    }
    setLoading(true);
    const params = { preset };
    if (preset === "custom") {
      params.start = start;
      params.end = end;
    }
    if (branch) params.branch = branch;
    try {
      const { data } = await api.get("/dashboard/", { params });
      setSummary(data);
      if (!start && !end && data?.period) {
        setStart(data.period.start_date);
        setEnd(data.period.end_date);
      }
    } catch (err) {
      if (err.response?.status === 401) {
        clearSession();
        setError("Your session expired. Sign in again to view the dashboard.");
      } else if (err.response?.status === 403) {
        setError("Your account is not authorized to view financial totals.");
      } else {
        setError(messageFrom(err, "Unable to load dashboard totals."));
      }
      setSummary(null);
    } finally {
      setLoading(false);
    }
  }, [preset, start, end, branch]);

  useEffect(() => {
    load();
  }, [load, reloadKey]);

  const scopeLabel = useMemo(() => {
    const selected = summary?.scope?.branch;
    if (summary?.scope?.scope === "single" && selected) {
      return `${selected.code} · ${selected.name}`;
    }
    return "All branches";
  }, [summary]);

  const totals = summary?.totals;
  const snapshot = totals?.outstanding_snapshot;
  const lowStock = summary?.low_stock;
  const pendingOrders = summary?.pending_orders;
  const methods = totals?.by_method || [];
  const operatingExpenses = totals?.operating_expenses;
  const expenseCategories = operatingExpenses?.by_category || [];
  const expenseTotal = Number(operatingExpenses?.amount || 0);
  const gross = Number(totals?.gross_collected_amount || 0);
  const customIncomplete = preset === "custom" && (!start || !end);

  return (
    <AppShell contentClassName="app-content-dashboard">
      <div className="dashboard-page">
        <nav className="dash-breadcrumb" aria-label="Breadcrumb">
          <span>Store operations</span>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Dashboard</span>
        </nav>

        <header className="dash-header">
          <div className="dash-header-copy">
            <p className="dash-eyebrow">Store operations · Overview</p>
            <h1>Store Dashboard</h1>
            <p>
              Read-only billing, collection and operational totals for the
              selected shop-local period and branch scope.
            </p>
          </div>
          <div className="dash-header-meta">
            <span className="dash-scope-chip">{scopeLabel}</span>
            <span className="dash-live-dot" aria-hidden="true" />
            <span>{summary?.period?.timezone || "Shop timezone"}</span>
          </div>
        </header>

        <section className="dash-filter-bar" aria-label="Dashboard filters">
          <div className="dash-filter-group">
            <span className="dash-filter-label">Period</span>
            <div className="dash-presets">
              <button
                type="button"
                className={preset === "today" ? "dash-preset is-active" : "dash-preset"}
                aria-pressed={preset === "today"}
                onClick={() => setPreset("today")}
              >
                Today
              </button>
              <button
                type="button"
                className={preset === "month" ? "dash-preset is-active" : "dash-preset"}
                aria-pressed={preset === "month"}
                onClick={() => setPreset("month")}
              >
                This month
              </button>
              <button
                type="button"
                className={preset === "custom" ? "dash-preset is-active" : "dash-preset"}
                aria-pressed={preset === "custom"}
                onClick={() => setPreset("custom")}
              >
                Custom
              </button>
            </div>
          </div>

          {preset === "custom" && (
            <div className="dash-filter-group dash-date-range">
              <label>
                From
                <input
                  type="date"
                  value={start}
                  onChange={(event) => setStart(event.target.value)}
                />
              </label>
              <span aria-hidden="true">→</span>
              <label>
                To
                <input
                  type="date"
                  value={end}
                  onChange={(event) => setEnd(event.target.value)}
                />
              </label>
            </div>
          )}

          {canSelectBranch && (
            <label className="dash-filter-group dash-branch-filter">
              Branch
              <select
                value={branch}
                onChange={(event) => setBranch(event.target.value)}
              >
                <option value="">All branches</option>
                {branches.map((item) => (
                  <option key={item.id} value={item.code}>
                    {item.code} · {item.name}
                  </option>
                ))}
              </select>
            </label>
          )}

          <div className="dash-filter-status" role="status">
            <span>{loading ? "Updating…" : formatPeriod(summary?.period)}</span>
            <button
              type="button"
              onClick={() => setReloadKey((value) => value + 1)}
              disabled={loading}
            >
              Refresh
            </button>
          </div>
        </section>

        {customIncomplete && (
          <p className="dash-hint" role="status">
            Choose both dates to load a custom range.
          </p>
        )}
        {error && (
          <div className="dash-alert" role="alert">
            <span>{error}</span>
            <button type="button" onClick={() => setReloadKey((value) => value + 1)}>
              Try again
            </button>
          </div>
        )}

        {summary && !error && (
          <>
            <section className="dash-kpi-grid" aria-label="Financial totals">
              <article className="dash-kpi-card">
                <div className="dash-kpi-top">
                  <span className="dash-label">Finalized invoices</span>
                  <span className="dash-icon" aria-hidden="true">▤</span>
                </div>
                <strong className="dash-numeric">{totals.invoice_count}</strong>
                <small>{formatPeriod(summary.period)}</small>
              </article>

              <article className="dash-kpi-card">
                <div className="dash-kpi-top">
                  <span className="dash-label">Billed amount</span>
                  <span className="dash-icon" aria-hidden="true">₹</span>
                </div>
                <strong className="dash-numeric">{money(totals.billed_amount)}</strong>
                <small>Invoice date · selected period</small>
              </article>

              <article className="dash-kpi-card dash-kpi-collected">
                <div className="dash-kpi-top">
                  <span className="dash-label">Net collected amount</span>
                  <span className="dash-icon" aria-hidden="true">↙</span>
                </div>
                <strong className="dash-numeric">{money(totals.net_collected_amount)}</strong>
                <small>
                  {totals.collection_count} tenders · payment date · refunds {money(totals.refunded_amount)}
                </small>
              </article>

              <article className="dash-kpi-card dash-kpi-outstanding">
                <div className="dash-kpi-top">
                  <span className="dash-label">Current outstanding</span>
                  <span className="dash-icon" aria-hidden="true">◷</span>
                </div>
                <strong className="dash-numeric">{money(snapshot.outstanding_amount)}</strong>
                <small>
                  Live snapshot · all dates · {snapshot.outstanding_invoice_count} unpaid invoices
                </small>
              </article>
            </section>

            <p className="dash-snapshot-note">{snapshot.note}</p>

            <section
              className="dash-panel dash-expense-panel"
              aria-label="Operating expenses"
            >
              <header className="dash-panel-header">
                <div>
                  <span className="dash-label">Operating expenses</span>
                  <h2>Manager-recorded branch expenditure</h2>
                </div>
                <span className="dash-pill">
                  {money(operatingExpenses?.amount)} · {operatingExpenses?.count || 0} vouchers
                </span>
              </header>
              {expenseCategories.length ? (
                <ul className="dash-method-list">
                  {expenseCategories.map((category) => {
                    const amount = Number(category.amount || 0);
                    const width = expenseTotal
                      ? Math.max(2, (amount / expenseTotal) * 100)
                      : 0;
                    return (
                      <li key={category.category}>
                        <div className="dash-method-copy">
                          <span>{category.category.replaceAll("_", " ")}</span>
                          <strong>{money(category.amount)}</strong>
                        </div>
                        <div className="dash-meter" aria-hidden="true">
                          <span style={{ width: `${width}%` }} />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <EmptyState
                  title="No operating expenses in this period"
                  detail="Manager-recorded expenses appear here by expense date, never as sales collections."
                />
              )}
              <footer className="dash-panel-footer">
                {operatingExpenses?.note ||
                  "Operating expenses are reported separately from billed sales and payment collections."}
              </footer>
            </section>

            <section className="dash-detail-grid" aria-label="Operational details">
              <article className="dash-panel">
                <header className="dash-panel-header">
                  <div>
                    <span className="dash-label">Collections</span>
                    <h2>By tender method</h2>
                  </div>
                  <span className="dash-pill">{money(totals.gross_collected_amount)}</span>
                </header>
                {methods.length ? (
                  <ul className="dash-method-list">
                    {methods.map((method) => {
                      const amount = Number(method.amount || 0);
                      const width = gross ? Math.max(2, (amount / gross) * 100) : 0;
                      return (
                        <li key={method.method}>
                          <div className="dash-method-copy">
                            <span>{method.label}</span>
                            <strong>{money(method.amount)}</strong>
                          </div>
                          <div className="dash-meter" aria-hidden="true">
                            <span style={{ width: `${width}%` }} />
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <EmptyState
                    title="No collections in this period"
                    detail="Payments collected in the selected dates will appear here."
                  />
                )}
                <footer className="dash-panel-footer">
                  Net collections deduct recorded refunds on the refund date, not the original payment date.
                </footer>
              </article>

              <article className="dash-panel">
                <header className="dash-panel-header">
                  <div>
                    <span className="dash-label">Inventory</span>
                    <h2>Low stock</h2>
                  </div>
                  <span className="dash-pill dash-pill-warning">{lowStock.count} items</span>
                </header>
                {lowStock.items.length ? (
                  <ul className="dash-item-list">
                    {lowStock.items.map((item) => (
                      <li key={item.id}>
                        <div className="dash-item-copy">
                          <strong>{item.product_name}</strong>
                          <span>
                            {item.variant_name ? `${item.variant_name} · ` : ""}
                            {item.product_sku}
                            {item.variant_sku ? ` / ${item.variant_sku}` : ""}
                          </span>
                          <small>{item.branch_code} · {item.branch_name}</small>
                        </div>
                        <div className="dash-item-value">
                          <strong>{item.quantity_available}</strong>
                          <span>available</span>
                          <small>reorder at {item.reorder_level}</small>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <EmptyState
                    title="No low-stock items"
                    detail="Items at or below their reorder level after reservations will appear here."
                  />
                )}
              </article>

              <article className="dash-panel">
                <header className="dash-panel-header">
                  <div>
                    <span className="dash-label">Fulfillment</span>
                    <h2>Pending deliveries</h2>
                  </div>
                  <span className="dash-pill">{pendingOrders.count} orders</span>
                </header>
                {pendingOrders.items.length ? (
                  <ul className="dash-item-list">
                    {pendingOrders.items.map((order) => (
                      <li key={order.id}>
                        <div className="dash-item-copy">
                          <strong>{order.invoice_number}</strong>
                          <span>{order.customer_name}</span>
                          <small>
                            {order.branch_code} · {order.status_label}
                            {order.expected_date ? ` · due ${formatIsoDate(order.expected_date)}` : ""}
                          </small>
                        </div>
                        <div className="dash-item-value">
                          <strong>{money(order.balance_due)}</strong>
                          <span>balance</span>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <EmptyState
                    title="No pending deliveries"
                    detail="Orders awaiting sourcing, lab work, fitting or handover will appear here."
                  />
                )}
              </article>
            </section>
          </>
        )}
      </div>
    </AppShell>
  );
}
