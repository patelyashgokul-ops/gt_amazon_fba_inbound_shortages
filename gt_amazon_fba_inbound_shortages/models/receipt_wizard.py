import json

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.binary import BinaryBytes, BinaryValue

from .receipt import operator
from . import receipt_parser as parser


class ImportWizard(models.TransientModel):
    _name = 'gt.fba.import.wizard'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Upload and preview a cumulative receipt report'

    account_id = fields.Many2one('gt.fba.account', required=True, check_company=True)
    shipment_id = fields.Many2one('gt.fba.shipment', required=True, check_company=True,
        domain="[('account_id', '=', account_id), ('state', '=', 'frozen'), ('company_id', '=', company_id)]")
    profile_id = fields.Many2one('gt.fba.import.profile', required=True, check_company=True)
    upload = fields.Binary(required=True, attachment=False)
    filename = fields.Char(required=True)
    manual_asof = fields.Datetime(string='Verified report as-of time',
        help='Enter the verified source observation time in your Odoo user timezone. Odoo stores it in UTC. Prefer a report timestamp with an explicit timezone; never use the upload time.')
    manual_provenance = fields.Char(string='Timestamp verification source')
    coverage = fields.Selection([('full', 'Full Shipment Snapshot'), ('partial', 'Partial Shipment Snapshot')], required=True, default='full')
    manual_mapping = fields.Json(help='Optional canonical-key to source-header mapping. See template documentation.')
    manual_mapping_text = fields.Text(string='Optional column mapping (JSON)',
        help='Canonical keys: shipment, sku, fnsku, asin, received, expected, asof, status, fc, source_id. Values are exact source headers.')
    batch_id = fields.Many2one('gt.fba.import.batch', readonly=True)
    csv_template = fields.Binary(compute='_templates')
    csv_filename = fields.Char(default='golok_generic_receipt.csv')
    tsv_template = fields.Binary(compute='_templates')
    tsv_filename = fields.Char(default='golok_generic_receipt.tsv')

    @api.depends('shipment_id')
    def _templates(self):
        for r in self:
            r.csv_template = BinaryBytes(b'Shipment ID,Merchant SKU,FNSKU,Received Quantity,Report Timestamp\nFBA-DEMO-001,SKU-001,,180,2026-11-01T12:00:00Z\n')
            r.tsv_template = BinaryBytes(b'Shipment ID\tMerchant SKU\tFNSKU\tReceived Quantity\tReport Timestamp\nFBA-DEMO-001\tSKU-001\t\t180\t2026-11-01T12:00:00Z\n')

    @api.model_create_multi
    def create(self, vals_list):
        operator(self.env)
        if any('batch_id' in vals for vals in vals_list) or self.env.context.get('default_batch_id'):
            raise AccessError(_('Wizard batch references are assigned by the server.'))
        for vals in vals_list:
            self._validate_upload(vals.get('upload'))
        return super().create(vals_list)

    @api.model
    def _validate_upload(self, value):
        if isinstance(value, dict):
            value = value.get('content')
        if not value:
            return
        try:
            if isinstance(value, BinaryValue):
                if value.size > parser.MAX_BYTES:
                    raise ValueError('Upload exceeds 10 MB.')
            else:
                parser.upload_bytes(value)
        except (ValueError, TypeError) as exc:
            raise ValidationError(str(exc)) from exc

    def write(self, vals):
        operator(self.env)
        self.check_access('write')
        if 'batch_id' in vals or any(r.batch_id for r in self):
            raise AccessError(_('Upload configuration is fixed after preview. Start another import for a corrected file.'))
        self._validate_upload(vals.get('upload'))
        return super().write(vals)

    def _prepare(self):
        self.ensure_one()
        operator(self.env)
        self.check_access('write')
        self._allowed_company()
        self.shipment_id._allowed_company()
        if self.account_id != self.shipment_id.account_id or self.company_id != self.shipment_id.company_id:
            raise ValidationError(_('Selected company, seller and shipment must match.'))
        if not self.batch_id:
            # Validate upload bounds before creating persistent history.
            try:
                if self.upload.size > parser.MAX_BYTES:
                    raise ValueError('Upload exceeds 10 MB.')
                parser.upload_bytes(self.upload.to_base64())
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            batch = self.env['gt.fba.import.batch'].create({'shipment_id': self.shipment_id.id,
                'company_id': self.company_id.id, 'profile_id': self.profile_id.id,
                'original_filename': self.filename, 'manual_asof': self.manual_asof,
                'manual_provenance': self.manual_provenance, 'coverage': self.coverage})
            batch._upload(self.upload.to_base64())
            if self.manual_mapping or self.manual_mapping_text:
                try:
                    mapping = json.loads(self.manual_mapping_text) if self.manual_mapping_text else self.manual_mapping
                except (ValueError, TypeError) as exc:
                    raise ValidationError(_('Manual mapping must be a JSON object.')) from exc
                config = dict(batch.profile_config, mapping=mapping, mapping_provenance='manual upload wizard')
                try:
                    parser.validate_config(config)
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                batch._set({'profile_config': config})
            super(ImportWizard, self).write({'batch_id': batch.id})
        self.batch_id.check_access('write')
        return self.batch_id

    def action_preview(self):
        batch = self._prepare()
        batch.action_preview()
        return batch._open()

    def action_validate(self):
        batch = self._prepare()
        batch.action_validate()
        return batch._open()

    def action_apply(self):
        return self._prepare().action_apply()
