import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import { getCustomerCapabilities, handleUnauthorized } from "../customerHelpers";
import {
  RETURN_CONDITIONS,
  RETURN_REASONS,
  newRetryUuid,
  parseReturnFieldErrors,
  returnStockEffect,
  signedUnits,
} from "../customerReturnHelpers";
import { formatCurrency, formatOrderDate, parseApiError } from "../posHelpers";

function unitLabel(quantity) {
  const value = Number(quantity) || 0;
  return `${value} unit${value === 1 ? "" : "s"}`;
}

export default function CustomerReturnFormPage() {
  const { invoiceId } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const user = useMemo(() => getStoredUser(), []);
  const { isSuperAdmin } = getCustomerCapabilities(user);

  const [branchCode, setBranchCode] = useState(searchParams.get("branch") || "");
  const [branchOptions, setBranchOptions] = useState([]);
  const [invoice, setInvoice] = useState(null);
  const [stockRows, setStockRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [selectedLineId, setSelectedLineId] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [reason, setReason] = useState("wrong_item");
  const [condition, setCondition] = useState("resellable");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [retryUuid, setRetryUuid] = useState(newRetryUuid);

  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [submission, setSubmission] = useState(null);
  const [uncertain, setUncertain] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!isSuperAdmin) return undefined;
    let active = true;
    api
      .get("/branches/")
      .then(({ data }) => {
        if (active) setBranchOptions(data || []);
      })
      .catch((err) => {
        if (active && handleUnauthorized(err, navigate)) return;
        if (active) setLoadError(parseApiError(err, "Branches could not be loaded."));
      });
    return () => {
      active = false;
    };
  }, [isSuperAdmin, navigate]);

  useEffect(() => {
    if (isSuperAdmin && !branchCode) {
      setLoading(false);
      return undefined;
    }
    let active = true;
    const params = branchCode ? { branch: branchCode } : {};
    setLoading(true);
    api
      .get(`/pos/invoices/${invoiceId}/`, { params })
      .then(({ data }) => {
        if (!active) return;
        setInvoice(data);
        setLoadError("");
        const firstEligible = (data.lines || []).find(
          (line) => line.return_eligible && Number(line.returnable_quantity) > 0,
        );
        setSelectedLineId(firstEligible ? String(firstEligible.id) : "");
        setQuantity("1");
      })
      .catch((err) => {
        if (active && handleUnauthorized(err, navigate)) return;
        if (active) {
          setInvoice(null);
          setLoadError(parseApiError(err, "The invoice could not be loaded."));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [branchCode, invoiceId, isSuperAdmin, navigate]);

  useEffect(() => {
    if (!invoice?.branch?.code) return undefined;
    let active = true;
    const params = isSuperAdmin ? { branch: invoice.branch.code } : {};
    api
      .get("/stock/", { params })
      .then(({ data }) => {
        if (active) setStockRows(Array.isArray(data) ? data : data?.results || []);
      })
      .catch(() => {
        if (active) setStockRows([]);
      });
    return () => {
      active = false;
    };
  }, [invoice?.branch?.code, isSuperAdmin]);

  const lines = useMemo(() => invoice?.lines || [], [invoice]);
  const eligibleLines = lines.filter(
    (line) => line.return_eligible && Number(line.returnable_quantity) > 0,
  );
  const selectedLine = lines.find((line) => String(line.id) === String(selectedLineId)) || null;
  const maxQuantity = selectedLine ? Number(selectedLine.returnable_quantity || 0) : 0;
  const quantityNumber = Number(quantity);
  const quantityValid =
    String(quantity).trim() !== "" &&
    Number.isInteger(quantityNumber) &&
    quantityNumber >= 1 &&
    quantityNumber <= maxQuantity;

  const stockRow = useMemo(
    () =>
      stockRows.find(
        (row) =>
          String(row.product?.id || "") === String(selectedLine?.product || "") &&
          String(row.variant?.id || "") === String(selectedLine?.variant || "") &&
          (!isSuperAdmin || row.branch?.code === invoice?.branch?.code),
      ) || null,
    [invoice?.branch?.code, isSuperAdmin, selectedLine, stockRows],
  );
  const currentStock = stockRow ? Number(stockRow.quantity_on_hand || 0) : null;
  const stockEffect = returnStockEffect(quantity, condition);
  const projectedStock =
    currentStock === null ? null : Math.max(0, currentStock + stockEffect.delta);
  const canSubmit = Boolean(
    invoice && selectedLine && quantityValid && reason && condition && !submitting,
  );
  const invoiceHref = invoice?.id
    ? `/pos?invoice=${invoice.id}${branchCode ? `&branch=${encodeURIComponent(branchCode)}` : ""}`
    : "/pos";

  function clearAttemptState() {
    setFieldErrors({});
    setSubmitError("");
    setSubmission(null);
    setUncertain(false);
    setRetryUuid(newRetryUuid());
  }

  function mutateForm(patch) {
    setFieldErrors((current) => {
      const next = { ...current };
      Object.keys(patch).forEach((key) => delete next[key]);
      return next;
    });
    setSubmitError("");
    if (submission || uncertain) clearAttemptState();
    Object.entries(patch).forEach(([key, value]) => {
      if (key === "quantity") setQuantity(value);
      if (key === "reason") setReason(value);
      if (key === "condition") setCondition(value);
      if (key === "reference") setReference(value);
      if (key === "note") setNote(value);
    });
  }

  function chooseBranch(value) {
    setBranchCode(value);
    setSearchParams(value ? { branch: value } : {});
    setInvoice(null);
    setSelectedLineId("");
    clearAttemptState();
  }

  function chooseLine(id) {
    if (String(id) === String(selectedLineId)) return;
    const line = lines.find((entry) => String(entry.id) === String(id));
    if (!line || !line.return_eligible || Number(line.returnable_quantity) < 1) return;
    setSelectedLineId(String(id));
    setQuantity("1");
    clearAttemptState();
  }

  function stepQuantity(delta) {
    const base = quantityValid ? quantityNumber : 0;
    const next = Math.max(1, Math.min(maxQuantity || 1, base + delta));
    mutateForm({ quantity: String(next) });
  }

  function startDifferentReturn() {
    clearAttemptState();
    setQuantity("1");
    setReason("wrong_item");
    setCondition("resellable");
    setReference("");
    setNote("");
  }

  const postReturn = (payload, key) => {
    setSubmitting(true);
    setSubmitError("");
    setFieldErrors({});
    return api
      .post(`/pos/invoices/${invoice.id}/returns/`, payload)
      .then(({ data, status }) => {
        setSubmission({ payload, key });
        const branchQuery = invoice?.branch?.code
          ? `?branch=${encodeURIComponent(invoice.branch.code)}`
          : "";
        navigate(`/returns/${data.id}${branchQuery}`, {
          replace: true,
          state: { created: true, replayed: Boolean(data.replayed), status },
        });
      })
      .catch((err) => {
        if (handleUnauthorized(err, navigate)) return;
        const errors = parseReturnFieldErrors(
          err,
          "The return could not be recorded.",
        );
        setFieldErrors(errors);
        setSubmitError(errors.detail || "The return could not be recorded.");
        setSubmission({ payload, key });
        const status = err.response?.status;
        setUncertain(!err.response || status >= 500 || status === 408);
      })
      .finally(() => setSubmitting(false));
  };

  function submitReturn(event) {
    event.preventDefault();
    if (!canSubmit) return;
    const payload = {
      line: Number(selectedLine.id),
      quantity: quantityNumber,
      reason,
      condition,
      reference: reference.trim(),
      note: note.trim(),
      retry_uuid: retryUuid,
      branch: invoice.branch.code,
    };
    postReturn(payload, retryUuid);
  }

  function retrySameReturn() {
    if (!submission || submitting) return;
    postReturn(submission.payload, submission.key);
  }

  const quantityErrorMessage =
    fieldErrors.quantity ||
    (quantityValid
      ? ""
      : quantityNumber > maxQuantity
        ? `Requested quantity exceeds the ${unitLabel(maxQuantity)} still eligible on this line.`
        : quantityNumber < 1
          ? "Return quantity must be at least 1 unit."
          : "Enter a whole-number return quantity.");

  return (
    <AppShell contentClassName="app-content-pos">
      <div className="pos-page flex min-h-[calc(100vh-64px)] w-full flex-col bg-surface text-on-surface">
        <main className="flex flex-col relative w-full pb-20">
          <div className="flex flex-col w-full px-margin-mobile md:px-space-lg pb-space-xl">
            <div className="pt-6 pb-4 flex flex-col gap-2">
              <div className="flex items-center gap-space-xs text-on-surface-variant font-label-md text-label-md overflow-x-auto scrollbar-none">
                <button
                  type="button"
                  onClick={() => navigate(invoiceHref)}
                  className="bg-transparent p-0 text-on-surface-variant hover:text-on-surface"
                >
                  Billing &amp; POS
                </button>
                <span className="material-symbols-outlined text-[14px]">chevron_right</span>
                <span>Invoices</span>
                <span className="material-symbols-outlined text-[14px]">chevron_right</span>
                <span className="font-semibold text-on-surface whitespace-nowrap">
                  {invoice?.invoice_number || `Invoice #${invoiceId}`}
                </span>
                <span className="material-symbols-outlined text-[14px]">chevron_right</span>
                <span className="text-secondary font-semibold whitespace-nowrap">
                  Customer Return
                </span>
              </div>
              <button
                type="button"
                onClick={() => navigate(invoiceHref)}
                className="self-start inline-flex items-center gap-1.5 font-label-md text-label-md text-secondary hover:underline bg-transparent p-0"
              >
                <span className="material-symbols-outlined text-[18px]">arrow_back</span>
                Back to POS
              </button>
            </div>

            {isSuperAdmin && !branchCode && (
              <div className="mb-space-lg p-space-md rounded-xl bg-surface-container-lowest shadow-sm flex flex-col gap-space-sm">
                <label className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                  Select the invoice’s selling branch
                  <select
                    className="mt-space-xs h-10 w-full px-space-md rounded-lg bg-surface-container-low text-on-surface font-body-md text-body-md"
                    value={branchCode}
                    onChange={(event) => chooseBranch(event.target.value)}
                  >
                    <option value="">Choose a branch…</option>
                    {branchOptions.map((branch) => (
                      <option key={branch.id} value={branch.code}>
                        {branch.code} · {branch.name}
                      </option>
                    ))}
                  </select>
                </label>
                <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                  Super Admin must confirm the branch before opening an invoice.
                </p>
              </div>
            )}

            {loadError && (
              <div role="alert" className="mb-space-lg p-space-md rounded-lg bg-error-container text-on-error-container font-body-md text-body-md">
                {loadError}
              </div>
            )}

            {loading ? (
              <div role="status" className="p-space-lg rounded-xl bg-surface-container-lowest shadow-sm text-on-surface-variant font-body-md text-body-md">
                Loading invoice for return intake…
              </div>
            ) : invoice ? (
              <>
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 pb-6">
                  <div className="flex flex-col gap-1">
                    <div className="flex items-center gap-3 flex-wrap">
                      <h1 className="font-headline-xl text-headline-xl text-on-surface tracking-tight mb-0">
                        Record Customer Return
                      </h1>
                      <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-tertiary-fixed text-on-tertiary-fixed font-label-sm text-label-sm font-semibold shadow-sm">
                        <span className="w-1.5 h-1.5 rounded-full bg-tertiary-fixed-dim" />
                        Finalized Invoice
                      </span>
                    </div>
                    <p className="font-body-md text-body-md text-on-surface-variant mb-0">
                      Process one invoice line at a time. Financial refunds remain in the POS settlement ledger.
                    </p>
                  </div>
                  <div className="px-3.5 py-2 rounded-xl bg-surface-container-lowest shadow-sm flex items-center gap-3 self-start lg:self-auto">
                    <div className="w-9 h-9 rounded-lg bg-surface-container flex items-center justify-center text-secondary">
                      <span className="material-symbols-outlined text-[20px]">assignment_return</span>
                    </div>
                    <div className="flex flex-col">
                      <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider font-semibold">
                        Active Workflow
                      </span>
                      <span className="font-body-md text-body-md font-semibold text-on-surface">
                        Store Restock Intake
                      </span>
                    </div>
                  </div>
                </div>

                <div className="w-full bg-surface-container-lowest rounded-xl shadow-sm p-space-lg mb-6">
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
                    <div className="flex flex-col gap-1.5">
                      <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                        Tax Invoice No.
                      </span>
                      <span className="font-headline-md text-headline-md font-bold text-on-surface tracking-tight">
                        {invoice.invoice_number}
                      </span>
                      <span className="font-body-sm text-body-sm text-on-surface-variant">
                        {formatOrderDate(invoice.created_at, true)}
                      </span>
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                        Selling Branch
                      </span>
                      <span className="font-body-md text-body-md font-semibold text-on-surface">
                        {invoice.branch?.name}
                      </span>
                      <span className="font-body-sm text-body-sm text-on-surface-variant">
                        {invoice.branch?.code} · original sale branch
                      </span>
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                        Customer
                      </span>
                      <span className="font-body-md text-body-md font-semibold text-on-surface">
                        {invoice.customer?.name || "Walk-in customer"}
                      </span>
                      <span className="font-body-sm text-body-sm text-on-surface-variant">
                        {invoice.customer?.phone || "—"}
                      </span>
                    </div>
                    <div className="flex flex-col gap-1.5 bg-surface-container-low p-3.5 rounded-lg">
                      <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                        Settlement Snapshot
                      </span>
                      <div className="flex items-baseline justify-between">
                        <span className="font-body-sm text-body-sm text-on-surface-variant">Invoice total</span>
                        <span className="font-body-md text-body-md font-bold text-on-surface tabular-nums">
                          {formatCurrency(invoice.total)}
                        </span>
                      </div>
                      <div className="flex items-center justify-between text-body-sm font-body-sm text-on-surface-variant">
                        <span>Status</span>
                        <span className="font-semibold text-secondary capitalize">
                          {String(invoice.status || "").replaceAll("_", " ")}
                        </span>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
                  <div className="xl:col-span-8 flex flex-col gap-6">
                    <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
                      <div className="px-space-lg py-4 bg-surface-container-low flex items-center justify-between gap-space-sm flex-wrap">
                        <div className="flex items-center gap-2">
                          <span className="material-symbols-outlined text-secondary text-[20px]">checklist</span>
                          <h2 className="font-headline-md text-headline-md text-on-surface font-semibold mb-0">
                            Select Invoice Item to Return
                          </h2>
                        </div>
                        <span className="font-label-sm text-label-sm text-on-surface-variant">
                          {eligibleLines.length} of {lines.length} eligible
                        </span>
                      </div>
                      {fieldErrors.line && (
                        <div role="alert" className="mx-space-lg mt-space-md p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                          {fieldErrors.line}
                        </div>
                      )}

                      <div className="hidden md:block overflow-x-auto">
                        <table className="w-full text-left border-collapse">
                          <thead>
                            <tr className="bg-surface-container-high/60 text-on-surface-variant font-label-sm text-label-sm uppercase tracking-wider">
                              <th className="py-3 px-4 w-12 text-center">Select</th>
                              <th className="py-3 px-4 min-w-[260px]">Optical Product</th>
                              <th className="py-3 px-4 text-center">Billed</th>
                              <th className="py-3 px-4 text-center">Returned</th>
                              <th className="py-3 px-4 text-center">Eligible</th>
                              <th className="py-3 px-4 text-center">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-surface-container font-body-md text-body-md text-on-surface">
                            {lines.map((line) => {
                              const eligible =
                                line.return_eligible && Number(line.returnable_quantity) > 0;
                              return (
                                <tr
                                  key={line.id}
                                  onClick={() => chooseLine(line.id)}
                                  className={
                                    eligible
                                      ? `transition-colors cursor-pointer ${
                                          String(line.id) === String(selectedLineId)
                                            ? "bg-secondary-fixed/20"
                                            : "hover:bg-surface-container-low"
                                        }`
                                      : "bg-surface-container-low/40 opacity-85"
                                  }
                                >
                                  <td className="py-4 px-4 text-center align-top pt-5">
                                    <input
                                      type="radio"
                                      name="selected_line_item"
                                      aria-label={`Select ${line.name}`}
                                      checked={String(line.id) === String(selectedLineId)}
                                      disabled={!eligible}
                                      onChange={() => chooseLine(line.id)}
                                      className="w-4 h-4 accent-secondary cursor-pointer"
                                    />
                                  </td>
                                  <td className="py-4 px-4">
                                    <div className="flex flex-col gap-1">
                                      <div className="flex items-center gap-2 flex-wrap">
                                        <span className="font-bold text-on-surface text-body-lg font-body-lg">
                                          {line.name}
                                        </span>
                                        {line.variant_name && (
                                          <span className="px-2 py-0.5 rounded bg-surface-container font-label-sm text-label-sm text-on-surface-variant font-semibold">
                                            {line.variant_name}
                                          </span>
                                        )}
                                      </div>
                                      <span className="font-body-sm text-body-sm text-on-surface-variant font-mono">
                                        SKU {line.sku}
                                      </span>
                                      {!eligible && line.return_eligibility_reason && (
                                        <span className="mt-1 text-body-sm text-body-sm text-on-surface-variant">
                                          {line.return_eligibility_reason}
                                        </span>
                                      )}
                                    </div>
                                  </td>
                                  <td className="py-4 px-4 text-center tabular-nums align-top pt-5">
                                    {unitLabel(line.quantity)}
                                  </td>
                                  <td className="py-4 px-4 text-center tabular-nums text-on-surface-variant align-top pt-5">
                                    {unitLabel(line.returned_quantity || 0)}
                                  </td>
                                  <td className="py-4 px-4 text-center align-top pt-5">
                                    <span
                                      className={`inline-flex items-center justify-center font-bold px-2.5 py-0.5 rounded-full text-label-sm font-label-sm ${
                                        eligible
                                          ? "bg-secondary-fixed text-on-secondary-fixed"
                                          : "bg-surface-container-highest text-on-surface-variant"
                                      }`}
                                    >
                                      {unitLabel(line.returnable_quantity || 0)}
                                    </span>
                                  </td>
                                  <td className="py-4 px-4 text-center align-top pt-4">
                                    <span
                                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full font-label-sm text-label-sm font-semibold ${
                                        eligible
                                          ? "bg-tertiary-fixed text-on-tertiary-fixed"
                                          : "bg-surface-container-highest text-on-surface-variant"
                                      }`}
                                    >
                                      <span className="material-symbols-outlined text-[14px]">
                                        {eligible ? "check_circle" : "block"}
                                      </span>
                                      {eligible ? "Eligible" : "Ineligible"}
                                    </span>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>

                      <div className="md:hidden flex flex-col gap-space-md p-space-md">
                        {lines.map((line) => {
                          const eligible =
                            line.return_eligible && Number(line.returnable_quantity) > 0;
                          return (
                            <div
                              key={line.id}
                              className={`rounded-xl p-space-md ${
                                eligible ? "bg-surface-container-lowest shadow-sm" : "bg-surface-container-low opacity-85"
                              }`}
                            >
                              <label className="flex items-start gap-space-sm cursor-pointer">
                                <input
                                  type="radio"
                                  name="selected_line_mobile"
                                  checked={String(line.id) === String(selectedLineId)}
                                  disabled={!eligible}
                                  onChange={() => chooseLine(line.id)}
                                  className="mt-0.5 w-5 h-5 accent-secondary"
                                />
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-start justify-between gap-2">
                                    <div>
                                      <span className="inline-block px-1.5 py-0.5 rounded bg-surface-container text-secondary font-label-sm text-label-sm font-semibold uppercase mb-1">
                                        {line.variant_name ? "Optical variant" : "Frame"}
                                      </span>
                                      <h2 className="font-label-md text-label-md text-on-surface font-bold leading-tight mb-0">
                                        {line.name}
                                      </h2>
                                    </div>
                                    <span
                                      className={`px-2 py-0.5 rounded-full font-label-sm text-label-sm font-semibold whitespace-nowrap ${
                                        eligible
                                          ? "bg-tertiary-fixed text-on-tertiary-fixed"
                                          : "bg-error-container text-on-error-container"
                                      }`}
                                    >
                                      {eligible ? "Eligible" : "Ineligible"}
                                    </span>
                                  </div>
                                  <p className="font-body-sm text-body-sm text-on-surface-variant mt-1 mb-0 font-mono">
                                    {line.sku}
                                  </p>
                                  <div className="mt-space-sm pt-space-sm bg-surface-container-low rounded-lg p-2.5 grid grid-cols-3 text-center gap-1">
                                    <div>
                                      <div className="font-label-sm text-label-sm text-on-surface-variant">Invoiced</div>
                                      <div className="font-label-md text-label-md text-on-surface font-bold mt-0.5">
                                        {line.quantity}
                                      </div>
                                    </div>
                                    <div>
                                      <div className="font-label-sm text-label-sm text-on-surface-variant">Returned</div>
                                      <div className="font-label-md text-label-md text-on-surface-variant font-medium mt-0.5">
                                        {line.returned_quantity || 0}
                                      </div>
                                    </div>
                                    <div>
                                      <div className="font-label-sm text-label-sm text-secondary font-semibold">Eligible</div>
                                      <div className="font-label-md text-label-md text-secondary font-bold mt-0.5">
                                        {line.returnable_quantity || 0}
                                      </div>
                                    </div>
                                  </div>
                                  {!eligible && line.return_eligibility_reason && (
                                    <p className="mt-space-sm text-body-sm text-body-sm text-on-surface-variant mb-0">
                                      {line.return_eligibility_reason}
                                    </p>
                                  )}
                                </div>
                              </label>
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    <form
                      id="return-form"
                      onSubmit={submitReturn}
                      noValidate
                      className="bg-surface-container-lowest rounded-xl shadow-sm p-space-md md:p-space-lg flex flex-col gap-6"
                    >
                      <div className="flex items-center justify-between pb-3 bg-surface-container-low -mx-space-md md:-mx-space-lg -mt-space-md md:-mt-space-lg px-space-md md:px-space-lg pt-4 rounded-t-xl gap-space-sm flex-wrap">
                        <div className="flex items-center gap-2">
                          <span className="material-symbols-outlined text-secondary text-[20px]">tune</span>
                          <h2 className="font-headline-md text-headline-md text-on-surface font-semibold mb-0">
                            Return Intake Configuration
                          </h2>
                        </div>
                        <span className="px-2.5 py-1 rounded bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm font-semibold">
                          {selectedLine ? `Line ${selectedLine.line_number || "selected"}` : "No line selected"}
                        </span>
                      </div>

                      <div className="flex flex-col gap-2">
                        <div className="flex items-center justify-between gap-space-sm flex-wrap">
                          <label className="font-label-md text-label-md font-semibold text-on-surface flex items-center gap-1.5 mb-0">
                            <span>Return Intake Quantity</span>
                            <span className="text-error font-bold">*</span>
                          </label>
                          <span className="font-label-sm text-label-sm text-on-surface-variant">
                            Max available: <strong className="text-on-surface">{unitLabel(maxQuantity)}</strong>
                          </span>
                        </div>
                        <div className="flex flex-col md:flex-row md:items-center gap-3">
                          <div
                            className={`inline-flex items-center rounded-lg p-1 w-full max-w-[220px] ${
                              quantityErrorMessage ? "bg-error-container/40" : "bg-surface-container-low"
                            }`}
                          >
                            <button
                              type="button"
                              onClick={() => stepQuantity(-1)}
                              className="w-9 h-9 rounded bg-surface-container-lowest flex items-center justify-center text-on-surface hover:bg-surface-container transition-colors shadow-sm"
                              aria-label="Decrease return quantity"
                            >
                              <span className="material-symbols-outlined text-[18px]">remove</span>
                            </button>
                            <input
                              aria-label="Return quantity"
                              className={`w-16 h-9 text-center bg-transparent font-headline-md text-headline-md font-bold outline-none ${
                                quantityErrorMessage ? "text-error" : "text-on-surface"
                              }`}
                              type="number"
                              min="1"
                              max={maxQuantity || 1}
                              value={quantity}
                              onChange={(event) => mutateForm({ quantity: event.target.value })}
                            />
                            <button
                              type="button"
                              onClick={() => stepQuantity(1)}
                              className="w-9 h-9 rounded bg-surface-container-lowest flex items-center justify-center text-on-surface hover:bg-surface-container transition-colors shadow-sm"
                              aria-label="Increase return quantity"
                            >
                              <span className="material-symbols-outlined text-[18px]">add</span>
                            </button>
                            <span
                              className={`font-label-sm text-label-sm font-semibold px-2 ${
                                quantityErrorMessage ? "text-error" : "text-on-surface-variant"
                              }`}
                            >
                              UNITS
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => mutateForm({ quantity: String(Math.max(1, maxQuantity)) })}
                            disabled={!maxQuantity}
                            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-surface-container text-on-surface hover:bg-surface-container-high transition-colors font-label-md text-label-md font-semibold"
                          >
                            <span className="material-symbols-outlined text-[16px] text-secondary">restart_alt</span>
                            Set to Max ({unitLabel(maxQuantity)})
                          </button>
                        </div>
                        {quantityErrorMessage && (
                          <div role="alert" className="flex items-start gap-2.5 p-3 rounded-lg bg-error-container text-on-error-container mt-1">
                            <span className="material-symbols-outlined text-error text-[20px] shrink-0 mt-0.5">warning</span>
                            <div className="flex flex-col gap-0.5">
                              <span className="font-label-md text-label-md font-bold">Quantity check failed</span>
                              <p className="font-body-sm text-body-sm leading-normal mb-0">{quantityErrorMessage}</p>
                            </div>
                          </div>
                        )}
                      </div>

                      <div className="flex flex-col gap-2">
                        <label
                          htmlFor="return-reason"
                          className="font-label-md text-label-md font-semibold text-on-surface flex items-center gap-1 mb-0"
                        >
                          <span>Primary Return Reason</span>
                          <span className="text-error font-bold">*</span>
                        </label>
                        <select
                          id="return-reason"
                          className="w-full h-11 pl-3.5 pr-10 bg-surface-container-low rounded-lg font-body-md text-body-md text-on-surface outline-none focus:bg-surface-container transition-colors appearance-none cursor-pointer"
                          value={reason}
                          onChange={(event) => mutateForm({ reason: event.target.value })}
                        >
                          {RETURN_REASONS.map((item) => (
                            <option key={item.value} value={item.value}>
                              {item.label} — {item.hint}
                            </option>
                          ))}
                        </select>
                        {fieldErrors.reason && (
                          <p className="font-body-sm text-body-sm text-error mb-0">{fieldErrors.reason}</p>
                        )}
                      </div>

                      <div className="flex flex-col gap-2.5">
                        <div className="flex items-center justify-between gap-space-sm flex-wrap">
                          <label className="font-label-md text-label-md font-semibold text-on-surface flex items-center gap-1 mb-0">
                            <span>Physical Item Condition</span>
                            <span className="text-error font-bold">*</span>
                          </label>
                          <span className="font-label-sm text-label-sm text-on-surface-variant font-normal">
                            Physical check before ledger commit
                          </span>
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                          {RETURN_CONDITIONS.map((item) => {
                            const active = condition === item.value;
                            const effect = returnStockEffect(quantity, item.value);
                            return (
                              <label
                                key={item.value}
                                className={`relative flex items-start gap-3.5 p-4 rounded-xl cursor-pointer transition-all ${
                                  active
                                    ? "bg-secondary-fixed/20 shadow-sm"
                                    : "bg-surface-container-low hover:bg-surface-container transition-colors"
                                }`}
                              >
                                <input
                                  type="radio"
                                  name="item_condition"
                                  value={item.value}
                                  checked={active}
                                  onChange={() => mutateForm({ condition: item.value })}
                                  className="mt-1 w-4 h-4 text-secondary accent-secondary cursor-pointer"
                                />
                                <div className="flex flex-col gap-1">
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="font-body-md text-body-md font-bold text-on-surface">
                                      {item.label}
                                    </span>
                                    <span
                                      className={`px-2 py-0.5 rounded-full font-label-sm text-label-sm font-semibold ${
                                        item.value === "resellable"
                                          ? "bg-tertiary-fixed text-on-tertiary-fixed"
                                          : "bg-surface-container-highest text-on-surface-variant"
                                      }`}
                                    >
                                      {item.badge}
                                    </span>
                                  </div>
                                  <p className="font-body-sm text-body-sm text-on-surface-variant leading-relaxed mb-0">
                                    {item.value === "resellable"
                                      ? `Restores ${signedUnits(effect.delta)} sellable units at ${invoice.branch?.code}.`
                                      : "Routes to quarantine / vendor return; sellable stock unchanged."}
                                  </p>
                                  <div
                                    className={`flex items-center gap-1.5 font-label-sm text-label-sm font-semibold mt-1 ${
                                      item.value === "resellable" ? "text-secondary" : "text-on-surface-variant"
                                    }`}
                                  >
                                    <span className="material-symbols-outlined text-[16px]">{item.icon}</span>
                                    {item.value === "resellable" ? "Immediate restock" : "No sellable movement"}
                                  </div>
                                </div>
                              </label>
                            );
                          })}
                        </div>
                        {fieldErrors.condition && (
                          <p className="font-body-sm text-body-sm text-error mb-0">{fieldErrors.condition}</p>
                        )}
                      </div>

                      <div className="flex flex-col gap-2">
                        <label
                          htmlFor="return-reference"
                          className="font-label-md text-label-md font-semibold text-on-surface mb-0"
                        >
                          Return reference <span className="font-body-sm text-body-sm font-normal text-on-surface-variant">(optional)</span>
                        </label>
                        <input
                          id="return-reference"
                          className="w-full h-11 px-3.5 bg-surface-container-low rounded-lg font-body-md text-body-md text-on-surface outline-none focus:bg-surface-container"
                          placeholder="e.g. RET-2026-0001"
                          maxLength={120}
                          value={reference}
                          onChange={(event) => mutateForm({ reference: event.target.value })}
                        />
                        {fieldErrors.reference && (
                          <p className="font-body-sm text-body-sm text-error mb-0">{fieldErrors.reference}</p>
                        )}
                      </div>

                      <div className="flex flex-col gap-2">
                        <label
                          htmlFor="return-notes"
                          className="font-label-md text-label-md font-semibold text-on-surface mb-0"
                        >
                          Customer &amp; Optician Inspection Notes
                        </label>
                        <textarea
                          id="return-notes"
                          className="w-full p-3.5 bg-surface-container-low rounded-lg font-body-md text-body-md text-on-surface outline-none focus:bg-surface-container transition-colors resize-none leading-relaxed"
                          rows="3"
                          maxLength={500}
                          placeholder="Record condition, seal check, fit issue, and inspection outcome…"
                          value={note}
                          onChange={(event) => mutateForm({ note: event.target.value })}
                        />
                        <div className="flex items-center justify-between text-on-surface-variant font-body-sm text-body-sm">
                          <span>Recorded by {user?.full_name || user?.email || "active user"}</span>
                          <span>{note.length} / 500</span>
                        </div>
                        {fieldErrors.note && (
                          <p className="font-body-sm text-body-sm text-error mb-0">{fieldErrors.note}</p>
                        )}
                      </div>

                      {submitError && (
                        <div role="alert" className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                          {submitError}
                        </div>
                      )}
                      {submission && (
                        <div className="p-space-md rounded-lg bg-surface-container flex flex-col gap-space-sm" aria-live="polite">
                          <div className="flex items-center gap-space-xs font-label-md text-label-md font-semibold text-on-surface">
                            <span className="material-symbols-outlined text-[18px] text-secondary">
                              {uncertain ? "error_outline" : "check_circle"}
                            </span>
                            {uncertain
                              ? "Submission status uncertain — retry with the same key."
                              : "Return recorded."}
                          </div>
                          <p className="font-body-sm text-body-sm text-on-surface-variant mb-0 overflow-wrap-anywhere">
                            Retry UUID <span className="font-mono text-on-surface">{submission.key}</span>
                          </p>
                          <div className="flex flex-wrap gap-space-sm">
                            {uncertain && (
                              <button
                                type="button"
                                onClick={retrySameReturn}
                                disabled={submitting}
                                className="px-space-md py-1.5 rounded-lg bg-secondary text-on-secondary font-label-sm text-label-sm font-semibold"
                              >
                                Retry same return
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={startDifferentReturn}
                              className="px-space-md py-1.5 rounded-lg bg-surface-container-lowest text-secondary font-label-sm text-label-sm font-semibold"
                            >
                              Start a new return
                            </button>
                          </div>
                        </div>
                      )}
                    </form>
                  </div>

                  <div className="xl:col-span-4 flex flex-col gap-6">
                    <div className="bg-surface-container-lowest rounded-xl shadow-sm p-space-lg flex flex-col gap-5">
                      <div className="flex items-center justify-between pb-3 bg-surface-container-low -mx-space-lg -mt-space-lg px-space-lg pt-4 rounded-t-xl gap-space-sm">
                        <div className="flex items-center gap-2">
                          <span className="material-symbols-outlined text-secondary text-[20px]">sync_saved_locally</span>
                          <h3 className="font-headline-md text-headline-md text-on-surface font-semibold mb-0">
                            Live Stock Effect Preview
                          </h3>
                        </div>
                        <span className="inline-flex items-center gap-1 font-label-sm text-label-sm text-secondary font-bold">
                          <span className="w-2 h-2 rounded-full bg-secondary animate-pulse" />
                          Simulated
                        </span>
                      </div>
                      <div className="flex flex-col gap-2 p-3.5 bg-surface-container-low rounded-lg">
                        <div className="flex items-center justify-between gap-space-sm">
                          <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider font-semibold">
                            Destination Branch
                          </span>
                          <span className="font-label-sm text-label-sm text-secondary font-semibold">
                            {invoice.branch?.code}
                          </span>
                        </div>
                        <span className="font-body-md text-body-md font-bold text-on-surface">
                          {invoice.branch?.name}
                        </span>
                        <span className="font-body-sm text-body-sm text-on-surface-variant font-mono">
                          SKU {selectedLine?.sku || "—"}
                        </span>
                      </div>
                      <div className="grid grid-cols-3 gap-2 text-center py-2">
                        <div className="flex flex-col p-2.5 rounded-lg bg-surface-container-low">
                          <span className="font-label-sm text-label-sm text-on-surface-variant font-medium">Current</span>
                          <span className="font-numeric-stat text-numeric-stat font-bold text-on-surface mt-1 tabular-nums">
                            {currentStock === null ? "—" : currentStock}
                          </span>
                          <span className="text-[11px] text-on-surface-variant">units sellable</span>
                        </div>
                        <div className="flex flex-col p-2.5 rounded-lg bg-secondary-fixed/40">
                          <span className="font-label-sm text-label-sm text-on-secondary-fixed font-semibold">Adjustment</span>
                          <span
                            className={`font-numeric-stat text-numeric-stat font-bold mt-1 tabular-nums ${
                              stockEffect.delta > 0 ? "text-secondary" : "text-on-surface-variant"
                            }`}
                          >
                            {signedUnits(stockEffect.delta)}
                          </span>
                          <span className="text-[11px] text-on-secondary-fixed font-medium">
                            {stockEffect.label}
                          </span>
                        </div>
                        <div className="flex flex-col p-2.5 rounded-lg bg-tertiary-fixed/30">
                          <span className="font-label-sm text-label-sm text-on-tertiary-fixed font-semibold">Projected</span>
                          <span className="font-numeric-stat text-numeric-stat font-bold text-on-tertiary-fixed mt-1 tabular-nums">
                            {projectedStock === null ? "—" : projectedStock}
                          </span>
                          <span className="text-[11px] text-on-tertiary-fixed font-medium">units post-save</span>
                        </div>
                      </div>
                      <div
                        className={`p-3 rounded-lg flex items-start gap-2.5 ${
                          condition === "resellable" ? "bg-surface-container" : "bg-surface-container-high"
                        }`}
                      >
                        <span
                          className={`material-symbols-outlined text-[18px] shrink-0 mt-0.5 ${
                            condition === "resellable" ? "text-secondary" : "text-outline"
                          }`}
                        >
                          {condition === "resellable" ? "info" : "report_problem"}
                        </span>
                        <p className="font-body-sm text-body-sm text-on-surface-variant leading-relaxed mb-0">
                          {condition === "resellable"
                            ? `Because the condition is Resellable, ${unitLabel(stockEffect.delta)} will be restored to sellable inventory on the original sale branch.`
                            : "Non-resellable units route to quarantine / RTV escrow. Sellable stock will not change."}
                        </p>
                      </div>
                    </div>

                    <div className="bg-surface-container-lowest rounded-xl shadow-sm p-space-lg flex flex-col gap-3">
                      <div className="flex items-center gap-2">
                        <span className="material-symbols-outlined text-on-surface-variant text-[20px]">format_image_left</span>
                        <h4 className="font-label-md text-label-md font-bold text-on-surface uppercase tracking-wider mb-0">
                          Store Policy Guardrails
                        </h4>
                      </div>
                      <ul className="flex flex-col gap-2 font-body-sm text-body-sm text-on-surface-variant mb-0 pl-5 list-disc">
                        <li>In-stock lines become eligible once the invoice is finalized.</li>
                        <li>Externally sourced lines require confirmed delivery before return.</li>
                        <li>Cumulative returns cannot exceed the invoiced quantity.</li>
                        <li>Refunds and credit notes remain in the POS settlement console.</li>
                      </ul>
                    </div>
                  </div>
                </div>

                <div className="sticky bottom-16 md:static mt-8 pt-4 pb-2 bg-surface/95 md:bg-surface-container-lowest backdrop-blur-md md:backdrop-blur-none rounded-xl shadow-md p-space-lg flex flex-col sm:flex-row items-center justify-between gap-4 z-30">
                  <div className="flex items-center gap-3">
                    <div
                      className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 ${
                        quantityValid && selectedLine
                          ? "bg-tertiary-fixed text-on-tertiary-fixed"
                          : "bg-error-container text-on-error-container"
                      }`}
                    >
                      <span className="material-symbols-outlined text-[18px]">
                        {quantityValid && selectedLine ? "check_circle" : "lock"}
                      </span>
                    </div>
                    <div className="flex flex-col">
                      <span className="font-label-md text-label-md font-bold text-on-surface mb-0">
                        {quantityValid && selectedLine
                          ? "Ready for submission"
                          : "Submission locked — resolve validation"}
                      </span>
                      <span className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                        {quantityValid && selectedLine
                          ? "Inventory ledger updates immediately on confirmation."
                          : "Select an eligible line and a valid return quantity."}
                      </span>
                    </div>
                  </div>
                  <div className="flex items-center gap-3 w-full sm:w-auto justify-end">
                    <button
                      type="button"
                      onClick={() => navigate(invoiceHref)}
                      className="px-5 py-2.5 rounded-lg bg-surface-container text-on-surface hover:bg-surface-container-high transition-colors font-body-md text-body-md font-semibold text-center"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      form="return-form"
                      disabled={!canSubmit}
                      className="px-6 py-2.5 rounded-lg bg-primary text-on-primary font-body-md text-body-md font-semibold flex items-center gap-2 transition-all"
                    >
                      <span className="material-symbols-outlined text-[18px]">inventory_2</span>
                      {submitting ? "Recording…" : "Record Return"}
                    </button>
                  </div>
                </div>
              </>
            ) : null}
          </div>
        </main>
      </div>
    </AppShell>
  );
}
