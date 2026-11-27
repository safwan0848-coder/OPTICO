import { clearSession } from "./auth";

export function getCustomerCapabilities(user) {
  const isSuperAdmin = user?.role === "super_admin" || user?.is_superuser;
  const isAssignedBranchUser =
    (user?.role === "staff" || user?.role === "manager") && Boolean(user?.branch);

  return {
    canManageCustomers: isSuperAdmin || isAssignedBranchUser,
    canSelectBranch: isSuperAdmin,
    isSuperAdmin,
  };
}

export function normalizePhone(value) {
  const digits = String(value || "").replace(/\D/g, "");
  if (digits.startsWith("00")) return digits.slice(2);
  if (digits.length === 12 && digits.startsWith("91")) return digits.slice(2);
  return digits;
}

export function isValidPhoneInput(value) {
  const raw = String(value || "").trim();
  if (!/^[0-9+\-()\s]+$/.test(raw)) return false;
  const digits = normalizePhone(raw);
  return digits.length >= 8 && digits.length <= 15;
}

export function customerBranchCode(customer) {
  return customer?.originating_branch_code || customer?.originating_branch?.code || "";
}

export function customerBranchName(customer) {
  return customer?.originating_branch?.name || customerBranchCode(customer) || "—";
}

export function formatCustomerDate(value, includeTime = false) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    ...(includeTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  });
}

export function readApiError(err, fallback) {
  return err?.response?.data?.detail || fallback;
}

export function handleUnauthorized(err, navigate) {
  if (err?.response?.status !== 401) return false;
  clearSession();
  navigate("/login", { replace: true });
  return true;
}

export function mapCustomerFieldErrors(data) {
  const errors = {};
  if (!data || typeof data !== "object" || Array.isArray(data)) return errors;

  Object.entries(data).forEach(([field, value]) => {
    if (field === "detail" || field === "match") return;
    if (Array.isArray(value)) {
      errors[field] = value.map((item) => String(item)).join(" ");
    } else if (value && typeof value === "object") {
      errors[field] = Object.values(value)
        .flat()
        .map((item) => String(item))
        .join(" ");
    } else if (value) {
      errors[field] = String(value);
    }
  });

  return errors;
}
