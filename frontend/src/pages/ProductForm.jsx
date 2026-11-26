import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "../api";
import { clearSession, getStoredUser } from "../auth";
import AppShell from "../components/AppShell";

const emptyForm = {
  name: "",
  sku: "",
  barcode: "",
  category: "",
  brand: "",
  sell_price: "",
  gst_rate: "0.00",
  is_active: true,
};

function newVariant() {
  return {
    name: "",
    sku: "",
    barcode: "",
    color: "",
    size: "",
    sell_price: "",
    gst_rate: "",
  };
}

export default function ProductFormPage() {
  const { id } = useParams();
  const editing = Boolean(id);
  const navigate = useNavigate();
  const user = getStoredUser();
  const canWrite = user?.role === "super_admin" || user?.is_superuser;

  const [form, setForm] = useState(emptyForm);
  const [stockOnHand, setStockOnHand] = useState(0);
  const [suggestions, setSuggestions] = useState({ categories: [], brands: [] });
  const [loading, setLoading] = useState(editing);
  const [loadError, setLoadError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [savedGallery, setSavedGallery] = useState([]);
  const [selectedImages, setSelectedImages] = useState([]);
  const [previewUrls, setPreviewUrls] = useState([]);
  const [removeSavedImages, setRemoveSavedImages] = useState(false);
  const [imageBusy, setImageBusy] = useState(false);
  const [imageError, setImageError] = useState("");
  const [multiVariant, setMultiVariant] = useState(false);
  const [variants, setVariants] = useState([]);
  const [variantsDirty, setVariantsDirty] = useState(false);
  const [variantErrors, setVariantErrors] = useState([]);
  const submitLock = useRef(false);

  useEffect(() => {
    if (!canWrite) return;
    api
      .get("/products/facets/")
      .then(({ data }) =>
        setSuggestions({
          categories: data.categories || [],
          brands: data.brands || [],
        }),
      )
      .catch(() => {});
  }, [canWrite]);

  useEffect(() => {
    if (!editing || !canWrite) {
      setLoading(false);
      return undefined;
    }
    let active = true;
    setLoading(true);
    setLoadError("");
    api
      .get(`/products/${id}/`)
      .then(({ data }) => {
        if (!active) return;
        setForm({
          name: data.name || "",
          sku: data.sku || "",
          barcode: data.barcode || "",
          category: data.category || "",
          brand: data.brand || "",
          sell_price: data.sell_price ?? "",
          gst_rate: data.gst_rate ?? "0.00",
          is_active: Boolean(data.is_active),
        });
        setSavedGallery(
          data.gallery?.length
            ? data.gallery
            : data.image
              ? [{ url: data.image, alt_text: data.name, is_primary: true }]
              : [],
        );
        const savedVariants = (data.saved_variants || []).map((variant) => ({
          id: variant.id,
          name: variant.name || "",
          sku: variant.sku || "",
          barcode: variant.barcode || "",
          color: variant.attributes?.color || "",
          size: variant.attributes?.size || variant.attributes?.eye_size || "",
          sell_price: variant.sell_price || "",
          gst_rate: variant.gst_rate || "",
        }));
        setVariants(savedVariants);
        setVariantsDirty(false);
        setMultiVariant(savedVariants.length > 0);
        setStockOnHand(data.stock_on_hand ?? 0);
      })
      .catch((err) => {
        if (!active) return;
        if (err.response?.status === 401) {
          clearSession();
          navigate("/login", { replace: true });
          return;
        }
        if (err.response?.status === 404) {
          setLoadError("This product no longer exists in the catalog.");
          return;
        }
        if (err.response?.status === 403) {
          setLoadError("You do not have permission to view this product.");
          return;
        }
        setLoadError(
          err.response?.data?.detail || "Unable to load this product. Please retry.",
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [canWrite, editing, id, navigate, reloadKey]);

  useEffect(() => {
    const urls = selectedImages.map((file) => URL.createObjectURL(file));
    setPreviewUrls(urls);
    return () => urls.forEach((url) => URL.revokeObjectURL(url));
  }, [selectedImages]);

  function updateField(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => {
      if (!current[field]) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
  }

  function updateVariant(index, field, value) {
    setVariantsDirty(true);
    setVariants((current) =>
      current.map((variant, rowIndex) =>
        rowIndex === index ? { ...variant, [field]: value } : variant,
      ),
    );
    setVariantErrors((current) =>
      current.map((row, rowIndex) => {
        if (rowIndex !== index || !row?.[field]) return row;
        const next = { ...row };
        delete next[field];
        return next;
      }),
    );
  }

  function normalizedVariants() {
    return variants.map((variant) => {
      const attributes = {};
      if (variant.color.trim()) attributes.color = variant.color.trim();
      if (variant.size.trim()) attributes.size = variant.size.trim();
      const normalized = {
        name: variant.name.trim(),
        sku: variant.sku.trim().toUpperCase(),
        barcode: variant.barcode.trim(),
        attributes,
        sell_price: variant.sell_price || null,
        gst_rate: variant.gst_rate || null,
      };
      if (variant.id !== undefined && variant.id !== null && variant.id !== "") {
        normalized.id = variant.id;
      }
      return normalized;
    });
  }

  function validateForm() {
    const errors = {};
    if (!form.name.trim()) errors.name = "Product name is required.";
    if (!form.sku.trim()) {
      errors.sku = "SKU / item code is required.";
    } else if (form.sku.trim().length > 64) {
      errors.sku = "SKU / item code must be 64 characters or fewer.";
    }
    if (form.barcode.trim().length > 64) {
      errors.barcode = "Barcode must be 64 characters or fewer.";
    }
    if (form.sell_price === "" || Number.isNaN(Number(form.sell_price))) {
      errors.sell_price = "Enter a selling price.";
    } else if (Number(form.sell_price) < 0) {
      errors.sell_price = "Selling price cannot be negative.";
    }
    if (form.gst_rate === "" || Number.isNaN(Number(form.gst_rate))) {
      errors.gst_rate = "Enter a GST rate.";
    } else if (Number(form.gst_rate) < 0 || Number(form.gst_rate) > 100) {
      errors.gst_rate = "GST rate must be between 0 and 100.";
    }
    if (multiVariant) {
      if (variants.length === 0) errors.variants = "Add at least one product variant.";
      const seenSku = new Set();
      const seenCombination = new Set();
      const rowErrors = variants.map((variant) => {
        const row = {};
        const sku = variant.sku.trim().toUpperCase();
        if (!variant.name.trim()) row.name = "Variant name is required.";
        if (!sku) row.sku = "Variant SKU is required.";
        else if (seenSku.has(sku)) row.sku = "Variant SKU must be unique.";
        if (!variant.color.trim() && !variant.size.trim()) {
          row.attributes = "Enter a color or size option.";
        }
        const combination = `${variant.color.trim().toLowerCase()}|${variant.size.trim().toLowerCase()}`;
        if (seenCombination.has(combination)) row.attributes = "This option combination is duplicated.";
        if (variant.sell_price && Number(variant.sell_price) < 0) row.sell_price = "Price cannot be negative.";
        if (variant.gst_rate && (Number(variant.gst_rate) < 0 || Number(variant.gst_rate) > 100)) {
          row.gst_rate = "GST must be between 0 and 100.";
        }
        if (sku) seenSku.add(sku);
        seenCombination.add(combination);
        return row;
      });
      setVariantErrors(rowErrors);
      if (rowErrors.some((row) => Object.keys(row).length)) errors.variants = "Fix the highlighted variant rows.";
    } else {
      setVariantErrors([]);
    }
    return errors;
  }

  function focusField(field) {
    const element = document.getElementById(
      field === "image" || field === "images" ? "product-images" : `product-${field}`,
    );
    if (element) element.focus();
  }

  async function validateSelectedImages(files) {
    if (files.length > 4) {
      throw new Error("Choose up to four product images.");
    }
    for (const file of files) {
      if (!file.size) throw new Error(`${file.name || "This file"} is empty.`);
      if (file.size > 5 * 1024 * 1024) {
        throw new Error(`${file.name} is larger than the 5 MB limit.`);
      }
      const extension = file.name.split(".").pop()?.toLowerCase();
      const supported = {
        jpg: ["image/jpeg"],
        jpeg: ["image/jpeg"],
        png: ["image/png"],
        webp: ["image/webp"],
      };
      if (!supported[extension]?.includes(file.type.toLowerCase())) {
        throw new Error(`${file.name} must be a JPEG, PNG, or WebP image.`);
      }
      const probeUrl = URL.createObjectURL(file);
      try {
        const probe = new Image();
        probe.src = probeUrl;
        await probe.decode();
        if (
          !probe.naturalWidth ||
          !probe.naturalHeight ||
          probe.naturalWidth > 10000 ||
          probe.naturalHeight > 10000 ||
          probe.naturalWidth * probe.naturalHeight > 40_000_000
        ) {
          throw new Error(`${file.name} has unsafe image dimensions.`);
        }
      } catch {
        throw new Error(`${file.name} is not a valid, decodable image.`);
      } finally {
        URL.revokeObjectURL(probeUrl);
      }
    }
  }

  async function acceptImageFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setImageBusy(true);
    setImageError("");
    setFieldErrors((current) => {
      const next = { ...current };
      delete next.image;
      delete next.images;
      return next;
    });
    try {
      await validateSelectedImages(files);
      setSelectedImages(files);
      setRemoveSavedImages(false);
    } catch (err) {
      setImageError(err.message || "Choose valid product images.");
    } finally {
      setImageBusy(false);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submitLock.current || saving) return;
    setError("");
    const errors = validateForm();
    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors);
      setError("Please fix the highlighted fields and try again.");
      focusField(Object.keys(errors)[0]);
      return;
    }

    const payload = {
      name: form.name.trim(),
      sku: form.sku.trim().toUpperCase(),
      barcode: form.barcode.trim(),
      category: form.category.trim(),
      brand: form.brand.trim(),
      sell_price: form.sell_price,
      gst_rate: form.gst_rate,
      is_active: form.is_active,
    };

    const includeVariants = multiVariant && (variantsDirty || !editing);
    if (selectedImages.length) {
      const body = new FormData();
      Object.entries(payload).forEach(([key, value]) => body.append(key, String(value)));
      if (includeVariants) body.append("variants", JSON.stringify(normalizedVariants()));
      selectedImages.forEach((file) => body.append("images", file));
      await saveProduct(body);
      return;
    }
    if (removeSavedImages) {
      const body = new FormData();
      Object.entries(payload).forEach(([key, value]) => body.append(key, String(value)));
      if (includeVariants) body.append("variants", JSON.stringify(normalizedVariants()));
      body.append("remove_image", "true");
      await saveProduct(body);
    } else {
      if (includeVariants) payload.variants = normalizedVariants();
      await saveProduct(payload);
    }
  }

  async function saveProduct(payload) {
    submitLock.current = true;
    setSaving(true);
    try {
      const { data } = editing
        ? await api.patch(`/products/${id}/`, payload)
        : await api.post("/products/", payload);
      navigate("/catalog", {
        replace: true,
        state: {
          flash: editing
            ? `${data.name} was updated in the shared catalog.`
            : `${data.name} was added to the shared catalog.`,
        },
      });
    } catch (err) {
      if (err.response?.status === 401) {
        clearSession();
        navigate("/login", { replace: true });
        return;
      }
      if (err.response?.status === 403) {
        setError(
          err.response?.data?.detail ||
            "Only Super Admin accounts can add or edit products.",
        );
        return;
      }
      const data = err.response?.data;
      if (data && typeof data === "object" && !Array.isArray(data)) {
        const mapped = {};
        let detail = "";
        Object.entries(data).forEach(([key, value]) => {
          if (key === "variants" && Array.isArray(value)) {
            setVariantErrors(value.map((entry) => entry || {}));
            mapped.variants = "Fix the highlighted variant rows.";
            return;
          }
          const message =
            typeof value === "object"
              ? JSON.stringify(value)
              : Array.isArray(value)
                ? value.join(" ")
                : String(value);
          if (key === "detail" || key === "non_field_errors") detail = message;
          else mapped[key === "images" ? "image" : key] = message;
        });
        setFieldErrors(mapped);
        setError(detail || "Please fix the highlighted fields and try again.");
        const firstField = Object.keys(mapped)[0];
        if (firstField) focusField(firstField);
        if (mapped.image) setImageError(mapped.image);
      } else {
        setError("Unable to save the product. Please try again.");
      }
    } finally {
      submitLock.current = false;
      setSaving(false);
    }
  }

  if (!canWrite) {
    return (
      <AppShell>
        <div className="catalog-page">
          <nav className="catalog-breadcrumb" aria-label="Breadcrumb">
            <span>Inventory</span>
            <span aria-hidden="true">›</span>
            <Link to="/catalog">Product catalog</Link>
            <span aria-hidden="true">›</span>
            <span aria-current="page">{editing ? "Edit product" : "Add product"}</span>
          </nav>
          <section className="catalog-permission" role="alert">
            <span className="catalog-permission-icon" aria-hidden="true">⌑</span>
            <div>
              <h1>Catalog changes are restricted</h1>
              <p>
                Your account can browse the shared catalog, but only Super Admin accounts
                can add or edit products.
              </p>
              <Link className="catalog-primary" to="/catalog">
                Back to product catalog
              </Link>
            </div>
          </section>
        </div>
      </AppShell>
    );
  }

  const submitLabel = saving
    ? "Saving…"
    : editing
      ? "Save changes"
      : "Save & Publish Product";
  const visibleGallery = removeSavedImages ? [] : savedGallery;

  return (
    <AppShell>
      <div className="catalog-page">
        <nav className="catalog-breadcrumb" aria-label="Breadcrumb">
          <span>Inventory</span>
          <span aria-hidden="true">›</span>
          <Link to="/catalog">Product catalog</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page">{editing ? "Edit product" : "Add product"}</span>
        </nav>

        <header className="catalog-header">
          <div className="catalog-header-copy">
            <p className="catalog-eyebrow">
              {editing ? "Catalog maintenance" : "New catalog item"}
            </p>
            <h1>{editing ? "Edit Product Details" : "Add New Product"}</h1>
            <p className="catalog-subtitle">
              {editing
                ? "Update the shared product master. Stock balances stay in the branch stock module."
                : "Create a product in the shared catalog. Branch quantities are added separately in branch stock."}
            </p>
          </div>
          <div className="catalog-header-actions">
            <Link className="catalog-secondary" to="/catalog">
              Cancel
            </Link>
            <button
              type="submit"
              form="product-form"
              className="catalog-primary"
              disabled={saving || loading}
            >
              {submitLabel}
            </button>
          </div>
        </header>

        {loading ? (
          <div className="catalog-form-loading" role="status">
            Loading product details…
          </div>
        ) : loadError ? (
          <div className="catalog-alert" role="alert">
            <span>{loadError}</span>
            <div className="catalog-alert-actions">
              <button
                type="button"
                className="catalog-alert-retry"
                onClick={() => setReloadKey((value) => value + 1)}
              >
                Retry
              </button>
              <Link className="catalog-alert-link" to="/catalog">
                Back to catalog
              </Link>
            </div>
          </div>
        ) : (
          <>
            {error && (
              <div className="catalog-alert" role="alert">
                <span>{error}</span>
              </div>
            )}

            <form id="product-form" className="product-form" onSubmit={handleSubmit} noValidate>
              <section className="product-section" aria-labelledby="product-basic-heading">
                <div className="product-section-head">
                  <span className="product-section-number" aria-hidden="true">01</span>
                  <div>
                    <h2 id="product-basic-heading">Basic product information</h2>
                    <p>Name, identifiers, category, and brand for the shared catalog.</p>
                  </div>
                </div>

                <div className="product-grid">
                  <div className="product-field product-field-wide">
                    <label htmlFor="product-name">
                      Product name <span className="product-required">*</span>
                    </label>
                    <input
                      id="product-name"
                      type="text"
                      value={form.name}
                      onChange={(event) => updateField("name", event.target.value)}
                      placeholder="e.g. Ray-Ban Clubmaster Classic"
                      maxLength={200}
                      autoComplete="off"
                      aria-invalid={Boolean(fieldErrors.name)}
                      aria-describedby={fieldErrors.name ? "product-name-error" : undefined}
                    />
                    {fieldErrors.name && (
                      <p className="product-error" id="product-name-error" role="alert">
                        {fieldErrors.name}
                      </p>
                    )}
                  </div>

                  <div className="product-field">
                    <label htmlFor="product-sku">
                      SKU / item code <span className="product-required">*</span>
                    </label>
                    <input
                      id="product-sku"
                      type="text"
                      value={form.sku}
                      onChange={(event) => updateField("sku", event.target.value)}
                      placeholder="OPT-FRAME-001"
                      maxLength={64}
                      autoComplete="off"
                      spellCheck="false"
                      aria-invalid={Boolean(fieldErrors.sku)}
                      aria-describedby={fieldErrors.sku ? "product-sku-error" : "product-sku-hint"}
                    />
                    {fieldErrors.sku ? (
                      <p className="product-error" id="product-sku-error" role="alert">
                        {fieldErrors.sku}
                      </p>
                    ) : (
                      <p className="product-hint" id="product-sku-hint">
                        Chain-wide unique identifier. Saved in uppercase.
                      </p>
                    )}
                  </div>

                  <div className="product-field">
                    <label htmlFor="product-barcode">Barcode</label>
                    <input
                      id="product-barcode"
                      type="text"
                      value={form.barcode}
                      onChange={(event) => updateField("barcode", event.target.value)}
                      placeholder="8901234567890"
                      maxLength={64}
                      autoComplete="off"
                      spellCheck="false"
                      aria-invalid={Boolean(fieldErrors.barcode)}
                      aria-describedby={fieldErrors.barcode ? "product-barcode-error" : "product-barcode-hint"}
                    />
                    {fieldErrors.barcode ? (
                      <p className="product-error" id="product-barcode-error" role="alert">
                        {fieldErrors.barcode}
                      </p>
                    ) : (
                      <p className="product-hint" id="product-barcode-hint">
                        Optional. Must be unique when provided.
                      </p>
                    )}
                  </div>

                  <div className="product-field">
                    <label htmlFor="product-category">Category</label>
                    <input
                      id="product-category"
                      type="text"
                      list="product-category-options"
                      value={form.category}
                      onChange={(event) => updateField("category", event.target.value)}
                      placeholder="e.g. Frames"
                      maxLength={64}
                      autoComplete="off"
                    />
                    <datalist id="product-category-options">
                      {suggestions.categories.map((item) => (
                        <option key={item} value={item} />
                      ))}
                    </datalist>
                  </div>

                  <div className="product-field">
                    <label htmlFor="product-brand">Brand</label>
                    <input
                      id="product-brand"
                      type="text"
                      list="product-brand-options"
                      value={form.brand}
                      onChange={(event) => updateField("brand", event.target.value)}
                      placeholder="e.g. Ray-Ban"
                      maxLength={120}
                      autoComplete="off"
                    />
                    <datalist id="product-brand-options">
                      {suggestions.brands.map((item) => (
                        <option key={item} value={item} />
                      ))}
                    </datalist>
                  </div>
                </div>
              </section>

              <section className="product-section" aria-labelledby="product-pricing-heading">
                <div className="product-section-head">
                  <span className="product-section-number" aria-hidden="true">02</span>
                  <div>
                    <h2 id="product-pricing-heading">Pricing, taxes &amp; GST</h2>
                    <p>Set the selling price and the GST percentage applied to this product.</p>
                  </div>
                </div>

                <div className="product-grid">
                  <div className="product-field">
                    <label htmlFor="product-sell_price">
                      Selling price (₹) <span className="product-required">*</span>
                    </label>
                    <input
                      id="product-sell_price"
                      type="number"
                      min="0"
                      step="0.01"
                      inputMode="decimal"
                      value={form.sell_price}
                      onChange={(event) => updateField("sell_price", event.target.value)}
                      placeholder="0.00"
                      aria-invalid={Boolean(fieldErrors.sell_price)}
                      aria-describedby={
                        fieldErrors.sell_price ? "product-sell-price-error" : "product-sell-price-hint"
                      }
                    />
                    {fieldErrors.sell_price ? (
                      <p className="product-error" id="product-sell-price-error" role="alert">
                        {fieldErrors.sell_price}
                      </p>
                    ) : (
                      <p className="product-hint" id="product-sell-price-hint">
                        Final retail price before billing discounts.
                      </p>
                    )}
                  </div>

                  <div className="product-field">
                    <label htmlFor="product-gst_rate">
                      GST rate (%) <span className="product-required">*</span>
                    </label>
                    <input
                      id="product-gst_rate"
                      type="number"
                      min="0"
                      max="100"
                      step="0.01"
                      inputMode="decimal"
                      value={form.gst_rate}
                      onChange={(event) => updateField("gst_rate", event.target.value)}
                      placeholder="0.00"
                      aria-invalid={Boolean(fieldErrors.gst_rate)}
                      aria-describedby={
                        fieldErrors.gst_rate ? "product-gst-error" : "product-gst-hint"
                      }
                    />
                    {fieldErrors.gst_rate ? (
                      <p className="product-error" id="product-gst-error" role="alert">
                        {fieldErrors.gst_rate}
                      </p>
                    ) : (
                      <p className="product-hint" id="product-gst-hint">
                        Percentage between 0 and 100.
                      </p>
                    )}
                  </div>
                </div>
              </section>

              <section className="product-section" aria-labelledby="product-images-heading">
                <div className="product-section-head">
                  <span className="product-section-number" aria-hidden="true">03</span>
                  <div>
                    <h2 id="product-images-heading">Product images</h2>
                    <p>Add up to four product images. The first image is used as the primary thumbnail.</p>
                  </div>
                </div>
                <div
                  className={`product-image-dropzone${imageBusy ? " is-busy" : ""}`}
                  onDragOver={(event) => event.preventDefault()}
                  onDrop={(event) => {
                    event.preventDefault();
                    void acceptImageFiles(event.dataTransfer.files);
                  }}
                >
                  <input
                    id="product-images"
                    type="file"
                    accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
                    multiple
                    disabled={saving || imageBusy}
                    aria-describedby="product-images-hint"
                    onChange={(event) => {
                      void acceptImageFiles(event.target.files);
                      event.target.value = "";
                    }}
                  />
                  <label htmlFor="product-images" className="product-image-picker">
                    <span aria-hidden="true">⇧</span>
                    <strong>{imageBusy ? "Checking images…" : "Choose images or drag them here"}</strong>
                    <small id="product-images-hint">JPEG, PNG, or WebP · up to 5 MB each · maximum 4</small>
                  </label>
                </div>
                {(imageError || fieldErrors.image) && (
                  <p className="product-error" role="alert">{imageError || fieldErrors.image}</p>
                )}
                {(previewUrls.length > 0 || visibleGallery.length > 0) && (
                  <div className="product-image-grid" aria-label="Product image previews">
                    {previewUrls.map((url, index) => (
                      <figure className="product-image-preview" key={`new-${url}`}>
                        <img src={url} alt={`New product image ${index + 1}`} />
                        <figcaption>{index === 0 ? "New primary" : `Image ${index + 1}`}</figcaption>
                      </figure>
                    ))}
                    {!previewUrls.length && visibleGallery.map((image, index) => (
                      <figure className="product-image-preview" key={image.id ?? image.url}>
                        <img src={image.url} alt={image.alt_text || `${form.name} image ${index + 1}`} />
                        <figcaption>{image.is_primary ? "Primary image" : `Image ${index + 1}`}</figcaption>
                      </figure>
                    ))}
                    <button
                      type="button"
                      className="product-image-remove"
                      disabled={saving}
                      onClick={() => {
                        setSelectedImages([]);
                        setRemoveSavedImages(false);
                        setImageError("");
                      }}
                    >
                      {previewUrls.length ? "Discard replacement" : "Remove saved images"}
                    </button>
                  </div>
                )}
                {removeSavedImages && <p className="product-hint">Saved images will be removed when you save.</p>}
              </section>

              <section className="product-section" aria-labelledby="product-variants-heading">
                <div className="product-section-head">
                  <span className="product-section-number" aria-hidden="true">04</span>
                  <div>
                    <h2 id="product-variants-heading">Product variants &amp; SKU matrix</h2>
                    <p>Use variants when options such as color or size have their own identifiers.</p>
                  </div>
                </div>
                <label className="product-checkbox variant-mode-toggle">
                  <input
                    type="checkbox"
                    checked={multiVariant}
                    onChange={(event) => {
                      setMultiVariant(event.target.checked);
                      setVariantErrors([]);
                    }}
                  />
                  <span>
                    <strong>Enable multi-variant product</strong>
                    <small>Each row is saved as an independently searchable variant SKU.</small>
                  </span>
                </label>
                {multiVariant && (
                  <div className="variant-matrix">
                    <div className="variant-matrix-heading">
                      <div>
                        <strong>Variant options</strong>
                        <small>At least one row. Every row requires an option and unique SKU.</small>
                      </div>
                      <button
                        type="button"
                        className="catalog-primary"
                        onClick={() => {
                          setVariants((current) => [...current, newVariant()]);
                          setVariantsDirty(true);
                        }}
                      >
                        + Add variant
                      </button>
                    </div>
                    {fieldErrors.variants && <p className="product-error" role="alert">{fieldErrors.variants}</p>}
                    {variants.length === 0 ? (
                      <p className="variant-empty">No variants added yet.</p>
                    ) : (
                      <div className="variant-table-scroll">
                        <table className="variant-table">
                          <thead>
                            <tr>
                              <th>Variant name</th><th>SKU</th><th>Barcode</th>
                              <th>Color</th><th>Size</th><th>Price</th><th>GST</th><th>Remove</th>
                            </tr>
                          </thead>
                          <tbody>
                            {variants.map((variant, index) => (
                              <tr key={`variant-${index}`}>
                                {["name", "sku", "barcode", "color", "size", "sell_price", "gst_rate"].map((field) => (
                                  <td key={field}>
                                    <label className="catalog-sr-only" htmlFor={`variant-${index}-${field}`}>
                                      Variant {index + 1} {field.replace("_", " ")}
                                    </label>
                                    <input
                                      id={`variant-${index}-${field}`}
                                      type={field === "sell_price" || field === "gst_rate" ? "number" : "text"}
                                      min={field === "sell_price" || field === "gst_rate" ? "0" : undefined}
                                      max={field === "gst_rate" ? "100" : undefined}
                                      step={field === "sell_price" || field === "gst_rate" ? "0.01" : undefined}
                                      value={variant[field]}
                                      placeholder={field === "sell_price" ? "₹" : field === "gst_rate" ? "%" : field}
                                      aria-invalid={Boolean(variantErrors[index]?.[field] || (field === "color" && variantErrors[index]?.attributes))}
                                      onChange={(event) => updateVariant(index, field, event.target.value)}
                                    />
                                    {variantErrors[index]?.[field] && <small className="product-error">{variantErrors[index][field]}</small>}
                                    {field === "color" && variantErrors[index]?.attributes && <small className="product-error">{variantErrors[index].attributes}</small>}
                                  </td>
                                ))}
                                <td>
                                  <button
                                    type="button"
                                    className="variant-remove"
                                    aria-label={`Remove variant ${index + 1}`}
                                    onClick={() => {
                                      setVariants((current) => current.filter((_, rowIndex) => rowIndex !== index));
                                      setVariantsDirty(true);
                                      setVariantErrors((current) => current.filter((_, rowIndex) => rowIndex !== index));
                                    }}
                                  >×</button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </section>

              <section className="product-section" aria-labelledby="product-status-heading">
                <div className="product-section-head">
                  <span className="product-section-number" aria-hidden="true">05</span>
                  <div>
                    <h2 id="product-status-heading">Catalog status</h2>
                    <p>Control whether this product is available in the shared catalog.</p>
                  </div>
                </div>

                <div className="product-status-row">
                  <label className="product-checkbox" htmlFor="product-is_active">
                    <input
                      id="product-is_active"
                      type="checkbox"
                      checked={form.is_active}
                      onChange={(event) => updateField("is_active", event.target.checked)}
                    />
                    <span>
                      <strong>Active product</strong>
                      <small>Inactive products remain in the catalog but are marked unavailable.</small>
                    </span>
                  </label>

                  {editing && (
                    <p className="product-stock-note">
                      Current stock on hand: <strong>{stockOnHand} units</strong> across
                      your stock scope. Catalog edits do not change this balance.
                    </p>
                  )}
                </div>
              </section>

              <footer className="product-form-actions">
                <Link className="catalog-secondary" to="/catalog">
                  Cancel
                </Link>
                <button type="submit" className="catalog-primary" disabled={saving}>
                  {submitLabel}
                </button>
              </footer>
            </form>
          </>
        )}
      </div>
    </AppShell>
  );
}
