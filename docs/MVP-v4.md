OPTICAL SHOP MANAGEMENT SYSTEM  /  MVP v4
1
MVP REQUIREMENTS / VERSION 4 / 26 NOVEMBER 2026
Optical Shop Management
System
Multi-branch MVP for six retail locations
One centralized system for branch sales, stock, customer care and fulfillment. Branch teams work within
their assigned shop. Head office can review all branches together or select an individual location.
How the two documents were integrated
Area
Source comparison
Integrated requirement
Branch operations
MVP mentions stock transfers. The
project plan defines six branches and
branch-scoped billing.
Extend branch ownership to stock, sales,
receipts, appointments, orders, expenses and
reports.
Customer and
clinical
MVP includes appointments and full
medical notes. The plan adds phone
lookup and printable prescriptions.
Keep the clinical workflow and add a shared
customer identity with controlled history
access.
Billing and
fulfillment
MVP defines GST, payment modes,
advances and lab orders. The plan adds
thermal and A4 printing and job slips.
Keep MVP payment and sourcing rules and
add branch-branded printing.
Technology
The plan proposes Next.js and Express
or FastAPI with PostgreSQL. The
existing project direction uses React and
Django.
Use React/Vite, Django REST Framework
and PostgreSQL. Apply the plan’s branch
model in that stack.
Reading guide
Page 2 covers access and dashboard. Page 3 covers stock. Page 4 covers customers and
consultations. Page 5 covers checkout. Page 6 covers fulfillment, reporting and administration. Page 7
covers the data model, rollout and acceptance checks.
Source documents   Optical Shop MVP Requirements EN v3, pp. 1–3. Multi-Branch Optical Shop POS Project Plan,
pp. 1–5.

OPTICAL SHOP MANAGEMENT SYSTEM  /  MVP v4
2
01 / BRANCH ACCESS AND DASHBOARD
Branch access and analytics
Every operational record carries an owning branch. Authorized reporting can aggregate
across all six locations.
Branch setup
Create six configured branch records with stable IDs, branch codes, names, addresses and contact
numbers. Use the issuing branch’s details on invoices, receipts, prescription slips and workshop job
slips.
Role
Scope and permissions
Billing Staff / Sales Executive
Assigned branch. Search and register customers, record optical values when
permitted, finalize sales, collect payments and print documents within
permitted workflows.
Optometrist / Doctor
Assigned branch. Manage consultations, medical case summaries and
prescription records under clinical permissions.
Shop Manager
Assigned branch. Manage local operations, branch reports, stock and
transfers involving that branch under granted permissions.
Super Admin / Head Office
All branches. Configure branches and access, audit transactions, compare
branch results and switch between individual and consolidated views.
Server-side enforcement
Resolve the active branch from the authenticated user’s current assignment. Validate branch and role
on list, detail, search, write, print and export endpoints. Staff branch overrides are rejected. Super Admin
selects an explicit branch for branch-owned actions. Transfers carry both branch IDs and check access
on each action.
Record the acting user, branch and timestamp on operational writes. Scope access to clinical notes and
attachments by permission. Shared customer lookup is an explicit exception to branch-only records.
Dashboard
Show today and month totals for orders, deliveries, billed value, collections and outstanding balances.
Include monthly revenue trends, product count, low/out-of-stock counts, applicable expiry status and
orders pending delivery.
Staff see their branch. Head office can compare branches and view the consolidated totals. Use
finalized invoices for billed sales, recorded receipts for collections and net settled amounts to calculate
outstanding.

