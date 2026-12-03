"""Receipt observations are separate from dispatch and stock quantities."""
import hashlib
import json

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .common import manager, PREFIX
from . import receipt_parser as parser


def operator(env):
    if not env.su and not env.user.has_group(PREFIX + 'group_operator'):
        raise AccessError(_('An authorized FBA operator is required.'))


def clean_defaults(record):
    """RPC context defaults must never provide protected lifecycle/audit values."""
    return record.with_context({k: v for k, v in record.env.context.items() if not k.startswith('default_')})


def configuration(record):
    return {'name': record.name, 'company_id': record.company_id.id,
            'account_id': record.account_id.id, 'marketplace_identifier': record.marketplace_identifier or '',
            'active': record.active, 'notes': record.notes or '',
            'report_type': record.report_type, 'semantics': record.semantics,
            'delimiter': record.delimiter, 'encoding': record.encoding,
            'header_row': record.header_row, 'mapping': record.column_mapping,
            'date_format': record.date_format or '', 'timezone': record.source_timezone or '',
            'coverage': record.coverage, 'revision': record.revision,
            'verification': record.verification}


class ImportProfile(models.Model):
    _name = 'gt.fba.import.profile'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Receipt report parsing profile'

    name = fields.Char(required=True)
    account_id = fields.Many2one('gt.fba.account', check_company=True)
    marketplace_identifier = fields.Char()
    active = fields.Boolean(default=True)
    report_type = fields.Selection([('cumulative_snapshot', 'Cumulative shipment-SKU snapshot'),
                                    ('event', 'Unsupported receipt transactions / inventory ledger')],
                                   required=True, default='cumulative_snapshot')
    semantics = fields.Selection([('cumulative', 'Cumulative received units'), ('event', 'Unsupported event quantities')], required=True, default='cumulative')
    delimiter = fields.Selection([(',', 'CSV (comma)'), ('\t', 'TSV (tab)'), (';', 'Semicolon'), ('|', 'Pipe')], required=True, default=',')
    encoding = fields.Selection([('auto', 'UTF-8 / BOM-identified UTF-16'), ('utf-8', 'UTF-8'), ('utf-16', 'UTF-16 with BOM')], required=True, default='auto')
    header_row = fields.Integer(default=1, required=True)
    column_mapping = fields.Json(required=True, default=lambda s: dict(parser.DEFAULT_MAPPING))
    column_mapping_text = fields.Text(compute='_mapping_text', inverse='_inverse_mapping_text', string='Column mapping (JSON)')
    date_format = fields.Char(help='Empty uses strict ISO 8601 with timezone. Otherwise a Python strptime format.')
    source_timezone = fields.Char(help='IANA timezone required for source dates without an offset.')
    coverage = fields.Selection([('full', 'Full Shipment Snapshot'), ('partial', 'Partial Shipment Snapshot')], required=True, default='full')
    notes = fields.Text()
    verification = fields.Selection([('generic', 'Golok generic template (synthetic tests)'), ('unverified', 'Amazon-specific profile — unverified'), ('verified', 'Verified against documented source samples')], required=True, default='generic')
    revision = fields.Integer(default=1, readonly=True)

    @api.depends('column_mapping')
    def _mapping_text(self):
        for r in self:
            r.column_mapping_text = json.dumps(r.column_mapping or {}, indent=2)

    def _inverse_mapping_text(self):
        for r in self:
            try:
                mapping = json.loads(r.column_mapping_text or '{}')
            except (ValueError, TypeError) as exc:
                raise ValidationError(_('Column mapping must be a JSON object.')) from exc
            r.column_mapping = mapping

    @api.model_create_multi
    def create(self, vals_list):
        manager(self.env)
        if any('revision' in v for v in vals_list):
            raise AccessError(_('Profile revision is controlled internally.'))
        return super(ImportProfile, clean_defaults(self)).create(vals_list)

    def write(self, vals):
        manager(self.env)
        self._allowed_company()
        if 'revision' in vals or 'company_id' in vals:
            raise AccessError(_('Revision and profile company are protected.'))
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM gt_fba_import_profile WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
        self.invalidate_recordset()
        for record in self:
            super(ImportProfile, record).write(dict(vals, revision=record.revision + 1))
        return True

    @api.constrains('column_mapping', 'report_type', 'semantics', 'delimiter', 'encoding', 'header_row', 'date_format', 'source_timezone', 'coverage', 'account_id', 'marketplace_identifier')
    def _validate(self):
        for record in self:
            try:
                parser.validate_config(configuration(record))
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            if record.account_id and (record.account_id.company_id != record.company_id or
                                     record.marketplace_identifier and record.marketplace_identifier != record.account_id.marketplace_identifier):
                raise ValidationError(_('Profile seller, marketplace and company disagree.'))


