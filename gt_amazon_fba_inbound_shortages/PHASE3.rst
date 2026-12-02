PROJECT 039 - PHASE 3 IMPLEMENTATION AND INTEGRATION CONTRACT
==========================================================

Amazon FBA Inbound Shortages / gt_amazon_fba_inbound_shortages
Golok Technology. Odoo 20 Community. Version 20.0.3.0.0.
Commercial metadata retained: USD 149, OPL-1. No publication package is produced.

A. Previous phases
------------------

Existing Phase 1/2 models, immutable dispatch JSON, receipt parser, attachments,
row-level mapping, chronology, partial coverage, SQL indexes and test utilities
are reused. Execution outcomes are in .test/phase3_verification_summary.json.
The first Phase 3 regression run executed 74 selected Phase 2 tests successfully.

Two relevant gaps were addressed. Shipment Amazon status lacked immutable
observation provenance; status observations now separate manager verification
from ordinary status edits and raw report status. Product-only receipt alias
resolution could merge inventory identities. A reviewed alias now requires an
explicit frozen shipment-line target. Distinct mapped SKUs remain unexpected,
even when they reference a dispatched product. A conflicting FNSKU cannot be
resolved into another FNSKU. The Phase 2 authorized-alias test now explicitly
selects that frozen target; the security requirement was strengthened.

B. Actual Odoo APIs
-------------------

Local Odoo 20 Community source was inspected and exercised, including:
check_access, _read_group, check_company, normal TransientModel ACLs,
fields.Monetary, fields.Float precision, res.currency.round, monetary grouping,
models.Constraint, models.UniqueIndex, ir.access operation/domain records,
relational access domains, mail.thread, list/form/search/pivot/graph views,
Odoo 20 SelectMenu dropdowns, stock move quantity/_action_done, source picking
links, flush_recordset/invalidate_recordset, PostgreSQL REPEATABLE READ,
FOR UPDATE, serialization retries, cursor savepoints, TransactionCase,
registry._db independent cursors and HttpCase.browser_js with Microsoft Edge.
Source symbols, line numbers and SHA256 hashes are in
.test/phase3_static_validation.json. All 24 earlier recorded standard/core
source hashes remain unchanged. No standard or third-party source was edited.

C. Files
--------

Created models/reconciliation_engine.py, models/reconciliation.py,
models/reconciliation_wizard.py, security/reconciliation_rules.xml,
views/reconciliation_views.xml, tests/test_reconciliation.py,
tests/test_reconciliation_concurrency.py, tests/test_reconciliation_demo.py,
tests/test_reconciliation_ui.py and this PHASE3.rst.

Modified __manifest__.py, models/__init__.py, models/shipment.py,
models/receipt.py, security/ir.access.csv, views/receipt_views.xml,
tests/__init__.py, tests/test_receipts.py and README.rst.
Temporary runners, fixture evidence, traceability, reports and logs are under
.test/phase3*. No second addon or duplicate receipt parsing service was created.

D. Models and fields
--------------------

gt.fba.reconciliation stores company/currency/seller/marketplace/shipment,
Amazon shipment ID, dispatch date, investigation owner, copied frozen dispatch
JSON and fingerprint, exact receipt batch/version/as-of, reconciliation/rules
versions, previous result, fingerprint, calculation timestamp/user,
coverage type/completeness, exact status observation/date/provenance/verification,
current/superseded lifecycle, investigation classification, readiness,
quantity totals, identity counts, coverage and matching percentages,
frozen dispatch value, known exposure, exposure/cost completeness, summary,
review history and chatter metadata. Large shipment aggregate units use Float
with zero display decimals; all inputs/calculations remain validated whole units.

gt.fba.reconciliation.line stores frozen shipment line, original receipt rows,
canonical identity, Merchant SKU/FNSKU/ASIN, product/description snapshot,
actual dispatch/known received/matched/signed variance/shortage/overage,
known/unreported/explicit-zero/unexpected flags, classification, cost amount,
cost existence/verification/source/capture, rounded exposure/availability,
explanation, carton and per-SKU source-picking links. Stored numeric fields
support known-observation reporting. Text display fields suppress numeric zeros
for unknown receipt, variance, shortage, overage and unavailable exposure.

