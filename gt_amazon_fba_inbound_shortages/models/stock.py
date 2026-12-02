from odoo import fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    fba_source_ids = fields.One2many('gt.fba.dispatch.source', 'picking_id', readonly=True, copy=False)
