# Customer Refunds and Invoice Cancellation

This slice adds auditable money refunds and invoice cancellation/reversal without
rewriting or deleting the original finalized invoice or its `PosPayment` rows.
It follows the MVP v4 requirement that cancellations, refunds and stock
corrections are authorized reversals.

## Resolved policy

1. **Cancellation does not refund money.** It marks the invoice `cancelled`,
   captures the payment and outstanding snapshots, and reverses eligible stock
   through the existing customer-return ledger.
2. **Money is returned separately.** Authorized staff post one or more refund
   batches after cancellation (or for a live paid invoice). Each batch records
   the money actually returned, the actor, branch, refund date and references.
3. **Refunds use the original tender modes.** A tender mode absent from the
   original payments is rejected; each mode is capped by the remaining original
   amount for that mode, and an explicitly selected original payment is capped
   by its own remaining amount.
4. **Cancelled invoices stay in gross billing.** Period reporting shows gross
   billed, a separate cancellation reversal on the cancellation date, and net
   billed. Refund pending on a cancelled invoice is not a customer receivable.
5. **Dates have distinct meanings:** invoice date for gross billed, cancellation
   date for reversals, and recorded refund date for refunds/collections.

## Ledger entries

- `PosRefundBatch` is the retry boundary for one refund request. It stores the
  original payment breakdown, method/amount, reason, actor, branch, refund date,
  optional `cancellation` link and the `original_modes` policy marker.
- `PosRefund` is one explicit refund tender. It can optionally point at the
  original `PosPayment` when the caller supplies it; no allocation is inferred.
- `InvoiceCancellation` is a one-to-one audit entry on the invoice. It stores the
  payment snapshot, outstanding balance at cancellation, actor, reason and a
  per-line stock reversal summary. Its legacy `refund_batch` link stays `null`
  for new cancellations; later refunds are exposed through `refund_batches`.
- `CustomerReturn` remains the stock-only ledger. Cancellation-generated return
  rows carry a `cancellation` foreign key so restock is auditable and cannot be
  repeated.
- `SPLIT_TENDER_POLICY_ORIGINAL_MODES` is the policy on new batches. The older
  `unresolved` marker is retained only for audit rows created before the policy
  was fixed.

Every reversal response exposes:

```json
"split_tender_refund_policy": {
  "status": "original_modes",
  "detail": "Refunds use the original tender modes and are capped by the remaining amount for each mode. Each batch records the money actually returned by staff; cancellation does not post a refund."
}
```

## Refund-pending payload

Cancelled invoices expose this block in `GET /api/pos/invoices/{id}/`, the refund
list/detail endpoints and `cancellation_record.refund_pending`:

```json
{
  "refund_pending_amount": "600.00",
  "refund_pending_by_method": [
    { "method": "cash", "label": "Cash", "amount": "250.00" },
    { "method": "gpay", "label": "GPay", "amount": "350.00" }
  ],
  "refund_pending_status": "refund_pending",
  "refund_pending_label": "Refund pending"
}
```

`refund_pending_status` is `refund_pending`, `refund_complete`, `no_refund_due`
or `not_applicable`. On a cancelled invoice, `balance` is always `"0.00"`;
`remaining_refundable_amount` mirrors `refund_pending_amount` for compatibility.
The dashboard's all-dates `outstanding_snapshot` also carries
`refund_pending_amount` and states that it is not a customer receivable.

## Endpoints

### List or post a refund

`GET|POST /api/pos/invoices/{invoice_id}/refunds/`

```json
{
  "tenders": [
    { "method": "cash", "amount": "150.00" },
    {
      "method": "gpay",
      "amount": "250.00",
      "reference": "REF-GPAY-01",
      "payment": 17
    }
  ],
  "reason": "invoice_cancellation",
  "reference": "REF-1001",
  "note": "Money returned to customer after cancellation",
  "retry_uuid": "8f14e45f-ea0a-4c9f-9c7a-1f2c3d4e5f60"
}
```

