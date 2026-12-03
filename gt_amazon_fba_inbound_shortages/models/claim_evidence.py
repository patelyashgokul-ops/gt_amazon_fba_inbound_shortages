import base64

from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import manager
from .receipt import operator, clean_defaults
from .claim_tools import CATEGORIES, document_type, digest
from odoo.tools.binary import BinaryValue


class Evidence(models.Model):
    _name = 'gt.fba.evidence'
    _inherit = ['gt.fba.company.mixin', 'mail.thread']
    _description = 'Private reviewed source evidence document'

    name = fields.Char(required=True, readonly=True, default='New')
    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict')
    shipment_id = fields.Many2one(related='claim_id.shipment_id', store=True)
    line_ids = fields.Many2many('gt.fba.claim.line', 'gt_fba_line_evidence_rel', 'evidence_id', 'line_id')
    carton_ids = fields.Many2many('gt.fba.carton')
    category = fields.Selection(CATEGORIES, required=True)
    title = fields.Char(required=True)
    filename = fields.Char(required=True)
    upload = fields.Binary(attachment=False, store=False, string='Upload source document')
    attachment_id = fields.Many2one('ir.attachment', readonly=True, ondelete='restrict')
    mimetype = fields.Char(readonly=True)
    file_size = fields.Integer(readonly=True)
    checksum = fields.Char(readonly=True)
    document_date = fields.Date()
    issuer = fields.Char()
    document_reference = fields.Char()
    source = fields.Text(required=True)
    source_model = fields.Char(readonly=True)
    source_res_id = fields.Integer(readonly=True)
    source_attachment_id = fields.Many2one('ir.attachment', readonly=True, ondelete='restrict')
    uploaded_by = fields.Many2one('res.users', readonly=True)
    uploaded_at = fields.Datetime(readonly=True)
    status = fields.Selection([('pending', 'Pending Review'), ('verified', 'Verified'), ('rejected', 'Rejected'), ('superseded', 'Superseded')], default='pending', required=True, readonly=True, tracking=True)
    verified_by = fields.Many2one('res.users', readonly=True)
    verified_at = fields.Datetime(readonly=True)
    rejection_reason = fields.Text(readonly=True)
    confidential = fields.Boolean(default=False)
    external_share = fields.Boolean(default=False, string='Explicitly intended for external submission')
    supersedes_id = fields.Many2one('gt.fba.evidence', check_company=True, ondelete='restrict')
    notes = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        operator(self.env)
        result = self.browse()
        for incoming in vals_list:
            vals = dict(incoming)
            if vals.get('name') in (False, None, 'New'):
                vals.pop('name', None)
            protected = {'name', 'attachment_id', 'mimetype', 'file_size', 'checksum', 'status', 'uploaded_by', 'uploaded_at', 'verified_by', 'verified_at', 'rejection_reason', 'source_model', 'source_res_id', 'source_attachment_id'}
            if protected & vals.keys():
                raise AccessError(_('Evidence identity, file and review facts are controlled.'))
            claim = self.env['gt.fba.claim'].browse(vals['claim_id'])
            claim._lock()
            if claim.state in ('resolved', 'cancelled'):
                raise UserError(_('Closed claim evidence is retained and cannot be extended.'))
            if claim.company_id.id != vals.get('company_id', self.env.company.id):
                raise AccessError(_('Evidence company must match its claim.'))
            try:
                encoded = vals.pop('upload', b'')
                maximum = claim.account_id.evidence_max_mb * 1024 * 1024
                if isinstance(encoded, dict):
                    if set(encoded) - {'filename','content'} or 'content' not in encoded:
                        raise ValueError('Provide a native binary filename/content payload.')
                    upload_name = encoded.get('filename')
                    if upload_name and vals.get('filename') and upload_name != vals['filename']:
                        raise ValueError('Upload filename does not match the document filename.')
                    if upload_name:
                        vals['filename'] = upload_name
                    encoded = encoded['content']
                if isinstance(encoded, BinaryValue):
                    if encoded.size > maximum:
                        raise ValueError('Evidence exceeds the configured upload size limit.')
                    data = bytes(encoded)
                else:
                    if not isinstance(encoded, (str, bytes)) or len(encoded) > (maximum + 2) // 3 * 4 + 4:
                        raise ValueError('Invalid or oversized encoded evidence.')
                    data = base64.b64decode(encoded, validate=True)
                mime = document_type(data, vals.get('filename', ''), claim.account_id.evidence_max_mb * 1024 * 1024)
            except (ValueError, TypeError, OSError) as exc:
                raise ValidationError(str(exc)) from exc
            vals.update(name=self.env['ir.sequence'].with_company(claim.company_id).next_by_code('gt.fba.evidence'),
                checksum=digest(data), file_size=len(data), mimetype=mime,
                uploaded_by=self.env.uid, uploaded_at=fields.Datetime.now())
            record = super(Evidence, clean_defaults(self)).create(vals)
            attachment = self.env['ir.attachment'].create({'name': record.filename, 'raw': data,
                'mimetype': mime, 'res_model': self._name, 'res_id': record.id,
                'company_id': record.company_id.id, 'public': False})
            record._put({'attachment_id': attachment.id})
            record._validate_scope()
            if record.supersedes_id:
                affected = claim.checklist_ids.filtered(lambda r: record.supersedes_id in r.evidence_ids)
                affected._update({'status': 'pending', 'reviewed_by': False, 'review_reference': False})
            if claim.state in ('approved', 'review') and not claim.submitted_revision_id:
                claim._withdraw()
                claim._put({'state': 'evidence_pending'})
                claim._close_activities('manager-review')
            result |= record
        return result

    def _put(self, vals):
        return super().write(vals)

    @api.model
    def _link_authorized_attachment(self, claim, attachment, category, title, provenance):
        operator(self.env)
        claim._lock()
        attachment.check_access('read')
        if (not attachment or attachment.public or attachment.res_model not in self.env or not attachment.res_id or
                attachment.company_id and attachment.company_id != claim.company_id):
            raise AccessError(_('Use a private authorized source attachment in the claim company.'))
        parent = self.env[attachment.res_model].browse(attachment.res_id).exists()
        parent.check_access('read')
        if not parent or 'company_id' not in parent._fields or parent.company_id != claim.company_id:
            raise AccessError(_('The source record must belong to the same company.'))
        evidence = self.create({'company_id': claim.company_id.id, 'claim_id': claim.id, 'category': category,
            'title': title, 'source': provenance, 'filename': attachment.name,
            'upload': base64.b64encode(bytes(attachment.raw)), 'external_share': False})
        evidence._put({'source_model': parent._name, 'source_res_id': parent.id, 'source_attachment_id': attachment.id})
        return evidence

    def write(self, vals):
        operator(self.env)
        self.claim_id._lock()
        if any(e.status != 'pending' for e in self) or self._frozen():
            raise AccessError(_('Reviewed evidence is immutable. Upload a replacement version.'))
        if set(vals) - {'title', 'document_date', 'issuer', 'document_reference', 'source', 'notes', 'line_ids', 'carton_ids', 'confidential', 'external_share'}:
            raise AccessError(_('Source files and review facts cannot be overwritten.'))
        result = super().write(vals)
        self._validate_scope()
        return result

    def unlink(self):
        raise AccessError(_('Evidence and its original document must be retained.'))

    def _frozen(self):
        return bool(self.env['gt.fba.claim.revision'].search_count([('evidence_ids', 'in', self.ids)]))

    @api.constrains('claim_id', 'line_ids', 'carton_ids', 'supersedes_id', 'attachment_id', 'title', 'issuer')
    def _validate_scope(self):
        for e in self:
            if len(e.title or '') > 240 or len(e.issuer or '') > 120:
                raise ValidationError(_('Use a document title up to 240 characters and issuer up to 120 characters; retain full detail in source notes.'))
            if any(l.claim_id != e.claim_id for l in e.line_ids) or any(c.shipment_id != e.shipment_id for c in e.carton_ids):
                raise ValidationError(_('Evidence scope must belong to the same claim and shipment.'))
            if e.supersedes_id and e.supersedes_id.claim_id != e.claim_id:
                raise ValidationError(_('A replacement must remain in the same consolidated claim.'))
            a = e.attachment_id
            if a and (a.company_id != e.company_id or a.res_model != e._name or a.res_id != e.id or a.public or a.access_token):
                raise AccessError(_('Evidence attachment must be private and owned by this evidence record.'))

    def _verify_integrity(self):
        for e in self:
            e._allowed_company()
            e._validate_scope()
            e.attachment_id.check_access('read')
            if not e.attachment_id or digest(e.attachment_id.raw) != e.checksum:
                raise UserError(_('Evidence integrity failure: %s. Preserve the file and request authorized investigation.') % e.display_name)
        return True

    def action_submit_evidence_for_review(self):
        operator(self.env)
        self.claim_id._lock()
        for e in self:
            if e.status != 'pending':
                raise UserError(_('Only pending evidence can be submitted for review.'))
            e._verify_integrity()
            e.claim_id._activity('evidence-%s' % e.id, 'Review authenticity and relevant scope for %s.' % e.name)

    def action_verify_evidence(self):
        manager(self.env)
        self.claim_id._lock()
        for e in self:
            if e.status == 'verified':
                e._verify_integrity()
                continue
            if e.status != 'pending':
                raise UserError(_('Only pending evidence can be verified.'))
            e._verify_integrity()
            e._put({'status': 'verified', 'verified_by': self.env.uid, 'verified_at': fields.Datetime.now()})
            e.claim_id._event('verified', 'Document reviewed internally: %s. This does not imply Amazon acceptance.' % e.name)
            e.claim_id._close_activities('evidence-%s' % e.id)

    def action_reject_evidence(self):
        self.ensure_one()
        return self.claim_id._wizard('evidence_reject') | {'context': {'default_claim_id': self.claim_id.id,
            'default_company_id': self.company_id.id, 'default_operation': 'evidence_reject', 'default_evidence_id': self.id}}

    def _reject(self, reason):
        manager(self.env)
        self.claim_id._lock()
        if self._frozen() or any(e.status != 'pending' for e in self) or not reason:
            raise UserError(_('Reject pending, unfrozen evidence with a documented reason.'))
        self._put({'status': 'rejected', 'rejection_reason': reason, 'verified_by': self.env.uid, 'verified_at': fields.Datetime.now()})

    def action_supersede_evidence(self):
        manager(self.env)
        self.claim_id._lock()
        for e in self:
            replacement = self.search([('supersedes_id', '=', e.id), ('status', '=', 'verified')])
            if not replacement or e._frozen():
                raise UserError(_('A verified replacement is required. Documents in approved revisions remain immutable; retain them as history.'))
            e._put({'status': 'superseded'})
            e.claim_id._event('investigation', 'Evidence superseded: %s by %s.' % (e.name, replacement[0].name))

    def _snapshot(self):
        return {'id': self.id, 'reference': self.name, 'title': self.title, 'filename': self.filename,
            'category': self.category, 'document_date': str(self.document_date or ''), 'issuer': self.issuer or '',
            'category_label': dict(CATEGORIES)[self.category],
            'checksum': self.checksum, 'size': self.file_size, 'status': self.status,
            'attachment_id': self.attachment_id.id, 'verified_by': self.verified_by.name,
            'verified_at': str(self.verified_at), 'external_share': self.external_share, 'confidential': self.confidential}


