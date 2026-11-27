import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  getCustomerCapabilities,
  handleUnauthorized,
} from "../customerHelpers";
import { FULFILLMENT_EXTERNAL, formatCurrency, formatOrderDate, parseApiError } from "../posHelpers";
import { getPrescriptionCapabilities } from "../prescriptionHelpers";

const STATUS_LABELS = {
  awaiting_sourcing: "Awaiting sourcing",
  sent_to_lab: "Sent to lab",
  received: "Received",
  fitting: "Fitting",
  ready: "Ready for collection",
  delivered: "Delivered",
};

const STEPS = [
  { key: "awaiting_sourcing", label: "Awaiting sourcing", icon: "assignment", detail: "Order logged" },
  { key: "sent_to_lab", label: "Sent to lab", icon: "local_shipping", detail: "Dispatched" },
  { key: "received", label: "Received", icon: "inventory_2", detail: "Stock verified" },
  { key: "fitting", label: "Fitting", icon: "handyman", detail: "Workshop" },
  { key: "ready", label: "Ready at counter", icon: "storefront", detail: "Awaiting handover" },
  { key: "delivered", label: "Delivered", icon: "how_to_reg", detail: "Customer signoff" },
];

const FALLBACK_PAYMENT_METHODS = ["cash", "card", "upi", "gpay"];

function paymentMethodLabel(method) {
  return { cash: "Cash", card: "Card", upi: "UPI", gpay: "GPay" }[method] || method;
}

function newTender(method = "cash", amount = "") {
  return { method, amount: String(amount), reference: "" };
}

function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
}

function stepTime(order, key) {
  return {
    awaiting_sourcing: order.requested_at,
    sent_to_lab: order.sent_to_lab_at,
    received: order.received_at,
    fitting: order.fitting_at,
    ready: order.ready_at,
    delivered: order.delivered_at,
  }[key];
}

function statusBadgeClass(status) {
  if (status === "ready") return "bg-tertiary-fixed text-on-tertiary-fixed";
  if (status === "sent_to_lab") return "bg-secondary-fixed text-on-secondary-fixed";
  if (status === "received" || status === "fitting") {
    return "bg-secondary-container text-on-secondary-container";
  }
  if (status === "delivered") return "bg-surface-container text-on-surface-variant";
  return "bg-primary-fixed text-on-primary-fixed";
}

function fulfillmentLabel(line) {
  return line.fulfillment === FULFILLMENT_EXTERNAL ? "External sourcing" : "Store stock";
}

