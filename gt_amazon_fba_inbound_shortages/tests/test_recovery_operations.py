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
