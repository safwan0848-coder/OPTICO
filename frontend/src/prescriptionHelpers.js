import {
  handleUnauthorized,
  mapCustomerFieldErrors as mapApiFieldErrors,
  readApiError,
} from "./customerHelpers";

export const PRESCRIPTION_OPTICAL_FIELDS = [
  "od_sph",
  "od_cyl",
  "od_axis",
  "od_add",
  "os_sph",
  "os_cyl",
  "os_axis",
  "os_add",
  "pd",
];

const QUARTER_DIOPTER_FIELDS = ["od_sph", "od_cyl", "od_add", "os_sph", "os_cyl", "os_add"];
const AXIS_FIELDS = ["od_axis", "os_axis"];

export const EMPTY_PRESCRIPTION_FORM = {
  prescription_date: "",
  branch: "",
  od_sph: "",
  od_cyl: "",
  od_axis: "",
  od_add: "",
  os_sph: "",
  os_cyl: "",
  os_axis: "",
  os_add: "",
  pd: "",
  notes: "",
};

export function getPrescriptionCapabilities(user) {
  return {
    canView: Boolean(user?.can_view_prescriptions),
    canRecord: Boolean(user?.can_record_prescriptions),
    canSelectBranch: Boolean(user?.is_superuser || user?.role === "super_admin"),
  };
}

export { handleUnauthorized, readApiError };

export function mapPrescriptionFieldErrors(data) {
  return mapApiFieldErrors(data);
}

function stringValue(value) {
  if (value === null || value === undefined) return "";
  return String(value);
}

export function prescriptionFormFromRecord(record) {
  const form = { ...EMPTY_PRESCRIPTION_FORM };
  if (!record) return form;

  form.prescription_date = stringValue(record.prescription_date);
  form.branch = stringValue(record.branch_code);
  form.notes = stringValue(record.notes);
  PRESCRIPTION_OPTICAL_FIELDS.forEach((field) => {
    form[field] = stringValue(record[field]);
  });
  return form;
}

export function isBlankPrescriptionValue(value) {
  return stringValue(value).trim() === "";
}

function decimalError(value, field, label, decimalPlaces, quarterStep = false) {
  const text = stringValue(value).trim();
  if (!text) return null;
  if (!/^-?\d+(?:\.\d+)?$/.test(text)) {
    return `${label} must be a number.`;
  }

  const number = Number(text);
  if (!Number.isFinite(number)) return `${label} must be a number.`;
  const maximum = 10 ** (5 - decimalPlaces) - 10 ** -decimalPlaces;
  if (Math.abs(number) > maximum) return `${label} is too large.`;

  const decimalText = text.split(".")[1] || "";
  if (decimalText.length > decimalPlaces) {
    return `${label} allows up to ${decimalPlaces} decimal place${decimalPlaces === 1 ? "" : "s"}.`;
  }
  if (quarterStep && Math.abs(number * 4 - Math.round(number * 4)) > 0.0000001) {
    return "Use quarter-diopter increments (0.25).";
  }
  return null;
}

function axisError(value, label) {
  const text = stringValue(value).trim();
  if (!text) return null;
  if (!/^\d+$/.test(text)) return `${label} must be a whole number from 0 to 180.`;
  const number = Number(text);
  if (!Number.isInteger(number) || number < 0 || number > 180) {
    return `${label} must be from 0 to 180.`;
  }
  return null;
}

function isValidDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  return (
    date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day
  );
}

export function validatePrescriptionForm(form, capabilities) {
  const errors = {};

  if (!stringValue(form.prescription_date).trim()) {
    errors.prescription_date = "Select the prescription date.";
  } else if (!isValidDate(stringValue(form.prescription_date).trim())) {
    errors.prescription_date = "Enter a valid date.";
  }

  if (capabilities.canSelectBranch && !stringValue(form.branch).trim()) {
    errors.branch = "Select a branch for this prescription.";
  }

  QUARTER_DIOPTER_FIELDS.forEach((field) => {
    const error = decimalError(form[field], field, field.toUpperCase(), 2, true);
    if (error) errors[field] = error;
  });

  AXIS_FIELDS.forEach((field) => {
    const error = axisError(form[field], field.toUpperCase());
    if (error) errors[field] = error;
  });

  const pdError = decimalError(form.pd, "pd", "PD", 1);
  if (pdError) errors.pd = pdError;

  return errors;
}

export function buildPrescriptionPayload(form, customerId, options = {}) {
  const payload = {
    customer: Number(customerId),
    prescription_date: stringValue(form.prescription_date).trim(),
    source: "external",
    notes: stringValue(form.notes).trim(),
  };

  PRESCRIPTION_OPTICAL_FIELDS.forEach((field) => {
    payload[field] = stringValue(form[field]).trim();
  });

  if (options.includeBranch) payload.branch = stringValue(form.branch).trim();
  if (options.supersedes) payload.supersedes = Number(options.supersedes);

  return payload;
}

export function formatPrescriptionDate(value) {
  const text = stringValue(value).trim();
  if (!text) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (!match) return formatPrescriptionTimestamp(text);
  const [, year, month, day] = match;
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(Number(year), Number(month) - 1, Number(day))));
}

export function formatPrescriptionTimestamp(value) {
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

export function displayPrescriptionValue(value) {
  if (value === null || value === undefined || stringValue(value).trim() === "") return "—";
  return stringValue(value);
}

export function prescriptionSourceLabel(value) {
  if (value === "in_store") return "In-store refraction";
  if (value === "external") return "External prescription";
  return displayPrescriptionValue(value);
}

export function correctionStatus(row, rows) {
  if (!row) return "—";
  if (row.supersedes) {
    return `Correction of ${row.supersedes_reference || `RX-${String(row.supersedes).padStart(6, "0")}`}`;
  }
  const correction = (rows || []).find(
    (candidate) => candidate.supersedes === row.id || String(candidate.supersedes) === String(row.id),
  );
  if (correction) return `Corrected by ${correction.reference}`;
  return "Original";
}

export function correctionStatusKind(row, rows) {
  if (row?.supersedes) return "correction";
  return correctionStatus(row, rows) !== "Original" ? "corrected" : "original";
}
