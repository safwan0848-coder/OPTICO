import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import { getCustomerCapabilities, handleUnauthorized } from "../customerHelpers";
import {
  returnConditionLabel,
  returnDisplayId,
  returnReasonLabel,
  returnStockEffect,
  signedUnits,
} from "../customerReturnHelpers";
import { formatCurrency, formatOrderDate, parseApiError } from "../posHelpers";

function detailRow(label, value, mono = false) {
  return (
    <div className="flex items-center justify-between gap-space-sm font-label-sm text-label-sm">
      <span className="text-on-surface-variant">{label}</span>
      <span className={`font-semibold text-on-surface ${mono ? "font-mono" : ""}`}>
        {value || "—"}
      </span>
    </div>
  );
}

function TimelineEvent({ title, time, description, tone = "neutral", last = false }) {
  const dot = {
    neutral: "bg-surface-container-highest",
    secondary: "bg-secondary",
    tertiary: "bg-tertiary-fixed",
    complete: "bg-on-tertiary-container",
  }[tone];
  return (
    <div className="relative flex flex-col">
      <div
        className={`absolute -left-6 top-1 w-3 h-3 rounded-full ${dot} ring-4 ring-surface-container-lowest`}
        aria-hidden="true"
      />
      <div className="flex items-baseline justify-between gap-space-sm">
        <span
          className={`font-label-md text-label-md ${last ? "text-on-tertiary-container" : "font-bold text-on-surface"}`}
        >
          {title}
        </span>
        {time && (
          <span
            className={`font-label-sm text-label-sm font-mono whitespace-nowrap ${
              last ? "text-on-tertiary-container font-bold" : "text-on-surface-variant"
            }`}
          >
            {time}
          </span>
        )}
      </div>
      {description && (
        <p className="font-body-sm text-body-sm text-on-surface-variant mt-0.5 mb-0">
          {description}
        </p>
      )}
    </div>
  );
}

