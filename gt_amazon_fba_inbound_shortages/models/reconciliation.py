"""Versioned reconciliation and audited internal investigation decisions."""
import json
from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import manager
from .receipt import operator, clean_defaults
from . import reconciliation_engine as engine

CLASSIFICATIONS = [('pending', 'Receipt Data Pending'), ('receiving', 'Receiving in Progress'),
    ('incomplete', 'Incomplete Receipt Coverage'), ('matched', 'Fully Matched'),
    ('provisional', 'Provisional Shortage'), ('shortage', 'Shortage Requires Investigation'),
    ('overage', 'Overage Requires Investigation'), ('mixed', 'Mixed Discrepancies'),
    ('status_verification', 'Status Verification Required'), ('manual_investigation', 'Cancelled: Manual Investigation Required')]
STATUS = [(k, v) for k, v in [('unknown', 'Unknown'), ('in_transit', 'In Transit'), ('delivered', 'Delivered'),
    ('checked_in', 'Checked In'), ('receiving', 'Receiving'), ('closed', 'Closed'), ('cancelled', 'Cancelled')]]
REASONS = [(k, v) for k, v in [('pending', 'Pending Amazon receiving'), ('carrier', 'Carrier delivery discrepancy'),
    ('packing', 'Carton packing discrepancy'), ('label', 'Incorrect SKU labeling'), ('identity', 'Possible shipment identity mismatch'),
    ('correction', 'Amazon report correction pending'), ('unknown', 'Unknown cause'), ('other', 'Other documented reason')]]


class Immutable(models.AbstractModel):
    _name = 'gt.fba.calculated.mixin'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Server-created immutable analytical records'

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Use the controlled calculation or review action.'))

    def write(self, vals):
        raise AccessError(_('Calculated facts and audit history are immutable.'))

    def unlink(self):
        raise AccessError(_('Analytical and review history cannot be deleted.'))

    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        if any(self._fields.get(a.split(':')[0]) and self._fields[a.split(':')[0]].type == 'monetary' for a in aggregates):
            if len(super()._read_group(domain, ['company_id'], ['__count'])) > 1:
                raise UserError(_('Monetary analysis must be restricted to one company and its currency.'))
        return super()._read_group(domain, groupby, aggregates, having, offset, limit, order)

    def _insert(self, vals):
        operator(self.env)
        return super(Immutable, clean_defaults(self)).create(vals)

    def _update(self, vals):
        return super().write(vals)


class StatusObservation(models.Model):
    _name = 'gt.fba.status.observation'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Immutable Amazon status observation'
    _order = 'id desc'

    shipment_id = fields.Many2one('gt.fba.shipment', required=True, check_company=True, ondelete='restrict')
    status = fields.Selection(STATUS, required=True)
    observed_at = fields.Datetime(required=True)
    provenance = fields.Text(required=True)
    verified = fields.Boolean()
    observed_by = fields.Many2one('res.users', required=True)


