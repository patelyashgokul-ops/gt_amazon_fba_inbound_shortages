"""Internal analytical recovery ledger. Never creates stock or accounting entries."""

import math

from odoo import api, fields, models, Command, _

from odoo.exceptions import AccessError, UserError, ValidationError

from .common import manager, whole

from .receipt import operator, clean_defaults



TYPES = [('found', 'Inventory Found'), ('replacement', 'Inventory Replacement'),

         ('cash', 'Cash Reimbursement'), ('cash_reverse', 'Cash Reimbursement Reversal'),

         ('inventory_reverse', 'Inventory Recovery Reversal')]





class Recovery(models.Model):

    _name = 'gt.fba.recovery'

    _inherit = ['gt.fba.company.mixin', 'mail.thread', 'mail.activity.mixin']

    _description = 'Internal analytical recovery transaction'

    _order = 'recovery_date desc, id desc'



    name = fields.Char(readonly=True, required=True, copy=False, default='New')

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict', index=True)

    revision_id = fields.Many2one(related='claim_id.submitted_revision_id', store=True)

    shipment_id = fields.Many2one(related='claim_id.shipment_id', store=True)

    account_id = fields.Many2one(related='claim_id.account_id', store=True)

    marketplace_identifier = fields.Char(related='claim_id.marketplace_identifier', store=True)

    case_id = fields.Char(related='claim_id.case_id')

    user_id = fields.Many2one('res.users', default=lambda s: s.env.user, required=True)

    recovery_type = fields.Selection(TYPES, required=True, index=True)

    recovery_date = fields.Date(default=fields.Date.today, required=True, index=True)

    external_reference = fields.Char(required=True, index=True, copy=False)

    source = fields.Text(required=True)

    notes = fields.Text()

    currency_id = fields.Many2one('res.currency', required=True, default=lambda s: s.env.company.currency_id)

    company_currency_id = fields.Many2one('res.currency', required=True, readonly=True, default=lambda s: s.env.company.currency_id)

    amount = fields.Monetary(default=0)

    company_amount = fields.Monetary(currency_field='company_currency_id', readonly=True)

    exchange_rate = fields.Float(readonly=True, digits=(20, 10))

    rate_source = fields.Char(readonly=True)

    evidence_ids = fields.Many2many('gt.fba.evidence', check_company=True)

    line_ids = fields.One2many('gt.fba.recovery.line', 'recovery_id')

    event_ids = fields.One2many('gt.fba.recovery.event', 'recovery_id')

    reversal_of_id = fields.Many2one('gt.fba.recovery', check_company=True, ondelete='restrict', copy=False)

    reversal_ids = fields.One2many('gt.fba.recovery', 'reversal_of_id')

    reversal_reason = fields.Text()

    reviewed_by = fields.Many2one('res.users', readonly=True)

    reviewed_at = fields.Datetime(readonly=True)

    posted_by = fields.Many2one('res.users', readonly=True)

    posted_at = fields.Datetime(readonly=True)

    state = fields.Selection([(s, s.replace('_', ' ').title()) for s in

        ('draft', 'pending', 'verified', 'posted', 'cancelled', 'fully_reversed')], default='draft', readonly=True, required=True, index=True)

    effective_units = fields.Float(compute='_effective')

    effective_amount = fields.Monetary(compute='_effective')

    units = fields.Float(compute='_totals')

    allocated_cash = fields.Monetary(compute='_totals')

    unallocated_cash = fields.Monetary(compute='_totals')

    cost_equivalent = fields.Monetary(compute='_totals', currency_field='company_currency_id')

    _external_unique = models.Constraint('UNIQUE(company_id, account_id, external_reference)', 'External transaction already recorded for this seller. Multi-claim payments must not be duplicated.')



    @api.depends('state', 'line_ids.quantity', 'amount', 'reversal_ids.state', 'reversal_ids.line_ids.quantity', 'reversal_ids.amount')

    def _effective(self):

        for r in self:

            reversals = r.reversal_ids.filtered(lambda x: x.state == 'posted')

            r.effective_units = r.units - sum(reversals.mapped('units'))

            r.effective_amount = r.amount - sum(reversals.mapped('amount'))



    @api.depends('line_ids.quantity', 'line_ids.cash_amount', 'line_ids.unit_cost', 'amount')

    def _totals(self):

        for r in self:

            r.units = sum(r.line_ids.mapped('quantity'))

            r.allocated_cash = sum(r.line_ids.mapped('cash_amount'))

            r.unallocated_cash = r.amount - r.allocated_cash

            r.cost_equivalent = sum(l.quantity * l.unit_cost for l in r.line_ids)



    @api.model_create_multi

    def create(self, vals_list):

        operator(self.env)

        result = self.browse()

        allowed = {'claim_id', 'company_id', 'recovery_type', 'recovery_date', 'external_reference', 'source', 'notes', 'currency_id', 'amount', 'evidence_ids', 'line_ids', 'user_id', 'reversal_of_id', 'reversal_reason', 'external_transaction_date', 'amazon_reason', 'allocation_basis'}

        for incoming in vals_list:

            if set(incoming) - allowed:

                raise AccessError(_('Recovery lifecycle and valuation are controlled.'))

            vals = dict(incoming)

            c = self.env['gt.fba.claim'].browse(vals['claim_id'])

            c._lock()

            if vals.get('recovery_date') and fields.Date.to_date(vals['recovery_date']) > fields.Date.today():

                raise ValidationError(_('Recovery date must be an actual non-future date.'))

            if not c.submitted_revision_id:

                raise UserError(_('Recovery requires an actually submitted immutable claim revision.'))

            if vals.get('company_id', c.company_id.id) != c.company_id.id:

                raise ValidationError(_('Recovery and claim companies must agree.'))

            if c.currency_id != c.company_id.currency_id:

                raise ValidationError(_('Company currency changed since submission; explicit historical valuation review is required.'))

            vals.update(company_id=c.company_id.id, company_currency_id=c.currency_id.id, name=self.env['ir.sequence'].with_company(c.company_id).next_by_code('gt.fba.recovery'))

            vals['external_reference'] = vals.get('external_reference', '').strip()

            if not vals['external_reference']:

                raise ValidationError(_('A stable external transaction identity is required.'))

            r = super(Recovery, clean_defaults(self)).create(vals)

            r._event('created')

            result |= r

        return result



    def _put(self, vals):

        return super().write(vals)



    def _lock(self):

        operator(self.env)

        self.check_access('write')

        self._allowed_company()

        self.claim_id._lock()

        self.env.cr.execute('SELECT id FROM gt_fba_recovery WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])

        self.invalidate_recordset()



    def write(self, vals):

        self._lock()

        if any(r.state != 'draft' for r in self) or set(vals) - {'source', 'notes', 'recovery_date', 'external_reference', 'currency_id', 'amount', 'evidence_ids', 'line_ids', 'reversal_reason', 'external_transaction_date', 'amazon_reason', 'allocation_basis', 'recovery_type', 'reversal_of_id'}:

            raise AccessError(_('Only draft preparation facts may be edited.'))

        return super().write(vals)



    def unlink(self):

        raise AccessError(_('Retain recovery history; cancel unused drafts.'))



    def _cash_company_split(self):
        """Cumulative rounding assigns residuals once, in immutable allocation order."""
        self.ensure_one()
        rounded = self.company_currency_id.round
        cumulative = previous = 0
        lines, allocations = {}, {}
        for line in self.line_ids.sorted('id'):
            cumulative += line.cash_amount
            converted = rounded(cumulative * self.exchange_rate)
            lines[line.id] = converted - previous
            previous = converted
        unallocated = self.company_amount - previous
        for allocation in self.claim_id.cash_allocation_ids.filtered(lambda a:a.payment_id == self).sorted('id'):
            sign = -1 if allocation.original_id else 1
            cumulative += sign * allocation.cash_amount
            converted = rounded(cumulative * self.exchange_rate)
            allocations[allocation.id] = sign * (converted - previous)
            previous = converted
        return {'lines':lines,'allocations':allocations,'unallocated':unallocated}

    def _event(self, kind):

        for r in self:

            self.env['gt.fba.recovery.event']._insert({'recovery_id': r.id, 'company_id': r.company_id.id,

                'claim_id': r.claim_id.id, 'kind': kind, 'user_id': self.env.uid, 'event_date': fields.Datetime.now(),

                'source_reference': r.external_reference, 'reason': r.source, 'evidence_ids': [Command.set(r.evidence_ids.ids)]})



    def _validate(self):

        self.ensure_one()

        c = self.claim_id

        if not self.revision_id or self.company_id != c.company_id:

            raise ValidationError(_('Invalid submitted baseline or company.'))

        if self.company_currency_id != self.company_id.currency_id or self.company_currency_id != c.currency_id:
            raise ValidationError(_('Company currency changed; review the historical valuation before posting.'))
        if not self.source or not self.evidence_ids or any(e.claim_id != c or e.status != 'verified' for e in self.evidence_ids):

            raise ValidationError(_('Verified evidence for this exact claim is required.'))

        for evidence in self.evidence_ids:
            evidence._verify_integrity()
        if not math.isfinite(self.amount) or self.amount < 0 or self.currency_id.compare_amounts(self.allocated_cash, self.amount) > 0:

            raise ValidationError(_('Cash allocations exceed the nonnegative verified transaction amount.'))

        cash = self.recovery_type in ('cash', 'cash_reverse')

        reverse = self.recovery_type.endswith('reverse')

        if self.recovery_type == 'cash' and self.amount <= 0 or self.recovery_type == 'cash_reverse' and not (self.amount or self.units) or not cash and (self.amount or not self.units):

            raise ValidationError(_('Cash requires a positive amount; physical recovery requires units and no cash.'))

        if reverse:

            original = self.reversal_of_id

            if not original or original.claim_id != c or original.state not in ('posted', 'fully_reversed') or not self.reversal_reason:

                raise ValidationError(_('Reversal requires its posted original and documented reason.'))

            if original.recovery_type not in (('cash',) if cash else ('found', 'replacement')) or original.currency_id != self.currency_id:

                raise ValidationError(_('Reversal type and original transaction currency must agree.'))

            previous = original.reversal_ids.filtered(lambda r: r.state == 'posted' and r != self)

            if sum(previous.mapped('amount')) + self.amount > original.amount:

                raise ValidationError(_('Cumulative reversal exceeds original cash.'))

        elif self.reversal_of_id:

            raise ValidationError(_('Only explicit reversal types may reference an original.'))

        totals = c._recovery_by_identity()

        seen = set()

        for l in self.line_ids:

            l._validate_identity()

            if l.identity in seen:

                raise ValidationError(_('Use one allocation per exact submitted identity.'))

            seen.add(l.identity)

            if not cash and (not l.quantity or l.cash_amount):

                raise ValidationError(_('Physical allocations require positive units and no cash.'))

            if reverse:

                orig = l.original_line_id

                if not orig or orig.recovery_id != self.reversal_of_id or orig.identity != l.identity:

                    raise ValidationError(_('Reversal must reference the exact original allocation.'))

                old = previous.line_ids.filtered(lambda a: a.original_line_id == orig)

                if sum(old.mapped('quantity')) + l.quantity > orig.quantity or sum(old.mapped('cash_amount')) + l.cash_amount > orig.cash_amount:

                    raise ValidationError(_('Cumulative reversal exceeds original allocation.'))

            elif totals[l.identity]['recovered'] + l.quantity > totals[l.identity]['submitted']:

                raise ValidationError(_('Recovery exceeds remaining submitted allocation capacity.'))



    def action_submit_for_verification(self):

        self._lock()

        for r in self:

            if r.state != 'draft':

                raise UserError(_('Only drafts can be submitted.'))

            r._validate()

            r._put({'state': 'pending'})

            r._event('submitted')

            r.claim_id._activity('recovery-%s' % r.id, 'Verify recovery %s against source evidence.' % r.name)



    def action_verify_recovery(self):

        manager(self.env)

        self._lock()

        for r in self:

            if r.state != 'pending':

                raise UserError(_('Submit for verification first.'))

            r._validate()

            r._put({'state': 'verified', 'reviewed_by': self.env.uid, 'reviewed_at': fields.Datetime.now()})

            r._event('verified')



    def action_post_recovery(self):

        manager(self.env)

        self._lock()

        for r in self:

            if r.state != 'verified':

                raise UserError(_('Only verified transactions can be posted.'))

            r._validate()

            rate = 1.0

            if r.currency_id != r.company_currency_id:

                currencies = r.currency_id | r.company_currency_id

                rates = currencies._get_rates(r.company_id, r.recovery_date)

                if any(not rates.get(cur.id, (0, None))[1] or rates[cur.id][1] > r.recovery_date for cur in currencies):

                    raise UserError(_('Conversion pending: configure documented currency rates.'))

                rate = r.currency_id._convert(1, r.company_currency_id, r.company_id, r.recovery_date, round=False)

            r._put({'state': 'posted', 'exchange_rate': rate, 'rate_source': 'Odoo company dated currency rates' if r.currency_id != r.company_currency_id else 'Company currency',

                'company_amount': r.company_currency_id.round(r.amount * rate), 'posted_by': self.env.uid, 'posted_at': fields.Datetime.now()})

            r._event('posted')

            if r.reversal_of_id:

                original = r.reversal_of_id

                original.invalidate_recordset()

                if not original.effective_units and original.currency_id.is_zero(original.effective_amount):

                    original._put({'state': 'fully_reversed'})

            r.claim_id._close_recovery_activity('recovery-%s' % r.id)



    def action_cancel_recovery(self):

        self._lock()

        if any(r.state not in ('draft', 'pending') for r in self):

            raise UserError(_('Only unverified transactions can be cancelled.'))

        self._put({'state': 'cancelled'})

        self._event('cancelled')

        for r in self:

            r.claim_id._close_recovery_activity('recovery-%s' % r.id)



    def action_reverse_recovery(self):

        manager(self.env)

        self.ensure_one()

        self._lock()

        if self.state != 'posted' or self.recovery_type.endswith('reverse'):

            raise UserError(_('Select an original posted recovery.'))

        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'view_mode': 'form', 'target': 'current',

            'context': {'default_claim_id': self.claim_id.id, 'default_reversal_of_id': self.id,

                'default_currency_id': self.currency_id.id, 'default_recovery_type': 'cash_reverse' if self.recovery_type == 'cash' else 'inventory_reverse'}}





