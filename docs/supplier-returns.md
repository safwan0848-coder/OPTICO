# Supplier Returns v1

## Scope

Supplier Returns v1 records a stock return against a previously received vendor
bill line. Every returned quantity is linked back to the exact original
`VendorBillLine`, product, and variant.

The stock return and the supplier credit are deliberately separate actions:

1. A manager posts a return batch. This posts one audited `supplier_return`
   stock movement per returned bill line and reduces branch stock immediately.
2. The pending credit is shown on the bill. A manager may later confirm that
   credit, which applies it to the bill's current outstanding balance and keeps
   any excess as unapplied supplier credit.

The original bill, goods receipt, and existing payments are never mutated. No
new bill is created for a return.

Out of scope for v1:

- automatic cross-bill credit offsets;
- cash settlement of unapplied supplier credit;
- debit-note numbering separate from the return number;
- tax/GST reversals and input-tax-credit adjustments;
- returning unreceived bill lines;
- mobile-specific approved variants.

## Permission and branch scope

No new role was introduced.

- `staff` may read branch-scoped bill and return history but cannot post a
  return or confirm a credit.
- `manager` with a branch assignment may post returns and confirm credits only
  for bills in that assigned branch.
- `super_admin` may perform both writes for an explicitly selected active
  branch.

Write endpoints use the existing `CanPostStockEntry` permission and
`_vendor_bill_for_write()` branch resolution. Cross-branch detail/list reads
return `404`; cross-branch writes return `403`.

## Data model

- `SupplierReturnBatch`: bill, branch, return number, reason, reference, note,
  actor, timestamp, retry UUID, and request fingerprint.
- `SupplierReturnLine`: batch, original bill line, exact product/variant,
  quantity, and the single linked `StockMovement`.
- `SupplierReturnCredit`: one-to-one confirmation for a return batch, with
  credit amount, applied amount, unapplied amount, optional linked
  `VendorBillPayment`, reference, actor, timestamp, retry UUID, and fingerprint.
- New `StockMovement.entry_type`: `supplier_return`.
- New `VendorBillPayment.method`: `supplier_credit`.

`credit_amount` is derived, not manually entered:

```text
credit_amount = Σ(returned quantity × original bill line unit cost)
```

The bill serializer exposes:

- `supplier_returns` — full return/credit history;
- `supplier_return_summary` — return count, pending credit, confirmed credit,
  applied credit, and unapplied credit.

Each bill line exposes `returned_quantity` and `returnable_quantity`.

## API contract

| Method | Path | Permission | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/vendor-bills/{id}/supplier-returns/` | authenticated | Branch-scoped return history |
| `POST` | `/api/vendor-bills/{id}/supplier-returns/` | manager / super admin | Post a stock return batch |
| `POST` | `/api/vendor-bills/{id}/supplier-returns/{return_id}/credit/` | manager / super admin | Confirm pending credit |

Return body:

```json
{
  "reason": "defective",
  "reference": "RTV-1001",
  "note": "Damaged frames returned to supplier",
  "lines": [
    {"bill_line": 12, "quantity": 3}
  ],
  "retry_uuid": "f2f2b1c2-8fb4-4ae2-9c8f-2d8f1cd4f9a0"
}
```

Reasons: `defective`, `wrong_item`, `damaged`, `other`.

Credit body:

```json
{
  "reference": "SR-CREDIT-1001",
  "retry_uuid": "5b8c19c6-7f37-4c73-bd0f-0a56a4c2b3e4"
}
```

First successful POST returns `201`. Replaying the same retry UUID returns
`200` with `"replayed": true`. Reusing a retry UUID with changed details returns
`409`. A return retry UUID cannot be reused for another bill, and a credit retry
UUID cannot be reused for another return.

## Stock and payable rules

- Only received bills and received bill lines can be returned.
- A line's return quantity must be at most `quantity - already_returned`.
- Partial and repeated returns are allowed until that cap is reached.
- A return is rejected when the resulting stock reduction would fall below
  `BranchStock.quantity_reserved`. Available stock is
  `max(0, quantity_on_hand - quantity_reserved)`.
- The bill row and exact stock rows are locked with `select_for_update()` while
  returns, credits, and payments are evaluated, so concurrent actions cannot
  overdraw stock or create a negative payable.
- One stock movement is posted per returned bill line, with a per-line UUIDv5
  movement key derived from the return retry UUID.
- Credit confirmation applies `min(credit_amount, current outstanding)` as a
  `VendorBillPayment` with method `supplier_credit`. The remainder is stored as
  `unapplied_amount`.
- A fully paid bill can still receive confirmed credit; the full amount is
  recorded as unapplied. No cash payout or cross-bill offset is performed.

## UI reference status

The approved Stitch project is `10511269504022087720`; the existing vendor
purchase UI was built from its exported HTML/CSS under
`C:\Users\LENOVO\AppData\Local\Temp\opencode\stitch-vendor-purchases`. The
closest approved ledger/detail reference is screen
`6548586c45a24ea8942b75a35c54b175` (“OptiSys - Vendor Profile & Ledger”), with
`6e0648b1b3244d708dadcd9674ef4ad7` for payment history and
`c8244b2ce724441c9920350b3415c545` for goods-receipt controls. No standalone
“Vendor Bill Details” Stitch screen exists in that project.

The Figma MCP returned a Starter-plan tool-call limit, so no page/frame/node ID
was recorded. Stitch-only UI implementation was then explicitly approved for
this milestone. The `/vendor-bills/:id` layout now adds:

- a supplier-return history table with pending, confirmed, applied, and
  unapplied credit totals;
- a line-selection return form with remaining returnable quantity, reason,
  reference, note, and the shared retry UUID pattern;
- a separate credit-confirmation panel for pending returns;
- read-only history for staff and clear quantity-limit, reserved-stock,
  permission, and retry-conflict messages.

The Stitch tokens, spacing names, rounded cards, badge tones, and dense ledger
table pattern from screen `6548586c45a24ea8942b75a35c54b175` are preserved
through the existing `VendorPurchaseUI` components and scoped utilities.
