"""Immutable submitted amendments and later allocations of existing cash receipts."""
import json
import math
from odoo import api, fields, models, Command, _
from odoo.exceptions import UserError, ValidationError
from .common import manager, whole
from .claim_tools import canonical, digest


class SubmittedAmendment(models.Model):
    _name = 'gt.fba.claim.amendment'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Verified external quantity amendment to submitted case'
    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True)
    revision_id = fields.Many2one('gt.fba.claim.revision', required=True, check_company=True)
    mode = fields.Selection([('replace', 'Replaces Effective Quantities'), ('supplement', 'Adds Distinct Additional Units')], required=True)
    external_reference = fields.Char(required=True)
    effective_quantities = fields.Json(required=True)
    reason = fields.Text(required=True)
    evidence_ids = fields.Many2many('gt.fba.evidence', check_company=True)
    user_id = fields.Many2one('res.users', required=True)
    event_date = fields.Datetime(required=True)
    _unique = models.Constraint('UNIQUE(claim_id, external_reference)', 'This submitted amendment is already recorded.')


class CashAllocation(models.Model):
    _name = 'gt.fba.cash.allocation'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Verified later allocation of existing cash, not another payment'
    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, index=True)
    payment_id = fields.Many2one('gt.fba.recovery', required=True, check_company=True, ondelete='restrict')
    original_id = fields.Many2one('gt.fba.cash.allocation', check_company=True, ondelete='restrict')
    identity = fields.Char(required=True)
    quantity = fields.Float(required=True)
    currency_id = fields.Many2one(related='payment_id.currency_id', store=True)
    cash_amount = fields.Monetary(required=True)
    external_reference = fields.Char(required=True)
    reason = fields.Text(required=True)
    evidence_ids = fields.Many2many('gt.fba.evidence', check_company=True)
    user_id = fields.Many2one('res.users', required=True)
    event_date = fields.Datetime(required=True)
    _unique = models.Constraint('UNIQUE(payment_id, external_reference)', 'This allocation source line is already recorded.')


class ClaimAllocations(models.Model):
    _inherit = 'gt.fba.claim'
    amendment_ids = fields.One2many('gt.fba.claim.amendment', 'claim_id')
    cash_allocation_ids = fields.One2many('gt.fba.cash.allocation', 'claim_id')

    def _effective_baseline(self):
        self.ensure_one()
        quantities = {s['identity']: s['approved_qty'] for s in (self.submitted_revision_id.snapshot or {}).get('lines', [])}
        if self.amendment_ids:
            quantities = self.amendment_ids.sorted('id')[-1].effective_quantities
        return [dict(s, approved_qty=quantities[s['identity']]) for s in (self.submitted_revision_id.snapshot or {}).get('lines', [])]

    def _recovery_by_identity(self):
        rows = super()._recovery_by_identity()
        for allocation in self.cash_allocation_ids:
            sign = -1 if allocation.original_id else 1
            rows[allocation.identity]['cash'] += allocation.quantity * sign
        for row in rows.values():
            row['recovered'] = row['inventory'] + row['cash']
            row['unresolved'] = row['submitted'] - row['recovered']
            if min(row['cash'], row['unresolved']) < 0:
                raise ValidationError(_('Later cash allocations conflict with the submitted ceiling.'))
        return rows

    @api.depends('cash_allocation_ids', 'amendment_ids', 'recovery_ids.state', 'submitted_revision_id', 'recovery_ids.company_amount',
        'recovery_ids.line_ids.quantity', 'recovery_ids.line_ids.cash_amount', 'recovery_ids.recovery_date', 'recovery_review_ids.state', 'recovery_resolution')
    def _recovery_metrics(self):
        super()._recovery_metrics()
        for c in self:
            for a in c.cash_allocation_ids:
                sign = -1 if a.original_id else 1
                basis = next(s['unit_cost'] for s in c.submitted_revision_id.snapshot['lines'] if s['identity'] == a.identity)
                value = c.currency_id.round(a.cash_amount * a.payment_id.exchange_rate)
                c.unallocated_cash -= sign * value
                if a.quantity and a.cash_amount:
                    c.cash_variance_available = True
                    c.cash_variance += sign * (value - a.quantity * basis)

    @api.depends('cash_allocation_ids', 'amendment_ids', 'recovery_ids.state', 'recovery_ids.company_amount', 'submitted_revision_id')
    def _compute_recovery_summary(self):
        return super()._compute_recovery_summary()

    def action_record_amendment(self):
        manager(self.env)
        return self._resolution_wizard('amendment')

    def action_allocate_received_cash(self):
        manager(self.env)
        return self._resolution_wizard('allocate')


