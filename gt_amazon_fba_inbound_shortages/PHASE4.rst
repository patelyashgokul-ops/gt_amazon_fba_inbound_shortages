Phase 4 — shipment claim investigations
=======================================

This phase adds a consolidated internal claim preparation case, document review,
marketplace policy verification, immutable approval revisions, real QWeb PDF
summaries, evidence ZIP packages and manual external case tracking. It performs
no Amazon requests, recovery allocation, stock adjustment or accounting posting.

The execution-specific handover is ``.test/PHASE4_HANDOVER.txt``. Its test counts,
artifact hashes, commands and phase decision are generated from actual evidence.
The requirements map is ``.test/phase4_traceability.json``.

Architecture and controlled services
-----------------------------------

``models/claim.py`` owns preparation, review, internal approval, refresh,
consolidation, source-change integration, activities and the Phase 5 contract.
``models/claim_policy.py`` owns policy selection, immutable verified policy
revisions and configurable deployment limits. ``models/claim_evidence.py`` owns
file validation, authorization, document versions, scoped checklist review and
attachment immutability. ``models/claim_export.py`` owns reports, frozen manifest
packages, exact stored export hashes and authorized historical download.
``models/claim_wizard.py`` records documented decisions and manual external
observations. ``models/claim_tools.py`` contains bounded file, serialization,
date, path and CSV helpers. All services remain inside this addon.

Persistent models are gt.fba.claim, gt.fba.claim.line, gt.fba.evidence,
gt.fba.evidence.checklist, gt.fba.policy, gt.fba.policy.requirement,
gt.fba.claim.revision, gt.fba.claim.event and gt.fba.claim.export.
gt.fba.claim.wizard is a company-scoped, creator-scoped TransientModel.

Constraints enforce one claim per company, seller and Amazon shipment; one claim
reference per company; one active external case reference per company, seller
and marketplace; one line per canonical SKU identity; one numbered approval
revision per case; and one active checklist requirement per policy/scope/target.
Verified active policies cannot overlap within the same scope. Company and
related-parent constraints apply in addition to the global access domains.

Quantity preparation uses nonnegative whole units. Proposed quantities cannot
exceed the applicable known shortage; approved quantities cannot exceed proposed
quantities; approved plus excluded units cannot exceed the shortage. Approval
requires an explicit approved/excluded decision for every applicable unit. Exclusions
require reasons. Unit costs and original observation facts cannot be changed by
ordinary ORM writes. Estimated claim cost basis is the sum of company-currency
rounded approved quantity times frozen unit cost for each distinct identity.
It is an internal inventory cost estimate, never a receivable or reimbursement.

Preparation locks the shipment, validates the frozen dispatch and exact current
Phase 3 manager-reviewed reconciliation, then returns the existing consolidated
case or creates its source snapshots and known shortage lines. Unknown receipt,
unexpected inventory and overage identities cannot become positive shortage
claim lines. Sequence selection uses the claim company context; Odoo supports
company-specific sequence overrides and the supplied shared default remains
globally sequential. No receipt import or reconciliation creates a claim itself.

Security and attachment retention
---------------------------------

The implementation uses this installed Odoo 20 build's unified ``ir.access``
grants and global company/parent domains, rather than obsolete ACL schemas.
Operators prepare cases, upload pending documents and request review. Managers
verify evidence and policies, approve revisions, export current packages and
record external submissions. Auditors can read authorized history and download
already stored packages; they cannot create persistent export records.

Public workflow methods check permissions and allowed companies server-side.
Source references, lifecycle fields, case identifiers, verification facts,
revision creation, export records and audit events reject ordinary direct ORM
mutation. Private service methods are not RPC entry points. No client context
flag authorizes protected business changes. No unrestricted sudo is used.

Evidence uploads accept PDF, PNG, JPEG, UTF-8 CSV/TSV and plain text. File bytes,
signatures, image validity, text content and decoded sizes are checked; empty,
active PDF, HTML/script, executable, archive, invalid-signature and unsafe-path
uploads are rejected. The initial limits are 20 MB per file, 200 evidence files
and 100 MB uncompressed/generated package content. Seller-account configuration
may reduce these within the enforced safe ceilings. There is no malware scanner.

Existing authorized private source attachments can be copied through the
documented linking service. Both the source record and attachment must be
readable and company-compatible. The copy keeps the original bytes and records
its source provenance, starts pending, and requires separate external-sharing
authorization. The original source is not reassigned or modified.

Evidence and export attachments are private, cannot receive sharing tokens,
cannot be reassigned, and cannot be edited or deleted once linked. Core binary
download authorization also checks their parent records. SHA-256 is checked
before review/export and historical package download. An integrity failure blocks
export and retains a failed export/audit record through an actionable error
notification. It never creates a successful package record.

