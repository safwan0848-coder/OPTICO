import { Link } from "react-router-dom";

export function VendorIcon({ name, className = "text-[18px]" }) {
  return (
    <span className={`material-symbols-outlined ${className}`} aria-hidden="true">
      {name}
    </span>
  );
}

export function VendorBreadcrumb({ items }) {
  return (
    <nav
      className="flex flex-wrap items-center gap-space-xs font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider"
      aria-label="Procurement breadcrumb"
    >
      {items.map((item, index) => (
        <span className="flex items-center gap-space-xs" key={`${item.label}-${index}`}>
          {index > 0 && <VendorIcon name="chevron_right" className="text-[14px]" />}
          {item.to ? (
            <Link className="hover:text-secondary" to={item.to}>
              {item.label}
            </Link>
          ) : (
            <span className={item.current ? "text-secondary font-semibold" : ""}>
              {item.label}
            </span>
          )}
        </span>
      ))}
    </nav>
  );
}

export function VendorHeading({ breadcrumb, eyebrow, title, badge, description, actions }) {
  return (
    <section className="flex flex-col lg:flex-row lg:items-center justify-between gap-space-md mb-space-lg">
      <div className="flex flex-col min-w-0">
        {breadcrumb && <VendorBreadcrumb items={breadcrumb} />}
        {eyebrow && (
          <p className="font-label-sm text-label-sm text-secondary font-semibold uppercase tracking-wider mt-space-sm mb-space-xs">
            {eyebrow}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-space-sm">
          <h1 className="font-headline-xl text-headline-xl text-on-surface tracking-tight">
            {title}
          </h1>
          {badge}
        </div>
        {description && (
          <p className="font-body-md text-body-md text-on-surface-variant mt-0.5">
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-space-xs self-start lg:self-center shrink-0">
          {actions}
        </div>
      )}
    </section>
  );
}

const statTones = {
  default: "bg-surface-container-lowest text-on-surface",
  soft: "bg-surface-container-high text-secondary",
  success: "bg-tertiary-fixed text-on-tertiary-fixed",
  danger: "bg-error-container text-error",
  dark: "bg-primary-container text-on-primary",
};

export function VendorStatCard({ label, value, unit, hint, icon, tone = "default" }) {
  return (
    <article
      className={`p-space-lg rounded-xl shadow-sm flex flex-col justify-between ${statTones[tone]}`}
    >
      <div className="flex items-center justify-between gap-space-sm">
        <span className="font-body-sm text-body-sm text-on-surface-variant uppercase tracking-wider">
          {label}
        </span>
        {icon && (
          <span className="w-7 h-7 rounded-lg bg-surface-container flex items-center justify-center shrink-0">
            <VendorIcon name={icon} className="text-[17px]" />
          </span>
        )}
      </div>
      <div className="mt-space-md">
        <div className="flex items-baseline gap-space-xs flex-wrap">
          <span className="font-numeric-stat text-numeric-stat tracking-tight">{value}</span>
          {unit && <span className="font-label-md text-label-md opacity-80">{unit}</span>}
        </div>
        {hint && <p className="font-label-sm text-label-sm opacity-80 mt-space-xs">{hint}</p>}
      </div>
    </article>
  );
}

const badgeTones = {
  neutral: "bg-surface-container text-on-surface-variant",
  secondary: "bg-secondary-fixed text-on-secondary-fixed-variant",
  success: "bg-tertiary-fixed text-on-tertiary-fixed",
  danger: "bg-error-container text-on-error-container",
  dark: "bg-primary-container text-on-primary",
};

export function VendorBadge({ children, tone = "neutral", icon }) {
  return (
    <span
      className={`inline-flex items-center gap-1 px-space-sm py-0.5 rounded-full font-label-sm text-label-sm ${badgeTones[tone]}`}
    >
      {icon && <VendorIcon name={icon} className="text-[14px]" />}
      {children}
    </span>
  );
}

const alertTones = {
  error: "bg-error-container text-on-error-container",
  notice: "bg-secondary-fixed text-on-secondary-fixed-variant",
  guard: "bg-primary-container text-on-primary",
};

export function VendorAlert({ tone = "error", icon, title, children }) {
  const role = tone === "error" ? "alert" : "status";
  return (
    <div
      role={role}
      className={`rounded-xl p-space-md mb-space-lg flex items-start gap-space-sm shadow-sm ${alertTones[tone]}`}
    >
      {icon && <VendorIcon name={icon} className="text-[20px] shrink-0 mt-0.5" />}
      <div className="flex flex-col min-w-0">
        {title && (
          <span className="font-label-md text-label-md font-bold uppercase tracking-wide">
            {title}
          </span>
        )}
        <div className="font-body-md text-body-md leading-relaxed">{children}</div>
      </div>
    </div>
  );
}

export function VendorSectionCard({ title, subtitle, actions, children, className = "" }) {
  return (
    <section className={`bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden ${className}`}>
      {(title || actions) && (
        <div className="p-space-md flex flex-wrap items-center justify-between gap-space-sm bg-surface-container-low/40">
          <div>
            {title && (
              <h2 className="font-headline-md text-headline-md text-on-surface">{title}</h2>
            )}
            {subtitle && (
              <p className="font-body-sm text-body-sm text-on-surface-variant">{subtitle}</p>
            )}
          </div>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function VendorTableHead({ children }) {
  return (
    <thead className="bg-surface-container-low text-on-surface-variant uppercase font-label-sm text-label-sm tracking-wider">
      <tr>{children}</tr>
    </thead>
  );
}

export function VendorTh({ children, align = "left", className = "" }) {
  const alignment =
    align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left";
  return (
    <th className={`py-space-sm px-space-md whitespace-nowrap ${alignment} ${className}`}>
      {children}
    </th>
  );
}

export function VendorField({ label, required, hint, children, className = "" }) {
  return (
    <div className={`flex flex-col gap-1 ${className}`}>
      <label className="font-label-sm text-label-sm text-on-surface font-medium">
        {label}
        {required && <span className="text-error"> *</span>}
      </label>
      {children}
      {hint && <span className="font-body-sm text-body-sm text-on-surface-variant">{hint}</span>}
    </div>
  );
}

export const vendorInputClass =
  "w-full h-10 px-space-md rounded-lg bg-surface-container-low text-on-surface font-body-md text-body-md placeholder:text-on-surface-variant focus:outline-none focus:ring-2 focus:ring-secondary/40";

export function VendorEmptyState({ icon = "inventory_2", title, description, action }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-16 px-space-lg">
      <span className="w-12 h-12 rounded-xl bg-surface-container flex items-center justify-center text-secondary mb-space-md">
        <VendorIcon name={icon} className="text-[28px]" />
      </span>
      <h2 className="font-headline-md text-headline-md text-on-surface">{title}</h2>
      {description && (
        <p className="font-body-md text-body-md text-on-surface-variant mt-space-xs max-w-lg">
          {description}
        </p>
      )}
      {action && <div className="mt-space-md">{action}</div>}
    </div>
  );
}

export function VendorLoading({ label = "Loading records…" }) {
  return (
    <div className="flex items-center justify-center gap-space-sm py-16 text-on-surface-variant">
      <span className="material-symbols-outlined animate-spin text-[20px]" aria-hidden="true">
        progress_activity
      </span>
      <span className="font-body-md text-body-md" role="status">
        {label}
      </span>
    </div>
  );
}
