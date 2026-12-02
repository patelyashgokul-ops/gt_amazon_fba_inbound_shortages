import math

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

PREFIX = 'gt_amazon_fba_inbound_shortages.'


def manager(env):
    if not env.su and not env.user.has_group(PREFIX + 'group_manager'):
        raise AccessError(env._('An authorized FBA manager is required.'))


def whole(value, label='Quantity', positive=True):
    if not math.isfinite(value) or (value <= 0 if positive else value < 0) or abs(value - round(value)) > 1e-7:
        raise ValidationError('%s must be a %s whole number.' % (label, 'positive' if positive else 'nonnegative'))


def trimmed(vals, names):
    vals = dict(vals)
    for name in names:
        if isinstance(vals.get(name), str):
            vals[name] = vals[name].strip()
    return vals


class CompanyModel(models.AbstractModel):
    _name = 'gt.fba.company.mixin'
    _description = 'FBA company ownership'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True)

    def _allowed_company(self):
        self.check_access('read')
        if any(r.company_id not in self.env.companies for r in self):
            raise AccessError(_('The record company is outside your allowed companies.'))

    @api.constrains('company_id')
    def _company_constraint(self):
        self._allowed_company()


class ChildModel(models.AbstractModel):
    _name = 'gt.fba.child.mixin'
    _inherit = 'gt.fba.company.mixin'
    _description = 'FBA shipment child protections'

    def _parents(self):
        return self.mapped('shipment_id')

    def _guard(self):
        self.check_access('write')
        parents = self._parents()
        parents._lock()
        if any(p.state != 'draft' for p in parents):
            raise UserError(_('Only draft shipment data can be edited.'))

    @api.model_create_multi
    def create(self, vals_list):
        parents = self.env['gt.fba.shipment'].browse([v['shipment_id'] for v in vals_list if v.get('shipment_id')])
        parents._lock()
        if any(p.state != 'draft' for p in parents):
            raise UserError(_('Only draft shipment data can be created.'))
        return super().create(vals_list)

    def write(self, vals):
        self._guard()
        if {'shipment_id', 'company_id', 'carton_id'} & vals.keys():
            raise UserError(_('Parent and company reassignment are prohibited; recreate the draft item.'))
        return super().write(vals)

    def unlink(self):
        self._guard()
        return super().unlink()