class AllocationWizard(models.TransientModel):
    _inherit = 'gt.fba.resolution.wizard'
    operation = fields.Selection(selection_add=[('amendment', 'Record Verified Submitted Quantity Amendment'),
        ('allocate', 'Allocate Previously Received Cash'), ('allocation_reverse', 'Correct Later Cash Allocation')], ondelete={'amendment': 'cascade', 'allocate': 'cascade', 'allocation_reverse': 'cascade'})
    amendment_mode = fields.Selection([('replace', 'Replaces Effective Quantities'), ('supplement', 'Adds Distinct Units')], default='replace')
    quantity_map = fields.Text(string='Exact identity quantities (JSON object)')
    external_reference = fields.Char()
    payment_id = fields.Many2one('gt.fba.recovery', check_company=True)
    original_allocation_id = fields.Many2one('gt.fba.cash.allocation', check_company=True)
    identity = fields.Char()
    quantity = fields.Float()
    cash_amount = fields.Float()

    def action_execute(self):
        self.ensure_one()
        if self.operation not in ('amendment', 'allocate', 'allocation_reverse'):
            return super().action_execute()
        manager(self.env)
        self._allowed_company()
        c = self.claim_id
        c._lock()
        if c.company_id != self.company_id or not c.submitted_revision_id or not self.reason.strip() or not self.external_reference or not self.evidence_ids:
            raise ValidationError(_('Submitted claim, external reference, documented basis and verified evidence are required.'))
        if any(e.claim_id != c or e.status != 'verified' for e in self.evidence_ids):
            raise ValidationError(_('Evidence must be verified and belong to this claim.'))
        common = {'company_id': c.company_id.id, 'claim_id': c.id, 'reason': self.reason,
            'external_reference': self.external_reference.strip(), 'evidence_ids': [Command.set(self.evidence_ids.ids)], 'user_id': self.env.uid, 'event_date': fields.Datetime.now()}
        if self.operation == 'amendment':
            try:
                requested = json.loads(self.quantity_map or '')
                current = {s['identity']: s['approved_qty'] for s in c._effective_baseline()}
                if not isinstance(requested, dict) or set(requested) != set(current):
                    raise ValueError()
                for q in requested.values():
                    whole(q, positive=False)
            except (ValueError, TypeError):
                raise ValidationError(_('Supply all exact submitted identities with nonnegative whole quantities.'))
            effective = {key: requested[key] + (current[key] if self.amendment_mode == 'supplement' else 0) for key in current}
            if any(effective[s['identity']] > s['dispatched_qty'] for s in c._effective_baseline()):
                raise ValidationError(_('Submitted amendment cannot claim more than the exact identity dispatched.'))
            recovered = c._recovery_by_identity()
            if any(effective[key] < recovered[key]['recovered'] for key in effective):
                raise ValidationError(_('Amendment cannot reduce quantities below existing verified recovery.'))
            snapshot = dict(c.submitted_revision_id.snapshot)
            snapshot['lines'] = [dict(s, approved_qty=effective[s['identity']], cost_basis=effective[s['identity']]*s['unit_cost']) for s in snapshot['lines']]
            snapshot.update(amendment_mode=self.amendment_mode, amendment_reference=self.external_reference, original_submitted_revision=c.submitted_revision_id.id)
            qty = sum(effective.values())
            cost = sum(s['approved_qty'] * s['unit_cost'] for s in snapshot['lines'])
            snapshot.update(approved_qty=qty, cost_basis=cost)
            rev = self.env['gt.fba.claim.revision']._insert({'company_id': c.company_id.id, 'claim_id': c.id,
                'number': max(c.revision_ids.mapped('number')) + 1, 'previous_id': c.revision_ids.sorted('number')[-1].id,
                'reconciliation_id': c.reconciliation_id.id, 'receipt_id': c.receipt_id.id, 'snapshot': snapshot,
                'fingerprint': digest(canonical(snapshot).encode()), 'evidence_ids': [Command.set(self.evidence_ids.ids)],
                'currency_id': c.currency_id.id, 'approved_qty': qty, 'cost_basis': cost,
                'approved_by': self.env.uid, 'approved_at': fields.Datetime.now(), 'status': 'submitted'})
            self.env['gt.fba.claim.amendment']._insert(dict(common, mode=self.amendment_mode, effective_quantities=effective, revision_id=rev.id))
            c._recovery_audit('submitted_amendment', self.reason)
        else:
            p = self.payment_id
            if p.claim_id != c or p.recovery_type != 'cash' or p.state not in ('posted', 'fully_reversed'):
                raise ValidationError(_('Select an actual posted original payment for this claim.'))
            whole(self.quantity, positive=False)
            if not math.isfinite(self.cash_amount) or self.cash_amount < 0 or not (self.quantity or self.cash_amount):
                raise ValidationError(_('Provide a positive allocation dimension.'))
            self.cash_amount = p.currency_id.round(self.cash_amount)
            rows = c._recovery_by_identity()
            if self.identity not in rows or c.pending_conflict_count:
                raise ValidationError(_('Resolve conflicts and select an exact submitted identity.'))
            prior = c.cash_allocation_ids.filtered(lambda a: a.payment_id == p)
            used = sum(a.cash_amount * (-1 if a.original_id else 1) for a in prior)
            if self.operation == 'allocate':
                source_unallocated = p.unallocated_cash - sum(r.unallocated_cash for r in p.reversal_ids if r.state == 'posted')
                if p.currency_id.compare_amounts(used + self.cash_amount, min(source_unallocated, p.effective_amount)) > 0 or rows[self.identity]['recovered'] + self.quantity > rows[self.identity]['submitted']:
                    raise ValidationError(_('Allocation exceeds remaining payment amount or submitted units.'))
                original = False
            else:
                original = self.original_allocation_id
                reversed_rows = prior.filtered(lambda a: a.original_id == original)
                if not original or original.payment_id != p or original.identity != self.identity or original.original_id or sum(reversed_rows.mapped('quantity')) + self.quantity > original.quantity or sum(reversed_rows.mapped('cash_amount')) + self.cash_amount > original.cash_amount:
                    raise ValidationError(_('Allocation correction exceeds original dimensions.'))
            self.env['gt.fba.cash.allocation']._insert(dict(common, payment_id=p.id, original_id=original.id if original else False,
                identity=self.identity, quantity=self.quantity, cash_amount=self.cash_amount))
            p.invalidate_recordset()
            if p.reversal_ids.filtered(lambda r: r.state == 'posted') and not p.effective_units and p.currency_id.is_zero(p.effective_amount):
                p._put({'state': 'fully_reversed'})
                p._event('full_reversal')
            if c.recovery_resolution in ('recovered', 'unrecovered'):
                c._put({'recovery_resolution': 'review'})
            c._recovery_audit('cash_allocation_correction' if original else 'cash_allocated', self.reason, p)
        return {'type': 'ir.actions.act_window_close'}

