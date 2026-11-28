import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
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
  formatApiError,
  handleUnauthorized,
  initials,
} from "../vendorPurchaseHelpers";

export default function SuppliersPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const user = useMemo(() => getStoredUser(), []);
  const canWrite = canVendorWrite(user);

  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api
      .get("/suppliers/")
      .then(({ data }) => {
        if (active) setRows(Array.isArray(data) ? data : []);
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setError(formatApiError(err, "Unable to load the vendor directory."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [navigate, reloadKey]);

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return rows;
    return rows.filter((supplier) =>
      [supplier.name, supplier.code, supplier.gstin, supplier.phone, supplier.email, supplier.address]
        .some((value) => String(value || "").toLowerCase().includes(needle)),
    );
  }, [query, rows]);

  const withGstin = rows.filter((supplier) => supplier.gstin).length;
  const withContact = rows.filter((supplier) => supplier.phone || supplier.email).length;
  const notice = location.state?.notice;

  function retry() {
    setReloadKey((key) => key + 1);
  }

  return (
    <AppShell contentClassName="app-content-vendor">
      <div className="pos-page vendor-page">
        <div className="vendor-container">
          <VendorHeading
            breadcrumb={[
              { label: "Procurement" },
              { label: "Vendor Directory & Suppliers", current: true },
            ]}
            title="Vendor Directory & Supplier Accounts"
            badge={
              <VendorBadge icon="verified" tone="success">
                Shared master
              </VendorBadge>
            }
            description="Verified frame manufacturers, lens labs, contact-lens distributors, and ancillary suppliers available for vendor bills."
            actions={
              canWrite ? (
                <Link
                  to="/vendor-bills/new"
                  className="inline-flex items-center gap-space-xs h-9 px-space-md rounded-lg bg-primary-container text-on-primary hover:bg-inverse-surface font-label-md text-label-md shadow-sm transition-colors"
                >
                  <VendorIcon name="add_circle" />
                  New vendor bill
                </Link>
              ) : null
            }
          />

          {error && (
            <VendorAlert tone="error" icon="error" title="Vendor directory unavailable">
              {error}
              <button
                type="button"
                className="ml-space-sm underline font-semibold"
                onClick={retry}
              >
                Retry
              </button>
            </VendorAlert>
          )}
          {notice && <VendorAlert tone="notice" icon="check_circle">{notice}</VendorAlert>}

          <section
            className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-space-md mb-space-lg"
            aria-label="Supplier summary"
          >
            <VendorStatCard
              label="Suppliers on file"
              value={String(rows.length).padStart(2, "0")}
              unit="active"
              hint="Available on new bills"
              icon="storefront"
            />
            <VendorStatCard
              label="Tax identity recorded"
              value={String(withGstin).padStart(2, "0")}
              unit="GSTIN"
              hint="Displayed on supplier details"
              icon="receipt_long"
              tone="soft"
            />
            <VendorStatCard
              label="Contactable accounts"
              value={String(withContact).padStart(2, "0")}
              unit="vendors"
              hint="Phone or email on record"
              icon="support_agent"
              tone="success"
            />
            <VendorStatCard
              label="Bill creation"
              value={canWrite ? "Enabled" : "Read only"}
              unit={canWrite ? "manager" : "staff"}
              hint={canWrite ? "Your role can record bills" : "Ask a manager to post bills"}
              icon={canWrite ? "verified" : "lock"}
              tone={canWrite ? "dark" : "danger"}
            />
          </section>

          <section className="flex flex-col gap-space-sm p-space-md rounded-xl bg-surface-container-lowest shadow-sm mb-space-lg">
            <div className="grid grid-cols-1 md:grid-cols-12 gap-space-sm">
              <div className="md:col-span-8 relative flex items-center">
                <VendorIcon
                  name="search"
                  className="absolute left-space-md text-[18px] text-on-surface-variant pointer-events-none"
                />
                <input
                  className={`${vendorInputClass} pl-10`}
                  placeholder="Search by supplier name, code, GSTIN, phone, or email…"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  aria-label="Search suppliers"
                />
              </div>
              <div className="md:col-span-4 flex items-center justify-between font-body-sm text-body-sm text-on-surface-variant">
                <span>
                  Showing <strong className="text-on-surface">{visible.length}</strong> of {rows.length}
                </span>
                <span className="flex items-center gap-1">
                  <span className="w-2 h-2 rounded-full bg-secondary" />
                  Shared across branches
                </span>
              </div>
            </div>
          </section>

          <VendorSectionCard
            title="Supplier master"
            subtitle="Code, tax identity, contact details, and billing shortcuts"
            actions={<VendorBadge>{visible.length} rows</VendorBadge>}
          >
            {loading ? (
              <VendorLoading label="Loading supplier accounts…" />
            ) : visible.length === 0 ? (
              <VendorEmptyState
                icon="storefront"
                title={rows.length ? "No suppliers matched" : "No active suppliers"}
                description={
                  rows.length
                    ? "Clear the search to see the full vendor directory."
                    : "Add a supplier master record before creating vendor bills."
                }
                action={
                  rows.length ? (
                    <button
                      type="button"
                      onClick={() => setQuery("")}
                      className="h-9 px-space-md rounded-lg bg-secondary text-on-secondary font-label-md text-label-md"
                    >
                      Clear search
                    </button>
                  ) : null
                }
              />
            ) : (
              <>
                <div className="hidden md:block overflow-x-auto">
                  <table className="w-full text-left font-table-cell text-table-cell min-w-[980px]">
                    <VendorTableHead>
                      <VendorTh>Vendor ID &amp; legal entity</VendorTh>
                      <VendorTh>Primary contact</VendorTh>
                      <VendorTh>Tax identity</VendorTh>
                      <VendorTh>Address</VendorTh>
                      <VendorTh align="center">Status</VendorTh>
                      <VendorTh align="center">Actions</VendorTh>
                    </VendorTableHead>
                    <tbody className="divide-y divide-surface-container-low">
                      {visible.map((supplier) => (
                        <tr
                          key={supplier.id}
                          className="hover:bg-surface-container-low/50 transition-colors"
                        >
                          <td className="py-space-md px-space-md">
                            <div className="flex items-start gap-space-sm">
                              <span className="w-9 h-9 rounded-lg bg-surface-container-high text-secondary flex items-center justify-center shrink-0 font-label-sm font-bold">
                                {initials(supplier.name)}
                              </span>
                              <span className="flex flex-col min-w-0">
                                <span className="font-headline-md text-[14px] text-on-surface">
                                  {supplier.name}
                                </span>
                                <span className="font-label-sm text-label-sm text-on-surface-variant">
                                  {supplier.code}
                                </span>
                              </span>
                            </div>
                          </td>
                          <td className="py-space-md px-space-md">
                            <span className="flex flex-col">
                              <span className="font-label-md text-label-md text-on-surface">
                                {supplier.phone || "—"}
                              </span>
                              <span className="font-body-sm text-body-sm text-secondary truncate">
                                {supplier.email || "No email on file"}
                              </span>
                            </span>
                          </td>
                          <td className="py-space-md px-space-md">
                            <span className="px-space-xs py-0.5 rounded bg-surface-container font-label-sm text-[11px] text-on-surface-variant">
                              {supplier.gstin || "Not recorded"}
                            </span>
                          </td>
                          <td className="py-space-md px-space-md text-body-sm text-body-sm text-on-surface-variant max-w-xs truncate">
                            {supplier.address || "—"}
                          </td>
                          <td className="py-space-md px-space-md text-center">
                            <VendorBadge tone={supplier.is_active ? "success" : "neutral"}>
                              {supplier.is_active ? "Active" : "Inactive"}
                            </VendorBadge>
                          </td>
                          <td className="py-space-md px-space-md">
                            <div className="flex items-center justify-center gap-1">
                              <Link
                                to={`/vendor-bills?supplier=${supplier.id}`}
                                className="p-1 rounded hover:bg-surface-container-high text-on-surface-variant hover:text-on-surface transition-colors"
                                title="View bills"
                              >
                                <VendorIcon name="receipt_long" />
                              </Link>
                              {canWrite && (
                                <Link
                                  to={`/vendor-bills/new?supplier=${supplier.id}`}
                                  className="p-1 rounded hover:bg-surface-container-high text-secondary transition-colors"
                                  title="Create bill"
                                >
                                  <VendorIcon name="add_shopping_cart" />
                                </Link>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="md:hidden divide-y divide-surface-container-low">
                  {visible.map((supplier) => (
                    <article key={supplier.id} className="p-space-md flex flex-col gap-space-sm">
                      <div className="flex items-start gap-space-sm">
                        <span className="w-10 h-10 rounded-lg bg-surface-container-high text-secondary flex items-center justify-center shrink-0 font-label-sm font-bold">
                          {initials(supplier.name)}
                        </span>
                        <div className="flex flex-col min-w-0">
                          <strong className="font-label-md text-label-md text-on-surface">
                            {supplier.name}
                          </strong>
                          <span className="font-body-sm text-body-sm text-on-surface-variant">
                            {supplier.code} · {supplier.gstin || "No GSTIN"}
                          </span>
                        </div>
                      </div>
                      <p className="font-body-sm text-body-sm text-on-surface-variant">
                        {supplier.phone || "No phone"} · {supplier.email || "No email"}
                      </p>
                      <div className="flex items-center gap-space-xs">
                        <Link
                          to={`/vendor-bills?supplier=${supplier.id}`}
                          className="h-9 px-space-md rounded-lg bg-surface-container-low text-on-surface font-label-sm text-label-sm inline-flex items-center gap-1"
                        >
                          <VendorIcon name="receipt_long" className="text-[16px]" />
                          View bills
                        </Link>
                        {canWrite && (
                          <Link
                            to={`/vendor-bills/new?supplier=${supplier.id}`}
                            className="h-9 px-space-md rounded-lg bg-secondary text-on-secondary font-label-sm text-label-sm inline-flex items-center gap-1"
                          >
                            <VendorIcon name="add_shopping_cart" className="text-[16px]" />
                            New bill
                          </Link>
                        )}
                      </div>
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
