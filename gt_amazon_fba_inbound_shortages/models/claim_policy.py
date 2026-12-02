from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError, UserError
from .common import manager, whole
from .receipt import clean_defaults
from .claim_tools import CATEGORIES


class Policy(models.Model):
    _name = 'gt.fba.policy'
    _inherit = ['gt.fba.company.mixin', 'mail.thread']
    _description = 'Documented marketplace claim policy revision'

    name = fields.Char(required=True)
    marketplace_identifier = fields.Char(required=True, index=True)
    account_id = fields.Many2one('gt.fba.account', check_company=True, ondelete='restrict')
    category = fields.Selection([('inbound', 'Inbound shortage')], default='inbound', required=True)
    effective_start = fields.Date(required=True)
    effective_end = fields.Date()
    revision = fields.Char(required=True)
    active = fields.Boolean(default=True)
    verification = fields.Selection([('unverified', 'Unverified'), ('verified', 'Manager Verified')], default='unverified', required=True)
    source_url = fields.Char(string='Official source URL')
    source_reference = fields.Text(required=True)
    verified_by = fields.Many2one('res.users', readonly=True)
    verified_at = fields.Datetime(readonly=True)
    earliest_offset = fields.Integer(required=True)
    latest_offset = fields.Integer(required=True)
    anchor_type = fields.Selection([('dispatch', 'Actual dispatch date'), ('delivery', 'Verified carrier delivery date'),
        ('checkin', 'Verified Amazon check-in date'), ('closure', 'Verified shipment closure date'),
        ('other', 'Other explicitly verified date')], required=True)
    calendar_unit = fields.Selection([('days', 'Calendar days'), ('months', 'Calendar months (clamp month end)')], default='days', required=True)
    timezone = fields.Char(required=True, default='UTC')
    boundary_type = fields.Selection([('date', 'Marketplace date-only boundaries')], default='date', required=True)
    inclusive_start = fields.Boolean(default=True)
    inclusive_end = fields.Boolean(default=True)
    reminder_days = fields.Char(default='15,7,3,1,0', required=True, help='Internal activity thresholds; not an Amazon policy.')
    requirement_ids = fields.One2many('gt.fba.policy.requirement', 'policy_id')
    notes = fields.Text()

    _revision_unique = models.Constraint('UNIQUE(company_id, marketplace_identifier, account_id, revision)', 'Policy revision already exists.')

    @api.model_create_multi
    def create(self, vals_list):
        manager(self.env)
        for vals in vals_list:
            for key in ('earliest_offset', 'latest_offset'):
                if key in vals:
                    whole(vals[key], key, positive=False)
            if any(vals.get(k) for k in ('verified_by', 'verified_at')) or vals.get('verification', 'unverified') != 'unverified':
                raise AccessError(_('Use the documented manager verification action.'))
        return super(Policy, clean_defaults(self)).create(vals_list)

    def write(self, vals):
        manager(self.env)
        for key in ('earliest_offset', 'latest_offset'):
            if key in vals:
                whole(vals[key], key, positive=False)
        if {'verification', 'verified_by', 'verified_at', 'company_id'} & vals.keys():
            raise AccessError(_('Policy verification and company are controlled.'))
        self._lock_scope()
        if any(p.verification == 'verified' for p in self) and set(vals) - {'active'}:
            raise UserError(_('Create a new policy revision; verified policy facts are immutable.'))
        return super().write(vals)

    def unlink(self):
        manager(self.env)
        if any(p.verification == 'verified' for p in self):
            raise AccessError(_('Verified policies are retained. Archive the policy instead.'))
        return super().unlink()

    def _lock_scope(self):
        self._allowed_company()
        # Serialize policy verification and selection against company scope.
        for company_id in sorted(self.company_id.ids):
            self.env.cr.execute('SELECT pg_advisory_xact_lock(%s, %s)', [3904, company_id])
            # Row-version fence prevents phantom policy selection under REPEATABLE READ.
            self.env.cr.execute('UPDATE res_company SET id=id WHERE id=%s', [company_id])

    @api.constrains('effective_start', 'effective_end', 'earliest_offset', 'latest_offset', 'timezone', 'account_id', 'marketplace_identifier', 'reminder_days', 'inclusive_start', 'inclusive_end', 'active')
    def _validate_policy(self):
        for p in self:
            if p.earliest_offset < 0 or p.latest_offset < p.earliest_offset or (p.effective_end and p.effective_end < p.effective_start):
                raise ValidationError(_('Invalid policy date or offset range.'))
            if p.earliest_offset == p.latest_offset and not (p.inclusive_start and p.inclusive_end):
                raise ValidationError(_('Exclusive boundaries leave an empty policy window.'))
            try:
                ZoneInfo(p.timezone)
                days = [int(x) for x in p.reminder_days.split(',')]
                if not days or len(days) > 20 or any(d < 0 or d > 366 for d in days):
                    raise ValueError()
            except (ValueError, ZoneInfoNotFoundError):
                raise ValidationError(_('Use an IANA timezone and up to 20 reminder days between 0 and 366.'))
            if p.account_id and p.account_id.marketplace_identifier != p.marketplace_identifier:
                raise ValidationError(_('Policy marketplace must match the seller account.'))
        self._lock_scope()
        for p in self.filtered('active'):
            overlap = self.with_context(active_test=False).search([
                ('id', '!=', p.id), ('active', '=', True), ('company_id', '=', p.company_id.id),
                ('marketplace_identifier', '=', p.marketplace_identifier), ('account_id', '=', p.account_id.id or False),
                ('category', '=', p.category), ('effective_start', '<=', p.effective_end or '9999-12-31'),
                '|', ('effective_end', '=', False), ('effective_end', '>=', p.effective_start)])
            if overlap:
                raise ValidationError(_('Overlapping active policies in the same scope require manager resolution.'))

    def action_verify_policy(self):
        manager(self.env)
        self._lock_scope()
        self._validate_policy()
        for p in self:
            if not p.source_reference or not p.source_url or not p.requirement_ids:
                raise UserError(_('Document the official source, verification basis and evidence requirements.'))
        return super().write({'verification': 'verified', 'verified_by': self.env.uid, 'verified_at': fields.Datetime.now()})

    def _snapshot(self):
        self.ensure_one()
        return {k: (str(self[k]) if self._fields[k].type in ('date', 'datetime') else self[k]) for k in (
            'name', 'revision', 'marketplace_identifier', 'source_url', 'source_reference', 'verification',
            'verified_at', 'effective_start', 'effective_end', 'earliest_offset', 'latest_offset',
            'anchor_type', 'calendar_unit', 'timezone', 'inclusive_start', 'inclusive_end')}

    @api.model
    def _select(self, claim):
        policies = self.search([('company_id', '=', claim.company_id.id),
            ('marketplace_identifier', '=', claim.marketplace_identifier), ('category', '=', 'inbound'),
            ('effective_start', '<=', claim.creation_date), '|', ('effective_end', '=', False), ('effective_end', '>=', claim.creation_date),
            '|', ('account_id', '=', claim.account_id.id), ('account_id', '=', False)])
        policies = policies.filtered(lambda p: p.account_id) or policies
        if len(policies) > 1:
            raise UserError(_('Ambiguous policy selection; a manager must resolve the configuration.'))
        return policies


