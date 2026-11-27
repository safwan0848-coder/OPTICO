import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  customerBranchCode,
  customerBranchName,
  formatCustomerDate,
  getCustomerCapabilities,
  handleUnauthorized,
  readApiError,
} from "../customerHelpers";

function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
}

function DetailItem({ label, children, mono = false }) {
  return (
    <div className="customer-detail-item">
      <dt>{label}</dt>
      <dd className={mono ? "customer-mono" : undefined}>{children || "—"}</dd>
    </div>
  );
}

export default function CustomerDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const user = useMemo(() => getStoredUser(), []);
  const capabilities = getCustomerCapabilities(user);

  const [customer, setCustomer] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notFound, setNotFound] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [flash, setFlash] = useState(location.state?.flash || "");

  const loadCustomer = useCallback(async () => {
    setLoading(true);
    setError("");
    setNotFound(false);
    try {
      const { data } = await api.get(`/customers/${id}/`);
      setCustomer(data);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      if (err?.response?.status === 404) {
        setNotFound(true);
        setError("This customer could not be found.");
      } else {
        setError(readApiError(err, "Unable to load this customer."));
      }
    } finally {
      setLoading(false);
    }
  }, [id, navigate]);

  useEffect(() => {
    loadCustomer();
  }, [loadCustomer, reloadKey]);

  useEffect(() => {
    if (!location.state?.flash) return;
    setFlash(location.state.flash);
    navigate(location.pathname, { replace: true, state: null });
  }, [location.pathname, location.state, navigate]);

  if (loading) {
    return (
      <AppShell>
        <div className="customer-page">
          <div className="customer-loading" role="status">
            Loading customer profile…
          </div>
        </div>
      </AppShell>
    );
  }

  if (notFound) {
    return (
      <AppShell>
        <div className="customer-page">
          <nav className="customer-breadcrumb" aria-label="Breadcrumb">
            <Link to="/customers">Customer directory</Link>
            <span aria-hidden="true">›</span>
            <span aria-current="page">Customer not found</span>
          </nav>
          <section className="customer-panel customer-empty" role="alert">
            <span className="customer-empty-icon" aria-hidden="true">◎</span>
            <h1>Customer not found</h1>
            <p>{error}</p>
            <div className="customer-empty-actions">
              <button className="customer-secondary" type="button" onClick={() => setReloadKey((key) => key + 1)}>
                Retry
              </button>
              <Link className="customer-primary" to="/customers">
                Back to directory
              </Link>
            </div>
          </section>
        </div>
      </AppShell>
    );
  }

  if (error || !customer) {
    return (
      <AppShell>
        <div className="customer-page">
          <nav className="customer-breadcrumb" aria-label="Breadcrumb">
            <Link to="/customers">Customer directory</Link>
            <span aria-hidden="true">›</span>
            <span aria-current="page">Customer profile</span>
          </nav>
          <div className="customer-alert" role="alert">
            <span>{error || "Unable to load this customer."}</span>
            <button className="customer-alert-retry" type="button" onClick={() => setReloadKey((key) => key + 1)}>
              Retry
            </button>
          </div>
        </div>
      </AppShell>
    );
  }

  const branchCode = customerBranchCode(customer);
  const branchName = customerBranchName(customer);

  return (
    <AppShell>
      <div className="customer-page">
        <nav className="customer-breadcrumb" aria-label="Breadcrumb">
          <Link to="/customers">Customer directory</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">{customer.name}</span>
        </nav>

        {flash && (
          <div className="customer-flash" role="status">
            <span>{flash}</span>
            <button type="button" onClick={() => setFlash("")} aria-label="Dismiss message">
              ×
            </button>
          </div>
        )}

        <section className="customer-profile-hero">
          <div className="customer-profile-identity">
            <span className="customer-profile-avatar" aria-hidden="true">
              {initials(customer.name)}
            </span>
            <div>
              <p className="customer-eyebrow">Shared customer profile</p>
              <h1>{customer.name}</h1>
              <p className="customer-subtitle">
                Customer #{customer.id} · Originating branch {branchCode || "—"}
              </p>
            </div>
          </div>
          <div className="customer-profile-actions">
            <span className="customer-status customer-status-active">
              {customer.is_active === false ? "Inactive" : "Active"}
            </span>
            {capabilities.canManageCustomers && (
              <Link className="customer-primary" to={`/customers/${customer.id}/edit`}>
                Edit profile
              </Link>
            )}
          </div>
        </section>

        <div className="customer-profile-grid">
          <section className="customer-panel">
            <div className="customer-panel-head">
              <h2>Contact details</h2>
              <p>Stored on the shared customer master and available across branches.</p>
            </div>
            <dl className="customer-detail-grid">
              <DetailItem label="Phone number" mono>
                {customer.phone ? (
                  <a href={`tel:${customer.phone}`}>{customer.phone}</a>
                ) : (
                  "—"
                )}
              </DetailItem>
              <DetailItem label="Email address">
                {customer.email ? (
                  <a href={`mailto:${customer.email}`}>{customer.email}</a>
                ) : (
                  "—"
                )}
              </DetailItem>
              <div className="customer-detail-item customer-detail-item-full">
                <dt>Address</dt>
                <dd>{customer.address || "—"}</dd>
              </div>
            </dl>
          </section>

          <section className="customer-panel">
            <div className="customer-panel-head">
              <h2>Branch &amp; record status</h2>
              <p>The originating branch is recorded once and cannot be changed.</p>
            </div>
            <dl className="customer-detail-grid">
              <DetailItem label="Originating branch">
                {branchCode ? `${branchName} (${branchCode})` : "—"}
              </DetailItem>
              <DetailItem label="Record status">
                <span
                  className={
                    customer.is_active === false
                      ? "customer-status customer-status-inactive"
                      : "customer-status customer-status-active"
                  }
                >
                  {customer.is_active === false ? "Inactive" : "Active"}
                </span>
              </DetailItem>
              <DetailItem label="Customer ID" mono>
                #{customer.id}
              </DetailItem>
            </dl>
          </section>

          <section className="customer-panel">
            <div className="customer-panel-head">
              <h2>Record history</h2>
              <p>Audit information maintained by the customer directory.</p>
            </div>
            <dl className="customer-detail-grid">
              <DetailItem label="Created by">{customer.created_by}</DetailItem>
              <DetailItem label="Created on">
                {formatCustomerDate(customer.created_at, true)}
              </DetailItem>
              <DetailItem label="Last updated by">{customer.updated_by}</DetailItem>
              <DetailItem label="Last updated on">
                {formatCustomerDate(customer.updated_at, true)}
              </DetailItem>
            </dl>
          </section>

          <aside className="customer-panel customer-scope-note">
            <h2>What this profile contains</h2>
            <p>
              This shared profile stores contact details, the originating branch and audit
              information only. Prescriptions, invoices, payments and balances are not part
              of the customer directory.
            </p>
            <Link className="customer-link" to="/customers">
              Return to customer directory →
            </Link>
          </aside>
        </div>
      </div>
    </AppShell>
  );
}
