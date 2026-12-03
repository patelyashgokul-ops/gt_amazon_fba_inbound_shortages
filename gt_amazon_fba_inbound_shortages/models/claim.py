"""Consolidated internal claim services; no external submission or recovery posting."""
from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import manager, whole
from .receipt import operator, clean_defaults
from .claim_tools import canonical, digest, window, local_date

STATES = [('draft', 'Draft'), ('investigating', 'Investigating'), ('evidence_pending', 'Evidence Pending'),
    ('review', 'Ready for Review'), ('approved', 'Approved for Submission'), ('submitted', 'Submitted'),
    ('awaiting', 'Awaiting Amazon Response'), ('additional', 'Additional Evidence Requested'),
    ('resolved', 'Resolved'), ('rejected', 'Rejected'), ('cancelled', 'Cancelled')]
EXTERNAL = [('none', 'Not Submitted'), ('open', 'Open'), ('review', 'Under Review'),
    ('additional', 'Additional Information Requested'), ('approved', 'Amazon Reported Approved'),
    ('partial', 'Amazon Reported Partially Approved'), ('rejected', 'Amazon Reported Rejected'), ('closed', 'Closed')]
DEADLINES = [('policy', 'Policy Verification Required'), ('anchor', 'Anchor Date Missing'),
    ('early', 'Not Yet Eligible for Submission'), ('open', 'Submission Window Open'),
    ('approaching', 'Deadline Approaching'), ('today', 'Deadline Today'), ('passed', 'Deadline Passed'),
    ('submitted', 'Already Submitted'), ('na', 'Not Applicable')]


