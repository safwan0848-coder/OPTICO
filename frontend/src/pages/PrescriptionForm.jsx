import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  EMPTY_PRESCRIPTION_FORM,
  buildPrescriptionPayload,
  formatPrescriptionDate,
  getPrescriptionCapabilities,
  handleUnauthorized,
  mapPrescriptionFieldErrors,
  prescriptionFormFromRecord,
  readApiError,
  validatePrescriptionForm,
} from "../prescriptionHelpers";

const EYES = [
  { prefix: "od", label: "Right eye (OD)" },
  { prefix: "os", label: "Left eye (OS)" },
];

const OPTICAL_LABELS = [
  { field: "sph", label: "SPH", hint: "0.25 increments" },
  { field: "cyl", label: "CYL", hint: "0.25 increments" },
  { field: "axis", label: "AXIS", hint: "0–180°" },
  { field: "add", label: "ADD", hint: "0.25 increments" },
];

function FormField({ id, label, value, error, hint, onChange, ...inputProps }) {
  return (
    <label className="customer-field" htmlFor={id}>
      <span>{label}</span>
      <input
        id={id}
        value={value}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-error` : hint ? `${id}-hint` : undefined}
        onChange={(event) => onChange(event.target.value)}
        {...inputProps}
      />
      {hint && (
        <small className="customer-field-hint" id={`${id}-hint`}>
          {hint}
        </small>
      )}
      {error && (
        <small className="customer-field-error" id={`${id}-error`} role="alert">
          {error}
        </small>
      )}
    </label>
  );
}

function PermissionPanel() {
  return (
    <AppShell>
      <div className="customer-page">
        <nav className="customer-breadcrumb" aria-label="Breadcrumb">
          <Link to="/customers">Customer directory</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Record prescription</span>
        </nav>
        <section className="customer-panel customer-permission" role="alert">
          <h1>Prescription recording is not available for your account</h1>
          <p>
            Recording optical prescriptions requires the explicit
            <code> core.add_prescription</code> permission. Customer-write access, role and
            Super Admin status do not grant it.
          </p>
          <Link className="customer-secondary" to="/customers">
            Back to customer directory
          </Link>
        </section>
      </div>
    </AppShell>
  );
}

export default function PrescriptionFormPage() {
  const { customerId, prescriptionId } = useParams();
  const navigate = useNavigate();
  const user = getStoredUser();
  const capabilities = getPrescriptionCapabilities(user);
  const correcting = Boolean(prescriptionId);

  const [form, setForm] = useState(EMPTY_PRESCRIPTION_FORM);
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [customer, setCustomer] = useState(null);
  const [prior, setPrior] = useState(null);
  const [branches, setBranches] = useState([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [notFound, setNotFound] = useState(false);
  const submitLock = useRef(false);

  useEffect(() => {
    if (!capabilities.canRecord) return undefined;
    let active = true;
    setLoading(true);
    setFormError("");
    setNotFound(false);

    (async () => {
      try {
        const requests = [api.get(`/customers/${customerId}/`)];
        if (capabilities.canSelectBranch) requests.push(api.get("/branches/"));
        if (correcting) requests.push(api.get(`/prescriptions/${prescriptionId}/`));

        const responses = await Promise.all(requests);
        if (!active) return;
        setCustomer(responses[0].data);

        let index = 1;
        if (capabilities.canSelectBranch) {
          const data = Array.isArray(responses[index]?.data) ? responses[index].data : [];
          setBranches(data.filter((branch) => branch.is_active !== false));
          index += 1;
        } else {
          setBranches([]);
        }

        if (correcting) {
          const record = responses[index]?.data;
          if (!record || String(record.customer) !== String(customerId)) {
            setNotFound(true);
            setFormError("That prescription does not belong to this customer.");
            return;
          }
          setPrior(record);
          setForm(prescriptionFormFromRecord(record));
        } else {
          setPrior(null);
          setForm({ ...EMPTY_PRESCRIPTION_FORM });
        }
      } catch (err) {
        if (!active || handleUnauthorized(err, navigate)) return;
        if (err?.response?.status === 404) {
          setNotFound(true);
          setFormError(
            correcting
              ? "That prescription could not be found."
              : "That customer could not be found.",
          );
        } else if (err?.response?.status === 403) {
          setFormError(readApiError(err, "You are not authorized to access this prescription."));
        } else {
          setFormError(readApiError(err, "Unable to load prescription details."));
        }
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
  }, [capabilities.canRecord, capabilities.canSelectBranch, correcting, customerId, navigate, prescriptionId]);

  function updateField(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => ({ ...current, [field]: undefined }));
    if (field !== "branch") setFormError("");
  }

  const savePrescription = useCallback(async () => {
    if (submitLock.current) return;
    submitLock.current = true;
    setSubmitting(true);
    setFormError("");

    const payload = buildPrescriptionPayload(form, customerId, {
      includeBranch: capabilities.canSelectBranch,
      supersedes: correcting ? prescriptionId : null,
    });

    try {
      const { data } = await api.post("/prescriptions/", payload);
      navigate(`/customers/${customerId}`, {
        replace: true,
        state: {
          flash: correcting
            ? `Correction ${data.reference} recorded. The original record is unchanged.`
            : `External prescription ${data.reference} recorded.`,
          prescriptionSaved: true,
        },
      });
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      if (err?.response?.status === 400 && err.response?.data) {
        setFieldErrors(mapPrescriptionFieldErrors(err.response.data));
        if (err.response.data.detail) setFormError(err.response.data.detail);
      } else {
        setFormError(
          readApiError(
            err,
            correcting ? "Unable to record this correction." : "Unable to record this prescription.",
          ),
        );
      }
    } finally {
      submitLock.current = false;
      setSubmitting(false);
    }
  }, [capabilities.canSelectBranch, correcting, customerId, form, navigate, prescriptionId]);

  function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;

    const errors = validatePrescriptionForm(form, capabilities);
    setFieldErrors(errors);
    setFormError("");
    if (Object.keys(errors).length > 0) {
      document.getElementById(`rx-${Object.keys(errors)[0].replaceAll("_", "-")}`)?.focus();
      return;
    }
    savePrescription();
  }

  if (!capabilities.canRecord) return <PermissionPanel />;

  const assignedBranch = user?.branch
    ? `${user.branch.code} · ${user.branch.name}`
    : "No branch assigned";

  return (
    <AppShell>
      <div className="customer-page">
        <nav className="customer-breadcrumb" aria-label="Breadcrumb">
          <Link to="/customers">Customer directory</Link>
          <span aria-hidden="true">›</span>
          <Link to={`/customers/${customerId}`}>{customer?.name || "Customer profile"}</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">
            {correcting ? "Record correction" : "Record external prescription"}
          </span>
        </nav>

        <header className="customer-header">
          <div>
            <p className="customer-eyebrow">Customers &amp; prescriptions</p>
            <h1>{correcting ? "Record Correction" : "Record External Prescription"}</h1>
            <p className="customer-subtitle">
              {correcting
                ? "Values are copied into a new prescription version. The prior record stays unchanged."
                : "Save an externally supplied prescription against an existing customer."}
            </p>
          </div>
          <Link className="customer-secondary" to={`/customers/${customerId}`}>
            Cancel
          </Link>
        </header>

        {prior && (
          <div className="customer-warning" role="status">
            <span>
              Correcting {prior.reference} dated {formatPrescriptionDate(prior.prescription_date)}.
              Saving creates a new record linked to this one.
            </span>
          </div>
        )}

        {formError && (
          <div className="customer-alert" role="alert">
            <span>{formError}</span>
          </div>
        )}

        {loading ? (
          <div className="customer-loading" role="status">Loading prescription form…</div>
        ) : notFound ? (
          <section className="customer-panel customer-empty" role="alert">
            <h1>Record unavailable</h1>
            <p>{formError || "The requested record could not be found."}</p>
            <Link className="customer-primary" to={`/customers/${customerId}`}>
              Back to customer profile
            </Link>
          </section>
        ) : (
          <div className="customer-form-layout">
            <form className="customer-form" onSubmit={handleSubmit} noValidate>
              <section className="customer-panel">
                <div className="customer-panel-head">
                  <h2>Prescription details</h2>
                  <p>The date, source and recording branch are stored with this version.</p>
                </div>
                <div className="customer-form-grid">
                  <FormField
                    id="rx-prescription-date"
                    label="Prescription date"
                    type="date"
                    value={form.prescription_date}
                    error={fieldErrors.prescription_date}
                    onChange={(value) => updateField("prescription_date", value)}
                  />
                  {capabilities.canSelectBranch ? (
                    <label className="customer-field" htmlFor="rx-branch">
                      <span>Recording branch</span>
                      <select
                        id="rx-branch"
                        value={form.branch}
                        aria-invalid={Boolean(fieldErrors.branch)}
                        aria-describedby={fieldErrors.branch ? "rx-branch-error" : undefined}
                        onChange={(event) => updateField("branch", event.target.value)}
                      >
                        <option value="">Select a branch</option>
                        {branches.map((branch) => (
                          <option key={branch.id} value={branch.code}>
                            {branch.name} ({branch.code})
                          </option>
                        ))}
                      </select>
                      {fieldErrors.branch && (
                        <small className="customer-field-error" id="rx-branch-error" role="alert">
                          {fieldErrors.branch}
                        </small>
                      )}
                    </label>
                  ) : (
                    <label className="customer-field">
                      <span>Recording branch</span>
                      <input className="customer-static-input" value={assignedBranch} readOnly />
                      <small className="customer-field-hint">
                        Your assigned branch is applied automatically.
                      </small>
                    </label>
                  )}
                  <label className="customer-field">
                    <span>Source</span>
                    <input className="customer-static-input" value="External prescription" readOnly />
                  </label>
                  <label className="customer-field">
                    <span>Customer</span>
                    <input
                      className="customer-static-input"
                      value={customer?.name || `Customer #${customerId}`}
                      readOnly
                    />
                  </label>
                </div>
              </section>

              <section className="customer-panel">
                <div className="customer-panel-head">
                  <h2>Optical values</h2>
                  <p>Leave a value blank when it was not supplied. Enter 0 explicitly when zero was supplied.</p>
                </div>

                <div className="rx-eye-grid">
                  {EYES.map(({ prefix, label }) => (
                    <fieldset className="rx-eye-card" key={prefix}>
                      <legend>{label}</legend>
                      <div className="rx-eye-values">
                        {OPTICAL_LABELS.map(({ field, label: fieldLabel, hint }) => {
                          const name = `${prefix}_${field}`;
                          const id = `rx-${name.replaceAll("_", "-")}`;
                          return (
                            <FormField
                              key={name}
                              id={id}
                              label={fieldLabel}
                              value={form[name]}
                              error={fieldErrors[name]}
                              hint={hint}
                              inputMode="decimal"
                              autoComplete="off"
                              placeholder="—"
                              onChange={(value) => updateField(name, value)}
                            />
                          );
                        })}
                      </div>
                    </fieldset>
                  ))}
                </div>

                <div className="rx-extra-grid">
                  <FormField
                    id="rx-pd"
                    label="PD (mm)"
                    value={form.pd}
                    error={fieldErrors.pd}
                    hint="Optional · up to one decimal place"
                    inputMode="decimal"
                    autoComplete="off"
                    placeholder="e.g. 63.5"
                    onChange={(value) => updateField("pd", value)}
                  />
                </div>
              </section>

              <section className="customer-panel">
                <div className="customer-panel-head">
                  <h2>Notes</h2>
                  <p>Optional context from the external prescription.</p>
                </div>
                <label className="customer-field" htmlFor="rx-notes">
                  <span>Notes</span>
                  <textarea
                    id="rx-notes"
                    value={form.notes}
                    rows={4}
                    maxLength={2000}
                    placeholder="e.g. External doctor, refraction date or special instructions"
                    aria-invalid={Boolean(fieldErrors.notes)}
                    onChange={(event) => updateField("notes", event.target.value)}
                  />
                  {fieldErrors.notes && (
                    <small className="customer-field-error" role="alert">
                      {fieldErrors.notes}
                    </small>
                  )}
                </label>
              </section>

              <div className="customer-form-actions">
                <button className="customer-primary" type="submit" disabled={submitting}>
                  {submitting
                    ? "Saving…"
                    : correcting
                      ? "Save correction"
                      : "Save external prescription"}
                </button>
                <Link className="customer-text-link" to={`/customers/${customerId}`}>
                  Discard
                </Link>
              </div>
            </form>

            <aside className="customer-form-aside">
              <section className="customer-panel customer-info-card">
                <h2>Blank is not zero</h2>
                <p>
                  An empty field is saved as not supplied. Enter <code>0</code> when the
                  prescription explicitly records zero.
                </p>
              </section>
              <section className="customer-panel customer-info-card">
                <h2>Append-only corrections</h2>
                <p>
                  Corrections create a new linked version. The original values and its reference
                  remain in the history for audit.
                </p>
              </section>
              <section className="customer-panel customer-info-card">
                <h2>Branch scope</h2>
                <p>
                  {capabilities.canSelectBranch
                    ? "Select the active branch where this prescription is being recorded."
                    : "This prescription is recorded at your assigned branch; the server enforces that scope."}
                </p>
              </section>
            </aside>
          </div>
        )}
      </div>
    </AppShell>
  );
}