class RecoveryLine(models.Model):

    _name = 'gt.fba.recovery.line'
    _rec_names_search = ['merchant_sku', 'source_line_reference']

    @api.depends('merchant_sku', 'identity', 'source_line_reference', 'recovery_id.name')
    def _compute_display_name(self):
        for line in self:
            line.display_name = ' — '.join(filter(None, (line.recovery_id.name,
                line.merchant_sku or line.identity, line.source_line_reference)))

    _inherit = 'gt.fba.company.mixin'

    _description = 'Exact submitted SKU recovery allocation'

    recovery_id = fields.Many2one('gt.fba.recovery', required=True, check_company=True, ondelete='restrict', index=True)

    claim_id = fields.Many2one(related='recovery_id.claim_id', store=True)

    identity = fields.Char(required=True)

    quantity = fields.Float(required=True, digits=(20, 0))

    unit_cost = fields.Monetary(compute='_cost', currency_field='company_currency_id')

    currency_id = fields.Many2one(related='recovery_id.currency_id')

    cash_amount = fields.Monetary()

    original_line_id = fields.Many2one('gt.fba.recovery.line', check_company=True, ondelete='restrict')

    explanation = fields.Text(required=True)

    source_line_reference = fields.Char(required=True)



    @api.depends('identity', 'claim_id.submitted_revision_id')

    def _cost(self):

        for l in self:

            l.unit_cost = next((s['unit_cost'] for s in (l.claim_id.submitted_revision_id.snapshot or {}).get('lines', []) if s['identity'] == l.identity), 0)



    @api.constrains('quantity', 'cash_amount', 'identity', 'company_id', 'recovery_id')

    def _validate_identity(self):

        for l in self:

            whole(l.quantity, positive=False)

            if not math.isfinite(l.cash_amount) or l.cash_amount < 0 or l.company_id != l.recovery_id.company_id:

                raise ValidationError(_('Invalid cash or company allocation.'))

            if l.identity not in {s['identity'] for s in (l.claim_id.submitted_revision_id.snapshot or {}).get('lines', [])}:

                raise ValidationError(_('Identity is absent from the submitted claim.'))



    @api.model_create_multi

    def create(self, vals_list):

        operator(self.env)

        for vals in vals_list:

            if set(vals) - {'recovery_id', 'company_id', 'identity', 'quantity', 'cash_amount', 'original_line_id', 'explanation', 'source_line_reference', 'receipt_id', 'review_id', 'claim_line_id'}:

                raise AccessError(_('Allocation identity and analytical facts are controlled.'))

            whole(vals.get('quantity', 0), positive=False)

            if vals.get('claim_line_id'):

                submitted = self.env['gt.fba.claim.line'].browse(vals['claim_line_id'])

                submitted.check_access('read')

                if submitted.claim_id.id != self.env['gt.fba.recovery'].browse(vals['recovery_id']).claim_id.id or vals.get('identity') and vals['identity'] != submitted.identity:

                    raise ValidationError(_('Select an exact submitted SKU from this claim.'))

                vals['identity'] = submitted.identity

            r = self.env['gt.fba.recovery'].browse(vals['recovery_id'])

            r._lock()

            if r.state != 'draft':

                raise AccessError(_('Only draft allocations may be created.'))

            if vals.get('company_id', r.company_id.id) != r.company_id.id:

                raise ValidationError(_('Allocation company must match its recovery.'))

            vals['company_id'] = r.company_id.id

        return super(RecoveryLine, clean_defaults(self)).create(vals_list)



    def write(self, vals):

        if 'quantity' in vals:

            whole(vals['quantity'], positive=False)

        self.recovery_id._lock()

        if any(r.state != 'draft' for r in self.recovery_id) or set(vals) - {'identity', 'quantity', 'cash_amount', 'original_line_id', 'explanation', 'source_line_reference', 'receipt_id', 'review_id', 'claim_line_id'}:

            raise AccessError(_('Posted or reviewed allocations are immutable.'))

        return super().write(vals)



    def unlink(self):

        self.recovery_id._lock()

        if any(r.state != 'draft' for r in self.recovery_id):

            raise AccessError(_('Retain reviewed allocations.'))

        return super().unlink()





