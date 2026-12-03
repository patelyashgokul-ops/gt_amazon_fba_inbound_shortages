"""Receipt provenance, conflict review and internal claim resolution."""

from odoo import api, fields, models, Command, _

from odoo.exceptions import ValidationError, UserError

from .common import manager

from .receipt import operator





class RecoveryReview(models.Model):

    _name = 'gt.fba.recovery.review'

    _inherit = 'gt.fba.calculated.mixin'

    _description = 'Receipt recovery candidate and allocation conflict'

    _order = 'id desc'

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, index=True)

    identity = fields.Char(required=True)

    receipt_id = fields.Many2one('gt.fba.import.batch', required=True, check_company=True)

    reconciliation_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True)

    kind = fields.Selection([('candidate', 'Receipt Recovery Candidate'), ('overlap', 'Potential Recovery Overlap'),

        ('correction', 'Receipt Correction Discrepancy'), ('money', 'Monetary Reversal Settlement Review')], required=True)

    submitted_units = fields.Float()

    previously_recovered = fields.Float()

    baseline_received = fields.Float()

    observed_received = fields.Float()

    allocation_fingerprint = fields.Char(readonly=True)
    source_remaining_units = fields.Float(compute='_source_remaining')

    def _source_remaining(self):
        for review in self:
            review.source_remaining_units = review.claim_id._receipt_pool(review.identity, review.observed_received) if review.kind in ('candidate','overlap') else 0

    candidate_units = fields.Float()

    overlap_units = fields.Float()

    state = fields.Selection([('open', 'Manager Review Required'), ('authorized', 'Allocation Authorized'), ('dismissed', 'Investigated / No Allocation')], default='open', required=True)

    reason = fields.Text()

    evidence_ids = fields.Many2many('gt.fba.evidence', check_company=True)

    reviewed_by = fields.Many2one('res.users')

    reviewed_at = fields.Datetime()

    recovery_id = fields.Many2one('gt.fba.recovery', check_company=True)

    _source_unique = models.Constraint('UNIQUE(claim_id, identity, receipt_id, kind)', 'This exact receipt observation is already reviewed.')



    def action_review(self):

        manager(self.env)

        self.ensure_one()

        self._allowed_company()

        return self.claim_id._resolution_wizard('conflict', review=self)