class ImportBatch(models.Model):
    _name = 'gt.fba.import.batch'
    _inherit = ['gt.fba.company.mixin', 'mail.thread']
    _description = 'Versioned cumulative receipt observation'
    _order = 'id desc'

    name = fields.Char(default='New', readonly=True, copy=False, index=True)
    shipment_id = fields.Many2one('gt.fba.shipment', required=True, check_company=True, ondelete='restrict')
    account_id = fields.Many2one(related='shipment_id.account_id', store=True)
    marketplace_identifier = fields.Char(related='shipment_id.marketplace_identifier', store=True)
    profile_id = fields.Many2one('gt.fba.import.profile', required=True, check_company=True, ondelete='restrict')
    profile_config = fields.Json(readonly=True, copy=False)
    original_filename = fields.Char(required=True)
    attachment_id = fields.Many2one('ir.attachment', readonly=True, copy=False, ondelete='restrict')
    file_size = fields.Integer(readonly=True)
    raw_checksum = fields.Char(readonly=True, index=True)
    payload_fingerprint = fields.Char(readonly=True, index=True)
    manual_asof = fields.Datetime(help='Verified source observation time. Forms display and accept your Odoo user timezone; stored values are UTC. Never the upload timestamp.')
    manual_provenance = fields.Char(help='Where the report timestamp was verified, e.g. Seller Central export screen.')
    manual_date_user_id = fields.Many2one('res.users', readonly=True)
    report_asof = fields.Datetime(string='Report as-of timestamp', readonly=True, index=True)
    date_provenance = fields.Selection([('source', 'Source report column'), ('manual', 'Manually verified'), ('mixed', 'Source column and manual verification')], readonly=True)
    upload_date = fields.Datetime(readonly=True)
    uploaded_by = fields.Many2one('res.users', readonly=True)
    applied_by = fields.Many2one('res.users', readonly=True)
    applied_date = fields.Datetime(readonly=True)
    snapshot_version = fields.Integer(readonly=True, default=0)
    coverage = fields.Selection([('full', 'Full Shipment Snapshot'), ('partial', 'Partial Shipment Snapshot')], required=True, default='full')
    coverage_status = fields.Selection([('complete', 'Complete'), ('incomplete', 'Incomplete / unreported identities')], readonly=True)
    coverage_detail = fields.Json(readonly=True)
    excluded_shipments = fields.Json(readonly=True)
    total_rows = fields.Integer(readonly=True)
    selected_rows = fields.Integer(readonly=True)
    other_rows = fields.Integer(readonly=True)
    valid_rows = fields.Integer(readonly=True)
    invalid_rows = fields.Integer(readonly=True)
    unmapped_rows = fields.Integer(string='Unknown / conflicting SKUs', readonly=True)
    unexpected_rows = fields.Integer(string='Unexpected SKUs', readonly=True)
    duplicate_rows = fields.Integer(readonly=True)
    distinct_skus = fields.Integer(string='Distinct receipt SKUs', readonly=True)
    received_units = fields.Float(readonly=True, digits=(20, 0))
    validation_summary = fields.Text(readonly=True)
    previous_import_id = fields.Many2one('gt.fba.import.batch', readonly=True, ondelete='restrict')
    duplicate_import_id = fields.Many2one('gt.fba.import.batch', readonly=True)
    manager_review = fields.Boolean(readonly=True)
    review_reason = fields.Text(help='Required for a same-timestamp correction or decreasing quantity approval.')
    correction_of_id = fields.Many2one('gt.fba.import.batch', readonly=True, ondelete='restrict')
    review_user_id = fields.Many2one('res.users', readonly=True)
    review_date = fields.Datetime(readonly=True)
    state = fields.Selection([(k, v) for k, v in [('draft', 'Draft'), ('parsed', 'Parsed'),
        ('failed', 'Validation Failed'), ('ready', 'Ready'), ('applied', 'Applied'),
        ('superseded', 'Superseded'), ('rejected', 'Rejected')]], default='draft', readonly=True, tracking=True, copy=False)
    line_ids = fields.One2many('gt.fba.import.line', 'batch_id', readonly=True, copy=False)

    _one_effective = models.UniqueIndex("(shipment_id) WHERE state = 'applied'", 'Only one effective receipt observation is permitted.')
    _version_unique = models.UniqueIndex('(shipment_id, snapshot_version) WHERE snapshot_version > 0', 'Receipt version already allocated.')
    _payload_unique = models.UniqueIndex('(shipment_id, payload_fingerprint) WHERE snapshot_version > 0', 'This normalized observation was already applied.')

    def _set(self, vals):
        return super().write(vals)

    def _guard(self):
        operator(self.env)
        self.check_access('write')
        self._allowed_company()
        self.shipment_id.check_access('write')
        self.flush_recordset()
        if self:
            self.env.cr.execute('SELECT id FROM gt_fba_import_batch WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            self.env.cr.execute('UPDATE gt_fba_import_batch SET id=id WHERE id IN %s', [tuple(self.ids)])
        self.invalidate_recordset()
        if any(r.state in ('applied', 'superseded', 'rejected') for r in self):
            raise UserError(_('Historical or rejected imports are immutable.'))

    @api.model_create_multi
    def create(self, vals_list):
        operator(self.env)
        allowed = {'company_id', 'shipment_id', 'profile_id', 'original_filename', 'manual_asof', 'manual_provenance', 'coverage'}
        clean = []
        for vals in vals_list:
            if set(vals) - allowed:
                raise AccessError(_('Import source and audit fields are controlled by the import workflow.'))
            shipment = self.env['gt.fba.shipment'].browse(vals.get('shipment_id'))
            shipment._allowed_company()
            shipment.check_access('write')
            if shipment.state != 'frozen':
                raise ValidationError(_('Receipt reports require a frozen dispatch shipment.'))
            if vals.get('company_id', shipment.company_id.id) != shipment.company_id.id:
                raise ValidationError(_('Import and shipment companies must match.'))
            clean.append(dict(vals, company_id=shipment.company_id.id, upload_date=fields.Datetime.now(),
                              uploaded_by=self.env.uid, manual_date_user_id=self.env.uid if vals.get('manual_asof') else False))
        records = super(ImportBatch, clean_defaults(self)).create(clean)
        for record in records:
            record._set({'name': '%s/FBA-IMP/%08d' % (record.company_id.id, record.id)})
        return records

    def write(self, vals):
        self._guard()
        if set(vals) - {'review_reason'}:
            raise AccessError(_('Import source, quantities and workflow fields cannot be edited. Upload a corrected report.'))
        manager(self.env)
        if len(vals.get('review_reason', '')) > 4096:
            raise ValidationError(_('Review reason exceeds 4096 characters.'))
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Import history cannot be deleted. Reject an unused import instead.'))

    @api.constrains('shipment_id', 'profile_id', 'company_id', 'manual_asof', 'manual_provenance')
    def _scope(self):
        for r in self:
            r.shipment_id._allowed_company()
            r.profile_id._allowed_company()
            if r.company_id != r.shipment_id.company_id or r.profile_id.company_id != r.company_id:
                raise ValidationError(_('Import, profile and shipment companies must match.'))
            if r.profile_id.account_id and r.profile_id.account_id != r.account_id:
                raise ValidationError(_('Profile belongs to a different seller.'))
            if r.profile_id.marketplace_identifier and r.profile_id.marketplace_identifier != r.marketplace_identifier:
                raise ValidationError(_('Profile belongs to a different marketplace.'))
            if r.manual_asof and (not r.manual_provenance or len(r.manual_provenance) > 4096):
                raise ValidationError(_('A bounded, explicit provenance is required for a manually verified timestamp.'))

    def _upload(self, data):
        self.ensure_one()
        self._guard()
        if self.attachment_id:
            raise UserError(_('The original source report is already stored. Create a new import.'))
        try:
            raw = parser.upload_bytes(data)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        config = configuration(self.profile_id)
        config['coverage'] = self.coverage
        attachment = self.env['ir.attachment'].create({'name': self.original_filename[:255], 'raw': raw,
            'mimetype': 'text/plain', 'res_model': self._name, 'res_id': self.id,
            'company_id': self.company_id.id, 'public': False})
        self._set({'attachment_id': attachment.id, 'raw_checksum': hashlib.sha256(raw).hexdigest(),
                   'file_size': len(raw), 'profile_config': config})

    def _source(self):
        self.ensure_one()
        self.check_access('read')
        self.shipment_id.check_access('read')
        attachment = self.attachment_id
        attachment.check_access('read')
        if not attachment or attachment.res_model != self._name or attachment.res_id != self.id or attachment.company_id != self.company_id:
            raise ValidationError(_('Original report attachment scope is invalid.'))
        if attachment.raw.size > parser.MAX_BYTES:
            raise ValidationError(_('Original report exceeds the maximum allowed size.'))
        raw = attachment.raw.content
        if hashlib.sha256(raw).hexdigest() != self.raw_checksum or len(raw) != self.file_size:
            raise ValidationError(_('Original source checksum changed.'))
        return raw

    def action_preview(self):
        for batch in self:
            batch._guard()
            batch._parse()
        return True

    def _parse(self):
        try:
            rows, excluded, total = parser.parse(self._source(), self.profile_config,
                self.shipment_id.amazon_shipment_id, fields.Datetime.to_string(self.manual_asof) if self.manual_asof else None)
        except ValueError as exc:
            self._set({'state': 'failed', 'validation_summary': 'BLOCKING: ' + str(exc)[:2000]})
            return False
        if not self.line_ids:
            values = []
            for row in rows:
                raw = row['raw']
                mapping = self.profile_config['mapping']
                values.append({'batch_id': self.id, 'company_id': self.company_id.id,
                    'source_row': row['number'], 'source_identifier': row.get('source_id'),
                    'raw_shipment': raw.get(mapping['shipment']), 'raw_sku': raw.get(mapping.get('sku')),
                    'raw_fnsku': raw.get(mapping.get('fnsku')), 'raw_asin': raw.get(mapping.get('asin')),
                    'merchant_sku': row.get('sku'), 'fnsku': row.get('fnsku'), 'asin': row.get('asin'),
                    'received_qty': row['received'] or 0, 'expected_qty': row['expected'],
                    'expected_provided': row['expected'] is not None, 'raw_data': raw,
                    'report_asof': row.get('asof') if not any(e.startswith('TIMESTAMP') for e in row['errors']) else False,
                    'raw_status': row.get('status'), 'fulfillment_center': row.get('fc')})
            self.env['gt.fba.import.line']._create_source(values)
        self._set({'total_rows': total, 'selected_rows': len(rows), 'other_rows': sum(excluded.values()),
                   'excluded_shipments': excluded, 'state': 'parsed', 'validation_summary': 'Preview only; validate before applying.'})
        return rows

    def action_validate(self):
        for batch in self:
            batch._guard()
            batch._validate_source()
        return True

    def _validate_source(self):
        rows = self._parse()
        if rows is False:
            return False
        lines = {line.source_row: line for line in self.line_ids}
        identities, valid, invalid, unmapped, unexpected, total = {}, 0, 0, 0, 0, 0
        dates, provenance, covered = set(), set(), set()
        warnings = []
        for row in rows:
            line = lines[row['number']]
            # Always derive validation and matching again from the original private file.
            if line.raw_data != row['raw']:
                raise ValidationError(_('Stored source row differs from the original report.'))
            errors = list(row['errors'])
            status, product, frozen, key = self._match(row)
            resolution = line.resolution_ids.filtered(lambda r: r.state == 'approved')
            if status in ('unmapped', 'unexpected', 'ambiguous') and len(resolution) == 1:
                approved = resolution[0]
                if approved.source_digest == parser.digest(row['raw']):
                    product = approved.product_id
                    # Product equality is never canonical inventory identity evidence.
                    # An alias needs an explicit reviewed frozen target. A verified
                    # distinct mapping remains unexpected even for the same product.
                    target = approved.shipment_line_id
                    if target:
                        frozen, status, key = target, 'exact', 'line:%s' % target.id
                    elif status == 'unexpected' or not self.shipment_id.line_ids.filtered(lambda l: l.product_id == product):
                        frozen, status = self.shipment_id.line_ids.browse(), 'unexpected'
                        key = self._unexpected_identity(product, row.get('sku'), row.get('fnsku'), approved.resulting_mapping_id)
            accepted_unexpected = status == 'unexpected' and len(resolution) == 1
            if status != 'exact' and not accepted_unexpected:
                errors.append('IDENTITY: %s requires authorized resolution.' % status)
            if status in ('unmapped', 'ambiguous', 'conflicting'):
                unmapped += 1
            if status == 'unexpected':
                unexpected += 1
            if key:
                identities.setdefault(key, []).append(line)
            if frozen:
                covered.add(frozen.id)
            if not any(e.startswith('TIMESTAMP') for e in errors):
                dates.add(row.get('asof'))
                provenance.add(row['date_provenance'])
            raw_status = row.get('status', '')
            normalized = raw_status.strip().lower().replace(' ', '_')
            if normalized and normalized not in ('working', 'shipped', 'in_transit', 'delivered', 'checked_in', 'receiving', 'closed', 'cancelled', 'deleted'):
                warnings.append('Unrecognized Amazon status at row %s: preserved as unknown.' % row['number'])
                normalized = 'unknown'
            line._set({'mapping_status': status, 'product_id': product.id if product else False,
                'shipment_line_id': frozen.id if frozen else False, 'canonical_identity': key,
                'validation_status': 'invalid' if errors else 'valid', 'error_code': errors[0].split(':')[0] if errors else False,
                'error_description': '\n'.join(errors)[:2000], 'unexpected': status == 'unexpected',
                'normalized_status': normalized or False})
        duplicates = 0
        for same in identities.values():
            if len(same) > 1:
                duplicates += len(same)
                refs = ', '.join(str(l.source_row) for l in same)[:500]
                for line in same:
                    line._set({'validation_status': 'invalid', 'error_code': 'DUPLICATE',
                               'error_description': 'Repeated cumulative identity at source rows %s. Quantities are never summed; provide a corrected report.' % refs})
        invalid = len(self.line_ids.filtered(lambda l: l.validation_status == 'invalid'))
        valid = len(self.line_ids) - invalid
        missing = self.shipment_id.line_ids.filtered(lambda l: l.id not in covered)
        coverage = 'complete' if not missing and self.coverage == 'full' else 'incomplete'
        if missing:
            warnings.append('%s frozen identities are unreported; absent rows do not mean zero.' % len(missing))
        if len(dates) != 1 or None in dates:
            invalid = max(invalid, 1)
            warnings.append('BLOCKING: all selected rows must share one verified report timestamp.')
        asof = next(iter(dates)) if len(dates) == 1 and None not in dates else False
        payload = {'company': self.company_id.id, 'account': self.account_id.id, 'shipment': self.shipment_id.id,
            'asof': asof, 'coverage': self.coverage, 'semantics': self.profile_config['semantics'],
            'rows': sorted([{'identity': l.canonical_identity, 'quantity': l.received_qty,
                'status': l.raw_status or '', 'fc': l.fulfillment_center or ''} for l in self.line_ids], key=lambda v: json.dumps(v, sort_keys=True))}
        fingerprint = parser.digest(payload) if not invalid else False
        duplicate = self.search([('shipment_id', '=', self.shipment_id.id), ('snapshot_version', '>', 0),
                                 ('payload_fingerprint', '=', fingerprint)], limit=1) if fingerprint else self.browse()
        current = self.shipment_id.effective_receipt_id
        decreases = False
        if current and asof and fields.Datetime.to_datetime(asof) >= current.report_asof:
            old = {l.canonical_identity: l.received_qty for l in current.line_ids}
            decreases = any(l.canonical_identity in old and l.received_qty < old[l.canonical_identity] for l in self.line_ids)
        same_time = bool(current and asof and fields.Datetime.to_datetime(asof) == current.report_asof and not duplicate)
        review = decreases or same_time
        if review:
            warnings.append('MANAGER REVIEW: decreasing quantities or conflicting observation at the same timestamp.')
        if duplicate:
            warnings.append('DUPLICATE: already applied as %s.' % duplicate.name)
        if current and asof and fields.Datetime.to_datetime(asof) < current.report_asof:
            warnings.append('HISTORICAL ONLY: older observation cannot replace the current snapshot.')
        self._set({'valid_rows': valid, 'invalid_rows': invalid, 'unmapped_rows': unmapped,
            'unexpected_rows': unexpected, 'duplicate_rows': duplicates, 'distinct_skus': len(identities),
            'received_units': sum(l.received_qty for l in self.line_ids if l.validation_status == 'valid'),
            'coverage_status': coverage, 'coverage_detail': [{'line_id': l.id, 'sku': l.merchant_sku,
                 'fnsku': l.fnsku, 'unreported': True, 'quantity': None} for l in missing],
            'report_asof': asof, 'date_provenance': next(iter(provenance)) if len(provenance) == 1 else 'mixed',
            'payload_fingerprint': fingerprint, 'duplicate_import_id': duplicate.id,
            'manager_review': review, 'state': 'failed' if invalid else 'ready',
            'validation_summary': ('BLOCKING: %s invalid rows.\n' % invalid if invalid else 'Validation passed.\n') + '\n'.join(warnings[:100])})
        return not invalid

    def _match(self, row):
        sku, fnsku = row.get('sku', ''), row.get('fnsku', '')
        empty = self.env['product.product'].browse()
        frozen = self.shipment_id.line_ids
        by_sku = frozen.filtered(lambda l: bool(sku) and l.merchant_sku == sku)
        by_fnsku = frozen.filtered(lambda l: bool(fnsku) and l.fnsku == fnsku)
        # Prefer immutable dispatch identities; master mappings are only a fallback.
        maps = self.env['gt.fba.sku.map'].search([('company_id', '=', self.company_id.id), ('account_id', '=', self.account_id.id)])
        sku_maps = maps.filtered(lambda m: bool(sku) and m.merchant_sku == sku)
        fn_maps = maps.filtered(lambda m: bool(fnsku) and m.fnsku == fnsku)
        sp = by_sku.product_id if by_sku else sku_maps.product_id
        fp = by_fnsku.product_id if by_fnsku else fn_maps.product_id
        if sku and fnsku and sp and fp and sp != fp:
            return 'conflicting', empty, frozen.browse(), False
        both = by_sku & by_fnsku
        match = both or by_fnsku or by_sku
        if len(match) > 1:
            return 'ambiguous', empty, frozen.browse(), False
        if match:
            # A supplied secondary identity must be compatible with the frozen row.
            if sku and fnsku and ((match.merchant_sku and match.merchant_sku != sku) or (match.fnsku and match.fnsku != fnsku)):
                return 'conflicting', empty, frozen.browse(), False
            return 'exact', match.product_id, match, 'line:%s' % match.id
        try:
            mapping = self.env['gt.fba.sku.map'].lookup_exact(self.account_id, sku, fnsku)
        except ValidationError:
            candidates = sku_maps | fn_maps
            return ('ambiguous' if len(candidates) > 1 else 'unmapped'), empty, frozen.browse(), False
        # An alias of a dispatched product needs manual verification against frozen identity.
        return 'unexpected', mapping.product_id, frozen.browse(), self._unexpected_identity(
            mapping.product_id, sku, fnsku, mapping)

    def _unexpected_identity(self, product, sku, fnsku, mapping):
        # Several seller SKUs can legitimately map to one Odoo product. Receipt
        # identity must remain SKU-based rather than collapsing to product_id.
        return 'unexpected:' + parser.digest({'product': product.id,
            'sku': mapping.merchant_sku if mapping else sku or '',
            'fnsku': (mapping.fnsku or '') if mapping else fnsku or ''})

    def action_apply(self):
        self.ensure_one()
        return self._apply(False)

    def action_manager_apply(self):
        self.ensure_one()
        manager(self.env)
        return self._apply(True)

    def _apply(self, reviewed):
        # Savepoint protects effective history even if a caller catches a failed action.
        with self.env.cr.savepoint():
            operator(self.env)
            self.check_access('write')
            shipment = self.shipment_id
            shipment._lock()  # Includes a row-version fence for REPEATABLE READ retries.
            self.invalidate_recordset()
            if self.state in ('applied', 'superseded'):
                return self._open()
            self._guard()
            if shipment.state != 'frozen':
                raise UserError(_('The dispatch must remain frozen.'))
            self._scope()
            if not self._validate_source():
                raise UserError(_('Source validation failed. Validate the report to inspect blocking errors.'))
            if self.duplicate_import_id:
                return self.duplicate_import_id._open()
            old = shipment.effective_receipt_id
            if old and self.report_asof < old.report_asof:
                raise UserError(_('Older report retained as history; current observation %s cannot be replaced.') % old.name)
            if self.manager_review:
                if not reviewed:
                    raise UserError(_('Manager review is required for conflicting or decreasing receipt observations.'))
                manager(self.env)
                if not self.review_reason or not self.review_reason.strip():
                    raise UserError(_('Provide an explicit correction or decrease approval reason.'))
            version = shipment.receipt_version + 1
            if old:
                old._set({'state': 'superseded'})
                old.flush_recordset(['state'])
            self._set({'state': 'applied', 'snapshot_version': version, 'applied_by': self.env.uid,
                'applied_date': fields.Datetime.now(), 'previous_import_id': old.id,
                'correction_of_id': old.id if self.manager_review else False,
                'review_user_id': self.env.uid if self.manager_review else False,
                'review_date': fields.Datetime.now() if self.manager_review else False})
            shipment._activate_receipt(self)
            self.message_post(body=_('Receipt snapshot version %s activated. Previous observation: %s. Review: %s') %
                (version, old.name or 'None', self.review_reason or 'Ordinary validated import'))
            self.flush_recordset()
        return self._open()

    def action_reject(self):
        manager(self.env)
        self._guard()
        self._set({'state': 'rejected'})
        return True

    def _open(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'current'}


class ImportLine(models.Model):
    _name = 'gt.fba.import.line'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Immutable source receipt row'
    _order = 'source_row, id'

    batch_id = fields.Many2one('gt.fba.import.batch', required=True, ondelete='restrict', check_company=True)
    shipment_id = fields.Many2one(related='batch_id.shipment_id', store=True)
    source_row = fields.Integer(required=True)
    source_identifier = fields.Char()
    raw_shipment = fields.Char(string='Amazon Shipment ID')
    raw_sku = fields.Char()
    raw_fnsku = fields.Char()
    raw_asin = fields.Char()
    merchant_sku = fields.Char(string='Merchant SKU')
    fnsku = fields.Char(string='FNSKU')
    asin = fields.Char(string='ASIN')
    product_id = fields.Many2one('product.product', check_company=True)
    shipment_line_id = fields.Many2one('gt.fba.shipment.line', check_company=True, ondelete='restrict')
    canonical_identity = fields.Char()
    received_qty = fields.Integer()
    expected_qty = fields.Integer()
    expected_provided = fields.Boolean()
    mapping_status = fields.Selection([('exact', 'Exact Match'), ('unmapped', 'Unmapped'), ('ambiguous', 'Ambiguous'),
        ('unexpected', 'Unexpected SKU'), ('conflicting', 'Conflicting Identifiers')], default='unmapped')
    validation_status = fields.Selection([('pending', 'Pending'), ('valid', 'Valid'), ('invalid', 'Invalid')], default='pending')
    error_code = fields.Char()
    error_description = fields.Text()
    raw_data = fields.Json()
    report_asof = fields.Datetime()
    raw_status = fields.Char()
    normalized_status = fields.Char()
    fulfillment_center = fields.Char()
    unexpected = fields.Boolean()
    resolution_ids = fields.One2many('gt.fba.import.resolution', 'line_id')

    _source_unique = models.Constraint('UNIQUE(batch_id, source_row)', 'Source row already exists.')

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Receipt rows can only be created by the source parser.'))

    def _create_source(self, vals_list):
        operator(self.env)
        return super(ImportLine, clean_defaults(self)).create(vals_list)

    def _set(self, vals):
        return super().write(vals)

    def write(self, vals):
        raise AccessError(_('Original quantities, identifiers and row provenance cannot be edited.'))

    def unlink(self):
        raise AccessError(_('Original receipt rows cannot be deleted.'))

    def action_propose(self):
        self.ensure_one()
        self.batch_id._guard()
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.import.resolution', 'view_mode': 'form',
            'target': 'new', 'context': {'default_line_id': self.id, 'default_company_id': self.company_id.id,
                                        'default_product_id': self.product_id.id}}


