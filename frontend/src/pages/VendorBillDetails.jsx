import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  VendorAlert,
  VendorBadge,
  VendorEmptyState,
  VendorField,
  VendorHeading,
  VendorIcon,
  VendorLoading,
  VendorSectionCard,
  VendorStatCard,
  VendorTableHead,
  VendorTh,
  vendorInputClass,
} from "../components/VendorPurchaseUI";
import {
  PAYMENT_METHODS,
  canVendorWrite,
  clearRetryUuid,
  formatApiError,
  formatCurrency,
  formatDate,
  formatDateTime,
  getRetryUuid,
  handleUnauthorized,
  newRetryUuid,
  classifySupplierReturnError,
  paymentMethodLabel,
  persistRetryUuid,
  settlementStatusLabel,
  SUPPLIER_RETURN_REASONS,
  supplierReturnCreditLabel,
  supplierReturnReasonLabel,
} from "../vendorPurchaseHelpers";

function emptyPayment() {
  return { amount: "", method: "cash", reference: "" };
}

function SupplierReturnForm({ billId, lines, onPost }) {
  const retryKey = `vendor-return-${billId}`;
  const [selections, setSelections] = useState({});
  const [reason, setReason] = useState("defective");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [retry, setRetry] = useState(() => getRetryUuid(retryKey));
  const [error, setError] = useState("");
  const [errorMeta, setErrorMeta] = useState(
    classifySupplierReturnError("", false),
  );
  const [conflict, setConflict] = useState(false);
  const [lastSubmission, setLastSubmission] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setSelections((current) => {
      const next = {};
      lines.forEach((line) => {
        next[line.id] = current[line.id] || { selected: false, quantity: "" };
      });
      return next;
    });
  }, [lines]);

  const selectedLines = lines.filter((line) => selections[line.id]?.selected);

  function updateLine(lineId, patch) {
    setSelections((current) => ({
      ...current,
      [lineId]: { ...(current[lineId] || {}), ...patch },
    }));
  }

  function useFreshRetry() {
    setRetry(persistRetryUuid(retryKey, newRetryUuid()));
    setError("");
    setConflict(false);
    setLastSubmission(null);
  }

  function reportError(message, isConflict = false) {
    setError(message);
    setConflict(isConflict);
    setErrorMeta(classifySupplierReturnError(message, isConflict));
  }

  async function submit(payload) {
    setSubmitting(true);
    setError("");
    setConflict(false);
    try {
      await onPost(payload);
      clearRetryUuid(retryKey);
      setSelections({});
      setReference("");
      setNote("");
      setRetry(getRetryUuid(retryKey));
      setLastSubmission(null);
    } catch (err) {
      if (err?.response?.status === 401) return;
      reportError(
        formatApiError(err, "Unable to create this supplier return."),
        err?.response?.status === 409,
      );
      setLastSubmission(
        !err.response || err.response.status >= 500 || err.response.status === 408
          ? payload
          : null,
      );
    } finally {
      setSubmitting(false);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    if (submitting || lines.length === 0) return;
    if (selectedLines.length === 0) {
      reportError("Select at least one received bill line to return.");
      return;
    }
    const payloadLines = [];
    for (const line of selectedLines) {
      const raw = String(selections[line.id]?.quantity ?? "").trim();
      if (!raw) {
        reportError(`Enter a return quantity for ${line.item_label || line.product_name}.`);
        return;
      }
      const quantity = Number(raw);
      if (!Number.isInteger(quantity) || quantity < 1) {
        reportError(`Enter a whole return quantity of at least 1 for ${line.item_label}.`);
        return;
      }
      if (quantity > line.returnable_quantity) {
        reportError(
          `Only ${line.returnable_quantity} of ${line.quantity} units remain to return on ${line.item_label}.`,
        );
        return;
      }
      payloadLines.push({ bill_line: line.id, quantity });
    }
    submit({
      reason,
      reference: reference.trim(),
      note: note.trim(),
      lines: payloadLines,
      retry_uuid: retry,
    });
  }

  return (
    <form className="flex flex-col gap-space-md" onSubmit={handleSubmit} noValidate>
      <div className="flex flex-col gap-space-sm">
        {lines.map((line, index) => {
          const selection = selections[line.id] || {};
          return (
            <div
              key={line.id}
              className={`p-space-sm rounded-lg flex flex-col gap-space-sm ${
                selection.selected ? "bg-secondary-fixed/50" : "bg-surface-container-low"
              }`}
            >
              <label className="flex items-start gap-space-sm cursor-pointer">
                <input
                  type="checkbox"
                  className="mt-0.5 shrink-0"
                  checked={Boolean(selection.selected)}
                  onChange={(event) =>
                    updateLine(line.id, { selected: event.target.checked })
                  }
                  aria-label={`Select return line ${line.line_number || index + 1}`}
                />
                <span className="flex flex-col min-w-0">
                  <span className="font-label-md text-label-md font-semibold text-on-surface">
                    {line.product_name}
                  </span>
                  <span className="font-body-sm text-body-sm text-on-surface-variant truncate">
                    {line.item_label || "Standard item"}
                  </span>
                  <span className="flex flex-wrap items-center gap-space-xs mt-0.5">
                    <VendorBadge tone="success" icon="check_circle">
                      Received
                    </VendorBadge>
                    <VendorBadge tone="secondary">
                      {line.returnable_quantity} returnable
                    </VendorBadge>
                  </span>
                </span>
              </label>
              {selection.selected && (
                <VendorField
                  label="Return quantity"
                  hint={`Remaining after previous returns: ${line.returnable_quantity}`}
                >
                  <input
                    type="number"
                    min="1"
                    max={line.returnable_quantity}
                    step="1"
                    className={vendorInputClass}
                    placeholder={`1–${line.returnable_quantity}`}
                    value={selection.quantity}
                    onChange={(event) =>
                      updateLine(line.id, { quantity: event.target.value })
                    }
                    aria-label={`Return quantity for ${line.item_label || line.product_name}`}
                  />
                </VendorField>
              )}
            </div>
          );
        })}
      </div>

      <VendorField label="Return reason" required>
        <select
          className={`${vendorInputClass} cursor-pointer`}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          aria-label="Return reason"
        >
          {SUPPLIER_RETURN_REASONS.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
      </VendorField>
      <VendorField label="Reference" hint="Optional RTV, voucher, or supplier acknowledgement">
        <input
          className={vendorInputClass}
          placeholder="e.g. RTV-1001"
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          aria-label="Return reference"
        />
      </VendorField>
      <VendorField label="Note" hint="Optional audit detail">
        <textarea
          rows={2}
          className={`${vendorInputClass} h-auto py-space-sm resize-y`}
          placeholder="Condition observed before return"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          aria-label="Return note"
        />
      </VendorField>

      {error && (
        <VendorAlert tone={errorMeta.tone} icon={errorMeta.icon} title={errorMeta.title}>
          {error}
          {conflict && (
            <button type="button" className="ml-space-sm underline font-semibold" onClick={useFreshRetry}>
              Use a new retry ID
            </button>
          )}
          {lastSubmission && !conflict && (
            <button
              type="button"
              className="ml-space-sm underline font-semibold"
              onClick={() => submit(lastSubmission)}
            >
              Retry the same return
            </button>
          )}
        </VendorAlert>
      )}

      <button
        type="submit"
        disabled={submitting || selectedLines.length === 0}
        className="h-10 rounded-lg bg-primary text-on-primary font-label-md text-label-md shadow-md hover:bg-primary-container"
        aria-label="Create supplier return"
      >
        {submitting ? "Posting return…" : "Create supplier return"}
      </button>
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        Posting deducts stock immediately. Credit stays pending until it is confirmed separately.
      </p>
    </form>
  );
}

function CreditConfirmationForm({ billId, returnItem, onPost }) {
  const retryKey = `vendor-credit-${billId}-${returnItem.id}`;
  const [reference, setReference] = useState("");
  const [retry, setRetry] = useState(() => getRetryUuid(retryKey));
  const [error, setError] = useState("");
  const [errorMeta, setErrorMeta] = useState(
    classifySupplierReturnError("", false),
  );
  const [conflict, setConflict] = useState(false);
  const [lastSubmission, setLastSubmission] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  function useFreshRetry() {
    setRetry(persistRetryUuid(retryKey, newRetryUuid()));
    setError("");
    setConflict(false);
    setLastSubmission(null);
  }

  async function submit(payload) {
    setSubmitting(true);
    setError("");
    setConflict(false);
    try {
      await onPost(payload);
      clearRetryUuid(retryKey);
      setReference("");
      setRetry(getRetryUuid(retryKey));
      setLastSubmission(null);
    } catch (err) {
      if (err?.response?.status === 401) return;
      const message = formatApiError(err, "Unable to confirm this credit.");
      setError(message);
      setConflict(err?.response?.status === 409);
      setErrorMeta(classifySupplierReturnError(message, err?.response?.status === 409));
      setLastSubmission(
        !err.response || err.response.status >= 500 || err.response.status === 408
          ? payload
          : null,
      );
    } finally {
      setSubmitting(false);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;
    submit({ reference: reference.trim(), retry_uuid: retry });
  }

  return (
    <form
      className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-space-sm"
      onSubmit={handleSubmit}
    >
      <div className="flex items-center justify-between gap-space-xs">
        <span className="font-label-md text-label-md font-semibold text-on-surface">
          {returnItem.return_number}
        </span>
        <VendorBadge tone="secondary">{formatCurrency(returnItem.credit_amount)}</VendorBadge>
      </div>
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        {supplierReturnReasonLabel(returnItem.reason)} · {formatDateTime(returnItem.created_at)}
      </p>
      <VendorField label="Credit reference" hint="Optional; defaults to the return reference">
        <input
          className={vendorInputClass}
          placeholder="e.g. SR-CREDIT-1001"
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          aria-label={`Credit reference for ${returnItem.return_number}`}
        />
      </VendorField>
      {error && (
        <VendorAlert tone={errorMeta.tone} icon={errorMeta.icon} title={errorMeta.title}>
          {error}
          {conflict && (
            <button type="button" className="ml-space-sm underline font-semibold" onClick={useFreshRetry}>
              Use a new retry ID
            </button>
          )}
          {lastSubmission && !conflict && (
            <button
              type="button"
              className="ml-space-sm underline font-semibold"
              onClick={() => submit(lastSubmission)}
            >
              Retry the same confirmation
            </button>
          )}
        </VendorAlert>
      )}
      <button
        type="submit"
        disabled={submitting}
        className="h-9 rounded-lg bg-secondary text-on-secondary font-label-sm text-label-sm shadow-sm hover:bg-on-secondary-container"
        aria-label={`Confirm credit for ${returnItem.return_number}`}
      >
        {submitting ? "Confirming…" : "Confirm credit"}
      </button>
    </form>
  );
}

export default function VendorBillDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const user = useMemo(() => getStoredUser(), []);
  const canWrite = canVendorWrite(user);

  const [bill, setBill] = useState(null);
  const [suppliers, setSuppliers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(location.state?.notice || "");
  const [reloadKey, setReloadKey] = useState(0);

  const [receiptOpen, setReceiptOpen] = useState(false);
  const [receiving, setReceiving] = useState(false);
  const [receiptError, setReceiptError] = useState("");
  const [receiptConflict, setReceiptConflict] = useState(false);
  const [receiptRetry, setReceiptRetry] = useState(() => getRetryUuid(`vendor-receipt-${id}`));
  const [lastReceiptSubmission, setLastReceiptSubmission] = useState(null);

  const [payment, setPayment] = useState(emptyPayment);
  const [paying, setPaying] = useState(false);
  const [paymentError, setPaymentError] = useState("");
  const [paymentConflict, setPaymentConflict] = useState(false);
  const [paymentRetry, setPaymentRetry] = useState(() => getRetryUuid(`vendor-payment-${id}`));
  const [lastPaymentSubmission, setLastPaymentSubmission] = useState(null);

  const loadBill = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const { data } = await api.get(`/vendor-bills/${id}/`);
      setBill(data);
      setPayment((current) => ({
        ...current,
        amount: current.amount || String(data.outstanding_amount || "0.00"),
      }));
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setError(formatApiError(err, "Unable to load this vendor bill."));
    } finally {
      setLoading(false);
    }
  }, [id, navigate]);

  useEffect(() => {
    loadBill();
  }, [loadBill, reloadKey]);

  useEffect(() => {
    let active = true;
    api
      .get("/suppliers/")
      .then(({ data }) => {
        if (active) setSuppliers(Array.isArray(data) ? data : []);
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
      });
    return () => {
      active = false;
    };
  }, [navigate]);

  const supplier = useMemo(
    () => suppliers.find((item) => String(item.id) === String(bill?.supplier)) || null,
    [bill?.supplier, suppliers],
  );

  const outstanding = Number(bill?.outstanding_amount || 0);
  const canPay = canWrite && outstanding > 0 && !paying;
  const canReceive = canWrite && bill && !bill.received && !receiving;
  const returnableLines = useMemo(
    () =>
      (bill?.lines || []).filter(
        (line) => line.received && Number(line.returnable_quantity || 0) > 0,
      ),
    [bill],
  );
  const supplierReturns = bill?.supplier_returns || [];
  const pendingCredits = supplierReturns.filter(
    (item) => item.credit_status === "pending",
  );
  const returnSummary = bill?.supplier_return_summary || {
    return_count: 0,
    pending_credit_amount: "0.00",
    confirmed_credit_amount: "0.00",
    applied_credit_amount: "0.00",
    unapplied_credit_amount: "0.00",
  };

  function refresh() {
    setReloadKey((key) => key + 1);
  }

  async function postPayment(payload) {
    setPaying(true);
    setPaymentError("");
    setPaymentConflict(false);
    try {
      const { data } = await api.post(`/vendor-bills/${id}/payments/`, payload);
      clearRetryUuid(`vendor-payment-${id}`);
      setBill(data);
      setPayment({
        amount: String(data.outstanding_amount || "0.00"),
        method: payment.method,
        reference: "",
      });
      setPaymentRetry(getRetryUuid(`vendor-payment-${id}`));
      setLastPaymentSubmission(null);
      setNotice(
        data.replayed
          ? "This payment was already recorded by the submitted retry ID."
          : `Payment of ${formatCurrency(payload.amount)} recorded.`,
      );
    } catch (err) {
      const status = err?.response?.status;
      if (handleUnauthorized(err, navigate)) return;
      setPaymentError(formatApiError(err, "Unable to record this payment."));
      setPaymentConflict(status === 409);
      setLastPaymentSubmission(
        !err.response || status >= 500 || status === 408 ? payload : null,
      );
    } finally {
      setPaying(false);
    }
  }

  function handlePayment(event) {
    event.preventDefault();
    if (!canPay || !payment.amount) return;
    postPayment({
      amount: String(payment.amount),
      method: payment.method,
      reference: payment.reference.trim(),
      retry_uuid: paymentRetry,
    });
  }

  function retryPayment() {
    if (!lastPaymentSubmission || paying) return;
    postPayment(lastPaymentSubmission);
  }

  function freshPayment() {
    const fresh = newRetryUuid();
    setPaymentRetry(persistRetryUuid(`vendor-payment-${id}`, fresh));
    setPaymentError("");
    setPaymentConflict(false);
    setLastPaymentSubmission(null);
  }

  async function postReceipt(payload) {
    setReceiving(true);
    setReceiptError("");
    setReceiptConflict(false);
    try {
      const { data } = await api.post(`/vendor-bills/${id}/receive/`, payload);
      clearRetryUuid(`vendor-receipt-${id}`);
      setBill(data);
      setReceiptRetry(getRetryUuid(`vendor-receipt-${id}`));
      setLastReceiptSubmission(null);
      setReceiptOpen(false);
      setNotice(
        data.replayed
          ? "This bill was already received; stock was not changed again."
          : "Bill received. Stock increased by the exact billed quantities.",
      );
    } catch (err) {
      const status = err?.response?.status;
      if (handleUnauthorized(err, navigate)) return;
      setReceiptError(formatApiError(err, "Unable to receive this bill."));
      setReceiptConflict(status === 409);
      setLastReceiptSubmission(
        !err.response || status >= 500 || status === 408 ? payload : null,
      );
    } finally {
      setReceiving(false);
    }
  }

  function handleReceipt(event) {
    event.preventDefault();
    if (!canReceive) return;
    postReceipt({ retry_uuid: receiptRetry });
  }

  function retryReceipt() {
    if (!lastReceiptSubmission || receiving) return;
    postReceipt(lastReceiptSubmission);
  }

  function freshReceipt() {
    const fresh = newRetryUuid();
    setReceiptRetry(persistRetryUuid(`vendor-receipt-${id}`, fresh));
    setReceiptError("");
    setReceiptConflict(false);
    setLastReceiptSubmission(null);
  }

  async function postSupplierReturn(payload) {
    try {
      const { data } = await api.post(
        `/vendor-bills/${id}/supplier-returns/`,
        payload,
      );
      setBill(data);
      setNotice(
        data.replayed
          ? "This supplier return was already posted by the submitted retry ID."
          : `Supplier return posted. ${formatCurrency(
              data.supplier_return?.credit_amount || "0.00",
            )} credit is pending confirmation.`,
      );
      return data;
    } catch (err) {
      handleUnauthorized(err, navigate);
      throw err;
    }
  }

  async function postSupplierCredit(returnId, payload) {
    try {
      const { data } = await api.post(
        `/vendor-bills/${id}/supplier-returns/${returnId}/credit/`,
        payload,
      );
      setBill(data);
      setNotice(
        data.replayed
          ? "This credit was already confirmed by the submitted retry ID."
          : `Credit confirmed: ${formatCurrency(
              data.credit?.applied_amount || "0.00",
            )} applied · ${formatCurrency(
              data.credit?.unapplied_amount || "0.00",
            )} unapplied.`,
      );
      return data;
    } catch (err) {
      handleUnauthorized(err, navigate);
      throw err;
    }
  }

  const breadcrumb = [
    { label: "Procurement" },
    { label: "Vendor Bills", to: "/vendor-bills" },
    { label: bill?.bill_number || `Bill ${id}`, current: true },
  ];

  if (loading) {
    return (
      <AppShell contentClassName="app-content-vendor">
        <div className="pos-page vendor-page">
          <div className="vendor-container">
            <VendorHeading breadcrumb={breadcrumb} title="Vendor bill" />
            <VendorLoading label="Loading bill ledger…" />
          </div>
        </div>
      </AppShell>
    );
  }

  if (error || !bill) {
    return (
      <AppShell contentClassName="app-content-vendor">
        <div className="pos-page vendor-page">
          <div className="vendor-container">
            <VendorHeading breadcrumb={breadcrumb} title="Vendor bill" />
            <VendorAlert tone="error" icon="error" title="Bill unavailable">
              {error || "Vendor bill not found."}
            </VendorAlert>
            <Link
              to="/vendor-bills"
              className="h-9 px-space-md rounded-lg bg-secondary text-on-secondary font-label-md text-label-md inline-flex items-center gap-1"
            >
              <VendorIcon name="arrow_back" className="text-[16px]" />
              Back to bills
            </Link>
          </div>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell contentClassName="app-content-vendor">
      <div className="pos-page vendor-page">
        <div className="vendor-container">
          <VendorHeading
            breadcrumb={breadcrumb}
            eyebrow={`${bill.branch_code} · ${bill.branch_name}`}
            title={`${bill.supplier_name} · ${bill.bill_number}`}
            badge={
              <div className="flex flex-wrap items-center gap-space-xs">
                <VendorBadge icon="receipt_long">{bill.supplier_invoice_ref}</VendorBadge>
                <VendorBadge
                  tone={bill.settlement_status === "paid" ? "success" : bill.settlement_status === "unpaid" ? "danger" : "dark"}
                >
                  {settlementStatusLabel(bill.settlement_status)}
                </VendorBadge>
              </div>
            }
            description={`Bill dated ${formatDate(bill.bill_date)} · ${bill.item_count} line items · created by ${bill.created_by_email || "—"}`}
            actions={
              <>
                <Link
                  to="/vendor-bills"
                  className="inline-flex items-center gap-space-xs h-9 px-space-md rounded-lg bg-surface-container-lowest text-on-surface shadow-sm hover:bg-surface-container-low font-label-md text-label-md"
                >
                  <VendorIcon name="arrow_back" />
                  Back to ledger
                </Link>
                {canReceive && (
                  <button
                    type="button"
                    onClick={() => setReceiptOpen(true)}
                    className="inline-flex items-center gap-space-xs h-9 px-space-md rounded-lg bg-secondary text-on-secondary hover:bg-primary-container font-label-md text-label-md shadow-md"
                  >
                    <VendorIcon name="move_to_inbox" />
                    Receive bill
                  </button>
                )}
              </>
            }
          />

          {notice && (
            <VendorAlert tone="notice" icon="check_circle" title="Ledger updated">
              {notice}
              <button
                type="button"
                className="ml-space-sm underline font-semibold"
                onClick={() => setNotice("")}
              >
                Dismiss
              </button>
            </VendorAlert>
          )}

          {!bill.received && canWrite && (
            <VendorAlert tone="guard" icon="policy" title="Critical inventory rule">
              This bill is recorded but stock is unchanged. Open goods receipt only after the
              physical consignment is verified; receiving posts the full billed quantity once.
            </VendorAlert>
          )}
          {!bill.received && !canWrite && (
            <VendorAlert tone="notice" icon="lock" title="Read-only view">
              Stock receipt and payment actions require a shop manager assignment.
            </VendorAlert>
          )}
          {bill.received && (
            <VendorAlert tone="notice" icon="verified" title="Goods received">
              Received {formatDateTime(bill.received_at)}. Stock has been posted for every bill line;
              repeating receipt is idempotent.
            </VendorAlert>
          )}

          <section
            className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-space-md mb-space-lg"
            aria-label="Bill totals"
          >
            <VendorStatCard
              label="Bill total"
              value={formatCurrency(bill.total_amount)}
              hint="Quantity × unit cost"
              icon="receipt_long"
            />
            <VendorStatCard
              label="Paid amount"
              value={formatCurrency(bill.paid_amount)}
              hint={`${bill.payments.length} settlement${bill.payments.length === 1 ? "" : "s"}`}
              icon="payments"
              tone="soft"
            />
            <VendorStatCard
              label="Outstanding balance"
              value={formatCurrency(bill.outstanding_amount)}
              hint={settlementStatusLabel(bill.settlement_status)}
              icon="pending_actions"
              tone={outstanding > 0 ? "danger" : "success"}
            />
            <VendorStatCard
              label="Receipt status"
              value={bill.received ? "Received" : "Pending"}
              unit={`${bill.item_count} lines`}
              hint={bill.received ? formatDate(bill.received_at?.slice(0, 10)) : "No stock posted"}
              icon={bill.received ? "check_circle" : "inventory"}
              tone={bill.received ? "success" : "dark"}
            />
          </section>

          <div className="grid grid-cols-1 xl:grid-cols-12 gap-space-lg items-start mb-space-lg">
            <div className="xl:col-span-8 flex flex-col gap-space-md">
              <VendorSectionCard
                title="Supplier details"
                subtitle="Master record linked to this bill"
                actions={
                  <Link
                    to="/suppliers"
                    className="font-label-sm text-label-sm text-secondary font-semibold inline-flex items-center gap-1"
                  >
                    Vendor directory
                    <VendorIcon name="open_in_new" className="text-[15px]" />
                  </Link>
                }
              >
                <div className="p-space-md grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-space-md text-body-sm font-body-sm">
                  <div className="flex flex-col gap-1">
                    <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                      Legal entity
                    </span>
                    <span className="font-label-md text-label-md text-on-surface font-semibold">
                      {supplier?.name || bill.supplier_name}
                    </span>
                    <span className="px-space-xs py-0.5 rounded bg-surface-container text-on-surface-variant font-label-sm text-label-sm w-fit">
                      {supplier?.code || bill.supplier_code}
                    </span>
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                      Tax identity
                    </span>
                    <span className="font-label-md text-label-md text-on-surface">
                      {supplier?.gstin || "Not recorded"}
                    </span>
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                      Primary contact
                    </span>
                    <span className="font-body-md text-body-md text-on-surface">
                      {supplier?.phone || "No phone on file"}
                    </span>
                    <span className="text-secondary text-[12px]">
                      {supplier?.email || "No email on file"}
                    </span>
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                      Address
                    </span>
                    <span className="font-body-sm text-body-sm text-on-surface-variant">
                      {supplier?.address || "No address on file"}
                    </span>
                  </div>
                </div>
              </VendorSectionCard>

              <VendorSectionCard
                title="Bill lines"
                subtitle="Saved quantities and costs; receipt flag is driven by the linked stock movement"
                actions={<VendorBadge>{bill.lines.length} items</VendorBadge>}
              >
                {bill.lines.length === 0 ? (
                  <VendorEmptyState icon="inventory_2" title="No lines on this bill" />
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left font-table-cell text-table-cell min-w-[760px]">
                      <VendorTableHead>
                        <VendorTh align="center">#</VendorTh>
                        <VendorTh>Item &amp; variant</VendorTh>
                        <VendorTh align="center">Quantity</VendorTh>
                        <VendorTh align="right">Unit cost</VendorTh>
                        <VendorTh align="right">Line total</VendorTh>
                        <VendorTh align="center">Receipt</VendorTh>
                      </VendorTableHead>
                      <tbody className="divide-y divide-surface-container-low">
                        {bill.lines.map((line, index) => (
                          <tr key={line.id} className="hover:bg-surface-container-low/50">
                            <td className="py-space-sm px-space-md text-center text-on-surface-variant font-label-sm">
                              {String(line.line_number || index + 1).padStart(2, "0")}
                            </td>
                            <td className="py-space-sm px-space-md">
                              <span className="flex flex-col">
                                <span className="font-label-md text-label-md font-semibold text-on-surface">
                                  {line.product_name}
                                </span>
                                <span className="font-body-sm text-body-sm text-on-surface-variant">
                                  {line.item_label || line.variant_name || "Standard item"}
                                </span>
                              </span>
                            </td>
                            <td className="py-space-sm px-space-md text-center font-mono text-on-surface">
                              {line.quantity}
                            </td>
                            <td className="py-space-sm px-space-md text-right text-on-surface">
                              {formatCurrency(line.unit_cost)}
                            </td>
                            <td className="py-space-sm px-space-md text-right font-semibold text-on-surface">
                              {formatCurrency(line.line_total)}
                            </td>
                            <td className="py-space-sm px-space-md text-center">
                              <VendorBadge tone={line.received ? "success" : "secondary"}>
                                {line.received ? "In stock" : "Pending"}
                              </VendorBadge>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </VendorSectionCard>

              <VendorSectionCard
                title="Supplier returns"
                subtitle="Stock deductions and separate credit confirmations"
                actions={<VendorBadge>{returnSummary.return_count} returns</VendorBadge>}
              >
                <div className="p-space-md bg-surface-container-low/60 flex flex-wrap items-center gap-x-space-lg gap-y-space-xs border-b border-surface-container-low">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                    Pending credit
                    <strong className="ml-space-xs font-numeric-stat text-[15px] text-error">
                      {formatCurrency(returnSummary.pending_credit_amount)}
                    </strong>
                  </span>
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                    Confirmed
                    <strong className="ml-space-xs font-numeric-stat text-[15px] text-on-surface">
                      {formatCurrency(returnSummary.confirmed_credit_amount)}
                    </strong>
                  </span>
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                    Applied
                    <strong className="ml-space-xs font-numeric-stat text-[15px] text-on-tertiary-container">
                      {formatCurrency(returnSummary.applied_credit_amount)}
                    </strong>
                  </span>
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
                    Unapplied
                    <strong className="ml-space-xs font-numeric-stat text-[15px] text-secondary">
                      {formatCurrency(returnSummary.unapplied_credit_amount)}
                    </strong>
                  </span>
                </div>
                {supplierReturns.length === 0 ? (
                  <VendorEmptyState
                    icon="undo"
                    title="No supplier returns recorded"
                    description="Returns are posted against received bill lines. Credit confirmation is a separate action."
                  />
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left font-table-cell text-table-cell min-w-[900px]">
                      <VendorTableHead>
                        <VendorTh>Return &amp; reference</VendorTh>
                        <VendorTh>Created</VendorTh>
                        <VendorTh>Reason</VendorTh>
                        <VendorTh>Returned lines</VendorTh>
                        <VendorTh align="right">Credit</VendorTh>
                        <VendorTh>Status</VendorTh>
                        <VendorTh>Actor</VendorTh>
                      </VendorTableHead>
                      <tbody className="divide-y divide-surface-container-low">
                        {supplierReturns.map((item) => (
                          <tr key={item.id} className="hover:bg-surface-container-low/50">
                            <td className="py-space-sm px-space-md">
                              <span className="font-label-md text-label-md font-semibold text-secondary">
                                {item.return_number}
                              </span>
                              <span className="block font-mono text-[11px] text-on-surface-variant">
                                {item.reference || "No reference"}
                              </span>
                            </td>
                            <td className="py-space-sm px-space-md whitespace-nowrap text-on-surface-variant">
                              {formatDateTime(item.created_at)}
                            </td>
                            <td className="py-space-sm px-space-md text-on-surface">
                              {supplierReturnReasonLabel(item.reason)}
                            </td>
                            <td className="py-space-sm px-space-md">
                              {item.lines.map((line) => (
                                <span
                                  key={line.id}
                                  className="block font-body-sm text-body-sm text-on-surface"
                                >
                                  {line.quantity} × {line.item_label || line.product_name}
                                </span>
                              ))}
                            </td>
                            <td className="py-space-sm px-space-md text-right">
                              <span className="font-semibold text-on-surface">
                                {formatCurrency(item.credit_amount)}
                              </span>
                              {item.credit && (
                                <span className="block font-body-sm text-body-sm text-on-surface-variant">
                                  {formatCurrency(item.credit.applied_amount)} applied ·{" "}
                                  {formatCurrency(item.credit.unapplied_amount)} unapplied
                                </span>
                              )}
                            </td>
                            <td className="py-space-sm px-space-md">
                              <VendorBadge
                                tone={item.credit_status === "confirmed" ? "success" : "secondary"}
                                icon={
                                  item.credit_status === "confirmed" ? "check_circle" : "pending"
                                }
                              >
                                {supplierReturnCreditLabel(item.credit_status)}
                              </VendorBadge>
                            </td>
                            <td className="py-space-sm px-space-md text-body-sm text-body-sm text-on-surface-variant">
                              {item.actor_email || "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </VendorSectionCard>

              <VendorSectionCard
                title="Payment history"
                subtitle="Every settlement recorded against this bill, including retry replays"
                actions={<VendorBadge>{bill.payments.length} payments</VendorBadge>}
              >
                {bill.payments.length === 0 ? (
                  <VendorEmptyState
                    icon="payments"
                    title="No payments recorded"
                    description="Use the settlement panel to record cash, card, UPI, bank transfer, or cheque payments."
                  />
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left font-table-cell text-table-cell min-w-[720px]">
                      <VendorTableHead>
                        <VendorTh>Paid at</VendorTh>
                        <VendorTh>Method</VendorTh>
                        <VendorTh>Reference</VendorTh>
                        <VendorTh>Recorded by</VendorTh>
                        <VendorTh align="right">Amount</VendorTh>
                      </VendorTableHead>
                      <tbody className="divide-y divide-surface-container-low">
                        {bill.payments.map((item) => (
                          <tr key={item.id} className="hover:bg-surface-container-low/50">
                            <td className="py-space-sm px-space-md whitespace-nowrap text-on-surface-variant">
                              {formatDateTime(item.paid_at)}
                            </td>
                            <td className="py-space-sm px-space-md">
                              <VendorBadge tone="secondary">{paymentMethodLabel(item.method)}</VendorBadge>
                            </td>
                            <td className="py-space-sm px-space-md font-mono text-[12px] text-on-surface">
                              {item.reference || "—"}
                            </td>
                            <td className="py-space-sm px-space-md text-body-sm text-body-sm text-on-surface-variant">
                              {item.recorded_by_email || "—"}
                            </td>
                            <td className="py-space-sm px-space-md text-right font-semibold text-on-surface">
                              {formatCurrency(item.amount)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </VendorSectionCard>
            </div>

            <div className="xl:col-span-4 flex flex-col gap-space-md">
              {bill.received && canWrite && returnableLines.length > 0 && (
                <VendorSectionCard
                  title="Create supplier return"
                  subtitle="Return exact received bill lines to stock control"
                  actions={<VendorBadge icon="undo">{returnableLines.length} eligible</VendorBadge>}
                >
                  <div className="p-space-md">
                    <SupplierReturnForm
                      billId={bill.id}
                      lines={returnableLines}
                      onPost={(payload) => postSupplierReturn(payload)}
                    />
                  </div>
                </VendorSectionCard>
              )}

              {bill.received && canWrite && returnableLines.length === 0 && (
                <VendorSectionCard
                  title="Create supplier return"
                  subtitle="Return exact received bill lines to stock control"
                >
                  <div className="p-space-md">
                    <VendorAlert tone="notice" icon="task_alt" title="Nothing left to return">
                      Every received bill line has already been returned in full. Repeated returns
                      cannot exceed the original received quantity.
                    </VendorAlert>
                  </div>
                </VendorSectionCard>
              )}

              <VendorSectionCard
                title="Credit confirmation"
                subtitle="Confirm pending credit against this bill only"
                actions={
                  <VendorBadge icon="account_balance_wallet">
                    {pendingCredits.length} pending
                  </VendorBadge>
                }
              >
                <div className="p-space-md flex flex-col gap-space-sm">
                  {!bill.received ? (
                    <VendorAlert tone="notice" icon="lock" title="Receipt required">
                      Supplier returns become available after this bill is received.
                    </VendorAlert>
                  ) : !canWrite ? (
                    <VendorAlert tone="notice" icon="lock" title="Read-only">
                      Staff can review return history, but only managers and super admins can post
                      returns or confirm credit.
                    </VendorAlert>
                  ) : pendingCredits.length === 0 ? (
                    <VendorEmptyState
                      icon="task_alt"
                      title="No pending supplier credit"
                      description="Confirmed credits appear here only until they are applied to this bill."
                    />
                  ) : (
                    pendingCredits.map((item) => (
                      <CreditConfirmationForm
                        key={item.id}
                        billId={bill.id}
                        returnItem={item}
                        onPost={(payload) => postSupplierCredit(item.id, payload)}
                      />
                    ))
                  )}
                </div>
              </VendorSectionCard>

              <VendorSectionCard
                title="Settlement entry"
                subtitle="Partial and full payments are supported"
              >
                <div className="p-space-md">
                  {!canWrite ? (
                    <VendorAlert tone="notice" icon="lock" title="Read-only">
                      Only managers and super admins can record payments.
                    </VendorAlert>
                  ) : outstanding <= 0 ? (
                    <VendorAlert tone="notice" icon="task_alt" title="Bill settled">
                      No outstanding balance remains on this bill.
                    </VendorAlert>
                  ) : (
                    <form className="flex flex-col gap-space-md" onSubmit={handlePayment}>
                      <div className="p-space-sm rounded-lg bg-surface-container-low flex items-center justify-between">
                        <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider">
                          Outstanding
                        </span>
                        <span className="font-headline-md text-headline-md text-error font-semibold">
                          {formatCurrency(outstanding)}
                        </span>
                      </div>
                      <VendorField label="Amount to pay" required>
                        <input
                          type="number"
                          min="0.01"
                          step="0.01"
                          className={`${vendorInputClass} font-headline-md text-headline-md font-semibold`}
                          value={payment.amount}
                          onChange={(event) =>
                            setPayment((current) => ({ ...current, amount: event.target.value }))
                          }
                          aria-label="Payment amount"
                        />
                      </VendorField>
                      <VendorField label="Payment method" required>
                        <select
                          className={`${vendorInputClass} cursor-pointer`}
                          value={payment.method}
                          onChange={(event) =>
                            setPayment((current) => ({ ...current, method: event.target.value }))
                          }
                          aria-label="Payment method"
                        >
                          {PAYMENT_METHODS.map((method) => (
                            <option key={method.value} value={method.value}>
                              {method.label}
                            </option>
                          ))}
                        </select>
                      </VendorField>
                      <VendorField label="Reference" hint="Optional UTR, cheque, or voucher reference">
                        <input
                          className={vendorInputClass}
                          placeholder="e.g. CASH-PARTIAL"
                          value={payment.reference}
                          onChange={(event) =>
                            setPayment((current) => ({ ...current, reference: event.target.value }))
                          }
                          aria-label="Payment reference"
                        />
                      </VendorField>
                      {paymentError && (
                        <VendorAlert
                          tone={paymentConflict ? "guard" : "error"}
                          icon={paymentConflict ? "policy" : "error"}
                          title={paymentConflict ? "Retry ID conflict" : "Payment rejected"}
                        >
                          {paymentError}
                          {paymentConflict && (
                            <button
                              type="button"
                              className="ml-space-sm underline font-semibold"
                              onClick={freshPayment}
                            >
                              Use a new retry ID
                            </button>
                          )}
                          {lastPaymentSubmission && !paymentConflict && (
                            <button
                              type="button"
                              className="ml-space-sm underline font-semibold"
                              onClick={retryPayment}
                            >
                              Retry the same payment
                            </button>
                          )}
                        </VendorAlert>
                      )}
                      <button
                        type="submit"
                        disabled={!canPay || !payment.amount}
                        className="h-10 rounded-lg bg-primary text-on-primary font-label-md text-label-md shadow-md hover:bg-primary-container"
                      >
                        {paying ? "Recording…" : "Record payment"}
                      </button>
                      <p className="font-body-sm text-body-sm text-on-surface-variant">
                        Amounts above the outstanding balance are rejected. Replaying the same
                        request does not create a second payment.
                      </p>
                    </form>
                  )}
                </div>
              </VendorSectionCard>

              <VendorSectionCard title="Goods receipt" subtitle="Full-bill stock posting boundary">
                <div className="p-space-md flex flex-col gap-space-sm">
                  <div className="flex items-center justify-between">
                    <VendorBadge
                      tone={bill.received ? "success" : "secondary"}
                      icon={bill.received ? "check_circle" : "pending"}
                    >
                      {bill.received ? "Received" : "Not received"}
                    </VendorBadge>
                    <span className="font-label-sm text-label-sm text-on-surface-variant">
                      {bill.item_count} lines · {bill.branch_code}
                    </span>
                  </div>
                  {bill.received ? (
                    <div className="flex flex-col gap-1 font-body-sm text-body-sm text-on-surface-variant">
                      <span>Received at: {formatDateTime(bill.received_at)}</span>
                      <span>Posted through the shared stock-entry path.</span>
                      <span>Stock and movement counts are unchanged on receipt replays.</span>
                    </div>
                  ) : (
                    <p className="font-body-sm text-body-sm text-on-surface-variant">
                      Stock will increase by the exact billed quantity for each line when this
                      bill is received.
                    </p>
                  )}

                  {receiptOpen && canReceive && (
                    <form
                      className="rounded-lg bg-surface-container-low p-space-sm flex flex-col gap-space-sm"
                      onSubmit={handleReceipt}
                    >
                      <strong className="font-label-md text-label-md text-on-surface">
                        Confirm physical receipt
                      </strong>
                      <p className="font-body-sm text-body-sm text-on-surface-variant">
                        This commits all {bill.item_count} lines to sellable stock at {bill.branch_code}.
                      </p>
                      {receiptError && (
                        <VendorAlert
                          tone={receiptConflict ? "guard" : "error"}
                          icon={receiptConflict ? "policy" : "error"}
                          title={receiptConflict ? "Receipt retry conflict" : "Receipt rejected"}
                        >
                          {receiptError}
                          {receiptConflict && (
                            <button
                              type="button"
                              className="ml-space-sm underline font-semibold"
                              onClick={freshReceipt}
                            >
                              Use a new retry ID
                            </button>
                          )}
                          {lastReceiptSubmission && !receiptConflict && (
                            <button
                              type="button"
                              className="ml-space-sm underline font-semibold"
                              onClick={retryReceipt}
                            >
                              Retry the same receipt
                            </button>
                          )}
                        </VendorAlert>
                      )}
                      <div className="flex items-center gap-space-xs">
                        <button
                          type="submit"
                          disabled={receiving}
                          className="h-9 flex-1 rounded-lg bg-secondary text-on-secondary font-label-sm text-label-sm"
                        >
                          {receiving ? "Receiving…" : "Confirm receiving & update stock"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setReceiptOpen(false)}
                          className="h-9 px-space-sm rounded-lg bg-surface-container text-on-surface font-label-sm text-label-sm"
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              </VendorSectionCard>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