class Claim(models.Model):
    _name = 'gt.fba.claim'
    _rec_names_search = ['name', 'amazon_shipment_id']

    @api.depends('name', 'amazon_shipment_id')
    def _compute_display_name(self):
        for claim in self:
            claim.display_name = ' — '.join(filter(None, (claim.name, claim.amazon_shipment_id)))
    _inherit = ['gt.fba.company.mixin', 'mail.thread', 'mail.activity.mixin']
    _description = 'Consolidated shipment shortage investigation claim'
    _order = 'id desc'

    name = fields.Char(required=True, readonly=True, copy=False)
    shipment_id = fields.Many2one('gt.fba.shipment', required=True, check_company=True, ondelete='restrict')
    account_id = fields.Many2one('gt.fba.account', required=True, check_company=True, ondelete='restrict')
    currency_id = fields.Many2one('res.currency', required=True, ondelete='restrict')
    marketplace_identifier = fields.Char(required=True, index=True)
    amazon_shipment_id = fields.Char(required=True, index=True)
    user_id = fields.Many2one('res.users', required=True, default=lambda s: s.env.user)
    manager_id = fields.Many2one('res.users', string='Investigation manager')
    creation_date = fields.Date(required=True, default=fields.Date.today)
    reconciliation_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True, ondelete='restrict')
    reconciliation_version = fields.Integer(related='reconciliation_id.version', store=True)
    receipt_id = fields.Many2one('gt.fba.import.batch', required=True, check_company=True, ondelete='restrict')
    review_id = fields.Many2one('gt.fba.investigation.review', required=True, check_company=True, ondelete='restrict')
    dispatch_fingerprint = fields.Char(required=True)
    dispatch_snapshot = fields.Json(required=True)
    revision_id = fields.Many2one('gt.fba.claim.revision', check_company=True, ondelete='restrict')
    submitted_revision_id = fields.Many2one('gt.fba.claim.revision', check_company=True, ondelete='restrict')
    line_ids = fields.One2many('gt.fba.claim.line', 'claim_id')
    evidence_ids = fields.One2many('gt.fba.evidence', 'claim_id')
    checklist_ids = fields.One2many('gt.fba.evidence.checklist', 'claim_id')
    revision_ids = fields.One2many('gt.fba.claim.revision', 'claim_id')
    event_ids = fields.One2many('gt.fba.claim.event', 'claim_id')
    export_ids = fields.One2many('gt.fba.claim.export', 'claim_id')
    original_shortage = fields.Float(compute='_totals', store=True, digits=(20, 0))
    proposed_qty = fields.Float(compute='_totals', store=True, digits=(20, 0))
    approved_qty = fields.Float(compute='_totals', store=True, digits=(20, 0))
    excluded_qty = fields.Float(compute='_totals', store=True, digits=(20, 0))
    exposure = fields.Monetary(compute='_totals', store=True, string='Estimated shortage exposure')
    cost_basis = fields.Monetary(compute='_totals', store=True, string='Estimated claim cost basis')
    affected_count = fields.Integer(compute='_totals', store=True)
    policy_id = fields.Many2one('gt.fba.policy', check_company=True, ondelete='restrict')
    policy_revision = fields.Char(readonly=True)
    policy_snapshot = fields.Json(readonly=True)
    anchor_date = fields.Date(readonly=True)
    anchor_verified = fields.Boolean(readonly=True)
    anchor_reference = fields.Text(readonly=True)
    earliest_date = fields.Date(readonly=True)
    deadline = fields.Date(readonly=True, index=True)
    deadline_snapshot = fields.Json(readonly=True)
    deadline_verified = fields.Boolean(readonly=True)
    deadline_status = fields.Selection(DEADLINES, compute='_deadline_status', search='_search_deadline_status')
    deadline_unknown = fields.Boolean(compute='_deadline_status')
    days_remaining = fields.Integer(compute='_deadline_status')
    eligibility_status = fields.Selection([('pending', 'Pending Review'), ('policy', 'Policy Verification Required'),
        ('prepared', 'Eligible for Internal Preparation')], default='pending', readonly=True)
    next_followup = fields.Date(readonly=True)
    required_count = fields.Integer(compute='_evidence_summary', store=True)
    verified_count = fields.Integer(compute='_evidence_summary', store=True)
    missing_count = fields.Integer(compute='_evidence_summary', store=True)
    rejected_count = fields.Integer(compute='_evidence_summary', store=True)
    evidence_pct = fields.Float(compute='_evidence_summary', store=True, aggregator=False)
    evidence_status = fields.Selection([('policy', 'Policy Verification Required'), ('missing', 'Missing Mandatory Evidence'),
        ('pending', 'Evidence Awaiting Verification'), ('complete', 'Mandatory Evidence Verified')], compute='_evidence_summary', store=True)
    case_id = fields.Char(readonly=True, index=True)
    case_url = fields.Char(readonly=True)
    submission_date = fields.Date(readonly=True)
    submitted_by = fields.Many2one('res.users', readonly=True)
    submitted_export_id = fields.Many2one('gt.fba.claim.export', check_company=True, readonly=True, ondelete='restrict')
    last_response_date = fields.Date(readonly=True)
    external_status = fields.Selection(EXTERNAL, default='none', readonly=True, tracking=True)
    response_summary = fields.Text(readonly=True)
    response_deadline = fields.Date(readonly=True)
    response_deadline_reference = fields.Text(readonly=True)
    state = fields.Selection(STATES, default='draft', readonly=True, required=True, tracking=True, index=True)
    approved_at = fields.Datetime(readonly=True)
    approved_by = fields.Many2one('res.users', readonly=True)
    approval_notes = fields.Text()
    rejection_reason = fields.Text(readonly=True)
    cancellation_reason = fields.Text(readonly=True)
    stale = fields.Boolean(readonly=True, tracking=True)
    material_changes = fields.Boolean(readonly=True, tracking=True)
    source_change_summary = fields.Text(readonly=True)
    investigation_notes = fields.Text()
    notes = fields.Text()

    _shipment_unique = models.Constraint('UNIQUE(company_id, account_id, amazon_shipment_id)', 'One consolidated claim per seller shipment.')
    _name_unique = models.Constraint('UNIQUE(company_id, name)', 'Claim reference already exists.')
    _case_unique = models.UniqueIndex("(company_id, account_id, marketplace_identifier, case_id) WHERE case_id IS NOT NULL AND case_id != ''", 'External case already belongs to another claim.')

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Prepare claims from the current reviewed reconciliation.'))

    def _put(self, vals):
        return super().write(vals)

    def write(self, vals):
        operator(self.env)
        self._lock()
        if set(vals) - {'user_id', 'manager_id', 'investigation_notes', 'notes', 'approval_notes', 'line_ids', 'checklist_ids'}:
            raise AccessError(_('Use the controlled claim workflow for protected facts.'))
        supplemental_checklist = set(vals) <= {'notes', 'checklist_ids'} and all(c.state == 'additional' for c in self)
        if not supplemental_checklist and any(c.state not in ('draft', 'investigating', 'evidence_pending', 'rejected') for c in self) and set(vals) - {'notes'}:
            raise UserError(_('Return the unsubmitted claim for correction before editing its preparation.'))
        for field in ('line_ids', 'checklist_ids'):
            commands=vals.get(field, [])
            if not isinstance(commands, (list, tuple)):
                raise AccessError(_('Provide explicit updates to existing claim rows.'))
            for command in commands:
                if (not isinstance(command, (list, tuple)) or len(command) != 3
                        or command[0] != Command.UPDATE or not isinstance(command[2], dict)
                        or any(command[1] not in claim[field].ids for claim in self)):
                    raise AccessError(_('Only existing rows belonging to this claim may be edited. Use the controlled workflow to create or replace claim history.'))
        # Native inline edits still pass through each child's field, role,
        # evidence-scope and immutable-history guards. No linking/reparenting.
        with self.env.cr.savepoint():
            return super().write(vals)

    def unlink(self):
        raise AccessError(_('Claim investigations and their history must be retained.'))

    def _lock(self):
        operator(self.env)
        self._allowed_company()
        self.shipment_id._lock()
        self.invalidate_recordset()

    @api.constrains('company_id', 'shipment_id', 'account_id', 'currency_id', 'user_id', 'manager_id')
    def _relations(self):
        for c in self:
            if c.company_id != c.shipment_id.company_id or c.account_id != c.shipment_id.account_id or c.currency_id != c.company_id.currency_id:
                raise ValidationError(_('Claim company, seller, shipment and currency must agree.'))
            if any(c.company_id not in u.company_ids for u in c.user_id | c.manager_id):
                raise ValidationError(_('Responsible users must belong to the claim company.'))

    @api.depends('line_ids.original_shortage', 'line_ids.applicable_shortage', 'line_ids.proposed_qty', 'line_ids.approved_qty', 'line_ids.excluded_qty', 'line_ids.exposure', 'line_ids.cost_basis')
    def _totals(self):
        for c in self:
            for dest, source in [('original_shortage', 'original_shortage'), ('proposed_qty', 'proposed_qty'),
                ('approved_qty', 'approved_qty'), ('excluded_qty', 'excluded_qty'), ('exposure', 'exposure'), ('cost_basis', 'cost_basis')]:
                c[dest] = sum(c.line_ids.mapped(source))
            c.affected_count = len(c.line_ids.filtered(lambda l: l.original_shortage > 0 or l.applicable_shortage > 0))

    @api.depends('checklist_ids.status', 'checklist_ids.mandatory', 'checklist_ids.active', 'checklist_ids.evidence_ids.status', 'policy_id.verification')
    def _evidence_summary(self):
        for c in self:
            req = c.checklist_ids.filtered(lambda r: r.active and r.mandatory and r.status != 'na')
            c.required_count = len(req)
            c.verified_count = len(req.filtered(lambda r: r.status == 'exception' or
                r.status == 'verified' and r.evidence_ids and all(e.status == 'verified' for e in r.evidence_ids)))
            c.rejected_count = len(req.filtered(lambda r: r.status == 'rejected'))
            c.missing_count = c.required_count - c.verified_count
            verified_policy = c.policy_id.verification == 'verified'
            c.evidence_pct = 100 * c.verified_count / len(req) if req else 100 if verified_policy else 0
            c.evidence_status = 'policy' if not verified_policy else 'complete' if not c.missing_count else 'pending' if any(r.status == 'pending' for r in req) else 'missing'

    @api.depends('deadline', 'earliest_date', 'deadline_verified', 'submission_date', 'policy_id.verification', 'anchor_verified', 'state')
    def _deadline_status(self):
        for c in self:
            today = local_date(c.policy_id.timezone or 'UTC')
            c.days_remaining = (c.deadline - today).days if c.deadline else 0
            c.deadline_unknown = not c.deadline_verified
            c.deadline_status = ('submitted' if c.submission_date else 'na' if c.state == 'cancelled' else
                'policy' if c.policy_id.verification != 'verified' else 'anchor' if not c.anchor_verified or not c.deadline else
                'early' if today < c.earliest_date else 'passed' if today > c.deadline else 'today' if today == c.deadline else
                'approaching' if c.days_remaining <= 15 else 'open')

    @api.model
    def _search_deadline_status(self, op, value):
        if op not in ('=', 'in'):
            raise UserError(_('Use equality or membership for deadline status filters.'))
        values = value if op == 'in' else [value]
        # Bounded UI search is intentionally replaced by ordinary deadline date filters at scale.
        return [('id', 'in', self.search([]).filtered(lambda c: c.deadline_status in values).ids)]

    def _event(self, kind, summary, **extra):
        self.ensure_one()
        return self.env['gt.fba.claim.event']._insert(dict(company_id=self.company_id.id, claim_id=self.id,
            event_type=kind, event_date=fields.Datetime.now(), recorded_by=self.env.uid,
            case_reference=self.case_id, summary=summary, **extra))

    def _activity(self, key, summary, date=None, user=None):
        self.ensure_one()
        marker = 'FBA:%s:%s' % (self.id, key)
        existing = self.env['mail.activity'].search([('res_model', '=', self._name), ('res_id', '=', self.id), ('summary', '=', marker)])
        if not existing:
            self.activity_schedule('mail.mail_activity_data_todo', date_deadline=date or fields.Date.today(),
                summary=marker, note=summary, user_id=(user or self.manager_id or self.user_id).id)

    def _close_activities(self, prefix=None):
        for a in self.activity_ids.filtered(lambda a: a.summary and a.summary.startswith('FBA:%s:%s' % (self.id, prefix or ''))):
            a.action_feedback(feedback='Superseded or completed by the controlled claim workflow.')

    def _source_ready(self):
        self.ensure_one()
        if self.stale or self.material_changes:
            raise UserError(_('Source data changed. Refresh and obtain a new review before proceeding.'))
        self.reconciliation_id._validate_ready(check_review=True)
        if self.review_id != self.reconciliation_id.review_id or self.receipt_id != self.reconciliation_id.receipt_id:
            raise UserError(_('Claim references a different investigation review or receipt snapshot.'))

    def _editable(self):
        self._lock()
        if any(c.state not in ('draft', 'investigating', 'evidence_pending', 'rejected') or c.submitted_revision_id for c in self):
            raise UserError(_('Only unsubmitted preparation records can be edited. Return the claim for correction first.'))

    def action_start_investigation(self):
        self._editable()
        self._put({'state': 'investigating'})

    def action_configure_deadline(self):
        return self._wizard('deadline')

    def _set_deadline(self, anchor, reference):
        manager(self.env)
        self._editable()
        self.ensure_one()
        p = self.env['gt.fba.policy']._select(self)
        if not p:
            self._put({'eligibility_status': 'policy'})
            raise UserError(_('Configure an applicable marketplace policy first.'))
        if not anchor or not reference or anchor > local_date(p.timezone):
            raise UserError(_('Provide a non-future verified policy anchor date and source provenance.'))
        if p.anchor_type == 'dispatch' and anchor != self.shipment_id.dispatch_date:
            raise UserError(_('The dispatch anchor must equal the frozen shipment dispatch date.'))
        start, end = window(anchor, p.earliest_offset, p.latest_offset, p.calendar_unit, p.inclusive_start, p.inclusive_end)
        if start > end:
            raise UserError(_('Policy boundaries leave an empty submission window.'))
        self.checklist_ids._retire()
        self._put({'policy_id': p.id, 'policy_revision': p.revision, 'policy_snapshot': p._snapshot(),
            'anchor_date': anchor, 'anchor_verified': True, 'anchor_reference': reference,
            'earliest_date': start, 'deadline': end, 'deadline_verified': p.verification == 'verified',
            'deadline_snapshot': {'anchor': str(anchor), 'anchor_type': p.anchor_type, 'provenance': reference,
                'earliest': str(start), 'deadline': str(end), 'timezone': p.timezone,
                'verified_by': self.env.uid, 'verified_at': str(fields.Datetime.now()), 'policy': p._snapshot()},
            'eligibility_status': 'prepared' if p.verification == 'verified' else 'policy'})
        for req in p.requirement_ids:
            targets = self.line_ids if req.scope == 'sku' else self.shipment_id.carton_ids if req.scope == 'carton' else [False]
            for target in targets:
                self.env['gt.fba.evidence.checklist']._insert({'company_id': self.company_id.id, 'claim_id': self.id,
                    'requirement_id': req.id, 'name': req.name, 'category': req.category, 'mandatory': req.mandatory,
                    'scope': req.scope, 'line_id': target.id if req.scope == 'sku' else False,
                    'carton_id': target.id if req.scope == 'carton' else False})
        self._event('investigation', 'Deadline evaluated against documented policy anchor: %s' % reference)

    def _evidence_ready(self):
        for req in self.checklist_ids.filtered(lambda r: r.mandatory and r.active):
            req._validate_satisfaction()
        if self.policy_id.verification != 'verified' or not self.checklist_ids:
            raise UserError(_('A verified policy checklist is required.'))
        self.evidence_ids.filtered(lambda e: e.status == 'verified')._verify_integrity()

    def _review_ready(self):
        self._source_ready()
        if not self.investigation_notes or self.proposed_qty <= 0:
            raise UserError(_('Document the investigation and positive proposed quantities.'))
        self.line_ids._quantities()
        if not self.deadline_verified or self.deadline_status not in ('open', 'approaching', 'today'):
            raise UserError(_('Ordinary review requires a verified, currently open submission window. Deadline Unknown is not eligibility.'))
        self._evidence_ready()

    def action_submit_for_review(self):
        self.ensure_one()
        self._lock()
        if self.state == 'review':
            self._review_ready()
            return True
        self._editable()
        self._review_ready()
        if not self.manager_id or not self.manager_id.has_group('gt_amazon_fba_inbound_shortages.group_manager'):
            raise UserError(_('Assign an authorized FBA manager.'))
        self._put({'state': 'review'})
        self._activity('manager-review', 'Review the exact source, policy and evidence before internal approval.')
        self._event('investigation', 'Claim submitted for internal manager review.')

    def action_approve_claim(self):
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.state == 'approved':
            self._review_ready()
            return True
        if self.state != 'review':
            raise UserError(_('Only a claim ready for review can be approved.'))
        self._review_ready()
        if not self.approved_qty:
            raise UserError(_('Set positive internally approved quantities before review.'))
        for line in self.line_ids:
            if line.approved_qty + line.excluded_qty != line.applicable_shortage:
                raise UserError(_('Document the exclusion of every current shortage unit not included in the approval: %s.') % line.merchant_sku)
            line._update({'eligibility': 'eligible' if line.approved_qty == line.applicable_shortage and line.approved_qty
                else 'partial' if line.approved_qty else 'excluded'})
        snapshot = self._approval_snapshot()
        revisions = self.revision_ids
        rev = self.env['gt.fba.claim.revision']._insert({'claim_id': self.id, 'company_id': self.company_id.id,
            'number': max(revisions.mapped('number'), default=0) + 1, 'previous_id': revisions.sorted('number')[-1:].id,
            'reconciliation_id': self.reconciliation_id.id, 'receipt_id': self.receipt_id.id,
            'snapshot': snapshot, 'fingerprint': digest(canonical(snapshot).encode()),
            'approved_qty': self.approved_qty, 'cost_basis': self.cost_basis, 'currency_id': self.currency_id.id,
            'approved_by': self.env.uid, 'approved_at': fields.Datetime.now(), 'status': 'approved',
            'evidence_ids': [Command.set(self._submission_evidence().ids)]})
        self._put({'state': 'approved', 'revision_id': rev.id, 'approved_at': rev.approved_at, 'approved_by': self.env.uid})
        self._close_activities('manager-review')
        self._event('approved', 'Internal approval revision %s; no Amazon acceptance or financial recovery.' % rev.number)
        return True

    def _approval_snapshot(self):
        self.ensure_one()
        s = self.shipment_id
        return {'claim': self.name, 'company': self.company_id.name, 'company_id': self.company_id.id,
            'currency': self.currency_id.name, 'currency_id': self.currency_id.id,
            'seller': self.account_id.name, 'seller_id': self.account_id.id, 'marketplace': self.marketplace_identifier,
            'amazon_shipment_id': self.amazon_shipment_id, 'dispatch_fingerprint': self.dispatch_fingerprint,
            'dispatch': self.dispatch_snapshot, 'dispatch_date': str(s.dispatch_date),
            'delivery_date': str(self.anchor_date) if self.anchor_verified and self.policy_id.anchor_type == 'delivery' else '',
            'carrier': s.carrier_name or '', 'tracking': s.tracking_reference or '', 'fulfillment_center': s.fulfillment_center or '',
            'cartons': len(s.carton_ids), 'dispatched': self.reconciliation_id.dispatched_units,
            'received': self.reconciliation_id.received_units, 'receiving_status': self.reconciliation_id.amazon_status,
            'receipt_id': self.receipt_id.id, 'receipt_asof': str(self.reconciliation_id.report_asof),
            'reconciliation_id': self.reconciliation_id.id, 'reconciliation_version': self.reconciliation_version,
            'review_id': self.review_id.id, 'reviewed_by': self.review_id.reviewed_by.name,
            'policy': self.policy_snapshot, 'deadline': self.deadline_snapshot,
            'investigation': self.investigation_notes, 'approval_notes': self.approval_notes or '',
            'approved_by': self.env.user.name, 'approval_date': str(fields.Datetime.now()),
            'lines': [l._snapshot() for l in self.line_ids.sorted('identity')],
            'checklist': [r._snapshot() for r in self.checklist_ids],
            'evidence': [e._snapshot() for e in self._submission_evidence()]}

    def _submission_evidence(self):
        self.ensure_one()
        # Keep approved original bytes immutable while excluding replaced versions
        # from newly approved packages. Historical revision references stay intact.
        replaced = self.evidence_ids.filtered(lambda e: e.status != 'rejected').supersedes_id
        return self.evidence_ids.filtered(lambda e: e.status == 'verified' and e.external_share and not e.confidential and e not in replaced)

    def _withdraw(self):
        if self.revision_id and self.revision_id.status == 'approved':
            self.revision_id._update({'status': 'withdrawn'})
        self._put({'revision_id': False, 'approved_at': False, 'approved_by': False})

    def action_approve_supplement(self):
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.state != 'additional' or not self.submitted_revision_id:
            raise UserError(_('Supplemental evidence approval requires an existing submitted case with additional documents requested.'))
        if self.material_changes or self.policy_id.verification != 'verified':
            raise UserError(_('Review material source changes and verify the applicable response policy before supplemental approval.'))
        original = self.submitted_revision_id
        frozen_evidence = self.revision_ids.evidence_ids
        new_evidence = self.evidence_ids.filtered(lambda e: e not in frozen_evidence and e.external_share and not e.confidential and e.status == 'verified')
        if not new_evidence:
            raise UserError(_('Verify new submission-authorized supplemental evidence first.'))
        new_evidence._verify_integrity()
        frozen_req = {item['id'] for rev in self.revision_ids for item in rev.snapshot.get('checklist', [])}
        requirements = self.checklist_ids.filtered(lambda r: r.id not in frozen_req)
        if not requirements:
            raise UserError(_('Record the actual additional document request before preparing its supplement.'))
        requirements._validate_satisfaction()
        snapshot = dict(original.snapshot)
        snapshot.update(package_kind='supplement', baseline_revision=original.number,
            baseline_fingerprint=original.fingerprint, case_id=self.case_id,
            evidence=[e._snapshot() for e in new_evidence], checklist=[r._snapshot() for r in requirements],
            approval_date=str(fields.Datetime.now()), approved_by=self.env.user.name,
            approval_notes=self.approval_notes or '',
            investigation='Supplemental evidence only for existing case %s. %s' % (self.case_id, self.investigation_notes or ''))
        rev = self.env['gt.fba.claim.revision']._insert({'claim_id': self.id, 'company_id': self.company_id.id,
            'number': max(self.revision_ids.mapped('number')) + 1, 'previous_id': self.revision_ids.sorted('number')[-1:].id,
            'reconciliation_id': original.reconciliation_id.id, 'receipt_id': original.receipt_id.id,
            'snapshot': snapshot, 'fingerprint': digest(canonical(snapshot).encode()),
            'approved_qty': original.approved_qty, 'cost_basis': original.cost_basis,
            'currency_id': self.currency_id.id, 'approved_by': self.env.uid, 'approved_at': fields.Datetime.now(),
            'status': 'approved', 'evidence_ids': [Command.set(new_evidence.ids)]})
        self._put({'revision_id': rev.id})
        self._event('approved', 'Supplemental evidence revision %s approved for the existing case; submitted shortage baseline unchanged.' % rev.number)
        return True

    def action_record_supplement(self):
        return self._wizard('supplement')

    def action_review_material_change(self):
        return self._wizard('material')

    def action_correct_case_id(self):
        return self._wizard('correct_case')

    def action_review_policy_alternative(self):
        return self._wizard('exception')

    def action_link_source_attachment(self):
        return self._wizard('link_evidence')

    def _related_action(self, model, ids):
        self.ensure_one()
        self._allowed_company()
        records = self.env[model].browse(ids)
        records.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': model, 'view_mode': 'list,form', 'domain': [('id', 'in', ids)]}

    def action_open_shipment(self):
        return self._related_action('gt.fba.shipment', self.shipment_id.ids)

    def action_open_reconciliation(self):
        return self._related_action('gt.fba.reconciliation', self.reconciliation_id.ids)

    def action_open_cartons(self):
        return self._related_action('gt.fba.carton', self.shipment_id.carton_ids.ids)

    def action_open_evidence(self):
        return self._related_action('gt.fba.evidence', self.evidence_ids.ids)

    def action_open_revisions(self):
        return self._related_action('gt.fba.claim.revision', self.revision_ids.ids)

    def action_open_exports(self):
        return self._related_action('gt.fba.claim.export', self.export_ids.ids)

    def action_open_events(self):
        return self._related_action('gt.fba.claim.event', self.event_ids.ids)

    def _source_changed(self):
        self.ensure_one()
        if self.reconciliation_id == self.shipment_id.current_reconciliation_id:
            return
        comparison = self.shipment_id.current_reconciliation_id.comparison(self.reconciliation_id.id)
        changed = [r for r in comparison['rows'] if r['previous_shortage'] != r['current_shortage'] or r['previous_received'] != r['current_received']]
        summary = '\n'.join('%s / %s: known shortage %s → %s; received %s → %s.' %
            (r['merchant_sku'], r['fnsku'] or '', r['previous_shortage'] if r['previous_shortage'] is not None else 'Unknown',
             r['current_shortage'] if r['current_shortage'] is not None else 'Unknown',
             r['previous_received'] if r['previous_received'] is not None else 'Unknown',
             r['current_received'] if r['current_received'] is not None else 'Unknown') for r in changed)
        summary = summary or 'Source version, receiving status or coverage changed. Review the exact new reconciliation.'
        self._put({'stale': True, 'material_changes': bool(self.submitted_revision_id), 'source_change_summary': summary})
        if self.state not in ('cancelled', 'resolved'):
            if self.submitted_revision_id:
                self._activity('material-source', 'A new receipt observation requires manager review against the unchanged submitted revision.')
            else:
                self._withdraw()
                self._put({'state': 'investigating'})
                self._close_activities('manager-review')
        self._event('source', 'Current source changed; submitted facts remain unchanged.\n' + summary, notes=canonical(comparison))

    def action_refresh_claim_from_reconciliation(self):
        self.ensure_one()
        self._lock()
        if self.submitted_revision_id or self.state in ('cancelled', 'resolved'):
            raise UserError(_('Submitted or closed cases require a documented material-change review; ordinary refresh is prohibited.'))
        r = self.shipment_id.current_reconciliation_id
        if r.shortage_units:
            r._validate_ready(check_review=True)
        elif (r.state != 'current' or r.coverage_status != 'complete' or not r.status_verified or
              r.amazon_status != 'closed' or r.readiness != 'reviewed' or not r.review_id):
            raise UserError(_('A complete, current manager-reviewed reconciliation is required even when the shortage disappears.'))
        changes = r.comparison(self.reconciliation_id.id)
        self._withdraw()
        self._put({'state': 'investigating', 'reconciliation_id': r.id, 'receipt_id': r.receipt_id.id,
            'review_id': r.review_id.id, 'stale': False, 'material_changes': False})
        old = {l.identity: l for l in self.line_ids}
        for source in r.line_ids.filtered(lambda l: l.received_known and l.shortage_qty > 0 and not l.unexpected):
            if source.canonical_identity in old:
                line = old.pop(source.canonical_identity)
                excluded = min(line.excluded_qty, source.shortage_qty)
                line._update({'source_line_id': source.id, 'applicable_shortage': source.shortage_qty,
                    'received_qty': source.received_qty, 'proposed_qty': min(line.proposed_qty, source.shortage_qty - excluded),
                    'approved_qty': 0, 'excluded_qty': excluded})
            else:
                self.env['gt.fba.claim.line']._from_source(self, source, initial=False)
        for line in old.values():
            line._update({'applicable_shortage': 0, 'proposed_qty': 0, 'approved_qty': 0,
                'excluded_qty': 0, 'eligibility': 'excluded', 'exclusion_reason': 'No current known shortage; historical line retained.'})
        self.checklist_ids._retire()
        self._put({'deadline_verified': False, 'eligibility_status': 'pending'})
        self._event('source', 'Manager-reviewed current source loaded; previous approved and submitted revisions remain in history.\n' + (self.source_change_summary or ''), notes=canonical(changes))
        if not r.shortage_units:
            self._event('investigation', 'Current shortage disappeared. No ordinary shortage claim submission is permitted; manager cancellation or closure review is required.')
        return True

    def _wizard(self, operation):
        self.ensure_one()
        operator(self.env)
        self._allowed_company()
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.claim.wizard', 'view_mode': 'form', 'target': 'new',
            'context': {'default_claim_id': self.id, 'default_company_id': self.company_id.id, 'default_operation': operation}}

    def action_return_for_correction(self):
        return self._wizard('return')

    def action_reject_claim(self):
        return self._wizard('reject')

    def action_cancel_claim(self):
        return self._wizard('cancel')

    def action_record_external_submission(self):
        return self._wizard('submit')

    def action_record_response(self):
        return self._wizard('response')

    def action_request_additional_evidence(self):
        return self._wizard('additional')

    def action_schedule_followup(self):
        return self._wizard('followup')

    def _record_submission(self, case_id, date, notes, case_url=False, export=False, historical=False, evidence=False):
        manager(self.env)
        self.ensure_one()
        self._lock()
        if self.submitted_revision_id and case_id == self.case_id and fields.Date.to_date(date) == self.submission_date:
            return True
        if self.state != 'approved' or not self.revision_id or self.revision_id.status != 'approved' or self.submitted_revision_id:
            raise UserError(_('A current approved unsubmitted revision is required.'))
        self._source_ready()
        self._evidence_ready()
        if not isinstance(case_id, str) or not case_id or case_id != case_id.strip() or len(case_id) > 128:
            raise UserError(_('Provide an exact case identifier of up to 128 characters; surrounding whitespace is not permitted.'))
        date = fields.Date.to_date(date)
        if not date or date > local_date(self.policy_id.timezone) or not notes:
            raise UserError(_('Document the actual non-future submission date and provenance.'))
        if not self.deadline_verified or not self.revision_id.approved_qty:
            raise UserError(_('Verified policy and positive approved quantities are required.'))
        if not self.earliest_date <= date <= self.deadline:
            if not historical or not evidence or not notes:
                raise UserError(_('Outside-window historical recording requires explicit manager review and verified correspondence.'))
            evidence._verify_integrity()
            if evidence.claim_id != self or evidence.status != 'verified' or evidence.category != 'correspondence':
                raise UserError(_('Use verified correspondence from this claim for historical recording.'))
        if export and (export.claim_id != self or export.revision_id != self.revision_id or export.status != 'success'):
            raise UserError(_('Select the exact approved revision package.'))
        if case_url and not case_url.startswith('https://'):
            raise UserError(_('External case URLs must use HTTPS.'))
        self.revision_id._update({'status': 'submitted'})
        self._put({'case_id': case_id, 'case_url': case_url, 'submission_date': date,
            'submitted_by': self.env.uid, 'submitted_revision_id': self.revision_id.id,
            'submitted_export_id': export.id if export else False, 'external_status': 'open', 'state': 'submitted'})
        self._event('submission', ('Historical outside-window recording. ' if historical else '') + notes)
        self._close_activities('deadline-')
        self._close_activities('verify-deadline')
        self._activity('response', 'Manual submission recorded. Check the genuine Seller Central case for its response.')

    def _decision(self, operation, reason):
        manager(self.env)
        self._lock()
        self.ensure_one()
        if not reason or not reason.strip():
            raise UserError(_('A documented reason is required.'))
        if operation in ('return', 'reject') and (self.submitted_revision_id or self.state not in ('review', 'approved')):
            raise UserError(_('Only an unsubmitted claim under review or approval can be returned or internally rejected.'))
        if operation == 'cancel' and self.state in ('resolved', 'cancelled'):
            raise UserError(_('This case is already closed.'))
        self._withdraw()
        self._put({'state': {'return': 'investigating', 'reject': 'rejected', 'cancel': 'cancelled'}[operation],
            'cancellation_reason' if operation == 'cancel' else 'rejection_reason': reason})
        self._close_activities()
        self._event('cancelled' if operation == 'cancel' else 'withdrawn', reason)

    @api.model
    def _cron_claim_reminders(self, batch_size=100):
        if not 1 <= batch_size <= 500:
            raise ValidationError(_('Reminder batch must be between 1 and 500.'))
        # Earliest pending deadlines first; verification reminders remain explicit.
        claims = self.search([('company_id', 'in', self.env.companies.ids),
            ('state', 'not in', ['cancelled', 'resolved'])], order='write_date, id', limit=batch_size)
        for c in claims:
            c._lock()
            if c.deadline_unknown:
                c._close_activities('deadline-')
                c._activity('verify-deadline', 'Deadline Unknown: verify marketplace policy and its exact date anchor.')
            elif not c.submission_date:
                c._close_activities('verify-deadline')
                thresholds = [int(x) for x in c.policy_id.reminder_days.split(',')]
                desired = 'FBA:%s:deadline-%s-%s' % (c.id, c.deadline, c.days_remaining)
                for a in c.activity_ids.filtered(lambda a: a.summary and a.summary.startswith('FBA:%s:deadline-' % c.id) and a.summary != desired):
                    a.action_feedback(feedback='Obsolete deadline reminder; the current policy calculation or threshold supersedes it.')
                if c.days_remaining in thresholds:
                    c._activity('deadline-%s-%s' % (c.deadline, c.days_remaining), 'Verified deadline: %s (%s days remaining).' % (c.deadline, c.days_remaining), c.deadline)
            if c.next_followup and c.next_followup <= fields.Date.today():
                c._activity('followup-%s' % c.next_followup, 'Review the case and document the follow-up.', c.next_followup)
            # Rotate bounded batch without hiding failures.
            c._put({'notes': c.notes})

    def recovery_contract(self):
        self.ensure_one()
        self._allowed_company()
        r = self.submitted_revision_id
        return {'company_id': self.company_id.id, 'seller_account_id': self.account_id.id,
            'marketplace': self.marketplace_identifier, 'shipment_id': self.shipment_id.id,
            'amazon_shipment_id': self.amazon_shipment_id, 'claim': self.name, 'case_id': self.case_id,
            'submitted_revision_id': r.id, 'submitted_snapshot': r.snapshot if r else {},
            'current_reconciliation_id': self.shipment_id.current_reconciliation_id.id,
            'current_lines': [{'identity': l.canonical_identity, 'known': l.received_known, 'shortage': l.shortage_qty}
                for l in self.shipment_id.current_reconciliation_id.line_ids],
            'current_receipt_id': self.shipment_id.effective_receipt_id.id,
            'historical_receipt_ids': self.shipment_id.receipt_import_ids.ids,
            'external_status': self.external_status, 'event_ids': self.event_ids.ids,
            'material_changes': self.material_changes,
            'notice': 'Submitted revision is the historical baseline. No physical recovery, cash allocation or receivable is recorded in Phase 4.'}

    def _read_group(self, domain, groupby=(), aggregates=(), **kwargs):
        if any(a.split(':')[0] in ('cost_basis', 'exposure') for a in aggregates):
            if len(super()._read_group(domain, ['company_id'], ['__count'])) > 1:
                raise UserError(_('Restrict monetary analysis to one company currency.'))
        return super()._read_group(domain, groupby, aggregates, **kwargs)


