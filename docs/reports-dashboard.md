# Reports & Dashboard v1

The dashboard is a read-only view of the current branch scope. It answers three
questions without changing any records: what was billed in the selected period,
what cash was collected in that period, and what is still owed right now.

## API

`GET /api/dashboard/`

| Parameter | Values | Notes |
| --- | --- | --- |
| `preset` | `today` (default), `month`, `custom` | `month` is calendar month-to-date. |
| `start`, `end` | `YYYY-MM-DD` | Required together for `preset=custom`; inclusive range. |
| `branch` | branch code, branch ID, or `all` | Staff/managers are always scoped to their assignment and any override returns `403`. Head office may select one branch or `all`. |

Example:

```text
GET /api/dashboard/?preset=custom&start=2026-11-28&end=2026-11-29&branch=A
```

### Response shape

```json
{
  "period": {
    "preset": "custom",
    "start_date": "2026-11-28",
    "end_date": "2026-11-29",
    "timezone": "Asia/Kolkata"
  },
  "scope": { "scope": "single", "branch": { "id": 1, "code": "A", "name": "Branch A" } },
  "totals": {
    "invoice_count": 1,
    "billed_amount": "5000.00",
    "collection_count": 3,
    "gross_collected_amount": "5000.00",
    "refunded_amount": "0.00",
    "net_collected_amount": "5000.00",
    "by_method": [{ "method": "cash", "label": "Cash", "amount": "3000.00" }],
    "outstanding_snapshot": {
      "billed_amount": "5000.00",
      "settled_amount": "5000.00",
      "outstanding_amount": "0.00",
      "invoice_count": 1,
      "outstanding_invoice_count": 0,
      "as_of": "2026-11-29T10:42:00+05:30",
      "note": "Current balance across all dates; it is a live snapshot and does not change with the date filter."
    }
  },
  "low_stock": { "count": 1, "items": [] },
  "pending_orders": { "count": 1, "items": [] },
  "capabilities": { "can_select_branch": true }
}
```

## Date and money semantics

- The shop timezone is `settings.TIME_ZONE` (`Asia/Kolkata`). Every period
  starts at local midnight and ends just before local midnight on the day after
  `end_date`, so database timezone storage does not shift a local calendar day.
- **Billing** uses `PosInvoice.created_at` and only finalized invoices.
- **Collections** use `PosPayment.collected_at`, including every tender row in
  split-payment batches. The UI labels this as payment date.
- **Outstanding** is deliberately a current snapshot across all dates: all
  invoice totals minus all recorded payments. It does not change when the date
  filter changes and is labelled as a live, all-dates snapshot in the UI.
- `net_collected_amount = gross_collected_amount - refunded_amount`.

### Refund limitation

The current POS ledger has no financial refund, credit-note or settlement
reversal model. `CustomerReturn` is stock-only and explicitly does not refund or
mutate an invoice or its payments (see `docs/customer-returns.md`). Therefore
`refunded_amount` is always `"0.00"` and `net_collected_amount` currently equals
gross collections. The dashboard footer states this limitation; returns must be
verified as not changing financial totals.

## Operational cards

- **Low stock**: an active branch stock row with `reorder_level > 0` and
  `quantity_on_hand <= reorder_level + quantity_reserved`. The displayed
  quantity is available stock after reservations
  (`max(0, quantity_on_hand - quantity_reserved)`).
- **Pending deliveries**: orders whose status is not `delivered`, ordered by
  expected date, then request time.

## Authorization

`CanViewFinancialReports` permits authenticated, actively assigned
`staff`/`manager` accounts and accounts with the existing
`can_view_all_branches` capability. Branch data is resolved through
`resolve_branch_filter`, the same server-side helper used by the other branch
scopes: a branch user cannot override the branch, while head office can select
or consolidate branches. All dashboard queries are read-only.

## UI source and adaptation

The project Figma link was opened through Figma MCP and a session was created,
but `get_metadata` returned the Starter-plan MCP call limit. No Figma page,
frame or node ID could be recorded, so no Figma edit was made. Per project
instructions, the approved Stitch exports in project
`10511269504022087720` were used as the styling source:

| Reference | Screen ID | Used for |
| --- | --- | --- |
| OptiSys Optical Retail OS - Store Dashboard | `b8bc3425ec6a409cab2d681b60036934` | Header, period toggle, KPI cards, low-stock and pending-order panels |
| Inventory Dashboard | `e18498e7c55942fa8f42e296700a3ac7` | Low-stock warning treatment and available/reserved quantities |
| Payment Collection & Outstanding Report | `09cfe2166dcb4cf3bfcc985965583b9d` | Billed vs collected labelling, tender methods, outstanding emphasis |

HTML and screenshots were downloaded with the authenticated `stitch download`
CLI into the local temp workspace. Direct artifact URLs returned `401`.

### Utility-to-scoped-CSS mapping

The Stitch exports use Tailwind CDN utility classes. The React app has no
Tailwind runtime, so exact token values were translated into scoped CSS
variables in `frontend/src/reportsDashboard.css`:

| Stitch token / utility | Value | Scoped CSS |
| --- | --- | --- |
| `background`, `surface` | `#f8f9ff` | `--dash-background`, page background |
| `surface-container-lowest` | `#ffffff` | `--dash-surface-lowest` |
| `surface-container-low` | `#eff4ff` | `--dash-surface-low` |
| `surface-container` | `#e5eeff` | `--dash-surface-container` |
| `surface-container-high` | `#dce9ff` | `--dash-surface-high` |
| `on-surface` / `on-surface-variant` | `#0b1c30` / `#45464d` | text colors |
| `secondary` / `on-secondary-fixed` | `#006398` / `#001d31` | accents and pills |
| `secondary-fixed` | `#cce5ff` | active branch chip and warning-free pills |
| `error` / `error-container` | `#ba1a1a` / `#ffdad6` | outstanding card and low-stock pill |
| `tertiary-fixed` / `on-tertiary-fixed` | `#6ffbbe` / `#002113` | collection accent and empty-state marks |
| `outline-variant` | `#c6c6cd` | borders and inputs |
| `space-xs/sm/md/lg/xl` | `.25/.5/.75/1.25/1.75rem` | spacing variables |
| `rounded-lg/xl/full` | `.5rem/.75rem/9999px` | radius variables |
| `text-headline-lg/md`, `font-numeric-stat`, `label-sm`, `body-sm/md` | Inter 22/18/26px, 11px, 12/13px with the export's line heights, tracking and weights | scoped typography rules |

Intentional adaptations:

- Stitch's “Yesterday” and “Last 7 Days” buttons are omitted because this v1 API
  supports only today, month-to-date and custom ranges.
- Stitch's “Day End Report” and “New Customer Sale” buttons are omitted to keep
  the screen read-only; a read-only `Refresh` control is provided instead.
- Material Symbols are represented by small inline glyphs because the app does
  not load that icon font.
- The three Stitch references are combined into one responsive dashboard: four
  KPI cards, a tender breakdown, low stock and pending deliveries.
