import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import { handleUnauthorized } from "../customerHelpers";
import {
  EXPENSE_CATEGORIES,
  EXPENSE_PAYMENT_METHODS,
  expenseCategoryLabel,
  expensePaymentLabel,
  expenseRetryUuid,
  formatCurrency,
  formatExpenseDate,
  localIsoDate,
  parseApiError,
} from "../expenseHelpers";
import "../expenses.css";

const EMPTY_FORM = {
  branch: "",
  expense_date: "",
  category: "",
  amount: "",
  payment_method: "cash_drawer",
  reference: "",
  note: "",
};

function Icon({ name, className = "" }) {
  return (
    <span className={`material-symbols-outlined ${className}`.trim()} aria-hidden="true">
      {name}
    </span>
  );
}

function Field({ label, children, required = false }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider">
        {label}
        {required ? " *" : ""}
      </span>
      {children}
    </label>
  );
}

function StatCard({ label, value, hint, icon }) {
  return (
    <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col justify-between gap-space-sm relative overflow-hidden">
      <div className="absolute top-0 right-0 w-24 h-24 bg-secondary/5 rounded-bl-full pointer-events-none" />
      <div className="flex items-center justify-between relative">
        <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant">
          {label}
        </span>
        <div className="w-7 h-7 rounded-lg bg-surface-container flex items-center justify-center text-secondary">
          <Icon name={icon} className="text-[17px]" />
        </div>
      </div>
      <div className="relative">
        <div className="font-numeric-stat text-numeric-stat text-on-surface tabular-nums break-words">
          {value}
        </div>
        <div className="font-body-sm text-body-sm text-on-surface-variant mt-1 truncate">
          {hint}
        </div>
      </div>
    </div>
  );
}

