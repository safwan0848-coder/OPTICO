# Reports & Dashboard v1

The dashboard is a read-only view of the current branch scope. It answers four
questions without changing any records: what was gross billed and what remained
net billed in the selected period, what cash was collected in that period, what
is still owed right now, and how much money on cancelled invoices is awaiting a
separately authorized refund.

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
    "gross_billed_amount": "5000.00",
    "cancellation_reversal_amount": "0.00",
    "net_billed_amount": "5000.00",
    "collection_count": 3,
    "gross_collected_amount": "5000.00",
    "refunded_amount": "500.00",
    "net_collected_amount": "4500.00",
    "by_method": [{ "method": "cash", "label": "Cash", "amount": "3000.00" }],
    "labels": {
      "gross_billed_amount": "Gross billed (invoice date)",
      "cancellation_reversal_amount": "Cancellation reversals (cancellation date)",
      "net_billed_amount": "Net billed",
      "gross_collected_amount": "Gross collected (payment date)",
      "refunded_amount": "Recorded refunds (refund date)",
      "net_collected_amount": "Net collected"
    },
    "reversals": {
      "refund_count": 1,
      "cancellation_count": 0,
      "cancellation_reversal_amount": "0.00",
      "cancelled_billed_amount": "0.00",
      "refunds_by_method": [{ "method": "cash", "label": "Cash", "amount": "500.00" }],
      "date_basis": {
        "gross_billed": "PosInvoice.created_at",
        "cancellation_reversal": "InvoiceCancellation.cancelled_at",
        "refunds": "PosRefund.refunded_at",
        "collections": "PosPayment.collected_at"
      }
    },
    "outstanding_snapshot": {
      "billed_amount": "5000.00",
      "settled_amount": "5000.00",
      "refunded_amount": "500.00",
      "net_settled_amount": "4500.00",
      "outstanding_amount": "500.00",
      "invoice_count": 1,
      "outstanding_invoice_count": 1,
      "cancelled_invoice_count": 0,
      "cancelled_billed_amount": "0.00",
      "cancelled_outstanding_at_reversal": "0.00",
      "refund_pending_amount": "0.00",
      "as_of": "2026-11-29T10:42:00+05:30",
      "note": "Current balance across all dates after posted refunds; it is a live snapshot and does not change with the date filter. Cancelled invoices are reported as reversals and excluded from active billed and outstanding totals. Refund pending on cancelled invoices is shown separately and is not a customer receivable."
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
- **Gross billed** uses `PosInvoice.created_at` and includes every finalized
  invoice, including later-cancelled invoices. `billed_amount` is retained as a
  compatibility alias for `gross_billed_amount`.
- **Cancellation reversals** use `InvoiceCancellation.cancelled_at`, so an
  invoice finalized in one period and cancelled in another is gross billed in
  the first period and reversed in the second.
- **Net billed** is `gross_billed_amount - cancellation_reversal_amount`.
- **Collections** use `PosPayment.collected_at`, including every tender row in
  split-payment batches. The UI labels this as payment date.
- **Refunds** use `PosRefund.refunded_at`, so a refund posted on a later date is
  netted against that later collection period, not the original payment date.
- **Outstanding** is deliberately a current snapshot across all dates: active
  invoice totals minus active payments minus posted refunds. It does not change
  when the date filter changes and is labelled as a live, all-dates snapshot.
- `net_collected_amount = gross_collected_amount - refunded_amount`.
- Cancelled invoices are excluded from active billed/outstanding totals and are
  reported separately under `totals.reversals` and the cancelled fields of the
  outstanding snapshot. Original payment rows and the payment snapshot stored on
  the cancellation remain available for audit.

`totals.labels` supplies the user-facing wording for the billing and collection
fields. `totals.reversals.date_basis` records the exact source field for each
figure:

| Figure | Date source |
| --- | --- |
| Gross billed | `PosInvoice.created_at` |
| Cancellation reversal | `InvoiceCancellation.cancelled_at` |
| Recorded refunds | `PosRefund.refunded_at` |
| Collections | `PosPayment.collected_at` |

### Refunds and reversals

`refunded_amount` comes from posted `PosRefund` rows. Cancellation never posts
money: it marks the invoice cancelled, reverses eligible stock through the
existing customer-return ledger, and records the outstanding balance at
cancellation. Authorized staff post refunds separately; for a cancelled invoice,
later refund batches link back to the `InvoiceCancellation` entry.

A `CustomerReturn` is stock-only and never changes financial totals;
cancellation-generated returns carry a `cancellation` foreign key for audit.
The split-tender policy is resolved: refunds must use the invoice's original
tender modes, each mode is capped by its remaining original amount, and no
allocation is inferred. See `docs/refunds-cancellations.md` for endpoint and
business-rule detail.

### Refund pending

`outstanding_snapshot.refund_pending_amount` is the sum of
`invoice.paid - posted refunds` over cancelled invoices in the current branch
scope. It is a live, all-dates snapshot and is not a customer receivable because
a cancelled invoice's `balance` is always `0.00`. Per-invoice pending amounts,
by original method, are exposed by the POS invoice detail and refund endpoints
as `refund_pending_amount`, `refund_pending_by_method`, `refund_pending_status`
and `refund_pending_label`. The same fields appear in
`cancellation_record.refund_pending`.

### Verification

Isolated PostgreSQL QA on `optico_qa_concurrency` schema
`refunds_cancellations_qa_20261129_05` confirmed the money semantics above;
`qa_results_20261129_05.log` printed `"overall": "PASS"`:

- A refund posted today changed billed/gross/refunded/net/outstanding by
  `1000.00/1000.00/400.00/600.00/400.00`.
- A refund dated `2026-11-28` changed that date's
  billed/gross/refunded/net by `700.00/700.00/300.00/400.00`, confirming that
  refunds are attributed to `PosRefund.refunded_at`.
- A cancellation changed reversal/net-billed/refunded/net-collected by
  `2000.00/-2000.00/0.00/0.00`, changed the snapshot billed/outstanding by
  `-2000.00/-1500.00`, added `500.00` refund pending, and incremented the
  cancelled-invoice count by `1`. No refund was posted by the cancellation.
- A separate invoice proved three distinct dates: billing `2026-11-28`,
  cancellation `2026-11-29` and refund `2026-09-30`.

Desktop and 390px browser QA against the same schema showed the updated
live-snapshot note, expected controls, `200` QA API responses, no console errors
and no horizontal overflow. The collections footer was subsequently updated to
state that net collections deduct recorded refunds on the refund date, not the
original payment date.

Fresh desktop and 390px UI QA on isolated schema
`refunds_cancellations_qa_20261129_06` exercised the full cancellation/refund
flow and confirmed the dashboard totals:

- Before either refund, the `Today` dashboard showed `2` finalized invoices,
  billed `₹1,800.00`, net collected `₹1,800.00`, refunds `₹0.00` and outstanding
  `₹0.00`.
- After the desktop split refund of `₹400.00`, net collected fell to
  `₹1,400.00` and refunds rose to `₹400.00`; after the 390px split refund of
  `₹300.00`, net collected was `₹1,100.00` and refunds were `₹700.00`.
- Billing stayed `₹1,800.00`, collections remained `4 tenders`, and outstanding
  stayed `₹0.00` throughout. The exact footer copy was
  `Net collections deduct recorded refunds on the refund date, not the original payment date.`,
  and the cancelled-invoice/refund-pending note was present at both widths.
- The 390px dashboard reported document `clientWidth` and `scrollWidth` of
  `375`; no application console errors appeared.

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
