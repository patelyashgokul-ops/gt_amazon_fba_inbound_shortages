import base64
import io
import zipfile

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from .common import manager
from .claim_tools import canonical, digest, safe_name, csv_bytes, DISCLAIMER


class ClaimExport(models.Model):
    _name = 'gt.fba.claim.export'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Retained authorized claim export bytes and checksum'
    _order = 'id desc'

    name = fields.Char(required=True)
    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict')
    revision_id = fields.Many2one('gt.fba.claim.revision', required=True, check_company=True, ondelete='restrict')
    export_type = fields.Selection([('pdf', 'PDF'), ('zip', 'Evidence ZIP')], required=True)
    generated_by = fields.Many2one('res.users', required=True)
    generated_at = fields.Datetime(required=True)
    filename = fields.Char(required=True)
    file_size = fields.Integer()
    checksum = fields.Char()
    status = fields.Selection([('success', 'Successful'), ('failed', 'Failed')], required=True)
    attachment_id = fields.Many2one('ir.attachment', ondelete='restrict')
    failure_description = fields.Text()

    def action_download(self):
        self.ensure_one()
        self._allowed_company()
        self.claim_id.check_access('read')
        if not self.attachment_id or digest(self.attachment_id.raw) != self.checksum:
            raise UserError(_('Stored export is missing or has failed its integrity check.'))
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % self.attachment_id.id, 'target': 'self'}


