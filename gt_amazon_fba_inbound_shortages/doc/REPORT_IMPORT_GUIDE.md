# Receipt report preparation

## Supported scope

**A. Verified native Amazon profiles: none.** No authentic Seller Central
export sample has been qualified for this release candidate.

**B. Golok generic normalized CSV/TSV:** verified with synthetic cumulative
shipment/SKU fixtures. Download CSV/TSV templates from the upload wizard or use
`static/templates/golok_receipt.csv` and `.tsv`. All supplied rows are synthetic.

**C. Customer Amazon-specific profiles:** unverified until the customer checks
the actual report name, marketplace, headers, shipment identifier, identity and
quantity semantics, timestamp and coverage against source documents and tests
representative samples. A profile label is not compatibility evidence.

**D. Inventory ledger/transaction reports:** unsupported. Event receipts,
adjustments, warehouse balances and reimbursements must not be passed off as
cumulative shipment receipts. Do not sum cumulative versions.

Obtain shipment-level received quantities and source timestamps from your
authorized Seller Central shipment/reconciliation workflow or documented export.
Availability and headers differ. Retain the original report or screenshot,
document how each normalized value was obtained and verify the shipment scope.
If a suitable source cannot be obtained, stop and qualify it with support before
adopting this workflow; this addon does not download Amazon data.

## Generic example

```csv
Shipment ID,Merchant SKU,FNSKU,Received Quantity,Report Timestamp
FBA-DEMO-001,SKU-001,FNSKU-001,190,2026-11-01T12:00:00Z
FBA-DEMO-001,SKU-002,FNSKU-002,135,2026-11-01T12:00:00Z
FBA-DEMO-001,SKU-003,FNSKU-003,145,2026-11-01T12:00:00Z
```

This is synthetic demonstration data. Replace all identities, quantities and
timestamps with verified observations. Required default columns are Shipment ID,
Received Quantity and sufficient exact Merchant SKU/FNSKU identity. A timestamp
column or explicitly verified manual as-of time with provenance is required.
Use one shipment scope and one cumulative quantity per exact identity.
Quantities are nonnegative whole sellable units, not money or event deltas.

Use UTF-8 (with or without BOM), or BOM-identified UTF-16. CSV uses commas;
TSV uses tabs. Quoted values are supported. Exact alternative headers can be
mapped in a reusable profile or the upload wizard's JSON mapping field.
Canonical keys include `shipment`, `sku`, `fnsku`, `asin`, `received`, `expected`,
`asof`, `status`, `fc` and `source_id`.

Use strict ISO 8601 with timezone, or a documented format and IANA source
timezone. As-of time means the source observation time, not upload time.
Do not mix incompatible timestamps or shipment IDs.

Manual as-of inputs in Odoo forms use your Odoo user's timezone and are stored
in UTC. Convert the source observation into your user timezone before entering
it manually. A timestamp column with an explicit offset avoids this manual
conversion. Backend integrations use Odoo's UTC datetime convention.

## Coverage and corrections

A missing row means unknown receipt coverage, even in a purported full report.
An explicit zero row records known zero. Partial reports do not establish loss
on unreported identities. Full coverage requires every dispatched identity to
be represented explicitly. Reconciliation compares identities separately.

Preview and validate before applying. Resolve unknown SKU identities through
SKU Exceptions → Propose Identity. Select the verified product and document
the reason. For a genuine alias of a dispatched identity, explicitly select
the frozen alias target from this shipment; a matching product alone is not
proof that two FNSKUs are the same inventory. A manager uses Approve Identity,
then returns to the source import and applies the validated snapshot.
Conflicting SKU/FNSKU and duplicate
cumulative rows require source correction; do not arbitrarily add them.
Duplicate bytes/snapshots cannot produce duplicate receipts. New versions
replace effective observations; history is retained. Older or decreasing
reports require documented manager review, never silent replacement. Applied
sources and receipt history cannot be edited; upload a corrected version.

Invalid files: check encoding, delimiter, exact headers, whole quantities,
shipment scope and timestamp. The parser bounds file size at 10 MB and row
count; split or qualify larger sources without changing cumulative semantics.
