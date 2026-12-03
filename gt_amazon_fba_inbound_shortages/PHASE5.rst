Recovery management and operational reporting
=============================================

Odoo 20 Community | Golok Technology | Version 20.0.5.0.0

This module records an internal analytical recovery ledger. A posted recovery
means recorded here. It does not validate inventory transfers, adjust quants,
change product costs, create accounting documents or synchronize with Amazon.
An Amazon approval, rejection or case closure does not itself recover units
or prove that cash was received.

Historical claim scope
----------------------

Create recoveries from a claim with an actual recorded submitted revision.
The original submitted revision, its exact SKU/FNSKU identities, received
baseline and frozen costs remain historical facts. Later receipt snapshots
change observed shortages without replacing submitted quantities.

A manager can record a verified submitted amendment with external reference,
verified claim evidence and a documented replacement or supplement basis.
Replacement quantities are the new effective ceiling; supplements add only
explicitly distinct quantities. Each operation creates an immutable revision
and an immutable amendment record. An amendment cannot reduce the ceiling
below net verified recoveries, invent a new submitted identity, or claim more
than dispatched units of that identity. Original submitted history remains.
The original submission pointer and effective ceiling are displayed separately.

Recording inventory recovery
----------------------------

Use Record Inventory Recovery on the source claim. Select Inventory Found
or Inventory Replacement, actual date, stable external transaction reference,
source description, verified supporting documents and exact claim SKU lines.
Physical recovery requires positive whole units and no cash amount. A later
receipt is a candidate until a manager authorizes its exact source review.

Use Review Later Receipts after a new cumulative receipt report is applied.
Candidates compare received quantities with the original submitted receipt
baseline, deduct effective receipt-attributed recoveries, and retain both
observation references. Repeated cumulative reports are not added together.
Unknown quantities do not generate numeric candidates. Corrections affecting
posted recovery create discrepancy reviews rather than deleting history.

A candidate authorization freezes the then-current allocation facts. Another
posted cash/inventory allocation or changed receiving quantity requires a
fresh source review. Posting also checks the live cumulative source pool
across all receipt reviews, preventing two reviews of the same increase from
allocating it twice. Remaining claim capacity alone is not evidence that
cash and receipt units are distinct. Document the genuine allocation basis.

Cash reimbursement and allocation
--------------------------------

Use Record Cash Reimbursement only for actual transaction or settlement
evidence. Enter the original amount, currency, actual date, external reference
and source documents. Enter verified reimbursed units only when the source
supports them. Amount divided by frozen unit cost is never used to infer units.
A cash-only transaction may have no SKU lines and leaves quantities unresolved.

The payment header is counted once. SKU amounts are allocations of that same
payment and must not exceed it. Unallocated cash and quantity-unverified cash
are shown separately. Managers can allocate an already posted cash receipt
later using Allocate Received Cash on the claim. Each later allocation and
allocation correction is immutable, independently referenced and constrained
by remaining payment money and exact SKU quantity capacity. No new cash receipt
is created by allocating existing money.

The combination of company, seller account and external transaction reference
is database unique, including across claims. The preparation service can return
the existing authorized record with a duplicate audit/activity. Direct duplicate
creation is rejected. A document checksum is an integrity check, not a payment
identity. One payment covering multiple claims must not be entered repeatedly:
this version rejects ambiguous multi-claim payment splits. Arrange a verified
single-claim transaction basis before recording such a receipt.

Approval and correction
-----------------------

Operators prepare drafts and submit them for verification. Managers verify
and post. Seller account configuration controls whether a manager may approve
a transaction they prepared. Review and posting capture the actual actor and
time. Public ORM writes cannot manufacture those fields or transition states.
Draft and verified but unposted records do not reduce unresolved quantities.

Return for Correction lets a manager document why a pending, verified or
cancelled unposted transaction must return to draft. An immutable event retains
its previous verification facts. The transaction must pass verification again.
Posted transactions cannot be returned, edited or deleted.

Posting locks the claim/shipment allocation scope, rechecks evidence integrity,
identity, duplicates, capacity, source review, reversal limits and conversion,
then persists all effects in Odoo's normal transaction. There are no manual
business commits. A validation failure does not post a recovery or a success
event. Independent PostgreSQL concurrency tests cover allocation, payment
identity and cumulative reversal races.

Reversals and resolution
-----------------------

Reverse Recovery prepares an explicit linked cash or inventory reversal.
Provide actual date, external reversal reference, reason, verified evidence
and original allocation lines when units or allocated money are reversed.
Quantity and money are separate dimensions. Partial reversals cumulatively
respect both limits. The original remains posted while any effective quantity
or amount remains, and becomes Fully Reversed only when both dimensions are
zero. Original records and exports remain intact.

A money-only clawback does not fabricate reversed units. It creates a material
settlement review. A later documented unit-only cash reversal can reopen units
without reversing the same cash again. Supported cash reversals use the original
payment currency, with their own dated company conversion; incompatible currency
bases are rejected. Legitimate exchange-rate differences remain visible.

Managers can close fully recovered claims only after all submitted units are
recovered, material conflicts and unverified material reversals are resolved,
and an explicit documented internal closure decision is recorded. Administrative
closure requires a reason, retains unrecovered quantities and cost, and does not
increase recovery percentage. Reversals affecting closed claims require renewed
resolution review and preserve closure audit history. Reopen Resolution Review
never automatically creates a new Amazon claim.

Analytical measures
-------------------

For each exact submitted identity:

* Net inventory = found + replacement - effective inventory reversals.
* Net cash units = explicitly reimbursed units - explicit unit reversals,
  including verified later allocations and their corrections.
* Unresolved = effective submitted units - net inventory - net cash units.
* Unit recovery percentage = total net units / submitted units x 100.
* Submitted cost basis = submitted units x frozen historical unit cost.
* Recovered inventory and cash unit cost equivalents use their respective
  net units x that same frozen historical unit cost.
* Actual net cash = posted payment headers - posted cash reversal headers,
  converted and rounded individually into their frozen company currency.
* Unresolved cost = unresolved units x frozen historical unit cost.
* Allocated cash variance = meaningfully allocated net actual cash minus the
  frozen cost equivalent of supported net reimbursed units. Unallocated money
  or an unresolved money-only clawback is not fabricated into a unit variance.

These values are investigation metrics, not audited balances, profit or a
complete accounting loss. Different identities never offset each other's
quantity limits. Ledger inconsistencies raise errors instead of clipping a
negative remaining quantity to zero. Empty denominators produce zero percent.

Currency and reporting scope
----------------------------

Company-currency allocation residuals use cumulative rounding in immutable
allocation order, so the payment is converted once without duplicating cents.
Original amount, currency, conversion date, rate, source and company amount
are retained. Configure genuine dated company currency rates before posting
foreign cash. A missing dated rate blocks posting; no implicit 1:1 valuation
is accepted. Historical posted values do not change when rates change.
Company currency changes require historical valuation review and are blocked
from misleading aggregation or new posting against an incompatible baseline.

The dashboard requires one authorized selected company for monetary values.
Shipment cards use dispatch dates. Claim and recovery-quantity cards use the
claim creation cohort with lifetime net recovery. Actual cash cards and trend
use recovery transaction dates. Current exposure uses only current applicable
reconciliation versions in the selected shipment cohort. Provisional current
exposure and submitted unresolved cost are separate, overlapping perspectives.

Dashboard filters include company, seller, marketplace, dates, shipment status,
claim status and responsible user. Reset clears filters. Five live charts show
shipment classification, claim pipeline, net recovery breakdown, current
shortages grouped by dispatch month and gross/reversal/net cash by transaction
month. The shortage chart is not historical as-of reporting. Unknown coverage
is labelled. Bounded action tables and KPI drill-downs use the same authorized
server-generated domains. Older asynchronous responses cannot replace newer
filter results. No external chart library or CDN is used.

Recovery Analysis provides header-level list/pivot/graph reporting. Recovery
SKU Allocations analyzes allocation quantities and money separately from cash
receipts. Unresolved Claims reports original shortages, submitted/net/unresolved
units, frozen cost, state and last recovery. Recovery performance percentages
are calculated from aggregate quantities on the dashboard; individual claim
percentages are not averaged in pivots. Mixed original currencies cannot be
silently summed. Historical claim revisions are not independent claims.

Security and operations
-----------------------

FBA Operator, FBA Manager and FBA Auditor reuse the existing additive Odoo
roles. An auditor-only user is read-only. Companies are enforced in ACLs,
record rules, link validation, public actions, evidence access and aggregation.
No caller context flag authorizes internal ledger writes. Native services
execute authorized ORM operations without unrestricted business sudo.

Daily bounded recovery review cron reuses idempotent claim activities for
verification, source overlap/correction, duplicate payment, reversal and
unresolved external closure follow-up. Existing claim cron handles response
and evidence deadlines. Confirm scheduler users, company scope and enabled
status for the deployment. No scheduled task posts recovery or submits claims.

Runtime requirements: Community stock/mail and their standard dependencies,
configured PostgreSQL, and the existing PDF-rendering executable for claim
PDFs. Local verification used Python 3.14.6, PostgreSQL, Edge headless and Node
for JavaScript syntax validation. Browser and Node are development test tools,
not additional addon runtime dependencies. No Accounting or Enterprise addon
is required. The addon declares OPL-1; stock/mail declare LGPL-3 in the inspected
local manifests. No vendor code or third-party chart sources are redistributed.
Final license/customer packaging review belongs to Phase 6.

Demonstration and release preparation
------------------------------------

All test transactions, policies and source documents are explicitly synthetic.
The three-SKU scenario FBA-DEMO-001 / FBA-CLM-DEMO-001 starts with 500 dispatched
units at USD 4,000 and 30 shortage units at USD 230. Verified inventory 10 units
is USD 65 cost equivalent. Cash 15 units has USD 117 cost equivalent and USD 110
actual receipt. Combined recovery is 25 units, five unresolved at USD 48 and
allocated cash variance USD -7. A two-unit/USD 16 reversal gives 23 recovered,
seven unresolved at USD 64 and net cash USD 94. Another cash-only USD 20 receipt
changes cash to USD 114 while leaving unit settlement unchanged. Independent
full and administrative closures test 100% and 83.33% recovery respectively.

Evidence, exact command/results, all historical failed runs, requirements
traceability, actual screenshots and release inventory are retained in .test/.
PHASE5_HANDOVER.txt is the development handover. Live Amazon report profiles
and marketplace policies require deployment-specific verification. No live
Amazon API, credentials, scraping or settlement connector is included.

Phase 6 must review documentation, customer exclusions, branding/screenshots,
licensing, live profile/policy setup and the package inventory. .test/, tests,
bytecode and development utilities are preserved for development but must be
reviewed for customer-package exclusion. No final customer ZIP or Apps Store
index/banners have been created. Phase 5 acceptance does not mean publication
approval or commercial release readiness.