class RecoveryResolution(models.Model):

    _inherit = 'gt.fba.claim'

    recovery_review_ids = fields.One2many('gt.fba.recovery.review', 'claim_id')

    recovery_resolution = fields.Selection([('open', 'Open Resolution'), ('recovered', 'Closed Fully Recovered'),

        ('unrecovered', 'Closed With Unrecovered Units'), ('review', 'Resolution Review Required')], default='open', readonly=True, index=True)

    resolution_reason = fields.Text(readonly=True)

    resolved_by = fields.Many2one('res.users', readonly=True)

    resolved_at = fields.Datetime(readonly=True)

    effective_submitted_units = fields.Float(compute='_recovery_metrics', store=True)

    inventory_found_units = fields.Float(compute='_recovery_metrics', store=True)

    inventory_replacement_units = fields.Float(compute='_recovery_metrics', store=True)

    cash_reimbursed_units = fields.Float(compute='_recovery_metrics', store=True)

    total_recovered_units = fields.Float(compute='_recovery_metrics', store=True)

    unresolved_units = fields.Float(compute='_recovery_metrics', store=True)

    unit_recovery_percentage = fields.Float(compute='_recovery_metrics', store=True, aggregator=False)

    inventory_cost_equivalent = fields.Monetary(compute='_recovery_metrics', store=True)

    cash_cost_equivalent = fields.Monetary(compute='_recovery_metrics', store=True)

    actual_net_cash = fields.Monetary(compute='_recovery_metrics', store=True)

    unallocated_cash = fields.Monetary(compute='_recovery_metrics', store=True)

    unresolved_cost = fields.Monetary(compute='_recovery_metrics', store=True)

    cash_variance = fields.Monetary(compute='_recovery_metrics', store=True)

    cash_variance_available = fields.Boolean(compute='_recovery_metrics', store=True)

    pending_conflict_count = fields.Integer(compute='_recovery_metrics', store=True)

    recovery_count = fields.Integer(compute='_recovery_metrics', store=True)

    reversal_count = fields.Integer(compute='_recovery_metrics', store=True)

    last_recovery_date = fields.Date(compute='_recovery_metrics', store=True)

    recovery_status = fields.Selection([(k, v) for k, v in [('none', 'Not Started'), ('pending', 'Recovery Pending Verification'),

        ('partial', 'Partially Recovered'), ('full', 'Fully Recovered'), ('conflict', 'Recovery Conflict'),

        ('closed', 'Closed With Unrecovered Units')]], compute='_recovery_metrics', store=True, index=True)



    @api.depends('submitted_revision_id', 'recovery_ids.state', 'recovery_ids.company_amount',

        'recovery_ids.line_ids.quantity', 'recovery_ids.line_ids.cash_amount', 'recovery_ids.recovery_date',

        'recovery_review_ids.state', 'recovery_resolution')

    def _recovery_metrics(self):

        for c in self:

            rows = list(c.with_company(c.company_id)._recovery_by_identity().values())

            posted = c.recovery_ids.filtered(lambda r: r.state in ('posted', 'fully_reversed'))

            c.effective_submitted_units = sum(r['submitted'] for r in rows)

            c.total_recovered_units = sum(r['recovered'] for r in rows)

            c.unresolved_units = sum(r['unresolved'] for r in rows)

            c.cash_reimbursed_units = sum(r['cash'] for r in rows)

            c.inventory_found_units = sum(r.units for r in posted if r.recovery_type == 'found') - sum(

                r.units for r in posted if r.recovery_type == 'inventory_reverse' and r.reversal_of_id.recovery_type == 'found')

            c.inventory_replacement_units = sum(r.units for r in posted if r.recovery_type == 'replacement') - sum(

                r.units for r in posted if r.recovery_type == 'inventory_reverse' and r.reversal_of_id.recovery_type == 'replacement')

            c.inventory_cost_equivalent = sum(r['inventory'] * r['cost'] for r in rows)

            c.cash_cost_equivalent = sum(r['cash'] * r['cost'] for r in rows)

            c.unresolved_cost = sum(r['unresolved'] * r['cost'] for r in rows)

            c.actual_net_cash = sum(r.company_amount * (-1 if r.recovery_type == 'cash_reverse' else 1) for r in posted if (r.recovery_type or '').startswith('cash'))

            c.unallocated_cash = sum(r._cash_company_split()['unallocated'] * (-1 if r.recovery_type == 'cash_reverse' else 1)

                for r in posted if (r.recovery_type or '').startswith('cash'))

            # Variance only includes allocations with explicitly verified units and cash.

            c.cash_variance_available = any(l.quantity and l.cash_amount for r in posted if r.recovery_type.startswith('cash') for l in r.line_ids)

            c.cash_variance = sum((r.company_currency_id.round(l.cash_amount * r.exchange_rate) - l.quantity * l.unit_cost)

                * (-1 if r.recovery_type == 'cash_reverse' else 1) for r in posted if (r.recovery_type or '').startswith('cash')

                for l in r.line_ids if l.quantity and l.cash_amount)

            c.unit_recovery_percentage = 100 * c.total_recovered_units / c.effective_submitted_units if c.effective_submitted_units else 0

            c.pending_conflict_count = len(c.recovery_review_ids.filtered(lambda r: r.state == 'open' and r.kind != 'candidate'))

            c.recovery_count = len(posted)

            c.reversal_count = len(posted.filtered(lambda r: (r.recovery_type or '').endswith('reverse')))

            c.last_recovery_date = max(posted.mapped('recovery_date'), default=False)

            c.recovery_status = ('conflict' if c.pending_conflict_count or c.recovery_resolution == 'review' else

                'closed' if c.recovery_resolution == 'unrecovered' else 'full' if c.effective_submitted_units and not c.unresolved_units else

                'partial' if c.total_recovered_units else 'pending' if any(r.state in ('pending', 'verified') for r in c.recovery_ids) else 'none')



    def _close_recovery_activity(self, key):

        self.ensure_one()

        marker = 'FBA:%s:%s' % (self.id, key)

        for activity in self.activity_ids.filtered(lambda a: a.summary == marker):

            activity.action_feedback(feedback='Completed by the controlled recovery workflow.')



    def _resolution_wizard(self, operation, review=False):

        self.ensure_one()

        self._allowed_company()

        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.resolution.wizard', 'view_mode': 'form', 'target': 'new',

            'context': {'default_claim_id': self.id, 'default_company_id': self.company_id.id,

                'default_operation': operation, 'default_review_id': review.id if review else False}}



    def action_close_recovered_claim(self):

        manager(self.env)

        return self._resolution_wizard('recovered')



    def action_close_with_unrecovered_units(self):

        manager(self.env)

        return self._resolution_wizard('unrecovered')



    def action_reopen_resolution_review(self):

        manager(self.env)

        return self._resolution_wizard('reopen')



    def action_record_inventory_recovery(self):

        return self._new_recovery('found')



    def action_record_cash_reimbursement(self):

        return self._new_recovery('cash')



    def _new_recovery(self, kind):

        self.ensure_one()

        operator(self.env)

        self._allowed_company()

        if not self.submitted_revision_id:

            raise UserError(_('Record the actual claim submission first.'))

        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.recovery', 'view_mode': 'form',

            'context': {'default_claim_id': self.id, 'default_company_id': self.company_id.id, 'default_recovery_type': kind,

                'default_currency_id': self.currency_id.id}}



    def action_recoveries(self):

        return self._recovery_action('gt.fba.recovery', [('claim_id', '=', self.id)])



    def action_recovery_reversals(self):

        return self._recovery_action('gt.fba.recovery', [('claim_id', '=', self.id), ('recovery_type', 'in', ['cash_reverse', 'inventory_reverse'])])



    def action_recovery_conflicts(self):

        return self._recovery_action('gt.fba.recovery.review', [('claim_id', '=', self.id)])



    def _recovery_action(self, model, domain):

        self.ensure_one()

        self._allowed_company()

        return {'type': 'ir.actions.act_window', 'res_model': model, 'view_mode': 'list,form', 'domain': domain,

            'context': {'default_claim_id': self.id, 'default_company_id': self.company_id.id}}



    def _review_receipts(self):

        self.ensure_one()

        self._lock()

        if not self.submitted_revision_id:

            return

        rec = self.shipment_id.current_reconciliation_id

        current = {l.canonical_identity: l for l in rec.line_ids if l.received_known and not l.unexpected}

        net = self._recovery_by_identity()

        for baseline in (self.submitted_revision_id.snapshot or {}).get('lines', []):

            identity = baseline['identity']

            observed = current.get(identity)

            if not observed or not baseline['approved_qty']:

                continue

            # Compare cumulative receipt quantities against submitted history, never sum report deltas.

            change = observed.received_qty - baseline['received_qty']

            attributed = sum(l.quantity * (-1 if r.recovery_type == 'inventory_reverse' else 1)

                for r in self.recovery_ids.filtered(lambda r: r.state in ('posted', 'fully_reversed'))

                for l in r.line_ids if l.identity == identity and (l.receipt_id or l.original_line_id.receipt_id) and r.recovery_type in ('found', 'inventory_reverse'))

            candidate = min(change, baseline['approved_qty']) - attributed

            kind = 'correction' if change < attributed else 'overlap' if candidate > 0 and net[identity]['recovered'] - attributed > 0 else 'candidate'

            if candidate <= 0 and kind != 'correction':

                continue

            existing = self.recovery_review_ids.filtered(lambda r: r.receipt_id == rec.receipt_id and r.identity == identity and r.kind == kind)

            if existing:

                continue

            review = self.env['gt.fba.recovery.review']._insert({'company_id': self.company_id.id, 'claim_id': self.id,

                'identity': identity, 'receipt_id': rec.receipt_id.id, 'reconciliation_id': rec.id, 'kind': kind,

                'submitted_units': baseline['approved_qty'], 'previously_recovered': net[identity]['recovered'],

                'baseline_received': baseline['received_qty'], 'observed_received': observed.received_qty,

                'candidate_units': candidate if candidate > 0 else 0,

                'overlap_units': min(candidate, net[identity]['recovered'] - attributed) if kind == 'overlap' else attributed - change if kind == 'correction' else 0})

            self._recovery_audit('receipt_candidate' if kind == 'candidate' else 'overlap', 'Receipt observation requires review: %s / %s' % (identity, kind))

            self._activity('recovery-review-%s' % review.id, 'Review exact receipt change and existing cash allocations before recording recovery.')



    def action_review_later_receipts(self):

        operator(self.env)

        self._review_receipts()

        return self.action_recovery_conflicts()



    def _recovery_audit(self, kind, reason, recovery=False):

        self.ensure_one()

        self.env['gt.fba.recovery.event']._insert({'company_id': self.company_id.id, 'claim_id': self.id,

            'recovery_id': recovery.id if recovery else False, 'kind': kind, 'reason': reason,

            'source_reference': recovery.external_reference if recovery else self.case_id,

            'evidence_ids': [Command.set((recovery.evidence_ids if recovery else self.evidence_ids.filtered(lambda e: e.status == 'verified')).ids)],

            'user_id': self.env.uid, 'event_date': fields.Datetime.now(), 'result_values': self.recovery_summary})



    @api.model

    def _cron_recovery_review(self):

        operator(self.env)

        for c in self.search([('company_id', 'in', self.env.companies.ids), ('submitted_revision_id', '!=', False)], limit=100, order='write_date,id'):

            c._review_receipts()

            if c.external_status in ('closed', 'rejected') and c.unresolved_units and c.recovery_resolution == 'open':

                c._activity('external-closed-unresolved', 'External case closed with unresolved units. Manager resolution required.')

            c._put({'notes': c.notes})