OPTICAL SHOP MANAGEMENT SYSTEM  /  MVP v4
3
02 / INVENTORY
Catalog and branch stock
Share product definitions across the chain and maintain separate stock balances for each
branch.
Products and barcodes
Capture category, company or brand, frame type, shape, color and images, with category-specific
attributes for lenses, frames, sunglasses and other stocked products. Store sell price, GST
configuration, branch reorder thresholds and expiry dates where applicable.
Generate unique item codes and barcodes automatically. Use chain-wide unique codes for individually
tracked units and unique SKU barcodes for quantity-tracked products. Support bulk barcode printing and
barcode search. A scan resolves the product and checks stock in the active branch.
Stock entry and imports
Support opening stock, receipts against purchases, finalized sales, customer and supplier returns,
damage, adjustments and transfers. Store branch, SKU or unit, quantity, reason, actor, time and linked
document in the stock movement history.
Use an Excel template with branch, product and stock details for bulk import. Validate branch
permission, brand, quantities, duplicate identifiers and field formats before posting. Show row-level
errors and guard against duplicate posting when an import is retried.
Inter-branch transfers
Record source, destination, SKU or unique item, quantity and transfer reference. Use Requested →
Approved → Dispatched → Received. Allow cancellation before dispatch and log quantity discrepancies
at receipt.
Approval reserves stock at the source. Dispatch removes it from source on-hand and places it in transit.
Receipt adds the confirmed quantity to the destination. Keep unresolved quantities visible and require
an audited resolution. Transfers create inventory movements and are excluded from sales.
Source staff can dispatch approved transfers and destination staff can confirm receipt, subject to
permissions. Managers see transfers involving their branch. Head office sees every transfer.
Stock integrity
Finalize stock changes within database transactions. Prevent overselling through server-side stock
checks and locking. Make stock posting and transfer transitions safe to retry without applying a
movement twice.

OPTICAL SHOP MANAGEMENT SYSTEM  /  MVP v4
4
03 / CUSTOMERS AND CONSULTATIONS
Customer and clinical records
Use one customer profile across the chain and record the branch where each visit, order
and prescription originated.
Customer search and registration
Search by normalized phone number from POS and register a customer in checkout with name, phone,
email and address. Check for existing customer records across the chain before creating a new one.
Record the originating branch, and send ambiguous matches for authorized review.
Show history on the unified profile, including invoices, payments, balances, pending orders and
prescription versions. Ordinary branch staff see local financial history. Authorized staff can access the
optical history needed for service across branches, and Super Admin can view financial history
chain-wide.
Appointments and medical case summaries
Provide a branch calendar for doctor or optometrist appointments. Capture appointment time, assigned
clinician, customer and status. Prevent double booking the same clinician for overlapping slots.
Record complaints, past medical history, visual acuity for distance and near with and without glasses,
objective refraction, diagnosis and final treatment plan. Associate the record with the customer, branch,
clinician and consultation date. Restrict clinical notes to approved roles.
Prescription history and printing
Record OD and OS SPH, CYL, AXIS, ADD and pupillary distance (PD), with prescription date, source
and notes. Accept externally supplied prescriptions as well as in-store refraction records. Validate
numerical fields and axis range (0–180°). Support quarter-diopter increments where applicable.
Preserve historical values by saving corrections as a new prescription record. Link the exact version
used when a lens order is finalized. Generate branch-branded prescription slips and workshop job slips
with the required lens specifications. Restrict access to optional prescription attachments under the
same clinical permissions.

OPTICAL SHOP MANAGEMENT SYSTEM  /  MVP v4
5
04 / BILLING AND PAYMENTS
Point of sale
Create invoices, collect advances and fulfill orders against the branch where the sale was
recorded.
Checkout
Select or register the customer. Search or scan frames, lenses, sunglasses and accessories into the
cart. Record lens specifications, coatings and package choices as applicable. Look up matching lens
availability and flag lines that need external sourcing. Apply configured GST and authorized predefined
discounts.
Require the sales executive before finalization and capture the authenticated operator separately.
Barcode scan updates the cart and available stock immediately. Create the permanent stock-minus
movement at successful invoice finalization. If cart stock is reserved, release the reservation on
cancellation or expiry.
Commit the final invoice and movements for locally supplied goods together. Create pending sourcing
lines for out-of-stock prescription items without decrementing unavailable stock. On receipt, associate
the sourced item with the order and post its stock issue once. Snapshot item descriptions, prices,
discounts and tax amounts on the invoice.
Payments and balances
Support advance and later collections against each invoice. Every payment is logged as GPay, Card or
Cash with amount, time, collecting user and branch. Record separate entries for split tenders and derive
Paid, Partial or Pending status from the effective payments.
Example: record a 5,000 INR advance on a 10,000 INR invoice and show 5,000 INR outstanding. On
delivery, post the remaining amount against the same invoice and issue a balance-payment receipt (the
MVP’s Cash Receipt). Print the actual payment mode on that receipt.
Under the MVP default, the invoice branch handles payment and delivery. Preserve finalized records
and process cancellations, refunds and stock corrections through authorized, auditable reversals.
Print and share
Generate thermal receipts and A4 invoices with issuing branch details and an unambiguous invoice
number. Support WhatsApp and email invoice sharing and printable optical job slips. Job slips carry the
order reference, specifications and fulfillment details.

