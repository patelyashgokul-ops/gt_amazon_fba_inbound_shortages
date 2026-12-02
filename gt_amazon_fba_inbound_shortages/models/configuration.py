from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from .common import manager, trimmed


class Account(models.Model):
    _name = 'gt.fba.account'
    _inherit = 'gt.fba.company.mixin'
    _description = 'FBA seller account'

    name = fields.Char(required=True)
    seller_identifier = fields.Char(required=True)
    country_id = fields.Many2one('res.country', required=True, string='Marketplace country')
    marketplace_identifier = fields.Char(required=True)
    currency_id = fields.Many2one('res.currency', required=True, string='Marketplace currency')
    active = fields.Boolean(default=True)
    notes = fields.Text()
    dispatch_type_id = fields.Many2one('stock.picking.type', check_company=True, string='Final FBA dispatch operation')
    dispatch_location_id = fields.Many2one('stock.location', check_company=True, string='FBA boundary destination')

    _identity_unique = models.Constraint('UNIQUE(company_id, seller_identifier, marketplace_identifier)', 'Seller and marketplace must be unique within a company.')

    @api.model_create_multi
    def create(self, vals_list):
        manager(self.env)
        return super().create([trimmed(v, ['seller_identifier', 'marketplace_identifier']) for v in vals_list])

    def write(self, vals):
        manager(self.env)
        if not self:
            return super().write(vals)
        self._allowed_company()
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM gt_fba_account WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
        identity = {'seller_identifier', 'marketplace_identifier', 'company_id', 'country_id', 'currency_id', 'dispatch_type_id', 'dispatch_location_id'}
        if identity & vals.keys() and self.env['gt.fba.shipment'].search_count([('account_id', 'in', self.ids)]):
            raise UserError(_('Account identity and dispatch configuration are locked once shipments exist.'))
        return super().write(trimmed(vals, ['seller_identifier', 'marketplace_identifier']))

    @api.constrains('seller_identifier', 'marketplace_identifier', 'dispatch_type_id', 'dispatch_location_id')
    def _validate(self):
        for r in self:
            if not r.seller_identifier or not r.marketplace_identifier:
                raise ValidationError(_('Seller and marketplace identifiers cannot be blank.'))
            if r.dispatch_type_id and (r.dispatch_type_id.code != 'outgoing' or r.dispatch_type_id.company_id != r.company_id):
                raise ValidationError(_('Configure an outgoing operation in the account company.'))
            if r.dispatch_location_id and r.dispatch_location_id.usage not in ('customer', 'transit'):
                raise ValidationError(_('The FBA boundary must be a customer or transit destination.'))


class SkuMap(models.Model):
    _name = 'gt.fba.sku.map'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Exact Amazon SKU mapping'
    _rec_name = 'merchant_sku'

    account_id = fields.Many2one('gt.fba.account', required=True, ondelete='restrict', check_company=True)
    marketplace_identifier = fields.Char(related='account_id.marketplace_identifier')
    product_id = fields.Many2one('product.product', required=True, ondelete='restrict', check_company=True)
    merchant_sku = fields.Char(required=True)
    fnsku = fields.Char()
    asin = fields.Char()
    active = fields.Boolean(default=True)
    notes = fields.Text()
    _sku_unique = models.Constraint('UNIQUE(account_id, merchant_sku)', 'Merchant SKU already has a mapping in this seller marketplace.')
    _fnsku_unique = models.Constraint('UNIQUE(account_id, fnsku)', 'FNSKU already has a mapping in this seller marketplace.')

    @api.model_create_multi
    def create(self, vals_list):
        manager(self.env)
        return super().create([trimmed(v, ['merchant_sku', 'fnsku', 'asin']) for v in vals_list])

    def write(self, vals):
        manager(self.env)
        if not self:
            return super().write(vals)
        self._allowed_company()
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM gt_fba_sku_map WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
        self.invalidate_recordset()
        if {'account_id', 'company_id', 'product_id', 'merchant_sku', 'fnsku', 'asin'} & vals.keys():
            if self.env['gt.fba.shipment.line'].search_count([('mapping_id', 'in', self.ids)]):
                raise UserError(_('Referenced mapping identities are immutable; archive and create a new mapping.'))
        return super().write(trimmed(vals, ['merchant_sku', 'fnsku', 'asin']))

    @api.constrains('account_id', 'company_id', 'product_id', 'merchant_sku', 'fnsku')
    def _validate(self):
        for r in self:
            if r.company_id != r.account_id.company_id or (r.product_id.company_id and r.product_id.company_id != r.company_id):
                raise ValidationError(_('Mapping, account and product companies must be compatible.'))
            if not r.merchant_sku:
                raise ValidationError(_('Merchant SKU cannot be blank.'))

    @api.model
    def lookup_exact(self, account, merchant_sku=None, fnsku=None):
        account._allowed_company()
        merchant_sku, fnsku = (merchant_sku or '').strip(), (fnsku or '').strip()
        if not merchant_sku and not fnsku:
            raise ValidationError(_('Supply an exact Merchant SKU or FNSKU; ASIN alone is insufficient.'))
        domain = [('account_id', '=', account.id), ('company_id', '=', account.company_id.id)]
        if merchant_sku:
            domain.append(('merchant_sku', '=', merchant_sku))
        if fnsku:
            domain.append(('fnsku', '=', fnsku))
        records = self.search(domain, limit=2)
        if len(records) != 1:
            raise ValidationError(_('No unambiguous active mapping matches these exact identifiers.'))
        return records