class RecoveryShipment(models.Model):

    _inherit = 'gt.fba.shipment'



    def _set_reconciliation_pointers(self, vals):

        result = super()._set_reconciliation_pointers(vals)

        if 'current_reconciliation_id' in vals:

            for c in self.claim_ids.filtered('submitted_revision_id'):

                c._review_receipts()

        return result





class ResolutionWizard(models.TransientModel):

    _name = 'gt.fba.resolution.wizard'

    _inherit = 'gt.fba.company.mixin'

    _description = 'Documented manager recovery decision'

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True)

    operation = fields.Selection([('recovered', 'Close Fully Recovered'), ('unrecovered', 'Close With Unrecovered Units'),

        ('reopen', 'Reopen Resolution Review'), ('conflict', 'Resolve Recovery Conflict')], required=True)

    review_id = fields.Many2one('gt.fba.recovery.review', check_company=True)

    reason = fields.Text(required=True)

    evidence_ids = fields.Many2many('gt.fba.evidence', check_company=True)

    allocation_authorized = fields.Boolean(string='Evidence supports distinct, non-overlapping allocation')



    def action_execute(self):

        self.ensure_one()

        manager(self.env)

        self._allowed_company()

        c = self.claim_id

        c._lock()

        if self.company_id != c.company_id or not self.reason.strip() or not c.submitted_revision_id:

            raise ValidationError(_('Provide a submitted claim and documented decision in the same company.'))

        if any(e.claim_id != c or e.status != 'verified' for e in self.evidence_ids):

            raise ValidationError(_('Use verified evidence belonging to this exact claim.'))

        if self.operation == 'conflict':

            r = self.review_id

            if r.claim_id != c or r.state not in ('open','authorized','dismissed') or not self.evidence_ids:

                raise ValidationError(_('An open exact-claim review and verified evidence are required.'))

            r._update({'state': 'authorized' if self.allocation_authorized and r.kind != 'correction' else 'dismissed',

                'reason': self.reason, 'evidence_ids': [Command.set(self.evidence_ids.ids)], 'reviewed_by': self.env.uid, 'reviewed_at': fields.Datetime.now(),
                'allocation_fingerprint': c._receipt_fingerprint(r.identity)})

            c._close_recovery_activity('recovery-review-%s' % r.id)

            if r.kind == 'money' and r.recovery_id:

                c._close_recovery_activity('money-reversal-%s' % r.recovery_id.id)

            c._recovery_audit('conflict_resolved', '%s | source review %s / %s' % (self.reason,r.id,r.identity))

        else:

            if self.operation != 'reopen':

                if c.pending_conflict_count or c.recovery_ids.filtered(lambda r: (r.recovery_type or '').endswith('reverse') and r.state in ('draft', 'pending', 'verified') and (r.amount or r.units)):

                    raise UserError(_('Resolve material conflicts and pending reversal reviews before closure.'))

                if self.operation == 'recovered' and (not c.effective_submitted_units or c.unresolved_units):

                    raise UserError(_('All submitted units must be effectively recovered.'))

                if self.operation == 'unrecovered' and not c.unresolved_units:

                    raise UserError(_('Use recovered closure when no units remain unresolved.'))

            if self.operation == 'reopen' and c.state in ('resolved', 'cancelled'):
                c._put({'state': 'awaiting' if c.submitted_revision_id else 'investigating'})
            c._put({'recovery_resolution': 'review' if self.operation == 'reopen' else self.operation,

                'resolution_reason': self.reason, 'resolved_by': self.env.uid, 'resolved_at': fields.Datetime.now()})

            c._recovery_audit('claim_reopened' if self.operation == 'reopen' else 'claim_closed_' + self.operation, self.reason)
            if self.operation != 'reopen':
                c._put({'state': 'resolved'})
                c._close_activities()
                marker = 'FBA:%s:reversal-' % c.id
                for activity in c.activity_ids.filtered(lambda a: a.summary and a.summary.startswith(marker)):
                    activity.action_feedback(feedback='Reviewed in the documented internal claim resolution.')

        return {'type': 'ir.actions.act_window_close'}





