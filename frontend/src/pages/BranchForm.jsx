import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import AppShell from "../components/AppShell";
import "../branch-management.css";

const EMPTY_BRANCH = {
  name: "",
  code: "",
  address: "",
  phone: "",
  invoice_prefix: "",
};

function errorText(error) {
  const data = error.response?.data;
  if (!data) return "Unable to save branch. Please try again.";
  if (typeof data.detail === "string") return data.detail;
  return Object.entries(data)
    .map(([field, messages]) => `${field.replaceAll("_", " ")}: ${Array.isArray(messages) ? messages.join(" ") : messages}`)
    .join(" · ");
}

export default function BranchFormPage() {
  const { id } = useParams();
  const editing = Boolean(id);
  const navigate = useNavigate();
  const [branch, setBranch] = useState(EMPTY_BRANCH);
  const [allBranches, setAllBranches] = useState([]);
  const [loading, setLoading] = useState(editing);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    Promise.all([
      api.get("/branches/?include_inactive=true"),
      editing ? api.get(`/branches/${id}/`) : Promise.resolve({ data: EMPTY_BRANCH }),
    ]).then(([listResponse, branchResponse]) => {
      if (!live) return;
      setAllBranches(listResponse.data);
      setBranch(editing ? branchResponse.data : EMPTY_BRANCH);
    }).catch((err) => {
      if (live) setError(err.response?.data?.detail || "Unable to load branch details.");
    }).finally(() => {
      if (live) setLoading(false);
    });
    return () => { live = false; };
  }, [editing, id]);

  const suggestedPrefix = useMemo(() => {
    const first = [...(branch.name || "").trim()].find((character) => /[\p{L}\p{N}]/u.test(character));
    const base = (first || branch.code?.[0] || "B").toUpperCase();
    let suggestion = base;
    let suffix = 2;
    const taken = new Set(allBranches
      .filter((item) => item.id !== branch.id)
      .map((item) => item.invoice_prefix?.toUpperCase()));
    while (taken.has(suggestion)) {
      suggestion = `${base}${suffix}`;
      suffix += 1;
    }
    return suggestion;
  }, [allBranches, branch.code, branch.id, branch.name]);

  function update(field, value) {
    setBranch((current) => ({ ...current, [field]: value }));
  }

  async function submit(event) {
    event.preventDefault();
    setError("");
    setSaving(true);
    const payload = {
      name: branch.name.trim(),
      code: branch.code.trim().toUpperCase(),
      address: branch.address.trim(),
      phone: branch.phone.trim(),
      invoice_prefix: branch.invoice_prefix.trim().toUpperCase() || suggestedPrefix,
    };
    try {
      if (editing) await api.patch(`/branches/${id}/`, payload);
      else await api.post("/branches/", payload);
      navigate("/settings/branches", { replace: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return <AppShell><div className="branch-form-page"><div className="branch-form-card">Loading branch…</div></div></AppShell>;
  }

  return (
    <AppShell contentClassName="branch-page-shell">
      <div className="branch-form-page">
        <div className="branch-form-back-row">
          <Link to="/settings/branches">← Back to Branches</Link>
          <span>Node Provisioning</span>
        </div>
        <header className="branch-form-heading">
          <div>
            <span className="branch-eyebrow"><span aria-hidden="true">▣</span> Branch Registry</span>
            <h1>{editing ? `Edit Branch — ${branch.name || "Branch"}` : "Add New Branch"}</h1>
            <p>{editing
              ? "Update location details and invoice numbering for this branch."
              : "Register a branch location and configure its unique invoice series."}</p>
          </div>
          {editing && (
            <span className={`branch-status ${branch.is_active ? "is-active" : "is-inactive"}`}>
              <i /> {branch.is_active ? "Active Node" : "Inactive Node"}
            </span>
          )}
        </header>

        {error && <div className="branch-alert" role="alert">{error}</div>}

        <div className="branch-form-layout">
          <section className="branch-form-card">
            <div className="branch-form-card-heading">
              <span className="branch-form-icon" aria-hidden="true">⌂</span>
              <div>
                <h2>Branch Credentials &amp; Identity</h2>
                <p>Details used in branch operations and invoice records.</p>
              </div>
            </div>
            <form className="branch-form" onSubmit={submit}>
              <div className="branch-fields-two">
                <label>
                  Branch Name <b>*</b>
                  <input required maxLength="120" value={branch.name || ""} onChange={(event) => update("name", event.target.value)} placeholder="e.g. Calicut Beach Road" />
                  <small>Official trading name shown on invoices.</small>
                </label>
                <label>
                  Branch Code <b>*</b>
                  <input required maxLength="16" value={branch.code || ""} onChange={(event) => update("code", event.target.value.toUpperCase())} placeholder="e.g. BR-CLT-01" />
                  <small>Unique identifier used for branch operations.</small>
                </label>
              </div>
              <label>
                Contact Phone
                <input type="tel" maxLength="32" value={branch.phone || ""} onChange={(event) => update("phone", event.target.value)} placeholder="+91 00000 00000" />
              </label>
              <label>
                Dispensary Physical Address
                <textarea rows="3" value={branch.address || ""} onChange={(event) => update("address", event.target.value)} placeholder="Shop number, building, street, city, state, postal code" />
              </label>

              <div className="branch-prefix-panel">
                <div className="branch-prefix-heading">
                  <label htmlFor="branch-invoice-prefix">Invoice Prefix <b>*</b></label>
                  <button type="button" onClick={() => update("invoice_prefix", suggestedPrefix)}>
                    ✦ Suggested: {suggestedPrefix} · apply
                  </button>
                </div>
                <input
                  id="branch-invoice-prefix"
                  required
                  maxLength="8"
                  value={branch.invoice_prefix || ""}
                  onChange={(event) => update("invoice_prefix", event.target.value.toUpperCase())}
                  placeholder={suggestedPrefix}
                />
                <small>Unique across branches. Changing it affects future invoices only; issued invoice numbers stay unchanged.</small>
              </div>

              <div className="branch-form-footer">
                <span>Fields marked * are required</span>
                <div>
                  <Link className="branch-cancel-button" to="/settings/branches">Cancel</Link>
                  <button className="branch-primary-button" disabled={saving} type="submit">
                    {saving ? "Saving…" : editing ? "Save Changes" : "Create Branch"}
                  </button>
                </div>
              </div>
            </form>
          </section>

          <aside className="branch-form-aside">
            <section className="branch-aside-card">
              <span className="branch-aside-icon" aria-hidden="true">✓</span>
              <h2>Unique Invoice Prefixes</h2>
              <p>Each branch uses its own prefix to identify the source of newly issued invoices.</p>
              <div className="branch-series-list">
                {allBranches.filter((item) => item.id !== branch.id).slice(0, 4).map((item) => (
                  <div key={item.id}><span>{item.name}</span><code>{item.invoice_prefix}</code></div>
                ))}
                <div className="branch-new-series"><span>{branch.name || "New branch"}</span><code>{branch.invoice_prefix || suggestedPrefix}</code></div>
              </div>
              <small>Already-issued invoice numbers are preserved if branch details change.</small>
            </section>
            <section className="branch-policy-card">
              <strong>Branch access policy</strong>
              <p>Only Super Admins can manage branch records. New stock entries and POS invoices must use active branches.</p>
            </section>
          </aside>
        </div>
      </div>
    </AppShell>
  );
}