- Methods are `cash`, `card`, `upi` or `gpay`. Non-cash tenders require a
  reference. Multiple tenders are recorded as one batch with method `split`.
- Each method must appear in the invoice's original payments. A refund by that
  method cannot exceed its remaining original amount. A selected payment must
  belong to the invoice and match the tender method; its own remaining amount is
  also enforced.
- The overall refund cannot exceed `invoice.paid - sum(existing refunds)`.
  Over-refunds return `400`; the original `paid` value is never changed.
- For a cancelled invoice, `reason` defaults to `invoice_cancellation` when
  omitted, and the batch links back to the cancellation audit row.
- `201` is returned for a new refund, `200` with `replayed: true` for the same
  retry UUID and payload, and `409` when that UUID was used with different
  details. Replay compares the stored payload rather than re-spending the cap.
- Responses include `refunded_amount`, `remaining_refundable_amount`, the
  refund-pending block and serialized batches with `actor`, `tenders`,
  `original_payment_snapshot` and `split_tender_policy`.
- Writes require Shop Manager or Super Admin and always use the invoice's
  original selling branch.

### Inspect or post a cancellation

`GET|POST /api/pos/invoices/{invoice_id}/cancel/`

```json
{
  "reason": "customer_request",
  "reference": "CAN-1001",
  "note": "Data entry error confirmed with customer",
  "retry_uuid": "6d0f8e2a-1b4c-4f8e-9a11-2c3d4e5f6071"
}
```

- No refund is posted, whether the invoice is unpaid, partially paid or fully
  paid. The response's `refund` is `null` and `refund_pending` reports any
  returned-but-not-yet-refunded money.
- The original invoice status becomes `cancelled`; totals, lines and payment
  rows remain intact. The invoice `balance` becomes `0.00` and the pending money
  is reported separately. A second cancellation with a different UUID returns
  `409`.
- Cancelled invoices reject further balance collection, refunds posted without
  the cancellation context, and ordinary customer returns. Later refunds are
  accepted with reason `invoice_cancellation` and are linked to the cancellation.
- Restock reuses `create_customer_return` for each line's still-unreturnable
  quantity. Already-returned units are not credited again; external lines that
  are not delivered/posted are recorded as skipped in the reversal summary.
- `cancellation_record` includes `stock_reversal_summary`, `refund_pending`,
  the legacy `refund` field (`null`) and every linked `refund_batches` entry.

## Authorization and locking

Both write endpoints pair `CanManageInvoiceReversals` with
`resolve_invoice_branch_for_write`. Branch users can only act on invoices at
their assigned branch. Super Admin may act across branches, and a submitted
branch must match the original selling branch. Refund and cancellation services
lock the invoice row before checking remaining refundable money or posting
entries, so concurrent requests cannot pass the same cap or restock twice.

## Dashboard

Period totals expose `gross_billed_amount`, `cancellation_reversal_amount`,
`net_billed_amount`, `gross_collected_amount`, `refunded_amount` and
`net_collected_amount`. `totals.labels` supplies the user-facing wording and
`totals.reversals.date_basis` records the exact fields used:

| Figure | Date source |
| --- | --- |
| Gross billed | `PosInvoice.created_at` |
| Cancellation reversal | `InvoiceCancellation.cancelled_at` |
| Recorded refunds | `PosRefund.refunded_at` |
| Collections | `PosPayment.collected_at` |

`net_billed_amount = gross_billed_amount - cancellation_reversal_amount`.
`net_collected_amount = gross_collected_amount - refunded_amount`. The
all-dates outstanding snapshot excludes cancelled invoices from active
billed/outstanding totals and reports refund pending separately. See
`docs/reports-dashboard.md` for the complete response shape.

## Verification

Backend checks were run on `feature/refunds-cancellations`:

- `$env:DB_ENGINE='sqlite'; python backend\manage.py check` → no issues.
- `$env:DB_ENGINE='sqlite'; python backend\manage.py makemigrations core --check --dry-run` → no changes detected.
- Focused reversal/dashboard tests (27 tests) → `OK`.
- `$env:DB_ENGINE='sqlite'; python backend\manage.py test core -v 1` → 173 tests, `OK`.
- `cd frontend; npm run build` → build succeeded; only the existing bundle-size advisory.

