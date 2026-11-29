# Vendor Purchases v1

## Scope

Vendor Purchases v1 records a supplier bill against a branch, receives the whole
bill into stock in one action, and records full or partial settlements.

The bill and the goods receipt are deliberately separate: saving a bill never
posts a stock movement. Stock changes only when the full bill is received.

Out of scope for v1:

- partial receipt of a bill line or a bill;
- tax calculation, GST split, HSN validation, and input-tax credit;
- purchase order approval workflows and dispatch logistics;
- mobile-specific approved variants (no mobile Stitch artifacts were supplied).

## Permission decisions

No new role was introduced. The existing role model remains:

- `staff`: authenticated read access to branch-scoped bill lists and details;
- `manager` with a branch assignment: may create bills, receive bills, and
  record payments for that assigned branch only;
- `super_admin`: may perform all write actions for an explicitly selected
  active branch;
- `staff` may not create, receive, or pay bills.

Write endpoints use the existing `CanPostStockEntry` permission class, which
already encodes the manager/head-office rule for stock posting. Branch
resolution is server-side:

- `resolve_stock_branch_for_write()` derives the posting branch from the
  authenticated user's assignment and rejects attempts to post to another
  branch;
- `_vendor_bill_queryset()` uses `resolve_branch_filter()` so bill list/detail
  reads are branch scoped;
- `_vendor_bill_for_write()` rejects receipt/payment attempts against bills
  outside the authenticated user's writable branch. A cross-branch detail read
  returns `404`, while cross-branch write attempts return `403`.

Suppliers are shared masters and are intentionally not branch scoped. Only
bills and settlements carry a branch.

## Tax rule to confirm

Bill total in v1 is simply `quantity × unit_cost`. GST, HSN, discount, freight,
CGST/SGST split, and input tax credit are **not implemented**. The Stitch
purchase-order reference displays those fields, but the approved v1 scope does
not define the tax rule. Confirm with the client before adding any tax fields
or changing bill totals.

## Supplier master

No supplier, vendor, lab, purchase, or vendor-payment master existed before
this milestone; the codebase only had free-text `lab_or_supplier` strings on
fulfillment records. A minimal `Supplier` master was added. Existing
`lab_or_supplier` values were not migrated into it because they cannot safely
identify a billable entity.

## Data model

- `Supplier`: code, name, optional GSTIN/contact/address, active flag.
- `VendorBill`: branch, supplier, bill number, supplier invoice reference,
  bill date, total, note, creation audit fields, retry UUID, and fingerprint.
- `VendorBillLine`: product, exact active variant where required, quantity,
  unit cost, and the linked stock movement after receipt.
- `VendorBillReceipt`: one full-bill receipt boundary with retry UUID and
  fingerprint.
- `VendorBillPayment`: one settlement with amount, method, reference, retry
  UUID, fingerprint, actor, and timestamp.

`paid_amount` is the sum of linked payments. `outstanding_amount` is
`max(0, total_amount - paid_amount)`. `settlement_status` is `unpaid`,
`partially_paid`, or `paid`.

## API contract

