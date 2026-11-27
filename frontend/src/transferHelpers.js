import { clearSession } from "./auth";

export const TRANSFER_STATUSES = [
  { value: "requested", label: "Requested" },
  { value: "approved", label: "Approved" },
  { value: "dispatched", label: "Dispatched" },
  { value: "received", label: "Received" },
  { value: "cancelled", label: "Cancelled" },
];

const RETRY_KEY_PREFIX = "optico.transfer.retry.";

export function newRetryUuid() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === "x" ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

export function getPersistedRetryUuid(key) {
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
    // Session storage can be unavailable in hardened browser contexts.
  }
  return value;
}

export function clearPersistedRetryUuid(key) {
  try {
    sessionStorage.removeItem(RETRY_KEY_PREFIX + key);
  } catch {
    // Ignore storage failures; the in-memory retry key still works.
  }
}

export function isHeadOffice(user) {
  return Boolean(user?.is_superuser || user?.role === "super_admin");
}

export function assignedBranchId(user) {
  const raw = user?.branch?.id ?? user?.branch_id ?? null;
  if (raw === null || raw === undefined || raw === "") return null;
  const numeric = Number(raw);
  return Number.isFinite(numeric) ? numeric : raw;
}

export function canRequestTransfer(user) {
  if (isHeadOffice(user)) return true;
  if (!["staff", "manager"].includes(user?.role)) return false;
  return Boolean(assignedBranchId(user));
}

export function branchLabel(branch) {
  if (!branch) return "—";
  return branch.code ? `${branch.code} · ${branch.name}` : branch.name || "—";
}

export function shortBranchLabel(branch) {
  if (!branch) return "—";
  return branch.code || branch.name || "—";
}

export function canActOnTransfer(user, transfer, action) {
  if (!transfer) return false;
  if (isHeadOffice(user)) return true;
  if (!["staff", "manager"].includes(user?.role)) return false;

  const mine = assignedBranchId(user);
  if (mine === null) return false;

  const source = transfer.source_branch?.id;
  const destination = transfer.destination_branch?.id;
  const involvesMine = mine === Number(source) || mine === Number(destination);

  if (action === "approve") {
    return user.role === "manager" && involvesMine;
  }
  if (action === "dispatch") {
    return mine === Number(source);
  }
  if (action === "receive") {
    return mine === Number(destination);
  }
  if (action === "cancel") {
    return involvesMine;
  }
  return false;
}

export function allowedActions(user, transfer) {
  if (!transfer) return [];
  const status = transfer.status;
  const candidates = [];
  if (status === "requested") {
    candidates.push("approve", "cancel");
  } else if (status === "approved") {
    candidates.push("dispatch", "cancel");
  } else if (status === "dispatched") {
    candidates.push("receive");
  }
  return candidates.filter((action) => canActOnTransfer(user, transfer, action));
}

export function statusTone(status) {
  return {
    requested: "amber",
    approved: "blue",
    dispatched: "indigo",
    received: "emerald",
    cancelled: "slate",
  }[status] || "slate";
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

export function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatShortDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function quantityLabel(value, unit = "units") {
  const numeric = Number(value) || 0;
  return `${numeric} ${numeric === 1 ? unit.replace(/s$/, "") : unit}`;
}

export function parsePositiveInt(value) {
  const text = String(value ?? "").trim();
  if (!/^\d+$/.test(text)) return null;
  const numeric = Number(text);
  return Number.isSafeInteger(numeric) && numeric > 0 ? numeric : null;
}

export function lineKey(line) {
  if (!line) return "0";
  return String(line.id ?? 0);
}

export function eventDetail(event) {
  const details = event?.details || {};
  if (event?.action === "approve") {
    return `Approved ${details.quantity_approved ?? "—"} units · ${details.reserved_at_source ?? 0} reserved at source`;
  }
  if (event?.action === "dispatch") {
    return `Dispatched ${details.quantity_dispatched ?? "—"} units · movement #${details.stock_movement ?? "—"}`;
  }
  if (event?.action === "receive") {
    const lines = Array.isArray(details.lines) ? details.lines : [];
    const parts = lines.map(
      (item) =>
        `line ${item.line}: ${item.received_quantity ?? 0} received / ${item.discrepancy_quantity ?? 0} discrepancy`,
    );
    return [
      ...parts,
      `${details.quantity_in_transit_remaining ?? 0} units still in transit`,
    ].join(" · ");
  }
  if (event?.action === "cancel") {
    return `Released ${details.released_reservation ?? 0} reserved units`;
  }
  return event?.note || "";
}
