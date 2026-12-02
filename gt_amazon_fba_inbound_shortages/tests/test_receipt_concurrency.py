import base64

from odoo import api
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from .test_concurrency import TestRealConcurrency


@tagged('post_install', '-at_install', 'fba_phase2', 'fba_receipt_concurrency')
class TestReceiptConcurrency(TransactionCase):
    _fixtures = TestRealConcurrency._fixtures
    _race = TestRealConcurrency._race

    def fixture(self, different=False):
        f=self._fixtures()
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']],'tracking_disable':True})
            shipment=env['gt.fba.shipment'].browse(f['shipment']);shipment.action_freeze_dispatch()
            profile=env['gt.fba.import.profile'].create({'company_id':f['company'],'name':'Synthetic race profile'})
            f['batches']=[]
            for qty in (7,8 if different else 7):
                batch=env['gt.fba.import.batch'].create({'company_id':f['company'],'shipment_id':shipment.id,
                    'profile_id':profile.id,'original_filename':'synthetic_race.csv','manual_asof':'2026-11-01 12:00:00',
                    'manual_provenance':'Synthetic concurrency fixture timestamp'})
                data=('Shipment ID,Merchant SKU,Received Quantity\n%s,%s,%s\n'%(shipment.amazon_shipment_id,shipment.line_ids.merchant_sku,qty)).encode()
                batch._upload(base64.b64encode(data));batch.action_validate()
                batch.review_reason='Manager verified corrected source report for transaction concurrency test.'
                f['batches'].append(batch.id)
            cr.commit()
        return f

    def test_T46_concurrent_duplicate(self):
        f=self.fixture()
        def apply(bid):return lambda env:env['gt.fba.import.batch'].browse(bid).action_apply()
        results=self._race(f,[apply(bid) for bid in f['batches']])
        self.assertEqual([r[0] for r in results],['committed','committed'])
        with self.registry._db.cursor() as cr:
            cr.execute("SELECT snapshot_version FROM gt_fba_import_batch WHERE shipment_id=%s AND state='applied'",[f['shipment']])
            self.assertEqual(cr.fetchall(),[(1,)])
            cr.execute('SELECT count(*) FROM gt_fba_import_batch WHERE shipment_id=%s AND snapshot_version>0',[f['shipment']])
            self.assertEqual(cr.fetchone()[0],1)

    def test_T47_concurrent_version_allocation(self):
        f=self.fixture(different=True)
        def apply(bid):return lambda env:env['gt.fba.import.batch'].browse(bid).action_manager_apply()
        results=self._race(f,[apply(bid) for bid in f['batches']])
        self.assertEqual([r[0] for r in results],['committed','committed'])
        with self.registry._db.cursor() as cr:
            cr.execute('SELECT snapshot_version FROM gt_fba_import_batch WHERE shipment_id=%s ORDER BY snapshot_version',[f['shipment']])
            self.assertEqual(cr.fetchall(),[(1,),(2,)])
            cr.execute("SELECT count(*) FROM gt_fba_import_batch WHERE shipment_id=%s AND state='applied'",[f['shipment']])
            self.assertEqual(cr.fetchone()[0],1)

    def test_concurrent_same_batch_retry(self):
        f=self.fixture()
        apply=lambda env:env['gt.fba.import.batch'].browse(f['batches'][0]).action_apply()
        result=self._race(f,[apply,apply])
        self.assertEqual([r[0] for r in result],['committed','committed'])
        with self.registry._db.cursor() as cr:
            cr.execute('SELECT receipt_version FROM gt_fba_shipment WHERE id=%s',[f['shipment']])
            self.assertEqual(cr.fetchone()[0],1)
