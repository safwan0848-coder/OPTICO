import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  customerBranchCode,
  getCustomerCapabilities,
  handleUnauthorized,
  isValidPhoneInput,
  mapCustomerFieldErrors,
  normalizePhone,
  readApiError,
} from "../customerHelpers";

const EMPTY_FORM = { name: "", phone: "", email: "", address: "", branch: "" };

function validateCustomer(values, capabilities) {
  const errors = {};
  if (values.name.trim().length < 2) {
    errors.name = "Enter at least two characters.";
  }
  if (!isValidPhoneInput(values.phone)) {
    errors.phone = "Use 8–15 digits. Spaces, +, - and brackets are allowed.";
  }
  if (values.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(values.email.trim())) {
    errors.email = "Enter a valid email address.";
  }
  if (capabilities.canSelectBranch && !values.branch) {
    errors.branch = "Select an originating branch for this customer.";
  }
  return errors;
}

function DuplicateMatches({ state }) {
  if (!state.checked || (!state.exact.length && !state.possible.length)) return null;

  return (
    <section className="customer-duplicate" aria-live="polite">
      <div className="customer-duplicate-head">
        <span className="customer-duplicate-icon" aria-hidden="true">!</span>
        <div>
          <h2>Check for an existing customer</h2>
          <p>
            Customer records are shared across branches. Review these matches before
            registering a duplicate.
          </p>
        </div>
      </div>

      {state.exact.length > 0 && (
        <div className="customer-duplicate-group">
          <h3>Exact phone match</h3>
          {state.exact.map((match) => (
            <div className="customer-match-row" key={match.id}>
              <div>
                <strong>{match.name}</strong>
                <span>
                  {match.phone} · {match.originating_branch || "Branch"}
                </span>
              </div>
              <Link className="customer-link" to={`/customers/${match.id}`}>
                View profile
              </Link>
            </div>
          ))}
        </div>
      )}

      {state.possible.length > 0 && (
        <div className="customer-duplicate-group">
          <h3>Possible matches</h3>
          {state.possible.map((match) => (
            <div className="customer-match-row" key={match.id}>
              <div>
                <strong>{match.name}</strong>
                <span>
                  {match.phone} · {match.originating_branch || "Branch"}
                </span>
              </div>
              <Link className="customer-link" to={`/customers/${match.id}`}>
                View profile
              </Link>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export default function CustomerFormPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const editing = Boolean(id);
  const user = getStoredUser();
  const capabilities = getCustomerCapabilities(user);

  const [branches, setBranches] = useState([]);
  const [form, setForm] = useState(EMPTY_FORM);
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [formWarning, setFormWarning] = useState("");
  const [loading, setLoading] = useState(editing);
  const [submitting, setSubmitting] = useState(false);
  const [notFound, setNotFound] = useState(false);
  const [duplicate, setDuplicate] = useState({
    checked: false,
    exact: [],
    possible: [],
    acknowledged: false,
  });
  const submitLock = useRef(false);

  const handleFailure = useCallback(
    (err, fallback) => {
      if (handleUnauthorized(err, navigate)) return;
      if (err?.response?.status === 404) {
        setNotFound(true);
        setFormError("That customer could not be found.");
        return;
      }
      setFormError(readApiError(err, fallback));
    },
    [navigate],
  );

  useEffect(() => {
    if (!capabilities.canManageCustomers) return undefined;
    let active = true;
    api
      .get("/branches/")
      .then(({ data }) => {
        if (active) setBranches(Array.isArray(data) ? data : []);
      })
      .catch((err) => {
        if (active && !handleUnauthorized(err, navigate)) {
          setFormError(readApiError(err, "Unable to load branches."));
        }
      });
    return () => {
      active = false;
    };
  }, [capabilities.canManageCustomers, navigate]);

  useEffect(() => {
    if (!editing || !capabilities.canManageCustomers) return undefined;
    let active = true;
    setLoading(true);
    api
      .get(`/customers/${id}/`)
      .then(({ data }) => {
        if (!active) return;
        setForm({
          name: data.name || "",
          phone: data.phone || "",
          email: data.email || "",
          address: data.address || "",
          branch: capabilities.canSelectBranch ? customerBranchCode(data) : "",
        });
        setNotFound(false);
      })
      .catch((err) => {
        if (active) handleFailure(err, "Unable to load this customer.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [capabilities.canManageCustomers, capabilities.canSelectBranch, editing, handleFailure, id]);

  function updateField(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => ({ ...current, [field]: undefined }));
    if (field === "name" || field === "phone") {
      setDuplicate({ checked: false, exact: [], possible: [], acknowledged: false });
    }
  }

  const saveCustomer = useCallback(async () => {
    if (submitLock.current) return;
    submitLock.current = true;
    setSubmitting(true);
    setFormError("");

    const payload = {
      name: form.name.trim(),
      phone: normalizePhone(form.phone),
      email: form.email.trim(),
      address: form.address.trim(),
    };
    if (capabilities.canSelectBranch) payload.branch = form.branch;

    try {
      const { data } = editing
        ? await api.patch(`/customers/${id}/`, payload)
        : await api.post("/customers/", payload);
      navigate(`/customers/${data.id}`, {
        replace: true,
        state: {
          flash: editing
            ? "Customer profile updated."
            : "Customer registered successfully.",
        },
      });
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;

      if (err?.response?.status === 409) {
        const match = err.response?.data?.match;
        setDuplicate({
          checked: true,
          exact: match ? [match] : [],
          possible: [],
          acknowledged: false,
        });
        setFormError(
          err.response?.data?.detail ||
            "A customer with this phone number already exists.",
        );
      } else if (err?.response?.status === 400 && err.response?.data) {
        const mapped = mapCustomerFieldErrors(err.response.data);
        setFieldErrors(mapped);
        if (err.response.data.detail) setFormError(err.response.data.detail);
      } else {
        setFormError(
          readApiError(err, editing ? "Unable to update this customer." : "Unable to register this customer."),
        );
      }
    } finally {
      submitLock.current = false;
      setSubmitting(false);
    }
  }, [capabilities.canSelectBranch, editing, form, id, navigate]);

  async function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;

    const errors = validateCustomer(form, capabilities);
    setFieldErrors(errors);
    setFormError("");
    setFormWarning("");
    if (Object.keys(errors).length > 0) {
      const firstField = Object.keys(errors)[0];
      document.getElementById(`customer-${firstField}`)?.focus();
      return;
    }

    if (!editing && !duplicate.acknowledged) {
      try {
        const { data } = await api.post("/customers/duplicate-check/", {
          name: form.name.trim(),
          phone: normalizePhone(form.phone),
        });
        const exact = (data.exact_matches || []).filter(
          (match) => String(match.id) !== String(id || ""),
        );
        const possible = (data.possible_matches || []).filter(
          (match) => String(match.id) !== String(id || ""),
        );

        if (exact.length > 0) {
          setDuplicate({ checked: true, exact, possible, acknowledged: false });
          setFormError("This phone number is already registered. View the existing customer instead.");
          return;
        }

        if (possible.length > 0 && !duplicate.acknowledged) {
          setDuplicate({ checked: true, exact, possible, acknowledged: false });
          setFormWarning("Possible matches found. Review them, or continue if this is a new customer.");
          return;
        }

        setDuplicate({ checked: true, exact: [], possible, acknowledged: true });
      } catch (err) {
        if (handleUnauthorized(err, navigate)) return;
        setFormError(readApiError(err, "Unable to check for duplicate customers."));
        return;
      }
    }

    saveCustomer();
  }

  if (!capabilities.canManageCustomers) {
    return (
      <AppShell>
        <div className="customer-page">
          <nav className="customer-breadcrumb" aria-label="Breadcrumb">
            <Link to="/customers">Customer directory</Link>
            <span aria-hidden="true">›</span>
            <span aria-current="page">{editing ? "Edit customer" : "Register customer"}</span>
          </nav>
          <section className="customer-panel customer-permission" role="alert">
            <h1>Customer records are read-only for your account</h1>
            <p>
              Assigned branch staff, Shop Managers and Super Admin accounts can register
              or edit customers. Your account can still search the shared directory.
            </p>
            <Link className="customer-secondary" to="/customers">
              Back to directory
            </Link>
          </section>
        </div>
      </AppShell>
    );
  }

  if (loading) {
    return (
      <AppShell>
        <div className="customer-page">
          <div className="customer-loading" role="status">
            Loading customer details…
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
            <h1>Customer not found</h1>
            <p>{formError || "This customer may have been removed or is unavailable."}</p>
            <Link className="customer-primary" to="/customers">
              Back to directory
            </Link>
          </section>
        </div>
      </AppShell>
    );
  }

  const assignedBranchLabel = user?.branch
    ? `${user.branch.code} · ${user.branch.name}`
    : "No branch assigned";

  return (
    <AppShell>
      <div className="customer-page">
        <nav className="customer-breadcrumb" aria-label="Breadcrumb">
          <Link to="/customers">Customer directory</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">{editing ? "Edit customer" : "Register customer"}</span>
        </nav>

        <header className="customer-header">
          <div>
            <p className="customer-eyebrow">Customers &amp; prescriptions</p>
            <h1>{editing ? "Edit Customer" : "Register New Customer"}</h1>
            <p className="customer-subtitle">
              Customer records are shared across the chain. The originating branch is
              recorded once and cannot be changed later.
            </p>
          </div>
          <Link className="customer-secondary" to={editing ? `/customers/${id}` : "/customers"}>
            Cancel
          </Link>
        </header>

        {formError && (
          <div className="customer-alert" role="alert">
            <span>{formError}</span>
          </div>
        )}

        {formWarning && (
          <div className="customer-warning" role="status">
            <span>{formWarning}</span>
          </div>
        )}

        <div className="customer-form-layout">
          <form className="customer-form" onSubmit={handleSubmit} noValidate>
            <section className="customer-panel">
              <div className="customer-panel-head">
                <h2>Customer details</h2>
                <p>Name and phone are required. Other details can be added later.</p>
              </div>

              <div className="customer-form-grid">
                <label className="customer-field" htmlFor="customer-name">
                  <span>Full name <em>*</em></span>
                  <input
                    id="customer-name"
                    value={form.name}
                    maxLength={150}
                    autoComplete="name"
                    placeholder="e.g. Rajesh Kumar"
                    aria-invalid={Boolean(fieldErrors.name)}
                    aria-describedby={fieldErrors.name ? "customer-name-error" : undefined}
                    onChange={(event) => updateField("name", event.target.value)}
                  />
                  {fieldErrors.name && (
                    <small className="customer-field-error" id="customer-name-error" role="alert">
                      {fieldErrors.name}
                    </small>
                  )}
                </label>

                <label className="customer-field" htmlFor="customer-phone">
                  <span>Phone number <em>*</em></span>
                  <input
                    id="customer-phone"
                    value={form.phone}
                    inputMode="tel"
                    autoComplete="tel"
                    placeholder="e.g. +91 98765 43210"
                    aria-invalid={Boolean(fieldErrors.phone)}
                    aria-describedby={
                      fieldErrors.phone ? "customer-phone-error" : "customer-phone-hint"
                    }
                    onChange={(event) => updateField("phone", event.target.value)}
                  />
                  <small className="customer-field-hint" id="customer-phone-hint">
                    Digits only are stored. +91 and 00 prefixes are accepted.
                  </small>
                  {fieldErrors.phone && (
                    <small className="customer-field-error" id="customer-phone-error" role="alert">
                      {fieldErrors.phone}
                    </small>
                  )}
                </label>

                <label className="customer-field" htmlFor="customer-email">
                  <span>Email address</span>
                  <input
                    id="customer-email"
                    type="email"
                    value={form.email}
                    autoComplete="email"
                    placeholder="name@example.com"
                    aria-invalid={Boolean(fieldErrors.email)}
                    aria-describedby={fieldErrors.email ? "customer-email-error" : undefined}
                    onChange={(event) => updateField("email", event.target.value)}
                  />
                  {fieldErrors.email && (
                    <small className="customer-field-error" id="customer-email-error" role="alert">
                      {fieldErrors.email}
                    </small>
                  )}
                </label>

                <label className="customer-field customer-field-full" htmlFor="customer-address">
                  <span>Address</span>
                  <textarea
                    id="customer-address"
                    value={form.address}
                    rows={3}
                    autoComplete="street-address"
                    placeholder="Flat, street, city, PIN code"
                    aria-invalid={Boolean(fieldErrors.address)}
                    aria-describedby={fieldErrors.address ? "customer-address-error" : undefined}
                    onChange={(event) => updateField("address", event.target.value)}
                  />
                  {fieldErrors.address && (
                    <small className="customer-field-error" id="customer-address-error" role="alert">
                      {fieldErrors.address}
                    </small>
                  )}
                </label>

                {capabilities.canSelectBranch ? (
                  <label className="customer-field" htmlFor="customer-branch">
                    <span>Originating branch <em>*</em></span>
                    <select
                      id="customer-branch"
                      value={form.branch}
                      aria-invalid={Boolean(fieldErrors.branch)}
                      aria-describedby={fieldErrors.branch ? "customer-branch-error" : undefined}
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
                      <small className="customer-field-error" id="customer-branch-error" role="alert">
                        {fieldErrors.branch}
                      </small>
                    )}
                  </label>
                ) : (
                  <label className="customer-field">
                    <span>Originating branch</span>
                    <input className="customer-static-input" value={assignedBranchLabel} readOnly />
                    <small className="customer-field-hint">
                      Your assigned branch is applied automatically.
                    </small>
                  </label>
                )}
              </div>
            </section>

            <DuplicateMatches state={duplicate} />

            <div className="customer-form-actions">
              <button className="customer-primary" type="submit" disabled={submitting}>
                {submitting
                  ? "Saving…"
                  : editing
                    ? "Save changes"
                    : "Register customer"}
              </button>
              {duplicate.checked &&
                duplicate.possible.length > 0 &&
                duplicate.exact.length === 0 &&
                !duplicate.acknowledged && (
                  <button
                    className="customer-secondary"
                    type="button"
                    disabled={submitting}
                    onClick={() => {
                      setDuplicate((current) => ({ ...current, acknowledged: true }));
                      setFormWarning("");
                      window.setTimeout(() => saveCustomer(), 0);
                    }}
                  >
                    Continue anyway
                  </button>
                )}
              <Link className="customer-text-link" to={editing ? `/customers/${id}` : "/customers"}>
                Discard changes
              </Link>
            </div>
          </form>

          <aside className="customer-form-aside">
            <section className="customer-panel customer-info-card">
              <h2>Shared customer master</h2>
              <p>
                Search by name or phone across every branch. Exact duplicate phone
                numbers are blocked chain-wide to keep one shared customer record.
              </p>
            </section>
            <section className="customer-panel customer-info-card">
              <h2>Profile scope</h2>
              <p>
                This screen stores contact details and the originating branch only.
                Prescriptions, invoices and payments are not part of this record.
              </p>
            </section>
          </aside>
        </div>
      </div>
    </AppShell>
  );
}
