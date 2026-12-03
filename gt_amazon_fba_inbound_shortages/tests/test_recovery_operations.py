"""Synthetic Phase 5 source review, resolution, reporting and security."""
from odoo import Command, fields
from odoo.tests import tagged
from odoo.exceptions import AccessError, UserError, ValidationError
from .test_recovery import TestRecovery
from .common import FbaCase


@tagged('post_install', '-at_install', 'fba_phase5_extended')
class TestRecoveryOperations(FbaCase):
    setUp = TestRecovery.setUp
    batch = TestRecovery.batch
    row = TestRecovery.row
    status = TestRecovery.status
    review = TestRecovery.review
    prepare = TestRecovery.prepare
    policy = TestRecovery.policy
    configure = TestRecovery.configure
    evidence = TestRecovery.evidence
    complete = TestRecovery.complete
    approved = TestRecovery.approved
    submitted = TestRecovery.submitted
    recovery = TestRecovery.recovery
    post = TestRecovery.post
    assert_blocked = TestRecovery.assert_blocked

    # Avoid transplanting a super()-using fixture method.
    def setUp(self):
        super().setUp()
        self.s, self.dispatch, self.carton, self.content = self.ready()
        self.s.action_freeze_dispatch()
        self.profile = self.menv['gt.fba.import.profile'].create({'name': 'SYNTHETIC Phase 5 operations', 'company_id': self.company.id})

    def decision(self, c, operation, **extra):
        vals = {'company_id': c.company_id.id, 'claim_id': c.id, 'operation': operation,
            'reason': 'SYNTHETIC documented internal manager decision; source reviewed.',
            'evidence_ids': [Command.set(c.evidence_ids.ids)]}
        vals.update(extra)
        return self.menv['gt.fba.resolution.wizard'].create(vals)

    def test_receipt_candidate_repeated_cumulative_and_correction(self):
        c = self.submitted()
        baseline = c.submitted_revision_id.snapshot
        self.batch(qty=9, asof='2026-11-02 12:00:00').action_apply()
        review = c.recovery_review_ids
        self.assertEqual((len(review), review.candidate_units, review.state), (1, 1, 'open'))
        self.assertEqual(c.total_recovered_units, 0)
        self.decision(c, 'conflict', review_id=review.id, allocation_authorized=True).action_execute()
        r = self.recovery(c, kind='found', amount=0)
        r.line_ids.write({'receipt_id': review.receipt_id.id, 'review_id': review.id})
        self.post(r)
        self.assertEqual(c.total_recovered_units, 1)
        self.batch(qty=9, asof='2026-11-03 12:00:00').action_apply()
        self.assertEqual(len(c.recovery_review_ids), 1)
        corrected = self.batch(qty=8, asof='2026-11-04 12:00:00')
        corrected.write({'review_reason': 'SYNTHETIC Amazon cumulative correction'})
        corrected.action_manager_apply()
        self.assertEqual(c.pending_conflict_count, 1)
        self.assertEqual(c.total_recovered_units, 1)
        self.assertEqual(c.submitted_revision_id.snapshot, baseline)

    def test_receipt_cash_overlap_blocks_closure(self):
        c = self.submitted()
        self.post(self.recovery(c))
        self.batch(qty=9, asof='2026-11-02 12:00:00').action_apply()
        self.assertEqual(c.recovery_review_ids.kind, 'overlap')
        self.assertEqual(c.pending_conflict_count, 1)
        self.assertEqual(c.recovery_status, 'conflict')
        self.assert_blocked(UserError, self.decision(c, 'unrecovered').action_execute)
        second = self.recovery(c, kind='found', amount=0, ref='SYNTHETIC-OVERLAP')
        self.assert_blocked(UserError, second.action_submit_for_verification)

    def test_full_and_administrative_resolution(self):
        c = self.submitted()
        self.post(self.recovery(c))
        self.assertEqual((c.recovery_status, c.unresolved_cost, c.cash_variance), ('partial', 5, -1))
        self.decision(c, 'unrecovered').action_execute()
        self.assertEqual((c.recovery_resolution, c.unresolved_units, c.unit_recovery_percentage), ('unrecovered', 1, 50))
        self.decision(c, 'reopen').action_execute()
        self.post(self.recovery(c, ref='SYNTHETIC-FINAL'))
        self.decision(c, 'recovered').action_execute()
        self.assertEqual((c.recovery_resolution, c.unresolved_units, c.unit_recovery_percentage), ('recovered', 0, 100))

    def test_dashboard_records_filters_and_currency_scope(self):
        c = self.submitted()
        self.post(self.recovery(c))
        service = self.menv['gt.fba.dashboard']
        data = service.dashboard_data({'company_id': c.company_id.id, 'account_id': c.account_id.id})
        cards = {r['key']: r for r in data['cards']}
        self.assertEqual(cards['ledger_net_cash']['value'], 4)
        self.assertEqual(cards['effective_submitted_units']['value'], 2)
        self.assertEqual(cards['percentage']['value'], 50)
        action = service.dashboard_action('shipments', {'account_id': c.account_id.id})
        self.assertEqual(self.menv[action['res_model']].search_count(action['domain']), cards['shipments']['value'])
        self.assert_blocked(ValidationError, lambda: service.dashboard_data({'date_from': '2026-12-02', 'date_to': '2026-01-01'}))
        self.assert_blocked(ValidationError, lambda: service.dashboard_data({'domain': []}))
        self.assert_blocked(AccessError, lambda: service.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).dashboard_data({'company_id': self.other.id}))
        empty = service.dashboard_data({'date_from': '2000-01-01', 'date_to': '2000-01-02'})
        self.assertTrue(all(card['value'] == 0 for card in empty['cards']))

    def test_review_security_and_idempotent_cron(self):
        c = self.submitted()
        self.batch(qty=9, asof='2026-11-02 12:00:00').action_apply()
        c.action_review_later_receipts(); c.action_review_later_receipts()
        self.assertEqual(len(c.recovery_review_ids), 1)
        w = self.decision(c, 'conflict', review_id=c.recovery_review_ids.id)
        self.assert_blocked(AccessError, lambda: w.with_user(self.operator).action_execute())
        self.assert_blocked(AccessError, lambda: c.recovery_review_ids.write({'state': 'authorized'}))
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.recovery.event'].create({'kind': 'forged'}))
    def test_submitted_amendment_and_later_cash_allocation(self):
        import json
        c = self.submitted()
        original = c.submitted_revision_id
        payment = self.recovery(c, qty=0, amount=20)
        payment.line_ids.unlink()
        self.post(payment)
        self.assertEqual(c.unallocated_cash, 20)
        self.decision(c, 'allocate', payment_id=payment.id, identity=c.line_ids.identity,
            quantity=1, cash_amount=7, external_reference='SYNTHETIC-ALLOCATION-1').action_execute()
        self.assertEqual((c.actual_net_cash, c.total_recovered_units, c.unallocated_cash), (20, 1, 13))
        self.assert_blocked(ValidationError, self.decision(c, 'allocate', payment_id=payment.id,
            identity=c.line_ids.identity, quantity=1, cash_amount=14, external_reference='SYNTHETIC-OVER-ALLOCATE').action_execute)
        self.decision(c, 'amendment', amendment_mode='replace', quantity_map=json.dumps({c.line_ids.identity: 3}),
            external_reference='SYNTHETIC-REPLACEMENT-SUBMISSION').action_execute()
        self.assertEqual(c.effective_submitted_units, 3)
        self.assertEqual(c.submitted_revision_id, original)
        self.assertEqual(original.approved_qty, 2)
        self.assertEqual(len(c.amendment_ids), 1)
        self.assert_blocked(ValidationError, self.decision(c, 'amendment', amendment_mode='replace',
            quantity_map=json.dumps({c.line_ids.identity: 0}), external_reference='SYNTHETIC-INVALID-REDUCTION').action_execute)

    def test_currency_conversion_freezes_and_reversal_dimensions(self):
        from datetime import timedelta
        c = self.submitted()
        eur = self.env.ref('base.EUR')
        self.env['res.currency.rate'].create({'currency_id': eur.id, 'company_id': c.company_id.id,
            'name': fields.Date.today() - timedelta(days=1), 'rate': 0.5})
        self.env['res.currency.rate'].create({'currency_id': c.currency_id.id, 'company_id': c.company_id.id,
            'name': fields.Date.today() - timedelta(days=1), 'rate': 1})
        r = self.recovery(c)
        r.write({'currency_id': eur.id})
        self.post(r)
        frozen = r.company_amount
        self.assertEqual(frozen, eur._convert(4, c.currency_id, c.company_id, r.recovery_date))
        self.env['res.currency.rate'].create({'currency_id': eur.id, 'company_id': c.company_id.id,
            'name': fields.Date.today(), 'rate': 0.25})
        self.assertEqual(r.company_amount, frozen)
        self.assert_blocked(AccessError, lambda: r.write({'exchange_rate': 99}))
    def test_missing_exchange_rate_and_role_boundaries(self):
        c = self.submitted()
        cur = self.env['res.currency'].create({'name': 'XZQ', 'symbol': 'SYNTHETIC', 'rounding': 0.01})
        r = self.recovery(c)
        r.write({'currency_id': cur.id})
        r.action_submit_for_verification(); r.action_verify_recovery()
        self.assert_blocked(UserError, r.action_post_recovery)
        self.assertEqual((r.state, c.actual_net_cash, c.total_recovered_units), ('verified', 0, 0))
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.recovery'].with_user(self.auditor).create({
            'claim_id': c.id, 'recovery_type': 'cash', 'external_reference': 'FORGED', 'source': 'SYNTHETIC', 'amount': 1}))
        self.assert_blocked(AccessError, lambda: r.with_user(self.operator).action_post_recovery())
        self.assert_blocked(AccessError, lambda: r.with_user(self.operator).action_reverse_recovery())
        self.assert_blocked(AccessError, lambda: r.line_ids.with_user(self.auditor).write({'quantity': 0}))
        self.assert_blocked(AccessError, lambda: self.decision(c, 'unrecovered').with_user(self.operator).action_execute())

    def test_cash_only_reversal_and_closed_resolution_review(self):
        c = self.submitted()
        p = self.recovery(c, qty=2, amount=8)
        self.post(p)
        self.decision(c, 'recovered').action_execute()
        reverse = self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash_reverse',
            'amount': 3, 'currency_id': c.currency_id.id, 'external_reference': 'SYNTHETIC-MONEY-ONLY',
            'source': 'SYNTHETIC cash clawback, no unit evidence', 'reversal_of_id': p.id,
            'reversal_reason': 'SYNTHETIC amount-only clawback', 'evidence_ids': [Command.set(c.evidence_ids.ids)]})
        self.post(reverse)
        self.assertEqual((c.actual_net_cash, c.total_recovered_units, c.recovery_resolution), (5, 2, 'review'))
        self.assertTrue(c.pending_conflict_count)
        self.assert_blocked(UserError, self.decision(c, 'recovered').action_execute)

    def test_manager_self_review_policy_and_source_security(self):
        c = self.submitted()
        r = self.recovery(c)
        self.account.write({'recovery_allow_self_approval': False})
        r.action_submit_for_verification()
        self.assert_blocked(UserError, r.action_verify_recovery)
        self.account.write({'recovery_allow_self_approval': True})
        r.action_verify_recovery(); r.action_post_recovery()
        self.assert_blocked(AccessError, lambda: c.write({'recovery_resolution': 'recovered'}))
        self.assert_blocked(AccessError, lambda: r.with_context(default_state='posted', fba_internal=True).write({'company_amount': 999}))
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.recovery.line'].create({'recovery_id': r.id,
            'identity': c.line_ids.identity, 'quantity': 1, 'ledger_units': 999, 'explanation': 'FORGED', 'source_line_reference': 'FORGED'}))
    def test_cross_company_identity_and_history_protection(self):
        c = self.submitted()
        self.assert_blocked(ValidationError, lambda: self.menv['gt.fba.recovery'].create({
            'claim_id': c.id, 'company_id': self.other.id, 'recovery_type': 'cash', 'amount': 1,
            'external_reference': 'SYNTHETIC-CROSS', 'source': 'SYNTHETIC invalid company'}))
        r = self.recovery(c)
        self.assert_blocked(ValidationError, lambda: r.line_ids.write({'identity': 'DIFFERENT-FNSKU'}))
        self.assert_blocked(AccessError, lambda: r.line_ids.with_user(self.operator).with_context(allowed_company_ids=[self.other.id]).read(['identity']))
        self.assert_blocked(AccessError, lambda: r.evidence_ids.with_user(self.operator).with_context(allowed_company_ids=[self.other.id]).read(['title']))
        self.assert_blocked(AccessError, lambda: c.submitted_revision_id.write({'approved_qty': 999}))
        frozen = r.line_ids.unit_cost
        self.product.standard_price = 999
        self.assertEqual(r.line_ids.unit_cost, frozen)
        moves = self.env['stock.move'].search_count([])
        quants = [(q.id, q.quantity, q.reserved_quantity) for q in self.env['stock.quant'].search([])]
        accounting = self.env['account.move'].search_count([]) if 'account.move' in self.env else None
        self.post(r)
        self.assertEqual(self.env['stock.move'].search_count([]), moves)
        self.assertEqual([(q.id, q.quantity, q.reserved_quantity) for q in self.env['stock.quant'].search([])], quants)
        if accounting is not None:
            self.assertEqual(self.env['account.move'].search_count([]), accounting)

    def test_multiple_partial_reversal_limits(self):
        c = self.submitted()
        p = self.recovery(c, qty=2, amount=8)
        self.post(p)
        def reverse(ref, qty, money):
            return self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash_reverse',
                'currency_id': c.currency_id.id, 'amount': money, 'external_reference': ref,
                'source': 'SYNTHETIC explicit reversal source', 'reversal_of_id': p.id,
                'reversal_reason': 'SYNTHETIC verified partial reversal', 'evidence_ids': [Command.set(c.evidence_ids.ids)],
                'line_ids': [Command.create({'identity': p.line_ids.identity, 'quantity': qty, 'cash_amount': money,
                    'original_line_id': p.line_ids.id, 'explanation': 'SYNTHETIC reversal allocation', 'source_line_reference': ref})]})
        a = reverse('SYNTHETIC-REV-A', 1, 3); self.post(a)
        over = reverse('SYNTHETIC-REV-OVER', 2, 6)
        self.assert_blocked(ValidationError, over.action_submit_for_verification)
        b = reverse('SYNTHETIC-REV-B', 1, 5); self.post(b)
        self.assertEqual((p.state, p.effective_units, p.effective_amount), ('fully_reversed', 0, 0))
        self.assertEqual((c.total_recovered_units, c.actual_net_cash, c.unresolved_units), (0, 0, 2))
        self.assert_blocked(ValidationError, reverse('SYNTHETIC-REV-C', 1, 1).action_submit_for_verification)

    def test_all_new_views_and_read_only_reporting(self):
        prefix = 'gt_amazon_fba_inbound_shortages.'
        for name in ('recovery_form','recovery_list','recovery_pivot','recovery_graph','recovery_search',
                     'recovery_line_list','recovery_line_pivot','recovery_line_graph','claim_resolution_list',
                     'claim_resolution_pivot','recovery_review_form','recovery_review_list','resolution_wizard_form'):
            view = self.env.ref(prefix + name)
            self.menv[view.model].get_view(view.id, view.type)
        for name in ('menu_dashboard','menu_recoveries','menu_recovery_conflicts','menu_recovery_analysis','menu_recovery_allocations','menu_unresolved_claims'):
            self.assertTrue(self.env.ref(prefix + name).exists())
        c = self.submitted()
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.resolution.wizard'].with_user(self.auditor).create({'claim_id':c.id,'operation':'recovered','reason':'FORGED'}))

    def test_duplicate_payment_across_claims_rejected(self):
        from datetime import timedelta
        from psycopg2 import IntegrityError
        c = self.submitted()
        self.post(self.recovery(c))
        self.s, self.dispatch, self.carton, self.content = self.ready()
        self.s.action_freeze_dispatch()
        second = self.prepare()
        second._set_deadline(fields.Date.today() - timedelta(days=5), 'SYNTHETIC verified second case date')
        self.complete(second)
        second.line_ids.write({'approved_qty': 2})
        second.action_submit_for_review(); second.action_approve_claim()
        second._record_submission('SYNTHETIC-SECOND-CASE', fields.Date.today(), 'SYNTHETIC second submission')
        self.assert_blocked(IntegrityError, lambda: self.recovery(second))
        self.assertEqual((c.actual_net_cash, second.actual_net_cash), (4, 0))
    def test_submitted_sku_selection(self):
        c = self.submitted()
        r = self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash', 'amount':4,
            'external_reference':'SYNTHETIC-SKU-SELECTOR','source':'SYNTHETIC exact identity source',
            'evidence_ids':[Command.set(c.evidence_ids.ids)],
            'line_ids':[Command.create({'claim_line_id':c.line_ids.id,'quantity':1,'cash_amount':4,
                'explanation':'SYNTHETIC selected submitted SKU','source_line_reference':'SYNTHETIC-LINE-1'})]})
        self.assertEqual(r.line_ids.identity,c.line_ids.identity)
        self.assertEqual(r.line_ids.unit_cost,5)
        self.post(r)
        self.assertEqual(c.total_recovered_units,1)
    def test_idempotent_preparation_duplicate_audit(self):
        c = self.submitted()
        values = {'claim_id':c.id, 'recovery_type':'cash', 'amount':20, 'external_reference':'SYNTHETIC-IDEMPOTENT',
            'source':'SYNTHETIC source document payment identity', 'evidence_ids':[Command.set(c.evidence_ids.ids)]}
        model = self.menv['gt.fba.recovery']
        first = model.prepare_recovery_transaction(values)
        self.post(model.browse(first['id']))
        second = model.prepare_recovery_transaction(values)
        self.assertEqual(first['id'], second['id'])
        self.assertTrue(second['duplicate'])
        self.assertEqual(c.actual_net_cash,20)
        self.assertEqual(len(model.browse(first['id']).event_ids.filtered(lambda e:e.kind=='duplicate_detected')),1)
