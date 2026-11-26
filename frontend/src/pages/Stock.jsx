import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";

export default function StockPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const canViewAll = user?.role === "super_admin" || user?.is_superuser;

  const [rows, setRows] = useState([]);
  const [branches, setBranches] = useState([]);
  const [branch, setBranch] = useState("all");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const handleFailure = useCallback(
    (err) => {
      if (err.response?.status === 401) {
        clearSession();
        navigate("/login", { replace: true });
        return;
      }
      setError(err.response?.data?.detail || "Unable to load stock.");
    },
    [navigate],
  );

  const loadStock = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = canViewAll && branch && branch !== "all" ? { branch } : {};
      const { data } = await api.get("/stock/", { params });
      setRows(data);
    } catch (err) {
      handleFailure(err);
    } finally {
      setLoading(false);
    }
  }, [branch, canViewAll, handleFailure]);

  useEffect(() => {
    if (!canViewAll) return;
    api
      .get("/branches/")
      .then(({ data }) => setBranches(data))
      .catch(handleFailure);
  }, [canViewAll, handleFailure]);

  useEffect(() => {
    loadStock();
  }, [loadStock]);

  function logout() {
    clearSession();
    navigate("/login", { replace: true });
  }

  const totalUnits = rows.reduce((sum, row) => sum + row.quantity_on_hand, 0);

  return (
    <main className="page-shell">
      <header className="page-header">
        <div>
          <p className="eyebrow">OPTICO · MILESTONE 1</p>
          <h1>Branch stock</h1>
          <p className="muted">
            Signed in as {user?.email} · {user?.role_label || user?.role}
            {user?.branch ? ` · ${user.branch.name}` : " · All branches"}
          </p>
        </div>
        <div className="page-actions">
          <Link className="secondary button-link" to="/catalog">
            Product catalog
          </Link>
          <button type="button" className="secondary" onClick={logout}>
            Sign out
          </button>
        </div>
      </header>

      <section className="toolbar">
        {canViewAll ? (
          <label>
            View branch
            <select value={branch} onChange={(event) => setBranch(event.target.value)}>
              <option value="all">All branches (combined)</option>
              {branches.map((item) => (
                <option key={item.id} value={item.code}>
                  {item.name} ({item.code})
                </option>
              ))}
            </select>
          </label>
        ) : (
          <div className="scope-note">
            Branch {user?.branch?.code} · {user?.branch?.name}
          </div>
        )}
        <div className="summary">
          {rows.length} product line{rows.length === 1 ? "" : "s"} · {totalUnits} units
        </div>
        <button type="button" className="secondary" onClick={loadStock}>
          Refresh
        </button>
      </section>

      {error && <div className="alert" role="alert">{error}</div>}

      <section className="table-card">
        <table>
          <thead>
            <tr>
              <th>Branch</th>
              <th>Product</th>
              <th>SKU</th>
              <th className="numeric">On hand</th>
              <th className="numeric">Reorder at</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={5} className="empty">Loading stock…</td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={5} className="empty">No stock found for this scope.</td></tr>
            ) : (
              rows.map((row) => (
                <tr key={row.id}>
                  <td><span className="badge">{row.branch.code}</span> {row.branch.name}</td>
                  <td>{row.product.name}</td>
                  <td className="mono">{row.product.sku}</td>
                  <td className="numeric strong">{row.quantity_on_hand}</td>
                  <td className="numeric">{row.reorder_level}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </main>
  );
}