export default function DailyExpensesPage() {
  const navigate = useNavigate();
  const user = useMemo(() => getStoredUser(), []);
  const isSuperAdmin = Boolean(
    user?.is_superuser || user?.role === "super_admin",
  );
  const canWrite = Boolean(
    isSuperAdmin || (user?.role === "manager" && Boolean(user?.branch)),
  );

  const [branches, setBranches] = useState([]);
  const [preset, setPreset] = useState("today");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [category, setCategory] = useState("");
  const [branch, setBranch] = useState("");
  const [search, setSearch] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  const [formOpen, setFormOpen] = useState(false);
  const [formSaving, setFormSaving] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [formError, setFormError] = useState("");
  const [retryUuid, setRetryUuid] = useState("");

  useEffect(() => {
    if (!isSuperAdmin) return;
    let active = true;
    api
      .get("/branches/")
      .then(({ data: list }) => {
        if (active) setBranches((list || []).filter((item) => item.is_active));
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setBranches([]);
      });
    return () => {
      active = false;
    };
  }, [isSuperAdmin, navigate]);

  const loadExpenses = useCallback(async () => {
    setLoading(true);
    setError("");
    const params = { preset };
    if (preset === "custom") {
      if (!start || !end) {
        setLoading(false);
        setData(null);
        return;
      }
      params.start = start;
      params.end = end;
    }
    if (category) params.category = category;
    if (isSuperAdmin && branch) params.branch = branch;
    try {
      const { data: response } = await api.get("/expenses/", { params });
      setData(response);
      if (preset !== "custom" && response?.period) {
        setStart(response.period.start_date);
        setEnd(response.period.end_date);
      }
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setError(parseApiError(err, "The expense ledger could not be loaded."));
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [branch, category, end, isSuperAdmin, navigate, preset, start]);

  useEffect(() => {
    loadExpenses();
  }, [loadExpenses, reloadKey]);

  const rows = useMemo(
    () => (Array.isArray(data?.results) ? data.results : []),
    [data],
  );

  const visibleRows = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return rows;
    return rows.filter((row) =>
      [
        row.id,
        row.reference,
        row.note,
        expenseCategoryLabel(row.category),
        expensePaymentLabel(row.payment_method),
        row.recorded_by_name,
      ]
        .join(" ")
        .toLowerCase()
        .includes(query),
    );
  }, [rows, search]);

  const categoryTotals = useMemo(() => {
    const totals = new Map();
    rows.forEach((row) => {
      const key = row.category || "other";
      totals.set(
        key,
        (totals.get(key) || 0) + Number(row.amount || 0),
      );
    });
    return [...totals.entries()]
      .map(([key, amount]) => ({
        key,
        label: expenseCategoryLabel(key),
        amount,
      }))
      .sort((left, right) => right.amount - left.amount);
  }, [rows]);

  const totals = data?.totals || { count: 0, amount: "0.00" };
  const categoryTotal = categoryTotals.reduce(
    (sum, row) => sum + row.amount,
    0,
  );
  const scopeLabel = data?.scope?.branch
    ? `${data.scope.branch.code} · ${data.scope.branch.name}`
    : data?.scope?.scope === "all"
      ? "All branches"
      : user?.branch
        ? `${user.branch.code} · ${user.branch.name}`
        : "All branches";
  const customIncomplete = preset === "custom" && (!start || !end);

  function openForm() {
    setForm({
      ...EMPTY_FORM,
      branch: isSuperAdmin
        ? branch || branches[0]?.code || ""
        : user?.branch?.code || "",
      expense_date: localIsoDate(),
      payment_method: "cash_drawer",
    });
    setRetryUuid(expenseRetryUuid());
    setFormError("");
    setFormOpen(true);
  }

  function closeForm() {
    if (formSaving) return;
    setFormOpen(false);
    setFormError("");
  }

  async function submitExpense(event) {
    event.preventDefault();
    if (!form.expense_date || !form.category || Number(form.amount) <= 0) {
      setFormError("Choose a date and category, and enter an amount greater than zero.");
      return;
    }
    if (isSuperAdmin && !form.branch) {
      setFormError("Select the branch this expense belongs to.");
      return;
    }
    const payload = {
      expense_date: form.expense_date,
      category: form.category,
      amount: Number(form.amount).toFixed(2),
      payment_method: form.payment_method,
      reference: form.reference.trim(),
      note: form.note.trim(),
      retry_uuid: retryUuid,
    };
    if (isSuperAdmin) payload.branch = form.branch;
    setFormSaving(true);
    setFormError("");
    try {
      await api.post("/expenses/", payload);
      setFormOpen(false);
      setForm(EMPTY_FORM);
      setRetryUuid("");
      setReloadKey((value) => value + 1);
    } catch (err) {
      if (handleUnauthorized(err, navigate)) return;
      setFormError(parseApiError(err, "The expense could not be recorded."));
    } finally {
      setFormSaving(false);
    }
  }

  return (
    <AppShell contentClassName="app-content-expenses">
      <div className="pos-page expenses-page">
        <div className="expense-container">
          <div className="px-space-lg pt-space-lg pb-space-md flex flex-col gap-space-md relative overflow-hidden">
            <div className="absolute -top-12 -right-12 w-96 h-96 rounded-full bg-secondary-container/10 blur-3xl pointer-events-none" />
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-space-md relative z-10">
              <div className="flex flex-col gap-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant flex items-center gap-1">
                    <Icon name="admin_panel_settings" className="text-[15px] text-secondary" />
                    Operations
                  </span>
                  <span className="font-label-sm text-label-sm text-outline-variant">/</span>
                  <span className="font-label-sm text-label-sm uppercase tracking-wider text-secondary font-semibold">
                    Daily Expenses
                  </span>
                  <span className="inline-flex items-center gap-1 ml-2 px-2 py-0.5 rounded-full bg-surface-container font-label-sm text-label-sm text-on-surface">
                    <span className="w-1.5 h-1.5 rounded-full bg-tertiary-fixed-dim" />
                    {scopeLabel}
                  </span>
                </div>
                <div className="flex items-center gap-3 flex-wrap">
                  <h1 className="font-headline-lg text-headline-lg text-on-surface tracking-tight mb-0">
                    Store Expenditure Ledger
                  </h1>
                  <span className="px-2.5 py-0.5 rounded-md bg-secondary/10 text-secondary font-label-sm text-label-sm">
                    Separate from sales collections
                  </span>
                </div>
              </div>
              <div className="flex items-center flex-wrap gap-space-sm">
                {canWrite ? (
                  <button
                    type="button"
                    onClick={openForm}
                    className="h-9 px-4 rounded-lg bg-secondary hover:bg-secondary-container hover:text-on-secondary-container text-on-secondary font-label-md text-label-md flex items-center gap-2 shadow-sm transition-all duration-150"
                  >
                    <Icon name="add_circle" className="text-[18px]" />
                    <span>Record expense</span>
                  </button>
                ) : (
                  <span className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-surface-container text-on-surface-variant font-label-sm text-label-sm">
                    <Icon name="lock" className="text-[16px]" />
                    Read-only access
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => setReloadKey((value) => value + 1)}
                  disabled={loading}
                  className="h-9 px-3.5 rounded-lg bg-surface-container hover:bg-surface-container-high text-on-surface font-label-md text-label-md flex items-center gap-1.5 shadow-sm transition-all duration-150"
                >
                  <Icon name="refresh" className="text-[17px] text-on-surface-variant" />
                  Refresh
                </button>
              </div>
            </div>
          </div>

          {error && (
            <div className="mx-space-lg mb-space-md p-space-sm rounded-lg bg-error-container text-on-error-container flex items-center justify-between gap-space-sm">
              <span className="font-body-sm text-body-sm">{error}</span>
              <button
                type="button"
                onClick={() => setReloadKey((value) => value + 1)}
                className="underline font-label-sm text-label-sm font-semibold"
              >
                Retry
              </button>
            </div>
          )}

          <section
            className="px-space-lg grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-space-md"
            aria-label="Expense totals"
          >
            <StatCard
              label="Period OPEX"
              value={formatCurrency(totals.amount)}
              hint={`${totals.count} recorded voucher${totals.count === 1 ? "" : "s"}`}
              icon="account_balance_wallet"
            />
            <StatCard
              label="Vouchers in period"
              value={String(totals.count)}
              hint="Expense date, not payment date"
              icon="receipt_long"
            />
            <StatCard
              label="Branch scope"
              value={data?.scope?.branch?.code || "ALL"}
              hint={data?.scope?.branch?.name || "All visible branches"}
              icon="storefront"
            />
            <StatCard
              label="Reporting basis"
              value={totals.basis === "expense_date" ? "Expense date" : "—"}
              hint={data?.period ? `${formatExpenseDate(data.period.start_date)} – ${formatExpenseDate(data.period.end_date)}` : "Select a period"}
              icon="event_available"
            />
          </section>

          <section className="px-space-lg pt-space-md flex flex-col gap-space-sm">
            <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col gap-space-md">
              <div className="flex items-center justify-between pb-space-xs flex-wrap gap-space-sm">
                <div className="flex items-center gap-space-xs">
                  <Icon name="filter_list" className="text-[20px] text-secondary" />
                  <h2 className="font-headline-md text-headline-md text-on-surface mb-0">
                    Ledger filters
                  </h2>
                </div>
                <span className="font-label-sm text-label-sm text-on-surface-variant">
                  {loading ? "Updating…" : data?.period?.timezone || "Shop timezone"}
                </span>
              </div>
              <div className="flex items-center gap-space-xs flex-wrap">
                {[
                  ["today", "Today"],
                  ["month", "This month"],
                  ["custom", "Custom"],
                ].map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setPreset(value)}
                    aria-pressed={preset === value}
                    className={`px-3 py-1.5 rounded-lg font-label-md text-label-md whitespace-nowrap transition-colors ${
                      preset === value
                        ? "bg-secondary text-on-secondary shadow-sm"
                        : "hover:bg-surface-container text-on-surface"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {preset === "custom" && (
                <div className="flex items-center gap-space-sm flex-wrap">
                  <label className="flex items-center gap-space-xs font-label-sm text-label-sm text-on-surface-variant">
                    From
                    <input
                      type="date"
                      value={start}
                      onChange={(event) => setStart(event.target.value)}
                      className="h-9 px-space-sm rounded-lg bg-surface-container text-on-surface font-body-sm text-body-sm"
                    />
                  </label>
                  <label className="flex items-center gap-space-xs font-label-sm text-label-sm text-on-surface-variant">
                    To
                    <input
                      type="date"
                      value={end}
                      onChange={(event) => setEnd(event.target.value)}
                      className="h-9 px-space-sm rounded-lg bg-surface-container text-on-surface font-body-sm text-body-sm"
                    />
                  </label>
                </div>
              )}
              {customIncomplete && (
                <p className="font-body-sm text-body-sm text-secondary" role="status">
                  Choose both dates to load a custom range.
                </p>
              )}
              <div className="flex items-center flex-wrap gap-2">
                <select
                  aria-label="Filter by expense category"
                  value={category}
                  onChange={(event) => setCategory(event.target.value)}
                  className="h-9 pl-3 pr-8 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md cursor-pointer"
                >
                  <option value="">All categories</option>
                  {EXPENSE_CATEGORIES.map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </select>
                {isSuperAdmin && (
                  <select
                    aria-label="Filter by branch"
                    value={branch}
                    onChange={(event) => setBranch(event.target.value)}
                    className="h-9 pl-3 pr-8 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md cursor-pointer"
                  >
                    <option value="">All branches</option>
                    {branches.map((item) => (
                      <option key={item.id} value={item.code}>
                        {item.code} · {item.name}
                      </option>
                    ))}
                  </select>
                )}
                <div className="relative flex-1 sm:w-64">
                  <span className="absolute left-3 top-1/2 -translate-y-1/2 text-outline text-[16px] pointer-events-none">
                    <Icon name="search" />
                  </span>
                  <input
                    type="search"
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    placeholder="Search voucher, reference, category…"
                    aria-label="Search expense ledger"
                    className="w-full h-9 pl-8 pr-3 rounded-lg bg-surface-container text-on-surface placeholder:text-outline font-body-sm text-body-sm focus:bg-surface-container-high"
                  />
                </div>
              </div>
            </div>

            {categoryTotals.length > 0 && (
              <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col gap-space-sm">
                <div className="flex items-center justify-between gap-space-sm flex-wrap">
                  <div className="flex items-center gap-space-xs">
                    <Icon name="analytics" className="text-secondary text-[20px]" />
                    <h2 className="font-headline-md text-headline-md text-on-surface mb-0">
                      Category allocation
                    </h2>
                  </div>
                  <span className="font-label-sm text-label-sm text-on-surface-variant bg-surface-container px-2 py-0.5 rounded">
                    Displayed vouchers
                  </span>
                </div>
                <div className="w-full h-3 rounded-full overflow-hidden flex bg-surface-container" role="img" aria-label="Expense category allocation">
                  {categoryTotals.map((row) => (
                    <div
                      key={row.key}
                      className="h-full bg-secondary"
                      style={{
                        width: `${categoryTotal ? (row.amount / categoryTotal) * 100 : 0}%`,
                      }}
                      title={`${row.label}: ${formatCurrency(row.amount)}`}
                    />
                  ))}
                </div>
                <div className="flex flex-col gap-2">
                  {categoryTotals.map((row) => (
                    <div
                      key={row.key}
                      className="flex items-center justify-between p-2 rounded-lg bg-surface hover:bg-surface-container"
                    >
                      <span className="font-label-md text-label-md text-on-surface truncate">
                        {row.label}
                      </span>
                      <span className="font-label-md text-label-md font-semibold text-on-surface tabular-nums">
                        {formatCurrency(row.amount)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>

          <section className="px-space-lg pt-space-md pb-space-lg">
            <div className="bg-surface-container-lowest rounded-xl shadow-sm overflow-hidden">
              <div className="px-space-md py-3 bg-surface-container-low flex items-center justify-between gap-space-sm">
                <div className="flex items-center gap-2 flex-wrap">
                  <Icon name="receipt_long" className="text-secondary text-[18px]" />
                  <h2 className="font-label-md text-label-md text-on-surface font-semibold uppercase tracking-wider mb-0">
                    Daily expense vouchers
                  </h2>
                  <span className="px-2 py-0.5 rounded-full bg-surface-container text-on-surface-variant font-label-sm text-label-sm">
                    {visibleRows.length} shown · {totals.count} in period
                  </span>
                </div>
                <span className="font-body-sm text-body-sm text-on-surface-variant">
                  {totals.basis === "expense_date"
                    ? "Totals use expense dates only"
                    : ""}
                </span>
              </div>

              {visibleRows.length === 0 ? (
                <div className="p-space-lg flex flex-col items-center gap-1 text-center">
                  <Icon name="receipt_long" className="text-[28px] text-secondary" />
                  <strong className="font-label-md text-label-md text-on-surface">
                    {loading ? "Loading ledger…" : "No expenses in this scope"}
                  </strong>
                  <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                    {customIncomplete
                      ? "Choose both custom dates to load the ledger."
                      : "Manager-recorded operating expenses will appear here."}
                  </p>
                </div>
              ) : (
                <>
                  <div className="overflow-x-auto hidden md:block">
                    <table className="w-full text-left">
                      <thead className="bg-surface-container text-on-surface-variant font-label-sm text-label-sm uppercase tracking-wider">
                        <tr>
                          <th className="py-2.5 px-space-md" scope="col">Voucher</th>
                          <th className="py-2.5 px-space-md" scope="col">Date</th>
                          <th className="py-2.5 px-space-md" scope="col">Category</th>
                          <th className="py-2.5 px-space-md min-w-[220px]" scope="col">Reference / note</th>
                          <th className="py-2.5 px-space-md text-right" scope="col">Amount</th>
                          <th className="py-2.5 px-space-md" scope="col">Payment mode</th>
                          <th className="py-2.5 px-space-md" scope="col">Recorded by</th>
                          <th className="py-2.5 px-space-md" scope="col">Branch</th>
                        </tr>
                      </thead>
                      <tbody className="text-on-surface font-table-cell text-table-cell">
                        {visibleRows.map((row) => (
                          <tr key={row.id} className="hover:bg-surface-container-low">
                            <td className="py-3 px-space-md font-label-md text-label-md font-semibold text-secondary">
                              EXP-{String(row.id).padStart(5, "0")}
                            </td>
                            <td className="py-3 px-space-md whitespace-nowrap text-on-surface-variant">
                              {formatExpenseDate(row.expense_date)}
                            </td>
                            <td className="py-3 px-space-md">
                              <span className="inline-flex items-center px-2 py-0.5 rounded-full bg-surface-container font-label-sm text-label-sm text-on-surface">
                                {expenseCategoryLabel(row.category)}
                              </span>
                            </td>
                            <td className="py-3 px-space-md">
                              <p className="font-label-md text-label-md text-on-surface font-medium truncate max-w-xs mb-0">
                                {row.reference || "—"}
                              </p>
                              <p className="font-body-sm text-[11px] text-on-surface-variant mb-0">
                                {row.note || "No note"}
                              </p>
                            </td>
                            <td className="py-3 px-space-md text-right font-label-md text-label-md font-bold text-on-surface tabular-nums">
                              {formatCurrency(row.amount)}
                            </td>
                            <td className="py-3 px-space-md whitespace-nowrap text-on-surface-variant">
                              {expensePaymentLabel(row.payment_method)}
                            </td>
                            <td className="py-3 px-space-md whitespace-nowrap">
                              <span className="text-on-surface font-medium">
                                {row.recorded_by_name || "—"}
                              </span>
                            </td>
                            <td className="py-3 px-space-md whitespace-nowrap text-on-surface-variant">
                              {row.branch_code || "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="md:hidden flex flex-col divide-y divide-outline-variant/40">
                    {visibleRows.map((row) => (
                      <div key={row.id} className="p-space-md flex flex-col gap-space-xs">
                        <div className="flex items-start justify-between gap-space-sm">
                          <div className="flex flex-col">
                            <span className="font-label-md text-label-md font-semibold text-secondary">
                              EXP-{String(row.id).padStart(5, "0")}
                            </span>
                            <span className="font-body-sm text-body-sm text-on-surface-variant">
                              {formatExpenseDate(row.expense_date)} · {row.branch_code}
                            </span>
                          </div>
                          <span className="font-label-md text-label-md font-bold text-on-surface tabular-nums">
                            {formatCurrency(row.amount)}
                          </span>
                        </div>
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full bg-surface-container font-label-sm text-label-sm text-on-surface w-fit">
                          {expenseCategoryLabel(row.category)}
                        </span>
                        <span className="font-body-sm text-body-sm text-on-surface">
                          {row.reference || "—"}
                        </span>
                        {row.note && (
                          <span className="font-body-sm text-body-sm text-on-surface-variant">
                            {row.note}
                          </span>
                        )}
                        <span className="font-body-sm text-body-sm text-on-surface-variant">
                          {expensePaymentLabel(row.payment_method)} · {row.recorded_by_name || "—"}
                        </span>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          </section>
        </div>

        {formOpen && (
          <div className="fixed inset-0 z-50 bg-primary-container/60 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4">
            <div className="bg-surface-container-lowest rounded-t-xl sm:rounded-xl max-w-lg w-full max-h-[92vh] p-space-lg shadow-xl overflow-y-auto relative">
              <div className="flex items-center justify-between pb-3">
                <div className="flex items-center gap-2">
                  <div className="w-8 h-8 rounded-lg bg-secondary flex items-center justify-center text-on-secondary">
                    <Icon name="add_task" className="text-[18px]" />
                  </div>
                  <div>
                    <h2 className="font-headline-md text-headline-md text-on-surface mb-0">
                      Record store expense
                    </h2>
                    <p className="font-body-sm text-[11px] text-on-surface-variant mb-0">
                      {isSuperAdmin ? "Head-office entry requires an explicit branch" : user?.branch?.code || "Assigned branch"}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={closeForm}
                  aria-label="Close expense form"
                  className="w-8 h-8 rounded-lg hover:bg-surface-container flex items-center justify-center text-on-surface-variant"
                >
                  <Icon name="close" className="text-[20px]" />
                </button>
              </div>

              {formError && (
                <div className="mb-3 p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm" role="alert">
                  {formError}
                </div>
              )}

              <form className="flex flex-col gap-3 mt-2" onSubmit={submitExpense}>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Field label="Expense date" required>
                    <input
                      type="date"
                      required
                      value={form.expense_date}
                      onChange={(event) =>
                        setForm((current) => ({ ...current, expense_date: event.target.value }))
                      }
                      className="h-9 px-2.5 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md focus:bg-surface-container-high"
                    />
                  </Field>
                  <Field label="Amount (₹)" required>
                    <input
                      type="number"
                      min="0.01"
                      step="0.01"
                      required
                      value={form.amount}
                      onChange={(event) =>
                        setForm((current) => ({ ...current, amount: event.target.value }))
                      }
                      placeholder="e.g. 4500"
                      className="h-9 px-2.5 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md focus:bg-surface-container-high"
                    />
                  </Field>
                </div>
                <Field label="Expense category" required>
                  <select
                    required
                    value={form.category}
                    onChange={(event) =>
                      setForm((current) => ({ ...current, category: event.target.value }))
                    }
                    className="w-full h-9 px-2.5 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md focus:bg-surface-container-high"
                  >
                    <option value="">Select a category…</option>
                    {EXPENSE_CATEGORIES.map(([code, label]) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                  </select>
                </Field>
                {isSuperAdmin && (
                  <Field label="Branch" required>
                    <select
                      required
                      value={form.branch}
                      onChange={(event) =>
                        setForm((current) => ({ ...current, branch: event.target.value }))
                      }
                      className="w-full h-9 px-2.5 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md focus:bg-surface-container-high"
                    >
                      <option value="">Select branch…</option>
                      {branches.map((item) => (
                        <option key={item.id} value={item.code}>
                          {item.code} · {item.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
                <Field label="Reference / vendor" required>
                  <input
                    required
                    value={form.reference}
                    onChange={(event) =>
                      setForm((current) => ({ ...current, reference: event.target.value }))
                    }
                    maxLength={120}
                    placeholder="e.g. BESCOM invoice / local vendor"
                    className="w-full h-9 px-2.5 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md focus:bg-surface-container-high"
                  />
                </Field>
                <Field label="Payment mode">
                  <select
                    value={form.payment_method}
                    onChange={(event) =>
                      setForm((current) => ({ ...current, payment_method: event.target.value }))
                    }
                    className="w-full h-9 px-2.5 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md focus:bg-surface-container-high"
                  >
                    {EXPENSE_PAYMENT_METHODS.map(([code, label]) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Note">
                  <textarea
                    rows="2"
                    value={form.note}
                    onChange={(event) =>
                      setForm((current) => ({ ...current, note: event.target.value }))
                    }
                    placeholder="Optional description or bill reference"
                    className="w-full p-2 rounded-lg bg-surface-container text-on-surface font-body-sm text-body-sm focus:bg-surface-container-high"
                  />
                </Field>
                <div className="p-2.5 rounded-lg bg-surface-container-high/60 flex items-center gap-2 mt-1">
                  <Icon name="verified" className="text-secondary text-[18px]" />
                  <span className="font-label-sm text-[11px] text-on-surface">
                    Recorded against your signed-in branch and retained as an operating expense.
                  </span>
                </div>
                <div className="flex items-center justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={closeForm}
                    disabled={formSaving}
                    className="px-3.5 py-1.5 rounded-lg bg-surface-container hover:bg-surface-container-high text-on-surface font-label-md text-label-md"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={formSaving}
                    className="px-4 py-1.5 rounded-lg bg-secondary hover:bg-secondary-container hover:text-on-secondary-container text-on-secondary font-label-md text-label-md shadow-sm"
                  >
                    {formSaving ? "Saving…" : "Submit expense"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}
