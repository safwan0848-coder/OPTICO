import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import { code128Svg } from "../code128";

const money = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 2,
});

function ProductGallery({ product }) {
  const [selected, setSelected] = useState(0);
  const [failed, setFailed] = useState({});
  const images = product.gallery?.length
    ? product.gallery
    : product.image
      ? [{ url: product.image, alt_text: product.name }]
      : [];
  const active = images[selected];

  return (
    <div className="details-gallery">
      <div className="details-hero-image">
        {active && !failed[selected] ? (
          <img
            src={active.url}
            alt={active.alt_text || product.name}
            onError={() => setFailed((current) => ({ ...current, [selected]: true }))}
          />
        ) : (
          <div className="details-image-fallback" aria-label="Product image unavailable">
            {(product.name || "?").slice(0, 1).toUpperCase()}
          </div>
        )}
      </div>
      {images.length > 0 && (
        <div className="details-thumbnails" aria-label="Product images">
          {images.map((image, index) => (
            <button
              type="button"
              key={image.id ?? image.url}
              className={`details-thumbnail${selected === index ? " is-selected" : ""}`}
              aria-label={`Show product image ${index + 1}`}
              aria-pressed={selected === index}
              onClick={() => setSelected(index)}
            >
              {failed[index] ? (
                <span aria-hidden="true">{(product.name || "?").slice(0, 1)}</span>
              ) : (
                <img
                  src={image.url}
                  alt=""
                  onError={() => setFailed((current) => ({ ...current, [index]: true }))}
                />
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function BarcodePreview({ value, label, compact = false }) {
  if (!value) return <span className="details-barcode-empty">Not set</span>;
  const svg = code128Svg(value, compact ? 1 : 2, compact ? 30 : 40, 8);
  return (
    <div className={`details-barcode${compact ? " details-barcode-compact" : ""}`}>
      <div
        className="details-barcode-frame"
        aria-label={`${label}: ${value}`}
        dangerouslySetInnerHTML={{ __html: svg }}
      />
      <span className="details-barcode-caption">{value}</span>
    </div>
  );
}

export default function ProductDetailsPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const user = getStoredUser();
  const canWrite = user?.role === "super_admin" || user?.is_superuser;
  const [product, setProduct] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api.get(`/products/${id}/`)
      .then(({ data }) => {
        if (active) setProduct(data);
      })
      .catch((err) => {
        if (!active) return;
        if (err.response?.status === 401) {
          clearSession();
          navigate("/login", { replace: true });
          return;
        }
        setError(
          err.response?.status === 404
            ? "This product could not be found."
            : err.response?.data?.detail || "Unable to load product details.",
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [id, navigate, reloadKey]);

  return (
    <AppShell>
      <div className="catalog-page product-details-page">
        <nav className="catalog-breadcrumb" aria-label="Breadcrumb">
          <Link to="/catalog">Inventory</Link><span aria-hidden="true">›</span>
          <Link to="/catalog">Product Catalog</Link><span aria-hidden="true">›</span>
          <span aria-current="page">{product?.name || "Product Details"}</span>
        </nav>
        {loading ? (
          <div className="catalog-form-loading" role="status">Loading product details…</div>
        ) : error ? (
          <div className="catalog-alert" role="alert">
            <span>{error}</span>
            <button type="button" className="catalog-alert-retry" onClick={() => setReloadKey((key) => key + 1)}>Retry</button>
          </div>
        ) : product && (
          <>
            <header className="details-header">
              <div>
                <p className="catalog-eyebrow">{product.category || "Product"} · {product.brand || "Unbranded"}</p>
                <h1>{product.name} <span>({product.sku})</span></h1>
                <div className="details-badges">
                  <span className={`catalog-status ${product.is_active ? "catalog-status-active" : "catalog-status-inactive"}`}>
                    {product.is_active ? "Active status" : "Inactive"}
                  </span>
                  {product.saved_variants?.length > 0 && <span className="details-badge">Serialized item</span>}
                  <span className="details-badge">{product.brand || "Catalog item"}</span>
                </div>
              </div>
              <div className="catalog-header-actions">
                <Link className="catalog-secondary" to="/catalog">Back to Catalog</Link>
                {canWrite && <Link className="catalog-primary" to={`/catalog/${product.id}/edit`}>Edit Product Details</Link>}
              </div>
            </header>

            <section className="details-overview" aria-label="Product overview">
              <ProductGallery product={product} />
              <div className="details-spec-card">
                <p className="catalog-eyebrow">Product identification</p>
                <h2>{product.brand || "Unbranded"} {product.category || "Product"}</h2>
                <dl className="details-spec-grid">
                  <div><dt>SKU / item code</dt><dd>{product.sku}</dd></div>
                  <div><dt>Barcode</dt><dd className="catalog-mono">{product.barcode || "Not set"}</dd></div>
                  <div><dt>Category</dt><dd>{product.category || "—"}</dd></div>
                  <div><dt>Brand</dt><dd>{product.brand || "—"}</dd></div>
                  <div className="details-barcode-cell">
                    <dt>Barcode preview</dt>
                    <dd><BarcodePreview value={product.barcode} label="Product barcode" /></dd>
                  </div>
                </dl>
              </div>
              <aside className="details-price-card">
                <span>Store retail price</span>
                <strong>{money.format(Number(product.sell_price || 0))}</strong>
                <dl>
                  <div><dt>GST</dt><dd>{Number(product.gst_rate || 0).toFixed(2)}%</dd></div>
                  <div><dt>Stock available</dt><dd>{product.stock_on_hand ?? 0} units</dd></div>
                </dl>
                <p>Stock balances are branch-scoped and are managed in Branch Stock.</p>
                <Link className="details-stock-link" to="/stock">View Branch Stock</Link>
              </aside>
            </section>

            <section className="details-panel" aria-labelledby="details-variants-heading">
              <div className="details-panel-head">
                <div><h2 id="details-variants-heading">Product variants &amp; identifiers</h2>
                  <p>{product.saved_variants?.length || 0} saved variant{product.saved_variants?.length === 1 ? "" : "s"}</p>
                </div>
                {canWrite && <Link className="catalog-action" to={`/catalog/${product.id}/edit`}>Edit variants</Link>}
              </div>
              {product.saved_variants?.length ? (
                <div className="variant-table-scroll">
                  <table className="variant-table details-variant-table">
                    <thead><tr><th>Variant</th><th>Options</th><th>SKU / item code</th><th>Barcode</th><th>Barcode preview</th><th>Price</th><th>GST</th><th>Status</th></tr></thead>
                    <tbody>{product.saved_variants.map((variant) => (
                      <tr key={variant.id}>
                        <td><strong>{variant.name}</strong></td>
                        <td>{Object.entries(variant.attributes || {}).map(([key, value]) => `${key}: ${value}`).join(" · ") || "—"}</td>
                        <td className="catalog-mono">{variant.sku}</td>
                        <td className="catalog-mono">{variant.barcode || "—"}</td>
                        <td><BarcodePreview compact value={variant.barcode} label={`${variant.name} barcode`} /></td>
                        <td>{variant.sell_price ? money.format(Number(variant.sell_price)) : money.format(Number(product.sell_price || 0))}</td>
                        <td>{variant.gst_rate ?? product.gst_rate}%</td>
                        <td><span className={`catalog-status ${variant.is_active ? "catalog-status-active" : "catalog-status-inactive"}`}>{variant.is_active ? "Available" : "Inactive"}</span></td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              ) : (
                <p className="details-empty">This catalog product has no separate variants.</p>
              )}
            </section>

            <section className="details-summary-grid" aria-label="Catalog summary">
              <article className="details-summary-card"><span>Catalog record</span><strong>#{product.id}</strong><small>Created {new Date(product.created_at).toLocaleDateString()}</small></article>
              <article className="details-summary-card"><span>Current stock scope</span><strong>{product.stock_on_hand ?? 0} units</strong><small>{user?.branch?.name || "Combined branch stock"}</small></article>
              <article className="details-summary-card"><span>Last catalog update</span><strong>{new Date(product.updated_at).toLocaleDateString()}</strong><small>Stock adjustments do not change catalog details.</small></article>
            </section>
          </>
        )}
      </div>
    </AppShell>
  );
}
