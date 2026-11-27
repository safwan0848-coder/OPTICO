import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  getCustomerCapabilities,
  handleUnauthorized,
} from "../customerHelpers";
import {
  FULFILLMENT_EXTERNAL,
  formatCurrency,
  formatOrderDate,
  parseApiError,
} from "../posHelpers";

const STATUS_LABELS = {
  awaiting_sourcing: "Awaiting sourcing",
  sent_to_lab: "Sent to lab",
  received: "Received",
  fitting: "Fitting",
  ready: "Ready for collection",
  delivered: "Delivered",
};

const QUEUE_FILTERS = [
  { key: "all", label: "All active" },
  { key: "awaiting_sourcing", label: "Sourcing" },
  { key: "sent_to_lab", label: "Sent to lab" },
  { key: "received", label: "Received" },
  { key: "fitting", label: "Fitting" },
  { key: "ready", label: "Ready" },
];

function statusBadgeClass(status) {
  if (status === "ready") return "bg-tertiary-fixed text-on-tertiary-fixed";
  if (status === "sent_to_lab") return "bg-secondary-fixed text-on-secondary-fixed";
  if (status === "received" || status === "fitting") {
    return "bg-secondary-container text-on-secondary-container";
  }
  if (status === "delivered") return "bg-surface-container text-on-surface-variant";
  return "bg-primary-fixed text-on-primary-fixed";
}

function externalLines(order) {
  return (order?.lines || []).filter(
    (line) => line.fulfillment === FULFILLMENT_EXTERNAL,
  );
}

function labLabel(order) {
  const line = externalLines(order)[0];
  return (
    line?.lab_or_supplier ||
    line?.sourcing?.lab_or_supplier ||
    "Unassigned"
  );
}

function expectedLabel(order) {
  const dated = externalLines(order).find((line) => line.expected_date);
  return dated?.expected_date || order.expected_date || null;
}

function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
}