class RecoveryAccountWorkflow(models.Model):
    _inherit = 'gt.fba.account'
    recovery_allow_self_approval = fields.Boolean(default=True, string='Manager may verify own recovery preparation')


class RecoveryReviewSeparation(models.Model):
    _inherit = 'gt.fba.recovery'

    def action_verify_recovery(self):
        manager(self.env)
        self._lock()
        if any(r.create_uid == self.env.user and not r.account_id.recovery_allow_self_approval for r in self):
            raise UserError(_('Seller workflow requires a different manager to verify this preparation.'))
        return super().action_verify_recovery()

    @api.depends('state', 'company_amount', 'line_ids.quantity', 'line_ids.cash_amount', 'exchange_rate', 'claim_id.cash_allocation_ids')
    def _cash_ledger(self):
        super()._cash_ledger()
        for r in self:
            if r.recovery_type == 'cash' and r.state in ('posted', 'fully_reversed'):
                allocations = r.claim_id.cash_allocation_ids.filtered(lambda a: a.payment_id == r)
                r.ledger_cash_units += sum(a.quantity * (-1 if a.original_id else 1) for a in allocations)
                basis = {a['identity']: a['unit_cost'] for a in r.claim_id._effective_baseline()}
                r.ledger_cost_equivalent += sum(a.quantity * basis[a.identity] * (-1 if a.original_id else 1) for a in allocations)
                r.ledger_unallocated_cash -= sum(r.company_currency_id.round(a.cash_amount * r.exchange_rate) * (-1 if a.original_id else 1)
                    for a in r.claim_id.cash_allocation_ids if a.payment_id == r)

