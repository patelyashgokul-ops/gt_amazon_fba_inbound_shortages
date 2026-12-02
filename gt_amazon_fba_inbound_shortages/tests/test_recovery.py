"""Synthetic ledger foundation regression; no genuine Amazon transactions."""
from odoo import Command, fields
from odoo.tests import tagged
from odoo.exceptions import AccessError, UserError, ValidationError
from psycopg2 import IntegrityError
from .test_claims import TestClaims
from .common import FbaCase


@tagged('post_install', '-at_install', 'fba_phase5')
class TestRecovery(FbaCase):
    def setUp(self):
        super().setUp()
        self.s, self.dispatch, self.carton, self.content = self.ready()
        self.s.action_freeze_dispatch()
        self.profile = self.menv['gt.fba.import.profile'].create({'name': 'SYNTHETIC Phase 5', 'company_id': self.company.id})
    batch = TestClaims.batch
    row = TestClaims.row
    status = TestClaims.status
    review = TestClaims.review
    prepare = TestClaims.prepare
    policy = TestClaims.policy
    configure = TestClaims.configure
    evidence = TestClaims.evidence
    complete = TestClaims.complete
    approved = TestClaims.approved
    assert_blocked = TestClaims.assert_blocked
    # Inherit fixture helpers without re-executing Phase 4 test methods here.
    def submitted(self):
        c = self.approved()
        c._record_submission('SYNTHETIC-P5-CASE', fields.Date.today(), 'SYNTHETIC test submission only')
        return c

    def recovery(self, c, kind='cash', qty=1, amount=4, ref='SYNTHETIC-P5-TX'):
        return self.menv['gt.fba.recovery'].create({
            'claim_id': c.id, 'recovery_type': kind, 'amount': amount,
            'external_reference': ref, 'source': 'SYNTHETIC fixture, not an Amazon transaction',
            'evidence_ids': [Command.set(c.evidence_ids.filtered(lambda e: e.status == 'verified')[:1].ids)],
            'line_ids': [Command.create({'identity': c.line_ids.identity, 'quantity': qty,
                'cash_amount': amount, 'explanation': 'SYNTHETIC exact allocation', 'source_line_reference': ref + '-1'})]})

    def post(self, r):
        r.action_submit_for_verification()
        r.action_verify_recovery()
        r.action_post_recovery()

    def test_p5_cash_and_baseline(self):
        c = self.submitted()
        r = self.recovery(c)
        self.assertEqual(c.recovery_summary['unresolved'], 2)
        r.action_submit_for_verification(); r.action_verify_recovery()
        self.assertEqual(c.recovery_summary['recovered'], 0)
        r.action_post_recovery()
        self.assertEqual(c.recovery_summary['recovered'], 1)
        self.assertEqual(c.recovery_summary['net_cash'], 4)
        self.assertEqual(c.recovery_summary['unresolved_cost'], 5)
        self.assert_blocked(AccessError, lambda: r.write({'amount': 20}))
        self.assert_blocked(AccessError, lambda: r.line_ids.write({'quantity': 2}))
        self.assert_blocked(AccessError, lambda: r.unlink())

    def test_p5_cash_only_and_ceiling(self):
        c = self.submitted()
        r = self.recovery(c, qty=0)
        self.post(r)
        self.assertEqual(c.recovery_summary['recovered'], 0)
        self.assertEqual(r.unallocated_cash, 0)
        # Cash may be allocated financially without evidence establishing units.
        over = self.recovery(c, qty=3, ref='SYNTHETIC-OVER')
        self.assert_blocked(ValidationError, over.action_submit_for_verification)

    def test_p5_invalid_baseline_and_quantities(self):
        c = self.prepare()
        self.assert_blocked(UserError, lambda: self.recovery(c))

    def test_p5_unauthorized_and_context(self):
        c = self.submitted()
        r = self.recovery(c)
        r.action_submit_for_verification()
        self.assert_blocked(AccessError, lambda: r.with_user(self.operator).action_verify_recovery())
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'state': 'posted'}))
        self.assert_blocked(AccessError, lambda: r.with_context(internal=True).write({'state': 'posted'}))

    def test_p5_partial_reversal(self):
        c = self.submitted()
        r = self.recovery(c, qty=2, amount=9)
        self.post(r)
        # Original link is immutable after draft creation, so supply it at creation.
        rev2 = self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash_reverse',
            'amount': 4, 'external_reference': 'SYNTHETIC-REV-2', 'source': 'SYNTHETIC reversal evidence',
            'reversal_of_id': r.id, 'reversal_reason': 'SYNTHETIC partial clawback with unit confirmation',
            'evidence_ids': [Command.set(r.evidence_ids.ids)],
            'line_ids': [Command.create({'identity': c.line_ids.identity, 'quantity': 1, 'cash_amount': 4,
                'original_line_id': r.line_ids.id, 'explanation': 'SYNTHETIC allocation reversal', 'source_line_reference': 'REV-2-1'})]})
        self.post(rev2)
        self.assertEqual(c.recovery_summary['recovered'], 1)
        self.assertEqual(c.recovery_summary['net_cash'], 5)



    def test_p5_duplicate_payment(self):
        c = self.submitted()
        self.post(self.recovery(c))
        self.assert_blocked(IntegrityError, lambda: self.recovery(c))
        self.assertEqual(c.recovery_summary['net_cash'], 4)
        self.assertEqual(c.recovery_summary['recovered'], 1)

    def test_p5_identity_whole_units_and_evidence(self):
        c = self.submitted()
        for qty in (-1, 0.5):
            self.assert_blocked(ValidationError, lambda: self.recovery(c, qty=qty))
        r = self.recovery(c)
        self.assert_blocked(ValidationError, lambda: r.line_ids.write({'identity': 'OTHER-FNSKU'}))
        r.write({'evidence_ids': [Command.clear()]})
        self.assert_blocked(ValidationError, r.action_submit_for_verification)

    def test_p5_inventory_and_separate_cash(self):
        c = self.submitted()
        physical = self.recovery(c, kind='found', amount=0)
        self.post(physical)
        self.assertEqual(c.recovery_summary['inventory_cost'], 5)
        self.assertEqual(c.recovery_summary['net_cash'], 0)
        cash = self.recovery(c, qty=0, amount=20, ref='SYNTHETIC-CASH-ONLY')
        cash.line_ids.unlink()
        self.post(cash)
        self.assertEqual(cash.unallocated_cash, 20)
        self.assertEqual(c.recovery_summary['net_cash'], 20)
        self.assertEqual(c.recovery_summary['unresolved'], 1)

    def test_p5_cash_allocation_excess(self):
        c = self.submitted()
        r = self.recovery(c)
        r.line_ids.write({'cash_amount': 5})
        self.assert_blocked(ValidationError, r.action_submit_for_verification)
        self.assertEqual(r.state, 'draft')
        self.assertEqual(c.recovery_summary['recovered'], 0)
