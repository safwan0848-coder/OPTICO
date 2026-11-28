import { parseApiError } from "./posHelpers";

export const RETURN_REASONS = [
  {
    value: "changed_mind",
    label: "Changed Mind",
    hint: "Customer dissatisfaction with style or fit",
    icon: "sentiment_dissatisfied",
  },
  {
    value: "defective",
    label: "Defective / Manufacturing Flaw",
    hint: "Hinge, coating, plating, or lens-mount defect",
    icon: "broken_image",
  },
  {
    value: "wrong_item",
    label: "Wrong Item",
    hint: "Dispensed item differs from the requested spec",
    icon: "swap_horiz",
  },
  {
    value: "other",
    label: "Other / Clinical Re-evaluation",
    hint: "Optometrist or fitting assessment required",
    icon: "biotech",
  },
];

export const RETURN_CONDITIONS = [
  {
    value: "resellable",
    label: "Resellable",
    badge: "Immediate Restock",
    icon: "verified",
  },
  {
    value: "non_resellable",
    label: "Non-resellable",
    badge: "RTV Escrow",
    icon: "warehouse",
  },
];

export function returnReasonLabel(value) {
  return RETURN_REASONS.find((reason) => reason.value === value)?.label || value || "—";
}

export function returnConditionLabel(value) {
  return RETURN_CONDITIONS.find((condition) => condition.value === value)?.label || value || "—";
}

export function newRetryUuid() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === "x" ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

export function parseReturnFieldErrors(error, fallback) {
  const data = error?.response?.data;
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    return { detail: parseApiError(error, fallback) };
  }

  const errors = {};
  Object.entries(data).forEach(([field, value]) => {
    const message = Array.isArray(value)
      ? value.map((item) => String(item)).join(" ")
      : String(value ?? "");
    if (field === "detail" || field === "non_field_errors") {
      errors.detail = message;
      return;
    }
    errors[field] = message;
  });
  return errors;
}

export function returnDisplayId(record) {
  if (!record) return "—";
  const year = new Date(record.created_at || Date.now()).getFullYear();
  return `RET-${year}-${String(record.id).padStart(4, "0")}`;
}

export function returnStockEffect(quantity, condition) {
  const units = Number(quantity) || 0;
  if (condition === "resellable") return { delta: units, label: "resellable add" };
  return { delta: 0, label: "routed to escrow" };
}

export function signedUnits(value) {
  const number = Number(value || 0);
  return number > 0 ? `+${number}` : String(number);
}
