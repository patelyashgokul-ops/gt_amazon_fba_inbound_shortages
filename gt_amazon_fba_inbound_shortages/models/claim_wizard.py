from odoo import api, fields, models, Command, _
from odoo.exceptions import UserError, AccessError, ValidationError
from .common import manager
from .receipt import operator
from .claim import EXTERNAL

OPERATIONS = [('deadline', 'Verify Policy Anchor and Recalculate Deadline'), ('return', 'Return for Correction'),
    ('reject', 'Internal Rejection'), ('cancel', 'Cancel Case'), ('submit', 'Record Manual Amazon Submission'),
    ('response', 'Record Genuine Amazon Response'), ('additional', 'Request Additional Evidence'),
    ('followup', 'Schedule Follow-up'), ('correct_case', 'Correct External Case Identifier'),
    ('material', 'Review Material Source Change'), ('exception', 'Policy-supported Requirement Alternative'),
    ('supplement', 'Record Manual Supplemental Document Submission'),
    ('link_evidence', 'Link Authorized Source Attachment as Pending Evidence'),
    ('evidence_reject', 'Reject Evidence')]


class ClaimWizard(models.TransientModel):
    _name = 'gt.fba.claim.wizard'
    _inherit = 'gt.fba.company.mixin'
    _description = 'Documented claim workflow action'

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True)
    operation = fields.Selection(OPERATIONS, required=True)
    reason = fields.Text(required=True, string='Reason / provenance / response summary')
    date = fields.Date(default=fields.Date.today, required=True)
    case_id = fields.Char()
    case_url = fields.Char()
    external_reference = fields.Char()
    external_status = fields.Selection(EXTERNAL)
    next_followup = fields.Date()
    owner_id = fields.Many2one('res.users', default=lambda s: s.env.user)
    evidence_id = fields.Many2one('gt.fba.evidence', check_company=True)
    export_id = fields.Many2one('gt.fba.claim.export', check_company=True)
    requirement_id = fields.Many2one('gt.fba.evidence.checklist', check_company=True)
    category = fields.Selection(related='evidence_id.category')
    requested_category = fields.Selection(selection=lambda s: s.env['gt.fba.evidence']._fields['category'].selection)
    historical = fields.Boolean(string='Explicit historical outside-window recording')
    source_attachment_id = fields.Many2one('ir.attachment')
    document_title = fields.Char()
    response_deadline = fields.Date()
    response_deadline_reference = fields.Text()

    @api.constrains('claim_id', 'company_id', 'evidence_id', 'export_id', 'requirement_id')
    def _scope(self):
        for w in self:
            if w.company_id != w.claim_id.company_id or any(r.claim_id != w.claim_id for r in (w.evidence_id, w.export_id, w.requirement_id) if r):
                raise ValidationError(_('All action references must belong to this same claim.'))

    def action_execute(self):
        self.ensure_one()
        self._allowed_company()
        self._scope()
        c = self.claim_id
        c._lock()
        if not self.reason or not self.reason.strip():
            raise UserError(_('Document the reason and provenance.'))
        operation = self.operation
        if operation not in ('response', 'followup', 'link_evidence'):
            manager(self.env)
        else:
            operator(self.env)
        if operation == 'link_evidence':
            if not self.source_attachment_id or not self.requested_category or not self.document_title:
                raise UserError(_('Choose an authorized source attachment, document title and evidence category.'))
            self.env['gt.fba.evidence']._link_authorized_attachment(c, self.source_attachment_id, self.requested_category, self.document_title, self.reason)
        elif operation == 'deadline':
            c._set_deadline(self.date, self.reason)
        elif operation in ('return', 'reject', 'cancel'):
            c._decision(operation, self.reason)
        elif operation == 'submit':
            c._record_submission(self.case_id, self.date, self.reason, self.case_url, self.export_id, self.historical, self.evidence_id)
        elif operation in ('response', 'additional'):
            if not c.submitted_revision_id or c.state in ('cancelled', 'resolved'):
                raise UserError(_('Record responses against an existing open submitted case.'))
            if self.date > fields.Date.today() or not self.external_reference:
                raise UserError(_('Use a non-future response date and genuine external reference.'))
            status = 'additional' if operation == 'additional' else self.external_status
            if status not in dict(EXTERNAL) or status == 'none':
                raise UserError(_('Choose the manually observed external status.'))
            if c.external_status in ('rejected', 'closed') and status in ('open', 'review', 'additional'):
                manager(self.env)
                if c.policy_id.verification != 'verified' or not self.evidence_id or self.evidence_id.status != 'verified':
                    raise UserError(_('Reopening an existing external case requires documented manager policy review and verified supporting correspondence.'))
            if status in ('approved', 'partial', 'rejected', 'closed'):
                manager(self.env)
                if not self.evidence_id or self.evidence_id.category != 'correspondence' or self.evidence_id.status != 'verified':
                    raise UserError(_('An external decision requires verified genuine case correspondence.'))
            previous = c.external_status
            c._put({'external_status': status, 'state': 'additional' if status == 'additional' else 'awaiting',
                'last_response_date': self.date, 'response_summary': self.reason})
            kind = {'approved': 'amazon_approved', 'partial': 'amazon_partial', 'rejected': 'amazon_rejected', 'additional': 'additional'}.get(status, 'response')
            c._event(kind, 'Manually recorded observation dated %s: %s' % (self.date, self.reason),
                previous_status=previous, new_status=status, external_reference=self.external_reference,
                evidence_ids=[Command.set(self.evidence_id.ids)])
            if status == 'additional':
                if not self.next_followup or not self.owner_id or not self.requested_category:
                    raise UserError(_('Assign an owner, follow-up date and requested document category.'))
                self.env['gt.fba.evidence.checklist']._insert({'claim_id': c.id, 'company_id': c.company_id.id,
                    'name': self.reason, 'scope': 'claim', 'mandatory': True, 'category': self.requested_category})
            if self.response_deadline:
                manager(self.env)
                if not self.response_deadline_reference:
                    raise UserError(_('Document the verified source of the actual external response deadline.'))
                c._put({'response_deadline': self.response_deadline, 'response_deadline_reference': self.response_deadline_reference})
                c._activity('response-deadline-%s' % self.response_deadline, 'Manager-verified external response deadline: '+self.response_deadline_reference, self.response_deadline, self.owner_id)
        elif operation == 'correct_case':
            if not c.case_id or not self.case_id or self.case_id != self.case_id.strip():
                raise UserError(_('Provide the exact corrected case identifier.'))
            old = c.case_id
            c._put({'case_id': self.case_id})
            c._event('correction', 'Case ID correction from %s to %s: %s' % (old, self.case_id, self.reason))
        elif operation == 'material':
            if not c.submitted_revision_id or not c.material_changes:
                raise UserError(_('There is no submitted case source change to review.'))
            current = c.shipment_id.current_reconciliation_id
            c.shipment_id._validate_frozen_basis()
            if current.coverage_status != 'complete' or not current.status_verified or current.amazon_status != 'closed':
                raise UserError(_('Review the exact current complete receipt and verified receiving status first.'))
            c._event('source', 'Manager reviewed material change against preserved submitted revision: %s' % self.reason)
            c._put({'material_changes': False})
        elif operation == 'supplement':
            rev = c.revision_id
            if not c.submitted_revision_id or rev.snapshot.get('package_kind') != 'supplement' or rev.status != 'approved':
                raise UserError(_('Approve a supplemental evidence revision for this existing case first.'))
            if not self.external_reference or self.date > fields.Date.today():
                raise UserError(_('Document the actual non-future supplemental submission and external reference.'))
            rev.evidence_ids._verify_integrity()
            rev._update({'status': 'submitted'})
            c._put({'state': 'awaiting'})
            c._event('provided', 'Supplemental revision %s manually provided on %s: %s' % (rev.number, self.date, self.reason), external_reference=self.external_reference)
        elif operation == 'exception':
            c._editable()
            r = self.requirement_id
            if not r or not r.requirement_id.alternative_allowed or c.policy_id.verification != 'verified':
                raise UserError(_('Only an expressly documented verified policy alternative is permitted.'))
            r._update({'status': 'exception', 'waiver_reason': self.reason + '\nPolicy source: ' + r.requirement_id.alternative_reference,
                'waived_by': self.env.uid, 'waived_at': fields.Datetime.now()})
            c._event('investigation', 'Policy-supported evidence alternative: %s' % r.waiver_reason)
        elif operation == 'evidence_reject':
            self.evidence_id._reject(self.reason)
        elif operation != 'followup':
            raise UserError(_('Unsupported claim action.'))
        if self.next_followup:
            if c.company_id not in self.owner_id.company_ids:
                raise UserError(_('Follow-up owner must belong to the case company.'))
            c._put({'next_followup': self.next_followup})
            c._activity('followup-%s' % self.next_followup, self.reason, self.next_followup, self.owner_id)
            c._event('followup', self.reason, next_followup=self.next_followup)
        elif operation == 'followup':
            raise UserError(_('Set an explicit follow-up date.'))
        return {'type': 'ir.actions.act_window_close'}
