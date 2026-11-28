import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  VendorAlert,
  VendorBadge,
  VendorEmptyState,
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
  canVendorWrite,
  failRequest,
  formatApiError,
  formatCurrency,
  formatDate,
  handleUnauthorized,
  isVendorHeadOffice,
  settlementStatusLabel,
} from "../vendorPurchaseHelpers";

export default function VendorBillsPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const user = useMemo(() => getStoredUser(), []);
  const canWrite = canVendorWrite(user);
  const headOffice = isVendorHeadOffice(user);

  const [rows, setRows] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [branches, setBranches] = useState([]);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [supplier, setSupplier] = useState(searchParams.get("supplier") || "");
  const [settlement, setSettlement] = useState("");
  const [receipt, setReceipt] = useState("");
  const [branch, setBranch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    const fromUrl = searchParams.get("supplier") || "";
    if (fromUrl && fromUrl !== supplier) setSupplier(fromUrl);
  }, [searchParams, supplier]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search.trim()), 220);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    let active = true;
    const requests = [api.get("/suppliers/")];
    if (headOffice) requests.push(api.get("/branches/"));
    Promise.all(requests)
      .then(([supplierResponse, branchResponse]) => {
        if (!active) return;
        setSuppliers(Array.isArray(supplierResponse.data) ? supplierResponse.data : []);
        if (branchResponse) {
          const activeBranches = Array.isArray(branchResponse.data)
            ? branchResponse.data.filter((item) => item.is_active)
            : [];
          setBranches(activeBranches);
        }
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setError(formatApiError(err, "Unable to load bill filters."));
      });
    return () => {
      active = false;
    };
  }, [headOffice, navigate]);

  const loadBills = useCallback(async () => {
    setLoading(true);
    setError("");
    const params = {};
    if (debouncedSearch) params.search = debouncedSearch;
    if (supplier) params.supplier = supplier;
    if (settlement) params.settlement = settlement;
    if (receipt) params.receipt = receipt;
    if (branch) params.branch = branch;
    try {
      const { data } = await api.get("/vendor-bills/", { params });
      setRows(Array.isArray(data) ? data : []);
    } catch (err) {
      failRequest(err, "Unable to load vendor bills.", navigate, setError);
    } finally {
      setLoading(false);
    }
  }, [branch, debouncedSearch, navigate, receipt, settlement, supplier]);

  useEffect(() => {
    loadBills();
  }, [loadBills, reloadKey]);

  const summary = useMemo(() => {
    const total = rows.reduce((sum, bill) => sum + Number(bill.total_amount || 0), 0);
    const outstanding = rows.reduce(
      (sum, bill) => sum + Number(bill.outstanding_amount || 0),
      0,
    );
    return {
      count: rows.length,
      total,
      outstanding,
      received: rows.filter((bill) => bill.received).length,
      outstandingBills: rows.filter((bill) => Number(bill.outstanding_amount) > 0).length,
    };
  }, [rows]);

  const supplierName = (id) =>
    suppliers.find((item) => String(item.id) === String(id))?.name || `Supplier ${id}`;

  function clearFilters() {
    setSearch("");
    setSupplier("");
    setSettlement("");
    setReceipt("");
    setBranch("");
  }

  return (
    <AppShell contentClassName="app-content-vendor">
      <div className="pos-page vendor-page">
        <div className="vendor-container">
          <VendorHeading
            breadcrumb={[
              { label: "Procurement" },
              { label: "Vendor Bills", current: true },
            ]}
            eyebrow="Accounts payable"
            title="Vendor Bills"
            badge={<VendorBadge icon="receipt_long">{summary.count} in scope</VendorBadge>}
            description="Recorded supplier bills, stock receipt state, and settlement balances for the current branch scope."
            actions={
              canWrite ? (
                <Link
                  to="/vendor-bills/new"
                  className="inline-flex items-center gap-space-xs h-9 px-space-md rounded-lg bg-primary text-on-primary hover:bg-primary-container font-label-md text-label-md shadow-md transition-all"
                >
                  <VendorIcon name="add_circle" />
                  Record vendor bill
                </Link>
              ) : (
                <VendorBadge icon="lock" tone="danger">Read-only access</VendorBadge>
              )
            }
          />

          {error && (
            <VendorAlert tone="error" icon="error" title="Bill ledger unavailable">
              {error}
              <button
                type="button"
                className="ml-space-sm underline font-semibold"
                onClick={() => setReloadKey((key) => key + 1)}
              >
                Retry
              </button>
            </VendorAlert>
          )}

          <section
            className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-space-md mb-space-lg"
            aria-label="Vendor bill summary"
          >
            <VendorStatCard
              label="Bills in scope"
              value={String(summary.count).padStart(2, "0")}
              unit="bills"
              hint="Branch-filtered ledger"
              icon="receipt_long"
            />
            <VendorStatCard
              label="Bill value"
              value={formatCurrency(summary.total)}
              hint="Sum of recorded totals"
              icon="inventory"
              tone="soft"
            />
            <VendorStatCard
              label="Outstanding balance"
              value={formatCurrency(summary.outstanding)}
              unit={`${summary.outstandingBills} open`}
              hint="After recorded payments"
              icon="pending_actions"
              tone="danger"
            />
            <VendorStatCard
              label="Received into stock"
              value={String(summary.received).padStart(2, "0")}
              unit="bills"
              hint="Receipt is separate from billing"
              icon="move_to_inbox"
              tone="success"
            />
          </section>

          <section className="flex flex-col gap-space-sm p-space-md rounded-xl bg-surface-container-lowest shadow-sm mb-space-lg">
            <div className="grid grid-cols-1 md:grid-cols-12 gap-space-sm">
              <div className="md:col-span-5 relative flex items-center">
                <VendorIcon
                  name="search"
                  className="absolute left-space-md text-[18px] text-on-surface-variant pointer-events-none"
                />
                <input
                  className={`${vendorInputClass} pl-10`}
                  placeholder="Search bill number, supplier invoice, or supplier…"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  aria-label="Search vendor bills"
                />
              </div>
              <div className="md:col-span-2">
                <select
                  className={`${vendorInputClass} cursor-pointer`}
                  value={supplier}
                  onChange={(event) => setSupplier(event.target.value)}
                  aria-label="Filter by supplier"
                >
                  <option value="">All suppliers</option>
                  {suppliers.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="md:col-span-2">
                <select
                  className={`${vendorInputClass} cursor-pointer`}
                  value={settlement}
                  onChange={(event) => setSettlement(event.target.value)}
                  aria-label="Filter by settlement status"
                >
                  <option value="">All settlements</option>
                  <option value="unpaid">Unpaid</option>
                  <option value="partially_paid">Partially paid</option>
                  <option value="paid">Paid</option>
                </select>
              </div>
              <div className="md:col-span-2">
                <select
                  className={`${vendorInputClass} cursor-pointer`}
                  value={receipt}
                  onChange={(event) => setReceipt(event.target.value)}
                  aria-label="Filter by receipt status"
                >
                  <option value="">All receipts</option>
                  <option value="pending">Pending receipt</option>
                  <option value="received">Received</option>
                </select>
              </div>
              {headOffice && (
                <div className="md:col-span-1">
                  <select
                    className={`${vendorInputClass} cursor-pointer`}
                    value={branch}
                    onChange={(event) => setBranch(event.target.value)}
                    aria-label="Filter by branch"
                  >
                    <option value="">All branches</option>
                    {branches.map((item) => (
                      <option key={item.id} value={item.code}>
                        {item.code}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-space-xs pt-space-xs font-body-sm text-body-sm text-on-surface-variant">
              <div className="flex items-center gap-space-xs flex-wrap">
                <span className="font-label-sm text-label-sm text-on-surface">Quick filters:</span>
                <button
                  type="button"
                  className="px-space-sm py-0.5 rounded-full bg-surface-container text-on-surface hover:bg-surface-container-high transition-colors font-label-sm text-label-sm"
                  onClick={() => setReceipt(receipt === "pending" ? "" : "pending")}
                >
                  Pending receipt
                </button>
                <button
                  type="button"
                  className="px-space-sm py-0.5 rounded-full bg-surface-container text-on-surface hover:bg-surface-container-high transition-colors font-label-sm text-label-sm"
                  onClick={() => setSettlement(settlement === "partially_paid" ? "" : "partially_paid")}
                >
                  Partially paid
                </button>
                <button
                  type="button"
                  className="px-space-sm py-0.5 rounded-full bg-surface-container text-on-surface hover:bg-surface-container-high transition-colors font-label-sm text-label-sm"
                  onClick={clearFilters}
                >
                  Clear all
                </button>
              </div>
              <span className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-full bg-secondary" />
                Ledger refreshes from the server on every filter change
              </span>
            </div>
          </section>

          <VendorSectionCard
            title="Bill ledger"
            subtitle="Bill total, payments, outstanding balance, and goods-receipt state"
            actions={<VendorBadge>{rows.length} records</VendorBadge>}
          >
            {loading ? (
              <VendorLoading label="Loading vendor bills…" />
            ) : rows.length === 0 ? (
              <VendorEmptyState
                icon="receipt_long"
                title="No vendor bills found"
                description="Adjust the filters, or record the first supplier bill for this branch."
                action={
                  canWrite ? (
                    <Link
                      to="/vendor-bills/new"
                      className="h-9 px-space-md rounded-lg bg-secondary text-on-secondary font-label-md text-label-md inline-flex items-center gap-1"
                    >
                      <VendorIcon name="add_circle" className="text-[16px]" />
                      Record vendor bill
                    </Link>
                  ) : (
                    <button
                      type="button"
                      onClick={clearFilters}
                      className="h-9 px-space-md rounded-lg bg-surface-container text-on-surface font-label-md text-label-md"
                    >
                      Clear filters
                    </button>
                  )
                }
              />
            ) : (
              <>
                <div className="hidden md:block overflow-x-auto">
                  <table className="w-full text-left font-table-cell text-table-cell min-w-[1100px]">
                    <VendorTableHead>
                      <VendorTh>Bill &amp; date</VendorTh>
                      <VendorTh>Supplier / invoice</VendorTh>
                      <VendorTh>Branch</VendorTh>
                      <VendorTh align="right">Bill total</VendorTh>
                      <VendorTh align="right">Paid</VendorTh>
                      <VendorTh align="right">Outstanding</VendorTh>
                      <VendorTh align="center">Receipt</VendorTh>
                      <VendorTh align="center">Settlement</VendorTh>
                      <VendorTh align="center">Open</VendorTh>
                    </VendorTableHead>
                    <tbody className="divide-y divide-surface-container-low">
                      {rows.map((bill) => (
                        <tr
                          key={bill.id}
                          className="hover:bg-surface-container-low/50 transition-colors"
                        >
                          <td className="py-space-md px-space-md">
                            <span className="flex flex-col">
                              <span className="font-label-md text-label-md font-semibold text-on-surface">
                                {bill.bill_number}
                              </span>
                              <span className="font-body-sm text-body-sm text-on-surface-variant">
                                {formatDate(bill.bill_date)} · {bill.item_count} lines
                              </span>
                            </span>
                          </td>
                          <td className="py-space-md px-space-md">
                            <span className="flex flex-col min-w-0">
                              <span className="font-label-md text-label-md text-on-surface truncate">
                                {bill.supplier_name}
                              </span>
                              <span className="font-body-sm text-body-sm text-on-surface-variant">
                                {bill.supplier_invoice_ref}
                              </span>
                            </span>
                          </td>
                          <td className="py-space-md px-space-md">
                            <VendorBadge>{bill.branch_code}</VendorBadge>
                          </td>
                          <td className="py-space-md px-space-md text-right font-medium text-on-surface">
                            {formatCurrency(bill.total_amount)}
                          </td>
                          <td className="py-space-md px-space-md text-right text-on-surface-variant">
                            {formatCurrency(bill.paid_amount)}
                          </td>
                          <td className="py-space-md px-space-md text-right">
                            <span
                              className={
                                Number(bill.outstanding_amount) > 0
                                  ? "font-semibold text-error"
                                  : "font-semibold text-on-tertiary-container"
                              }
                            >
                              {formatCurrency(bill.outstanding_amount)}
                            </span>
                          </td>
                          <td className="py-space-md px-space-md text-center">
                            <VendorBadge
                              tone={bill.received ? "success" : "secondary"}
                              icon={bill.received ? "check_circle" : "pending"}
                            >
                              {bill.received ? "Received" : "Pending"}
                            </VendorBadge>
                          </td>
                          <td className="py-space-md px-space-md text-center">
                            <VendorBadge
                              tone={
                                bill.settlement_status === "paid"
                                  ? "success"
                                  : bill.settlement_status === "unpaid"
                                    ? "danger"
                                    : "dark"
                              }
                            >
                              {settlementStatusLabel(bill.settlement_status)}
                            </VendorBadge>
                          </td>
                          <td className="py-space-md px-space-md text-center">
                            <Link
                              to={`/vendor-bills/${bill.id}`}
                              className="inline-flex items-center gap-1 text-secondary font-label-sm text-label-sm font-semibold"
                            >
                              Open
                              <VendorIcon name="arrow_forward" className="text-[16px]" />
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="md:hidden divide-y divide-surface-container-low">
                  {rows.map((bill) => (
                    <article key={bill.id} className="p-space-md flex flex-col gap-space-sm">
                      <div className="flex items-start justify-between gap-space-sm">
                        <div className="flex flex-col">
                          <strong className="font-label-md text-label-md text-on-surface">
                            {bill.bill_number}
                          </strong>
                          <span className="font-body-sm text-body-sm text-on-surface-variant">
                            {formatDate(bill.bill_date)} · {bill.branch_code}
                          </span>
                        </div>
                        <VendorBadge tone={bill.received ? "success" : "secondary"}>
                          {bill.received ? "Received" : "Pending receipt"}
                        </VendorBadge>
                      </div>
                      <p className="font-body-md text-body-md text-on-surface">
                        {bill.supplier_name}
                      </p>
                      <p className="font-body-sm text-body-sm text-on-surface-variant">
                        Invoice {bill.supplier_invoice_ref} · {settlementStatusLabel(bill.settlement_status)}
                      </p>
                      <div className="grid grid-cols-3 gap-space-xs">
                        <div className="rounded-lg bg-surface-container-low p-space-xs">
                          <span className="block font-label-sm text-label-sm text-on-surface-variant">Total</span>
                          <strong className="font-label-md text-label-md text-on-surface">
                            {formatCurrency(bill.total_amount)}
                          </strong>
                        </div>
                        <div className="rounded-lg bg-surface-container-low p-space-xs">
                          <span className="block font-label-sm text-label-sm text-on-surface-variant">Paid</span>
                          <strong className="font-label-md text-label-md text-on-surface">
                            {formatCurrency(bill.paid_amount)}
                          </strong>
                        </div>
                        <div className="rounded-lg bg-error-container/40 p-space-xs">
                          <span className="block font-label-sm text-label-sm text-on-error-container">Balance</span>
                          <strong className="font-label-md text-label-md text-error">
                            {formatCurrency(bill.outstanding_amount)}
                          </strong>
                        </div>
                      </div>
                      <Link
                        to={`/vendor-bills/${bill.id}`}
                        className="h-9 rounded-lg bg-secondary text-on-secondary font-label-sm text-label-sm inline-flex items-center justify-center gap-1"
                      >
                        View bill details
                        <VendorIcon name="arrow_forward" className="text-[16px]" />
                      </Link>
                    </article>
                  ))}
                </div>
              </>
            )}
          </VendorSectionCard>
        </div>
      </div>
    </AppShell>
  );
}
