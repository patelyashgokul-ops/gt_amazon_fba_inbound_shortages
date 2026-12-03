# Configuration

Assign **FBA Operator**, **FBA Manager** or **FBA Auditor** in user access
settings. Roles are additive; use an auditor-only user for read-only audit.
Choose the intended allowed company before configuring records.

Create a seller account with company, seller identifier, marketplace country,
marketplace identifier and marketplace currency. For stock-derived dispatch,
select that company's final outgoing operation and customer/transit destination
at the FBA boundary. Intermediate pick/pack operations and returns are ineligible.
Configure this before dispatch: account identity and routing lock once used.

Map exact Merchant SKU, FNSKU and optional ASIN to each Odoo product. Leading
zeros and case matter. Several FNSKUs for a product are supported as distinct
identities; automatic stock generation requires one unambiguous active mapping
per product. Archive obsolete mappings instead of rewriting referenced identities.
Products must use sellable Units for dispatch; do not guess conversions.

Managers create import profiles under receipt configuration. Default mappings
match the supplied generic templates. A profile is a cumulative shipment/SKU
snapshot, not an inventory-event ledger. Configure exact source headers,
delimiter, encoding, timestamp handling, coverage and provenance.

Marketplace policy configuration requires the applicable seller/marketplace,
policy category, revision, effective dates, official source reference, timezone,
date anchor, earliest/latest offsets, boundary inclusivity and scoped evidence
requirements. Have a manager independently verify the current Seller Central
policy before marking it verified. Keep a dated copy of the source. There is no
universal deadline or verified production policy supplied by this module.
Eligibility conditions beyond date arithmetic must also be checked in Seller
Central. Unverified or missing policy/anchor blocks claim review/submission
approval. Test/demo policy offsets are fictional.

Configure responsibility and follow-up ownership. Review the daily deadline
and recovery review scheduled actions and their execution user/company scope.
Reminders create internal activities; they do not contact Amazon. Ensure the
scheduled user is authorized for each company it must process.

For foreign-currency recovery, maintain dated company rates before posting.
Do not change company currency after freezing financial history without a
separate valuation review.
