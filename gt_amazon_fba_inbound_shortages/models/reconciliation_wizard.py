"""Native transient input forms; decisions persist only through guarded services."""
import json
from odoo import fields, models, _
from odoo.exceptions import AccessError, UserError
from .common import manager
from .receipt import operator
from .reconciliation import STATUS, REASONS


class StatusWizard(models.TransientModel):
    _name = 'gt.fba.status.wizard'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Verify Amazon receiving status provenance'

    shipment_id = fields.Many2one('gt.fba.shipment', required=True, check_company=True)
    status = fields.Selection(STATUS, required=True)
    observed_at = fields.Datetime(required=True, default=fields.Datetime.now)
    provenance = fields.Text(required=True)

    def action_verify(self):
        self.ensure_one()
        manager(self.env)
        self.check_access('write')
        self._allowed_company()
        if self.company_id != self.shipment_id.company_id:
            raise AccessError(_('Status and shipment companies disagree.'))
        with self.env.cr.savepoint():
            self.shipment_id._observe_status(self.status, self.observed_at, self.provenance, True)
        return {'type': 'ir.actions.act_window_close'}


class InvestigationWizard(models.TransientModel):
    _name = 'gt.fba.investigation.wizard'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Record investigation note or manager decision'

    reconciliation_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True)
    decision = fields.Selection([('note', 'Investigation Note'), ('reviewed', 'Review Investigation'),
        ('ready', 'Mark Ready for Claim Preparation'), ('withdrawn', 'Withdraw Readiness')], required=True, default='note')
    reason = fields.Selection(REASONS, required=True, default='unknown')
    notes = fields.Text(required=True)
    owner_id = fields.Many2one('res.users', required=True, default=lambda s: s.env.user)

    def action_record(self):
        self.ensure_one()
        operator(self.env)
        self.check_access('write')
        self._allowed_company()
        if self.company_id != self.reconciliation_id.company_id:
            raise AccessError(_('Review and reconciliation companies disagree.'))
        with self.env.cr.savepoint():
            self.reconciliation_id._record_review(self.decision, self.notes, self.reason, self.owner_id.id)
        return {'type': 'ir.actions.act_window_close'}


class ComparisonWizard(models.TransientModel):
    _name = 'gt.fba.comparison.wizard'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Compare receipt observations (not recovery transactions)'

    current_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True)
    previous_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True)
    result = fields.Text(readonly=True)

    def action_compare(self):
        self.ensure_one()
        self.check_access('write')
        self._allowed_company()
        if self.company_id != self.current_id.company_id or self.company_id != self.previous_id.company_id:
            raise AccessError(_('Comparison versions must belong to this company.'))
        self.result = json.dumps(self.current_id.comparison(self.previous_id.id), indent=2)
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new'}