class Reconciliation(models.Model):
    _name = 'gt.fba.reconciliation'
    _inherit = ['gt.fba.calculated.mixin', 'mail.thread']
    _description = 'Immutable SKU receipt reconciliation'
    _order = 'version desc, id desc'

    name = fields.Char(required=True)
    shipment_id = fields.Many2one('gt.fba.shipment', required=True, check_company=True, ondelete='restrict')
    account_id = fields.Many2one(related='shipment_id.account_id', store=True)
    marketplace_identifier = fields.Char(related='shipment_id.marketplace_identifier', store=True)
    amazon_shipment_id = fields.Char(related='shipment_id.amazon_shipment_id', store=True)
    user_id = fields.Many2one('res.users', string='Investigation owner')
    dispatch_date = fields.Date(related='shipment_id.dispatch_date', store=True)
    currency_id = fields.Many2one('res.currency', required=True)
    dispatch_fingerprint = fields.Char(required=True)
    dispatch_snapshot = fields.Json(required=True)
    receipt_id = fields.Many2one('gt.fba.import.batch', required=True, check_company=True, ondelete='restrict')
    receipt_version = fields.Integer(required=True)
    report_asof = fields.Datetime(required=True)
    version = fields.Integer(required=True)
    rules_version = fields.Char(required=True)
    previous_id = fields.Many2one('gt.fba.reconciliation', check_company=True, ondelete='restrict')
    fingerprint = fields.Char(required=True, index=True)
    calculated_at = fields.Datetime(required=True)
    calculated_by = fields.Many2one('res.users', required=True)
    coverage_type = fields.Selection([('full', 'Full snapshot'), ('partial', 'Partial snapshot')], required=True)
    coverage_status = fields.Selection([('complete', 'Complete'), ('incomplete', 'Incomplete')], required=True)
    status_observation_id = fields.Many2one('gt.fba.status.observation', check_company=True, ondelete='restrict')
    amazon_status = fields.Selection(STATUS, required=True)
    status_observed_at = fields.Datetime()
    status_provenance = fields.Text()
    status_verified = fields.Boolean()
    state = fields.Selection([('current', 'Current'), ('superseded', 'Superseded')], required=True, index=True)
    classification = fields.Selection(CLASSIFICATIONS, required=True, index=True)
    readiness = fields.Selection([('pending', 'Awaiting Manager Review'), ('reviewed', 'Investigation Reviewed'),
        ('ready', 'Reviewed for Claim Preparation'), ('withdrawn', 'Readiness Withdrawn')], default='pending', required=True, tracking=True)
    cost_complete = fields.Boolean()
    exposure_completeness = fields.Selection([('complete', 'Complete estimated exposure'), ('partial', 'Known partial estimated exposure'),
        ('unavailable', 'Unavailable estimated exposure')], required=True)
    quantity_summary = fields.Text()
    line_ids = fields.One2many('gt.fba.reconciliation.line', 'reconciliation_id')
    shortage_line_ids = fields.One2many('gt.fba.reconciliation.line', 'reconciliation_id', domain=[('shortage_qty', '>', 0)])
    overage_line_ids = fields.One2many('gt.fba.reconciliation.line', 'reconciliation_id', domain=[('overage_qty', '>', 0)])
    unreported_line_ids = fields.One2many('gt.fba.reconciliation.line', 'reconciliation_id', domain=[('unreported', '=', True)])
    review_ids = fields.One2many('gt.fba.investigation.review', 'reconciliation_id')
    review_id = fields.Many2one('gt.fba.investigation.review', string='Latest manager decision', ondelete='restrict')
    review_age = fields.Integer(compute='_age')

    dispatched_units = fields.Float(digits=(20, 0), readonly=True)
    received_units = fields.Float(digits=(20, 0), readonly=True, string='Explicitly reported received units')
    matched_units = fields.Float(digits=(20, 0), readonly=True)
    shortage_units = fields.Float(digits=(20, 0), readonly=True, string='Known shortage units')
    overage_units = fields.Float(digits=(20, 0), readonly=True)
    unexpected_units = fields.Float(digits=(20, 0), readonly=True)
    unreported_units = fields.Float(digits=(20, 0), readonly=True)
    matched_count = fields.Integer(readonly=True)
    shortage_count = fields.Integer(readonly=True)
    overage_count = fields.Integer(readonly=True)
    unreported_count = fields.Integer(readonly=True)
    unexpected_count = fields.Integer(readonly=True)
    dispatched_identity_count = fields.Integer(readonly=True)
    reported_identity_count = fields.Integer(readonly=True)
    unreported_identity_count = fields.Integer(readonly=True)
    affected_identity_count = fields.Integer(readonly=True)
    dispatch_unit_coverage_pct = fields.Float(readonly=True, aggregator=False)
    sku_coverage_pct = fields.Float(readonly=True, aggregator=False)
    matched_dispatch_pct = fields.Float(readonly=True, aggregator=False)
    known_shortage_pct = fields.Float(readonly=True, aggregator=False)
    sku_matching_pct = fields.Float(readonly=True, aggregator=False)
    known_exposure = fields.Monetary(readonly=True)
    frozen_dispatch_cost = fields.Monetary(readonly=True)

    _one_current = models.UniqueIndex("(shipment_id) WHERE state = 'current'", 'Only one current reconciliation per shipment.')
    _version_unique = models.Constraint('UNIQUE(shipment_id, version)', 'Reconciliation version already exists.')
    _fingerprint_unique = models.Constraint('UNIQUE(shipment_id, fingerprint)', 'Calculation inputs already reconciled.')

    @api.depends('review_id.reviewed_at')
    def _age(self):
        for r in self:
            r.review_age = (fields.Datetime.now() - r.review_id.reviewed_at).days if r.review_id else 0

    def _validate_ready(self, check_review=False):
        self.ensure_one()
        self._allowed_company()
        s = self.shipment_id
        if self.state != 'current' or s.current_reconciliation_id != self or s.effective_receipt_id != self.receipt_id:
            raise UserError(_('Select the exact current reconciliation; this review is stale.'))
        s._validate_frozen_basis()
        if self.dispatch_fingerprint != s.fingerprint or self.status_observation_id != s.status_observation_id:
            raise UserError(_('Dispatch or status observations changed. Reconcile and review the new version.'))
        if self.coverage_status != 'complete' or not self.cost_complete or self.exposure_completeness != 'complete' or not self.shortage_units:
            raise UserError(_('Readiness requires complete coverage, verified frozen costs and a known shortage.'))
        if not self.status_verified or self.amazon_status != 'closed':
            raise UserError(_('A manager-verified Closed Amazon status observation is required.'))
        if self.receipt_id.state != 'applied' or any(l.validation_status != 'valid' or l.mapping_status not in ('exact', 'unexpected') for l in self.receipt_id.line_ids):
            raise UserError(_('The source receipt snapshot is no longer applicable.'))
        pending = s.receipt_import_ids.filtered(lambda b: b.state not in ('applied', 'superseded', 'rejected') and
            (not b.report_asof or b.report_asof >= self.report_asof))
        if pending:
            raise UserError(_('Process or reject newer or undated receipt imports before investigation readiness.'))
        if check_review and (self.readiness != 'ready' or not self.review_id or self.review_id.decision != 'ready' or
                             self.review_id.status_observation_id != self.status_observation_id):
            raise UserError(_('Fresh manager review of this exact version is required.'))
        return True

    def _record_review(self, decision, notes, reason, owner):
        self.ensure_one()
        operator(self.env)
        self.shipment_id._lock()
        self.invalidate_recordset()
        if self.state != 'current' or self.shipment_id.current_reconciliation_id != self:
            raise UserError(_('Superseded reconciliations cannot authorize current investigation decisions.'))
        if not notes or not notes.strip() or len(notes) > 8192 or reason not in dict(REASONS):
            raise UserError(_('Provide a documented reason and investigation notes (up to 8192 characters).'))
        if decision != 'note':
            manager(self.env)
        if decision == 'ready':
            self._validate_ready()
        if decision not in ('note', 'reviewed', 'ready', 'withdrawn'):
            raise ValidationError(_('Invalid investigation decision.'))
        owner = self.env['res.users'].browse(owner)
        if not owner or self.company_id not in owner.company_ids:
            raise ValidationError(_('The investigation owner must belong to the shipment company.'))
        review = self.env['gt.fba.investigation.review']._insert(dict(company_id=self.company_id.id,
            reconciliation_id=self.id, status_observation_id=self.status_observation_id.id,
            receipt_id=self.receipt_id.id, reviewed_by=self.env.uid, reviewed_at=fields.Datetime.now(),
            decision=decision, notes=notes.strip(), reason=reason, owner_id=owner.id))
        values = {'user_id': owner.id}
        if decision != 'note':
            values.update(readiness=decision, review_id=review.id)
        self._update(values)
        self.message_post(body=_('Internal investigation decision: %s. %s. No Amazon claim or entitlement created.') % (decision, notes))
        return True

    def action_review(self):
        self.ensure_one()
        operator(self.env)
        self._allowed_company()
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.investigation.wizard', 'view_mode': 'form',
                'target': 'new', 'context': {'default_reconciliation_id': self.id, 'default_company_id': self.company_id.id}}

    def comparison(self, previous_id):
        self.ensure_one()
        self._allowed_company()
        previous = self.browse(previous_id)
        previous._allowed_company()
        if previous.shipment_id != self.shipment_id or previous.currency_id != self.currency_id:
            raise ValidationError(_('Compare versions of the same shipment and currency.'))
        old = {l.canonical_identity: l for l in previous.line_ids}
        new = {l.canonical_identity: l for l in self.line_ids}
        rows = []
        for identity in sorted(old.keys() | new.keys()):
            a, b = old.get(identity), new.get(identity)
            known = bool(a and b and a.received_known and b.received_known)
            rows.append({'identity': identity, 'merchant_sku': (b or a).merchant_sku,
                'fnsku': (b or a).fnsku, 'product_id': (b or a).product_id.id, 'previous_received': a.received_qty if a and a.received_known else None,
                'current_received': b.received_qty if b and b.received_known else None,
                'previous_shortage': a.shortage_qty if a and a.received_known else None,
                'current_shortage': b.shortage_qty if b and b.received_known else None,
                'received_change': b.received_qty-a.received_qty if known else None,
                'shortage_change': b.shortage_qty-a.shortage_qty if known else None,
                'overage_change': b.overage_qty-a.overage_qty if known else None,
                'exposure_change': b.exposure-a.exposure if known and a.exposure_available and b.exposure_available else None})
        return {'previous_version': previous.version, 'current_version': self.version,
                'previous_asof': str(previous.report_asof), 'current_asof': str(self.report_asof),
                'previous_status': previous.amazon_status, 'current_status': self.amazon_status,
                'previous_coverage': previous.coverage_status, 'current_coverage': self.coverage_status,
                'previous_unit_coverage': previous.dispatch_unit_coverage_pct,
                'current_unit_coverage': self.dispatch_unit_coverage_pct, 'rows': rows,
                'notice': 'Changes are receipt observations, not verified recovery transactions. null means Unknown.'}

    def action_compare(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.comparison.wizard', 'view_mode': 'form',
                'target': 'new', 'context': {'default_current_id': self.id, 'default_previous_id': self.previous_id.id,
                                           'default_company_id': self.company_id.id}}

    def validate_investigation_ready(self):
        self.ensure_one()
        self.shipment_id._lock()
        return self._validate_ready(check_review=True)

    def investigation_contract(self):
        """Phase 4 must revalidate in its own transaction before using this exact version."""
        self.shipment_id._lock()
        self._validate_ready(check_review=True)
        return {'company_id': self.company_id.id, 'currency_id': self.currency_id.id,
            'account_id': self.account_id.id, 'marketplace': self.marketplace_identifier,
            'shipment_id': self.shipment_id.id, 'amazon_shipment_id': self.amazon_shipment_id,
            'dispatch_snapshot': self.dispatch_snapshot, 'dispatch_fingerprint': self.dispatch_fingerprint,
            'receipt_id': self.receipt_id.id, 'reconciliation_id': self.id, 'version': self.version,
            'reviewed_reconciliation_id': self.review_id.reconciliation_id.id,
            'amazon_status': self.amazon_status, 'status_observation_id': self.status_observation_id.id,
            'status_provenance': self.status_provenance, 'status_observed_at': str(self.status_observed_at),
            'report_asof': str(self.report_asof), 'coverage': self.coverage_status, 'readiness': self.readiness,
            'review_owner': self.review_id.owner_id.id, 'reviewed_by': self.review_id.reviewed_by.id,
            'reviewed_at': str(self.review_id.reviewed_at), 'notes': self.review_ids.mapped('notes'),
            'shortages': [dict(identity=l.canonical_identity, product_id=l.product_id.id,
                shortage_qty=l.shortage_qty, unit_cost=l.unit_cost, exposure=l.exposure,
                merchant_sku=l.merchant_sku, fnsku=l.fnsku, asin=l.asin, cost_source=l.cost_source,
                cost_capture_date=l.cost_capture_date, cost_verified=l.cost_verified,
                carton_ids=l.carton_ids.ids, stock_transfer_ids=l.picking_ids.ids,
                receipt_line_ids=l.receipt_line_ids.ids, shipment_line_id=l.shipment_line_id.id)
                for l in self.line_ids if l.shortage_qty]}


