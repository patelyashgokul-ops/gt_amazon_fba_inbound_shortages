# Amazon FBA Inbound Shortages

Golok Technology · Odoo 20 Community only · USD 149 · OPL-1

Reconcile cumulative shipment receipt data against frozen actual dispatch,
investigate SKU shortages, prepare internally approved claim evidence and
track manually recorded inventory and cash recovery.

This distribution is a **release candidate**. Publisher listing design acceptance
and authentic Amazon report qualification remain pending. Consult the release
verification report supplied separately before publication or production use.

Start with [Installation](doc/INSTALLATION.md), [Configuration](doc/CONFIGURATION.md)
and the [User guide](doc/USER_GUIDE.md). Specialized guides cover
[Receipt imports](doc/REPORT_IMPORT_GUIDE.md), [Claims and evidence](doc/CLAIM_AND_EVIDENCE_GUIDE.md),
[Recovery](doc/RECOVERY_GUIDE.md), [Security](doc/SECURITY.md),
[Troubleshooting](doc/TROUBLESHOOTING.md) and [Release notes](doc/RELEASE_NOTES.md).

Only the Golok generic normalized cumulative CSV/TSV format is qualified by
synthetic tests. No native Amazon report profile is currently verified.
Customers must obtain authoritative shipment-level cumulative receipt data,
preserve its original source and normalize it without changing its meaning.
Test representative source files before adopting the workflow.

There is no SP-API connection, Seller Central scraping, automatic submission,
guaranteed reimbursement, automatic stock adjustment, accounting entry or bank
reconciliation. Internal approval is separate from Amazon acceptance. Frozen
cost exposure and unresolved unit cost are analytical measures, not a complete
accounting loss or promised reimbursement.

Support and demonstration requests: patelyash.gokul@gmail.com.
See LICENSE and doc/THIRD_PARTY_NOTICES.md for distribution terms.

The complete development project separately preserves earlier phase contracts,
tests and verification evidence. Current customer guides define product scope.