gt.fba.status.observation and gt.fba.investigation.review are append-only.
The three transient input models are gt.fba.status.wizard,
gt.fba.investigation.wizard and gt.fba.comparison.wizard.

E. Quantity formulas
--------------------

For each known identity: variance = dispatch - received;
matched = min(dispatch, received); shortage = max(variance, 0);
overage = max(-variance, 0). Inputs must be finite nonnegative whole units.
For an omitted identity received_known=False; numeric storage is zero only as
a technical placeholder. Its comparisons/exposure are unavailable and the UI
shows Unknown. Unreported dispatch is counted separately.

Shortages and overages are aggregated independently. Unexpected receipts have
zero dispatch and are a subset of overages; they are never added twice.
Complete dispatch = matched + shortage.
Incomplete dispatch = matched + known shortage + unreported dispatch.
Known received = matched + overage in both cases. The engine checks invariants.

F. Canonical identity
---------------------

Use the union of frozen shipment line identities (line:<id>) and validated
Phase 2 receipt identities. Exact frozen identities take precedence over master
mappings. Unexpected mapped identities use the Phase 2 canonical digest.
Product, ASIN, description and approximate SKU equality cannot merge identities.
An alias resolution needs an explicit authorized frozen target and cannot merge
conflicting FNSKUs. Every source row remains independently accessible.

G. Coverage
-----------

No carry-forward or mixing across report timestamps is performed. Full reports
omitting frozen identities and all partial reports remain incomplete. Explicit
zero is a known observation and contributes to coverage. Current partial results
retain a separate latest_complete_reconciliation_id historical pointer; that
historical observation is never substituted into current unknown quantities.

SKU coverage = reported dispatched identities / all dispatched identities * 100.
Dispatch unit coverage = dispatched units in reported dispatched identities /
all dispatched units * 100. Unexpected identities are outside both denominators.
Matched dispatch % = matched units / all dispatched units * 100.
Known shortage % = known shortage / all dispatched units * 100.
SKU matching % = completely matched dispatched identities / all dispatched
identities * 100. Every zero denominator returns 0. Percentages are not additive.
Incomplete coverage means these are known-observation metrics, not accuracy
claims. Identity counts and unreported units remain visible independently.

H-I. Financial exposure and currency
-----------------------------------

For a known shortage with a verified frozen cost, round(shortage * unit_cost)
using the actual shipment company res.currency.round implementation. Aggregate
stored rounded line amounts and round the total in that company currency.
Overages never reduce exposure. Current product costs, selling prices and
Amazon reimbursement estimates are not used. Verified zero cost is known zero;
missing/unverified cost is unavailable, retains its availability/source flags,
and blocks readiness. Cost precision is retained separately from money rounding.
No frozen data is repaired silently. Legacy missing-cost fixtures explicitly
exercise unavailable exposure. Complete/partial/unavailable exposure describes
knowledge of estimated shortage cost, never confirmed loss or expected payout.
Monetary grouping is restricted to one company at the server, including direct
_read_group callers. The analysis action selects the active company; company
and currency remain visible. No FX conversion or cross-company sum is provided.

J. Classifications
------------------

Receipt Data Pending appears on shipments without a result. Receiving in
Progress and Provisional Shortage remain observations. Complete Closed results
can be Fully Matched, Shortage Requires Investigation, Overage Requires
Investigation or Mixed Discrepancies. Unknown/unverified status requires status
verification. Incomplete coverage is separately explicit on every result.
Cancelled observations require manual investigation. No automatic entitlement
or Amazon causation is inferred. Readiness is a separate internal review state.

K. Review and stale protection
------------------------------

Operators may append investigation notes/hypotheses and nominate an owner.
Managers record investigation review, readiness or withdrawal with a reason
and nonempty notes. Status verification is manager-only. Each decision stores
exact reconciliation/receipt/status references, user, timestamp, owner, reason
and notes. Reviews on superseded versions are rejected. New receipt or status
observations create fresh results with pending readiness. Old approvals remain
history and cannot authorize the new version. Undated/newer unprocessed imports
block readiness and the Phase 4 contract. The current verified Closed status,
complete receipt coverage, known shortage, complete verified cost basis,
applicable source identities and valid frozen dispatch are all required.