class RecoveryExtended(models.Model):

    _inherit = 'gt.fba.recovery'

    external_transaction_date = fields.Date()

    exchange_rate_date = fields.Date(related='recovery_date', store=True, string='Frozen conversion date')

    posted_case_id = fields.Char(readonly=True, string='Case reference at recovery posting')

    amazon_reason = fields.Text()

    allocation_basis = fields.Text()



    def _validate(self):

        super()._validate()

        c = self.claim_id

        if self.recovery_date > fields.Date.today() or self.external_transaction_date and self.external_transaction_date > fields.Date.today():

            raise ValidationError(_('Use actual non-future transaction dates.'))

        if self.company_id not in self.user_id.company_ids:

            raise ValidationError(_('The responsible user must belong to the recovery company.'))

        if not self.recovery_type.endswith('reverse'):

            for l in self.line_ids:

                material = c.recovery_review_ids.filtered(lambda r: r.identity == l.identity and r.state == 'open' and r.kind != 'candidate')

                if material:

                    raise UserError(_('Manager must resolve the material recovery conflict before allocating this identity.'))

                if l.receipt_id:

                    r = l.review_id

                    if not r or r.claim_id != c or r.identity != l.identity or r.receipt_id != l.receipt_id or r.state != 'authorized':

                        raise ValidationError(_('Receipt recovery requires an authorized exact-source review.'))

                    if r.allocation_fingerprint != c._receipt_fingerprint(l.identity):
                        raise UserError(_('Recovery allocations or receiving observations changed after source authorization. Re-review the receipt source before posting.'))
                    if l.quantity > c._receipt_pool(l.identity, r.observed_received):
                        raise ValidationError(_('This cumulative receipt increase is already allocated or no longer supports the proposed units.'))
                    l.receipt_id._source()
                    for evidence in r.evidence_ids:
                        evidence._verify_integrity()
        if self.recovery_type in ('found', 'replacement', 'cash'):

            existing = c._recovery_by_identity()

            for l in self.line_ids:

                cross_kind = existing[l.identity]['cash'] if self.recovery_type in ('found', 'replacement') else existing[l.identity]['inventory']

                if cross_kind and l.quantity and not l.explanation.strip():

                    raise ValidationError(_('Document the distinct units and transaction allocation basis.'))



    def action_post_recovery(self):

        before = {r.id: r.claim_id.recovery_summary for r in self}

        result = super().action_post_recovery()

        for r in self:

            r._put({'posted_case_id': r.claim_id.case_id})

            r.claim_id._recovery_audit('full_reversal' if r.reversal_of_id.state == 'fully_reversed' else 'partial_reversal' if r.reversal_of_id else 'recovery_posted', r.source, r)

            if (r.recovery_type or '').endswith('reverse'):

                if r.claim_id.recovery_resolution in ('recovered', 'unrecovered'):

                    r.claim_id._put({'recovery_resolution': 'review',
                        'state': 'awaiting' if r.claim_id.state == 'resolved' else r.claim_id.state})

                    r.claim_id._recovery_audit('claim_reopened', 'Posted reversal affects a previously closed resolution.', r)

                if r.recovery_type == 'cash_reverse' and not r.units:

                    r.claim_id._activity('money-reversal-%s' % r.id, 'Cash clawback has no verified unit reversal. Review quantity settlement.')

                    c = r.claim_id

                    self.env['gt.fba.recovery.review']._insert({'company_id': c.company_id.id, 'claim_id': c.id,

                        'identity': 'PAYMENT:%s' % r.id, 'kind': 'money', 'receipt_id': c.shipment_id.effective_receipt_id.id,

                        'reconciliation_id': c.shipment_id.current_reconciliation_id.id, 'submitted_units': c.effective_submitted_units,

                        'previously_recovered': c.total_recovered_units, 'recovery_id': r.id})

            self.env['gt.fba.recovery.event']._insert({'company_id': r.company_id.id, 'claim_id': r.claim_id.id,

                'recovery_id': r.id, 'kind': 'effective_values', 'reason': r.source, 'previous_values': before[r.id],

                'result_values': r.claim_id.recovery_summary, 'user_id': self.env.uid, 'event_date': fields.Datetime.now()})

        return result