class ClaimLine(models.Model):
    _name = 'gt.fba.claim.line'
    _rec_names_search = ['merchant_sku', 'fnsku']

    @api.depends('merchant_sku', 'fnsku')
    def _compute_display_name(self):
        for line in self:
            line.display_name = ' / '.join(filter(None, (line.merchant_sku, line.fnsku)))
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Claim SKU identity preparation snapshot'

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict')
    shipment_id = fields.Many2one(related='claim_id.shipment_id', store=True)
    currency_id = fields.Many2one(related='claim_id.currency_id')
    source_line_id = fields.Many2one('gt.fba.reconciliation.line', required=True, check_company=True, ondelete='restrict')
    shipment_line_id = fields.Many2one('gt.fba.shipment.line', required=True, check_company=True, ondelete='restrict')
    product_id = fields.Many2one('product.product', required=True, check_company=True, ondelete='restrict')
    identity = fields.Char(required=True)
    merchant_sku = fields.Char(required=True)
    fnsku = fields.Char()
    asin = fields.Char()
    product_description = fields.Char(required=True)
    dispatched_qty = fields.Float(digits=(20, 0), required=True)
    received_qty = fields.Float(digits=(20, 0), required=True)
    original_shortage = fields.Float(digits=(20, 0), required=True)
    applicable_shortage = fields.Float(digits=(20, 0), required=True)
    proposed_qty = fields.Float(digits=(20, 0), required=True)
    approved_qty = fields.Float(digits=(20, 0))
    excluded_qty = fields.Float(digits=(20, 0))
    unit_cost = fields.Monetary(required=True)
    exposure = fields.Monetary(required=True)
    cost_basis = fields.Monetary(compute='_cost', store=True)
    eligibility = fields.Selection([('pending', 'Pending Review'), ('eligible', 'Eligible for Internal Preparation'),
        ('partial', 'Partially Eligible'), ('excluded', 'Excluded'), ('policy', 'Policy Verification Required')], default='pending', required=True)
    exclusion_reason = fields.Text()
    investigation_reason = fields.Text()
    notes = fields.Text()
    carton_ids = fields.Many2many('gt.fba.carton')
    evidence_ids = fields.Many2many('gt.fba.evidence', 'gt_fba_line_evidence_rel', 'line_id', 'evidence_id')

    _identity_unique = models.Constraint('UNIQUE(claim_id, identity)', 'Keep one line per distinct SKU identity in the consolidated claim.')

    @api.depends('approved_qty', 'unit_cost')
    def _cost(self):
        for line in self:
            line.cost_basis = line.currency_id.round(line.approved_qty * line.unit_cost)

    @api.constrains('proposed_qty', 'approved_qty', 'excluded_qty', 'applicable_shortage', 'exclusion_reason', 'source_line_id')
    def _quantities(self):
        for l in self:
            for k in ('proposed_qty', 'approved_qty', 'excluded_qty', 'applicable_shortage'):
                whole(l[k], k, positive=False)
            if l.proposed_qty > l.applicable_shortage or l.approved_qty > l.proposed_qty or l.excluded_qty + l.approved_qty > l.applicable_shortage:
                raise ValidationError(_('Claim quantities exceed the applicable known shortage or proposed limit.'))
            if l.excluded_qty and not l.exclusion_reason:
                raise ValidationError(_('Document every excluded quantity.'))
            if l.source_line_id.shipment_id != l.shipment_id or (l.proposed_qty and (not l.source_line_id.received_known or l.source_line_id.unexpected or l.source_line_id.overage_qty)):
                raise ValidationError(_('Only the exact known shortage identity can become a positive claim line.'))

    def write(self, vals):
        self.claim_id._editable()
        for key in ('proposed_qty', 'approved_qty', 'excluded_qty'):
            if key in vals:
                whole(vals[key], key, positive=False)
        allowed = {'proposed_qty', 'approved_qty', 'excluded_qty', 'exclusion_reason', 'investigation_reason', 'notes', 'eligibility'}
        if set(vals) - allowed:
            raise AccessError(_('Claim source quantities, identity and frozen costs are immutable.'))
        if 'approved_qty' in vals:
            manager(self.env)
        return self._update(vals)

    @api.model
    def _from_source(self, claim, source, initial=True):
        return self._insert({'claim_id': claim.id, 'company_id': claim.company_id.id,
            'source_line_id': source.id, 'shipment_line_id': source.shipment_line_id.id,
            'product_id': source.product_id.id, 'product_description': source.product_id.display_name,
            'identity': source.canonical_identity, 'merchant_sku': source.merchant_sku,
            'fnsku': source.fnsku, 'asin': source.asin, 'dispatched_qty': source.dispatched_qty,
            'received_qty': source.received_qty, 'original_shortage': source.shortage_qty if initial else 0,
            'applicable_shortage': source.shortage_qty, 'proposed_qty': source.shortage_qty,
            'unit_cost': source.unit_cost, 'exposure': source.exposure if initial else 0,
            'carton_ids': [Command.set(source.carton_ids.ids)]})

    def _snapshot(self):
        return {k: self[k] for k in ('identity', 'merchant_sku', 'fnsku', 'asin', 'product_description',
            'dispatched_qty', 'received_qty', 'original_shortage', 'applicable_shortage', 'proposed_qty',
            'approved_qty', 'excluded_qty', 'unit_cost', 'exposure', 'cost_basis', 'eligibility', 'exclusion_reason')}


