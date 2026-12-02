import math

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from .common import whole, trimmed


class Carton(models.Model):
    _name = 'gt.fba.carton'
    _inherit = 'gt.fba.child.mixin'
    _description = 'FBA dispatch carton'
    _rec_name = 'identifier'

    shipment_id = fields.Many2one('gt.fba.shipment', required=True, ondelete='cascade', check_company=True)
    identifier = fields.Char(required=True)
    tracking_reference = fields.Char()
    weight = fields.Float()
    weight_unit = fields.Selection([('kg', 'kg'), ('lb', 'lb')], default='kg', required=True)
    length = fields.Float()
    width = fields.Float()
    height = fields.Float()
    dimension_unit = fields.Selection([('cm', 'cm'), ('in', 'in')], default='cm', required=True)
    packing_date = fields.Date(default=fields.Date.context_today)
    packed_by_id = fields.Many2one('res.users', default=lambda s: s.env.user, check_company=True)
    notes = fields.Text()
    content_ids = fields.One2many('gt.fba.carton.line', 'carton_id')
    packed_units = fields.Float(compute='_compute_packed')
    shipment_state = fields.Selection(related='shipment_id.state')
    _identifier_unique = models.Constraint('UNIQUE(shipment_id, identifier)', 'Carton identifier must be unique within the shipment.')

    @api.depends('content_ids.quantity')
    def _compute_packed(self):
        for r in self:
            r.packed_units = sum(r.content_ids.mapped('quantity'))

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([trimmed(v, ['identifier']) for v in vals_list])

    def write(self, vals):
        return super().write(trimmed(vals, ['identifier']))

    @api.constrains('shipment_id', 'company_id', 'identifier', 'weight', 'length', 'width', 'height', 'packed_by_id')
    def _validate_carton(self):
        for r in self:
            if r.shipment_id.company_id != r.company_id:
                raise ValidationError(_('Carton company must match its shipment.'))
            if not r.identifier:
                raise ValidationError(_('Carton identifier cannot be blank.'))
            if any(not math.isfinite(d) or d < 0 for d in [r.weight, r.length, r.width, r.height]):
                raise ValidationError(_('Provided weights and dimensions must be positive.'))
            if any([r.length, r.width, r.height]) and not all(d > 0 for d in [r.length, r.width, r.height]):
                raise ValidationError(_('Provide all three positive dimensions, or leave all dimensions empty.'))
            if r.packed_by_id and r.company_id not in r.packed_by_id.company_ids:
                raise ValidationError(_('Packed-by user must have access to the carton company.'))


class CartonLine(models.Model):
    _name = 'gt.fba.carton.line'
    _inherit = 'gt.fba.child.mixin'
    _description = 'FBA carton exact SKU content'
    _rec_name = 'merchant_sku'

    carton_id = fields.Many2one('gt.fba.carton', required=True, ondelete='cascade', check_company=True)
    shipment_id = fields.Many2one(related='carton_id.shipment_id', store=True)
    shipment_line_id = fields.Many2one('gt.fba.shipment.line', required=True, ondelete='restrict', check_company=True)
    product_id = fields.Many2one(related='shipment_line_id.product_id', store=True)
    merchant_sku = fields.Char(related='shipment_line_id.merchant_sku', store=True)
    fnsku = fields.Char(related='shipment_line_id.fnsku', store=True)
    quantity = fields.Float(required=True, digits='Product Unit')
    _unique_content = models.Constraint('UNIQUE(carton_id, shipment_line_id)', 'Each SKU can occur only once in a carton; update its packed quantity.')
    _positive = models.Constraint('CHECK(quantity > 0 AND quantity = trunc(quantity))', 'Carton quantities must be positive whole units.')

    @api.model_create_multi
    def create(self, vals_list):
        cartons = self.env['gt.fba.carton'].browse([v['carton_id'] for v in vals_list])
        cartons.check_access('read')
        cartons._parents()._lock()
        if any(c.shipment_id.state != 'draft' for c in cartons):
            raise AccessError(_('Only draft cartons can be packed.'))
        if any({'product_id', 'merchant_sku', 'fnsku', 'shipment_id'} & v.keys() for v in vals_list):
            raise AccessError(_('Carton SKU identity is inherited from the shipment line.'))
        return super().create(vals_list)

    def write(self, vals):
        if {'product_id', 'merchant_sku', 'fnsku', 'shipment_line_id'} & vals.keys():
            raise AccessError(_('Recreate draft carton contents to change SKU identity.'))
        return super().write(vals)

    @api.constrains('carton_id', 'shipment_line_id', 'company_id', 'quantity')
    def _validate_content(self):
        for r in self:
            r.carton_id.check_access('read')
            r.shipment_line_id.check_access('read')
            if r.carton_id.shipment_id != r.shipment_line_id.shipment_id or r.company_id != r.carton_id.company_id or r.company_id != r.shipment_line_id.company_id:
                raise ValidationError(_('Carton content must use a line from the same shipment and company.'))
            whole(r.quantity)
            if sum(r.shipment_line_id.carton_line_ids.mapped('quantity')) > r.shipment_line_id.actual_qty:
                raise ValidationError(_('Carton contents exceed this SKU actual dispatched quantity.'))