class RecoveryLineExtended(models.Model):

    _inherit = 'gt.fba.recovery.line'

    receipt_id = fields.Many2one('gt.fba.import.batch', check_company=True, ondelete='restrict')

    review_id = fields.Many2one('gt.fba.recovery.review', check_company=True, ondelete='restrict')

    merchant_sku = fields.Char(compute='_identity_details', store=True)

    fnsku = fields.Char(compute='_identity_details', store=True)

    asin = fields.Char(compute='_identity_details', store=True)

    product_id = fields.Many2one('product.product', compute='_identity_details', store=True)

    company_currency_id = fields.Many2one(related='recovery_id.company_currency_id', store=True)

    recovery_date = fields.Date(related='recovery_id.recovery_date', store=True)

    recovery_type = fields.Selection(related='recovery_id.recovery_type', store=True)

    ledger_units = fields.Float(compute='_ledger', store=True)

    ledger_cost = fields.Monetary(compute='_ledger', store=True, currency_field='company_currency_id')

    ledger_cash_allocation = fields.Monetary(compute='_ledger', store=True, currency_field='company_currency_id')



    @api.depends('identity', 'claim_id')

    def _identity_details(self):

        for l in self:

            original = l.claim_id.line_ids.filtered(lambda a: a.identity == l.identity)[:1]

            l.merchant_sku, l.fnsku, l.asin, l.product_id = original.merchant_sku, original.fnsku, original.asin, original.product_id



    @api.depends('quantity', 'cash_amount', 'recovery_id.state', 'recovery_id.exchange_rate')

    def _ledger(self):

        for l in self:

            sign = -1 if (l.recovery_type or '').endswith('reverse') else 1

            posted = l.recovery_id.state in ('posted', 'fully_reversed')

            l.ledger_units = l.quantity * sign if posted else 0

            l.ledger_cost = l.quantity * l.unit_cost * sign if posted else 0

            l.ledger_cash_allocation = l.recovery_id._cash_company_split()['lines'][l.id] * sign if posted else 0





class RecoveryEventExtended(models.Model):

    _inherit = 'gt.fba.recovery.event'

    recovery_id = fields.Many2one(required=False)

    reason = fields.Text()

    source_reference = fields.Char()

    evidence_ids = fields.Many2many('gt.fba.evidence', check_company=True)

    previous_values = fields.Json()

    result_values = fields.Json()