class ClaimRevision(models.Model):
    _name = 'gt.fba.claim.revision'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Immutable internally approved claim revision'
    _rec_name = 'fingerprint'
    _order = 'number desc'

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict')
    number = fields.Integer(required=True)
    previous_id = fields.Many2one('gt.fba.claim.revision', check_company=True, ondelete='restrict')
    reconciliation_id = fields.Many2one('gt.fba.reconciliation', required=True, check_company=True, ondelete='restrict')
    receipt_id = fields.Many2one('gt.fba.import.batch', required=True, check_company=True, ondelete='restrict')
    snapshot = fields.Json(required=True)
    fingerprint = fields.Char(required=True)
    evidence_ids = fields.Many2many('gt.fba.evidence')
    currency_id = fields.Many2one('res.currency', required=True)
    approved_qty = fields.Float(digits=(20, 0), required=True)
    cost_basis = fields.Monetary(required=True)
    approved_by = fields.Many2one('res.users', required=True)
    approved_at = fields.Datetime(required=True)
    status = fields.Selection([('approved', 'Approved'), ('superseded', 'Superseded'), ('submitted', 'Submitted'), ('withdrawn', 'Withdrawn')], required=True)

    _number_unique = models.Constraint('UNIQUE(claim_id, number)', 'Revision number already allocated.')


