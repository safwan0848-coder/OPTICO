import { normalizePhone } from "./customerHelpers";

const NO_MATCH = 99;

export const FULFILLMENT_IN_STOCK = "in_stock";
export const FULFILLMENT_EXTERNAL = "external_sourcing";

export function normalizedCode(value) {
  return String(value || "").trim().toUpperCase();
}

export function formatCurrency(value) {
  if (value === null || value === undefined || value === "") return "—";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return String(value);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount);
}

export function cartKey(
  productId,
  variantId,
  fulfillment = FULFILLMENT_IN_STOCK,
  promotionId = null,
) {
  return `${productId}:${variantId || "product"}:${fulfillment}:${promotionId || "none"}`;
}

export function formatOrderDate(value, includeTime = false) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    ...(includeTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  }).format(date);
}

export function parseApiError(error, fallback = "The request could not be completed.") {
  const data = error?.response?.data;
  if (!data) return fallback;
  if (typeof data === "string") return data;
  if (data.detail) return String(data.detail);
  if (data.error) return String(data.error);

  const messages = [];
  Object.entries(data).forEach(([field, value]) => {
    if (Array.isArray(value)) {
      value.forEach((item) => messages.push(String(item)));
    } else if (value && typeof value === "object") {
      Object.values(value).forEach((item) => {
        if (Array.isArray(item)) {
          item.forEach((entry) => messages.push(String(entry)));
        } else if (item) {
          messages.push(String(item));
        }
      });
    } else if (value) {
      messages.push(String(value));
    }
    if (messages.length === 0) messages.push(`Check the ${field} field.`);
  });
  return messages.join(" ") || fallback;
}

export function phoneForLookup(value) {
  return normalizePhone(value);
}

function identifierScore(identifier, query) {
  const code = normalizedCode(identifier);
  if (!code || !query) return NO_MATCH;
  if (code === query) return 0;
  if (code.startsWith(query)) return 1;
  if (code.includes(query)) return 2;
  return NO_MATCH;
}

function textScore(text, query) {
  if (!query) return NO_MATCH;
  const value = String(text || "").trim().toLowerCase();
  const needle = String(query || "").trim().toLowerCase();
  if (!value || !needle) return NO_MATCH;
  if (value === needle) return 3;
  if (value.startsWith(needle)) return 4;
  if (value.includes(needle)) return 5;
  return NO_MATCH;
}

/**
 * Rank stock-lookup results so an exact barcode/SKU wins over a substring hit.
 * For multi-variant products an exact product-level identifier is purposely not
 * treated as an exact saleable item: the cashier must choose the exact variant.
 */
export function rankStockProducts(products, query) {
  const needle = normalizedCode(query);
  const textNeedle = String(query || "").trim().toLowerCase();

  return (products || [])
    .map((product, index) => {
      let rank = Math.min(
        identifierScore(product.barcode, needle),
        identifierScore(product.sku, needle),
        textScore(product.name, textNeedle) + 2,
        textScore(product.brand, textNeedle) + 2,
      );
      let exactVariantId = null;

      if (product.has_variants) {
        let variantRank = NO_MATCH;
        (product.variants || []).forEach((variant) => {
          const score = Math.min(
            identifierScore(variant.barcode, needle),
            identifierScore(variant.sku, needle),
            textScore(variant.name, textNeedle) + 2,
          );
          if (score < variantRank) {
            variantRank = score;
            exactVariantId = score === 0 ? variant.id : null;
          }
        });

        const productIdentifierScore = Math.min(
          identifierScore(product.barcode, needle),
          identifierScore(product.sku, needle),
        );
        const ambiguousPenalty = productIdentifierScore === 0 ? 3 : 1;
        rank = Math.min(
          rank,
          variantRank,
          productIdentifierScore + ambiguousPenalty,
        );
        if (rank !== 0) exactVariantId = null;
      }

      return { product, rank, exactVariantId, index };
    })
    .sort((left, right) => left.rank - right.rank || left.index - right.index);
}

/** Flatten the branch stock lookup into exact saleable items. */
export function sellableItems(product) {
  if (!product) return [];
  if (product.has_variants) {
    return (product.variants || [])
      .filter((variant) => variant.selectable !== false)
      .map((variant) => ({
        productId: product.id,
        variantId: variant.id,
        sku: variant.sku,
        barcode: variant.barcode,
        name: variant.name || "Variant",
        attributes: variant.attributes || {},
        available: Number(variant.current_quantity || 0),
      }));
  }
  if (!product.product_item) return [];
  return [
    {
      productId: product.id,
      variantId: null,
      sku: product.sku,
      barcode: product.barcode,
      name: "Standard item",
      attributes: {},
      available: Number(product.product_item.current_quantity || 0),
    },
  ];
}

/** One server-facing sale line, shared by quote and finalization requests. */
export function saleLinePayload(line) {
  const fulfillment = line.fulfillment || FULFILLMENT_IN_STOCK;
  const payload = {
    product: Number(line.productId),
    quantity: Number(line.quantity),
    fulfillment,
    ...(line.variantId ? { variant: Number(line.variantId) } : {}),
    ...(line.promotionId ? { promotion: Number(line.promotionId) } : {}),
  };

  if (fulfillment === FULFILLMENT_EXTERNAL) {
    payload.prescription = line.prescription
      ? Number(line.prescription)
      : null;
    payload.lab_or_supplier = String(line.lab_or_supplier || "").trim();
    if (line.expected_date) payload.expected_date = line.expected_date;
  }

  return payload;
}

export function buildQuotePayload({ branchCode, customerId, cart }) {
  const payload = {
    lines: Object.values(cart || {}).map(saleLinePayload),
  };
  if (customerId) payload.customer = customerId;
  if (branchCode) payload.branch = branchCode;
  return payload;
}

export function saleLineFingerprint(line) {
  return [
    line.productId,
    line.variantId || null,
    line.promotionId || null,
    Number(line.quantity),
    line.fulfillment || FULFILLMENT_IN_STOCK,
    line.fulfillment === FULFILLMENT_EXTERNAL
      ? line.prescription || null
      : null,
    line.fulfillment === FULFILLMENT_EXTERNAL
      ? String(line.lab_or_supplier || "").trim()
      : "",
    line.fulfillment === FULFILLMENT_EXTERNAL ? line.expected_date || "" : "",
  ];
}

/** Client-side mirror of the server's product/variant promotion scope rules. */
export function promotionMatchesLine(promotion, line) {
  if (!promotion || !line) return false;
  const productId = Number(line.productId);
  const variantId = line.variantId ? Number(line.variantId) : null;
  return (promotion.items || []).some((item) => {
    if (Number(item.product) !== productId) return false;
    if (variantId !== null) {
      return item.variant === null || item.variant === undefined
        ? true
        : Number(item.variant) === variantId;
    }
    return item.variant === null || item.variant === undefined;
  });
}

export function eligiblePromotionsForLine(promotions, line) {
  return (promotions || []).filter((promotion) =>
    promotionMatchesLine(promotion, line),
  );
}
