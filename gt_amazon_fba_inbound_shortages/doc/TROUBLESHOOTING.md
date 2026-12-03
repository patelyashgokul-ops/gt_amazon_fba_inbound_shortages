# Troubleshooting and support

| Problem | Checks and corrective action |
| --- | --- |
| Installation fails / stock missing | Confirm Odoo 20 Community, stock/mail availability, addons path, full archive extraction and server log. Restart and update the Apps list. |
| Invalid SKU mapping | Match company, seller, exact case/leading zeros and FNSKU. Resolve ambiguous product mappings; archive obsolete mappings. |
| Duplicate shipment | Locate the existing seller/company shipment reference; use its history rather than creating a second case. |
| Ineligible transfer | Select a completed final outgoing operation for the configured warehouse and boundary; exclude pick/pack and returns. |
| Carton mismatch / freeze fails | Match each packed identity to actual dispatch, review costs and planning differences, and verify external provenance where applicable. |
| Unsupported report / missing column | Use the normalized template or a qualified profile; inspect exact headers, delimiter, encoding, cumulative semantics and timestamp. |
| Invalid quantity | Supply nonnegative whole sellable units; no blanks for known zeros, decimal units, event deltas or currency values. |
| Unknown/conflicting SKU | Correct exact authorized mapping and revalidate; do not substitute a similar SKU or offset different identities. |
| Duplicate import | Open the existing import/snapshot. Re-upload only a genuinely new source observation. |
| Partial coverage | Add verified rows for unreported identities or retain partial coverage; missing rows do not establish zero receipts. |
| Stale claim | Review the latest reconciliation, source/evidence changes and renew internal approval. Keep the original submitted baseline intact. |
| Deadline unknown/expired | Verify applicable policy, effective dates, timezone, eligibility and actual anchor; never invent a date to pass validation. |
| Mandatory evidence missing | Upload original documents, authorize sharing, verify document and checklist scope. Optional waivers require documented supported policy. |
| PDF generation fails | Check wkhtmltopdf, report asset/server URL reachability, source integrity and export failure history. |
| ZIP generation fails | Check evidence integrity/sharing scope, filenames, document count and size ceilings. Correct the source; never omit required files silently. |
| Duplicate reimbursement | Find existing company/seller/payment reference. Record supported reversals or corrections rather than duplicate cash. |
| Recovery overlap | Review later receipts and existing allocations; document distinct units or reverse incorrect allocations with evidence. |
| Exchange rate missing | Configure the correct currency's dated rate for the company, then re-review before posting. |
| Access denied / company mismatch | Ask an administrator to check FBA role, additive roles, allowed companies, current company and parent relation access. |
| Dashboard totals differ | Check selected company/seller/date cohort, current reconciliation, effective submitted revision, posted state, reversals and transaction-date cash. Compare each drill-down. |

Support: **patelyash.gokul@gmail.com**. Include module version, Odoo environment,
exact error, reproduction steps, relevant sanitized screenshots and an anonymized
source report sample when applicable. Do not send customer confidential evidence
unnecessarily. Never send passwords or unrestricted Amazon credentials.