export default function OrderDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const user = useMemo(() => getStoredUser(), []);
  const { isSuperAdmin } = getCustomerCapabilities(user);
  const { canView: canViewPrescriptions } = getPrescriptionCapabilities(user);
  const canPostStock =
    isSuperAdmin || (user?.role === "manager" && Boolean(user?.branch));

  const [order, setOrder] = useState(null);
  const [invoiceDetail, setInvoiceDetail] = useState(null);
  const [invoiceReloadKey, setInvoiceReloadKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [actionRetryUuid, setActionRetryUuid] = useState("");
  const [branchCode, setBranchCode] = useState(user?.branch?.code || "");
  const [branches, setBranches] = useState([]);
  const [labOrSupplier, setLabOrSupplier] = useState("");
  const [expectedDate, setExpectedDate] = useState("");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [deliveryTenders, setDeliveryTenders] = useState([newTender()]);
  const [products, setProducts] = useState({});

  const loadOrder = useCallback(async () => {
    try {
      setLoading(true);
      const { data } = await api.get(`/orders/${id}/`);
      setOrder(data);
      setLabOrSupplier(
        data.lines.find((line) => line.lab_or_supplier)?.lab_or_supplier || "",
      );
      setExpectedDate(data.expected_date || "");
      if (isSuperAdmin && !branchCode && data.branch_code) {
        setBranchCode(data.branch_code);
      }
      setError("");
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setError(parseApiError(err, "The order could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, [branchCode, id, isSuperAdmin, navigate]);

  useEffect(() => {
    loadOrder();
  }, [loadOrder]);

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

  useEffect(() => {
    if (!order?.invoice) return undefined;
    let active = true;
    const params = isSuperAdmin && branchCode ? { branch: branchCode } : {};
    api
      .get(`/pos/invoices/${order.invoice}/`, { params })
      .then(({ data }) => {
        if (active) setInvoiceDetail(data);
      })
      .catch(() => {
        if (active) setInvoiceDetail(null);
      });
    return () => {
      active = false;
    };
  }, [order?.invoice, branchCode, isSuperAdmin, invoiceReloadKey]);

  function itemName(line) {
    const product = products[`p-${line.product}`];
    const variant = products[`v-${line.variant}`];
    if (variant?.name) return `${variant.productName || product?.name || "Item"} · ${variant.name}`;
    return product?.name || `Item #${line.product}`;
  }

  const currentStep = useMemo(
    () => (order ? STEPS.findIndex((step) => step.key === order.status) : -1),
    [order],
  );

  const paymentMethods =
    invoiceDetail?.rules_snapshot?.payment_methods || FALLBACK_PAYMENT_METHODS;
  const referenceMethods =
    invoiceDetail?.rules_snapshot?.payment_reference_required || [];
  const balance = Math.max(Number(order?.invoice_balance) || 0, 0);
  const tenderTotal = deliveryTenders.reduce(
    (sum, tender) => sum + (Number(tender.amount) || 0),
    0,
  );
  const deliveryReady =
    balance === 0 || (tenderTotal === balance && deliveryTenders.length > 0);

  function actionPayload(extra = {}) {
    const key = actionRetryUuid || window.crypto.randomUUID();
    setActionRetryUuid(key);
    return {
      ...extra,
      retry_uuid: key,
      ...(isSuperAdmin ? { branch: branchCode } : {}),
    };
  }

  function resetActionState(message) {
    setActionRetryUuid("");
    setNotice(message);
    setActionError("");
    loadOrder();
  }

  async function runAction(action, label, payload) {
    try {
      setBusy(action);
      setActionError("");
      setNotice("");
      const { data } = await api.post(`/orders/${id}/${action}/`, payload);
      setOrder(data);
      if (data.invoice && typeof data.invoice === "object" && data.invoice.payments) {
        setInvoiceDetail(data.invoice);
      } else {
        setInvoiceDetail(null);
        setInvoiceReloadKey((key) => key + 1);
      }
      resetActionState(`${label} recorded.`);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setActionError(parseApiError(err, `${label} could not be completed.`));
    } finally {
      setBusy("");
    }
  }

  function dispatchToLab() {
    if (!labOrSupplier.trim()) {
      setActionError("Assign a lab or supplier before dispatch.");
      return;
    }
    runAction(
      "status",
      "Dispatch",
      actionPayload({
        status: "sent_to_lab",
        lab_or_supplier: labOrSupplier.trim(),
        expected_date: expectedDate || null,
        reference: reference.trim(),
        note: note.trim(),
      }),
    );
  }

  function moveToStatus(status, label) {
    runAction(
      "status",
      label,
      actionPayload({
        status,
        reference: reference.trim(),
        note: note.trim(),
      }),
    );
  }

  function receiveStock() {
    if (!canPostStock) {
      setActionError(
        "Only Shop Managers and Super Admin accounts can post sourced stock.",
      );
      return;
    }
    runAction(
      "receive",
      "Receipt",
      actionPayload({
        reference: reference.trim(),
        note: note.trim(),
      }),
    );
  }

  function markDelivered() {
    if (!deliveryReady) {
      setActionError("Collect the full outstanding balance before delivery.");
      return;
    }
    const payments =
      balance > 0
        ? deliveryTenders
            .filter((tender) => Number(tender.amount) > 0)
            .map((tender) => ({
              method: tender.method,
              amount: Number(tender.amount).toFixed(2),
              reference: tender.reference.trim(),
            }))
        : [];
    runAction(
      "deliver",
      "Delivery",
      actionPayload(payments.length ? { payments } : {}),
    );
  }

  function updateTender(index, field, value) {
    setDeliveryTenders((current) =>
      current.map((tender, itemIndex) =>
        itemIndex === index ? { ...tender, [field]: value } : tender,
      ),
    );
    setActionRetryUuid("");
  }

  if (loading && !order) {
    return (
      <AppShell contentClassName="app-content-pos">
        <div className="pos-page min-h-[calc(100vh-64px)] p-space-lg" role="status">
          Loading order…
        </div>
      </AppShell>
    );
  }

  if (error && !order) {
    return (
      <AppShell contentClassName="app-content-pos">
        <div className="pos-page min-h-[calc(100vh-64px)] p-space-lg flex flex-col gap-space-sm">
          <div role="alert" className="p-space-md rounded-xl bg-error-container text-on-error-container">
            {error}
          </div>
          <Link to="/orders" className="h-10 px-space-md rounded-lg bg-primary text-on-primary font-label-md text-label-md inline-flex items-center justify-center">
            Back to orders
          </Link>
        </div>
      </AppShell>
    );
  }

  const paidPercent =
    Number(order.invoice_total) > 0
      ? Math.min(
          (Number(order.invoice_paid) / Number(order.invoice_total)) * 100,
          100,
        )
      : 100;

  return (
    <AppShell contentClassName="app-content-pos">
      <div className="pos-page flex min-h-[calc(100vh-64px)] w-full flex-col bg-surface text-on-surface">
        <div className="flex w-full flex-col gap-space-md p-space-md lg:p-space-lg">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-space-sm">
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-space-sm flex-wrap">
                <Link
                  to="/orders"
                  className="material-symbols-outlined text-[20px] text-on-surface-variant hover:text-on-surface"
                  aria-label="Back to orders"
                >
                  arrow_back
                </Link>
                <h1 className="font-headline-lg text-headline-lg font-bold text-on-surface tracking-tight mb-0">
                  Order #{order.id}
                </h1>
                <span className={`px-2.5 py-0.5 rounded-full font-label-sm text-label-sm font-semibold ${statusBadgeClass(order.status)}`}>
                  {STATUS_LABELS[order.status] || order.status.replaceAll("_", " ")}
                </span>
              </div>
              <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                Invoice {order.invoice_number} · {order.branch_code} · requested{" "}
                {formatOrderDate(order.requested_at, true)}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-space-xs">
              {isSuperAdmin && (
                <select
                  aria-label="Order branch"
                  value={branchCode}
                  onChange={(event) => {
                    setBranchCode(event.target.value);
                    setActionRetryUuid("");
                  }}
                  className="h-9 px-space-sm rounded-lg bg-surface-container-low text-on-surface font-label-md text-label-md"
                >
                  <option value="">Select branch</option>
                  {branches.map((branch) => (
                    <option key={branch.id} value={branch.code}>
                      {branch.code} · {branch.name}
                    </option>
                  ))}
                </select>
              )}
              <Link
                to="/pos"
                className="h-9 px-space-sm rounded-lg bg-surface-container-low text-on-surface font-label-md text-label-md flex items-center gap-1.5"
              >
                <span className="material-symbols-outlined text-[18px]">point_of_sale</span>
                New sale
              </Link>
            </div>
          </div>

          {(notice || actionError) && (
            <div className="flex flex-col gap-space-xs">
              {notice && (
                <div className="p-space-sm rounded-lg bg-secondary-fixed text-on-secondary-fixed font-body-sm text-body-sm">
                  {notice}
                </div>
              )}
              {actionError && (
                <div role="alert" className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                  {actionError}
                </div>
              )}
            </div>
          )}

          <div className="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm mb-space-lg">
            <div className="flex items-center justify-between mb-space-md">
              <div className="flex items-center gap-space-xs">
                <span className="material-symbols-outlined text-secondary text-[20px]">timeline</span>
                <span className="font-label-md text-label-md font-semibold uppercase tracking-wider text-on-surface">
                  Optical fulfillment progression
                </span>
              </div>
              <span className="font-body-sm text-body-sm text-on-surface-variant">
                Step {Math.max(currentStep + 1, 1)} of {STEPS.length}
              </span>
            </div>
            <div className="relative w-full overflow-x-auto py-space-sm">
              <div className="min-w-[760px] grid grid-cols-6 relative">
                <div className="absolute top-4 left-[8%] right-[8%] h-0.5 bg-surface-container-high -z-0" />
                <div
                  className="absolute top-4 left-[8%] h-0.5 bg-secondary-container -z-0"
                  style={{ width: `${Math.min(Math.max(currentStep, 0), 5) * 17}%` }}
                />
                {STEPS.map((step, index) => {
                  const complete = currentStep > index || order.status === "delivered";
                  const active = currentStep === index;
                  const time = stepTime(order, step.key);
                  return (
                    <div key={step.key} className="flex flex-col items-center text-center relative z-10 px-1">
                      <div
                        className={`w-8 h-8 rounded-full flex items-center justify-center font-label-sm text-label-sm ${
                          active
                            ? "bg-secondary text-on-secondary shadow-md ring-4 ring-secondary/20"
                            : complete
                              ? "bg-secondary-container text-on-secondary-container shadow-sm"
                              : "bg-surface-container text-outline"
                        }`}
                      >
                        <span className="material-symbols-outlined text-[18px]">
                          {complete ? "check" : step.icon}
                        </span>
                      </div>
                      <span
                        className={`mt-2 font-label-md text-label-md ${active ? "font-bold text-secondary" : complete ? "font-semibold text-on-surface" : "font-medium text-outline"}`}
                      >
                        {step.label}
                      </span>
                      <span className="font-body-sm text-body-sm text-outline mt-0.5">
                        {time ? formatOrderDate(time, true) : "Pending"}
                      </span>
                      <span className="font-label-sm text-label-sm text-on-surface-variant">
                        {step.key === "sent_to_lab"
                          ? order.lines.find((line) => line.lab_or_supplier)?.lab_or_supplier || step.detail
                          : step.detail}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-12 gap-space-lg">
            <div className="xl:col-span-8 flex flex-col gap-space-lg">
              <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
                <div className="p-space-lg bg-surface-container-low flex items-center justify-between gap-space-md">
                  <div className="flex items-center gap-space-md">
                    <div className="w-12 h-12 rounded-full bg-primary-container text-on-primary flex items-center justify-center font-headline-md text-headline-md font-bold">
                      {initials(order.customer_name)}
                    </div>
                    <div>
                      <span className="font-headline-md text-headline-md text-on-surface">
                        {order.customer_name}
                      </span>
                      <div className="font-body-sm text-body-sm text-on-surface-variant">
                        Customer #{order.customer} · branch {order.branch_code}
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-col items-end gap-0.5 font-label-sm text-label-sm text-on-surface-variant">
                    <span>Elapsed {order.elapsed_days} day{order.elapsed_days === 1 ? "" : "s"}</span>
                    <span>Last update {formatOrderDate(order.updated_at, true)}</span>
                  </div>
                </div>

                <div className="p-space-lg">
                  <div className="flex items-center justify-between mb-space-md">
                    <div className="flex items-center gap-space-sm">
                      <span className="material-symbols-outlined text-secondary text-[20px]">medical_services</span>
                      <span className="font-label-md text-label-md font-semibold text-on-surface uppercase tracking-wider">
                        Prescription record
                      </span>
                    </div>
                    <span className="font-body-sm text-body-sm text-on-surface-variant">
                      {canViewPrescriptions
                        ? "Authorized optical values visible"
                        : "Optical values restricted"}
                    </span>
                  </div>

                  {order.lines.filter((line) => line.prescription_reference).length === 0 ? (
                    <div className="p-space-md rounded-lg bg-surface-container-low font-body-sm text-body-sm text-on-surface-variant">
                      No prescription is linked to this order.
                    </div>
                  ) : (
                    <div className="flex flex-col gap-space-md">
                      {order.lines
                        .filter((line) => line.prescription_reference)
                        .map((line) => {
                          const snapshot =
                            canViewPrescriptions && line.prescription_snapshot
                              ? line.prescription_snapshot
                              : null;
                          return (
                            <div key={line.id} className="overflow-x-auto rounded-lg shadow-sm">
                              <div className="flex items-center justify-between px-space-md py-space-sm bg-surface-container">
                                <span className="font-mono text-[11px] text-on-surface">
                                  {line.prescription_reference}
                                </span>
                                <span className="font-label-sm text-label-sm text-on-surface-variant">
                                  {itemName(line)}
                                </span>
                              </div>
                              {snapshot ? (
                                <table className="w-full text-left font-table-cell text-table-cell">
                                  <thead className="bg-surface-container text-on-surface font-label-sm text-label-sm uppercase tracking-wider">
                                    <tr>
                                      <th className="py-2.5 px-space-md">Eye</th>
                                      <th className="py-2.5 px-space-md">SPH</th>
                                      <th className="py-2.5 px-space-md">CYL</th>
                                      <th className="py-2.5 px-space-md">Axis</th>
                                      <th className="py-2.5 px-space-md">ADD</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    <tr className="border-t border-surface-container">
                                      <td className="py-2.5 px-space-md font-medium">OD · Right</td>
                                      <td className="py-2.5 px-space-md">{snapshot.od_sph ?? "—"}</td>
                                      <td className="py-2.5 px-space-md">{snapshot.od_cyl ?? "—"}</td>
                                      <td className="py-2.5 px-space-md">{snapshot.od_axis ?? "—"}</td>
                                      <td className="py-2.5 px-space-md">{snapshot.od_add ?? "—"}</td>
                                    </tr>
                                    <tr className="border-t border-surface-container">
                                      <td className="py-2.5 px-space-md font-medium">OS · Left</td>
                                      <td className="py-2.5 px-space-md">{snapshot.os_sph ?? "—"}</td>
                                      <td className="py-2.5 px-space-md">{snapshot.os_cyl ?? "—"}</td>
                                      <td className="py-2.5 px-space-md">{snapshot.os_axis ?? "—"}</td>
                                      <td className="py-2.5 px-space-md">{snapshot.os_add ?? "—"}</td>
                                    </tr>
                                    <tr className="border-t border-surface-container">
                                      <td className="py-2.5 px-space-md font-medium">PD</td>
                                      <td className="py-2.5 px-space-md font-mono" colSpan={4}>
                                        {snapshot.pd ?? "—"}
                                      </td>
                                    </tr>
                                  </tbody>
                                </table>
                              ) : (
                                <div className="p-space-md bg-surface-container-lowest font-body-sm text-body-sm text-on-surface-variant">
                                  Reference {line.prescription_reference} linked. Optical values are hidden unless prescription view permission is granted.
                                </div>
                              )}
                            </div>
                          );
                        })}
                    </div>
                  )}
                </div>

                <div className="p-space-lg border-t border-surface-container">
                  <div className="flex items-center gap-space-sm mb-space-md">
                    <span className="material-symbols-outlined text-secondary text-[20px]">inventory_2</span>
                    <span className="font-label-md text-label-md font-semibold text-on-surface uppercase tracking-wider">
                      Line items
                    </span>
                  </div>
                  <div className="overflow-x-auto rounded-lg shadow-sm">
                    <table className="w-full text-left font-table-cell text-table-cell">
                      <thead className="bg-surface-container text-on-surface font-label-sm text-label-sm uppercase tracking-wider">
                        <tr>
                          <th className="py-2.5 px-space-md">Line</th>
                          <th className="py-2.5 px-space-md">Item</th>
                          <th className="py-2.5 px-space-md">Fulfillment</th>
                          <th className="py-2.5 px-space-md">Rx</th>
                          <th className="py-2.5 px-space-md">Lab / expected</th>
                          <th className="py-2.5 px-space-md">Qty</th>
                        </tr>
                      </thead>
                      <tbody>
                        {order.lines.map((line) => (
                          <tr key={line.id} className="border-t border-surface-container">
                            <td className="py-2.5 px-space-md font-mono text-[11px] text-on-surface-variant">
                              {line.line_number}
                            </td>
                            <td className="py-2.5 px-space-md">
                              <span className="font-medium text-on-surface">{itemName(line)}</span>
                              <span className="block font-label-sm text-label-sm text-on-surface-variant">
                                {line.stock_deducted ? "Stock deducted" : "No store-stock deduction"}
                                {line.sourced_stock_posted ? " · sourced stock posted" : ""}
                              </span>
                            </td>
                            <td className="py-2.5 px-space-md">{fulfillmentLabel(line)}</td>
                            <td className="py-2.5 px-space-md font-mono text-[11px]">
                              {line.prescription_reference || "—"}
                            </td>
                            <td className="py-2.5 px-space-md">
                              {line.fulfillment === FULFILLMENT_EXTERNAL
                                ? `${line.lab_or_supplier || "Unassigned"} · ${formatOrderDate(line.expected_date)}`
                                : "—"}
                            </td>
                            <td className="py-2.5 px-space-md font-mono">{line.quantity}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>

              <div className="bg-surface-container-lowest rounded-xl shadow-sm p-space-lg">
                <div className="flex items-center gap-space-sm mb-space-md">
                  <span className="material-symbols-outlined text-secondary text-[20px]">history</span>
                  <span className="font-label-md text-label-md font-semibold text-on-surface uppercase tracking-wider">
                    Audit history
                  </span>
                  <span className="px-2 py-0.5 rounded-full bg-surface-container font-label-sm text-label-sm text-on-surface-variant">
                    {order.events.length} events
                  </span>
                </div>
                <div className="flex flex-col gap-space-sm">
                  {order.events.map((event) => (
                    <div key={event.id} className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-0.5">
                      <div className="flex items-center justify-between gap-space-sm">
                        <span className="font-label-md text-label-md font-semibold text-on-surface">
                          {STATUS_LABELS[event.from_status] || event.from_status || "Created"} →{" "}
                          {STATUS_LABELS[event.to_status] || event.to_status}
                        </span>
                        <span className="font-body-sm text-body-sm text-on-surface-variant">
                          {formatOrderDate(event.created_at, true)}
                        </span>
                      </div>
                      <span className="font-body-sm text-body-sm text-on-surface-variant">
                        {event.actor_name || "System"} · {event.action}
                        {event.reference ? ` · Ref ${event.reference}` : ""}
                      </span>
                      {event.note && (
                        <span className="font-body-sm text-body-sm text-on-surface">{event.note}</span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="xl:col-span-4 flex flex-col gap-space-lg">
              <div className="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between mb-space-md">
                    <span className="font-headline-md text-headline-md text-on-surface">Settlement &amp; billing</span>
                    <span className={`px-2.5 py-0.5 rounded-full font-label-sm text-label-sm font-semibold tracking-wide ${
                      balance > 0
                        ? "bg-error-container text-on-error-container"
                        : "bg-tertiary-fixed text-on-tertiary-fixed"
                    }`}>
                      {balance > 0 ? "Balance pending" : "Fully settled"}
                    </span>
                  </div>
                  <div className="mb-space-md">
                    <div className="h-3 w-full bg-surface-container rounded-full overflow-hidden flex">
                      <div className="h-full bg-secondary-container transition-all duration-300" style={{ width: `${paidPercent}%` }} />
                      <div className="h-full bg-error/70 transition-all duration-300" style={{ width: `${100 - paidPercent}%` }} />
                    </div>
                    <div className="flex items-center justify-between text-[11px] font-label-sm text-on-surface-variant mt-1.5">
                      <span>Paid: {Math.round(paidPercent)}%</span>
                      <span>Due: {Math.round(100 - paidPercent)}%</span>
                    </div>
                  </div>
                  <div className="flex flex-col gap-space-sm font-body-md text-body-md">
                    <div className="flex justify-between items-center text-on-surface-variant">
                      <span>Invoice total</span>
                      <span className="font-mono text-on-surface">{formatCurrency(order.invoice_total)}</span>
                    </div>
                    <div className="flex justify-between items-center text-on-surface-variant">
                      <span>Collected</span>
                      <span className="font-mono text-on-surface">{formatCurrency(order.invoice_paid)}</span>
                    </div>
                    <div className="mt-space-md p-space-md rounded-xl bg-error-container/40 flex items-center justify-between">
                      <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-error-container font-semibold">
                        Outstanding balance
                      </span>
                      <span className="font-headline-md text-headline-md text-error font-mono">
                        {formatCurrency(order.invoice_balance)}
                      </span>
                    </div>
                  </div>
                </div>
                <div className="mt-space-lg pt-space-md bg-surface-container-low p-space-md rounded-xl">
                  <div className="flex items-center gap-space-xs mb-space-sm">
                    <span className="material-symbols-outlined text-[18px] text-secondary">verified_user</span>
                    <span className="font-label-md text-label-md font-semibold text-on-surface">
                      Retail clearance rule
                    </span>
                  </div>
                  <p className="font-body-sm text-body-sm text-on-surface-variant mb-space-sm">
                    Delivery is available only for a ready order, and only after the invoice balance is fully covered.
                  </p>

                  {order.status === "awaiting_sourcing" && (
                    <div className="flex flex-col gap-space-xs">
                      <label className="font-label-sm text-label-sm text-on-surface-variant">
                        Lab / supplier
                        <input
                          value={labOrSupplier}
                          onChange={(event) => {
                            setLabOrSupplier(event.target.value);
                            setActionRetryUuid("");
                          }}
                          maxLength={120}
                          className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                        />
                      </label>
                      <label className="font-label-sm text-label-sm text-on-surface-variant">
                        Expected date
                        <input
                          type="date"
                          value={expectedDate}
                          onChange={(event) => {
                            setExpectedDate(event.target.value);
                            setActionRetryUuid("");
                          }}
                          className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                        />
                      </label>
                      <button
                        type="button"
                        onClick={dispatchToLab}
                        disabled={Boolean(busy) || (isSuperAdmin && !branchCode)}
                        className="w-full h-11 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold"
                      >
                        {busy === "status" ? "Dispatching…" : "Dispatch to lab"}
                      </button>
                    </div>
                  )}

                  {order.status === "sent_to_lab" && (
                    <button
                      type="button"
                      onClick={receiveStock}
                      disabled={Boolean(busy) || !canPostStock || (isSuperAdmin && !branchCode)}
                      className="w-full h-11 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold disabled:opacity-60"
                    >
                      {busy === "receive" ? "Posting receipt…" : "Receive sourced stock"}
                    </button>
                  )}
                  {order.status === "sent_to_lab" && !canPostStock && (
                    <span className="font-body-sm text-body-sm text-error">
                      Stock receipt requires a Shop Manager or Super Admin account.
                    </span>
                  )}

                  {order.status === "received" && (
                    <button
                      type="button"
                      onClick={() => moveToStatus("fitting", "Fitting")}
                      disabled={Boolean(busy) || (isSuperAdmin && !branchCode)}
                      className="w-full h-11 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold"
                    >
                      {busy === "status" ? "Updating…" : "Move to fitting"}
                    </button>
                  )}
                  {order.status === "fitting" && (
                    <button
                      type="button"
                      onClick={() => moveToStatus("ready", "Ready")}
                      disabled={Boolean(busy) || (isSuperAdmin && !branchCode)}
                      className="w-full h-11 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold"
                    >
                      {busy === "status" ? "Updating…" : "Mark ready at counter"}
                    </button>
                  )}

                  {["awaiting_sourcing", "sent_to_lab", "received", "fitting"].includes(order.status) && (
                    <div className="flex flex-col gap-space-xs mt-space-md">
                      <label className="font-label-sm text-label-sm text-on-surface-variant">
                        Reference (optional)
                        <input
                          value={reference}
                          onChange={(event) => {
                            setReference(event.target.value);
                            setActionRetryUuid("");
                          }}
                          maxLength={120}
                          className="mt-1 h-9 w-full px-space-sm rounded-lg bg-surface-container-lowest text-on-surface font-body-sm text-body-sm"
                        />
                      </label>
                      <label className="font-label-sm text-label-sm text-on-surface-variant">
                        Note (optional)
                        <input
                          value={note}
                          onChange={(event) => {
                            setNote(event.target.value);
                            setActionRetryUuid("");
                          }}
                          className="mt-1 h-9 w-full px-space-sm rounded-lg bg-surface-container-lowest text-on-surface font-body-sm text-body-sm"
                        />
                      </label>
                    </div>
                  )}

                  {order.status === "ready" && balance > 0 && (
                    <div className="flex flex-col gap-space-xs mt-space-md">
                      {deliveryTenders.map((tender, index) => (
                        <div key={`delivery-tender-${index}`} className="p-space-sm rounded-lg bg-surface-container-lowest flex flex-col gap-space-xs">
                          <div className="flex items-center justify-between">
                            <span className="font-label-sm text-label-sm text-on-surface-variant">
                              Balance tender {index + 1}
                            </span>
                            {deliveryTenders.length > 1 && (
                              <button
                                type="button"
                                onClick={() => {
                                  setDeliveryTenders((current) =>
                                    current.filter((_, itemIndex) => itemIndex !== index),
                                  );
                                  setActionRetryUuid("");
                                }}
                                className="text-error bg-transparent font-label-sm text-label-sm"
                              >
                                Remove
                              </button>
                            )}
                          </div>
                          <select
                            aria-label={`Balance tender ${index + 1} method`}
                            value={tender.method}
                            onChange={(event) => updateTender(index, "method", event.target.value)}
                            className="h-9 w-full px-space-sm rounded-lg bg-surface-container text-on-surface font-body-sm text-body-sm"
                          >
                            {paymentMethods.map((method) => (
                              <option key={method} value={method}>
                                {paymentMethodLabel(method)}
                              </option>
                            ))}
                          </select>
                          <input
                            aria-label={`Balance tender ${index + 1} amount`}
                            type="number"
                            min="0"
                            step="0.01"
                            value={tender.amount}
                            onChange={(event) => updateTender(index, "amount", event.target.value)}
                            placeholder="Amount"
                            className="h-9 w-full px-space-sm rounded-lg bg-surface-container text-on-surface font-body-sm text-body-sm"
                          />
                          {referenceMethods.includes(tender.method) && (
                            <input
                              aria-label={`Balance tender ${index + 1} reference`}
                              value={tender.reference}
                              onChange={(event) => updateTender(index, "reference", event.target.value)}
                              placeholder="Payment reference"
                              maxLength={120}
                              className="h-9 w-full px-space-sm rounded-lg bg-surface-container text-on-surface font-body-sm text-body-sm"
                            />
                          )}
                        </div>
                      ))}
                      <button
                        type="button"
                        onClick={() => {
                          const method =
                            paymentMethods.find(
                              (candidate) =>
                                !deliveryTenders.some((tender) => tender.method === candidate),
                            ) || paymentMethods[0];
                          setDeliveryTenders((current) => [...current, newTender(method)]);
                          setActionRetryUuid("");
                        }}
                        className="h-9 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md"
                      >
                        + Add tender
                      </button>
                      <div className="flex items-center justify-between font-label-md text-label-md">
                        <span>Collection total</span>
                        <strong>{formatCurrency(tenderTotal)}</strong>
                      </div>
                    </div>
                  )}

                  {order.status === "ready" && (
                    <button
                      type="button"
                      onClick={markDelivered}
                      disabled={
                        Boolean(busy) ||
                        !deliveryReady ||
                        (isSuperAdmin && !branchCode) ||
                        (balance > 0 &&
                          deliveryTenders.some(
                            (tender) =>
                              referenceMethods.includes(tender.method) &&
                              Number(tender.amount) > 0 &&
                              !tender.reference.trim(),
                          ))
                      }
                      className="w-full h-11 mt-space-md rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold flex items-center justify-center gap-space-xs disabled:opacity-60"
                    >
                      <span className="material-symbols-outlined text-[18px]">
                        {deliveryReady ? "payments" : "lock"}
                      </span>
                      {busy === "deliver"
                        ? "Delivering…"
                        : balance > 0
                          ? `Collect ${formatCurrency(balance)} & deliver`
                          : "Mark delivered"}
                    </button>
                  )}
                  {order.status === "ready" && balance > 0 && !deliveryReady && (
                    <span className="font-body-sm text-body-sm text-error">
                      Tender total must equal the outstanding balance before delivery.
                    </span>
                  )}
                  {order.status === "delivered" && (
                    <div className="p-space-sm rounded-lg bg-secondary-fixed text-on-secondary-fixed font-body-sm text-body-sm">
                      Order delivered and stock issued. No further actions are available.
                    </div>
                  )}
                </div>
              </div>

              <div className="bg-surface-container-lowest p-space-lg rounded-xl shadow-sm">
                <div className="flex items-center justify-between mb-space-md">
                  <span className="font-headline-md text-headline-md text-on-surface">Payment history</span>
                  <span className="px-2 py-0.5 rounded-full bg-surface-container font-label-sm text-label-sm text-on-surface-variant">
                    {invoiceDetail?.payments?.length || 0} tenders
                  </span>
                </div>
                <div className="flex flex-col gap-space-xs">
                  {(invoiceDetail?.payments || []).map((payment, index) => (
                    <div key={payment.id || index} className="p-space-sm rounded-lg bg-surface-container-low flex items-center justify-between gap-space-sm font-body-sm text-body-sm">
                      <span>
                        {index + 1}. {paymentMethodLabel(payment.method)}
                        {payment.reference ? ` · Ref ${payment.reference}` : ""}
                      </span>
                      <strong className="font-mono text-on-surface">{formatCurrency(payment.amount)}</strong>
                    </div>
                  ))}
                  {!invoiceDetail?.payments?.length && (
                    <span className="font-body-sm text-body-sm text-on-surface-variant">
                      No payment history is available for this invoice.
                    </span>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