class RecoveryReporting(models.Model):

    _inherit = 'gt.fba.recovery'

    ledger_gross_cash = fields.Monetary(compute='_cash_ledger', store=True, currency_field='company_currency_id')

    ledger_cash_reversal = fields.Monetary(compute='_cash_ledger', store=True, currency_field='company_currency_id')

    ledger_net_cash = fields.Monetary(compute='_cash_ledger', store=True, currency_field='company_currency_id')

    ledger_unallocated_cash = fields.Monetary(compute='_cash_ledger', store=True, currency_field='company_currency_id')

    ledger_inventory_units = fields.Float(compute='_cash_ledger', store=True)

    ledger_cash_units = fields.Float(compute='_cash_ledger', store=True)

    ledger_cost_equivalent = fields.Monetary(compute='_cash_ledger', store=True, currency_field='company_currency_id')



    @api.depends('state', 'company_amount', 'line_ids.quantity', 'line_ids.cash_amount', 'exchange_rate')

    def _cash_ledger(self):

        for r in self:

            posted = r.state in ('posted', 'fully_reversed')

            cash = (r.recovery_type or '').startswith('cash')

            sign = -1 if (r.recovery_type or '').endswith('reverse') else 1

            r.ledger_gross_cash = r.company_amount if posted and r.recovery_type == 'cash' else 0

            r.ledger_cash_reversal = r.company_amount if posted and r.recovery_type == 'cash_reverse' else 0

            r.ledger_net_cash = r.ledger_gross_cash - r.ledger_cash_reversal

            r.ledger_unallocated_cash = r._cash_company_split()['unallocated'] * sign if posted and cash else 0

            r.ledger_inventory_units = r.units * sign if posted and not cash else 0

            r.ledger_cash_units = r.units * sign if posted and cash else 0

            r.ledger_cost_equivalent = r.cost_equivalent * sign if posted else 0



    def _read_group(self, domain, groupby=(), aggregates=(), **kwargs):

        money = {'ledger_gross_cash', 'ledger_cash_reversal', 'ledger_net_cash', 'ledger_unallocated_cash', 'ledger_cost_equivalent', 'company_amount'}

        if any(a.split(':')[0] in money for a in aggregates) and len(super()._read_group(domain, ['company_id'], ['__count'])) > 1:

            raise UserError(_('Select one company for monetary recovery analysis.'))

        if any(a.split(':')[0] == 'amount' for a in aggregates) and len(super()._read_group(domain, ['currency_id'], ['__count'])) > 1:

            raise UserError(_('Do not aggregate different original currencies.'))

        return super()._read_group(domain, groupby, aggregates, **kwargs)



class RecoveryNavigation(models.Model):

    _inherit = 'gt.fba.recovery'



    def _source_action(self, model, ids):

        self.ensure_one()

        self._allowed_company()

        return {'type': 'ir.actions.act_window', 'res_model': model, 'view_mode': 'list,form', 'domain': [('id', 'in', ids)]}



    def action_source_claim(self):

        return self._source_action('gt.fba.claim', self.claim_id.ids)



    def action_source_shipment(self):

        return self._source_action('gt.fba.shipment', self.shipment_id.ids)



    def action_source_evidence(self):

        return self._source_action('gt.fba.evidence', self.evidence_ids.ids)



    def action_source_receipts(self):

        return self._source_action('gt.fba.import.batch', (self.line_ids.receipt_id | self.line_ids.original_line_id.receipt_id).ids)



    def action_reversal_history(self):

        return self._source_action('gt.fba.recovery', self.reversal_ids.ids)





class ClaimCurrencyGuard(models.Model):

    _inherit = 'gt.fba.claim'



    def _read_group(self, domain, groupby=(), aggregates=(), **kwargs):

        if any(self._fields.get(a.split(':')[0]) and self._fields[a.split(':')[0]].type == 'monetary' for a in aggregates):

            if len(super()._read_group(domain, ['company_id'], ['__count'])) > 1:

                raise UserError(_('Select one company currency for financial analysis.'))

            if len(super()._read_group(domain, ['currency_id'], ['__count'])) > 1:

                raise UserError(_('Historical claim currencies differ; restrict monetary analysis.'))

        return super()._read_group(domain, groupby, aggregates, **kwargs)





class AllocationCurrencyGuard(models.Model):

    _inherit = 'gt.fba.recovery.line'



    def _read_group(self, domain, groupby=(), aggregates=(), **kwargs):

        if any(a.split(':')[0] in ('ledger_cost', 'ledger_cash_allocation') for a in aggregates):

            if len(super()._read_group(domain, ['company_id'], ['__count'])) > 1:

                raise UserError(_('Select one company currency for SKU monetary analysis.'))

            if len(super()._read_group(domain, ['company_currency_id'], ['__count'])) > 1:

                raise UserError(_('Historical SKU allocation currencies differ.'))

        if any(a.split(':')[0] == 'cash_amount' for a in aggregates):

            if len(super()._read_group(domain, ['currency_id'], ['__count'])) > 1:

                raise UserError(_('Select one original transaction currency.'))

        return super()._read_group(domain, groupby, aggregates, **kwargs)