class Checklist(models.Model):
    _name = 'gt.fba.evidence.checklist'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Policy revision evidence requirement and scoped review'

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict')
    requirement_id = fields.Many2one('gt.fba.policy.requirement', check_company=True, ondelete='restrict')
    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    category = fields.Selection(CATEGORIES, required=True)
    mandatory = fields.Boolean(default=True)
    scope = fields.Selection([('shipment', 'Shipment'), ('claim', 'Claim'), ('sku', 'SKU identity'), ('carton', 'Carton')], required=True)
    line_id = fields.Many2one('gt.fba.claim.line', check_company=True, ondelete='restrict')
    carton_id = fields.Many2one('gt.fba.carton', check_company=True, ondelete='restrict')
    evidence_ids = fields.Many2many('gt.fba.evidence')
    status = fields.Selection([('missing', 'Missing'), ('uploaded', 'Uploaded'), ('pending', 'Pending Verification'),
        ('verified', 'Verified'), ('rejected', 'Rejected'), ('na', 'Not Applicable'), ('exception', 'Authorized Internal Exception')], default='missing', required=True)
    missing_reason = fields.Text()
    waiver_reason = fields.Text()
    waived_by = fields.Many2one('res.users')
    waived_at = fields.Datetime()
    reviewed_by = fields.Many2one('res.users')
    review_reference = fields.Text()

    _requirement_unique = models.UniqueIndex("(claim_id, requirement_id, COALESCE(line_id, 0), COALESCE(carton_id, 0)) WHERE active AND requirement_id IS NOT NULL", 'Requirement scope already exists.')

    def write(self, vals):
        self._editable_requirement()
        if set(vals) - {'evidence_ids', 'missing_reason'}:
            raise AccessError(_('Requirement verification and policy facts are controlled.'))
        result = self._update(vals)
        self._update({'status': 'pending' if self.evidence_ids else 'missing', 'reviewed_by': False, 'review_reference': False})
        self._scope()
        return result

    def _retire(self):
        self._update({'active': False})
        self.flush_recordset(['active'])

    def _scope(self):
        for r in self:
            if (r.line_id and r.line_id.claim_id != r.claim_id) or (r.carton_id and r.carton_id.shipment_id != r.claim_id.shipment_id):
                raise ValidationError(_('Checklist scope belongs to another claim.'))
            for e in r.evidence_ids:
                if r.claim_id.evidence_ids.filtered(lambda replacement: replacement.supersedes_id == e and replacement.status != 'rejected'):
                    raise ValidationError(_('A replacement document is pending or current. Verify and link its current version to this requirement.'))
                if e.claim_id != r.claim_id or e.category != r.category or not e.external_share or e.confidential:
                    raise ValidationError(_('Use relevant evidence of the accepted category explicitly authorized for submission.'))
                if r.scope == 'sku' and r.line_id not in e.line_ids or r.scope == 'carton' and r.carton_id not in e.carton_ids:
                    raise ValidationError(_('Evidence must explicitly cover the required SKU identity or carton.'))

    def action_verify_requirement(self):
        manager(self.env)
        self._editable_requirement()
        self._scope()
        for r in self:
            if not r.evidence_ids or any(e.status != 'verified' for e in r.evidence_ids):
                raise UserError(_('Verify the relevant evidence documents first.'))
            r.evidence_ids._verify_integrity()
            r._update({'status': 'verified', 'reviewed_by': self.env.uid,
                'review_reference': 'Manager confirms category, authenticity review and this exact requirement scope.'})

    def _editable_requirement(self):
        for r in self:
            c = r.claim_id
            c._lock()
            if c.submitted_revision_id and c.state == 'additional':
                frozen_ids = {item['id'] for rev in c.revision_ids for item in rev.snapshot.get('checklist', [])}
                if r.id in frozen_ids:
                    raise AccessError(_('Submitted requirement history cannot be changed. Review the new supplemental requirement.'))
            else:
                c._editable()

    def _validate_satisfaction(self):
        self._scope()
        for r in self:
            if r.status in ('exception', 'na'):
                if not r.requirement_id.alternative_allowed or not r.waiver_reason or not r.waived_by:
                    raise UserError(_('Mandatory external requirements cannot be waived internally.'))
            elif r.status != 'verified' or not r.reviewed_by or not r.evidence_ids or any(e.status != 'verified' for e in r.evidence_ids):
                raise UserError(_('Mandatory requirement not verified: %s.') % r.name)
            r.evidence_ids._verify_integrity()

    def _snapshot(self):
        return {'id': self.id, 'name': self.name, 'category': self.category, 'scope': self.scope,
            'mandatory': self.mandatory, 'status': self.status, 'evidence_ids': self.evidence_ids.ids,
            'line_id': self.line_id.id, 'carton_id': self.carton_id.id, 'waiver_reason': self.waiver_reason or '',
            'reviewed_by': self.reviewed_by.name, 'review_reference': self.review_reference or ''}


class ClaimAttachment(models.Model):
    _inherit = 'ir.attachment'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            parent = self._fba_parent(vals.get('res_model'), vals.get('res_id'))
            if parent and 'company_id' in vals and vals['company_id'] != parent.company_id.id:
                raise AccessError(_('Reject cross-company FBA attachment creation; use the parent company.'))
        return super().create(vals_list)

    def _claim_attachment_guard(self, parent):
        if parent and parent._name in ('gt.fba.evidence', 'gt.fba.claim.export'):
            parent._allowed_company()
            parent.claim_id._lock()
            if self and parent.attachment_id in self:
                raise AccessError(_('Original evidence and stored export bytes are immutable and retained.'))

    def write(self, vals):
        for a in self:
            p = a._fba_parent(a.res_model, a.res_id)
            a._claim_attachment_guard(p)
            if p and vals.get('company_id', a.company_id.id) != p.company_id.id:
                raise AccessError(_('FBA attachment company reassignment is prohibited.'))
        return super().write(vals)

    def unlink(self):
        for a in self:
            a._claim_attachment_guard(a._fba_parent(a.res_model, a.res_id))
        return super().unlink()