The JWT tests emit a non-blocking `InsecureKeyLengthWarning` for the local
29-byte HMAC key.

Isolated PostgreSQL QA used database `optico_qa_concurrency`, schema
`refunds_cancellations_qa_20261129_05`, and the retained log
`qa_results_20261129_05.log` in the local temp QA workspace. The script printed
`"overall": "PASS"`; the shell wrapper reported exit code `1` only because the
same JWT warning was emitted on stderr. Observed results:

- Refunds: `500.00 + 900.00 = 1400.00` partial/full sequence; over-refund
  `1000.01` returned `400` with zero posted rows; retry returned `201/200/409`
  with one batch; split tender returned two original modes, two snapshots and
  policy `original_modes`; a `cash` request of `400.01` against a `400.00`
  original cash tender returned `400` with zero rows; authorization matrix
  returned `403/403/400/201/403` for other-branch manager, staff, admin with
  wrong branch, admin with original branch and another-branch list.
- Cancellations: paid states `0.00/250.00/500.00` produced no refund batches,
  refund-pending amounts `0.00/250.00/500.00`, outstanding-at-cancellation
  `500.00/250.00/0.00` and stock `6`; post-cancel payment returned `400`. A
  later split refund after cancellation posted `400.00` in `cash`/`gpay`,
  left `600.00` pending, replayed `201/200`, rejected `350.01` gpay with `400`,
  linked the batch to the cancellation and did not restock again.
- Reversal guards: cancellation replay returned `201/200/409` with one
  cancellation, zero refund batches and no extra restock; an ordinary return
  before cancellation moved stock `4 → 5` without double crediting; an external
  line was skipped; an ordinary return after cancellation returned `400`.
- Dashboard: refund posted today changed billed/gross/refunded/net/outstanding
  by `1000.00/1000.00/400.00/600.00/400.00`; a refund dated `2026-11-28`
  changed that date's figures by `700.00/700.00/300.00/400.00`; a cancellation
  changed reversal/net-billed/refunded/net-collected by
  `2000.00/-2000.00/0.00/0.00`, snapshot billed/outstanding by
  `-2000.00/-1500.00`, refund pending by `500.00` and cancelled count by `+1`.
  A separate invoice proved three distinct dates: billing `2026-11-28`,
  cancellation `2026-11-29` and refund `2026-09-30`.
- PostgreSQL concurrency: simultaneous refunds returned `201/400` with one
  batch and refunded total `600.00`; simultaneous cancellations returned
  `201/409` with one cancellation, zero refund batches and stock `6`.

Browser QA used the authenticated QA manager for branch `QARCA` against the same
schema. Desktop (`912px` wide) and a 390px iframe (`390 × 844`) rendered the
dashboard, POS checkout, customer-return form and return-details pages. The
updated snapshot note was present, all observed QA API requests were `200`, no
application console errors appeared, and no horizontal overflow was found
(`scrollWidth` `912` on the dashboard and `897` on the other desktop pages;
`375` in the 390px frame). The stale collections footer copy shown in that run
has since been replaced with the refund-date explanation described in
`docs/reports-dashboard.md`.

Fresh browser QA used a new isolated PostgreSQL schema,
`refunds_cancellations_qa_20261129_06`, with two active split-tender invoices:

- Desktop manager QA on invoice `1` / `QARA-2026-000006` submitted the Cancel
  Invoice dialog (`POST .../cancel/` → `201`, reference
  `QA-CANCEL-DESKTOP-20261129-06`). The refreshed UI showed
  `CANCELLED · STOCK REVERSED`, `REFUND PENDING · ₹1,000.00`, an empty refund
  history, a closed balance-collection notice and disabled return/cancel
  actions. Stock for `QA-UI-20261129-06` moved `5 → 6`.