class RecoveryCompanySequence(models.Model):

    _inherit = 'gt.fba.recovery'

    _company_reference_unique = models.Constraint('UNIQUE(company_id, name)', 'Recovery reference already exists in this company.')



    @api.model

    def _ensure_company_sequences(self, companies=None):

        import re

        companies = companies if companies is not None else self.env['res.company'].search([])

        for company in companies:

            domain = [('code', '=', 'gt.fba.recovery'), ('company_id', '=', company.id)]

            if not self.env['ir.sequence'].search_count(domain):

                names = self.search_read([('company_id', '=', company.id)], ['name'])

                maximum = max([int(row['name'].rsplit('-', 1)[1]) for row in names if re.fullmatch(r'FBA-RCV-\d+', row['name'])] or [0])

                self.env['ir.sequence'].create({'name': 'FBA Recovery - %s' % company.name, 'code': 'gt.fba.recovery',

                    'company_id': company.id, 'prefix': 'FBA-RCV-', 'padding': 5, 'number_next': maximum + 1})





class RecoveryNewCompany(models.Model):

    _inherit = 'res.company'



    @api.model_create_multi

    def create(self, vals_list):

        companies = super().create(vals_list)

        # Sequence provisioning is configuration only, scoped to companies whose

        # creation was authorized by the standard res.company ACL. No business sudo.

        for company in companies:

            self.env['ir.sequence'].sudo().create({'name': 'FBA Recovery - %s' % company.name,

                'code': 'gt.fba.recovery', 'company_id': company.id, 'prefix': 'FBA-RCV-', 'padding': 5})

        return companies





class SubmittedSkuSelection(models.Model):

    _inherit = 'gt.fba.recovery.line'

    claim_line_id = fields.Many2one('gt.fba.claim.line', string='Submitted SKU', check_company=True, ondelete='restrict')



    @api.onchange('claim_line_id')

    def _onchange_submitted_sku(self):

        if self.claim_line_id:

            self.identity = self.claim_line_id.identity



    @api.constrains('claim_line_id', 'identity', 'recovery_id')

    def _selected_sku_scope(self):

        for line in self:

            if line.claim_line_id and (line.claim_line_id.claim_id != line.claim_id or line.claim_line_id.identity != line.identity):

                raise ValidationError(_('Selected SKU must match this exact claim and immutable identity.'))





class ClaimSkuDisplay(models.Model):

    _inherit = 'gt.fba.claim.line'



    @api.depends('merchant_sku', 'fnsku', 'product_id')

    def _compute_display_name(self):

        for line in self:

            line.display_name = '%s | %s | %s' % (line.merchant_sku, line.fnsku or 'No FNSKU', line.product_id.display_name)





class RecoveryPreparation(models.Model):

    _inherit = 'gt.fba.recovery'



    @api.model

    def prepare_recovery_transaction(self, values):

        """Idempotent preparation service; direct create still enforces DB uniqueness."""

        operator(self.env)

        allowed = {'claim_id','company_id','recovery_type','recovery_date','external_reference','source','notes','currency_id','amount','evidence_ids','line_ids','user_id','reversal_of_id','reversal_reason','external_transaction_date','amazon_reason','allocation_basis'}

        if not isinstance(values, dict) or set(values) - allowed or not values.get('claim_id'):

            raise ValidationError(_('Provide only supported recovery preparation facts.'))

        c = self.env['gt.fba.claim'].browse(values['claim_id'])

        c._lock()

        reference = (values.get('external_reference') or '').strip()

        if not reference or values.get('company_id', c.company_id.id) != c.company_id.id:

            raise ValidationError(_('A stable reference in the claim company is required.'))

        existing = self.search([('company_id','=',c.company_id.id),('account_id','=',c.account_id.id),('external_reference','=',reference)], limit=1)

        if existing:

            if existing.claim_id != c:

                raise ValidationError(_('This payment belongs to another claim. Multi-claim payment duplication is prohibited.'))

            existing._event('duplicate_detected')

            c._activity('duplicate-payment-%s' % existing.id, 'Duplicate transaction reference encountered. Review the existing recovery; no additional cash or units were recorded.')

            return {'id': existing.id, 'duplicate': True}

        record = self.create(dict(values, external_reference=reference))

        return {'id': record.id, 'duplicate': False}





class ReconciliationCurrencyGuard(models.Model):

    _inherit = 'gt.fba.reconciliation'



    def _read_group(self, domain, groupby=(), aggregates=(), **kwargs):

        if any(self._fields.get(a.split(':')[0]) and self._fields[a.split(':')[0]].type == 'monetary' for a in aggregates):

            if len(super()._read_group(domain, ['currency_id'], ['__count'])) > 1:

                raise UserError(_('Historical reconciliation currencies differ; restrict financial analysis.'))

        return super()._read_group(domain, groupby, aggregates, **kwargs)



