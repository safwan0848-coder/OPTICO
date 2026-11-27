import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  displayPrescriptionValue,
  formatPrescriptionDate,
  formatPrescriptionTimestamp,
  getPrescriptionCapabilities,
  handleUnauthorized,
  prescriptionSourceLabel,
  readApiError,
} from "../prescriptionHelpers";

const EYE_ROWS = [
  { prefix: "od", label: "Right eye (OD)" },
  { prefix: "os", label: "Left eye (OS)" },
];

const OPTICAL_COLUMNS = [
  { field: "sph", label: "SPH" },
  { field: "cyl", label: "CYL" },
  { field: "axis", label: "AXIS" },
  { field: "add", label: "ADD" },
];

function DetailItem({ label, children, mono = false }) {
  return (
    <div className="customer-detail-item">
      <dt>{label}</dt>
      <dd className={mono ? "customer-mono" : undefined}>{children || "—"}</dd>
    </div>
  );
}

function PermissionPanel() {
  return (
    <AppShell>
      <div className="customer-page">
        <nav className="customer-breadcrumb" aria-label="Breadcrumb">
          <Link to="/customers">Customer directory</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Prescription details</span>
        </nav>
        <section className="customer-panel customer-permission" role="alert">
          <h1>Prescription history is not available for your account</h1>
          <p>
            Reading optical history requires the explicit
            <code> core.view_prescription</code> permission. Customer access, role and Super
            Admin status do not grant it.
          </p>
          <Link className="customer-secondary" to="/customers">
            Back to customer directory
          </Link>
        </section>
      </div>
    </AppShell>
  );
}

export default function PrescriptionDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const capabilities = getPrescriptionCapabilities(getStoredUser());

  const [record, setRecord] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retryKey, setRetryKey] = useState(0);

  useEffect(() => {
    if (!capabilities.canView) return undefined;
    let active = true;
    setLoading(true);
    setError("");
    api
      .get(`/prescriptions/${id}/`)
      .then(({ data }) => {
        if (active) setRecord(data);
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setError(
          err?.response?.status === 404
            ? "That prescription could not be found in your branch scope."
            : err?.response?.status === 403
              ? readApiError(err, "You are not authorized to read this prescription.")
              : readApiError(err, "Unable to load this prescription."),
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [capabilities.canView, id, navigate, retryKey]);

  if (!capabilities.canView) return <PermissionPanel />;

  return (
    <AppShell>
      <div className="customer-page">
        <nav className="customer-breadcrumb" aria-label="Breadcrumb">
          <Link to="/customers">Customer directory</Link>
          <span aria-hidden="true">›</span>
          {record ? (
            <Link to={`/customers/${record.customer}`}>{record.customer_name}</Link>
          ) : (
            <span>Prescription details</span>
          )}
          <span aria-hidden="true">›</span>
          <span aria-current="page">{record?.reference || "Prescription"}</span>
        </nav>

        {loading ? (
          <div className="customer-loading" role="status">Loading prescription…</div>
        ) : error || !record ? (
          <div className="customer-alert" role="alert">
            <span>{error || "Unable to load this prescription."}</span>
            <button
              className="customer-alert-retry"
              type="button"
              onClick={() => setRetryKey((key) => key + 1)}
            >
              Retry
            </button>
          </div>
        ) : (
          <>
            <header className="customer-header">
              <div>
                <p className="customer-eyebrow">Optical prescription</p>
                <h1>{record.reference}</h1>
                <p className="customer-subtitle">
                  {record.customer_name} · {formatPrescriptionDate(record.prescription_date)} ·{" "}
                  {prescriptionSourceLabel(record.source)}
                </p>
              </div>
              <div className="customer-header-actions">
                {capabilities.canRecord && (
                  <Link
                    className="customer-primary"
                    to={`/customers/${record.customer}/prescriptions/${record.id}/correct`}
                  >
                    Record correction
                  </Link>
                )}
                <Link className="customer-secondary" to={`/customers/${record.customer}`}>
                  Back to profile
                </Link>
              </div>
            </header>

            {record.supersedes && (
              <div className="customer-warning" role="status">
                <span>
                  This is a correction of{" "}
                  <Link className="customer-text-link" to={`/prescriptions/${record.supersedes}`}>
                    {record.supersedes_reference || `RX-${String(record.supersedes).padStart(6, "0")}`}
                  </Link>
                  . The original record remains unchanged.
                </span>
              </div>
            )}

            <div className="customer-profile-grid rx-details-grid">
              <section className="customer-panel">
                <div className="customer-panel-head">
                  <h2>Record details</h2>
                  <p>Read-only values saved with this prescription version.</p>
                </div>
                <dl className="customer-detail-grid">
                  <DetailItem label="Reference" mono>{record.reference}</DetailItem>
                  <DetailItem label="Prescription date">
                    {formatPrescriptionDate(record.prescription_date)}
                  </DetailItem>
                  <DetailItem label="Source">
                    {prescriptionSourceLabel(record.source)}
                  </DetailItem>
                  <DetailItem label="Recording branch">
                    {record.branch_name
                      ? `${record.branch_name} (${record.branch_code})`
                      : record.branch_code}
                  </DetailItem>
                  <DetailItem label="Correction status">
                    {record.supersedes
                      ? `Correction of ${record.supersedes_reference || "prior record"}`
                      : "Original record"}
                  </DetailItem>
                  <DetailItem label="PD (mm)">
                    {displayPrescriptionValue(record.pd)}
                  </DetailItem>
                </dl>
              </section>

              <aside className="customer-panel customer-info-card">
                <h2>Audit trail</h2>
                <dl className="customer-detail-grid">
                  <DetailItem label="Recorded by">{record.created_by}</DetailItem>
                  <DetailItem label="Recorded on">
                    {formatPrescriptionTimestamp(record.created_at)}
                  </DetailItem>
                </dl>
              </aside>

              <section className="customer-panel rx-optical-panel">
                <div className="customer-panel-head">
                  <h2>Lens prescription</h2>
                  <p>Blank values remain blank; explicit zeroes are shown as supplied.</p>
                </div>
                <div className="rx-readonly-table-scroll">
                  <table className="rx-readonly-table">
                    <thead>
                      <tr>
                        <th scope="col">Eye</th>
                        {OPTICAL_COLUMNS.map((column) => (
                          <th scope="col" key={column.field}>{column.label}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {EYE_ROWS.map(({ prefix, label }) => (
                        <tr key={prefix}>
                          <th scope="row">{label}</th>
                          {OPTICAL_COLUMNS.map((column) => (
                            <td key={column.field} className="customer-mono">
                              {displayPrescriptionValue(record[`${prefix}_${column.field}`])}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="rx-readonly-pd">
                  <span>PD (mm)</span>
                  <strong className="customer-mono">{displayPrescriptionValue(record.pd)}</strong>
                </div>
              </section>

              <section className="customer-panel">
                <div className="customer-panel-head">
                  <h2>Notes</h2>
                </div>
                <p className="rx-notes">{record.notes || "No notes recorded."}</p>
              </section>
            </div>
          </>
        )}
      </div>
    </AppShell>
  );
}
