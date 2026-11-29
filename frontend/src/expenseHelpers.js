import { formatCurrency, parseApiError } from "./posHelpers";

export const EXPENSE_CATEGORIES = [
  ["packaging_consumables", "Packaging & Consumables"],
  ["electricity", "Electricity (BESCOM)"],
  ["store_maintenance", "Store Maintenance"],
  ["marketing_sms", "Marketing & SMS"],
  ["showroom_rent", "Showroom Rent"],
  ["salaries_incentives", "Salaries & Incentives"],
  ["office_supplies", "Office Supplies"],
  ["other", "Other"],
];

export const EXPENSE_PAYMENT_METHODS = [
  ["cash_drawer", "Cash Drawer"],
  ["petty_cash", "Petty Cash #01"],
  ["upi", "UPI (GPay / PhonePe)"],
  ["bank_transfer", "Bank Transfer (NEFT/RTGS)"],
  ["corporate_card", "Corporate Credit Card"],
  ["other", "Other"],
];

const categoryLabels = new Map(EXPENSE_CATEGORIES);
const paymentLabels = new Map(EXPENSE_PAYMENT_METHODS);

export function expenseCategoryLabel(code) {
  return categoryLabels.get(code) || code || "—";
}

export function expensePaymentLabel(code) {
  return paymentLabels.get(code) || code || "—";
}

export function localIsoDate(value = new Date()) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function formatExpenseDate(value) {
  if (!value) return "—";
  const [year, month, day] = String(value).split("-").map(Number);
  if (!year || !month || !day) return String(value);
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(year, month - 1, day));
}

export function expenseRetryUuid() {
  return window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
}

export { formatCurrency, parseApiError };