class ReconciliationLine(models.Model):
    _name = 'gt.fba.reconciliation.line'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Frozen reconciliation SKU facts'
    _order = 'canonical_identity, id'

    reconciliation_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True, ondelete='restrict')
    shipment_id = fields.Many2one(related='reconciliation_id.shipment_id', store=True)
    account_id = fields.Many2one(related='reconciliation_id.account_id', store=True)
    marketplace_identifier = fields.Char(related='reconciliation_id.marketplace_identifier', store=True)
    currency_id = fields.Many2one(related='reconciliation_id.currency_id', store=True)
    state = fields.Selection(related='reconciliation_id.state', store=True)
    investigation_classification = fields.Selection(related='reconciliation_id.classification', string='Investigation classification', store=True)
    report_asof = fields.Datetime(related='reconciliation_id.report_asof', store=True)
    user_id = fields.Many2one(related='reconciliation_id.user_id', store=True)
    shipment_line_id = fields.Many2one('gt.fba.shipment.line', check_company=True, ondelete='restrict')
    receipt_line_ids = fields.Many2many('gt.fba.import.line', string='Original receipt rows')
    carton_ids = fields.Many2many('gt.fba.carton', string='Dispatch cartons (no loss attribution)')
    picking_ids = fields.Many2many('stock.picking', string='Source transfers')
    canonical_identity = fields.Char(required=True, index=True)
    merchant_sku = fields.Char()
    fnsku = fields.Char()
    asin = fields.Char()
    product_id = fields.Many2one('product.product', check_company=True, ondelete='restrict')
    description = fields.Char()
    received_known = fields.Boolean()
    coverage_status = fields.Selection([('reported', 'Explicitly Reported'), ('unreported', 'Not Reported / Unknown')])
    explicit_zero = fields.Boolean()
    unexpected = fields.Boolean()
    unreported = fields.Boolean()
    unit_cost = fields.Float(digits='Product Price', aggregator=False)
    cost_verified = fields.Boolean()
    cost_available = fields.Boolean()
    cost_source = fields.Char()
    cost_capture_date = fields.Char()
    exposure = fields.Monetary(string='Known estimated shortage exposure')
    exposure_available = fields.Boolean()
    classification = fields.Selection([(k, v) for k, v in [('matched', 'Matched'), ('shortage', 'Shortage'),
        ('overage', 'Overage'), ('unexpected', 'Unexpected Receipt'), ('unreported', 'Unreported')]], required=True)
    explanation = fields.Text()
    received_display = fields.Char(compute='_display_received')
    variance_display = fields.Char(compute='_display_received')
    shortage_display = fields.Char(compute='_display_received', string='Known shortage units')
    overage_display = fields.Char(compute='_display_received', string='Overage units')
    exposure_display = fields.Char(compute='_display_received', string='Known estimated shortage exposure')

    dispatched_qty = fields.Integer(readonly=True)
    received_qty = fields.Integer(readonly=True, string='Known received units')
    matched_qty = fields.Integer(readonly=True)
    variance = fields.Integer(readonly=True)
    shortage_qty = fields.Integer(readonly=True, string='Known shortage units')
    overage_qty = fields.Integer(readonly=True)

    _identity_unique = models.Constraint('UNIQUE(reconciliation_id, canonical_identity)', 'Duplicate reconciliation identity.')

    @api.depends('received_known', 'received_qty', 'variance', 'shortage_qty', 'overage_qty', 'exposure', 'exposure_available', 'currency_id')
    def _display_received(self):
        for l in self:
            l.received_display = str(l.received_qty) if l.received_known else 'Not Reported / Unknown'
            l.variance_display = str(l.variance) if l.received_known else 'Unknown'
            l.shortage_display = str(l.shortage_qty) if l.received_known else 'Unknown'
            l.overage_display = str(l.overage_qty) if l.received_known else 'Unknown'
            l.exposure_display = ('%s %.*f' % (l.currency_id.name, l.currency_id.decimal_places, l.exposure)) if l.exposure_available else 'Unknown'