class ClaimPackage(models.Model):
    _inherit = 'gt.fba.claim'

    def _package_revision(self):
        manager(self.env)
        self.ensure_one()
        self._lock()
        supplemental = self.revision_id.snapshot.get('package_kind') == 'supplement' if self.revision_id else False
        if (self.stale and not supplemental) or self.material_changes or not self.revision_id or self.revision_id.status not in ('approved', 'submitted'):
            raise UserError(_('Only a current approved revision can generate a current submission package. Historical exports remain separately available.'))
        if not self.submitted_revision_id:
            self._review_ready()
        self.revision_id.evidence_ids._verify_integrity()
        if digest(canonical(self.revision_id.snapshot).encode()) != self.revision_id.fingerprint:
            raise UserError(_('Approved revision fingerprint mismatch.'))
        return self.revision_id

    def _pdf(self, revision):
        self._allowed_company()
        revision._allowed_company()
        pdf, kind = self.env['ir.actions.report'].with_company(self.company_id).with_context(force_report_rendering=True)._render_qweb_pdf(
            'gt_amazon_fba_inbound_shortages.report_claim_summary', res_ids=revision.ids)
        if kind != 'pdf' or not pdf.startswith(b'%PDF-'):
            raise UserError(_('Odoo PDF rendering did not return a real PDF. Configure a supported wkhtmltopdf installation.'))
        return pdf

    def _stored_export(self, revision, kind, raw, filename):
        export = self.env['gt.fba.claim.export']._insert({'name': '%s/R%02d/%s' % (self.name, revision.number, kind),
            'company_id': self.company_id.id, 'claim_id': self.id, 'revision_id': revision.id, 'export_type': kind,
            'generated_by': self.env.uid, 'generated_at': fields.Datetime.now(), 'filename': filename,
            'file_size': len(raw), 'checksum': digest(raw), 'status': 'success'})
        attachment = self.env['ir.attachment'].create({'name': filename, 'raw': raw,
            'res_model': export._name, 'res_id': export.id, 'company_id': self.company_id.id,
            'mimetype': 'application/pdf' if kind == 'pdf' else 'application/zip', 'public': False})
        export._update({'attachment_id': attachment.id})
        self._event('export', 'Generated %s for approved revision %s; SHA-256 %s.' % (kind, revision.number, export.checksum))
        return export

    def _existing_export(self, revision, kind):
        return self.env['gt.fba.claim.export'].search([('claim_id', '=', self.id), ('revision_id', '=', revision.id),
            ('export_type', '=', kind), ('status', '=', 'success')], limit=1)

    def _generate_claim_pdf(self):
        revision = self._package_revision()
        export = self._existing_export(revision, 'pdf')
        if not export:
            export = self._stored_export(revision, 'pdf', self._pdf(revision), safe_name('%s_R%02d.pdf' % (self.name, revision.number)))
        return export.action_download()

    def _export_claim_package(self):
        revision = self._package_revision()
        existing = self._existing_export(revision, 'zip')
        if existing:
            return existing.action_download()
        evidence = revision.evidence_ids
        maximum = self.account_id.package_max_mb * 1024 * 1024
        if len(evidence) > self.account_id.package_max_files or sum(evidence.mapped('file_size')) > maximum:
            raise UserError(_('Package exceeds the configured document count or uncompressed size limit. Review the seller account limits and submission scope; files will not be silently omitted.'))
        s = revision.snapshot
        root = safe_name(self.name) + '/'
        entries = {'00_Claim_Summary.pdf': self._pdf(revision)}
        columns = ['merchant_sku', 'fnsku', 'asin', 'dispatched_qty', 'received_qty', 'original_shortage', 'approved_qty', 'unit_cost', 'cost_basis', 'exclusion_reason']
        entries['01_Shortage_Lines.csv'] = csv_bytes([columns] + [[line.get(k, '') for k in columns] for line in s['lines']])
        columns = ['name', 'category', 'scope', 'mandatory', 'status', 'waiver_reason']
        entries['02_Evidence_Checklist.csv'] = csv_bytes([columns] + [[r.get(k, '') for k in columns] for r in s['checklist']])
        folders = {'packing': '03_Packing_And_Dispatch', 'carton': '03_Packing_And_Dispatch', 'dispatch': '03_Packing_And_Dispatch',
            'purchase': '04_Ownership_Proof', 'supplier': '04_Ownership_Proof', 'ownership': '04_Ownership_Proof',
            'tracking': '05_Carrier_And_Delivery', 'delivery': '05_Carrier_And_Delivery', 'lading': '05_Carrier_And_Delivery',
            'receipt': '06_Amazon_Receipt_Reports'}
        manifest_files = []
        for item in s['evidence']:
            e = evidence.filtered(lambda e: e.id == item['id'])
            if len(e) != 1 or e.company_id != self.company_id or e.checksum != item['checksum']:
                raise AccessError(_('Approved evidence manifest does not match authorized documents.'))
            e._verify_integrity()
            if e.confidential or not e.external_share:
                raise AccessError(_('Approved submission scope contains a document not authorized for external sharing.'))
            # ID prefix provides stable collision safety, even on case-insensitive extractors.
            path = '%s/%s_%s' % (folders.get(item['category'], '07_Additional_Evidence'), e.id, safe_name(item['filename']))
            entries[path] = bytes(e.attachment_id.raw)
            manifest_files.append(dict(item, archive_path=root + path))
        manifest = {'claim_reference': s['claim'], 'revision': revision.number, 'revision_fingerprint': revision.fingerprint,
            'amazon_shipment_id': s['amazon_shipment_id'], 'seller': s['seller'], 'marketplace': s['marketplace'],
            'dispatch_fingerprint': s['dispatch_fingerprint'], 'receipt_id': s['receipt_id'],
            'reconciliation_version': s['reconciliation_version'], 'policy': s['policy'], 'deadline': s['deadline'],
            'approval_date': s['approval_date'], 'approved_by': s['approved_by'], 'approved_lines': s['lines'],
            'cost_basis': revision.cost_basis, 'currency': s['currency'], 'evidence': manifest_files,
            'generated_at': str(fields.Datetime.now())}
        entries['08_Evidence_Manifest.json'] = canonical(manifest).encode('utf-8')
        entries['README.txt'] = (DISCLAIMER + '\n\nPrepared by the Golok Technology application.\n'
            'This convenience ZIP is not an official Amazon-required upload format.\n'
            'The seller must manually review and submit appropriate evidence through the applicable Seller Central workflow.\n'
            'Internal verification does not establish Amazon acceptance. There is no reimbursement guarantee.\n'
            'Original evidence bytes are preserved. CSV summaries are application-generated diagnostic documents.\n').encode('utf-8')
        entries['09_SHA256SUMS.txt'] = ''.join('%s  %s\n' % (digest(raw), path) for path, raw in sorted(entries.items())).encode()
        if sum(map(len, entries.values())) > maximum:
            raise UserError(_('Total uncompressed package exceeds the configured limit including generated summaries.'))
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            for path, raw in entries.items():
                archive.writestr(root + path, raw)
        raw = output.getvalue()
        if len(raw) > maximum:
            raise UserError(_('Generated archive exceeds the configured package size limit.'))
        export = self._stored_export(revision, 'zip', raw, safe_name('%s_%s_R%02d.zip' % (self.name, self.amazon_shipment_id, revision.number)))
        return export.action_download()

    def _run_claim_export(self, kind):
        manager(self.env)
        self.ensure_one()
        self._lock()
        try:
            with self.env.cr.savepoint():
                return self._generate_claim_pdf() if kind == 'pdf' else self._export_claim_package()
        except AccessError:
            raise
        except UserError as exc:
            revision = self.revision_id or self.revision_ids[:1]
            if not revision:
                raise
            description = str(exc)
            self.env['gt.fba.claim.export']._insert({'name': '%s/FAILED/%s' % (self.name, kind),
                'company_id': self.company_id.id, 'claim_id': self.id, 'revision_id': revision.id,
                'export_type': kind, 'generated_by': self.env.uid, 'generated_at': fields.Datetime.now(),
                'filename': '%s_FAILED.%s' % (self.name, kind), 'status': 'failed', 'failure_description': description})
            self._event('integrity' if 'integrity' in description.lower() else 'export', 'Export blocked: '+description)
            return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
                'title': _('Claim export blocked'), 'message': description, 'type': 'danger', 'sticky': True}}

    def action_generate_claim_pdf(self):
        return self._run_claim_export('pdf')

    def action_export_claim_package(self):
        return self._run_claim_export('zip')

    def action_generate_draft_pdf(self):
        from .receipt import operator
        operator(self.env)
        self.ensure_one()
        self._allowed_company()
        if self.submitted_revision_id or self.state in ('approved', 'cancelled', 'resolved'):
            raise UserError(_('Draft reports are available during unsubmitted claim preparation.'))
        return self.env.ref('gt_amazon_fba_inbound_shortages.report_claim_draft').report_action(self)


