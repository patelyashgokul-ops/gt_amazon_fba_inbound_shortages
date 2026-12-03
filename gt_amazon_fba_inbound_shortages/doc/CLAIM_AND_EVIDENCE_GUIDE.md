# Claims, policy and evidence

Prepare one consolidated claim from the shipment's current reviewed shortage
scope. Proposed/approved units cannot exceed reviewed shortages. Document
excluded quantities. Receiving-in-progress or incomplete observations are not
automatically verified loss.
Assign an authorized FBA Manager on the claim before Submit for Review.

Managers must verify the current applicable Seller Central policy, source,
effective period, marketplace, claim category, eligibility conditions, date
anchor, calendar rules and evidence requirements. The system supplies no
verified Amazon policy default. Unknown policy/anchor or an invalid submission
window blocks approval. A calculated window alone does not establish eligibility.
Both a source URL and a documented source reference, plus evidence requirements,
are required before Verify Documented Policy. Do not use a synthetic QA policy
for a real claim. Shipment and claim selectors accept the Amazon shipment ID
as well as the internal reference.

Upload authentic invoices/ownership proof, packing list, tracking, delivery,
receipt report and other documents required by the selected policy. Requirements
are scoped and configurable; there is no universal checklist. Keep original
source bytes and provenance. Supported types are passive PDF, PNG, JPEG and
UTF-8 CSV/TSV/TXT. Invalid signatures, script-like text, empty, oversized and
unsafe-name files are rejected. There is no malware scanner; use your normal
document security controls.

Documents begin pending. Explicitly authorize external sharing. A manager
verifies each original document and its relevance to the applicable checklist
scope. Confidential/internal-only evidence cannot enter an external package.
In a preparation claim, link verified documents in Evidence Checklist and use
Verify Scope for each mandatory row. Edit the existing Shortage Lines to set
reviewed approved/excluded quantities, then save before submitting for review.
These inline edits retain the same role, quantity and history protections as
the corresponding child records. Approved records require the controlled
correction workflow; submitted history cannot be edited.
Supersede documents through replacement records; approved evidence stays
immutable and retains SHA-256 checksums.

Submit for internal review and obtain manager approval. Where seller settings
prohibit self-review, a different manager must verify/post. Approval freezes
revision quantities, costs, policy, source facts and evidence references. New
receipt/reconciliation or material evidence facts require renewed review;
stale approval cannot authorize a current submission.

Generate the PDF and evidence ZIP. The ZIP contains an internal summary PDF,
shortage CSV, checklist CSV, original documents, JSON manifest, README and
`09_SHA256SUMS.txt`. Summary CSV cells are protected against spreadsheet formula
execution; original evidence bytes remain unchanged. Verify checksums and review
sharing scope before submitting. This convenience ZIP is not a verified Amazon
required or accepted upload format.

Submit manually using Amazon's applicable Seller Central workflow. Then record
the actual case reference, date, package revision and provenance. Internal
approval is not Amazon approval. Responses and additional-evidence requests
stay in the same case with historical revisions retained. Follow-up activities
are internal reminders. Historical submitted exports remain separately available.
No reimbursement is guaranteed.