L-M. Versioning, atomicity and concurrency
-----------------------------------------

A fingerprint includes frozen dispatch fingerprint, exact receipt ID/version/
payload fingerprint, exact status observation ID, calculation rules version and
currency rounding. Repeated calculations reuse the exact existing current
result. New source observations retain separate historical provenance even
when quantities are identical. Superseded inputs cannot silently reactivate.

Receipt application retains Phase 2's outer savepoint and shipment lock. Its
activation hook calculates and persists reconciliation in the same transaction;
the provisional receipt pointer is not visible outside that transaction.
Any calculation or activation exception restores previous receipt/result and
removes incomplete rows, even when the caller catches the exception. Ordinary
business code performs no manual commits. The normal request transaction owns
commit/rollback. Status changes and reviews use guarded wizard savepoints.

Lock order starts with shipment, then receipt batch and existing Phase 2 source
locks. The shipment's FOR UPDATE plus row-version fence makes REPEATABLE READ
waiters serialize/retry against fresh child observations. Versions are allocated
under that lock. SQL uniqueness enforces shipment/version, fingerprint and one
current result; line identities are unique per reconciliation. Tests use two
real PostgreSQL sessions, distinct backend PIDs, commits and serialization
retries. They cover concurrent reconciliation, conflicting receipt versions and
duplicate receipt applications; previous-phase race tests are retained.

N. Security
-----------

Reuse FBA Operator, Manager and Auditor. Calculated persistent records reject
public create/write/unlink, including superuser public calls and imports.
Private server calculation helpers bypass only those custom immutability guards,
with ordinary ACLs/company checks still effective; no unrestricted sudo or client
context flags are used. Context default_* values are stripped during internal
creation. Manager decisions and verification check groups on the server.

Global ir.access domains check allowed company and shipment parent access for
every new persistent/transient model; transients additionally require ownership.
Child records cannot escape shipment scope. Auditors read authorized history and
may use their own comparison wizard, but cannot run calculation/review/status
changes. Reporting respects these same rules. Lifecycle and review pointers are
protected shipment/header fields. No calculated child or review mutation route
is exposed through RPC. JSON contract retrieval revalidates the exact version.

O. Operational UI/reporting
--------------------------

Operations gains Reconciliations. Investigations gains Shortage Review.
Reporting gains Shortage Analysis. Shipment summary and smart buttons open
current results, current shortages and history. Reconciliation pages show all
SKUs, shortages, overages, unreported SKUs, source facts and review history.
Text classification/availability accompanies list decorations. The review desk
shows dates, seller, marketplace, owner, coverage, quantities, exposure,
readiness and review age. Current observations are selected by default; history
is explicit. Native list/pivot/graph views expose additive known quantities and
company-separated money. Percentages/unit costs have no default sum aggregator.
Comparison accepts two compatible versions, shows source/coverage/status changes
and uses null/Unknown rather than a numeric reduction when observations vanish.

P-U. Verification and evidence
-----------------------------

Authoritative executed counts, process commands, return codes, earlier failed
attempts, test method categories, browser evidence and limitations are generated
from actual logs in .test/phase3_verification_summary.json and
.test/PHASE3_HANDOVER.txt. Mandatory T01-T80 mappings, with actual test method and
line references, are in .test/phase3_traceability.json. These are requirement
mappings; several related requirements are verified by one test method.

Python syntax, XML and manifest validation: .test/phase3_static_validation.json.
Fresh installation: .test/phase3_final_install.log and its process JSON.
Phase 2 upgrade: .test/phase3_phase2_upgrade.log, before/after source snapshots,
and .test/phase3_upgrade_preservation.json, comparing every pre-existing column
of every old business row and attachment. Phase 1/2/3 integration logs and actual
Edge browser workflows are retained. Test databases use gt_fba_p01_* names only.
Normal stock, carton, source attachments and accounting absence are asserted.
No production database was targeted and no UI evidence is assumed from XML alone.

