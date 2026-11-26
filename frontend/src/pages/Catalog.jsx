import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";

const PAGE_SIZE = 10;

function ProductThumbnail({ row }) {
  const [failed, setFailed] = useState(false);
  const imageUrl = row.gallery?.[0]?.url || row.image;
  if (!imageUrl || failed) {
    return (
      <span className="catalog-product-thumb" aria-hidden="true">
        {(row.name || "?").slice(0, 1).toUpperCase()}
      </span>
    );
  }
  return (
    <img
      className="catalog-product-thumb catalog-product-thumb-image"
      src={imageUrl}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

const currency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 2,
});

function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export default function CatalogPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const user = getStoredUser();
  const canWrite = user?.role === "super_admin" || user?.is_superuser;

  const [rows, setRows] = useState([]);
  const [facets, setFacets] = useState({ categories: [], brands: [], stats: {} });
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [category, setCategory] = useState("");
  const [brand, setBrand] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState(location.state?.flash || "");
  const [page, setPage] = useState(1);

  const handleFailure = useCallback(
    (err, fallback) => {
      if (err.response?.status === 401) {
        clearSession();
        navigate("/login", { replace: true });
        return;
      }
      if (err.response?.status === 403) {
        setError(
          err.response?.data?.detail ||
            "You do not have permission to view this catalog.",
        );
        return;
      }
      setError(err.response?.data?.detail || fallback);
    },
    [navigate],
  );

  const loadFacets = useCallback(async () => {
    try {
      const { data } = await api.get("/products/facets/");
      setFacets({
        categories: data.categories || [],
        brands: data.brands || [],
        stats: data.stats || {},
      });
    } catch (err) {
      handleFailure(err, "Unable to load catalog filters.");
    }
  }, [handleFailure]);

  const loadProducts = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = {};
      if (debouncedQuery) params.q = debouncedQuery;
      if (category) params.category = category;
      if (brand) params.brand = brand;
      if (statusFilter) params.status = statusFilter;
      const { data } = await api.get("/products/", { params });
      setRows(data);
      setPage(1);
    } catch (err) {
      setRows([]);
      handleFailure(err, "Unable to load the product catalog.");
    } finally {
      setLoading(false);
    }
  }, [brand, category, debouncedQuery, handleFailure, statusFilter]);

  useEffect(() => {
    loadFacets();
  }, [loadFacets]);

  useEffect(() => {
    loadProducts();
  }, [loadProducts]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(query.trim());
    }, 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    if (!location.state?.flash) return;
    setFlash(location.state.flash);
    navigate(location.pathname, { replace: true, state: null });
  }, [location.pathname, location.state, navigate]);

  const stats = facets.stats || {};
  const hasFilters = Boolean(debouncedQuery || category || brand || statusFilter);
  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const startIndex = (currentPage - 1) * PAGE_SIZE;
  const visibleRows = useMemo(
    () => rows.slice(startIndex, startIndex + PAGE_SIZE),
    [rows, startIndex],
  );
  const columnCount = canWrite ? 9 : 8;

  function resetFilters() {
    setQuery("");
    setDebouncedQuery("");
    setCategory("");
    setBrand("");
    setStatusFilter("");
  }

  const statCards = [
    {
      label: "Total catalog value",
      value: currency.format(Number(stats.catalog_value || 0)),
      note: "Selling value at your stock scope",
      tone: "blue",
      icon: "₹",
    },
    {
      label: "Products",
      value: stats.total ?? "—",
      note: `${stats.active ?? 0} active in catalog`,
      tone: "indigo",
      icon: "▦",
    },
    {
      label: "In-stock SKUs",
      value: stats.in_stock ?? "—",
      note: stats.total
        ? `${Math.round(((stats.in_stock || 0) / stats.total) * 100)}% of catalog`
        : "No stock recorded yet",
      tone: "green",
      icon: "◉",
    },
    {
      label: "Your stock scope",
      value: user?.branch ? user.branch.code : "All",
      note: user?.branch?.name || "Combined branch stock",
      tone: "amber",
      icon: "◫",
    },
  ];

  return (
    <AppShell>
      <div className="catalog-page">
        <nav className="catalog-breadcrumb" aria-label="Breadcrumb">
          <span>Inventory</span>
          <span aria-hidden="true">›</span>
          <span aria-current="page">Product catalog</span>
        </nav>

        <header className="catalog-header">
          <div className="catalog-header-copy">
            <p className="catalog-eyebrow">Product catalog</p>
            <h1>Product Catalog &amp; Stock Inventory</h1>
            <p className="catalog-subtitle">
              Manage the shared product master, search by name, SKU or barcode, and
              review the stock available to your branch.
            </p>
          </div>
          <div className="catalog-header-actions">
            {canWrite ? (
              <Link className="catalog-primary" to="/catalog/new">
                <span aria-hidden="true">+</span> Add New Product
              </Link>
            ) : (
              <span className="catalog-read-only">Catalog is read-only for your role</span>
            )}
          </div>
        </header>

        {flash && (
          <div className="catalog-flash" role="status">
            <span>{flash}</span>
            <button type="button" onClick={() => setFlash("")} aria-label="Dismiss message">
              ×
            </button>
          </div>
        )}

        {error && (
          <div className="catalog-alert" role="alert">
            <span>{error}</span>
            <button
              type="button"
              className="catalog-alert-retry"
              onClick={() => {
                loadFacets();
                loadProducts();
              }}
            >
              Retry
            </button>
          </div>
        )}

        <section className="catalog-stats" aria-label="Catalog summary">
          {statCards.map((card) => (
            <article className="catalog-stat" key={card.label}>
              <span className={`catalog-stat-icon catalog-stat-icon-${card.tone}`} aria-hidden="true">
                {card.icon}
              </span>
              <div>
                <p className="catalog-stat-label">{card.label}</p>
                <p className="catalog-stat-value">{card.value}</p>
                <p className="catalog-stat-note">{card.note}</p>
              </div>
            </article>
          ))}
        </section>

        <section className="catalog-toolbar" aria-label="Catalog search and filters">
          <form className="catalog-filters" role="search" onSubmit={(event) => event.preventDefault()}>
            <label className="catalog-search">
              <span className="catalog-sr-only">Search products by name, SKU, barcode, or brand</span>
              <span className="catalog-search-icon" aria-hidden="true">⌕</span>
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search by product name, SKU, barcode, or brand"
                autoComplete="off"
              />
              {query && (
                <button
                  type="button"
                  className="catalog-search-clear"
                  onClick={() => setQuery("")}
                  aria-label="Clear search"
                >
                  ×
                </button>
              )}
            </label>

            <label className="catalog-select">
              <span className="catalog-sr-only">Filter by category</span>
              <select value={category} onChange={(event) => setCategory(event.target.value)}>
                <option value="">All categories</option>
                {facets.categories.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>

            <label className="catalog-select">
              <span className="catalog-sr-only">Filter by brand</span>
              <select value={brand} onChange={(event) => setBrand(event.target.value)}>
                <option value="">All brands</option>
                {facets.brands.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>

            <label className="catalog-select">
              <span className="catalog-sr-only">Filter by status</span>
              <select
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
              >
                <option value="">All statuses</option>
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
              </select>
            </label>

            {hasFilters && (
              <button type="button" className="catalog-reset" onClick={resetFilters}>
                Reset filters
              </button>
            )}
          </form>

          <p className="catalog-filter-summary">
            {loading
              ? "Loading catalog…"
              : hasFilters
                ? `${rows.length} matching product${rows.length === 1 ? "" : "s"}`
                : `${rows.length} product${rows.length === 1 ? "" : "s"} in the shared catalog`}
          </p>
        </section>

        <section className="catalog-table-card" aria-label="Product catalog results">
          <div className="catalog-table-scroll">
            <table className="catalog-table">
              <thead>
                <tr>
                  <th scope="col">Product</th>
                  <th scope="col">SKU / item code</th>
                  <th scope="col">Barcode</th>
                  <th scope="col">Brand &amp; category</th>
                  <th scope="col" className="catalog-numeric">Selling price</th>
                  <th scope="col" className="catalog-numeric">GST</th>
                  <th scope="col" className="catalog-numeric">Stock</th>
                  <th scope="col">Status</th>
                  {canWrite && <th scope="col">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 5 }).map((_, index) => (
                    <tr className="catalog-skeleton-row" key={`skeleton-${index}`}>
                      <td colSpan={columnCount}>
                        <span className="catalog-skeleton" />
                      </td>
                    </tr>
                  ))
                ) : visibleRows.length === 0 ? (
                  <tr>
                    <td colSpan={columnCount}>
                      <div className="catalog-empty">
                        <span className="catalog-empty-icon" aria-hidden="true">▦</span>
                        <strong>
                          {hasFilters ? "No products match your search" : "No products yet"}
                        </strong>
                        <p>
                          {hasFilters
                            ? "Try a different name, SKU, barcode, category, or brand."
                            : "Add the first product to start the shared catalog."}
                        </p>
                        {hasFilters ? (
                          <button type="button" className="catalog-secondary" onClick={resetFilters}>
                            Reset filters
                          </button>
                        ) : canWrite ? (
                          <Link className="catalog-primary" to="/catalog/new">
                            + Add New Product
                          </Link>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ) : (
                  visibleRows.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <div className="catalog-product-cell">
                          <ProductThumbnail row={row} />
                          <div>
                            <Link className="catalog-product-name" to={`/catalog/${row.id}`}>
                              {row.name}
                            </Link>
                            <small>
                              {row.created_at
                                ? `Added ${formatDate(row.created_at)}`
                                : "Shared catalog item"}
                            </small>
                          </div>
                        </div>
                      </td>
                      <td className="catalog-mono">{row.sku}</td>
                      <td className="catalog-mono">{row.barcode || "—"}</td>
                      <td>
                        <div className="catalog-brand-cell">
                          <strong>{row.brand || "Unbranded"}</strong>
                          <small>{row.category || "Uncategorised"}</small>
                        </div>
                      </td>
                      <td className="catalog-numeric">{currency.format(Number(row.sell_price || 0))}</td>
                      <td className="catalog-numeric">{Number(row.gst_rate || 0).toFixed(2)}%</td>
                      <td className="catalog-numeric">
                        <span
                          className={
                            row.stock_on_hand > 0
                              ? "catalog-stock-pill"
                              : "catalog-stock-pill catalog-stock-pill-empty"
                          }
                        >
                          {row.stock_on_hand ?? 0} units
                        </span>
                      </td>
                      <td>
                        <span
                          className={
                            row.is_active
                              ? "catalog-status catalog-status-active"
                              : "catalog-status catalog-status-inactive"
                          }
                        >
                          {row.is_active ? "Active" : "Inactive"}
                        </span>
                      </td>
                      {canWrite && (
                        <td>
                          <Link className="catalog-action" to={`/catalog/${row.id}`}>
                            Details
                          </Link>
                          {" · "}
                          <Link className="catalog-action" to={`/catalog/${row.id}/edit`}>
                            Edit
                          </Link>
                        </td>
                      )}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <footer className="catalog-table-footer">
            <span>
              Showing {rows.length === 0 ? 0 : startIndex + 1}–
              {Math.min(startIndex + PAGE_SIZE, rows.length)} of {rows.length} products
            </span>
            <div className="catalog-pagination">
              <button
                type="button"
                className="catalog-secondary"
                onClick={() => setPage((value) => Math.max(1, value - 1))}
                disabled={currentPage <= 1}
              >
                Previous
              </button>
              <span>
                Page {currentPage} of {totalPages}
              </span>
              <button
                type="button"
                className="catalog-secondary"
                onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
                disabled={currentPage >= totalPages}
              >
                Next
              </button>
            </div>
          </footer>
        </section>

        <p className="catalog-footnote">
          Stock quantities remain in the branch stock module. Editing catalog details does
          not change on-hand balances.
        </p>
      </div>
    </AppShell>
  );
}
