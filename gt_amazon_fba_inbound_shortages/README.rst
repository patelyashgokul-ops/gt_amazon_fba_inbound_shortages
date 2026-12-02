Amazon FBA Inbound Shortages
========================================

Golok Technology | Odoo 20 Community | OPL-1 | USD 149
Support and demo scheduling: patelyash.gokul@gmail.com

Phase 1 records what was actually dispatched to Amazon. Phase 2 imports private,
versioned cumulative receipt observations; see PHASE2.rst for setup, supported
formats, security, coverage and the Phase 3 read service. Shortage calculations,
claims and recovery remain reserved for later phases.

Setup
-----

Assign FBA Operator, FBA Manager or FBA Auditor in user access settings.
Permissions are additive: an auditor who also holds an operator or manager
role has that role's permissions. Use an auditor-only user for read-only audit.

A manager creates a seller account for each company/marketplace and exact SKU
mappings. Products may be shared between companies; company-specific products
must match the account company. Identifiers retain case and leading zeros.
Referenced identities cannot be rewritten; archive obsolete mappings instead.

For stock dispatch, configure the account's final outgoing operation type and
FBA destination boundary (customer or transit location). The operation must
belong to the shipment warehouse. Product inventory units must be Units.
Pick/pack intermediate operations and return transfers are not eligible.

Dispatch workflow
-----------------

1. Create a draft shipment and select its source mode.
2. For Odoo stock, select completed transfers on Dispatch Sources and run
   Generate from completed transfers. This reserves each transfer exclusively
   for the shipment. The application never validates or changes stock moves.
   Products with several active FNSKU mappings require correction before
   automatic stock line generation; no product-only guess is made.
3. For an external/3PL shipment, document source explanation, external dispatch
   reference and private supporting evidence reference. Add declared SKU lines.
   These quantities are explicitly external declarations, not validated stock.
4. Record cartons and contents. Each SKU's packed total must match dispatched
   units at freeze. Zero weight/dimensions means not recorded; recorded
   dimensions must supply all three positive measurements.
5. Use Review cost on each line to open the cost review form. A manager must
   document and approve either an estimated standard product cost or a verified
   alternative in company currency. A verified zero is permitted only through
   the documented alternative. These costs are not reimbursement entitlements.
6. Managers review external provenance and any planned/actual differences.
   Every nonzero planning difference requires review in this phase.
7. Prepare dispatch, then a manager freezes it. If preparation needs correction,
   a manager can reopen only an unfrozen prepared shipment. This clears external
   and planning approvals and records the state change in chatter.

Frozen shipment lines, carton contents, source allocations, captured costs and
dispatch identifiers cannot be edited or deleted. Frozen shipments cannot be
cancelled or reopened. Amazon receiving status, verified delivery date and
internal notes remain separately recordable; they never change stock quantities.

Snapshot contract
-----------------

shipment.snapshot is a versioned JSON object (schema_version=1).
shipment.fingerprint is SHA-256 of canonical, sorted JSON.
The snapshot records seller and marketplace identity, quantities, exact SKU
identifiers, cartons, source references, approved cost basis, pinned currency,
freeze user and freeze time. Later phases must read this baseline and store
new receipt or reconciliation records independently. Never rewrite this snapshot.

Demonstration and testing
-------------------------

Demo XML is opt-in through Odoo's demo loader. Its separate USD company contains
the explicitly synthetic external shipment FBA-DEMO-001: 500 units, four cartons,
USD 4000 estimated dispatch cost. It is left in draft and requires real manager
reviews before freeze. No customer production records are created by normal
installation. There are no Amazon credentials, receipts or shortages in the demo.

Odoo-discovered tests and reusable factories are under tests/. Development
runners, source verification, requirements traceability, logs and the Phase 1
handover are preserved under .test/. The runner accepts only dedicated database
names beginning ``gt_fba_p01_``. Real concurrency tests use independent committed
synthetic fixtures, so always run them on disposable test databases.

Phase 3 reconciliation
----------------------
See PHASE3.rst for deterministic SKU reconciliation, unknown receipt coverage,
frozen-cost exposure, versioned status and investigation reviews, operational
views, and the Phase 4/5 integration contracts. Execution evidence is in .test/.