class Resolution(models.Model):
    _name = 'gt.fba.import.resolution'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Reviewed receipt identity proposal'

    line_id = fields.Many2one('gt.fba.import.line', required=True, check_company=True, ondelete='restrict')
    batch_id = fields.Many2one(related='line_id.batch_id', store=True)
    shipment_id = fields.Many2one(related='line_id.shipment_id', store=True)
    raw_sku = fields.Char(related='line_id.raw_sku')
    raw_fnsku = fields.Char(related='line_id.raw_fnsku')
    product_id = fields.Many2one('product.product', required=True, check_company=True, ondelete='restrict')
    shipment_line_id = fields.Many2one('gt.fba.shipment.line', check_company=True, ondelete='restrict', string='Explicit frozen alias target')
    reason = fields.Text(required=True)
    state = fields.Selection([('proposed', 'Awaiting Manager Review'), ('approved', 'Approved'), ('rejected', 'Rejected')], default='proposed', readonly=True)
    source_digest = fields.Char(readonly=True)
    resolved_by = fields.Many2one('res.users', readonly=True)
    resolved_date = fields.Datetime(readonly=True)
    previous_mapping_id = fields.Many2one('gt.fba.sku.map', readonly=True)
    resulting_mapping_id = fields.Many2one('gt.fba.sku.map', readonly=True)

    _one_approved = models.UniqueIndex("(line_id) WHERE state = 'approved'", 'One approved resolution per source row is permitted.')

    @api.model_create_multi
    def create(self, vals_list):
        operator(self.env)
        for vals in vals_list:
            if set(vals) - {'line_id', 'company_id', 'product_id', 'reason', 'shipment_line_id'}:
                raise AccessError(_('Resolution approval fields are controlled.'))
            line = self.env['gt.fba.import.line'].browse(vals.get('line_id'))
            if not line.exists():
                raise ValidationError(_('Choose an existing source receipt row before proposing an identity.'))
            line.check_access('read')
            line.batch_id._guard()
            if vals.get('company_id', line.company_id.id) != line.company_id.id:
                raise AccessError(_('Resolution company must match its source import.'))
            vals['company_id'] = line.company_id.id
            vals['source_digest'] = parser.digest(line.raw_data)
            vals['previous_mapping_id'] = line.shipment_line_id.mapping_id.id
        return super(Resolution, clean_defaults(self)).create(vals_list)

    @api.constrains('product_id', 'reason', 'company_id', 'line_id', 'shipment_line_id')
    def _validate_proposal(self):
        for r in self:
            target = r.shipment_line_id
            if target:
                if target.shipment_id != r.shipment_id or target.product_id != r.product_id:
                    raise ValidationError(_('Alias target must be a frozen identity in this shipment with the verified product.'))
                if r.line_id.fnsku and target.fnsku and r.line_id.fnsku != target.fnsku:
                    raise ValidationError(_('Different FNSKU identities cannot be merged by a product-only resolution.'))
                if r.line_id.mapping_status == 'unexpected':
                    raise ValidationError(_('A distinct mapped SKU remains an unexpected identity; do not merge it into dispatch.'))
            if r.product_id.company_id and r.product_id.company_id != r.company_id:
                raise ValidationError(_('Candidate product is outside the import company.'))
            if not r.reason or not r.reason.strip() or len(r.reason) > 4096:
                raise ValidationError(_('Provide a resolution reason of up to 4096 characters.'))
            if r.company_id != r.line_id.company_id:
                raise ValidationError(_('Resolution and import companies must match.'))

    def write(self, vals):
        operator(self.env)
        self.check_access('write')
        self.batch_id._guard()
        if any(r.state != 'proposed' for r in self) or set(vals) - {'product_id', 'reason', 'shipment_line_id'}:
            raise AccessError(_('Reviewed resolutions and approval fields are immutable.'))
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Mapping review history cannot be deleted.'))

    def action_approve(self):
        manager(self.env)
        for r in self:
            r.check_access('write')
            r.batch_id._guard()
            if r.state != 'proposed' or r.line_id.mapping_status == 'conflicting':
                raise UserError(_('Conflicting identifiers require a corrected source report; only pending proposals can be approved.'))
            r._validate_proposal()
            try:
                mapping = self.env['gt.fba.sku.map'].lookup_exact(r.batch_id.account_id,
                    r.line_id.merchant_sku, r.line_id.fnsku)
                if mapping.product_id != r.product_id:
                    mapping = mapping.browse()
            except ValidationError:
                mapping = self.env['gt.fba.sku.map'].browse()
            super(Resolution, r).write({'state': 'approved', 'resolved_by': self.env.uid,
                'resolved_date': fields.Datetime.now(), 'resulting_mapping_id': mapping.id})
            r.batch_id.message_post(body=_('Source row %s identity approved: %s. Reason: %s') % (r.line_id.source_row, r.product_id.display_name, r.reason))
            r.batch_id._validate_source()
        return True

    def action_reject(self):
        manager(self.env)
        self.check_access('write')
        self.batch_id._guard()
        if any(r.state != 'proposed' for r in self):
            raise UserError(_('Only proposed resolutions can be rejected.'))
        return super().write({'state': 'rejected', 'resolved_by': self.env.uid, 'resolved_date': fields.Datetime.now()})


