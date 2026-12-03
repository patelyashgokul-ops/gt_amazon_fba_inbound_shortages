# Release notes — 20.0.6.0.0

Final release-candidate preparation follows the existing 20.0.1.0.0 through
20.0.5.0.0 phase versions. The version retains that progression rather than
decreasing to 20.0.1.0.0. No new commercial business scope is introduced.

Includes dispatch snapshots, carton contents, cumulative receipt import,
reconciliation/investigation, policy-scoped internal claims/evidence approval,
PDF/ZIP exports, manual external cases, physical/cash recovery, reversals,
resolution, dashboard and native analysis views. Customer guides and final
release verification have been added. Unused production imports were removed.
Manual receipt timestamp labels/help now explain Odoo user-timezone input and
UTC storage instead of incorrectly labeling the localized form input as UTC.
An uninstall hook removes dynamically created company recovery sequences that
standard XML cleanup did not own. Used demo products are detached from module
ownership during uninstall to preserve standard stock history on repeated
uninstall/reinstall cycles. Test artifact directories are created by the
shipped test infrastructure when absent. Demo and template files are synthetic.

Release status: **candidate; not approved for publication**. The exact approved
publisher listing design and authentic Amazon receipt-profile qualification are
not supplied. The provisional listing must not be represented as approved.
Only generic normalized CSV/TSV receipt compatibility is claimed. The separate
QA release report records actual final test results and artifact checksums;
previous phase handovers alone do not establish final publication readiness.

Windows file storage now has an addon inheritance extension for read-only
cleanup and interrupted/orphaned GC files, with referenced bytes and permissions
preserved. The test-only permission workaround has been removed.
Customer form fixes expose explicit frozen SKU alias selection, retain its
source row when saving, permit guarded inline claim/checklist edits, and show
searchable shipment/SKU references in relational selections.
Reversal selectors now restrict original lines to the selected original
transaction. Controlled administrative/full recovery closure now sets the
internal claim Resolved; subsequent verified reversals reopen internal review
without changing the original submitted facts or manually recorded Amazon status.
Database-backed compiled assets also exposed an upstream redirect
problem, so database storage is not advertised as a workaround. Existing
immutable evidence requires a separately qualified storage migration.

No live Amazon API, automated claims, inventory/accounting postings or guaranteed
reimbursement. No universal verified Amazon policy default. Configure and verify
the applicable policy and real source data before operational use. Performance
evidence is specific to its recorded synthetic dataset, not a throughput promise.