class RecoveryPreparationDisplay(models.Model):
    _inherit = 'gt.fba.recovery'
    conversion_status = fields.Selection([('none','No Cash Conversion Required'), ('pending','Conversion Pending'),
        ('frozen','Historical Conversion Frozen')], compute='_conversion_status')

    @api.depends('amount','state')
    def _conversion_status(self):
        for r in self:
            r.conversion_status = 'none' if not r.amount else 'frozen' if r.state in ('posted','fully_reversed') else 'pending'

    @api.onchange('claim_id')
    def _onchange_claim_scope(self):
        if self.claim_id:
            self.company_id = self.claim_id.company_id
            self.company_currency_id = self.claim_id.currency_id
            self.currency_id = self.claim_id.currency_id


class ReceiptAllocationCapacity(models.Model):
    _inherit = 'gt.fba.claim'

    def _receipt_fingerprint(self, identity):
        from .claim_tools import canonical, digest
        self.ensure_one()
        current = self.shipment_id.current_reconciliation_id.line_ids.filtered(lambda l: l.canonical_identity == identity)[:1]
        facts = [(r.id,r.recovery_type,l.id,l.quantity,l.cash_amount,l.original_line_id.id)
            for r in self.recovery_ids.filtered(lambda r: r.state in ('posted','fully_reversed'))
            for l in r.line_ids if l.identity == identity]
        allocations = [(a.id,a.quantity,a.cash_amount,a.original_id.id) for a in self.cash_allocation_ids if a.identity == identity]
        return digest(canonical({'posted': sorted(facts), 'cash_allocations': sorted(allocations),
            'current_known': bool(current and current.received_known),
            'current_received': current.received_qty if current and current.received_known else None}).encode())

    def _receipt_pool(self, identity, observed_received):
        self.ensure_one()
        baseline = next((s for s in (self.submitted_revision_id.snapshot or {}).get('lines',[]) if s['identity'] == identity), None)
        if not baseline:
            return 0
        current = self.shipment_id.current_reconciliation_id.line_ids.filtered(lambda l: l.canonical_identity == identity)[:1]
        supported_received = min(observed_received,current.received_qty) if current and current.received_known else observed_received
        ceiling = min(baseline['approved_qty'], supported_received - baseline['received_qty'])
        attributed = sum(l.quantity * (-1 if r.recovery_type == 'inventory_reverse' else 1)
            for r in self.recovery_ids.filtered(lambda r: r.state in ('posted','fully_reversed') and r.recovery_type in ('found','inventory_reverse'))
            for l in r.line_ids if l.identity == identity and (l.receipt_id or l.original_line_id.receipt_id))
        return ceiling - attributed


class UnpostedRecoveryCorrection(models.Model):
    _inherit = 'gt.fba.recovery'

    def action_request_correction(self):
        manager(self.env)
        self.ensure_one()
        self._allowed_company()
        action = self.claim_id._resolution_wizard('recovery_correction')
        action['context']['default_recovery_id'] = self.id
        return action


class RecoveryCorrectionDecision(models.TransientModel):
    _inherit = 'gt.fba.resolution.wizard'
    operation = fields.Selection(selection_add=[('recovery_correction','Return Unposted Recovery for Correction')], ondelete={'recovery_correction':'cascade'})
    recovery_id = fields.Many2one('gt.fba.recovery', check_company=True)

    def action_execute(self):
        self.ensure_one()
        if self.operation != 'recovery_correction':
            return super().action_execute()
        manager(self.env)
        self._allowed_company()
        c, r = self.claim_id, self.recovery_id
        c._lock()
        if self.company_id != c.company_id or r.claim_id != c or r.state not in ('pending','verified','cancelled') or r.posted_at or not self.reason.strip():
            raise ValidationError(_('Select an unposted transaction in this claim and document the correction.'))
        self.env['gt.fba.recovery.event']._insert({'company_id':c.company_id.id,'claim_id':c.id,'recovery_id':r.id,
            'kind':'returned_for_correction','user_id':self.env.uid,'event_date':fields.Datetime.now(),
            'reason':self.reason,'source_reference':r.external_reference,'evidence_ids':[Command.set(r.evidence_ids.ids)],
            'previous_values':{'state':r.state,'reviewed_by':r.reviewed_by.id,'reviewed_at':str(r.reviewed_at),
                'amount':r.amount,'lines':[(l.identity,l.quantity,l.cash_amount) for l in r.line_ids]},
            'result_values':{'state':'draft'}})
        r._put({'state':'draft','reviewed_by':False,'reviewed_at':False})
        c._close_recovery_activity('recovery-%s' % r.id)
        return {'type':'ir.actions.act_window_close'}
