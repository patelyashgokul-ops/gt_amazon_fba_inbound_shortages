"""Independent PostgreSQL sessions with real commits and serialization retries."""
from odoo import api
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from .test_concurrency import TestRealConcurrency
from .test_receipt_concurrency import TestReceiptConcurrency


@tagged('post_install','-at_install','fba_phase3','fba_phase3_concurrency')
class TestReconciliationConcurrency(TransactionCase):
    _fixtures=TestRealConcurrency._fixtures
    _race=TestRealConcurrency._race
    fixture=TestReceiptConcurrency.fixture

    def assert_history(self, f, expected):
        with self.registry._db.cursor() as cr:
            cr.execute('SELECT version FROM gt_fba_reconciliation WHERE shipment_id=%s ORDER BY version',[f['shipment']])
            self.assertEqual(cr.fetchall(),[(v,) for v in range(1,expected+1)])
            cr.execute("SELECT count(*) FROM gt_fba_reconciliation WHERE shipment_id=%s AND state='current'",[f['shipment']])
            self.assertEqual(cr.fetchone()[0],1)
            cr.execute('SELECT r.receipt_id=s.effective_receipt_id, r.id=s.current_reconciliation_id FROM gt_fba_reconciliation r JOIN gt_fba_shipment s ON s.id=r.shipment_id WHERE s.id=%s AND r.state=\'current\'',[f['shipment']])
            self.assertEqual(cr.fetchone(),(True,True))

    def test_T49_concurrent_reconcile(self):
        f=self.fixture()
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']],'tracking_disable':True})
            env['gt.fba.import.batch'].browse(f['batches'][0]).action_apply();cr.commit()
        action=lambda env:env['gt.fba.shipment'].browse(f['shipment']).action_reconcile_current_receipt()
        results=self._race(f,[action,action])
        self.assertEqual([r[0] for r in results],['committed','committed']);self.assert_history(f,1)

    def test_T50_concurrent_receipt_versions(self):
        f=self.fixture(different=True)
        results=self._race(f,[lambda env:env['gt.fba.import.batch'].browse(f['batches'][0]).action_manager_apply(),
                              lambda env:env['gt.fba.import.batch'].browse(f['batches'][1]).action_manager_apply()])
        self.assertEqual([r[0] for r in results],['committed','committed']);self.assert_history(f,2)

    def test_T51_concurrent_duplicate_receipts(self):
        f=self.fixture()
        results=self._race(f,[lambda env:env['gt.fba.import.batch'].browse(f['batches'][0]).action_apply(),
                              lambda env:env['gt.fba.import.batch'].browse(f['batches'][1]).action_apply()])
        self.assertEqual([r[0] for r in results],['committed','committed']);self.assert_history(f,1)
