"""Independent committed transactions against dedicated test DB only."""
from odoo import api, fields, Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from .test_claim_concurrency import TestClaimConcurrency
from .test_receipt_concurrency import TestReceiptConcurrency
from .test_concurrency import TestRealConcurrency


@tagged('post_install', '-at_install', 'fba_phase5_concurrency')
class TestRecoveryConcurrency(TransactionCase):
    _fixtures = TestRealConcurrency._fixtures
    _race = TestRealConcurrency._race
    receipt_fixture = TestReceiptConcurrency.fixture
    fixture = TestClaimConcurrency.fixture

    def recovery_fixture(self):
        f = self.fixture(review=True)
        with self.registry._db.cursor() as cr:
            env = api.Environment(cr, f['user'], {'allowed_company_ids': [f['company']]})
            c = env['gt.fba.claim'].browse(f['claim'])
            c.action_approve_claim()
            c._record_submission('SYNTHETIC-RACE-%s' % c.id, fields.Date.today(), 'SYNTHETIC manually submitted race fixture')
            f['recoveries'] = []
            for index in range(2):
                r = env['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash',
                    'external_reference': 'SYNTHETIC-RACE-%s-%s' % (c.id, index), 'amount': 7,
                    'source': 'SYNTHETIC transaction fixture, not real payment',
                    'evidence_ids': [Command.set(c.evidence_ids.ids)],
                    'line_ids': [Command.create({'identity': c.line_ids.identity, 'quantity': 2, 'cash_amount': 7,
                        'explanation': 'SYNTHETIC competing allocation', 'source_line_reference': str(index)})]})
                r.action_submit_for_verification(); r.action_verify_recovery()
                f['recoveries'].append(r.id)
            cr.commit()
        return f

    def test_T35_concurrent_allocation(self):
        f = self.recovery_fixture()
        result = self._race(f, [lambda env: env['gt.fba.recovery'].browse(f['recoveries'][0]).action_post_recovery(),
                                lambda env: env['gt.fba.recovery'].browse(f['recoveries'][1]).action_post_recovery()])
        self.assertEqual(sum(r[0] == 'committed' for r in result), 1, result)
        self.assertIn('ValidationError', [r[0] for r in result])
        with self.registry._db.cursor() as cr:
            env = api.Environment(cr, f['user'], {'allowed_company_ids': [f['company']]})
            self.assertEqual(env['gt.fba.claim'].browse(f['claim']).recovery_summary['recovered'], 2)
