# Customer Returns

This slice records one customer return against one exact line of a finalized
POS invoice. It does **not** issue refunds, exchanges, or credit notes. The
original invoice totals and payment records are never changed. Invoice
cancellation never auto-refunds money: it reuses this stock-return ledger for
restock and links the generated return rows to the cancellation entry. Money is
returned later through a separately authorized refund batch (see
`docs/refunds-cancellations.md`).

## Endpoints

### Create a return

`POST /api/pos/invoices/{invoice_id}/returns/`

```json
{
  "line": 42,
  "quantity": 1,
  "reason": "changed_mind",
  "condition": "resellable",
  "reference": "RET-1001",
  "note": "Customer changed mind",
  "retry_uuid": "8f14e45f-ea0a-4c9f-9c7a-1f2c3d4e5f60"
}
```

- `line` must belong to the invoice in the URL. Lines from other invoices are
  rejected with `400`.
- `quantity` is a positive whole number and is checked against the units still
  eligible to return on that line.
- `reason` is one of `changed_mind`, `defective`, `wrong_item`, `other`.
- `condition` is one of `resellable` or `non_resellable`.
- `reference` and `note` are optional.
- `retry_uuid` is required and must be a UUID.
- `branch` is optional and write-only. It is only an explicit confirmation of
  the invoice's original selling branch; it can never move the return to a
  different branch.

A new return responds with `201`. An identical retry responds with `200` and
`replayed: true`. Reusing `retry_uuid` with different details responds with
`409`.

### Read returns

- `GET /api/customer-returns/` — branch-scoped list. Optional filters:
  `branch`, `invoice`, `line`.
- `GET /api/customer-returns/{id}/` — branch-scoped detail.

`POST /api/customer-returns/` is not supported; creates must use the
invoice-linked URL above.

### Invoice detail fields

`GET /api/pos/invoices/{id}/` lines now include:

- `return_eligible`
- `returned_quantity`
- `returnable_quantity`
- `return_eligibility_reason`

`returnable_quantity` is `sold quantity - all previously recorded returns`,
clamped at zero. It is the number of units still available for return at read
time; writes recheck this under a database lock.

## Permissions and branch rules

Writes reuse the existing `CanPostStockEntry` policy:

- Shop Managers may post returns only at their assigned, active branch.
- Super Admin may post at any invoice branch but cannot redirect a return to a
  branch other than the invoice's original selling branch.
- Billing Staff and other roles receive `403`.

`resolve_invoice_branch_for_write()` derives the branch from the invoice. A
manager acting on another branch's invoice is denied with `403`. A Super Admin
who submits a conflicting branch gets `400`. Reads use the standard
branch-scoped `resolve_branch_filter()` helper; another branch's return detail
is `404`.

## Eligibility rules

- In-stock invoice lines become eligible once the invoice is finalized.
- Externally sourced lines require the fulfillment `Order` to have status
  `delivered`, a non-null `delivered_at`, and `OrderLine.sourced_stock_posted`
  to be true. Before that they are rejected with
  `Externally sourced lines are not eligible until delivered.`
- A line with no remaining units is rejected with the remaining quantity in the
  `quantity` field error.
- Returns are recorded by the exact product and variant snapshotted on the
  invoice line.

## Cancellation-linked stock restock

Invoice cancellation posts stock through `create_customer_return`, so the same
quantity checks, stock locks and movement rules apply. Each generated return
row carries a `cancellation` foreign key, and the cancellation's
`stock_reversal_summary` records which lines were restocked and which were
skipped. Units already returned before cancellation are not credited again;
externally sourced lines that are not delivered and posted are recorded as
skipped. A cancellation only restocks eligible units: it posts no refund, and
ordinary customer-return requests against a cancelled invoice are rejected with
`400`. Later refunds are separate batches linked to the cancellation.

## Posting behavior

The return record and any stock movement are committed in one database
transaction:

1. The invoice line is locked with `select_for_update()`.
2. Eligibility and cumulative returned quantity are rechecked under that lock.
3. A resellable return locks the exact `BranchStock` row, increases
   `quantity_on_hand` by the returned quantity, and creates one
   `StockMovement` with:
   - `entry_type = customer_return`
   - `quantity_added = return quantity`
   - `balance_before` / `balance_after`
   - `adjustment_reason = return reason`
   - `reference = invoice number`
   - `actor`, `branch`, `product`, `variant`, `note`
   - `idempotency_key = customer-return:{retry_uuid}`
4. A non-resellable return is recorded with `stock_movement = null` and does
   not change sellable stock.
5. The original invoice and its `PosPayment` rows are untouched.

The retry fingerprint includes invoice, line, branch, actor, quantity, reason,
condition, reference, and note. Because the row lock is taken before the
cumulative sum, concurrent requests cannot both spend the same remaining units.

## Verification

- `$env:DB_ENGINE="sqlite"; python backend\manage.py check` — no issues.
- `python backend\manage.py makemigrations core` originally generated
  `backend/core/migrations/0014_alter_stockmovement_entry_type_customerreturn.py`;
  the cancellation/refund schema is in `0019_refunds_cancellations.py`. The
  current `$env:DB_ENGINE="sqlite"; python backend\manage.py makemigrations core --check --dry-run`
  reports no changes.