Retention is indefinite in Phase 4: claims, original evidence, approved revisions,
events and stored packages cannot be deleted through ordinary business actions.
This preserves submitted packages. Deployment administrators remain responsible
for database/filestore backup, capacity, privacy retention obligations and a future
explicit archival policy; this MVP performs no automatic evidence purging.

Policy and deadline conventions
-------------------------------

No Amazon submission period or universal evidence checklist is shipped.
No synthetic policy is installed as a real Amazon default. Automated fixtures
are explicitly marked SYNTHETIC TEST and use example.invalid provenance URLs.

Policy selection is company, marketplace, category and claim-creation-date scoped.
A seller-specific applicable policy takes precedence over marketplace-wide policy.
Equally applicable alternatives cause an error. Verification preserves an exact
policy revision, official-source reference, reviewer and verification time.
Verified policy facts and requirements cannot be overwritten; archive the old
policy, configure a new revision and explicitly recalculate a draft case.
Approved revision policy/deadline snapshots remain unchanged.

Supported policy boundaries are marketplace-local calendar dates, using an IANA
timezone, calendar-day or calendar-month offsets and explicit inclusive/exclusive
boundaries. Month offsets clamp to the destination month end. Leap years and
timezone day boundaries are tested. Timestamp-specific policy boundaries are
not offered as a configuration option; a policy requiring intraday cutoffs needs
an extension and must not be represented as verified by approximating a date.

A manager explicitly verifies the policy's actual anchor and provenance. Missing
anchors never fall back to today's date; future anchors and invalid windows are
rejected. A dispatch anchor must match the frozen actual dispatch date. Delivery
is presented as verified in an approved report only when the explicitly verified
policy anchor is the delivery date. Missing/unverified policy, missing anchor,
early, open, approaching, deadline-today, passed, submitted and not-applicable
statuses remain distinct. Unknown deadline flags never establish eligibility.

The official US Seller Central pages checked during development were:

* https://sellercentral.amazon.com/help/hub/reference/external/GEYPWTSQRTXXXMVB
* https://sellercentral.amazon.com/gp/help/external/G201214140

Direct retrieval on 2026-12-02 returned a sign-in/JavaScript shell. Search snippets
and official forum material showed differing windows; these are not a sufficient
basis for verifying a seller-specific current policy. No actual marketplace
policy was marked verified or installed from that search. The seller's manager
must obtain and document the applicable official account/marketplace policy.

The daily cron processes a bounded batch of 100, with a server maximum of 500,
using company-aware record access. It creates distinct verification activities
for unknown deadlines and idempotent dated reminder activities for verified
deadlines. Default 15/7/3/1/0-day thresholds are internal reminders only. Obsolete
deadline reminders are completed with feedback; submission/cancellation closes
obsolete reminders. Follow-up dates are separate from policy submission dates.
The initial cron is active on a fresh install. Existing administrator cron
settings are retained by noupdate; an earlier development database may still
have it disabled. Batch exceptions propagate and do not report false success.

Evidence, approval and external cases
-------------------------------------

Requirements come from the exact selected policy revision, expanded by claim,
shipment, canonical SKU identity or carton. Managers separately confirm evidence
authenticity review and relevance to each scope. Category alone cannot satisfy
an unrelated requirement. Optional documents do not increase mandatory readiness.
Verified mandatory requirements divided by applicable mandatory requirements
produces completion; no verified policy means no false 100% readiness.
Rejected, superseded and merely uploaded documents do not count as verified.

An internal exception requires a verified policy explicitly permitting the
alternative and its reference, manager identity and reason. It cannot waive a
mandatory external requirement just because a manager prefers to proceed.

Review submission requires a current exact source, investigation notes, positive
proposal, verified open window, complete mandatory evidence and valid checksums.
Manager approval repeats those validations and freezes exact source references,
SKU quantities, product text, frozen costs, company currency, policy, deadline,
checklist reviews, authorized evidence metadata and checksums. Deterministic JSON
serialization produces the revision SHA-256 fingerprint. Repeated/concurrent
approval cannot create duplicate numbered revisions.

A new effective reconciliation flags source changes. Unsubmitted approval is
withdrawn and preserved; a controlled refresh clamps proposals, retains original
observation/exclusion history where applicable, clears approved quantities and
requires policy/evidence/source review. Human-readable source changes and
structured comparison history remain available. If shortage disappears,
submission is blocked and documented manager cancellation remains available.

Submitted quantities and the original submitted revision are never refreshed.
New observations set a material-change flag and create a review activity under
the same case. Closed/cancelled cases retain history without automatic reopening.
Reopening a rejected/closed external case requires documented manager review,
verified policy and verified supporting correspondence.