class RecoveryEvent(models.Model):

    _name = 'gt.fba.recovery.event'

    _inherit = 'gt.fba.calculated.mixin'

    _description = 'Immutable recovery audit event'

    recovery_id = fields.Many2one('gt.fba.recovery', required=True, check_company=True, ondelete='restrict')

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict')

    kind = fields.Char(required=True)

    user_id = fields.Many2one('res.users', required=True)

    event_date = fields.Datetime(required=True)





class RecoveryClaim(models.Model):

    _inherit = 'gt.fba.claim'

    recovery_ids = fields.One2many('gt.fba.recovery', 'claim_id')

    recovery_summary = fields.Json(compute='_compute_recovery_summary')



    def _recovery_by_identity(self):

        self.ensure_one()

        self._allowed_company()

        totals = {s['identity']: {'submitted': s['approved_qty'], 'cost': s['unit_cost'], 'inventory': 0, 'cash': 0, 'recovered': 0}

                  for s in self._effective_baseline()}

        for r in self.recovery_ids.filtered(lambda r: r.state in ('posted', 'fully_reversed')):

            for l in r.line_ids:

                row = totals[l.identity]

                key = 'cash' if r.recovery_type.startswith('cash') else 'inventory'

                row[key] += l.quantity * (-1 if r.recovery_type.endswith('reverse') else 1)

        for row in totals.values():

            row['recovered'] = row['inventory'] + row['cash']

            row['unresolved'] = row['submitted'] - row['recovered']

            if min(row['inventory'], row['cash'], row['unresolved']) < 0:

                raise ValidationError(_('Recovery ledger inconsistency requires investigation.'))

        return totals



    @api.depends('recovery_ids.state', 'recovery_ids.company_amount', 'submitted_revision_id')

    def _compute_recovery_summary(self):

        for c in self:

            rows = c._recovery_by_identity().values()

            submitted = sum(r['submitted'] for r in rows)

            recovered = sum(r['recovered'] for r in rows)

            posted = c.recovery_ids.filtered(lambda r: r.state in ('posted', 'fully_reversed'))

            c.recovery_summary = {'submitted': submitted, 'recovered': recovered, 'unresolved': submitted - recovered,

                'percentage': 100 * recovered / submitted if submitted else 0,

                'unresolved_cost': sum(r['unresolved'] * r['cost'] for r in rows),

                'inventory_cost': sum(r['inventory'] * r['cost'] for r in rows),

                'cash_unit_cost': sum(r['cash'] * r['cost'] for r in rows),

                'net_cash': sum(r.company_amount * (-1 if r.recovery_type == 'cash_reverse' else 1) for r in posted if r.recovery_type.startswith('cash'))}