V. Synthetic demonstration
--------------------------

Every scenario uses FBA-DEMO-001 in isolated transactional fixtures:
A: receiving, 500 dispatched, 450 received/matched, shortage 50, exposure USD 380.
B: verified Closed, 470 received/matched, shortage 30, exposure USD 230,
   coverage 100%, matched dispatch 94%, known shortage 6%; manager review ready.
C: 500 received, matched 490, shortage 10, overage 10, exposure USD 50; mixed.
D: known received 325, shortage 25, unreported dispatch 150, exposure USD 170
   partial, unit coverage 70%; SKU-003 remains Unknown and readiness blocked.
E: explicit zero SKU-003, received 350, shortage 150, exposure USD 1800; complete.
F: received 510, matched 500, overage/unexpected 10 (not 20), shortage/exposure 0.
G: changing product cost preserves old frozen unit costs and both exposures.
H: the same receipt moves from verified Receiving to verified Closed via a new
   status observation/result; provisional history and pending fresh review remain.
Assertions are in tests/test_reconciliation_demo.py; executed scenarios are
identified in acceptance logs and .test/phase3_demo_results.json.

W. Limits and remaining risks
----------------------------

Only synthetic reports were available; no live Amazon profile, API, scraping,
policy verification or reimbursement eligibility is claimed. Manager provenance
is a documented internal assertion, not automated Amazon authentication.
Legacy snapshots lacking product descriptions display their immutable Merchant
SKU rather than looking up a new current description. Existing Phase 2 effective
snapshots can be reconciled explicitly with Reconcile Current Receipt; upgrade
does not silently backfill or rewrite historical analytical observations.
A previous readiness label remains on its historical record for audit; only
validation of the exact current reviewed version may authorize Phase 4 work.
Browser coverage exercises selected real workflows, not exhaustive device,
browser, accessibility or production-load certification. Standard optional
markdown2 warnings, if logged by Odoo mail, are environmental and unrelated.
The app remains a focused Phase 3 MVP, not a complete publishable product.

X. Phase 4 contract
-------------------

shipment.current_investigation_ready() returns the current exact reviewed
reconciliation contract. reconciliation.investigation_contract() validates and
retrieves a specified record. reconciliation.validate_investigation_ready() is
the explicit validation service. Phase 4 must call it inside the transaction
where it uses the result, and preserve the returned IDs/version, never select a
superseded record's old readiness label. The service locks the shipment and
rejects stale pointers/status/review, incomplete coverage, unresolved source
identities, missing verified costs, no known shortage and inconsistent scope.

The payload exposes company/currency, seller, marketplace, shipment/Amazon ID,
frozen JSON/fingerprint, receipt, exact reconciliation/version/reviewed version,
status observation/provenance/date, report timestamp, coverage/readiness,
shortage identity/product/quantity/cost/exposure, source receipt rows, per-SKU
source stock transfers, related dispatch cartons, notes and review owner/user/time.
Frozen JSON also preserves original transfer and carton contents. Carton links
show dispatch traceability; they do not attribute missing units to a carton.
No claim, evidence approval, deadline or Amazon eligibility service is included.

Y. Phase 5 contract
-------------------

comparison(previous_id) retains quantity/exposure/coverage/status changes by
canonical identity and nullable knowledge. Original reviewed shortages remain
in historical rows; current observed shortages are separate. A later receipt
increase is not a verified recovery transaction. Phase 5 must separately model
approved claim quantities, verified inventory recovery, cash reimbursement and
reversals, and prevent counting the same units both as later Amazon receipts
and already reimbursed/recovered units. Phase 3 creates no recovery transactions,
deducts no hypothetical reimbursement, and remains independent of accounting.

Z. Evidence location
--------------------

All execution artifacts are under this addon's .test/ directory. Primary entry
points: PHASE3_HANDOVER.txt, phase3_verification_summary.json,
phase3_traceability.json, phase3_static_validation.json,
phase3_upgrade_preservation.json, phase3_demo_results.json and process/log pairs.
Read the generated handover for the final phase decision after verification.