class RecoveryBaselineMetrics(models.Model):
    _inherit = 'gt.fba.claim'
    original_submitted_units = fields.Float(related='submitted_revision_id.approved_qty', store=True)
    current_observed_shortage = fields.Float(related='shipment_id.current_reconciliation_id.shortage_units', store=True, string='Current known observed shortage')
    submitted_cost_basis = fields.Monetary(compute='_baseline_metrics', store=True)
    unclaimed_shortage_units = fields.Float(compute='_baseline_metrics', store=True)
    reversed_recovery_units = fields.Float(compute='_baseline_metrics', store=True)
    quantity_unverified_cash = fields.Monetary(compute='_baseline_metrics', store=True)
    amazon_approved_quantities = fields.Json(readonly=True)
    amazon_approval_known = fields.Boolean(readonly=True)

    @api.depends('submitted_revision_id', 'amendment_ids', 'original_shortage', 'recovery_ids.state', 'recovery_ids.line_ids.quantity', 'recovery_ids.line_ids.cash_amount', 'cash_allocation_ids')
    def _baseline_metrics(self):
        for c in self:
            c.submitted_cost_basis = sum(s['approved_qty'] * s['unit_cost'] for s in c._effective_baseline())
            c.unclaimed_shortage_units = sum(s['original_shortage'] - min(s['original_shortage'],s['approved_qty']) for s in c._effective_baseline()) if c.submitted_revision_id else c.original_shortage
            posted = c.recovery_ids.filtered(lambda r: r.state in ('posted', 'fully_reversed'))
            c.reversed_recovery_units = sum(r.units for r in posted if r.recovery_type.endswith('reverse'))
            c.quantity_unverified_cash = sum(r.company_currency_id.round((r.unallocated_cash + sum(l.cash_amount for l in r.line_ids if not l.quantity)) * r.exchange_rate)
                * (-1 if r.recovery_type == 'cash_reverse' else 1) for r in posted if r.recovery_type.startswith('cash'))
            c.quantity_unverified_cash -= sum(c.currency_id.round(a.cash_amount * a.payment_id.exchange_rate) * (-1 if a.original_id else 1)
                for a in c.cash_allocation_ids if a.quantity)


class AmazonApprovalWizard(models.TransientModel):
    _inherit = 'gt.fba.resolution.wizard'
    operation = fields.Selection(selection_add=[('amazon_approval', 'Record Amazon Reported Approved SKU Quantities')], ondelete={'amazon_approval': 'cascade'})

    def action_execute(self):
        self.ensure_one()
        if self.operation != 'amazon_approval':
            return super().action_execute()
        manager(self.env)
        self._allowed_company()
        c = self.claim_id
        c._lock()
        if c.company_id != self.company_id or not self.evidence_ids or not self.reason.strip():
            raise ValidationError(_('A documented manager decision and verified evidence are required.'))
        if any(e.claim_id != c or e.status != 'verified' for e in self.evidence_ids):
            raise ValidationError(_('Approval evidence must belong to this exact claim.'))
        try:
            quantities = json.loads(self.quantity_map or '')
            baseline = {s['identity']: s['approved_qty'] for s in c._effective_baseline()}
            if not isinstance(quantities, dict) or not quantities or set(quantities) - set(baseline):
                raise ValueError()
            for identity, qty in quantities.items():
                whole(qty, positive=False)
                if qty > baseline[identity]:
                    raise ValueError()
        except (TypeError, ValueError):
            raise ValidationError(_('Approval quantities must match exact submitted SKU identities and allocation scope.'))
        c._put({'amazon_approved_quantities': quantities, 'amazon_approval_known': True})
        c._recovery_audit('amazon_approval_units', self.reason)
        return {'type': 'ir.actions.act_window_close'}