class ClaimReport(models.AbstractModel):
    _name = 'report.gt_amazon_fba_inbound_shortages.claim_summary'
    _description = 'Authorized immutable revision QWeb report values'

    def _get_report_values(self, docids, data=None):
        revisions = self.env['gt.fba.claim.revision'].browse(docids)
        revisions._allowed_company()
        for revision in revisions:
            revision.claim_id.check_access('read')
            if digest(canonical(revision.snapshot).encode()) != revision.fingerprint:
                raise UserError(_('Revision fingerprint mismatch.'))
        return {'doc_ids': revisions.ids, 'doc_model': 'gt.fba.claim.revision', 'docs': revisions,
            'generated_at': fields.Datetime.now(), 'disclaimer': DISCLAIMER}


class ClaimReportLayout(models.Model):
    _inherit = 'ir.actions.report'

    def _get_layout(self):
        if len(self) == 1 and self.report_name in ('gt_amazon_fba_inbound_shortages.claim_summary', 'gt_amazon_fba_inbound_shortages.claim_draft'):
            return self.env.ref('gt_amazon_fba_inbound_shortages.claim_minimal_layout')
        return super()._get_layout()


class DraftReport(models.AbstractModel):
    _name = 'report.gt_amazon_fba_inbound_shortages.claim_draft'
    _description = 'Watermarked internal draft claim report'

    def _get_report_values(self, docids, data=None):
        claims = self.env['gt.fba.claim'].browse(docids)
        claims._allowed_company()
        return {'docs': claims, 'doc_ids': claims.ids, 'doc_model': 'gt.fba.claim', 'disclaimer': DISCLAIMER}
