Amazon FBA receipt snapshot imports — Phase 2
==========================================

Golok Technology / gt_amazon_fba_inbound_shortages / Odoo 20 Community

Scope and report compatibility
------------------------------

This phase imports cumulative shipment-SKU observations. It never changes
dispatch, cartons, stock, accounting, claims or reimbursement eligibility.
Planned units and frozen actual dispatch remain Phase 1 facts. Received units
are a separate, replaceable observation, not individual receipt transactions.

The supported template is Golok Technology's normalized generic receipt format,
NOT an official Amazon template. All A–F fixtures in .test/fixtures are synthetic.
No real Amazon export samples were supplied. No Amazon-specific file profile is
verified and universal Amazon compatibility is not claimed. Amazon's inbound
API documents shipment item QuantityReceived; that does not establish CSV
headers or prove that an inventory ledger contains cumulative shipment receipts:

https://developer-docs.amazon/sp-api/reference/getShipmentItems
https://developer-docs.amazon/sp-api/lang-it_IT/docs/report-type-values-fba

There is no SP-API integration and no credential requirement. Inventory ledgers,
receipt transactions, adjustments and warehouse-wide or ambiguous quantities
must not be imported using a cumulative profile. Reformat only independently
verified cumulative observations with reliable shipment identity. Configuration
cannot detect a user falsely asserting the business semantics of an arbitrary
source file; the importing user must verify these semantics.

Getting started
---------------

A manager creates a company-scoped Import Profile, optionally restricted to a
seller account and marketplace. The default profile supports comma-separated
generic snapshots. Select tab for TSV. The verification field records the
manager's assertion; only generic synthetic fixtures have been tested here.
Archive a profile instead of deleting referenced history.

From a frozen shipment choose Import Receipt Report. Select the account,
shipment, profile, file and coverage. Download the generic CSV or TSV template
from this dialog. Use an explicit report timestamp column, or enter the verified
as-of time and its source (for example, an export screen). The manual user, UTC
value and provenance are stored. Upload time is recorded separately and is
never used for chronology. Odoo displays datetime fields in the user's timezone;
values are stored internally as UTC.

Preview selects only rows whose shipment ID equals the chosen shipment. The
batch shows every excluded shipment ID and its count. Inspect summary counters,
Receipt Lines, Validation Errors, SKU Exceptions and Coverage. Preview only
parses; Validate resolves identities and identifies blocking errors and warnings.
Neither action activates receipt data. Apply reparses the original attachment,
checks all current authorizations and validation results, then atomically
activates an eligible observation. Invalid sources require a new import.

Column mapping
--------------

Profile configuration uses canonical keys mapped to exact source header text.
The profile's editable JSON text field is server-validated. The upload wizard
can override mappings for a single import without changing the reusable profile.
For example::

  {
    "shipment": "Shipment ID",
    "sku": "Merchant SKU",
    "fnsku": "FNSKU",
    "received": "Received Quantity",
    "asof": "Report Timestamp"
  }

Additional keys: asin, expected, status, fc, source_id. ASIN is supporting
information only. A valid receipt identity needs shipment, Merchant SKU and/or
FNSKU, integer received units, and a verified timestamp. If both identifiers are
provided they must agree. Source columns cannot populate several canonical keys.
Missing optional mapped headers are allowed. Duplicate headers are rejected.

The default timestamp syntax is YYYY-MM-DDTHH:MM:SSZ or an explicit ISO offset.
A profile may specify Python strptime syntax and an IANA timezone. Naive dates
require a source timezone; ambiguous/nonexistent daylight-saving times fail.
Every selected row must describe the same as-of time. A source timestamp and a
manual verification value, when both supplied, must agree. A date-only format
may be configured explicitly; its timezone midnight meaning must be verified.

Limits and parsing
------------------

CSV/TSV parsing uses csv.reader(strict=True), plus lexical quote validation.
UTF-8, UTF-8 BOM and UTF-16 LE/BE with BOM are supported, with CRLF/LF and quoted
commas, tabs, escaped quotes and multiline text. UTF-16 without BOM, UTF-32,
invalid encodings, binary/control data and malformed quoting are rejected.
Delimiter choices are comma, tab, semicolon or pipe. Header row is 1–20.

Maximum raw upload: 10 MiB (10,485,760 bytes), also bounded in encoded base64
length and after conversion to UTF-8. Maximum data rows: 100,000 across ALL
shipments. Maximum columns: 100. Maximum field: 4,096 characters. Stored row
errors: 2,000 characters; batch warning summary: first 100 warnings. Quantities
must be ASCII digits, 0–1,000,000,000, with no sign, separators, fraction,
scientific notation, NaN or infinity. Identifiers remain case-sensitive strings
with leading zeroes; only surrounding whitespace is trimmed. Parsing never
evaluates formulas, scripts or expressions. There is no diagnostic CSV export.

The parser holds bounded source and normalized rows in memory and the ORM
stores selected rows. The 100,000-row ceiling is a safety limit, not a throughput
guarantee. Production capacity sizing and load benchmarking remain deployment
work. Smaller shipment-specific files are preferable for interactive use.

Identity review
---------------

