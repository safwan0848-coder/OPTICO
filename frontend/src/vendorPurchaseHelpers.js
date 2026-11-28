import { clearSession } from "./auth";

const RETRY_KEY_PREFIX = "optico.vendor-purchase.retry.";

export const PAYMENT_METHODS = [
  { value: "cash", label: "Cash" },
  { value: "card", label: "Card" },
  { value: "upi", label: "UPI" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "cheque", label: "Cheque" },
];

export function isVendorHeadOffice(user) {
  return Boolean(user?.is_superuser || user?.role === "super_admin");
}

export function canVendorWrite(user) {
  if (isVendorHeadOffice(user)) return true;
  return user?.role === "manager" && Boolean(user?.branch?.id ?? user?.branch_id);
}

export function assignedBranchCode(user) {
  return user?.branch?.code || user?.branch_code || "";
}

export function writableBranchCode(user, selectedCode) {
  return isVendorHeadOffice(user) ? selectedCode : assignedBranchCode(user);
}

export function branchRequestParam(user, selectedCode) {
  const code = isVendorHeadOffice(user) ? selectedCode : assignedBranchCode(user);
  return code ? code : undefined;
}

export function newRetryUuid() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === "x" ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

export function getRetryUuid(key) {
  try {
    return sessionStorage.getItem(RETRY_KEY_PREFIX + key) || newRetryUuid();
  } catch {
    return newRetryUuid();
  }
}

export function persistRetryUuid(key, value) {
  try {
    sessionStorage.setItem(RETRY_KEY_PREFIX + key, value);
  } catch {
    // Session storage is optional; the in-memory retry UUID still works.
  }
  return value;
}

export function clearRetryUuid(key) {
  try {
    sessionStorage.removeItem(RETRY_KEY_PREFIX + key);
  } catch {
    // Ignore unavailable storage.
  }
}

export function formatCurrency(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "₹0.00";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(number);
}

export function formatDate(value) {
  if (!value) return "—";
  const date = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
}

export function variantLabel(variant) {
  if (!variant) return "Standard item";
  const attributes = Object.entries(variant.attributes || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join(" · ");
  return attributes ? `${variant.name || "Variant"} · ${attributes}` : variant.name || "Variant";
}

function flattenError(value, prefix = "") {
  if (Array.isArray(value)) {
    return value.flatMap((item) => flattenError(item, prefix));
  }
  if (value && typeof value === "object") {
    return Object.entries(value).flatMap(([key, item]) =>
      flattenError(item, prefix ? `${prefix}.${key}` : key),
    );
  }
  const text = String(value ?? "").trim();
  if (!text) return [];
  const label = prefix.replace(/\.\d+(?=\.)/g, "").replace(/\.\d+$/, "");
  if (label === "non_field_errors" || label === "detail") return [text];
  return [label ? `${label}: ${text}` : text];
}

export function formatApiError(err, fallback = "Something went wrong.") {
  const data = err?.response?.data;
  if (!data) return fallback;
  if (typeof data === "string") return data;
  const messages = flattenError(data);
  return messages.length ? messages.join(" · ") : fallback;
}

export function handleUnauthorized(err, navigate) {
  if (err?.response?.status !== 401) return false;
  clearSession();
  navigate("/login", { replace: true });
  return true;
}

export function failRequest(err, fallback, navigate, setter) {
  if (handleUnauthorized(err, navigate)) return;
  setter(formatApiError(err, fallback));
}

export function paymentMethodLabel(method) {
  return PAYMENT_METHODS.find((item) => item.value === method)?.label || method || "—";
}

export function receiptStatus(bill) {
  if (bill?.received) return "Received";
  return "Pending receipt";
}

export function settlementStatusLabel(status) {
  return {
    unpaid: "Unpaid",
    partially_paid: "Partially paid",
    paid: "Paid",
  }[status] || status || "Unpaid";
}