export default function CustomerReturnDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const user = useMemo(() => getStoredUser(), []);
  const { isSuperAdmin } = getCustomerCapabilities(user);

  const [record, setRecord] = useState(null);
  const [invoice, setInvoice] = useState(null);
  const [movement, setMovement] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [timelineOpen, setTimelineOpen] = useState(true);

  const created = Boolean(location.state?.created);
  const replayed = Boolean(location.state?.replayed);
  const branchQueryParam = searchParams.get("branch");

  useEffect(() => {
    let active = true;
    const params = {};
    if (isSuperAdmin && branchQueryParam) params.branch = branchQueryParam;

    setLoading(true);
    api
      .get(`/customer-returns/${id}/`, { params })
      .then(({ data }) => {
        if (active) {
          setRecord(data);
          setError("");
        }
      })
      .catch((err) => {
        if (active && handleUnauthorized(err, navigate)) return;
        if (active) {
          setRecord(null);
          setError(parseApiError(err, "The customer return could not be loaded."));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [id, isSuperAdmin, navigate, branchQueryParam]);

  useEffect(() => {
    if (!record) return undefined;
    let active = true;
    const params = isSuperAdmin ? { branch: record.branch?.code } : {};
    api
      .get(`/pos/invoices/${record.invoice}/`, { params })
      .then(({ data }) => {
        if (active) setInvoice(data);
      })
      .catch((err) => {
        if (active && !handleUnauthorized(err, navigate)) setInvoice(null);
      });
    return () => {
      active = false;
    };
  }, [isSuperAdmin, navigate, record]);

  useEffect(() => {
    if (!record?.stock_movement) {
      setMovement(null);
      return undefined;
    }
    let active = true;
    const params = { entry_type: "customer_return" };
    if (isSuperAdmin) params.branch = record.branch?.code;
    api
      .get("/stock/movements/", { params })
      .then(({ data }) => {
        if (!active) return;
        const rows = Array.isArray(data) ? data : data?.results || [];
        setMovement(
          rows.find((row) => String(row.id) === String(record.stock_movement)) || null,
        );
      })
      .catch(() => {
        if (active) setMovement(null);
      });
    return () => {
      active = false;
    };
  }, [isSuperAdmin, record]);

  const line = useMemo(
    () =>
      invoice?.lines?.find(
        (entry) => String(entry.id) === String(record?.line),
      ) || null,
    [invoice, record?.line],
  );
  const effect = returnStockEffect(record?.quantity, record?.condition);
  const priorStock = movement ? Number(movement.balance_before) : null;
  const resultingStock = movement ? Number(movement.balance_after) : null;
  const returnId = returnDisplayId(record);
  const branchLabel = record?.branch
    ? `${record.branch.name} (${record.branch.code})`
    : "—";
  const invoiceParams = [];
  if (record?.invoice) invoiceParams.push(`invoice=${encodeURIComponent(record.invoice)}`);
  if (isSuperAdmin && record?.branch?.code) {
    invoiceParams.push(`branch=${encodeURIComponent(record.branch.code)}`);
  }
  const invoiceHref = invoiceParams.length ? `/pos?${invoiceParams.join("&")}` : "/pos";

  function goBackToInvoice() {
    navigate(invoiceHref);
  }

  if (loading) {
    return (
      <AppShell contentClassName="app-content-pos">
        <div className="pos-page flex min-h-[calc(100vh-64px)] w-full flex-col">
          <main className="flex flex-col w-full px-margin-mobile md:px-space-lg pt-space-lg">
            <div role="status" className="p-space-lg rounded-xl bg-surface-container-lowest shadow-sm text-on-surface-variant font-body-md text-body-md">
              Loading return details…
            </div>
          </main>
        </div>
      </AppShell>
    );
  }

  if (error || !record) {
    return (
      <AppShell contentClassName="app-content-pos">
        <div className="pos-page flex min-h-[calc(100vh-64px)] w-full flex-col">
          <main className="flex flex-col w-full px-margin-mobile md:px-space-lg pt-space-lg gap-space-md">
            <div role="alert" className="p-space-lg rounded-xl bg-error-container text-on-error-container font-body-md text-body-md">
              {error || "The customer return could not be loaded."}
            </div>
            <button
              type="button"
              onClick={() => navigate("/pos")}
              className="self-start px-space-md py-2 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold"
            >
              Back to POS
            </button>
          </main>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell contentClassName="app-content-pos">
      <div className="pos-page flex min-h-[calc(100vh-64px)] w-full flex-col">
        <main className="flex flex-col relative w-full pb-20">
          <div className="print-area flex flex-col w-full px-margin-mobile md:px-space-lg pb-space-xl">
            <div className="no-print flex flex-col gap-space-sm pt-space-md mb-space-lg">
              <div className="flex flex-col md:flex-row md:items-center justify-between gap-space-sm w-full">
                <nav
                  aria-label="Breadcrumb"
                  className="flex items-center gap-2 font-label-md text-label-md text-on-surface-variant overflow-x-auto scrollbar-none"
                >
                  <button
                    type="button"
                    onClick={() => navigate("/pos")}
                    className="bg-transparent p-0 text-on-surface-variant hover:text-on-surface"
                  >
                    Billing &amp; POS
                  </button>
                  <span className="material-symbols-outlined text-[15px] text-outline">chevron_right</span>
                  <span>Returns</span>
                  <span className="material-symbols-outlined text-[15px] text-outline">chevron_right</span>
                  <span className="font-semibold text-on-surface whitespace-nowrap">{returnId}</span>
                </nav>
                <div className="flex items-center gap-space-md">
                  <button
                    type="button"
                    onClick={goBackToInvoice}
                    className="inline-flex items-center gap-2 px-space-md py-1.5 rounded-lg bg-surface-container-lowest shadow-sm hover:bg-surface-container text-on-surface font-label-md text-label-md transition-colors"
                  >
                    <span className="material-symbols-outlined text-[18px] text-secondary">arrow_back</span>
                    <span>
                      Back to Invoice <strong className="font-semibold">{record.invoice_number}</strong>
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => window.print()}
                    className="inline-flex items-center gap-2 px-space-md py-1.5 rounded-lg bg-primary text-on-primary font-label-md text-label-md shadow-sm hover:bg-primary-container transition-colors"
                  >
                    <span className="material-symbols-outlined text-[18px]">print</span>
                    <span>Print Return Receipt</span>
                  </button>
                </div>
              </div>
            </div>

            {(created || replayed) && (
              <div
                role="status"
                className="no-print mb-space-lg p-space-sm rounded-lg bg-tertiary-fixed/60 text-on-tertiary-fixed font-body-sm text-body-sm"
              >
                {replayed
                  ? "This submission was a retry of an already recorded return. No second stock movement was posted."
                  : "Return recorded successfully and the stock ledger was reconciled."}
              </div>
            )}

            <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col lg:flex-row lg:items-center justify-between gap-space-lg mb-space-lg">
              <div className="flex flex-col gap-space-xs">
                <div className="flex items-center gap-space-md flex-wrap">
                  <div className="w-10 h-10 rounded-lg bg-secondary/10 flex items-center justify-center">
                    <span className="material-symbols-outlined text-secondary text-[24px]">assignment_return</span>
                  </div>
                  <div className="flex flex-col md:flex-row md:items-baseline gap-space-sm">
                    <h1 className="font-headline-xl text-headline-xl md:font-headline-lg md:text-headline-lg text-on-surface tracking-tight leading-none mb-0">
                      {returnId}
                    </h1>
                    <span className="inline-flex items-center gap-1.5 px-space-sm py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed font-label-sm text-label-sm font-semibold tracking-wide">
                      <span className="w-1.5 h-1.5 rounded-full bg-on-tertiary-container animate-pulse" />
                      COMPLETED · LEDGER SYNCED
                    </span>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-x-space-lg gap-y-space-xs text-on-surface-variant font-body-sm text-body-sm md:pl-14">
                  <span className="flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[16px] text-secondary">link</span>
                    Original invoice:{" "}
                    <button
                      type="button"
                      onClick={goBackToInvoice}
                      className="font-semibold text-secondary hover:underline inline-flex items-center gap-0.5 bg-transparent p-0"
                    >
                      {record.invoice_number}
                      <span className="material-symbols-outlined text-[14px]">north_east</span>
                    </button>
                  </span>
                  <span className="w-1 h-1 rounded-full bg-outline-variant" />
                  <span className="flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[16px]">storefront</span>
                    {branchLabel}
                  </span>
                  <span className="w-1 h-1 rounded-full bg-outline-variant" />
                  <span className="flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[16px]">schedule</span>
                    {formatOrderDate(record.created_at, true)}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-space-lg lg:border-l lg:border-surface-container-high lg:pl-space-lg self-start lg:self-center">
                <div className="w-10 h-10 rounded-full bg-surface-container flex items-center justify-center">
                  <span className="material-symbols-outlined text-on-surface text-[20px]">admin_panel_settings</span>
                </div>
                <div className="flex flex-col">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                    Recorded by
                  </span>
                  <span className="font-headline-md text-headline-md font-semibold text-on-surface leading-tight">
                    {record.actor_name || record.actor || "—"}
                  </span>
                  <span className="font-body-sm text-body-sm text-on-surface-variant">
                    {record.actor || "Authenticated user"}
                  </span>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-space-md mb-space-lg">
              <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">
                <div className="flex items-center justify-between pb-space-sm">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                    1. Customer &amp; Branch
                  </span>
                  <span className="material-symbols-outlined text-secondary text-[20px]">person_outline</span>
                </div>
                <div className="flex items-center gap-space-md mt-space-xs">
                  <div className="w-12 h-12 rounded-full bg-surface-container-high flex items-center justify-center text-on-surface font-semibold font-headline-md text-headline-md">
                    {(invoice?.customer?.name || "W")
                      .split(" ")
                      .map((part) => part[0])
                      .slice(0, 2)
                      .join("")
                      .toUpperCase()}
                  </div>
                  <div className="flex flex-col min-w-0">
                    <span className="font-headline-md text-headline-md font-bold text-on-surface truncate">
                      {invoice?.customer?.name || "Walk-in customer"}
                    </span>
                    <span className="font-body-sm text-body-sm text-on-surface-variant">
                      {invoice?.customer?.phone || "No phone recorded"}
                    </span>
                    <span className="font-body-md text-body-md text-on-surface mt-0.5">
                      {record.branch?.code} · original selling branch
                    </span>
                  </div>
                </div>
                <div className="mt-space-md pt-space-sm bg-surface-container-low rounded-lg p-2.5 flex flex-col gap-1">
                  {detailRow("Branch", branchLabel)}
                  {detailRow("Invoice status", String(invoice?.status || "").replaceAll("_", " "))}
                </div>
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">
                <div className="flex items-center justify-between pb-space-sm">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                    2. Returned Item &amp; SKU
                  </span>
                  <span className="material-symbols-outlined text-secondary text-[20px]">eyeglasses</span>
                </div>
                <div className="flex flex-col gap-1">
                  <div className="flex items-center justify-between gap-space-sm">
                    <span className="font-headline-md text-headline-md font-bold text-on-surface">
                      {record.product_name}
                    </span>
                    <span className="font-label-sm text-label-sm font-mono px-2 py-0.5 rounded bg-surface-container font-semibold whitespace-nowrap">
                      Line {record.line_number}
                    </span>
                  </div>
                  <span className="font-body-sm text-body-sm text-on-surface-variant">
                    {record.variant_name || "Base product"}
                  </span>
                  <div className="flex items-center gap-2 mt-2 flex-wrap">
                    <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-surface-container-high text-on-surface font-semibold">
                      SKU: {record.item}
                    </span>
                    <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-surface-container-high text-on-surface font-semibold">
                      Invoice line #{record.line}
                    </span>
                  </div>
                </div>
                <div className="mt-space-md pt-space-sm bg-surface-container-low rounded-lg p-2.5 flex items-center justify-between font-label-sm text-label-sm">
                  <span className="text-on-surface-variant">Reference</span>
                  <span className="font-mono font-semibold text-on-surface">
                    {record.reference || "Not supplied"}
                  </span>
                </div>
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">
                <div className="flex items-center justify-between pb-space-sm">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                    3. Quantity &amp; Invoiced Value
                  </span>
                  <span className="material-symbols-outlined text-secondary text-[20px]">receipt</span>
                </div>
                <div className="flex items-baseline justify-between mt-space-xs">
                  <div className="flex flex-col">
                    <span className="font-label-sm text-label-sm text-on-surface-variant">Returned volume</span>
                    <span className="font-numeric-stat text-numeric-stat font-bold text-on-surface">
                      {String(record.quantity).padStart(2, "0")}{" "}
                      <span className="font-body-sm text-body-sm font-normal text-on-surface-variant">
                        {record.quantity === 1 ? "unit" : "units"}
                      </span>
                    </span>
                  </div>
                  <div className="flex flex-col text-right">
                    <span className="font-label-sm text-label-sm text-on-surface-variant">Invoiced line value</span>
                    <span className="font-numeric-stat text-numeric-stat font-bold text-on-surface tabular-nums">
                      {formatCurrency(line?.line_total)}
                    </span>
                  </div>
                </div>
                <div className="mt-space-md pt-space-sm bg-surface-container-low rounded-lg p-2.5 flex items-center justify-between font-label-sm text-label-sm">
                  <span className="text-on-surface-variant">Applied GST rate</span>
                  <span className="font-mono text-on-surface font-semibold">{line?.gst_rate ?? "—"}%</span>
                </div>
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">
                <div className="flex items-center justify-between pb-space-sm">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                    4. Verified Return Reason
                  </span>
                  <span className="material-symbols-outlined text-secondary text-[20px]">swap_horiz</span>
                </div>
                <div className="flex flex-col gap-space-xs">
                  <div className="flex items-center gap-2">
                    <span className="px-2.5 py-1 rounded bg-secondary-fixed text-on-secondary-fixed font-headline-md text-headline-md font-bold tracking-tight">
                      {returnReasonLabel(record.reason)}
                    </span>
                  </div>
                  <p className="font-body-md text-body-md text-on-surface mt-1 leading-relaxed mb-0">
                    {record.note || "No inspection note was recorded with this return."}
                  </p>
                </div>
                <div className="mt-space-md pt-space-sm bg-surface-container-low rounded-lg p-2.5 flex items-center justify-between font-label-sm text-label-sm">
                  <span className="text-on-surface-variant">Record type</span>
                  <span className="font-semibold text-on-surface">Customer return · audit record</span>
                </div>
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">
                <div className="flex items-center justify-between pb-space-sm">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                    5. Physical Inspection Condition
                  </span>
                  <span className="material-symbols-outlined text-secondary text-[20px]">verified</span>
                </div>
                <div className="flex flex-col gap-space-xs">
                  <div className="flex items-center gap-2">
                    <span
                      className={`px-2.5 py-1 rounded-full font-headline-md text-headline-md font-bold inline-flex items-center gap-1.5 ${
                        record.condition === "resellable"
                          ? "bg-tertiary-fixed text-on-tertiary-fixed"
                          : "bg-surface-container-highest text-on-surface-variant"
                      }`}
                    >
                      <span className="material-symbols-outlined text-[18px] text-on-tertiary-container">
                        {record.condition === "resellable" ? "check_circle" : "inventory_2"}
                      </span>
                      {returnConditionLabel(record.condition)}
                    </span>
                  </div>
                  <p className="font-body-md text-body-md text-on-surface mt-1 leading-relaxed mb-0">
                    {record.condition === "resellable"
                      ? "Certified for immediate restock on the original selling branch."
                      : "Routed to quarantine / RTV escrow. Sellable stock was unchanged."}
                  </p>
                </div>
                <div className="mt-space-md pt-space-sm bg-surface-container-low rounded-lg p-2.5 flex items-center justify-between font-label-sm text-label-sm">
                  <span className="text-on-surface-variant">Stock outcome</span>
                  <span className="font-semibold text-on-tertiary-container">
                    {record.condition === "resellable" ? "100% restocked" : "No sellable movement"}
                  </span>
                </div>
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">
                <div className="flex items-center justify-between pb-space-sm">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                    6. Branch &amp; Eligibility
                  </span>
                  <span className="material-symbols-outlined text-secondary text-[20px]">verified_user</span>
                </div>
                <div className="flex flex-col gap-space-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-headline-md text-headline-md font-bold text-on-surface">
                      Original sale branch
                    </span>
                    <span className="font-label-sm text-label-sm px-2 py-0.5 rounded bg-surface-container-highest font-semibold text-secondary">
                      {record.branch?.code}
                    </span>
                  </div>
                  <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                    Returns always post to the branch that issued the invoice; a submitted branch can only confirm it.
                  </p>
                </div>
                <div className="mt-space-md pt-space-sm bg-surface-container-low rounded-lg p-2.5 flex items-center justify-between font-label-sm text-label-sm">
                  <span className="text-on-surface-variant">Invoice line eligibility</span>
                  <span className="font-semibold text-on-surface">
                    {line?.return_eligible ? "Finalized · eligible" : "Finalized · exhausted"}
                  </span>
                </div>
              </div>
            </div>

            <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden mb-space-lg">
              <div className="bg-gradient-to-r from-surface-container to-surface-container-low px-space-lg py-space-md flex flex-col md:flex-row md:items-center justify-between gap-space-sm">
                <div className="flex items-center gap-space-md">
                  <div className="w-9 h-9 rounded-lg bg-surface-container-lowest shadow-sm flex items-center justify-center">
                    <span className="material-symbols-outlined text-secondary text-[22px]">inventory_2</span>
                  </div>
                  <div className="flex flex-col">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h2 className="font-headline-lg text-headline-lg text-on-surface font-bold mb-0">
                        Inventory Ledger Impact:{" "}
                        {effect.delta > 0
                          ? `Sellable Stock Increased (${signedUnits(effect.delta)} unit${effect.delta === 1 ? "" : "s"})`
                          : "Sellable Stock Unchanged (+0 units)"}
                      </h2>
                      {movement && (
                        <span className="px-2 py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed font-label-sm text-label-sm font-bold">
                          LIVE SYNCED
                        </span>
                      )}
                    </div>
                    <span className="font-body-sm text-body-sm text-on-surface-variant">
                      {record.branch?.code} · SKU partition {record.item}
                    </span>
                  </div>
                </div>
                <div className="flex items-center gap-space-xs font-mono font-label-sm text-label-sm bg-surface-container-lowest px-3 py-1 rounded-lg text-on-surface">
                  <span className="text-on-surface-variant">LEDGER TRACE:</span>
                  <span className="font-bold">
                    {movement ? `MOV-${movement.id}` : record.stock_movement ? `MOV-${record.stock_movement}` : "NO STOCK MOVEMENT"}
                  </span>
                </div>
              </div>
              <div className="p-space-lg flex flex-col gap-space-lg">
                <div className="overflow-x-auto">
                  <table className="w-full text-left font-table-cell text-table-cell">
                    <thead>
                      <tr className="bg-surface-container-low text-on-surface-variant font-label-sm text-label-sm uppercase tracking-wider">
                        <th className="py-3 px-4 font-semibold rounded-l-lg">Retail branch</th>
                        <th className="py-3 px-4 font-semibold text-center">Previous SOH</th>
                        <th className="py-3 px-4 font-semibold text-center">Return inward</th>
                        <th className="py-3 px-4 font-semibold text-center">Resulting SOH</th>
                        <th className="py-3 px-4 font-semibold text-right rounded-r-lg">Stock status</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="bg-surface-container-lowest">
                        <td className="py-4 px-4 font-semibold text-on-surface">
                          <span className="inline-flex items-center gap-2">
                            <span className="material-symbols-outlined text-[18px] text-secondary">store</span>
                            {branchLabel}
                          </span>
                        </td>
                        <td className="py-4 px-4 text-center font-mono font-semibold text-on-surface">
                          {priorStock === null ? "—" : `${priorStock} units`}
                        </td>
                        <td className="py-4 px-4 text-center">
                          <span
                            className={`inline-flex items-center gap-1 font-mono font-bold px-2.5 py-1 rounded-full text-[13px] ${
                              effect.delta > 0
                                ? "text-on-tertiary-container bg-tertiary-fixed/60"
                                : "text-on-surface-variant bg-surface-container"
                            }`}
                          >
                            <span className="material-symbols-outlined text-[16px]">
                              {effect.delta > 0 ? "add_circle" : "block"}
                            </span>
                            {signedUnits(effect.delta)} units
                          </span>
                        </td>
                        <td className="py-4 px-4 text-center font-mono font-bold text-on-surface">
                          {resultingStock === null ? "—" : `${resultingStock} units`}
                        </td>
                        <td className="py-4 px-4 text-right">
                          <span
                            className={`inline-flex items-center gap-1 px-3 py-1 rounded-full font-label-sm text-label-sm font-bold ${
                              effect.delta > 0
                                ? "bg-tertiary-fixed text-on-tertiary-fixed"
                                : "bg-surface-container-high text-on-surface-variant"
                            }`}
                          >
                            <span className="w-1.5 h-1.5 rounded-full bg-on-tertiary-container" />
                            {effect.delta > 0 ? "Sellable Stock Increased" : "No Sellable Movement"}
                          </span>
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-space-md pt-space-xs">
                  <div className="bg-surface-container-low rounded-xl p-space-md flex items-start gap-space-md">
                    <div className="w-8 h-8 rounded-lg bg-surface-container-lowest flex items-center justify-center flex-shrink-0 text-on-tertiary-container mt-0.5">
                      <span className="material-symbols-outlined text-[20px]">fact_check</span>
                    </div>
                    <div className="flex flex-col gap-1">
                      <span className="font-headline-md text-headline-md font-semibold text-on-surface">
                        {record.condition === "resellable" ? "Verified restock routine applied" : "Escrow routing applied"}
                      </span>
                      <p className="font-body-md text-body-md text-on-surface-variant leading-relaxed mb-0">
                        {record.condition === "resellable"
                          ? `Condition certified as Resellable; ${effect.delta} units were restored to sellable inventory at ${record.branch?.code}.`
                          : "Condition certified as Non-resellable; the physical unit routes to quarantine / RTV escrow without changing sellable stock."}
                      </p>
                    </div>
                  </div>
                  <div className="bg-surface-container-highest/40 rounded-xl p-space-md flex items-start gap-space-md">
                    <div className="w-8 h-8 rounded-lg bg-surface-container-lowest flex items-center justify-center flex-shrink-0 text-secondary mt-0.5">
                      <span className="material-symbols-outlined text-[20px]">help_clinic</span>
                    </div>
                    <div className="flex flex-col gap-1">
                      <span className="font-headline-md text-headline-md font-semibold text-on-surface">
                        System policy contrast check
                      </span>
                      <p className="font-body-md text-body-md text-on-surface-variant leading-relaxed mb-0">
                        Financial refunds, exchanges, and credit notes remain outside this audit record and are handled by the settlement console.
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-lg">
              <div className="lg:col-span-7 bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col justify-between">
                <div className="flex flex-col gap-space-md">
                  <div className="flex items-center justify-between pb-space-xs">
                    <div className="flex items-center gap-space-sm">
                      <span className="material-symbols-outlined text-secondary text-[22px]">biotech</span>
                      <h3 className="font-headline-lg text-headline-lg font-bold text-on-surface mb-0">
                        Inspection &amp; Technical Notes
                      </h3>
                    </div>
                    <span className="font-label-sm text-label-sm px-2.5 py-1 rounded bg-surface-container-low text-on-surface-variant font-mono font-medium">
                      RETURN NOTE
                    </span>
                  </div>
                  <div className="flex items-center justify-between p-space-md rounded-lg bg-surface-container-low">
                    <div className="flex items-center gap-space-md">
                      <div className="w-10 h-10 rounded-full bg-secondary-fixed flex items-center justify-center text-on-secondary-fixed font-bold font-label-md text-label-md">
                        {(record.actor_name || record.actor || "U")
                          .split(" ")
                          .map((part) => part[0])
                          .slice(0, 2)
                          .join("")
                          .toUpperCase()}
                      </div>
                      <div className="flex flex-col">
                        <span className="font-headline-md text-headline-md font-semibold text-on-surface">
                          {record.actor_name || record.actor || "—"}
                        </span>
                        <span className="font-body-sm text-body-sm text-on-surface-variant">
                          Recorded this return at {record.branch?.code}
                        </span>
                      </div>
                    </div>
                    <div className="text-right flex flex-col">
                      <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                        Condition
                      </span>
                      <span className="font-label-md text-label-md font-semibold text-on-tertiary-container flex items-center gap-1 justify-end">
                        <span className="material-symbols-outlined text-[16px]">check_circle</span>
                        {returnConditionLabel(record.condition)}
                      </span>
                    </div>
                  </div>
                  <div className="p-space-md rounded-lg bg-surface-container-low flex flex-col gap-1 text-on-surface font-body-md text-body-md">
                    <span className="font-label-sm text-label-sm uppercase font-semibold text-on-surface-variant tracking-wider">
                      Inspector observations
                    </span>
                    <p className="italic text-on-surface-variant mb-0">
                      {record.note
                        ? `“${record.note}”`
                        : "No free-text inspection observation was recorded for this return."}
                    </p>
                  </div>
                </div>
                <div className="pt-space-md border-t border-surface-container-high flex items-center justify-between text-on-surface-variant font-label-sm text-label-sm">
                  <span>
                    Reference: <strong className="text-on-surface">{record.reference || "Not supplied"}</strong>
                  </span>
                  <span>{formatOrderDate(record.created_at, true)}</span>
                </div>
              </div>

              <div className="lg:col-span-5 bg-surface-container-lowest rounded-xl p-space-lg shadow-sm flex flex-col">
                <div className="flex items-center justify-between pb-space-md">
                  <div className="flex items-center gap-space-sm">
                    <span className="material-symbols-outlined text-secondary text-[22px]">history_edu</span>
                    <h3 className="font-headline-lg text-headline-lg font-bold text-on-surface mb-0">
                      Audit &amp; Timeline Log
                    </h3>
                  </div>
                  <button
                    type="button"
                    onClick={() => setTimelineOpen((open) => !open)}
                    aria-expanded={timelineOpen}
                    className="no-print font-label-sm text-label-sm text-secondary font-semibold"
                  >
                    {timelineOpen ? "Collapse" : "Expand"}
                  </button>
                </div>
                {timelineOpen && (
                  <div className="relative flex flex-col gap-space-md pl-6">
                    <div
                      className="absolute left-2.5 top-2 bottom-2 w-0.5 bg-surface-container-high"
                      aria-hidden="true"
                    />
                    <TimelineEvent
                      title="Invoice finalized"
                      time={formatOrderDate(invoice?.created_at, true)}
                      description={`Invoice ${record.invoice_number} issued at ${record.branch?.code}.`}
                      tone="secondary"
                    />
                    <TimelineEvent
                      title="Return recorded"
                      time={formatOrderDate(record.created_at, true)}
                      description={`${record.quantity} unit${record.quantity === 1 ? "" : "s"} recorded as ${returnReasonLabel(record.reason).toLowerCase()}.`}
                      tone="tertiary"
                    />
                    <TimelineEvent
                      title={effect.delta > 0 ? "Stock synced" : "Ledger note filed"}
                      time={movement ? formatOrderDate(movement.posted_at, true) : ""}
                      description={
                        effect.delta > 0
                          ? `Sellable stock restored by ${effect.delta} unit${effect.delta === 1 ? "" : "s"}.`
                          : "Non-resellable return filed without a sellable stock movement."
                      }
                      tone="complete"
                      last
                    />
                  </div>
                )}
                <div className="mt-space-md pt-space-sm bg-surface-container-low rounded-lg p-2.5 flex items-center gap-2">
                  <span className="material-symbols-outlined text-outline text-[18px]">lock</span>
                  <span className="font-label-sm text-label-sm text-on-surface-variant leading-tight">
                    Read-only audit record. Financial adjustments remain in the settlement console.
                  </span>
                </div>
              </div>
            </div>

            <div className="no-print mt-space-lg flex flex-col md:flex-row items-center justify-between p-space-md bg-surface-container-low rounded-xl gap-space-sm">
              <div className="flex items-center gap-space-sm">
                <span className="material-symbols-outlined text-outline text-[20px]">info</span>
                <span className="font-body-sm text-body-sm text-on-surface-variant">
                  Read-only audit record. Exchange issuance and monetary adjustments are handled by the separate settlement console.
                </span>
              </div>
              <div className="flex items-center gap-space-md">
                <button
                  type="button"
                  onClick={goBackToInvoice}
                  className="inline-flex items-center gap-2 px-space-md py-2 rounded-lg bg-surface-container-lowest text-on-surface font-label-md text-label-md shadow-sm hover:bg-surface-container transition-colors"
                >
                  <span className="material-symbols-outlined text-[18px]">arrow_back</span>
                  <span>Back to {record.invoice_number}</span>
                </button>
                <button
                  type="button"
                  onClick={() => window.print()}
                  className="inline-flex items-center gap-2 px-space-md py-2 rounded-lg bg-primary text-on-primary font-label-md text-label-md shadow-sm hover:bg-primary-container transition-colors"
                >
                  <span className="material-symbols-outlined text-[18px]">print</span>
                  <span>Print Return Audit Record</span>
                </button>
              </div>
            </div>
          </div>
        </main>
      </div>
    </AppShell>
  );
}