Matching first uses immutable frozen shipment SKU identities. Compatible exact
Merchant SKU + FNSKU, unique exact FNSKU, then unique exact Merchant SKU are
supported. No ASIN-only or fuzzy matches occur. Archived master mappings cannot
change historical identities. The Phase 1 account-scoped lookup service is used
for identities absent from the frozen dispatch. Cross-account mappings cannot
match. A secondary identifier conflicting with the frozen identity blocks.

Operators propose a scoped product and reason from an exception row. Managers
approve or reject, with user/date, original identifiers, source digest and
previous/resulting mapping references retained. Approval is scoped to the source
row and does not silently rewrite master mappings or frozen dispatch. A proposal
to a product with several possible frozen SKU lines remains blocked. Conflicting
identifiers require a corrected source report. A verified unexpected product
can remain as an explicitly unexpected receipt without a dispatched line.

Snapshots, idempotency and chronology
-----------------------------------

A shipment has one effective applied observation. Applying a later observation
supersedes the old batch but preserves its original file, rows, profile revision
and audit fields. Units are replaced, never summed across observations. Raw
SHA-256 records file identity. The canonical structured JSON fingerprint includes
company, seller, shipment, as-of time, coverage, cumulative semantics and sorted
canonical identities, quantities and reported status/fulfillment-center values.
Whitespace and row ordering do not produce another effective receipt. A newer
as-of time with identical units is a legitimate newer observation.

Same-time identical observations return the existing import reference. Older
observations remain ready/history but cannot activate. Same-time conflicting
observations and newer decreasing reported quantities require a manager reason
and the explicit Approve and Apply Reviewed Report action. Review is recorded
against the replaced effective snapshot. Decreases compare identities reported
in both observations; omitted identities remain unknown and are never interpreted
as decreases to zero. No unsupported row aggregation is performed: repeated
cumulative canonical identities block even when values look identical.

Application locks the shipment FOR UPDATE, fences its row version, locks and
refreshes the batch, reparses and validates, rechecks chronology and duplicates,
allocates the next version and activates atomically inside a savepoint. A partial
unique index allows one applied observation; two other unique indexes protect
applied version allocation and canonical payloads. Odoo's REPEATABLE READ
serialization failures require a transaction retry, as its HTTP dispatcher
provides; external custom jobs must use equivalent transaction retry handling.
The automated races use distinct real PostgreSQL sessions and actual commits.

Coverage and imported status
---------------------------

Full snapshots are complete only when every frozen SKU identity is represented.
Otherwise their coverage is explicitly incomplete, with omitted identities
recorded as unreported/quantity null. Partial snapshots are always incomplete.
They can be the current observation, retaining the last historically complete
snapshot separately. No quantities from different dates are silently merged.
Explicit source zeroes are retained as zero and distinguished from missing data.

Raw shipment status and report time are stored per source row. Recognized status
values are normalized; unknown status values remain unknown with a warning.
Imported status never changes manually maintained shipment status, dispatch state,
loss classification, claim eligibility or accounting.

Security and history
--------------------

Operator: upload/preview/validate/apply ordinary observations and propose identity
resolutions. Manager: profile maintenance, identity approval, conflict/decrease
review and rejection. Auditor: read-only batch/line/profile/resolution history.
Upload transients are restricted to their creator and company. Persistent imports
and children use company isolation plus Odoo 20 parent shipment access domains.
Every action checks groups and record access server-side; client context flags
cannot authorize protected writes. Protected creation defaults are discarded.

Original attachments remain private and company-bound. Their access follows
the batch and parent shipment. Source attachments cannot be changed, reassigned
or deleted even before application. Applied batch attachments are immutable.
Applied/superseded reports and imported rows cannot be edited or deleted through
ordinary ORM methods. Private internal workflow helpers are not RPC endpoints.
No unrestricted sudo is used by the receipt implementation.

Phase 3 read service
--------------------

Call shipment.receipt_snapshot() for the current observation,
shipment.receipt_snapshot(complete=True) for the last historically complete
observation, or shipment.receipt_snapshot(import_id=ID) for applied history.
Company and record permissions apply, including the requested historical import.
Passing another shipment's import or an unapplied batch raises AccessError.

Top level: shipment_id, import_id, version, asof (UTC), coverage and rows.
Each reported row contains canonical identity, shipment_line_id (null for
unexpected receipts), product_id, merchant_sku, fnsku, received_qty,
explicit_zero, unreported, unexpected, mapping_status, source_line_ids,
raw_status, normalized_status and status_asof. Unreported frozen identities
have received_qty=null, explicit_zero=false and source_line_ids=[]. No snapshot
returns coverage=unavailable and unreported rows for the dispatch identities.
Rows are deterministically sorted by canonical identity. This service performs
no shortage, overage, financial or eligibility calculations.

Evidence and validation
-----------------------

See .test/PHASE2_HANDOVER.txt and .test/phase2_traceability.json for actual
execution results, all mandatory requirements, known limits and evidence paths.
The existing Phase 1 runner, fixtures, database isolation guards and tests are
reused. Source-discovered tests remain in tests/. Runtime data, scripts, logs
and synthetic report fixtures remain in .test/. No release ZIP or Apps Store
index is generated by this phase.