function StatCard({ label, value, hint, icon, barClass, percent }) {
  return (
    <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col justify-between">
      <div className="flex items-center justify-between">
        <span className="font-label-sm text-label-sm uppercase font-semibold tracking-wider text-on-surface-variant">
          {label}
        </span>
        <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-on-surface">
          <span className="material-symbols-outlined text-[18px]">{icon}</span>
        </div>
      </div>
      <div className="flex items-baseline justify-between mt-space-sm">
        <div className="font-numeric-stat text-numeric-stat text-on-surface">{value}</div>
        <span className="font-label-sm text-label-sm px-2 py-0.5 rounded-full bg-surface-container-high text-on-surface-variant font-medium">
          {hint}
        </span>
      </div>
      <div className="w-full bg-surface-container-high h-1.5 rounded-full mt-3 overflow-hidden">
        <div className={`${barClass} h-full rounded-full`} style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

export default function OrdersPage({ mode = "pending" }) {
  const navigate = useNavigate();
  const user = useMemo(() => getStoredUser(), []);
  const { isSuperAdmin, canSelectBranch } = getCustomerCapabilities(user);

  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState(mode === "lab" ? "sent_to_lab" : "all");
  const [branches, setBranches] = useState([]);
  const [branchCode, setBranchCode] = useState(user?.branch?.code || "");
  const [products, setProducts] = useState({});

  const loadOrders = useCallback(async () => {
    try {
      setLoading(true);
      const params = {};
      if (isSuperAdmin && branchCode) params.branch = branchCode;
      const { data } = await api.get("/orders/", { params });
      setOrders(data || []);
      setError("");
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setError(parseApiError(err, "The order queue could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, [branchCode, isSuperAdmin, navigate]);

  useEffect(() => {
    loadOrders();
  }, [loadOrders]);

  useEffect(() => {
    if (!isSuperAdmin) return undefined;
    let active = true;
    api
      .get("/branches/")
      .then(({ data }) => {
        if (active) setBranches(data || []);
      })
      .catch((err) => {
        if (active && !handleUnauthorized(err, navigate)) setBranches([]);
      });
    return () => {
      active = false;
    };
  }, [isSuperAdmin, navigate]);

  useEffect(() => {
    let active = true;
    api
      .get("/products/")
      .then(({ data }) => {
        if (!active) return;
        const lookup = {};
        (data || []).forEach((product) => {
          lookup[`p-${product.id}`] = product;
          (product.variants || []).forEach((variant) => {
            lookup[`v-${variant.id}`] = { ...variant, productName: product.name };
          });
        });
        setProducts(lookup);
      })
      .catch(() => {
        if (active) setProducts({});
      });
    return () => {
      active = false;
    };
  }, []);

  function itemName(line) {
    const product = products[`p-${line.product}`];
    const variant = products[`v-${line.variant}`];
    if (variant?.name) return `${variant.productName || product?.name || "Item"} · ${variant.name}`;
    return product?.name || `Item #${line.product}`;
  }

  const counts = useMemo(() => {
    const result = {
      all: orders.length,
      awaiting_sourcing: 0,
      sent_to_lab: 0,
      received: 0,
      fitting: 0,
      ready: 0,
    };
    orders.forEach((order) => {
      if (result[order.status] !== undefined) result[order.status] += 1;
    });
    return result;
  }, [orders]);

  const visibleOrders = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return orders.filter((order) => {
      if (mode === "lab" && order.status !== "sent_to_lab") return false;
      if (filter !== "all" && order.status !== filter) return false;
      if (!needle) return true;
      const haystack = [
        `#${order.id}`,
        order.invoice_number,
        order.customer_name,
        order.branch_code,
        labLabel(order),
        ...externalLines(order).map((line) => itemName(line)),
        ...externalLines(order).map((line) => line.prescription_reference || ""),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(needle);
    });
  }, [orders, query, filter, mode, products]);

  const outstanding = useMemo(
    () =>
      orders.reduce(
        (sum, order) => sum + Math.max(Number(order.invoice_balance) || 0, 0),
        0,
      ),
    [orders],
  );

  const heading = mode === "lab" ? "Lab Orders" : "Pending Orders";
  const subheading =
    mode === "lab"
      ? "Track every order currently dispatched to an external lab or supplier."
      : "Manage active glazing, surfacing, and ready-to-deliver jobs.";

  function renderStatus(order) {
    return (
      <div className="flex flex-col items-start gap-1">
        <span
          className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full font-label-sm text-label-sm font-semibold ${statusBadgeClass(order.status)}`}
        >
          {STATUS_LABELS[order.status] || order.status.replaceAll("_", " ")}
        </span>
        {Number(order.invoice_balance) > 0 && (
          <span className="font-label-sm text-label-sm text-error font-medium">
            Bal. due {formatCurrency(order.invoice_balance)}
          </span>
        )}
      </div>
    );
  }

  return (
    <AppShell contentClassName="app-content-pos">
      <div className="pos-page flex min-h-[calc(100vh-64px)] w-full flex-col bg-surface text-on-surface">
        <div className="flex w-full flex-col gap-space-md p-space-md lg:p-space-lg">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-space-sm">
            <div>
              <h1 className="font-headline-lg text-headline-lg font-bold text-on-surface tracking-tight mb-1">
                {heading}
              </h1>
              <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                {subheading}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-space-xs">
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface-container-high text-on-surface-variant shadow-sm">
                <span className="material-symbols-outlined text-[13px] text-secondary">store</span>
                <span className="font-label-sm text-label-sm font-medium">
                  {user?.branch
                    ? `${user.branch.code} · ${user.branch.name}`
                    : "All branches"}
                </span>
              </span>
              <Link
                to="/pos"
                className="h-9 px-space-md rounded-lg bg-primary text-on-primary font-label-md text-label-md flex items-center gap-1.5"
              >
                <span className="material-symbols-outlined text-[18px]">point_of_sale</span>
                New sale
              </Link>
            </div>
          </div>

          {error && (
            <div role="alert" className="p-space-md rounded-xl bg-error-container text-on-error-container flex items-center justify-between gap-space-sm">
              <span className="font-body-sm text-body-sm">{error}</span>
              <button
                type="button"
                onClick={loadOrders}
                className="px-space-sm py-1 rounded bg-on-error text-error font-label-sm text-label-sm font-semibold"
              >
                Retry
              </button>
            </div>
          )}

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-space-sm">
            <StatCard
              label="Queue active"
              value={counts.all}
              hint="Non-delivered"
              icon="assignment"
              barClass="bg-secondary"
              percent={counts.all ? 100 : 0}
            />
            <StatCard
              label="In external lab"
              value={counts.sent_to_lab}
              hint="Dispatched"
              icon="precision_manufacturing"
              barClass="bg-primary"
              percent={counts.all ? Math.round((counts.sent_to_lab / counts.all) * 100) : 0}
            />
            <StatCard
              label="Workshop fitting"
              value={counts.received + counts.fitting}
              hint="In-house"
              icon="handyman"
              barClass="bg-secondary-container"
              percent={counts.all ? Math.round(((counts.received + counts.fitting) / counts.all) * 100) : 0}
            />
            <StatCard
              label="Ready for handover"
              value={counts.ready}
              hint={`${formatCurrency(outstanding)} due`}
              icon="how_to_reg"
              barClass="bg-on-tertiary-container"
              percent={counts.all ? Math.round((counts.ready / counts.all) * 100) : 0}
            />
          </div>

          <div className="bg-surface-container-lowest rounded-xl shadow-sm p-space-md flex flex-col gap-space-md">
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-space-md">
              <div className="relative flex-1 max-w-xl">
                <span className="material-symbols-outlined absolute left-3 top-2.5 text-outline text-[18px]">
                  search
                </span>
                <input
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Search order, invoice, customer, or lab…"
                  className="w-full h-[38px] pl-10 pr-space-md rounded-lg bg-surface-container-low text-on-surface font-body-sm text-body-sm focus:outline-none focus:ring-2 focus:ring-secondary/40 placeholder:text-outline"
                />
              </div>
              <div className="flex flex-wrap items-center gap-space-sm">
                {canSelectBranch && (
                  <select
                    aria-label="Filter orders by branch"
                    value={branchCode}
                    onChange={(event) => setBranchCode(event.target.value)}
                    className="h-[38px] px-3 rounded-lg bg-surface-container-low text-on-surface font-label-md text-label-md"
                  >
                    <option value="">All branches</option>
                    {branches.map((branch) => (
                      <option key={branch.id} value={branch.code}>
                        {branch.code} · {branch.name}
                      </option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  onClick={loadOrders}
                  disabled={loading}
                  className="h-[38px] px-3 rounded-lg bg-surface-container-low text-on-surface font-label-md text-label-md flex items-center gap-space-xs hover:bg-surface-container"
                >
                  <span className="material-symbols-outlined text-[16px]">sync</span>
                  {loading ? "Refreshing…" : "Refresh queue"}
                </button>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-space-xs border-t border-surface-container">
              <span className="font-label-sm text-label-sm uppercase tracking-wider text-outline font-semibold mr-1">
                Filter queue:
              </span>
              {QUEUE_FILTERS.map((entry) => {
                const active = filter === entry.key;
                const count =
                  entry.key === "all" ? counts.all : counts[entry.key] || 0;
                return (
                  <button
                    key={entry.key}
                    type="button"
                    onClick={() => setFilter(entry.key)}
                    className={`px-3 py-1 rounded-full font-label-md text-label-md flex items-center gap-1.5 ${
                      active
                        ? "bg-primary text-on-primary font-semibold shadow-sm"
                        : "bg-surface-container-low text-on-surface-variant hover:bg-surface-container"
                    }`}
                  >
                    <span>{entry.label}</span>
                    <span className="px-1.5 py-0.2 rounded-full bg-surface-container-highest text-[10px] font-semibold">
                      {count}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
            <div className="hidden lg:block overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-surface-container text-on-surface-variant font-label-sm text-label-sm uppercase tracking-wider h-10 select-none">
                    <th className="py-2.5 px-3 font-semibold">Order / invoice</th>
                    <th className="py-2.5 px-3 font-semibold">Customer</th>
                    <th className="py-2.5 px-3 font-semibold">Sourced item</th>
                    <th className="py-2.5 px-3 font-semibold">Lab / workshop</th>
                    <th className="py-2.5 px-3 font-semibold">Requested</th>
                    <th className="py-2.5 px-3 font-semibold">Expected &amp; SLA</th>
                    <th className="py-2.5 px-3 font-semibold">Status</th>
                    <th className="py-2.5 px-3 font-semibold" />
                  </tr>
                </thead>
                <tbody>
                  {visibleOrders.map((order) => {
                    const sourced = externalLines(order);
                    return (
                      <tr key={order.id} className="border-t border-surface-container hover:bg-surface-container-low/60">
                        <td className="py-3 px-3">
                          <Link
                            to={`/orders/${order.id}`}
                            className="font-label-md text-label-md font-semibold text-secondary hover:underline"
                          >
                            #{order.id}
                          </Link>
                          <div className="font-mono text-[11px] text-on-surface-variant">
                            {order.invoice_number}
                          </div>
                          <div className="font-label-sm text-label-sm text-on-surface-variant">
                            {order.branch_code}
                          </div>
                        </td>
                        <td className="py-3 px-3">
                          <span className="font-label-md text-label-md font-medium text-on-surface">
                            {order.customer_name}
                          </span>
                          <div className="font-label-sm text-label-sm text-on-surface-variant">
                            Requested {formatOrderDate(order.requested_at, true)}
                          </div>
                        </td>
                        <td className="py-3 px-3">
                          {sourced.length > 0 ? (
                            <div className="flex flex-col gap-0.5">
                              {sourced.slice(0, 2).map((line) => (
                                <span key={line.id} className="font-label-sm text-label-sm text-on-surface">
                                  {itemName(line)} · {line.quantity}
                                </span>
                              ))}
                              {sourced.length > 2 && (
                                <span className="font-label-sm text-label-sm text-on-surface-variant">
                                  +{sourced.length - 2} more
                                </span>
                              )}
                            </div>
                          ) : (
                            <span className="font-body-sm text-body-sm text-on-surface-variant">
                              Store stock lines only
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-3 font-label-sm text-label-sm text-on-surface-variant">
                          {labLabel(order)}
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap text-on-surface-variant font-medium">
                          {formatOrderDate(order.requested_at)}
                        </td>
                        <td className="py-3 px-3">
                          <div className="flex flex-col gap-0.5">
                            <span className="font-label-md text-label-md font-medium text-on-surface">
                              {formatOrderDate(expectedLabel(order))}
                            </span>
                            <span className="font-label-sm text-label-sm text-on-surface-variant">
                              Elapsed {order.elapsed_days} day{order.elapsed_days === 1 ? "" : "s"}
                            </span>
                          </div>
                        </td>
                        <td className="py-3 px-3">{renderStatus(order)}</td>
                        <td className="py-3 px-3 text-right">
                          <Link
                            to={`/orders/${order.id}`}
                            className="px-2.5 py-1 rounded-lg bg-surface-container text-on-surface font-label-sm text-label-sm font-semibold"
                          >
                            Open
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="lg:hidden flex flex-col gap-space-sm p-space-sm">
              {visibleOrders.map((order) => (
                <article
                  key={order.id}
                  className="order-card w-full rounded-xl bg-surface-container-lowest p-space-md shadow-sm flex flex-col gap-space-sm"
                >
                  <div className="flex items-start justify-between gap-space-sm">
                    <div className="flex flex-col min-w-0">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <Link
                          to={`/orders/${order.id}`}
                          className="font-headline-md text-headline-md font-bold text-on-surface tracking-tight"
                        >
                          #{order.id}
                        </Link>
                        <span className="font-label-sm text-label-sm text-on-surface-variant px-1.5 py-0.5 rounded bg-surface-container font-mono">
                          {order.invoice_number}
                        </span>
                      </div>
                      <span className="font-body-sm text-body-sm text-outline mt-0.5">
                        {labLabel(order)} · {order.branch_code}
                      </span>
                    </div>
                    {renderStatus(order)}
                  </div>
                  <div className="flex items-center justify-between p-2 rounded-lg bg-surface-container-low">
                    <div className="flex items-center gap-2 min-w-0">
                      <div className="w-7 h-7 rounded-full bg-surface-container flex items-center justify-center text-secondary font-label-md text-label-md font-bold flex-shrink-0">
                        {initials(order.customer_name)}
                      </div>
                      <div className="min-w-0">
                        <p className="font-label-md text-label-md font-bold text-on-surface truncate">
                          {order.customer_name}
                        </p>
                        <p className="font-body-sm text-body-sm text-on-surface-variant">
                          Requested {formatOrderDate(order.requested_at)}
                        </p>
                      </div>
                    </div>
                    <Link
                      to={`/orders/${order.id}`}
                      className="w-8 h-8 rounded-md bg-surface-container-lowest flex items-center justify-center text-secondary shadow-sm"
                      aria-label={`Open order ${order.id}`}
                    >
                      <span className="material-symbols-outlined text-[18px]">arrow_forward</span>
                    </Link>
                  </div>
                  <div className="flex items-center justify-between font-label-sm text-label-sm text-on-surface-variant">
                    <span>Expected {formatOrderDate(expectedLabel(order))}</span>
                    <span>Elapsed {order.elapsed_days}d</span>
                  </div>
                </article>
              ))}
            </div>

            {visibleOrders.length === 0 && !loading && (
              <div className="p-space-lg flex flex-col items-center gap-space-xs text-center">
                <span className="material-symbols-outlined text-[32px] text-outline">
                  inventory_2
                </span>
                <span className="font-label-md text-label-md font-semibold text-on-surface">
                  No orders match this view
                </span>
                <span className="font-body-sm text-body-sm text-on-surface-variant">
                  {mode === "lab"
                    ? "No active orders are currently sent to a lab or supplier."
                    : "Finalize a sale with an externally sourced line to create a fulfillment order."}
                </span>
              </div>
            )}
            {loading && (
              <div role="status" className="p-space-lg text-center font-body-sm text-body-sm text-on-surface-variant">
                Loading order queue…
              </div>
            )}
          </div>
        </div>
      </div>
    </AppShell>
  );
}
