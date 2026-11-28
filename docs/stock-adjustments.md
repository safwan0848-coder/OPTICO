# Stock Adjustments (backend slice)

## Endpoint

`POST /api/stock/adjustments/`

Payload:

```json
{
  "branch": "A",
  "product": 12,
  "variant": 34,
  "quantity": -2,
  "reason": "damage",
  "reference": "ADJ-1001",
  "note": "Damaged during fitting",
  "idempotency_key": "8f14e45f-ea0a-4c9f-9c7a-1f2c3d4e5f60"
}
```

- `quantity` is a signed, non-zero whole-number delta. Positive values increase
  on-hand stock; negative values decrease it.
- `reason` is required and limited to `damage`, `count_mismatch`, and
  `correction`. Returns, refunds, customer restocks, and supplier RTV are
  deliberately excluded from this slice.
- `variant` must be supplied for products with variants, omitted for products
  without variants, and must belong to the selected product.
- `branch` is optional for branch users and required for Super Admin.
- `idempotency_key` must be a UUID. Replaying the same request returns `200`
  with `replayed: true`; reusing the key with different details returns `409`.

## Permission assumptions

This endpoint reuses the existing `CanPostStockEntry` policy and
`resolve_stock_branch_for_write()` branch rules:

- Shop Managers may post adjustments only at their assigned, active branch and
  cannot override the branch in the request.
- Super Admin may post at any active branch but must state it explicitly.
- Billing Staff and other roles are denied with `403`.

No new role or branch permission path was introduced.

## Posting rules

`BranchStock` and `StockMovement` are updated in one database transaction.
`BranchStock` is locked with `select_for_update()` before the balance is read,
so concurrent postings serialize on the stock row. A reduction is rejected if it
would produce negative on-hand stock or leave on-hand stock below
`quantity_reserved`.

Each adjustment movement stores:

- `entry_type = stock_adjustment`
- signed change as `quantity_added` or `quantity_removed`
- `balance_before`, `balance_after`
- `adjustment_reason`
- `branch`, `product`, `variant`, `actor`, `posted_at`, `reference`, `note`
- `idempotency_key`

`GET /api/stock/movements/` also exposes `quantity_change`, `balance_before`,
and `adjustment_reason`, and its `q` filter searches reason codes.

## UI

The approved Stitch reference is the embedded desktop `Record Adjustment`
drawer in screen `b7aceffaaa5743cda1a5cd179a25bef7`
(`OptiSys - Stock Management & Movements`) of project
`10511269504022087720`. Its Material tokens, spacing, radii and Inter type
scale are translated into scoped `sa-*` CSS because this project scopes
Tailwind utilities to `.pos-page`.

Branch Stock now exposes `Record Adjustment` in the header and an `Adjust`
action on each authorized row. Managers see their assigned branch locked;
Super Admin can choose any active branch. The drawer shows the selected
item/variant, on-hand, reserved and available quantities, signed quantity
delta, projected balance, the three supported reason codes, notes and the
active user badge. Only `Damage`, `Count Mismatch` and `Correction` are
offered; the Stitch `Customer Return` and `Supplier RTV` options are out of
scope.

Field errors are shown inline and input is retained after a rejected save.
The same UUID stays with that form session for `Retry same adjustment`;
changing any field starts a fresh UUID. A successful post refreshes Branch
Stock and Stock History shows the signed change, reason and before/after
balances. At mobile widths (390px verified) the same drawer becomes a
full-width, single-column form.