- The desktop Issue Refund dialog rejected `₹450.00` against the original card
  payment's remaining `₹400.00` cap with
  `Refund tender 1 exceeds its remaining ₹400.00 cap.` and disabled submit. A
  direct over-refund `POST .../refunds/` returned `400` with
  `Refund cannot exceed the remaining refundable amount of 1000.00.` and
  created no refund.
- A valid desktop split refund (`POST .../refunds/` → `201`) returned `₹150.00`
  to card (reference `QA-REFUND-CARD-20261129-06`) and `₹250.00` to cash in one
  batch (`QA-REFUND-DESKTOP-20261129-06`). After a refresh the UI showed
  `₹400.00` refunded, `₹600.00` pending (`Card 250.00`, `Cash 350.00`), one
  batch with two tenders, and unchanged stock of `6`.
- The 390px iframe manager QA on invoice `2` / `QARA-2026-000007` submitted the
  Cancel Invoice dialog (`POST .../cancel/` → `201`, reference
  `QA-CANCEL-MOBILE-20261129-06`). The UI showed
  `CANCELLED · STOCK REVERSED` and `REFUND PENDING · ₹800.00`; stock for
  `QA-UI-MOBILE-20261129-06` moved `7 → 8`.
- The mobile split refund (`POST .../refunds/` → `201`) returned `₹200.00`
  cash and `₹100.00` GPay (reference `QA-REFUND-GPAY-20261129-06`) in one batch
  (`QA-REFUND-MOBILE-20261129-06`). After a refresh the UI showed `₹300.00`
  refunded, `₹500.00` pending (`Cash 300.00`, `GPay 200.00`) and one batch with
  two tenders. The iframe reported `innerWidth 390` with document `clientWidth`
  and `scrollWidth` both `375`, so there was no horizontal overflow.
- Staff QA on `qa.refund.staff.a@optico.local` showed Cancel Invoice, Issue
  Refund and Record Return disabled with the manager-only/read-only message.
  Direct cancel/refund `POST`s both returned `403` with
  `Only Shop Managers and Super Admin accounts can reverse an invoice.`; the
  invoice remained unchanged.
- No application console errors appeared in the desktop or 390px UI runs; the
  only backend warning was the expected non-blocking `InsecureKeyLengthWarning`
  for the 29-byte local HMAC key.

## UI status

Figma MCP `create_session` succeeded for the project link, but the subsequent
`get_metadata` and `get_screenshot` calls failed with the Starter-plan tool call
limit. No Figma page, frame or node ID was recorded. The user then explicitly
approved a Stitch-only adaptation, so no Figma-backed UI edit was made.

The approved source is Stitch project `10511269504022087720`, screen
`c5a2fea6ed6440e19c3a60c7b15c997b` (“OptiSys - Tax Invoice Details & Settlement
Record”). Its exported HTML/CSS and screenshot were used as the styling source.
The POS invoice detail now adapts that screen's `bg-surface-container-lowest`
dialogs, `bg-surface-container-low` audit cards, `bg-error-container` notices,
`font-label-*`/`text-*` typography, material-symbol icons and
`h-9`/`h-10` action buttons. Where a Stitch utility was unavailable in the
React build, the exact token value already present in
`frontend/tailwind.config.js` was used; no new design token was introduced.

`frontend/src/pages/PosCheckout.jsx` now provides:

- **Cancel Invoice**: reason/reference/note, manager-or-super-admin gating,
  retry UUID, conflict handling and a confirmation header that states stock is
  reversed but money is not returned.
- **Issue Refund**: one row per original tender mode, explicit original-payment
  selection, per-mode and per-payment remaining caps, required non-cash
  references, partial/full amounts, reason/reference/note, retry UUID and
  conflict handling.
- **Cancelled state**: a `Refund pending` pill and by-method breakdown, refund
  history batches/tenders, a closed balance-collection notice, and disabled
  return/cancel actions where the backend would reject them.

`frontend/src/pages/Dashboard.jsx` now states that net collections deduct
recorded refunds on the refund date, not the original payment date.