External submission records require a manager, exact approved revision, exact
case identifier, actual non-future date and provenance. Ordinary submission
dates must fit the verified window. An explicit historical outside-window
recording requires verified correspondence and manager documentation; it does
not assert timeliness. Leading zeros remain intact. Identifier corrections keep
previous/new values, actor, date and reason in immutable events. Saving a case
identifier is not proof of Amazon acceptance.

External decisions require verified correspondence and manager authority.
Additional-document requests create a scoped requirement, responsible owner and
follow-up activity. A genuinely verified response deadline can be recorded with
its source separately. New verified supplemental evidence can receive a separate
immutable revision and convenience package under the existing external case.
The original submitted revision remains the historical shortage baseline;
recording supplemental delivery does not resubmit or overwrite that baseline.
Amazon-reported approval/rejection remains distinct from internal approval,
resolution, cash receipt and physical recovery. Phase 4 creates no recovery ledger.

Reports and export packages
---------------------------

Approved QWeb PDFs use immutable revision facts. Draft reports prominently state
DRAFT — NOT APPROVED FOR SUBMISSION. Historical withdrawn/submitted reports carry
explicit status labels; historical stored exports remain distinguishable in
export history. The custom report layout has inline styling and data-URI company
logos, avoiding arbitrary user-supplied remote/local resources. All untrusted
text uses escaped QWeb output. The installed wkhtmltopdf backend is used through
Odoo report APIs with actual PDF verification; HTML is never renamed as a PDF.

ZIPs contain the real PDF, protected diagnostic CSVs, only explicitly authorized
verified evidence, a frozen-source manifest, SHA256SUMS and README. Original
supporting documents retain their bytes. Evidence IDs make filenames collision
safe. Member names have no absolute paths, drive names or traversal components.
Generated CSVs neutralize spreadsheet formula prefixes; uploaded CSV evidence is
preserved separately. Checksum manifests exclude themselves to avoid recursion.
No chatter-wide attachment collection occurs. Confidential/unshared files are
excluded. Limit failures are explicit; no document is silently omitted.

Successful export records retain the exact downloaded bytes and package SHA-256.
Repeated exports of the same current approved revision reuse their stored binary
after integrity validation. Byte-identical regeneration is not promised because
PDF generation and archive metadata contain timestamps. No missing supplier,
carrier or Amazon document is generated. The ZIP is a convenience format, not a
verified official Amazon upload requirement.

Phase 5 integration contract
-----------------------------

``claim.recovery_contract()`` checks authorized access and returns company,
seller, marketplace, shipment, claim/case identifiers, submitted revision and its
frozen SKU snapshot, current reconciliation/known shortages, effective receipt,
historical receipt references, external status, material-change flag and audit
event references. Events retain source comparisons, amendments, manually
observed external decisions and their evidence provenance.

Phase 5 MUST use ``submitted_revision_id`` as its historical baseline, even when
``revision_id`` points to a supplemental approval. Each line includes canonical
identity, original observation, applicable current shortage at approval, proposal,
internal approval, frozen unit cost and estimated cost basis. Actual submission
is represented by the submitted revision and submission event, not by proposal
or internal approval alone. Current receipt observations are separate and must
never silently reduce submitted quantities. Amazon-reported approval evidence
does not supply a cash/inventory allocation or a verified per-SKU approved
quantity unless separately evidenced; do not infer one from status alone.

Physical recovery, cash reimbursement, reversed reimbursement and remaining
unresolved allocations are intentionally absent. Phase 5 must explicitly allocate
those against the submitted identity baseline and receipt/source-change history
to prevent double counting. This phase implements no allocation ledger.

Verification scope and exclusions
---------------------------------

All fixtures and generated sample evidence are synthetic. Test databases use
the established gt_fba_p01_* safety prefix. Actual transactional races use
independent PostgreSQL sessions, commits and serialization retries. The browser
test uses real Edge headless and native Odoo forms. Binary HTTP tests verify
authorized downloads and unauthorized 404 responses.

The machine handover inventories actual passed/failed/unexecuted results,
installation/upgrade outcomes, sample PDF/ZIP locations, exact hashes and visual
inspection evidence. Earlier failed development runs are retained rather than
presented as passes. A final phase decision requires successful required checks.

No SP-API, credentials, scraping, automatic submission/synchronization,
reimbursement guarantee, fabricated external proof, carrier claim automation,
recovery allocation, cash ledger, inventory adjustment, accounting move, credit
note, premium dashboard, Apps Store index.html or customer release ZIP is added.
No core, standard module, vendor or third-party source is modified.
