import hashlib
import json
import math
from collections import defaultdict

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import ChildModel, manager, trimmed, whole


class Shipment(models.Model):
    _name = 'gt.fba.shipment'
    _rec_names_search = ['name', 'amazon_shipment_id']

    @api.depends('name', 'amazon_shipment_id')
    def _compute_display_name(self):
        for shipment in self:
            shipment.display_name = ' — '.join(filter(None, (shipment.name, shipment.amazon_shipment_id)))
    _inherit = ['gt.fba.company.mixin', 'mail.thread', 'mail.activity.mixin']
    _description = 'FBA dispatch register'
    _order = 'id desc'

    name = fields.Char(required=True, readonly=True, copy=False, default='New', index=True)
    amazon_shipment_id = fields.Char(required=True, index=True, copy=False)
    account_id = fields.Many2one('gt.fba.account', required=True, ondelete='restrict', check_company=True)
    marketplace_identifier = fields.Char(related='account_id.marketplace_identifier')
    currency_id = fields.Many2one('res.currency', required=True, readonly=True, default=lambda s: s.env.company.currency_id)
    user_id = fields.Many2one('res.users', default=lambda s: s.env.user, required=True, check_company=True)
    warehouse_id = fields.Many2one('stock.warehouse', required=True, check_company=True)
    fulfillment_center = fields.Char()
    creation_date = fields.Date(default=fields.Date.context_today, required=True)
    dispatch_date = fields.Date()
    delivery_date = fields.Date()
    carrier_name = fields.Char()
    shipping_method = fields.Char()
    tracking_reference = fields.Char()
    source_mode = fields.Selection([('stock', 'Odoo validated stock'), ('external', 'Externally declared / 3PL')], default='stock', required=True)
    source_explanation = fields.Text()
    external_reference = fields.Char()
    evidence_reference = fields.Char(help='Private document repository reference. No Amazon credentials or public evidence URLs.')
    external_review_note = fields.Text()
    external_review_hash = fields.Char(readonly=True, copy=False)
    planning_review_note = fields.Text()
    planning_review_hash = fields.Char(readonly=True, copy=False)
    source_ids = fields.One2many('gt.fba.dispatch.source', 'shipment_id', copy=False)
    picking_ids = fields.Many2many('stock.picking', compute='_totals')
    line_ids = fields.One2many('gt.fba.shipment.line', 'shipment_id', copy=False)
    carton_ids = fields.One2many('gt.fba.carton', 'shipment_id', copy=False)
    carton_count = fields.Integer(compute='_totals')
    dispatched_units = fields.Float(compute='_totals', digits='Product Unit')
    dispatch_cost = fields.Monetary(compute='_totals')
    missing_cost = fields.Boolean(compute='_totals')
    state = fields.Selection([('draft', 'Draft'), ('prepared', 'Prepared'), ('frozen', 'Dispatch Frozen'), ('cancelled', 'Cancelled')], default='draft', required=True, readonly=True, copy=False, tracking=True)
    amazon_status = fields.Selection([(x, label) for x, label in [('unknown', 'Unknown'), ('in_transit', 'In Transit'), ('delivered', 'Delivered'), ('checked_in', 'Checked In'), ('receiving', 'Receiving'), ('closed', 'Closed'), ('cancelled', 'Cancelled')]], default='unknown', required=True, tracking=True)
    notes = fields.Text()
    snapshot = fields.Json(readonly=True, copy=False)
    fingerprint = fields.Char(readonly=True, copy=False)
    freeze_date = fields.Datetime(readonly=True, copy=False)
    freeze_user_id = fields.Many2one('res.users', readonly=True, copy=False)

    _amazon_unique = models.Constraint('UNIQUE(company_id, account_id, amazon_shipment_id)', 'Amazon shipment ID already exists for this seller company.')
    _reference_unique = models.Constraint('UNIQUE(company_id, name)', 'Internal shipment reference must be unique within the company.')

    @api.depends('line_ids.actual_qty', 'line_ids.total_cost', 'line_ids.cost_approved', 'carton_ids', 'source_ids.picking_id')
    def _totals(self):
        for r in self:
            r.carton_count = len(r.carton_ids)
            r.dispatched_units = sum(r.line_ids.mapped('actual_qty'))
            r.dispatch_cost = r.currency_id.round(sum(r.line_ids.mapped('total_cost')))
            r.missing_cost = any(not line.cost_approved for line in r.line_ids)
            r.picking_ids = r.source_ids.picking_id

    def _lock(self):
        if not self:
            return
        self.check_access('write')
        self._allowed_company()
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM gt_fba_shipment WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
        # A row-version fence is essential under Odoo's REPEATABLE READ:
        # merely locking an unchanged parent would not invalidate a waiter's
        # old snapshot of newly inserted carton/source children.
        self.env.cr.execute('UPDATE gt_fba_shipment SET id = id WHERE id IN %s', [tuple(self.ids)])
        self.invalidate_recordset()
        self.check_access('write')

    @staticmethod
    def _protected():
        return {'name', 'state', 'snapshot', 'fingerprint', 'freeze_date', 'freeze_user_id', 'external_review_hash', 'planning_review_hash'}

    @api.model_create_multi
    def create(self, vals_list):
        self.check_access('create')
        result = []
        for vals in vals_list:
            vals = dict(vals)
            company = self.env['res.company'].browse(vals.get('company_id', self.env.company.id))
            if company not in self.env.companies:
                raise AccessError(_('Company is outside your allowed companies.'))
            if vals.get('currency_id') and vals['currency_id'] != company.currency_id.id:
                raise ValidationError(_('Dispatch costs must use the shipment company currency.'))
            vals['currency_id'] = company.currency_id.id
            for key in self._protected() & vals.keys():
                expected = 'draft' if key == 'state' else 'New' if key == 'name' else False
                if vals[key] != expected:
                    raise AccessError(_('Shipment lifecycle and snapshot fields are controlled by server actions.'))
                del vals[key]
            if {'external_review_note', 'planning_review_note'} & vals.keys():
                manager(self.env)
            vals = trimmed(vals, ['amazon_shipment_id'])
            account = self.env['gt.fba.account'].browse(vals.get('account_id'))
            account._allowed_company()
            self.env.cr.execute('SELECT id FROM gt_fba_account WHERE id=%s FOR UPDATE', [account.id])
            self.env.cr.execute('UPDATE gt_fba_account SET id = id WHERE id=%s', [account.id])
            number = self.env['ir.sequence'].with_company(company).next_by_code('gt.fba.shipment')
            if not number:
                raise UserError(_('Configure the FBA shipment sequence.'))
            vals['name'] = '%s/%s' % (company.id, number)
            result.append(vals)
        records = super().create(result)
        records._validate_relations()
        return records

    def write(self, vals):
        self._lock()
        if {'company_id', 'currency_id'} & vals.keys():
            raise UserError(_('Shipment company and cost currency are fixed at creation; create a new draft shipment.'))
        if self._protected() & vals.keys():
            raise AccessError(_('Use the controlled shipment actions to change lifecycle or snapshot fields.'))
        if {'external_review_note', 'planning_review_note'} & vals.keys():
            manager(self.env)
        if {'company_id', 'account_id', 'source_mode', 'warehouse_id'} & vals.keys():
            if any(r.line_ids or r.source_ids or r.carton_ids for r in self):
                raise UserError(_('Remove draft details before changing company, seller, warehouse or source mode.'))
        for r in self:
            if r.state != 'draft' and set(vals) - {'amazon_status', 'notes', 'delivery_date', 'external_review_note', 'planning_review_note'}:
                raise UserError(_('Prepared and frozen dispatch details cannot be changed.'))
            if r.state in ('frozen', 'cancelled') and set(vals) - {'amazon_status', 'notes', 'delivery_date'}:
                raise UserError(_('Historical shipment details are immutable.'))
        return super().write(trimmed(vals, ['amazon_shipment_id']))

    def unlink(self):
        self._lock()
        if any(r.state != 'draft' for r in self):
            raise UserError(_('Only draft shipments can be deleted.'))
        return super().unlink()

    @api.constrains('account_id', 'company_id', 'warehouse_id', 'amazon_shipment_id', 'user_id')
    def _validate_relations(self):
        for r in self:
            if not r.amazon_shipment_id:
                raise ValidationError(_('Amazon shipment ID is required.'))
            if r.account_id.company_id != r.company_id or r.warehouse_id.company_id != r.company_id:
                raise ValidationError(_('Seller account, warehouse and shipment must belong to the same company.'))
            if r.company_id not in r.user_id.company_ids:
                raise ValidationError(_('The responsible user must have access to the shipment company.'))

    def _stock_quantities(self):
        self.ensure_one()
        if self.source_mode != 'stock' or not self.source_ids:
            raise ValidationError(_('Select at least one completed FBA dispatch transfer.'))
        quantities = defaultdict(float)
        refs = defaultdict(list)
        for source in self.source_ids:
            source._validate_transfer()
            for ml in source.picking_id.move_line_ids:
                if ml.state != 'done' or ml.quantity <= 0:
                    continue
                if ml.move_id.origin_returned_move_id or ml.location_id.usage != 'internal' or ml.location_dest_id != self.account_id.dispatch_location_id:
                    raise ValidationError(_('Every move must cross the configured final FBA boundary and must not be a return.'))
                product = ml.product_id
                unit = self.env.ref('uom.product_uom_unit')
                if product.uom_id != unit:
                    raise ValidationError(_('Amazon sellable product %s must use Units as its inventory unit.', product.display_name))
                root = ml.uom_id
                while root.relative_uom_id:
                    root = root.relative_uom_id
                if root != unit:
                    raise ValidationError(_('Source quantity has an ambiguous sellable-unit conversion.'))
                qty = ml.uom_id._compute_quantity(ml.quantity, unit, round=False)
                whole(qty)
                mappings = self.env['gt.fba.sku.map'].search([('account_id', '=', self.account_id.id), ('product_id', '=', product.id)])
                if len(mappings) != 1:
                    raise ValidationError(_('Product %s requires exactly one active SKU mapping for stock-derived dispatch; ambiguous FNSKUs need correction.', product.display_name))
                quantities[mappings.id] += qty
                refs[mappings.id].append(ml.id)
        if not quantities:
            raise ValidationError(_('No positive completed quantities found.'))
        for qty in quantities.values():
            whole(qty)
        return quantities, refs

    def action_generate_lines(self):
        self.ensure_one()
        self._lock()
        if self.state != 'draft' or self.source_mode != 'stock' or self.carton_ids:
            raise UserError(_('Generate stock lines on a draft stock shipment before packing cartons.'))
        with self.env.cr.savepoint():
            quantities, refs = self._stock_quantities()
            self.line_ids.unlink()
            model = self.env['gt.fba.shipment.line']
            vals_list = [model._identity_values({'shipment_id': self.id, 'company_id': self.company_id.id, 'mapping_id': mid, 'actual_qty': qty, 'move_line_ids': [(6, 0, refs[mid])]}) for mid, qty in sorted(quantities.items())]
            super(ShipmentLine, model).create(vals_list)
        return True

    @staticmethod
    def _digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()

    def _external_payload(self):
        return [self.source_explanation, self.external_reference, self.evidence_reference,
                [(l.mapping_id.id, l.actual_qty) for l in self.line_ids.sorted('id')]]

    def _planning_payload(self):
        return [self.planning_review_note, [(l.id, l.planned_qty, l.actual_qty, l.planned_provided) for l in self.line_ids.sorted('id')]]

    def _external_review_digest(self):
        return self._digest([self._external_payload(), self.external_review_note])

    def action_review_external(self):
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.state not in ('draft', 'prepared') or self.source_mode != 'external' or not (self.external_review_note or '').strip():
            raise ValidationError(_('An external draft/prepared shipment and a manager review note are required.'))
        self._validate_external()
        super().write({'external_review_hash': self._external_review_digest()})
        return True

    def action_review_planning(self):
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.state not in ('draft', 'prepared') or not (self.planning_review_note or '').strip():
            raise ValidationError(_('Record a manager planning review note on a draft/prepared shipment.'))
        super().write({'planning_review_hash': self._digest(self._planning_payload())})
        return True

    def _validate_external(self):
        if not all((x or '').strip() for x in [self.source_explanation, self.external_reference, self.evidence_reference]):
            raise ValidationError(_('External dispatch requires a source explanation, external dispatch reference and supporting evidence reference.'))
        if self.source_ids:
            raise ValidationError(_('External and Odoo stock sources cannot be mixed.'))

    def _validate_dispatch(self, freeze=False):
        self.ensure_one()
        self._validate_relations()
        self._check_company()
        if self.currency_id != self.company_id.currency_id:
            raise ValidationError(_('Company currency changed after this draft was created. Recreate the dispatch in the correct currency.'))
        if not self.account_id.active:
            raise ValidationError(_('Select an active seller account before preparing dispatch.'))
        if not self.dispatch_date or not self.line_ids:
            raise ValidationError(_('Actual dispatch date and positive product lines are required.'))
        if self.source_mode == 'external':
            self._validate_external()
            if freeze and self.external_review_hash != self._external_review_digest():
                raise ValidationError(_('A manager must review the current external dispatch provenance and quantities.'))
        else:
            quantities, refs = self._stock_quantities()
            if quantities != {l.mapping_id.id: l.actual_qty for l in self.line_ids}:
                raise ValidationError(_('Stock quantities changed or shipment lines are incomplete. Regenerate draft dispatch lines.'))
            if any(set(l.move_line_ids.ids) != set(refs[l.mapping_id.id]) for l in self.line_ids):
                raise ValidationError(_('Source movement references do not match completed stock.'))
        for line in self.line_ids:
            line._validate_line()
            if not line.mapping_id.active:
                raise ValidationError(_('All dispatch mappings must be active at freeze.'))
            exact = self.env['gt.fba.sku.map'].lookup_exact(self.account_id, line.merchant_sku, line.fnsku)
            if exact != line.mapping_id:
                raise ValidationError(_('SKU identity is ambiguous.'))
            if freeze:
                if line.packed_qty != line.actual_qty:
                    raise ValidationError(_('Carton totals must exactly match dispatched quantities for every SKU.'))
                if not line.cost_approved:
                    raise ValidationError(_('A manager must approve a documented cost basis for every SKU.'))
        self.carton_ids._validate_carton()
        self.carton_ids.content_ids._validate_content()
        if freeze and any(l.planned_difference for l in self.line_ids) and self.planning_review_hash != self._digest(self._planning_payload()):
            raise ValidationError(_('Review planned-versus-actual quantity differences before freezing.'))

    def action_prepare_dispatch(self):
        self.ensure_one()
        self._lock()
        if self.state != 'draft':
            raise UserError(_('Only a draft shipment can be prepared.'))
        with self.env.cr.savepoint():
            self._validate_dispatch()
            super().write({'state': 'prepared'})
        return True

    def action_freeze_dispatch(self):
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.state == 'frozen':
            return True
        if self.state != 'prepared':
            raise UserError(_('Prepare the dispatch before freezing.'))
        with self.env.cr.savepoint():
            pickings = self.source_ids.picking_id.sorted('id')
            if pickings:
                pickings.check_access('read')
                pickings.flush_recordset()
                self.env.cr.execute('SELECT id FROM stock_picking WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(pickings.ids)])
                moves = pickings.move_ids
                moves.flush_recordset()
                if moves:
                    self.env.cr.execute('SELECT id FROM stock_move WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(moves.ids)])
                move_lines = pickings.move_line_ids
                move_lines.flush_recordset()
                if move_lines:
                    self.env.cr.execute('SELECT id FROM stock_move_line WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(move_lines.ids)])
                pickings.invalidate_recordset()
                moves.invalidate_recordset()
                move_lines.invalidate_recordset()
            self.line_ids.invalidate_recordset()
            mappings = self.line_ids.mapping_id.sorted('id')
            if mappings:
                mappings.flush_recordset()
                self.env.cr.execute('SELECT id FROM gt_fba_sku_map WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(mappings.ids)])
                mappings.invalidate_recordset()
            self._validate_dispatch(freeze=True)
            date = fields.Datetime.now()
            payload = {
                'schema_version': 1, 'shipment_id': self.id, 'reference': self.name,
                'amazon_shipment_id': self.amazon_shipment_id,
                'seller_identifier': self.account_id.seller_identifier,
                'marketplace_identifier': self.marketplace_identifier,
                'company_id': self.company_id.id, 'currency': self.currency_id.name,
                'dispatch_date': str(self.dispatch_date), 'source_mode': self.source_mode,
                'external_source': self._external_payload() if self.source_mode == 'external' else None,
                'external_review_note': self.external_review_note,
                'planning_review_note': self.planning_review_note,
                'stock_transfers': [{'id': p.id, 'name': p.name} for p in pickings],
                'lines': [l._snapshot() for l in self.line_ids.sorted('id')],
                'cartons': [{'identifier': c.identifier, 'tracking': c.tracking_reference,
                            'weight': c.weight, 'weight_unit': c.weight_unit,
                            'dimensions': [c.length, c.width, c.height, c.dimension_unit],
                            'contents': [{'line_id': x.shipment_line_id.id, 'merchant_sku': x.merchant_sku, 'fnsku': x.fnsku, 'quantity': x.quantity} for x in c.content_ids.sorted('id')]} for c in self.carton_ids.sorted('id')],
                'total_units': self.dispatched_units, 'total_cost': self.dispatch_cost,
                'freeze_date': str(date), 'freeze_user_id': self.env.uid,
            }
            super().write({'snapshot': payload, 'fingerprint': self._digest(payload), 'freeze_date': date, 'freeze_user_id': self.env.uid, 'state': 'frozen'})
        return True

    def action_reopen_preparation(self):
        """Correct preparation before any immutable dispatch snapshot exists."""
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.state != 'prepared' or self.snapshot or self.freeze_date:
            raise UserError(_('Only an unfrozen prepared shipment can be reopened by a manager.'))
        super().write({'state': 'draft', 'external_review_hash': False, 'planning_review_hash': False})
        return True

    def action_cancel(self):
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.state not in ('draft', 'prepared'):
            raise UserError(_('Only draft or prepared shipments may be cancelled. Frozen history must be preserved.'))
        with self.env.cr.savepoint():
            super(ChildModel, self.source_ids).write({'active_allocation': False})
            super().write({'state': 'cancelled'})
        return True


class DispatchSource(models.Model):
    _name = 'gt.fba.dispatch.source'
    _inherit = 'gt.fba.child.mixin'
    _description = 'Exclusive FBA stock transfer allocation'
    _rec_name = 'picking_id'

    shipment_id = fields.Many2one('gt.fba.shipment', required=True, ondelete='cascade', check_company=True)
    picking_id = fields.Many2one('stock.picking', required=True, ondelete='restrict', check_company=True)
    active_allocation = fields.Boolean(default=True, readonly=True, copy=False)
    _exclusive = models.UniqueIndex('(picking_id) WHERE active_allocation', 'Completed transfer is already allocated to another active FBA shipment.')
    _unique = models.Constraint('UNIQUE(shipment_id, picking_id)', 'A transfer can only be selected once per shipment.')

    @api.model_create_multi
    def create(self, vals_list):
        if any('active_allocation' in v for v in vals_list):
            raise AccessError(_('Allocation release is controlled by cancellation.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'active_allocation' in vals:
            raise AccessError(_('Allocation release is controlled by cancellation.'))
        return super().write(vals)

    @api.constrains('picking_id', 'shipment_id', 'company_id')
    def _validate_transfer(self):
        for r in self:
            s, p = r.shipment_id, r.picking_id
            s._allowed_company()
            p.check_access('read')
            if s.company_id != r.company_id or p.company_id != r.company_id or s.source_mode != 'stock':
                raise ValidationError(_('Transfer, allocation and stock shipment must share a company.'))
            a = s.account_id
            if not a.dispatch_type_id or not a.dispatch_location_id:
                raise ValidationError(_('An FBA manager must configure the final dispatch operation and boundary destination on the seller account.'))
            if p.state != 'done' or p.return_id or p.picking_type_id != a.dispatch_type_id or p.picking_type_id.warehouse_id != s.warehouse_id or p.location_dest_id != a.dispatch_location_id or p.location_id.usage != 'internal':
                raise ValidationError(_('Select a completed, non-return transfer crossing the configured warehouse final FBA dispatch boundary.'))


class ShipmentLine(models.Model):
    _name = 'gt.fba.shipment.line'
    _inherit = 'gt.fba.child.mixin'
    _description = 'FBA dispatched SKU and cost basis'
    _rec_name = 'merchant_sku'

    shipment_id = fields.Many2one('gt.fba.shipment', required=True, ondelete='cascade', check_company=True)
    mapping_id = fields.Many2one('gt.fba.sku.map', required=True, ondelete='restrict', check_company=True)
    product_id = fields.Many2one('product.product', required=True, readonly=True, ondelete='restrict', check_company=True)
    merchant_sku = fields.Char(required=True, readonly=True)
    fnsku = fields.Char(readonly=True)
    asin = fields.Char(readonly=True)
    planned_provided = fields.Boolean(string='Planned quantity supplied')
    planned_qty = fields.Float(string='Planned Amazon units')
    planned_difference = fields.Float(compute='_compute_totals')
    actual_qty = fields.Float(required=True, string='Actual dispatched units', digits='Product Unit')
    packed_qty = fields.Float(compute='_compute_totals')
    uom_id = fields.Many2one('uom.uom', required=True, readonly=True)
    frozen_unit_cost = fields.Float(readonly=True, digits='Product Price')
    cost_source = fields.Selection([('standard_estimate', 'Standard product cost (estimate)'), ('verified_alternative', 'Documented manager alternative')], readonly=True)
    cost_capture_date = fields.Datetime(readonly=True)
    cost_approved = fields.Boolean(readonly=True, copy=False)
    cost_review_note = fields.Text()
    use_alternative_cost = fields.Boolean()
    proposed_unit_cost = fields.Float(digits='Product Price')
    currency_id = fields.Many2one(related='shipment_id.currency_id')
    total_cost = fields.Monetary(compute='_compute_totals')
    missing_cost = fields.Boolean(compute='_compute_totals')
    move_line_ids = fields.Many2many('stock.move.line', readonly=True)
    shipment_state = fields.Selection(related='shipment_id.state')
    carton_line_ids = fields.One2many('gt.fba.carton.line', 'shipment_line_id')
    _identity = models.Constraint('UNIQUE(shipment_id, mapping_id)', 'Aggregate quantities by exact SKU mapping within the shipment.')
    _positive = models.Constraint('CHECK(actual_qty > 0 AND actual_qty = trunc(actual_qty))', 'Dispatch quantity must be positive whole units.')

    @api.depends('actual_qty', 'frozen_unit_cost', 'planned_qty', 'planned_provided', 'carton_line_ids.quantity', 'cost_approved')
    def _compute_totals(self):
        for r in self:
            r.packed_qty = sum(r.carton_line_ids.mapped('quantity'))
            r.total_cost = r.currency_id.round(r.actual_qty * r.frozen_unit_cost)
            r.planned_difference = r.actual_qty - r.planned_qty if r.planned_provided else 0
            r.missing_cost = not r.cost_approved

    @api.model
    def _identity_values(self, vals):
        vals = dict(vals)
        mapping = self.env['gt.fba.sku.map'].browse(vals['mapping_id'])
        mapping._allowed_company()
        self.env.cr.execute('SELECT id FROM gt_fba_sku_map WHERE id=%s FOR UPDATE', [mapping.id])
        self.env.cr.execute('UPDATE gt_fba_sku_map SET id = id WHERE id=%s', [mapping.id])
        mapping.invalidate_recordset()
        company = self.env['gt.fba.shipment'].browse(vals['shipment_id']).company_id
        vals.update(product_id=mapping.product_id.id, merchant_sku=mapping.merchant_sku, fnsku=mapping.fnsku,
                    asin=mapping.asin, uom_id=mapping.product_id.uom_id.id,
                    frozen_unit_cost=mapping.product_id.with_company(company).standard_price,
                    cost_source='standard_estimate', cost_capture_date=fields.Datetime.now(), cost_approved=False)
        return vals

    @staticmethod
    def _protected():
        return {'product_id', 'merchant_sku', 'fnsku', 'asin', 'uom_id', 'frozen_unit_cost', 'cost_source', 'cost_capture_date', 'cost_approved', 'move_line_ids'}

    @api.model_create_multi
    def create(self, vals_list):
        self.env['gt.fba.shipment'].browse([v['shipment_id'] for v in vals_list if v.get('shipment_id')])._lock()
        for v in vals_list:
            if any(v[k] not in (False, None, [], '') for k in self._protected() & v.keys()):
                raise AccessError(_('SKU snapshots, stock references and captured costs are controlled by server actions.'))
            if self.env['gt.fba.shipment'].browse(v.get('shipment_id')).source_mode != 'external':
                raise UserError(_('Generate stock-derived lines from selected completed transfers.'))
        return super().create([self._identity_values({k: value for k, value in v.items() if k not in self._protected()}) for v in vals_list])

    def write(self, vals):
        if self._protected() & vals.keys():
            raise AccessError(_('Snapshot identifiers, stock quantities and approved costs are protected.'))
        if {'mapping_id', 'actual_qty'} & vals.keys() and any(r.shipment_id.source_mode == 'stock' for r in self):
            raise UserError(_('Regenerate stock lines from completed transfers.'))
        if {'mapping_id'} & vals.keys():
            raise UserError(_('Recreate the draft line to change its SKU identity.'))
        if {'cost_review_note', 'proposed_unit_cost', 'use_alternative_cost'} & vals.keys():
            manager(self.env)
            self.check_access('write')
            self._parents()._lock()
            if any(r.cost_approved for r in self):
                raise UserError(_('An approved cost basis cannot be edited. Recreate the draft line for a new review.'))
            if set(vals) <= {'cost_review_note', 'proposed_unit_cost', 'use_alternative_cost'}:
                if any(r.shipment_id.state not in ('draft', 'prepared') for r in self):
                    raise UserError(_('Cost reviews are limited to draft and prepared shipments.'))
                return super(ChildModel, self).write(vals)
        return super().write(vals)

    @api.constrains('shipment_id', 'company_id', 'mapping_id', 'product_id', 'actual_qty', 'planned_qty', 'planned_provided')
    def _validate_line(self):
        for r in self:
            if r.company_id != r.shipment_id.company_id or r.mapping_id.account_id != r.shipment_id.account_id or r.mapping_id.company_id != r.company_id or r.product_id != r.mapping_id.product_id:
                raise ValidationError(_('Shipment line mapping, product, account and company must match.'))
            if (r.merchant_sku, r.fnsku, r.asin) != (r.mapping_id.merchant_sku, r.mapping_id.fnsku, r.mapping_id.asin):
                raise ValidationError(_('Shipment SKU snapshots do not match the mapping.'))
            if r.product_id.uom_id != self.env.ref('uom.product_uom_unit') or r.uom_id != r.product_id.uom_id:
                raise ValidationError(_('Amazon dispatch products must be measured in discrete Units.'))
            whole(r.actual_qty)
            if r.planned_provided:
                whole(r.planned_qty, positive=False)
            if r.packed_qty > r.actual_qty:
                raise ValidationError(_('Carton contents exceed dispatched units.'))

    def action_approve_cost(self):
        manager(self.env)
        self.check_access('write')
        self._parents()._lock()
        for r in self:
            if r.shipment_id.state not in ('draft', 'prepared') or not (r.cost_review_note or '').strip():
                raise ValidationError(_('A draft/prepared shipment and documented manager cost review are required.'))
            cost = r.proposed_unit_cost if r.use_alternative_cost else r.product_id.with_company(r.company_id).standard_price
            if not math.isfinite(cost) or cost < 0 or (cost == 0 and not r.use_alternative_cost):
                raise ValidationError(_('Missing or zero standard cost requires a documented verified alternative, including a genuinely verified zero.'))
            super(ChildModel, r).write({'frozen_unit_cost': cost, 'cost_source': 'verified_alternative' if r.use_alternative_cost else 'standard_estimate', 'cost_capture_date': fields.Datetime.now(), 'cost_approved': True})
        return True

    def action_review_cost(self):
        manager(self.env)
        self.ensure_one()
        self.check_access('write')
        if self.shipment_id.state not in ('draft', 'prepared'):
            raise UserError(_('Cost reviews are limited to draft and prepared shipments.'))
        return {'type': 'ir.actions.act_window', 'name': _('Dispatch cost review'),
                'res_model': self._name, 'res_id': self.id, 'view_mode': 'form',
                'views': [(self.env.ref('gt_amazon_fba_inbound_shortages.line_form').id, 'form')],
                'target': 'new'}

    def _snapshot(self):
        self.ensure_one()
        return {'line_id': self.id, 'mapping_id': self.mapping_id.id, 'product_id': self.product_id.id,
                'merchant_sku': self.merchant_sku, 'fnsku': self.fnsku, 'asin': self.asin,
                'product_description': self.product_id.display_name,
                'actual_qty': self.actual_qty, 'planned_qty': self.planned_qty if self.planned_provided else None,
                'uom_id': self.uom_id.id, 'unit_cost': self.frozen_unit_cost, 'cost_source': self.cost_source,
                'cost_capture_date': str(self.cost_capture_date), 'cost_review_note': self.cost_review_note,
                'currency': self.currency_id.name, 'total_cost': self.total_cost,
                'stock_move_line_ids': self.move_line_ids.ids}
