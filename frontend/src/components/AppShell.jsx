import { Link, NavLink, useNavigate } from "react-router-dom";
import { clearSession, getStoredUser } from "../auth";
import { getCustomerCapabilities } from "../customerHelpers";
import { canVendorWrite } from "../vendorPurchaseHelpers";

function navClass({ isActive }) {
  return isActive ? "app-nav-link app-nav-link-active" : "app-nav-link";
}

export default function AppShell({ children, contentClassName = "" }) {
  const navigate = useNavigate();
  const user = getStoredUser();
  const canWrite = user?.role === "super_admin" || user?.is_superuser;
  const canPostStock =
    canWrite || (user?.role === "manager" && Boolean(user?.branch));
  const canWriteVendor = canVendorWrite(user);
  const { canManageCustomers } = getCustomerCapabilities(user);
  const branchLabel = user?.branch
    ? `${user.branch.code} · ${user.branch.name}`
    : "All branches";

  function logout() {
    clearSession();
    navigate("/login", { replace: true });
  }

  return (
    <div className="app-shell">
      <aside className="app-sidebar">
        <Link className="app-brand" to="/catalog">
          <span className="app-brand-mark" aria-hidden="true">O</span>
          <span className="app-brand-copy">
            <strong>OPTICO</strong>
            <small>Optical Retail POS</small>
          </span>
        </Link>

        <nav className="app-nav" aria-label="Primary navigation">
          <p className="app-nav-heading">Store operations</p>
          <NavLink to="/dashboard" end className={navClass}>
            Dashboard
          </NavLink>

          <p className="app-nav-heading">Inventory</p>
          <NavLink to="/catalog" end className={navClass}>
            Product catalog
          </NavLink>
          {canWrite && (
            <NavLink to="/catalog/new" className={navClass}>
              Add product
            </NavLink>
          )}
          <NavLink to="/stock" end className={navClass}>
            Branch stock
          </NavLink>
          {canPostStock && (
            <NavLink to="/stock/add" className={navClass}>
              Add stock
            </NavLink>
          )}
          <NavLink to="/stock/history" className={navClass}>
            Stock history
          </NavLink>
          <NavLink to="/transfers" className={navClass}>
            Stock transfers
          </NavLink>
          <span className="app-nav-link app-nav-link-disabled">Barcode &amp; labels</span>
          {canPostStock && (
            <NavLink to="/stock/import" className={navClass}>
              Bulk import
            </NavLink>
          )}

          <p className="app-nav-heading">Customers &amp; prescriptions</p>
          <NavLink to="/customers" end className={navClass}>
            Customer directory
          </NavLink>
          {canManageCustomers && (
            <NavLink to="/customers/new" className={navClass}>
              Register customer
            </NavLink>
          )}

          <p className="app-nav-heading">Procurement</p>
          <NavLink to="/suppliers" end className={navClass}>
            Vendor directory
          </NavLink>
          <NavLink to="/vendor-bills" end className={navClass}>
            Vendor bills
          </NavLink>
          {canWriteVendor && (
            <NavLink to="/vendor-bills/new" className={navClass}>
              Record vendor bill
            </NavLink>
          )}

          <p className="app-nav-heading">Operations</p>
          <NavLink to="/orders" end className={navClass}>
            Pending Orders
          </NavLink>
          <NavLink to="/orders/lab" className={navClass}>
            Lab Orders
          </NavLink>
          <NavLink to="/pos" className={navClass}>
            Billing &amp; POS
          </NavLink>
          <NavLink to="/expenses" className={navClass}>
            Daily expenses
          </NavLink>
          <span className="app-nav-link app-nav-link-disabled">Reports</span>
          {canWrite ? (
            <NavLink to="/settings/branches" className={navClass}>
              Settings
            </NavLink>
          ) : (
            <span className="app-nav-link app-nav-link-disabled">Settings</span>
          )}
        </nav>

        <div className="app-sidebar-footer">
          <span className="app-branch-dot" aria-hidden="true" />
          <div>
            <strong>{branchLabel}</strong>
            <small>Signed-in branch scope</small>
          </div>
        </div>
      </aside>

      <div className="app-main">
        <header className="app-topbar">
          <nav className="app-mobile-nav" aria-label="Compact navigation">
            <NavLink to="/dashboard" end className={navClass}>
              Dashboard
            </NavLink>
            <NavLink to="/catalog" end className={navClass}>
              Catalog
            </NavLink>
            {canWrite && (
              <NavLink to="/catalog/new" className={navClass}>
                Add product
              </NavLink>
            )}
            <NavLink to="/stock" end className={navClass}>
              Branch stock
            </NavLink>
            {canPostStock && (
              <NavLink to="/stock/add" className={navClass}>
                Add stock
              </NavLink>
            )}
            <NavLink to="/stock/history" className={navClass}>
              Stock history
            </NavLink>
            {canPostStock && (
              <NavLink to="/stock/import" className={navClass}>
                Bulk import
              </NavLink>
            )}
            <NavLink to="/transfers" className={navClass}>
              Transfers
            </NavLink>
            <NavLink to="/customers" end className={navClass}>
              Customers
            </NavLink>
            <NavLink to="/orders" end className={navClass}>
              Orders
            </NavLink>
            <NavLink to="/orders/lab" className={navClass}>
              Lab Orders
            </NavLink>
            <NavLink to="/pos" className={navClass}>
              Billing &amp; POS
            </NavLink>
            <NavLink to="/expenses" className={navClass}>
              Expenses
            </NavLink>
            <NavLink to="/suppliers" end className={navClass}>
              Vendors
            </NavLink>
            <NavLink to="/vendor-bills" end className={navClass}>
              Vendor bills
            </NavLink>
            {canWriteVendor && (
              <NavLink to="/vendor-bills/new" className={navClass}>
                Record bill
              </NavLink>
            )}
            {canWrite && (
              <NavLink to="/settings/branches" className={navClass}>
                Branches
              </NavLink>
            )}
            {canManageCustomers && (
              <NavLink to="/customers/new" className={navClass}>
                Register customer
              </NavLink>
            )}
          </nav>

          <div className="app-topbar-right">
            <span className="app-branch-chip">{branchLabel}</span>
            <div className="app-user">
              <span className="app-user-avatar" aria-hidden="true">
                {(user?.full_name || user?.email || "U").slice(0, 1).toUpperCase()}
              </span>
              <span className="app-user-copy">
                <strong>{user?.full_name || user?.email}</strong>
                <small>{user?.role_label || user?.role}</small>
              </span>
            </div>
            <button type="button" className="app-signout" onClick={logout}>
              Sign out
            </button>
          </div>
        </header>

        <main className={`app-content ${contentClassName}`.trim()}>{children}</main>
      </div>
    </div>
  );
}
