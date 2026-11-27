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
import {
  correctionStatus,
  correctionStatusKind,
  formatPrescriptionDate,
  getPrescriptionCapabilities,
  prescriptionSourceLabel,
} from "../prescriptionHelpers";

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

function CorrectionStatus({ row, rows }) {
  return (
    <span className={`rx-status rx-status-${correctionStatusKind(row, rows)}`}>
      {correctionStatus(row, rows)}
    </span>
  );
}

function PrescriptionHistoryPanel({ customerId, rows, loading, error, canView, canRecord, onRetry }) {
  const recordAction = canRecord ? (
    <Link className="customer-primary" to={`/customers/${customerId}/prescriptions/new`}>
      Record external prescription
    </Link>
  ) : null;

  return (
    <section className="customer-panel rx-history-panel">
      <div className="rx-history-head">
        <div>
          <h2>Historical prescription records</h2>
          <p>
            Archival ledger of saved optical versions. Open a record to review its values or
            record a correction.
          </p>
        </div>
        {canView && canRecord && recordAction}
      </div>

      {!canView ? (
        <div className="rx-history-state" role="status">
          <span className="customer-empty-icon" aria-hidden="true">⌁</span>
          <h3>History is not available for your account</h3>
          <p>
            Reading prescriptions requires the explicit <code>core.view_prescription</code>{" "}
            permission. This profile does not contain optical values.
          </p>
        </div>
      ) : loading ? (
        <div className="customer-loading rx-history-loading" role="status">
          Loading prescription history…
        </div>
      ) : error ? (
        <div className="customer-alert" role="alert">
          <span>{error}</span>
          <button className="customer-alert-retry" type="button" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : rows.length === 0 ? (
        <div className="rx-history-state" role="status">
          <span className="customer-empty-icon" aria-hidden="true">◎</span>
          <h3>No prescriptions recorded</h3>
          <p>
            An externally supplied prescription can be recorded against this customer when
            optical recording permission is available.
          </p>
          {recordAction}
        </div>
      ) : (
        <>
          <div className="rx-history-table-scroll">
            <table className="rx-history-table">
              <thead>
                <tr>
                  <th scope="col">Reference</th>
                  <th scope="col">Date</th>
                  <th scope="col">Source</th>
                  <th scope="col">Branch</th>
                  <th scope="col">Correction status</th>
                  <th scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td className="customer-mono">
                      <Link to={`/prescriptions/${row.id}`}>{row.reference}</Link>
                    </td>
                    <td>{formatPrescriptionDate(row.prescription_date)}</td>
                    <td>{prescriptionSourceLabel(row.source)}</td>
                    <td>
                      {row.branch_name ? `${row.branch_name} (${row.branch_code})` : row.branch_code}
                    </td>
                    <td><CorrectionStatus row={row} rows={rows} /></td>
                    <td className="rx-history-actions">
                      <Link className="customer-link" to={`/prescriptions/${row.id}`}>
                        View
                      </Link>
                      {canRecord && (
                        <Link
                          className="customer-link"
                          to={`/customers/${customerId}/prescriptions/${row.id}/correct`}
                        >
                          Correct
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="rx-history-card-list">
            {rows.map((row) => (
              <article className="rx-history-card" key={row.id}>
                <div className="rx-history-card-head">
                  <Link className="customer-mono" to={`/prescriptions/${row.id}`}>
                    {row.reference}
                  </Link>
                  <CorrectionStatus row={row} rows={rows} />
                </div>
                <dl>
                  <div>
                    <dt>Date</dt>
                    <dd>{formatPrescriptionDate(row.prescription_date)}</dd>
                  </div>
                  <div>
                    <dt>Source</dt>
                    <dd>{prescriptionSourceLabel(row.source)}</dd>
                  </div>
                  <div>
                    <dt>Branch</dt>
                    <dd>
                      {row.branch_name ? `${row.branch_name} (${row.branch_code})` : row.branch_code}
                    </dd>
                  </div>
                </dl>
                <div className="rx-history-card-actions">
                  <Link className="customer-link" to={`/prescriptions/${row.id}`}>View details</Link>
                  {canRecord && (
                    <Link
                      className="customer-link"
                      to={`/customers/${customerId}/prescriptions/${row.id}/correct`}
                    >
                      Record correction
                    </Link>
                  )}
                </div>
              </article>
            ))}
          </div>
        </>
      )}

      <p className="customer-footnote">
        Optical measurements are kept out of the general customer profile response and are
        loaded only through the authorized prescription endpoint.
      </p>
    </section>
  );
}

export default function CustomerDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const user = useMemo(() => getStoredUser(), []);
  const capabilities = getCustomerCapabilities(user);
  const prescriptionCapabilities = getPrescriptionCapabilities(user);

  const [customer, setCustomer] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notFound, setNotFound] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [flash, setFlash] = useState(location.state?.flash || "");
  const [history, setHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(prescriptionCapabilities.canView);
  const [historyError, setHistoryError] = useState("");
  const [historyReloadKey, setHistoryReloadKey] = useState(0);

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
    if (!prescriptionCapabilities.canView) return undefined;
    let active = true;
    setHistoryLoading(true);
    setHistoryError("");
    api
      .get("/prescriptions/", { params: { customer: id } })
      .then(({ data }) => {
        if (active) setHistory(Array.isArray(data) ? data : []);
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setHistoryError(
          err?.response?.status === 403
            ? readApiError(err, "You are not authorized to read this prescription history.")
            : readApiError(err, "Unable to load prescription history."),
        );
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });
    return () => {
      active = false;
    };
  }, [id, navigate, prescriptionCapabilities.canView, historyReloadKey]);

  useEffect(() => {
    if (!location.state?.flash) return;
    setFlash(location.state.flash);
    if (location.state.prescriptionSaved) {
      setHistoryReloadKey((key) => key + 1);
    }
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

          <PrescriptionHistoryPanel
            customerId={customer.id}
            rows={history}
            loading={historyLoading}
            error={historyError}
            canView={prescriptionCapabilities.canView}
            canRecord={prescriptionCapabilities.canRecord}
            onRetry={() => setHistoryReloadKey((key) => key + 1)}
          />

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