class InvestigationReview(models.Model):
    _name = 'gt.fba.investigation.review'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Append-only internal investigation review history'
    _order = 'id desc'

    reconciliation_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True, ondelete='restrict')
    shipment_id = fields.Many2one(related='reconciliation_id.shipment_id', store=True)
    receipt_id = fields.Many2one('gt.fba.import.batch', required=True, check_company=True, ondelete='restrict')
    status_observation_id = fields.Many2one('gt.fba.status.observation', check_company=True, ondelete='restrict')
    reviewed_by = fields.Many2one('res.users', required=True)
    reviewed_at = fields.Datetime(required=True)
    owner_id = fields.Many2one('res.users', required=True)
    decision = fields.Selection([('note', 'Investigation Note'), ('reviewed', 'Investigation Reviewed'),
        ('ready', 'Reviewed for Claim Preparation'), ('withdrawn', 'Readiness Withdrawn')], required=True)
    reason = fields.Selection(REASONS, required=True)
    notes = fields.Text(required=True)

class ReconciliationShipment(models.Model):
    _inherit = 'gt.fba.shipment'

    current_reconciliation_id = fields.Many2one('gt.fba.reconciliation', readonly=True, copy=False, ondelete='restrict')
    latest_complete_reconciliation_id = fields.Many2one('gt.fba.reconciliation', readonly=True, copy=False, ondelete='restrict')
    status_observation_id = fields.Many2one('gt.fba.status.observation', readonly=True, copy=False, ondelete='restrict')
    reconciliation_ids = fields.One2many('gt.fba.reconciliation', 'shipment_id')
    reconciliation_count = fields.Integer(compute='_reconciliation_count')
    reconciliation_shortage = fields.Float(digits=(20, 0), related='current_reconciliation_id.shortage_units')
    reconciliation_overage = fields.Float(digits=(20, 0), related='current_reconciliation_id.overage_units')
    reconciliation_unreported = fields.Float(digits=(20, 0), related='current_reconciliation_id.unreported_units')
    reconciliation_exposure = fields.Monetary(related='current_reconciliation_id.known_exposure')
    reconciliation_coverage = fields.Float(related='current_reconciliation_id.dispatch_unit_coverage_pct')
    reconciliation_classification = fields.Selection(CLASSIFICATIONS, compute='_summary_classification')
    reconciliation_date = fields.Datetime(related='current_reconciliation_id.calculated_at')

    @api.depends('current_reconciliation_id.classification')
    def _summary_classification(self):
        for s in self:
            s.reconciliation_classification = s.current_reconciliation_id.classification or 'pending'

    @api.depends('reconciliation_ids')
    def _reconciliation_count(self):
        for s in self:
            s.reconciliation_count = len(s.reconciliation_ids)

    @staticmethod
    def _protected():
        from .receipt import ReceiptShipment
        return ReceiptShipment._protected() | {'current_reconciliation_id', 'latest_complete_reconciliation_id', 'status_observation_id'}

    def _set_reconciliation_pointers(self, vals):
        from .shipment import Shipment
        return super(Shipment, self).write(vals)

    def write(self, vals):
        with self.env.cr.savepoint():
            result = super().write(vals)
            if 'amazon_status' in vals:
                operator(self.env)
                for s in self:
                    s._observe_status(vals['amazon_status'], fields.Datetime.now(),
                        'Internal shipment status edit; not independently verified Amazon provenance.', False)
            return result

    def _observe_status(self, status, observed_at, provenance, verified):
        self.ensure_one()
        operator(self.env)
        self._lock()
        if verified:
            manager(self.env)
        if status not in dict(STATUS) or not provenance or not provenance.strip() or len(provenance) > 8192:
            raise ValidationError(_('Provide a valid status and bounded source provenance.'))
        observed_at = fields.Datetime.to_datetime(observed_at)
        if not observed_at or observed_at > fields.Datetime.now():
            raise ValidationError(_('The status observation must have an actual, non-future observation timestamp.'))
        if self.status_observation_id and observed_at < self.status_observation_id.observed_at:
            raise ValidationError(_('An older status observation cannot replace the current status.'))
        observation = self.env['gt.fba.status.observation']._insert(dict(company_id=self.company_id.id,
            shipment_id=self.id, status=status, observed_at=observed_at, provenance=provenance.strip(),
            verified=verified, observed_by=self.env.uid))
        self._set_reconciliation_pointers({'status_observation_id': observation.id, 'amazon_status': status})
        if self.effective_receipt_id:
            self._calculate_reconciliation()
        return observation

    def action_verify_amazon_status(self):
        self.ensure_one()
        manager(self.env)
        self._allowed_company()
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.status.wizard', 'view_mode': 'form',
                'target': 'new', 'context': {'default_shipment_id': self.id, 'default_company_id': self.company_id.id,
                                           'default_status': self.amazon_status}}

    def _validate_frozen_basis(self):
        self.ensure_one()
        self._allowed_company()
        snap = self.snapshot
        if self.state != 'frozen' or not snap or self._digest(snap) != self.fingerprint:
            raise ValidationError(_('A valid immutable dispatch snapshot is required.'))
        if snap['shipment_id'] != self.id or snap['company_id'] != self.company_id.id or snap['currency'] != self.currency_id.name or self.currency_id != self.company_id.currency_id:
            raise ValidationError(_('Frozen dispatch scope or company currency is inconsistent.'))
        frozen = {l['line_id']: l for l in snap['lines']}
        if len(frozen) != len(snap['lines']) or set(frozen) != set(self.line_ids.ids):
            raise ValidationError(_('Frozen dispatch line identities are inconsistent.'))
        for l in self.line_ids:
            f = frozen[l.id]
            if f.get('unit_cost') is not None and f['unit_cost'] != l.frozen_unit_cost:
                raise ValidationError(_('Frozen cost changed; explicit historical investigation is required.'))
            if any(f[k] != value for k, value in [('actual_qty', l.actual_qty), ('merchant_sku', l.merchant_sku),
                       ('fnsku', l.fnsku), ('product_id', l.product_id.id)]):
                raise ValidationError(_('Frozen dispatch facts changed; manager investigation is required.'))
        return frozen

    def _activate_receipt(self, batch):
        result = super()._activate_receipt(batch)
        self._calculate_reconciliation()
        return result

    def _calculate_reconciliation(self):
        self.ensure_one()
        operator(self.env)
        self._lock()
        frozen = self._validate_frozen_basis()
        batch = self.effective_receipt_id
        if not batch or batch.state != 'applied' or batch.shipment_id != self or batch.company_id != self.company_id or batch.account_id != self.account_id:
            raise UserError(_('Apply an authorized validated receipt snapshot before reconciliation.'))
        batch.check_access('read')
        if not batch.snapshot_version or not batch.report_asof or not batch.payload_fingerprint:
            raise ValidationError(_('Receipt snapshot provenance is incomplete.'))
        batch._source()  # verifies source attachment scope and checksum without reparsing
        if any(l.validation_status != 'valid' or not l.canonical_identity or l.mapping_status not in ('exact', 'unexpected') for l in batch.line_ids):
            raise ValidationError(_('Resolve all receipt mapping and validation conflicts first.'))
        observation = self.status_observation_id
        fingerprint = self._digest({'dispatch': self.fingerprint, 'receipt_id': batch.id,
            'receipt_version': batch.snapshot_version, 'receipt_fingerprint': batch.payload_fingerprint,
            'status_id': observation.id, 'rules': engine.RULES_VERSION, 'currency_rounding': self.currency_id.rounding})
        existing = self.env['gt.fba.reconciliation'].search([('shipment_id', '=', self.id), ('fingerprint', '=', fingerprint)], limit=1)
        if existing:
            if existing != self.current_reconciliation_id or existing.state != 'current':
                raise UserError(_('Historical inputs cannot silently reactivate a superseded result.'))
            return existing
        received = self.receipt_snapshot()
        identities = set()
        values = []
        for row in received['rows']:
            identity = row['identity']
            if identity in identities:
                raise ValidationError(_('Duplicate canonical SKU identity in receipt snapshot.'))
            identities.add(identity)
            f = frozen.get(row['shipment_line_id'])
            if row['shipment_line_id'] and not f:
                raise ValidationError(_('Receipt row refers to a different dispatch snapshot.'))
            source_line = self.line_ids.filtered(lambda l: l.id == row['shipment_line_id'])
            try:
                value = engine.compare(f['actual_qty'] if f else 0, row['received_qty'],
                    f.get('unit_cost') if f else None,
                    bool(f and source_line.cost_approved and f.get('cost_source') and f.get('cost_capture_date')), self.currency_id.round)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            value.update(company_id=self.company_id.id, canonical_identity=identity,
                shipment_line_id=row['shipment_line_id'], merchant_sku=f['merchant_sku'] if f else row['merchant_sku'],
                fnsku=f['fnsku'] if f else row['fnsku'], asin=f.get('asin') if f else batch.line_ids.filtered(lambda l: l.canonical_identity == identity)[:1].asin,
                product_id=row['product_id'], description=f.get('product_description', f['merchant_sku']) if f else row['merchant_sku'],
                cost_source=f.get('cost_source') if f else False, cost_capture_date=f.get('cost_capture_date') if f else False,
                coverage_status='reported' if row['received_qty'] is not None else 'unreported',
                receipt_line_ids=[Command.set(row['source_line_ids'])],
                carton_ids=[Command.set(source_line.carton_line_ids.carton_id.ids)],
                picking_ids=[Command.set(source_line.move_line_ids.picking_id.ids)],
                explanation='Not Reported: variance, shortage and exposure are unknown.' if row['received_qty'] is None else
                    'Whole sellable units: variance = dispatch - received; matched = min; shortage = max(variance, 0); overage = max(-variance, 0). Exposure uses rounded frozen cost; no cross-SKU offsets.')
            values.append(value)
        try:
            totals = engine.totals(values, self.currency_id.round)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        totals['frozen_dispatch_cost'] = self.snapshot.get('total_cost', totals['frozen_dispatch_cost'])
        coverage = 'complete' if batch.coverage_status == 'complete' and not totals['unreported_identity_count'] else 'incomplete'
        previous = self.current_reconciliation_id
        version = max(self.reconciliation_ids.mapped('version'), default=0) + 1
        status = observation.status if observation else 'unknown'
        header = dict(totals, name='%s/REC/%s' % (self.name, version), company_id=self.company_id.id,
            shipment_id=self.id, currency_id=self.currency_id.id, user_id=self.user_id.id,
            dispatch_fingerprint=self.fingerprint, dispatch_snapshot=self.snapshot,
            receipt_id=batch.id, receipt_version=batch.snapshot_version, report_asof=batch.report_asof,
            version=version, rules_version=engine.RULES_VERSION, previous_id=previous.id, fingerprint=fingerprint,
            calculated_at=fields.Datetime.now(), calculated_by=self.env.uid, coverage_type=batch.coverage,
            coverage_status=coverage, status_observation_id=observation.id, amazon_status=status,
            status_observed_at=observation.observed_at, status_provenance=observation.provenance,
            status_verified=observation.verified, state='current',
            classification=engine.classify(totals, coverage, status, observation.verified),
            quantity_summary='Known observation metrics; omitted identities are unknown. Estimated inventory cost exposure is not an approved reimbursement entitlement.')
        if previous:
            previous._update({'state': 'superseded'})
            previous.flush_recordset(['state'])
        result = self.env['gt.fba.reconciliation']._insert(header)
        self.env['gt.fba.reconciliation.line']._insert([dict(v, reconciliation_id=result.id) for v in values])
        pointers = {'current_reconciliation_id': result.id}
        if coverage == 'complete':
            pointers['latest_complete_reconciliation_id'] = result.id
        self._set_reconciliation_pointers(pointers)
        return result

    def action_reconcile_current_receipt(self):
        with self.env.cr.savepoint():
            result = self._calculate_reconciliation()
            return {'type': 'ir.actions.act_window', 'res_model': result._name, 'res_id': result.id, 'view_mode': 'form'}

    def action_current_reconciliation(self):
        self.ensure_one()
        self._allowed_company()
        if not self.current_reconciliation_id:
            raise UserError(_('No receipt reconciliation exists yet.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.reconciliation',
                'res_id': self.current_reconciliation_id.id, 'view_mode': 'form'}

    def action_review_discrepancies(self):
        self.ensure_one()
        operator(self.env)
        self._allowed_company()
        if not self.current_reconciliation_id:
            raise UserError(_('Reconcile the current receipt snapshot before reviewing discrepancies.'))
        return self.current_reconciliation_id.action_review()

    def action_reconciliation_history(self):
        self.ensure_one()
        self._allowed_company()
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.reconciliation', 'view_mode': 'list,form',
                'domain': [('shipment_id', '=', self.id)]}

    def action_shortage_lines(self):
        self.ensure_one()
        self._allowed_company()
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.reconciliation.line', 'view_mode': 'list,form',
                'domain': [('reconciliation_id', '=', self.current_reconciliation_id.id), ('shortage_qty', '>', 0)]}

    def current_investigation_ready(self):
        self.ensure_one()
        return self.current_reconciliation_id.investigation_contract()
