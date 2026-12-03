# Customer workflow

1. Open **Amazon FBA Shortages** from the application menu. Configure the seller account
   and exact SKU mappings with an FBA Manager.
2. Create a shipment with Amazon shipment reference, seller, warehouse, actual
   dispatch date and owner. Select Odoo stock or external/3PL source.
3. For stock, select completed final outgoing transfers and use **Generate from
   completed transfers**. Completed movement quantities are authoritative;
   planned/reserved quantities are not dispatch evidence. Each transfer is
   allocated exclusively. For external dispatch, record the declared quantities,
   external reference, explanation and private source evidence reference.
4. Register cartons, tracking references and per-SKU contents. Packed totals
   must match each dispatched identity. Cartons document dispatch, not the
   location of a loss without corresponding Amazon carton receipt evidence.
5. A manager reviews product cost or a documented alternative in company
   currency, external provenance and planning differences. Prepare dispatch,
   then freeze it. Frozen quantities, packing and costs remain historical facts.
6. Use the receipt import wizard. Download a generic template, prepare cumulative
   data, select the profile, verify source as-of time and coverage, preview,
   validate, correct exceptions and apply. See the report import guide.
7. Open the current reconciliation. Review known shortages, independent overages,
   unexpected receipts and unreported identities. Missing rows mean unknown
   coverage. Receiving-in-progress discrepancies remain provisional. Record a
   verified receiving-status observation and manager investigation review.
8. Prepare the consolidated claim from the current reviewed reconciliation.
   Assign responsibility, document the investigation, proposed quantities and
   exclusions. Configure and verify the applicable policy and actual anchor.
9. Upload authentic supporting evidence, authorize external sharing and obtain
   document and scoped checklist verification. Submit for internal review; a
   manager approves an immutable revision. New source facts can invalidate it.
10. Generate the internal claim PDF and download the evidence ZIP. Review the
    actual files before manually submitting appropriate documents in Seller
    Central. Record the genuine case reference, date and submission provenance.
11. Record Amazon responses, requests and follow-up dates. Later cumulative
    receipts require review; they never automatically create recovery.
12. Prepare inventory found/replacement or cash reimbursement records. Verify
    documents, allocate supported units separately from actual money, then have
    a manager verify and post. Reverse errors with explicit linked transactions.
13. Resolve fully recovered claims or document administrative closure with
    unresolved quantities retained. Conflicts require manager review first.
14. Use the dashboard for the selected company and seller. Click KPI drill-downs
    to review underlying records. Shortage, claim, deadline and recovery menus
    expose native list/pivot/graph analysis where configured.

Dashboard dates select dispatch cohorts for shipment metrics, claim creation
cohorts for claim/lifetime recovery quantities and transaction dates for cash.
These are current cohort measures, not historical balances as of a past date.
Weighted recovery is recovered/submitted units. Never add current shortage
exposure to submitted unresolved exposure as if they were distinct losses.