OPTICAL SHOP MANAGEMENT SYSTEM  /  MVP v4
6
05 / FULFILLMENT, REPORTS AND ADMIN
Branch operations
Track pending work, reconcile branch collections and give head office a consistent view
across the chain.
Pending orders and lab work
Show each pending customer order with branch, invoice reference, lens or item, assigned lab or
supplier, requested date, expected date, elapsed waiting time and current status.
Support statuses for awaiting sourcing, sent to lab, received, fitting or ready, and delivered. Record
timestamps and staff updates. Lab orders carry the linked prescription version and required lens details.
Record the final delivery and any balance collection.
Sales and inventory reporting
Export Excel or CSV reports for sales and inventory with date range and authorized branch filters.
Provide branch comparison and consolidated totals to head office.
Show daily and monthly GPay, Card and Cash collections based on payment receipt date. Present billed
total by invoice date, collections by receipt date, outstanding as of the selected cutoff and deliveries by
delivery date. An advance in one month and settlement in another are separate collections. Avoid
counting stock transfers as sales.
Report inventory balances and movements by branch, including transfer-in, transfer-out and in-transit
stock. Distinguish branch product counts from distinct catalog products in consolidated views.
Vendors, discounts and internal expenses
Manage supplier records, branch-linked purchase orders, stock receipts and vendor settlements.
Maintain a vendor ledger with purchase references, credited amounts, payments and pending balances.
Create and activate dated promotions with chain-wide or branch validity. Record daily branch expenses.
Maintain staff profiles, branch assignments and access roles, with changes logged for review.

OPTICAL SHOP MANAGEMENT SYSTEM  /  MVP v4
7
06 / IMPLEMENTATION AND ACCEPTANCE
Implementation baseline
Use the existing application stack and enforce branch ownership from the API through the
database.
Architecture and data
Use React, Vite, React Router, Redux Toolkit and Axios with Django REST Framework, Django ORM,
JWT and PostgreSQL. Validate current user permissions on requests. Use HTTPS and automated
PostgreSQL backups with a tested restore process.
Shared masters include branches, product catalog and customers. Use explicit branch foreign keys on
stock, invoices, payments, orders, appointments, prescriptions, expenses and purchase transactions.
Use relational invoice lines and payment rows for reconciliation, with stored sales snapshots. Stock
transfers reference both branches.
Index normalized phone, barcode and branch/date query paths. Enforce unique invoice identifiers, stock
identifiers and write-retry keys where applicable. If migrating existing records, map them to the original
branch and reconcile opening stock and outstanding balances before rollout.
Delivery sequence
1. Configure branches, roles and authorization. Set up customer and catalog masters.
2. Build stock, barcode entry, transfers, checkout and payments.
3. Integrate consultations, prescriptions, lab fulfillment, exports and dashboard.
4. Pilot at one branch, verify reconciliations and roll out to the other five.
MVP acceptance checks
A clerk from Branch A can find a shared customer but cannot access Branch B invoices or stock through
direct requests or exports. Head office can see both branches separately and combined.
A barcode sale subtracts stock once, even after retry. A transfer reduces source on-hand on dispatch
and adds only received stock at the destination. The branch movement history reconciles.
An advance followed by a later balance payment closes the receivable and appears in the correct period
and payment mode. An externally sourced lens progresses to delivery and retains the original
prescription version.
Client confirmation
Confirm the six branch profiles and staff assignments, clinical history visibility, GST settings and invoice
series per branch. The MVP defaults to recording collection and delivery at the invoice branch.
Cross-branch settlement and pickup require a separate workflow decision.
