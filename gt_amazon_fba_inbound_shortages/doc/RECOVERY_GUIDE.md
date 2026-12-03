# Recovery and reversals

Recovery is an internal analytical ledger. It does not create stock moves,
inventory adjustments, accounting entries or bank reconciliations.

Start from an externally submitted claim revision. Record **Inventory Found**
or **Inventory Replacement** with exact identities, positive supported units,
date, source reference and verified evidence. Later cumulative receipts create
review candidates, not automatic physical recovery. Repeated receipt versions
must not be summed. Manager review establishes the source and distinct units.

For **Cash Reimbursement**, record actual amount, original currency, transaction
date, external payment reference and source evidence. Allocate only independently
documented reimbursed units. Money divided by cost is not proof of unit quantity.
Cash with unknown units remains unallocated and does not reduce unresolved units.
Later controlled allocations require review and preserve the original payment.

Operators prepare and submit; authorized managers verify and post. Company/seller
payment identity prevents duplicate reimbursement across claims. Ambiguous shared
payments spanning claims are rejected; this release has no shared-payment pool.
Physical and reimbursed units cannot overlap or exceed effective submitted SKU
ceilings. Cash header money is counted once, separately from allocated line
money and frozen recovered-unit cost equivalent.

Foreign currency requires a dated company rate. Posting freezes the original
amount, rate/source and company amount. Subsequent rate changes do not revalue
history. A reversal has its own date/rate, with the supported original-payment
currency basis. Different currencies must not be silently combined.

Correct posted records using manager-authorized linked reversal transactions
with evidence, reason, units and money supported separately. Multiple partial
reversals respect the remaining original allocation and amount. Original posted
history remains intact. Money-only clawbacks do not fabricate reversed units.
Reversing a closed claim requires renewed resolution review.

Receipt increases against cash allocations can create overlap conflicts.
Managers must document why units are distinct, correct errors with reversals or
review the effective submitted scope. Changed allocations invalidate stale
authorization. Unresolved conflicts block inappropriate final closure.

Fully recovered closure requires supported recovery of all effective submitted
units and no material conflict. Administrative closure records a reason and
retains unresolved units, frozen unit cost and recovery percentage.
The controlled closure marks the internal claim Resolved and completes obsolete
internal follow-ups. It does not change the manually recorded Amazon status.
A verified reversal affecting a closed resolution returns it to internal review
and Awaiting response while preserving the original submission and closure
events. Use the original transaction's source reference to select reversal lines.

Synthetic example: 30 submitted units at USD 230 frozen cost; 10 physical units
at USD 65 plus 15 cash-reimbursed units at USD 117 cost equivalent yields 25
recovered, 5 unresolved at USD 48, 83.33% recovery. Actual cash USD 110 has a
USD -7 allocation variance. Reverse 2 USB Cable units and USD 16: 23 recovered,
7 unresolved at USD 64, net cash USD 94, recovery 76.67%. These values are
analytical quantities and actual money, not a complete accounting loss.