class ClaimEvent(models.Model):
    _name = 'gt.fba.claim.event'
    _inherit = 'gt.fba.calculated.mixin'
    _description = 'Immutable claim audit and external provenance event'
    _order = 'event_date desc, id desc'
    _rec_name = 'summary'

    claim_id = fields.Many2one('gt.fba.claim', required=True, check_company=True, ondelete='restrict')
    event_type = fields.Selection([(k, v) for k, v in (
        ('created', 'Claim Created'), ('investigation', 'Investigation Updated'), ('requested', 'Evidence Requested'),
        ('verified', 'Evidence Verified'), ('approved', 'Manager Approved'), ('export', 'Claim Package Exported'),
        ('submission', 'External Submission Recorded'), ('response', 'Amazon Response Received'),
        ('additional', 'Additional Documents Requested'), ('provided', 'Additional Documents Provided'),
        ('amazon_approved', 'Amazon Reported Approval'), ('amazon_partial', 'Amazon Reported Partial Approval'),
        ('amazon_rejected', 'Amazon Reported Rejection'), ('source', 'Source Reconciliation Changed'),
        ('followup', 'Follow-up Scheduled'), ('withdrawn', 'Claim Withdrawn'), ('cancelled', 'Claim Cancelled'),
        ('correction', 'External Case ID Corrected'), ('integrity', 'Evidence Integrity Failure'))], required=True)
    event_date = fields.Datetime(required=True)
    recorded_by = fields.Many2one('res.users', required=True)
    case_reference = fields.Char()
    external_reference = fields.Char()
    previous_status = fields.Selection(EXTERNAL)
    new_status = fields.Selection(EXTERNAL)
    summary = fields.Text(required=True)
    evidence_ids = fields.Many2many('gt.fba.evidence')
    next_followup = fields.Date()
    notes = fields.Text()


