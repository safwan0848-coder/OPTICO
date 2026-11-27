import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import api from "../api";
import AppShell from "../components/AppShell";
import "../branch-management.css";

export default function BranchesPage() {
  const [branches, setBranches] = useState([]);
  const [search, setSearch] = useState("");
  const [includeInactive, setIncludeInactive] = useState(true);
  const [pending, setPending] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async () => {
    setError("");
    try {
      const { data } = await api.get("/branches/?include_inactive=true");
      setBranches(data);
    } catch (err) {
      setError(err.response?.data?.detail || "Unable to load branches.");
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const visibleBranches = useMemo(() => {
    const query = search.trim().toLowerCase();
    return branches.filter((branch) => {
      if (!includeInactive && !branch.is_active) return false;
      return !query || [
        branch.name,
        branch.code,
        branch.address,
        branch.phone,
        branch.invoice_prefix,
      ].some((value) => (value || "").toLowerCase().includes(query));
    });
  }, [branches, includeInactive, search]);
  const activeCount = branches.filter((branch) => branch.is_active).length;

  async function applyStatus() {
    if (!pending) return;
    setBusy(true);
    setError("");
    try {
      await api.patch(`/branches/${pending.id}/`, {
        is_active: !pending.is_active,
      });
      setNotice(`${pending.name} ${pending.is_active ? "deactivated" : "reactivated"}.`);
      setPending(null);
      await refresh();
    } catch (err) {
      setError(err.response?.data?.detail || "Unable to update branch status.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell contentClassName="branch-page-shell">
      <div className="branch-page">
        <div className="branch-page-heading">
          <div>
            <span className="branch-eyebrow"><span aria-hidden="true">▣</span> Node Network Configuration</span>
            <h1>Branches</h1>
            <p>Manage optical retail locations, invoice sequencing, contact details, and operational status.</p>
          </div>
          <Link className="branch-primary-button" to="/settings/branches/new">
            <span aria-hidden="true">＋</span> Add Branch
          </Link>
        </div>

        {error && <div className="branch-alert" role="alert">{error}</div>}
        {notice && <div className="branch-success" role="status">{notice}</div>}

        <section className="branch-stat-grid" aria-label="Branch summary">
          <article className="branch-stat-card">
            <span>Total Physical Stores</span>
            <strong>{String(branches.length).padStart(2, "0")}</strong>
            <small>Registered locations</small>
          </article>
          <article className="branch-stat-card">
            <span>Active Operational Nodes</span>
            <strong>{String(activeCount).padStart(2, "0")}</strong>
            <small><i className="branch-status-dot" /> Available for new operations</small>
          </article>
          <article className="branch-stat-card">
            <span>Invoice Series</span>
            <strong>{branches.length ? "Unique" : "—"}</strong>
            <small>One prefix per branch</small>
          </article>
        </section>

        <section className="branch-table-card">
          <div className="branch-toolbar">
            <label className="branch-search">
              <span aria-hidden="true">⌕</span>
              <input
                aria-label="Search branches"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search branch, code, phone, prefix…"
              />
            </label>
            <label className="branch-toggle">
              <input
                type="checkbox"
                checked={includeInactive}
                onChange={(event) => setIncludeInactive(event.target.checked)}
              />
              <span className="branch-toggle-track" aria-hidden="true" />
              Include inactive branches
            </label>
          </div>

          <div className="branch-table-scroll">
            <table className="branch-table">
              <thead>
                <tr>
                  <th>Branch Name &amp; Address</th>
                  <th>Branch Code</th>
                  <th>Contact Phone</th>
                  <th>Invoice Prefix</th>
                  <th>Status</th>
                  <th className="branch-actions-heading">Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleBranches.map((branch) => (
                  <tr className={!branch.is_active ? "branch-inactive-row" : ""} key={branch.id}>
                    <td>
                      <div className="branch-name-cell">
                        <span className="branch-monogram">{branch.code.slice(0, 3)}</span>
                        <span>
                          <strong>{branch.name}</strong>
                          <small>{branch.address || "No address provided"}</small>
                        </span>
                      </div>
                    </td>
                    <td><code className="branch-code">{branch.code}</code></td>
                    <td>{branch.phone || "—"}</td>
                    <td><code className="branch-prefix">{branch.invoice_prefix}</code></td>
                    <td>
                      <span className={`branch-status ${branch.is_active ? "is-active" : "is-inactive"}`}>
                        <i /> {branch.is_active ? "Active" : "Inactive"}
                      </span>
                    </td>
                    <td>
                      <div className="branch-row-actions">
                        <Link className="branch-edit-button" to={`/settings/branches/${branch.id}`}>Edit</Link>
                        <button
                          className={branch.is_active ? "branch-status-button" : "branch-reactivate-button"}
                          onClick={() => setPending(branch)}
                          type="button"
                        >
                          {branch.is_active ? "Deactivate" : "Reactivate"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {!visibleBranches.length && (
                  <tr><td className="branch-empty" colSpan="6">
                    {branches.length ? "No branches match this search." : "No branches registered yet. Add a branch to begin."}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
          <footer className="branch-table-footer">
            Displaying {visibleBranches.length} of {branches.length} registered branches
            <span><i className="branch-status-dot" /> Active branches are available in operation selectors</span>
          </footer>
        </section>
      </div>

      {pending && (
        <div className="branch-modal-backdrop" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget && !busy) setPending(null);
        }}>
          <section className="branch-confirm-modal" role="dialog" aria-modal="true" aria-labelledby="branch-confirm-title">
            <span className={`branch-modal-icon ${pending.is_active ? "danger" : "safe"}`} aria-hidden="true">
              {pending.is_active ? "!" : "↻"}
            </span>
            <div>
              <span className="branch-modal-eyebrow">{pending.is_active ? "Operational status change" : "Restore operations"}</span>
              <h2 id="branch-confirm-title">{pending.is_active ? "Deactivate" : "Reactivate"} {pending.name}?</h2>
            </div>
            <p>
              {pending.is_active
                ? "This branch will be excluded from new stock entries and POS sales. Existing stock, audit history, and issued invoice numbers will be preserved."
                : "This branch will become available for new branch-scoped operations again. Its existing history and invoice sequence will remain intact."}
            </p>
            <div className="branch-continuity-note">
              <strong>History &amp; continuity</strong>
              <span>Issued invoices remain unchanged.</span>
              <span>Existing records are retained.</span>
              <span>{pending.is_active ? "The branch can be reactivated later." : "Active selectors will include it again."}</span>
            </div>
            <div className="branch-modal-actions">
              <button className="branch-cancel-button" disabled={busy} onClick={() => setPending(null)} type="button">Cancel</button>
              <button className={pending.is_active ? "branch-danger-button" : "branch-primary-button"} disabled={busy} onClick={applyStatus} type="button">
                {busy ? "Saving…" : pending.is_active ? "Deactivate Branch" : "Reactivate Branch"}
              </button>
            </div>
          </section>
        </div>
      )}
    </AppShell>
  );
}
