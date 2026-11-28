import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  VendorAlert,
  VendorBadge,
  VendorBreadcrumb,
  VendorField,
  VendorHeading,
  VendorIcon,
  VendorSectionCard,
  VendorTableHead,
  VendorTh,
  vendorInputClass,
} from "../components/VendorPurchaseUI";
import {
  canVendorWrite,
  clearRetryUuid,
  formatApiError,
  formatCurrency,
  getRetryUuid,
  handleUnauthorized,
  isVendorHeadOffice,
  newRetryUuid,
  persistRetryUuid,
  variantLabel,
} from "../vendorPurchaseHelpers";

const RETRY_KEY = "vendor-bill-new";

function makeLine() {
  return {
    key: newRetryUuid(),
    product: null,
    variant: null,
    quantity: "1",
    unitCost: "",
  };
}

function blankDraft(user, supplierParam) {
  return {
    supplier: supplierParam || "",
    invoiceRef: "",
    billDate: new Date().toISOString().slice(0, 10),
    note: "",
    branch: user?.branch?.code || "",
  };
}

function lineTotal(line) {
  const quantity = Number(line.quantity);
  const cost = Number(line.unitCost);
  if (!Number.isFinite(quantity) || !Number.isFinite(cost)) return 0;
  return quantity * cost;
}

function lineReady(line) {
  if (!line.product) return false;
  if (line.product.has_variants && !line.variant) return false;
  return Number(line.quantity) >= 1 && Number(line.unitCost) > 0;
}