class AllocationSkuSelection(models.TransientModel):
    _inherit = 'gt.fba.resolution.wizard'
    submitted_line_id = fields.Many2one('gt.fba.claim.line', string='Submitted SKU', check_company=True)

    @api.onchange('submitted_line_id')
    def _onchange_submitted_sku(self):
        if self.submitted_line_id:
            self.identity = self.submitted_line_id.identity

    def action_execute(self):
        self.ensure_one()
        if self.submitted_line_id:
            self.submitted_line_id.check_access('read')
            if self.submitted_line_id.claim_id != self.claim_id or self.identity and self.identity != self.submitted_line_id.identity:
                raise ValidationError(_('Select an exact submitted SKU belonging to this claim.'))
            self.identity = self.submitted_line_id.identity
        return super().action_execute()

class CashAllocationCurrencyScope(models.Model):
    _inherit = 'gt.fba.cash.allocation'

    def _read_group(self, domain, groupby=(), aggregates=(), **kwargs):
        if any(a.split(':')[0] == 'cash_amount' for a in aggregates):
            if len(super()._read_group(domain, ['currency_id'], ['__count'])) > 1:
                raise UserError(_('Select one original payment currency for later cash allocation analysis.'))
        return super()._read_group(domain, groupby, aggregates, **kwargs)


class EffectiveCashAllocationUnits(models.Model):
    _inherit = 'gt.fba.recovery'

    @api.depends('state', 'line_ids.quantity', 'amount', 'reversal_ids.state', 'reversal_ids.line_ids.quantity',
        'reversal_ids.amount', 'claim_id.cash_allocation_ids')
    def _effective(self):
        super()._effective()
        for recovery in self:
            if recovery.recovery_type == 'cash':
                recovery.effective_units += sum(a.quantity * (-1 if a.original_id else 1)
                    for a in recovery.claim_id.cash_allocation_ids if a.payment_id == recovery)


class AllocatedCashVariance(models.Model):
    _inherit = 'gt.fba.claim'

    @api.depends('submitted_revision_id', 'cash_allocation_ids', 'amendment_ids', 'recovery_ids.state',
        'recovery_ids.company_amount', 'recovery_ids.line_ids.quantity', 'recovery_ids.line_ids.cash_amount',
        'recovery_ids.recovery_date', 'recovery_review_ids.state', 'recovery_resolution')
    def _recovery_metrics(self):
        super()._recovery_metrics()
        for c in self:
            posted = c.recovery_ids.filtered(lambda r: r.state in ('posted', 'fully_reversed'))
            reversals = posted.filtered(lambda r: r.recovery_type == 'cash_reverse')
            unknown_payments = reversals.filtered(lambda r: r.currency_id.compare_amounts(r.unallocated_cash, 0) > 0).reversal_of_id
            variance = 0
            available = False
            for payment in posted.filtered(lambda r: r.recovery_type == 'cash' and r not in unknown_payments):
                for line in payment.line_ids:
                    reversed_lines = reversals.line_ids.filtered(lambda a: a.original_line_id == line)
                    qty = line.quantity - sum(reversed_lines.mapped('quantity'))
                    amount = c.currency_id.round(line.cash_amount * payment.exchange_rate) - sum(
                        c.currency_id.round(a.cash_amount * a.recovery_id.exchange_rate) for a in reversed_lines)
                    if qty > 0 and line.cash_amount:
                        variance += amount - qty * line.unit_cost
                        available = True
            basis = {s['identity']: s['unit_cost'] for s in c._effective_baseline()}
            for allocation in c.cash_allocation_ids.filtered(lambda a: not a.original_id and a.payment_id not in unknown_payments):
                corrections = c.cash_allocation_ids.filtered(lambda a: a.original_id == allocation)
                qty = allocation.quantity - sum(corrections.mapped('quantity'))
                amount = c.currency_id.round(allocation.cash_amount * allocation.payment_id.exchange_rate) - sum(
                    c.currency_id.round(a.cash_amount * a.payment_id.exchange_rate) for a in corrections)
                if qty > 0 and allocation.cash_amount:
                    variance += amount - qty * basis[allocation.identity]
                    available = True
            c.cash_variance = variance
            c.cash_variance_available = available