class ReceiptShipment(models.Model):
    _inherit = 'gt.fba.shipment'

    receipt_import_ids = fields.One2many('gt.fba.import.batch', 'shipment_id')
    receipt_import_count = fields.Integer(compute='_receipt_totals')
    effective_receipt_id = fields.Many2one('gt.fba.import.batch', readonly=True, copy=False, ondelete='restrict')
    latest_complete_receipt_id = fields.Many2one('gt.fba.import.batch', readonly=True, copy=False, ondelete='restrict')
    receipt_version = fields.Integer(readonly=True, copy=False)
    latest_report_asof = fields.Datetime(related='effective_receipt_id.report_asof')
    receipt_coverage = fields.Selection(related='effective_receipt_id.coverage_status')
    receipt_units = fields.Float(related='effective_receipt_id.received_units')
    last_receipt_import_date = fields.Datetime(related='effective_receipt_id.applied_date')
    receipt_available = fields.Boolean(compute='_receipt_totals')

    @api.model_create_multi
    def create(self, vals_list):
        return super(ReceiptShipment, clean_defaults(self)).create(vals_list)

    @staticmethod
    def _protected():
        from .shipment import Shipment
        return Shipment._protected() | {'effective_receipt_id', 'latest_complete_receipt_id', 'receipt_version'}

    @api.depends('receipt_import_ids', 'effective_receipt_id')
    def _receipt_totals(self):
        for r in self:
            r.receipt_import_count = len(r.receipt_import_ids)
            r.receipt_available = bool(r.effective_receipt_id)

    def _activate_receipt(self, batch):
        # Deliberately bypass dispatch write: only receipt pointers are changed.
        from .shipment import Shipment
        vals = {'effective_receipt_id': batch.id, 'receipt_version': batch.snapshot_version}
        if batch.coverage_status == 'complete':
            vals['latest_complete_receipt_id'] = batch.id
        return super(Shipment, self).write(vals)

    def action_receipt_imports(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Receipt Imports'), 'res_model': 'gt.fba.import.batch',
            'view_mode': 'list,form', 'domain': [('shipment_id', '=', self.id)]}

    def action_import_receipt(self):
        self.ensure_one()
        operator(self.env)
        self.check_access('write')
        return {'type': 'ir.actions.act_window', 'name': _('Import Receipt Report'), 'res_model': 'gt.fba.import.wizard',
            'view_mode': 'form', 'target': 'new', 'context': {'default_shipment_id': self.id,
                'default_account_id': self.account_id.id, 'default_company_id': self.company_id.id}}

    def receipt_snapshot(self, complete=False, import_id=None):
        """Phase 3 public read service: None quantity means unreported, never zero.

        Optional import_id selects an applied historical observation in this shipment.
        complete=True selects the last historically complete observation.
        """
        self.ensure_one()
        self._allowed_company()
        batch = self.env['gt.fba.import.batch'].browse(import_id) if import_id else (
            self.latest_complete_receipt_id if complete else self.effective_receipt_id)
        if batch:
            batch.check_access('read')
            if batch.shipment_id != self or batch.state not in ('applied', 'superseded'):
                raise AccessError(_('Only applied history of this shipment may be read.'))
        result = {'shipment_id': self.id, 'import_id': batch.id or None,
            'version': batch.snapshot_version or None, 'asof': fields.Datetime.to_string(batch.report_asof) if batch else None,
            'coverage': batch.coverage_status if batch else 'unavailable', 'rows': []}
        covered = set()
        for line in batch.line_ids:
            covered.add(line.shipment_line_id.id)
            result['rows'].append({'identity': line.canonical_identity, 'shipment_line_id': line.shipment_line_id.id or None,
                'product_id': line.product_id.id, 'merchant_sku': line.merchant_sku or None, 'fnsku': line.fnsku or None,
                'received_qty': line.received_qty, 'explicit_zero': line.received_qty == 0, 'unreported': False,
                'unexpected': line.unexpected, 'mapping_status': line.mapping_status, 'source_line_ids': [line.id],
                'raw_status': line.raw_status or None, 'normalized_status': line.normalized_status or None,
                'status_asof': fields.Datetime.to_string(line.report_asof) if line.raw_status else None})
        for line in self.line_ids.filtered(lambda l: l.id not in covered):
            result['rows'].append({'identity': 'line:%s' % line.id, 'shipment_line_id': line.id,
                'product_id': line.product_id.id, 'merchant_sku': line.merchant_sku, 'fnsku': line.fnsku or None,
                'received_qty': None, 'explicit_zero': False, 'unreported': True, 'unexpected': False,
                'mapping_status': 'unreported', 'source_line_ids': []})
        result['rows'].sort(key=lambda r: r['identity'])
        return result
