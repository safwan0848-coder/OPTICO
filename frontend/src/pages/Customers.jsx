import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  customerBranchCode,
  formatCustomerDate,
  getCustomerCapabilities,
  handleUnauthorized,
  readApiError,
} from "../customerHelpers";

const PAGE_SIZE = 10;

function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
}

export default function CustomersPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const user = useMemo(() => getStoredUser(), []);
  const capabilities = getCustomerCapabilities(user);

  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState(location.state?.flash || "");
  const [page, setPage] = useState(1);

  const loadCustomers = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = debouncedQuery ? { q: debouncedQuery } : {};
      const { data } = await api.get("/customers/", { params });
      setRows(Array.isArray(data) ? data : []);
      setPage(1);
    } catch (err) {
      if (!handleUnauthorized(err, navigate)) {
        setRows([]);
        setError(readApiError(err, "Unable to load the customer directory."));
      }
    } finally {
      setLoading(false);
    }
  }, [debouncedQuery, navigate]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    loadCustomers();
  }, [loadCustomers]);

  useEffect(() => {
    if (!location.state?.flash) return;
    setFlash(location.state.flash);
    navigate(location.pathname, { replace: true, state: null });
  }, [location.pathname, location.state, navigate]);

  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const visibleRows = rows.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);
  const activeCount = rows.filter((row) => row.is_active !== false).length;
  const branchCount = new Set(rows.map((row) => customerBranchCode(row)).filter(Boolean)).size;

  function changePage(nextPage) {
    setPage(Math.min(Math.max(nextPage, 1), totalPages));
  }

  return (
    <AppShell>
      <div className="customer-page">
        <nav className="customer-breadcrumb" aria-label="Breadcrumb">
          <span>Customers &amp; prescriptions</span>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Customer directory</span>
        </nav>

        <header className="customer-header">
          <div>
            <p className="customer-eyebrow">Shared customer master</p>
            <h1>Customer Directory &amp; Accounts</h1>
            <p className="customer-subtitle">
              Find a customer by name or phone across every branch, then open the shared
              profile or register a new customer at your assigned branch.
            </p>
          </div>
          <div className="customer-header-actions">
            {capabilities.canManageCustomers ? (
              <Link className="customer-primary" to="/customers/new">
                <span aria-hidden="true">+</span> Register customer
              </Link>
            ) : (
              <span className="customer-read-only">Directory is read-only for your role</span>
            )}
          </div>
        </header>

        {flash && (
          <div className="customer-flash" role="status">
            <span>{flash}</span>
            <button type="button" onClick={() => setFlash("")} aria-label="Dismiss message">
              ×
            </button>
          </div>
        )}

        <section className="customer-kpis" aria-label="Customer summary">
          <article className="customer-kpi">
            <p>Customers found</p>
            <strong>{rows.length}</strong>
            <span>Shared records matching the current search</span>
          </article>
          <article className="customer-kpi">
            <p>Active</p>
            <strong>{activeCount}</strong>
            <span>Records available for new transactions</span>
          </article>
          <article className="customer-kpi">
            <p>Origin branches</p>
            <strong>{branchCount}</strong>
            <span>Branches represented in the result</span>
          </article>
          <article className="customer-kpi">
            <p>Your scope</p>
            <strong>{user?.branch?.code || "All"}</strong>
            <span>{user?.branch?.name || "Chain-wide read access"}</span>
          </article>
        </section>

        <section className="customer-toolbar" aria-label="Customer search">
          <label className="customer-search">
            <span>Search by name or phone</span>
            <input
              type="search"
              value={query}
              placeholder="e.g. Rajesh Kumar or 9876543210"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <button className="customer-secondary" type="button" onClick={loadCustomers}>
            Refresh
          </button>
          {debouncedQuery && (
            <button className="customer-text-link" type="button" onClick={() => setQuery("")}>
              Clear search
            </button>
          )}
        </section>

        {error && (
          <div className="customer-alert" role="alert">
            <span>{error}</span>
            <button className="customer-alert-retry" type="button" onClick={loadCustomers}>
              Retry
            </button>
          </div>
        )}

        <section className="customer-table-card">
          {loading ? (
            <div className="customer-loading" role="status">
              Loading customers…
            </div>
          ) : rows.length === 0 ? (
            <div className="customer-empty">
              <span className="customer-empty-icon" aria-hidden="true">◎</span>
              <h2>{debouncedQuery ? "No customers found" : "No customers registered yet"}</h2>
              <p>
                {debouncedQuery
                  ? "Try a different name or phone number. Search covers the full customer master."
                  : "Register the first customer to start the shared customer directory."}
              </p>
              <div className="customer-empty-actions">
                {debouncedQuery && (
                  <button className="customer-secondary" type="button" onClick={() => setQuery("")}>
                    Clear search
                  </button>
                )}
                {capabilities.canManageCustomers && (
                  <Link className="customer-primary" to="/customers/new">
                    Register customer
                  </Link>
                )}
              </div>
            </div>
          ) : (
            <>
              <div className="customer-table-scroll">
                <table className="customer-table">
                  <thead>
                    <tr>
                      <th>Customer</th>
                      <th>Phone</th>
                      <th>Email</th>
                      <th>Origin</th>
                      <th>Status</th>
                      <th>Registered</th>
                      <th className="customer-actions-col">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleRows.map((row) => (
                      <tr key={row.id}>
                        <td>
                          <Link className="customer-identity" to={`/customers/${row.id}`}>
                            <span className="customer-avatar" aria-hidden="true">
                              {initials(row.name)}
                            </span>
                            <span>
                              <strong>{row.name}</strong>
                              <small>Customer #{row.id}</small>
                            </span>
                          </Link>
                        </td>
                        <td className="customer-mono">{row.phone || "—"}</td>
                        <td>{row.email || "—"}</td>
                        <td>
                          <span className="customer-branch-pill">
                            {customerBranchCode(row) || "—"}
                          </span>
                        </td>
                        <td>
                          <span
                            className={
                              row.is_active === false
                                ? "customer-status customer-status-inactive"
                                : "customer-status customer-status-active"
                            }
                          >
                            {row.is_active === false ? "Inactive" : "Active"}
                          </span>
                        </td>
                        <td>{formatCustomerDate(row.created_at)}</td>
                        <td className="customer-row-actions">
                          <Link className="customer-link" to={`/customers/${row.id}`}>
                            View
                          </Link>
                          {capabilities.canManageCustomers && (
                            <Link className="customer-link" to={`/customers/${row.id}/edit`}>
                              Edit
                            </Link>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="customer-card-list">
                {visibleRows.map((row) => (
                  <article className="customer-list-card" key={row.id}>
                    <div className="customer-list-card-head">
                      <Link className="customer-identity" to={`/customers/${row.id}`}>
                        <span className="customer-avatar" aria-hidden="true">
                          {initials(row.name)}
                        </span>
                        <span>
                          <strong>{row.name}</strong>
                          <small>{customerBranchCode(row) || "No branch"}</small>
                        </span>
                      </Link>
                      <span
                        className={
                          row.is_active === false
                            ? "customer-status customer-status-inactive"
                            : "customer-status customer-status-active"
                        }
                      >
                        {row.is_active === false ? "Inactive" : "Active"}
                      </span>
                    </div>
                    <dl>
                      <div><dt>Phone</dt><dd className="customer-mono">{row.phone || "—"}</dd></div>
                      <div><dt>Email</dt><dd>{row.email || "—"}</dd></div>
                      <div><dt>Registered</dt><dd>{formatCustomerDate(row.created_at)}</dd></div>
                    </dl>
                    <div className="customer-card-actions">
                      <Link className="customer-secondary" to={`/customers/${row.id}`}>
                        View profile
                      </Link>
                      {capabilities.canManageCustomers && (
                        <Link className="customer-link" to={`/customers/${row.id}/edit`}>
                          Edit
                        </Link>
                      )}
                    </div>
                  </article>
                ))}
              </div>

              <footer className="customer-pagination">
                <span>
                  Showing {(currentPage - 1) * PAGE_SIZE + 1}–
                  {Math.min(currentPage * PAGE_SIZE, rows.length)} of {rows.length}
                </span>
                <div>
                  <button
                    type="button"
                    className="customer-secondary"
                    disabled={currentPage === 1}
                    onClick={() => changePage(currentPage - 1)}
                  >
                    Previous
                  </button>
                  <span>Page {currentPage} of {totalPages}</span>
                  <button
                    type="button"
                    className="customer-secondary"
                    disabled={currentPage === totalPages}
                    onClick={() => changePage(currentPage + 1)}
                  >
                    Next
                  </button>
                </div>
              </footer>
            </>
          )}
        </section>

        <p className="customer-footnote">
          Customer records are shared across branches. Branch-assigned staff can search
          every customer, while operational history remains role-scoped and is not shown
          here.
        </p>
      </div>
    </AppShell>
  );
}