class PolicyRequirement(models.Model):
    _name = 'gt.fba.policy.requirement'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Policy evidence requirement'

    policy_id = fields.Many2one('gt.fba.policy', required=True, check_company=True, ondelete='restrict')
    name = fields.Char(required=True)
    category = fields.Selection(CATEGORIES, required=True)
    mandatory = fields.Boolean(default=True)
    scope = fields.Selection([('shipment', 'Shipment'), ('claim', 'Claim'), ('sku', 'SKU identity'), ('carton', 'Carton')], default='claim', required=True)
    alternative_allowed = fields.Boolean(help='Only when the documented policy expressly supports an alternative or non-applicability.')
    alternative_reference = fields.Text()

    def _guard(self):
        manager(self.env)
        self.policy_id._lock_scope()
        if any(p.verification == 'verified' for p in self.policy_id):
            raise AccessError(_('Requirements in verified policies are immutable.'))

    @api.model_create_multi
    def create(self, vals_list):
        self.env['gt.fba.policy'].browse([v['policy_id'] for v in vals_list]).requirement_ids._guard()
        for vals in vals_list:
            p = self.env['gt.fba.policy'].browse(vals['policy_id'])
            manager(self.env)
            p._lock_scope()
            if p.verification == 'verified':
                raise AccessError(_('Create a new policy revision.'))
        return super().create(vals_list)

    def write(self, vals):
        self._guard()
        if {'company_id', 'policy_id'} & vals.keys():
            raise AccessError(_('Requirement ownership is immutable.'))
        return super().write(vals)

    def unlink(self):
        self._guard()
        return super().unlink()

    @api.constrains('alternative_allowed', 'alternative_reference')
    def _alternative(self):
        if any(r.alternative_allowed and not r.alternative_reference for r in self):
            raise ValidationError(_('Document the policy source permitting alternatives.'))


class AccountClaimLimits(models.Model):
    _inherit = 'gt.fba.account'

    evidence_max_mb = fields.Integer(default=20, required=True, string='Evidence upload limit (MB)')
    package_max_files = fields.Integer(default=200, required=True, string='Package evidence count limit')
    package_max_mb = fields.Integer(default=100, required=True, string='Uncompressed and generated package limit (MB)')

    @api.constrains('evidence_max_mb', 'package_max_files', 'package_max_mb')
    def _claim_limits(self):
        for a in self:
            if not (1 <= a.evidence_max_mb <= 20 and 1 <= a.package_max_files <= 200 and 1 <= a.package_max_mb <= 100):
                raise ValidationError(_('Deployment limits must be within 1–20 MB per file, 1–200 documents, and 1–100 MB per package.'))