class ClaimShipment(models.Model):
    _inherit = 'gt.fba.shipment'

    claim_ids = fields.One2many('gt.fba.claim', 'shipment_id')

    def _set_reconciliation_pointers(self, vals):
        result = super()._set_reconciliation_pointers(vals)
        if 'current_reconciliation_id' in vals:
            for claim in self.claim_ids:
                claim._source_changed()
        return result

    def action_prepare_claim(self):
        self.ensure_one()
        operator(self.env)
        self._lock()
        claim = self.env['gt.fba.claim'].search([('shipment_id', '=', self.id)])
        if not claim:
            r = self.current_reconciliation_id
            r._validate_ready(check_review=True)
            model = clean_defaults(self.env['gt.fba.claim'])
            reference = self.env['ir.sequence'].with_company(self.company_id).next_by_code('gt.fba.claim')
            claim = super(Claim, model).create({'name': reference, 'company_id': self.company_id.id,
                'shipment_id': self.id, 'account_id': self.account_id.id, 'currency_id': self.currency_id.id,
                'marketplace_identifier': self.marketplace_identifier, 'amazon_shipment_id': self.amazon_shipment_id,
                'user_id': self.user_id.id, 'reconciliation_id': r.id, 'receipt_id': r.receipt_id.id,
                'review_id': r.review_id.id, 'dispatch_fingerprint': self.fingerprint, 'dispatch_snapshot': self.snapshot})
            for source in r.line_ids.filtered(lambda l: l.shortage_qty > 0 and l.received_known and not l.unexpected):
                self.env['gt.fba.claim.line']._from_source(claim, source)
            claim._event('created', 'Consolidated internal case prepared from exact reviewed reconciliation version %s.' % r.version)
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.fba.claim', 'res_id': claim.id,
            'view_mode': 'form', 'name': '%s — %s' % (claim.name, dict(STATES)[claim.state])}


class ClaimReconciliation(models.Model):
    _inherit = 'gt.fba.reconciliation'

    def action_prepare_claim(self):
        self.ensure_one()
        self._validate_ready(check_review=True)
        return self.shipment_id.action_prepare_claim()