| Method | Path | Permission | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/suppliers/` | authenticated | Active supplier choices |
| `GET` | `/api/vendor-bills/` | authenticated | Branch-scoped bill list |
| `POST` | `/api/vendor-bills/` | manager / super admin | Create bill; no stock posted |
| `GET` | `/api/vendor-bills/{id}/` | authenticated | Branch-scoped bill detail, lines, payments |
| `POST` | `/api/vendor-bills/{id}/receive/` | manager / super admin | Receive full bill through stock entry path |
| `POST` | `/api/vendor-bills/{id}/payments/` | manager / super admin | Record full or partial payment |

Create bill body:

```json
{
  "branch": "VPA",
  "supplier": 1,
  "supplier_invoice_ref": "VINV-1001",
  "bill_date": "2026-11-28",
  "note": "Synthetic vendor bill",
  "lines": [
    {"product": 1, "quantity": 10, "unit_cost": "500.00"}
  ],
  "retry_uuid": "e0b1f1d5-1a7b-4a7e-9c2b-fcfe03bb6d01"
}
```

Receive body:

```json
{"retry_uuid": "18a7f7e7-a54b-4b12-9d1f-c54c0c38ec75"}
```

Payment body:

```json
{
  "amount": "3000.00",
  "method": "cash",
  "reference": "CASH-PARTIAL",
  "retry_uuid": "6f6e2c9d-4e8d-4f54-a2ee-0e0ff02cc7f1"
}
```

Methods: `cash`, `card`, `upi`, `bank_transfer`, `cheque`, `supplier_credit`.
`supplier_credit` payments are created only by confirming a stock supplier
return; they are not a manual tender option. See `docs/supplier-returns.md` for
the separate supplier-return and credit-confirmation API.

First successful POST returns `201`. A replayed retry returns `200` with
`"replayed": true`. Reusing a retry UUID with changed details returns `409`.

Receipt idempotency uses:

- `VendorBillReceipt.retry_uuid` with a request fingerprint;
- per-line UUIDv5 stock movement keys derived from that retry UUID;
- the existing `StockEntrySerializer` with `entry_type="stock_received"`.

Payment idempotency uses `VendorBillPayment.retry_uuid` plus a request
fingerprint. Overpayment is rejected against the current outstanding balance.

## UI reference status

The user explicitly authorized Stitch-only UI implementation for this
milestone. The approved Stitch project is `10511269504022087720`, and the
authenticated HTML, CSS, and screenshot artifacts were exported locally under
`C:\Users\LENOVO\AppData\Local\Temp\opencode\stitch-vendor-purchases`.

Approved references used:

| Purpose | Stitch screen ID | Stitch title |
| --- | --- | --- |
| Supplier list / directory | `16cd6baf27a84c8cbeb331e0a97158ec` | OptiSys - Vendor Directory & Suppliers |
| Bill creation layout | `ac244c3cca8e45e086c5bab80c5fd14f` | OptiSys - Purchase Order Creation |
| Goods receipt / stock inward | `c8244b2ce724441c9920350b3415c545` | OptiSys - Goods Receiving & Stock Inward (GRN) |
| Bill detail / ledger / outstanding | `6548586c45a24ea8942b75a35c54b175` | OptiSys - Vendor Profile & Ledger |
| Payment form / payment history | `6e0648b1b3244d708dadcd9674ef4ad7` | OptiSys - Vendor Payment Management |

Supporting references: `21573bf94fc940c2ad8420dd81078d69`,
`3bfbb9650392443e8eaa5c5fdbf97920`, `61c5be52e9124234a4128669808130ad`,
`f42c117d103b432481ca7fa5d7b25ccb`, and `09cfe2166dcb4cf3bfcc985965583b9d`.

Missing exact reference: a standalone **Vendor Bills list** screen or dialog was
not found in approved Stitch project `10511269504022087720`. The bill ledger
page therefore adapts the approved Vendor Directory table/filter layout plus
the Vendor Ledger financial cards and badges. There is no exact standalone
vendor-bill-detail screen either; the closest approved ledger screen above is
used.

All vendor Stitch captures are desktop-only `2560px` full-page exports. No
mobile vendor-specific approved variant exists, so mobile pages are functional
responsive adaptations of the same layout rather than pixel-matched mobile
references.

Stitch exports use Tailwind CDN, Material Symbols, Inter, and an inline
`@layer base`. The matching tokens already exist in
`frontend/tailwind.config.js`. Tailwind utilities are scoped to `.pos-page`,
so new vendor screens use that wrapper plus `vendorPurchases.css`.

Classes `shadow-xs`, `tracking-mono`, and `py-0.2` generated no CSS in the
Stitch exports. They are omitted rather than mapped to different visual
values. Tailwind utility classes retained from the approved HTML include
`bg-surface-container-lowest`, `text-on-surface`, `font-headline-xl`,
`text-headline-xl`, `font-numeric-stat`, `p-space-lg`, `gap-space-md`,
`rounded-xl`, `shadow-sm`, and the responsive `grid`/`table` patterns.

### Implemented UI

- `/suppliers` — branch-independent supplier directory with search and bill shortcuts.
- `/vendor-bills` — branch-scoped bill ledger with search, supplier, settlement,
  receipt, and head-office branch filters.
- `/vendor-bills/new` — bill draft with supplier details, catalog/variant picker,
  line items, exact `quantity × unit cost` total, and the no-stock-change guardrail.
- `/vendor-bills/:id` — supplier details, bill lines, receipt state, total, paid
  amount, outstanding balance, goods-receipt action, payment form, and payment history.

Create, receive, and payment actions are hidden/disabled for roles that fail the
same `CanPostStockEntry` rule enforced by the backend. Branch selectors appear
only for head office; assigned users are kept inside their assigned branch.
Retry UUIDs are generated client-side and preserved for safe request replay.