- `$env:DB_ENGINE="sqlite"; python backend\manage.py test core -v 1` — 173 tests
  passed. The default PostgreSQL test database cannot be created in this
  environment (`permission denied to create database`), so SQLite is used for
  the local suite.
- Isolated PostgreSQL QA used database `optico_qa_concurrency`, schema
  `customer_returns_qa_20261128_05`, and the scripts in
  `C:\Users\LENOVO\AppData\Local\Temp\opencode\optico-qa\customer-returns-qa`.
  Results:
  - two-unit sale, one resellable return: on-hand `8 -> 9`, one movement;
  - same-key retry: `200`, `replayed: true`, stock and record counts unchanged;
  - non-resellable return: recorded, on-hand unchanged at `8`, no movement;
  - over-return and exhausted line: `400`, `returnable_quantity` reaches `0`;
  - external source: `400` before delivery, `201` after delivery;
  - two concurrent full-line returns: statuses `[201, 400]`, one record, one
    movement, on-hand `8 -> 10`;
  - permissions: cross-branch manager `403`, staff `403`, manager branch
    override `403`, Super Admin wrong branch `400`, confirmed branch `201`,
    cross-branch detail `404`.
- Refunds/cancellations QA on schema `refunds_cancellations_qa_20261129_05`
  additionally confirmed that cancellation restocks through this ledger without
  posting a refund: cancellation replay returned `201/200/409` with one
  cancellation and no extra restock; an ordinary return before cancellation
  moved stock `4 -> 5` without double crediting; an external line was skipped;
  and an ordinary return after cancellation returned `400`.
- `npm run build` in `frontend` — passed; Vite emitted the standard advisory
  that the main JS chunk is larger than 500 kB.

## UI implementation

Approved Stitch exports were used as the styling source:

- Customer Return Desktop — `a9959bc27b05410aa2c50cd41b5c7d81`
- Customer Return Mobile — `c82e54929d604f8da6c8dcecd2a5243a`
- Return Details Desktop — `52530acc2fda43cb95878d87ca0a0309`
- Return Details Mobile — `797b8e5aece148499492eea7dbcc5c11`

The HTML/CSS artifacts are in
`C:\Users\LENOVO\AppData\Local\Temp\opencode\optico-qa\stitch-returns-ui`.
Stitch utility classes and design tokens are reused directly in the React JSX.
Only unavailable utilities were translated into scoped CSS in
`frontend/src/pos.css` (notably the print rules).

Routes:

- `/pos/invoices/:invoiceId/returns/new?branch=<code>` — return intake form.
- `/returns/:id` — read-only return details/audit record.
- `/pos?invoice=<id>&branch=<code>` — reopens the finalized invoice in POS so
  `Record Return` and return history stay reachable from the details screen.

The invoice's original selling branch always wins; a submitted `branch` only
confirms it. The form starts at the valid quantity `1`; the Stitch error-state
quantity `2` is shown only when the requested quantity exceeds
`returnable_quantity`. Detail data comes from the real return, invoice, and
stock movement endpoints rather than the Stitch demo audit values.

## Browser QA

Browser QA used isolated PostgreSQL schema `customer_returns_ui_20261128_01` in
`optico_qa_concurrency`, with the QA server started via `qa_settings` and the
Vite app at `http://localhost:5173`.

- Manager A, desktop invoice `1`: `Record Return` opened the form; submitting
  the default resellable return produced `POST ...returns/ → 201`,
  `RET-2026-0001`, stock `8 → 9`, and one `customer_return` movement (`MOV-5`).
- Replaying the same `retry_uuid` from the browser produced `200`,
  `replayed: true`, the same return/movement IDs, stock still `9`, and movement
  count still `1`.
- Return details loaded both from the success redirect and the invoice return
  history link, showing `8 units → +1 → 9 units`, `MOV-5`, the actor, branch,
  invoice, condition, and timeline.
- Invoice `2`, non-resellable: live preview changed from `+1 / 9` to `0 / 8`
  after selecting the condition; `POST → 201`; sellable stock stayed `8`; no
  `customer_return` movement was created; details showed `NO STOCK MOVEMENT`.
- Invoice `3`, quantity `2` against one returnable unit: the form showed
  `Requested quantity exceeds the 1 unit still eligible on this line.` and
  disabled submit. A direct API POST returned `400` with
  `Only 1 of 1 units remain eligible to return.`; stock stayed `8`.
- Staff A: `Record Return` was disabled with the tooltip `Only Shop Managers and
  Super Admin can record returns`, while return history stayed readable. A
  direct API POST returned `403`.
- Manager B (branch `UITRB`): opening branch-A invoice `1` showed
  `You may only access your assigned branch.`; direct POST returned `403`; the
  branch-A return detail returned `404` and the UI showed `Customer return not
  found.`
- Super Admin: the form required branch confirmation. Selecting `UITRB` for
  invoice `1` showed `Invoice not found.` (`404`); a POST with `branch: UITRB`
  returned `400` with `A return must use the invoice's original selling branch.`
  Selecting `UITRA` loaded the form with the current stock `9` and max quantity
  `1`.
- A 390px iframe check confirmed both the form and detail screens stayed within
  the viewport (`innerWidth 390`, no document horizontal overflow, single-column
  grids); the wide ledger table remained inside its own horizontal scroll
  container.
- Browser console error checks on the QA tabs returned no messages.

No Figma frame was inspected because these approved Stitch exports were the
explicit styling source for this UI work.