export default function VendorBillFormPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const user = useMemo(() => getStoredUser(), []);
  const canWrite = canVendorWrite(user);
  const headOffice = isVendorHeadOffice(user);

  const [draft, setDraft] = useState(() => blankDraft(user, searchParams.get("supplier")));
  const [lines, setLines] = useState(() => [makeLine()]);
  const [activeLineKey, setActiveLineKey] = useState(() => lines[0].key);
  const [suppliers, setSuppliers] = useState([]);
  const [branches, setBranches] = useState([]);
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [lookupRows, setLookupRows] = useState([]);
  const [lookupLoading, setLookupLoading] = useState(false);
  const [lookupMessage, setLookupMessage] = useState("Search the catalog to add an item.");
  const [retryUuid, setRetryUuid] = useState(() => getRetryUuid(RETRY_KEY));
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [lastSubmission, setLastSubmission] = useState(null);
  const [conflict, setConflict] = useState(false);

  const branchCode = headOffice ? draft.branch : user?.branch?.code || "";
  const selectedSupplier = suppliers.find(
    (item) => String(item.id) === String(draft.supplier),
  );
  const activeLine = lines.find((line) => line.key === activeLineKey) || null;
  const allLinesReady = lines.every(lineReady);
  const billTotal = lines.reduce((sum, line) => sum + lineTotal(line), 0);
  const totalUnits = lines.reduce(
    (sum, line) => sum + (Number(line.quantity) > 0 ? Number(line.quantity) : 0),
    0,
  );
  const canSubmit =
    canWrite && Boolean(branchCode) && Boolean(draft.supplier) &&
    Boolean(draft.invoiceRef.trim()) && Boolean(draft.billDate) &&
    lines.length > 0 && allLinesReady && !submitting;

  useEffect(() => {
    let active = true;
    const requests = [api.get("/suppliers/")];
    if (headOffice) requests.push(api.get("/branches/"));
    Promise.all(requests)
      .then(([supplierResponse, branchResponse]) => {
        if (!active) return;
        setSuppliers(Array.isArray(supplierResponse.data) ? supplierResponse.data : []);
        if (branchResponse) {
          setBranches(
            (Array.isArray(branchResponse.data) ? branchResponse.data : []).filter(
              (item) => item.is_active,
            ),
          );
        }
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setLoadError(formatApiError(err, "Unable to load bill setup data."));
      });
    return () => {
      active = false;
    };
  }, [headOffice, navigate]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 230);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    let active = true;
    if (!canWrite || !branchCode || !debouncedQuery) {
      setLookupRows([]);
      setLookupLoading(false);
      setLookupMessage(
        !canWrite
          ? "Bill creation is unavailable for your role."
          : !branchCode
            ? "Select a branch before searching items."
            : "Search by product name, SKU, or barcode.",
      );
      return () => {
        active = false;
      };
    }
    setLookupLoading(true);
    setLookupMessage("");
    api
      .get("/stock/items/", { params: { branch: branchCode, q: debouncedQuery } })
      .then(({ data }) => {
        if (!active) return;
        const products = Array.isArray(data?.products) ? data.products : [];
        setLookupRows(products);
        setLookupMessage(products.length ? "" : "No active catalog items matched.");
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setLookupRows([]);
        setLookupMessage(formatApiError(err, "Unable to search catalog items."));
      })
      .finally(() => {
        if (active) setLookupLoading(false);
      });
    return () => {
      active = false;
    };
  }, [branchCode, canWrite, debouncedQuery, navigate]);

  useEffect(() => {
    if (!lines.some((line) => line.key === activeLineKey) && lines.length) {
      setActiveLineKey(lines[0].key);
    }
  }, [activeLineKey, lines]);

  function mutateDraft(patch) {
    setDraft((current) => ({ ...current, ...patch }));
  }

  function mutateLine(key, patch) {
    setLines((current) =>
      current.map((line) => (line.key === key ? { ...line, ...patch } : line)),
    );
    if (lastSubmission) setLastSubmission(null);
  }

  function addLine() {
    const line = makeLine();
    setLines((current) => [...current, line]);
    setActiveLineKey(line.key);
    setQuery("");
    setDebouncedQuery("");
    setLookupRows([]);
  }

  function removeLine(key) {
    if (lines.length === 1) return;
    const remaining = lines.filter((line) => line.key !== key);
    setLines(remaining);
    if (activeLineKey === key) setActiveLineKey(remaining[0].key);
  }

  function selectProduct(product) {
    if (!activeLine) return;
    mutateLine(activeLine.key, { product, variant: null });
    setQuery("");
    setDebouncedQuery("");
    setLookupRows([]);
    setLookupMessage("Item selected. Choose another line to add a different product.");
  }

  function buildPayload() {
    return {
      ...(headOffice ? { branch: draft.branch } : {}),
      supplier: Number(draft.supplier),
      supplier_invoice_ref: draft.invoiceRef.trim(),
      bill_date: draft.billDate,
      note: draft.note.trim(),
      lines: lines.map((line) => ({
        product: line.product.id,
        ...(line.variant?.id ? { variant: line.variant.id } : {}),
        quantity: Number(line.quantity),
        unit_cost: String(line.unitCost),
      })),
      retry_uuid: retryUuid,
    };
  }

  function postBill(payload) {
    setSubmitting(true);
    setSubmitError("");
    setConflict(false);
    api
      .post("/vendor-bills/", payload)
      .then(({ data }) => {
        clearRetryUuid(RETRY_KEY);
        const message = data.replayed
          ? "This bill was already recorded by the submitted retry ID."
          : "Vendor bill saved. Stock is unchanged until goods receipt.";
        navigate(`/vendor-bills/${data.id}`, { replace: true, state: { notice: message } });
      })
      .catch((err) => {
        const status = err?.response?.status;
        if (handleUnauthorized(err, navigate)) return;
        setSubmitError(formatApiError(err, "Unable to record this bill."));
        setConflict(status === 409);
        setLastSubmission(
          !err.response || status >= 500 || status === 408 ? payload : null,
        );
      })
      .finally(() => setSubmitting(false));
  }

  function handleSubmit(event) {
    event.preventDefault();
    if (!canSubmit) return;
    postBill(buildPayload());
  }

  function retrySameSubmission() {
    if (!lastSubmission || submitting) return;
    postBill(lastSubmission);
  }

  function startFreshSubmission() {
    const fresh = newRetryUuid();
    setRetryUuid(persistRetryUuid(RETRY_KEY, fresh));
    setSubmitError("");
    setConflict(false);
    setLastSubmission(null);
  }

  if (!canWrite) {
    return (
      <AppShell contentClassName="app-content-vendor">
        <div className="pos-page vendor-page">
          <div className="vendor-container">
            <VendorHeading
              breadcrumb={[
                { label: "Procurement" },
                { label: "Vendor Bills", to: "/vendor-bills" },
                { label: "Record bill", current: true },
              ]}
              title="Record Vendor Bill"
              description="Bill creation requires a shop manager assignment or head-office access."
            />
            <VendorAlert tone="error" icon="lock" title="Permission required">
              Your role can view the bill ledger but cannot record supplier bills. Ask a
              shop manager or super admin to post this bill.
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
            breadcrumb={[
              { label: "Procurement" },
              { label: "Vendor Bills", to: "/vendor-bills" },
              { label: "Record bill", current: true },
            ]}
            title="Record Vendor Bill"
            badge={<VendorBadge icon="edit_note" tone="dark">Draft · no stock impact</VendorBadge>}
            description="Authorize a supplier invoice and configure the exact items that will enter stock after physical receipt."
            actions={
              <>
                <Link
                  to="/vendor-bills"
                  className="inline-flex items-center gap-space-xs h-9 px-space-md rounded-lg bg-surface-container-low text-on-surface hover:bg-surface-container transition-colors font-label-md text-label-md"
                >
                  <VendorIcon name="close" />
                  Cancel
                </Link>
                <button
                  type="submit"
                  form="vendor-bill-form"
                  disabled={!canSubmit}
                  className="inline-flex items-center gap-space-xs h-9 px-space-lg rounded-lg bg-primary text-on-primary hover:bg-primary-container shadow-md font-label-md text-label-md transition-all"
                >
                  <VendorIcon name="save" />
                  {submitting ? "Saving…" : "Save bill"}
                </button>
              </>
            }
          />

          <VendorBreadcrumb
            items={[
              { label: "Bill setup" },
              { label: "Line items" },
              { label: "Review & save", current: true },
            ]}
          />
          <div className="h-space-xs" aria-hidden="true" />

          {loadError && (
            <VendorAlert tone="error" icon="error" title="Setup data unavailable">
              {loadError}
            </VendorAlert>
          )}
          {submitError && (
            <VendorAlert
              tone={conflict ? "guard" : "error"}
              icon={conflict ? "policy" : "error"}
              title={conflict ? "Retry ID already used with different details" : "Bill was not saved"}
            >
              {submitError}
              {conflict && (
                <button
                  type="button"
                  className="ml-space-sm underline font-semibold"
                  onClick={startFreshSubmission}
                >
                  Start a fresh submission
                </button>
              )}
              {lastSubmission && !conflict && (
                <button
                  type="button"
                  className="ml-space-sm underline font-semibold"
                  onClick={retrySameSubmission}
                >
                  Retry the same request
                </button>
              )}
            </VendorAlert>
          )}

          <form id="vendor-bill-form" onSubmit={handleSubmit}>
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-md mb-space-md">
              <section className="lg:col-span-7 bg-surface-container-lowest p-space-lg rounded-xl shadow-sm">
                <div className="flex items-center justify-between pb-space-sm mb-space-sm">
                  <div className="flex items-center gap-space-xs">
                    <span className="w-6 h-6 rounded-md bg-secondary-fixed text-on-secondary-fixed flex items-center justify-center">
                      <VendorIcon name="tag" className="text-[16px]" />
                    </span>
                    <h2 className="font-headline-md text-headline-md text-on-surface">
                      Bill identifiers
                    </h2>
                  </div>
                  {headOffice && <VendorBadge tone="secondary">Head office write</VendorBadge>}
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-md">
                  <VendorField label="Supplier" required>
                    <select
                      className={`${vendorInputClass} cursor-pointer`}
                      value={draft.supplier}
                      onChange={(event) => mutateDraft({ supplier: event.target.value })}
                    >
                      <option value="">Select supplier…</option>
                      {suppliers.map((supplier) => (
                        <option key={supplier.id} value={supplier.id}>
                          {supplier.name} · {supplier.code}
                        </option>
                      ))}
                    </select>
                  </VendorField>
                  <VendorField label="Supplier invoice reference" required>
                    <input
                      className={vendorInputClass}
                      placeholder="e.g. VINV-1001"
                      value={draft.invoiceRef}
                      onChange={(event) => mutateDraft({ invoiceRef: event.target.value })}
                    />
                  </VendorField>
                  <VendorField label="Bill date" required>
                    <input
                      type="date"
                      className={vendorInputClass}
                      value={draft.billDate}
                      onChange={(event) => mutateDraft({ billDate: event.target.value })}
                    />
                  </VendorField>
                  <VendorField
                    label="Posting branch"
                    required={headOffice}
                    hint={headOffice ? "Head office must choose an active branch" : "Locked to your assignment"}
                  >
                    <input
                      className={`${vendorInputClass} font-semibold`}
                      value={headOffice ? draft.branch : user?.branch?.name || user?.branch?.code || ""}
                      placeholder={headOffice ? "Select from the list below" : ""}
                      readOnly={!headOffice}
                      aria-label="Posting branch"
                    />
                    {headOffice && (
                      <select
                        className={`${vendorInputClass} mt-1 cursor-pointer`}
                        value={draft.branch}
                        onChange={(event) => mutateDraft({ branch: event.target.value })}
                        aria-label="Choose posting branch"
                      >
                        <option value="">Select active branch…</option>
                        {branches.map((branch) => (
                          <option key={branch.id} value={branch.code}>
                            {branch.code} · {branch.name}
                          </option>
                        ))}
                      </select>
                    )}
                  </VendorField>
                  <VendorField label="Note" className="sm:col-span-2">
                    <textarea
                      className={`${vendorInputClass} h-20 py-space-sm resize-none`}
                      placeholder="Optional commercial note or delivery reference"
                      value={draft.note}
                      onChange={(event) => mutateDraft({ note: event.target.value })}
                    />
                  </VendorField>
                </div>
                {selectedSupplier && (
                  <div className="mt-space-md p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-1">
                    <div className="flex items-center justify-between flex-wrap gap-1">
                      <span className="font-label-md text-label-md font-semibold text-on-surface">
                        {selectedSupplier.name}
                      </span>
                      <span className="font-label-sm text-label-sm px-1.5 py-0.5 rounded bg-surface-container text-on-surface">
                        {selectedSupplier.code}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-space-md font-body-sm text-body-sm text-on-surface-variant">
                      <span>GSTIN: {selectedSupplier.gstin || "Not recorded"}</span>
                      <span>Phone: {selectedSupplier.phone || "—"}</span>
                      <span>Email: {selectedSupplier.email || "—"}</span>
                    </div>
                    {selectedSupplier.address && (
                      <span className="font-body-sm text-body-sm text-on-surface-variant">
                        {selectedSupplier.address}
                      </span>
                    )}
                  </div>
                )}
              </section>

              <section className="lg:col-span-5 bg-surface-container p-space-lg rounded-xl flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between mb-space-sm">
                    <span className="font-headline-md text-headline-md text-on-surface">
                      Status &amp; stock logic
                    </span>
                    <VendorBadge icon="verified" tone="success">Audit logged</VendorBadge>
                  </div>
                  <div className="p-space-sm rounded-lg bg-surface-container-lowest mb-space-md">
                    <div className="flex items-center justify-between font-label-md text-label-md text-on-surface">
                      <span>Workflow step</span>
                      <span className="font-bold text-secondary">1 of 3 · Drafting</span>
                    </div>
                    <div className="w-full bg-surface-container-high h-1.5 rounded-full mt-2 overflow-hidden">
                      <div className="bg-secondary h-full rounded-full w-1/3" />
                    </div>
                    <div className="flex justify-between text-[10px] text-on-surface-variant mt-1.5 font-label-sm">
                      <span>Bill</span>
                      <span>GRN receipt</span>
                      <span>Settlement</span>
                    </div>
                  </div>
                  <VendorAlert tone="guard" icon="policy" title="Critical inventory rule">
                    Saving this bill <strong>does not change stock</strong>. Stock increases only
                    after the full bill is received through goods receipt.
                  </VendorAlert>
                </div>
                <div className="pt-space-sm mt-space-sm flex items-center justify-between text-on-surface-variant font-label-sm text-label-sm">
                  <span>Bill total = quantity × unit cost</span>
                  <span className="font-semibold text-on-surface">
                    {formatCurrency(billTotal)}
                  </span>
                </div>
              </section>
            </div>

            <VendorSectionCard
              title="Catalog fast picker"
              subtitle="Search the active catalog for the selected line, then choose an exact variant where required"
              actions={<VendorBadge>{lookupRows.length} matches</VendorBadge>}
              className="mb-space-md"
            >
              <div className="p-space-md flex flex-col gap-space-sm">
                <div className="flex flex-col lg:flex-row gap-space-sm">
                  <div className="relative flex-1">
                    <VendorIcon
                      name="search"
                      className="absolute left-3 top-2.5 text-[20px] text-on-surface-variant"
                    />
                    <input
                      className={`${vendorInputClass} h-10 pl-10`}
                      placeholder="Type a product name, SKU, or barcode…"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      aria-label="Search catalog items"
                      disabled={!activeLine}
                    />
                  </div>
                  <button
                    type="button"
                    onClick={addLine}
                    className="h-10 px-space-md rounded-lg bg-secondary text-on-secondary hover:bg-on-secondary-container font-label-md text-label-md flex items-center gap-space-xs"
                  >
                    <VendorIcon name="add_circle" />
                    Add line item
                  </button>
                </div>
                {activeLine && (
                  <p className="font-body-sm text-body-sm text-on-surface-variant">
                    Adding to line {lines.findIndex((line) => line.key === activeLine.key) + 1}
                    {activeLine.product ? ` · currently ${activeLine.product.name}` : ""}
                  </p>
                )}
                {lookupMessage && (
                  <p className="font-body-sm text-body-sm text-on-surface-variant" role="status">
                    {lookupLoading ? "Searching catalog…" : lookupMessage}
                  </p>
                )}
                {lookupRows.length > 0 && (
                  <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-space-sm">
                    {lookupRows.map((product) => (
                      <article
                        key={product.id}
                        className="rounded-lg bg-surface-container-low p-space-sm flex flex-col gap-space-xs"
                      >
                        <div className="flex items-start justify-between gap-space-xs">
                          <div className="flex flex-col min-w-0">
                            <strong className="font-label-md text-label-md text-on-surface truncate">
                              {product.name}
                            </strong>
                            <span className="font-body-sm text-body-sm text-on-surface-variant">
                              {product.sku} · {product.brand || "No brand"}
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => selectProduct(product)}
                            className="h-8 px-space-sm rounded-lg bg-secondary text-on-secondary font-label-sm text-label-sm shrink-0"
                          >
                            Select
                          </button>
                        </div>
                        {product.has_variants && activeLine?.product?.id === product.id && (
                          <div className="flex flex-wrap gap-1">
                            {product.variants.map((variant) => (
                              <button
                                key={variant.id}
                                type="button"
                                disabled={!variant.selectable}
                                onClick={() =>
                                  mutateLine(activeLine.key, { variant })
                                }
                                className={`px-space-xs py-0.5 rounded-full font-label-sm text-label-sm ${
                                  activeLine.variant?.id === variant.id
                                    ? "bg-secondary text-on-secondary"
                                    : "bg-surface-container text-on-surface-variant"
                                }`}
                              >
                                {variantLabel(variant)}
                              </button>
                            ))}
                          </div>
                        )}
                      </article>
                    ))}
                  </div>
                )}
              </div>
            </VendorSectionCard>

            <VendorSectionCard
              title="Bill line items"
              subtitle="Exact catalog items and unit costs committed by this bill"
              actions={
                <div className="flex gap-space-md font-label-sm text-label-sm text-on-surface-variant">
                  <span>Total units: <strong className="text-on-surface">{totalUnits}</strong></span>
                  <span>Currency: <strong className="text-on-surface">INR</strong></span>
                </div>
              }
              className="mb-space-md"
            >
              <div className="overflow-x-auto">
                <table className="w-full text-left font-table-cell text-table-cell min-w-[820px]">
                  <VendorTableHead>
                    <VendorTh align="center">#</VendorTh>
                    <VendorTh>Item &amp; variant</VendorTh>
                    <VendorTh align="center">Qty</VendorTh>
                    <VendorTh align="right">Unit cost</VendorTh>
                    <VendorTh align="right">Line total</VendorTh>
                    <VendorTh align="center">Action</VendorTh>
                  </VendorTableHead>
                  <tbody className="divide-y divide-surface-container-low">
                    {lines.map((line, index) => (
                      <tr
                        key={line.key}
                        className={activeLineKey === line.key ? "bg-secondary-fixed/30" : ""}
                      >
                        <td className="py-space-sm px-space-md text-center text-on-surface-variant font-label-sm">
                          {String(index + 1).padStart(2, "0")}
                        </td>
                        <td className="py-space-sm px-space-md">
                          {line.product ? (
                            <button
                              type="button"
                              onClick={() => {
                                setActiveLineKey(line.key);
                                setQuery(line.product.name);
                              }}
                              className="flex flex-col text-left"
                            >
                              <span className="font-label-md text-label-md font-semibold text-on-surface">
                                {line.product.name}
                              </span>
                              <span className="font-body-sm text-body-sm text-on-surface-variant">
                                {line.variant ? variantLabel(line.variant) : "Standard item"}
                              </span>
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setActiveLineKey(line.key)}
                              className="font-body-md text-body-md text-secondary underline"
                            >
                              Choose an item
                            </button>
                          )}
                        </td>
                        <td className="py-space-sm px-space-md text-center">
                          <input
                            type="number"
                            min="1"
                            step="1"
                            className={`${vendorInputClass} h-8 w-20 text-center`}
                            value={line.quantity}
                            onChange={(event) =>
                              mutateLine(line.key, { quantity: event.target.value })
                            }
                            aria-label={`Quantity for line ${index + 1}`}
                          />
                        </td>
                        <td className="py-space-sm px-space-md text-right">
                          <input
                            inputMode="decimal"
                            min="0.01"
                            step="0.01"
                            className={`${vendorInputClass} h-8 w-32 text-right`}
                            placeholder="0.00"
                            value={line.unitCost}
                            onChange={(event) =>
                              mutateLine(line.key, { unitCost: event.target.value })
                            }
                            aria-label={`Unit cost for line ${index + 1}`}
                          />
                        </td>
                        <td className="py-space-sm px-space-md text-right font-semibold text-on-surface">
                          {formatCurrency(lineTotal(line))}
                        </td>
                        <td className="py-space-sm px-space-md text-center">
                          <button
                            type="button"
                            onClick={() => removeLine(line.key)}
                            disabled={lines.length === 1}
                            className="w-8 h-8 rounded-lg hover:bg-error-container hover:text-on-error-container text-on-surface-variant"
                            title="Remove line"
                          >
                            <VendorIcon name="delete" className="text-[16px]" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="p-space-md flex items-center justify-between bg-surface-container-low">
                <span className="font-label-md text-label-md text-on-surface-variant">
                  {lines.length} configured item{lines.length === 1 ? "" : "s"}
                </span>
                <span className="font-headline-md text-headline-md text-on-surface">
                  {formatCurrency(billTotal)}
                </span>
              </div>
            </VendorSectionCard>
          </form>
        </div>
      </div>
    </AppShell>
  );
}
