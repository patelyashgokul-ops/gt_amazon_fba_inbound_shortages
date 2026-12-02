"""All FBA-DEMO-001 scenarios are synthetic, transactional fixtures."""
import logging
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from .common import FbaCase
from .test_reconciliation import TestReconciliation


@tagged('post_install','-at_install','fba_phase3')
class TestReconciliationDemo(FbaCase):
    batch=TestReconciliation.batch
    review=TestReconciliation.review
    status=TestReconciliation.status

    def setUp(self):
        super().setUp()
        self.s=self.shipment(amazon_shipment_id='FBA-DEMO-001')
        self.maps=[];self.products=[]
        for i,(qty,cost) in enumerate(((200,5),(150,8),(150,12)),1):
            p=self.env['product.product'].create({'name':'Synthetic demo '+str(i),'standard_price':cost})
            m=self.make_mapping(p,'SKU-%03d'%i,'FNSKU-%03d'%i)
            l=self.line(self.s,qty,mapping=m);self.pack(l,identifier='SYNTHETIC-%s'%i)
            self.maps.append(m);self.products.append(p)
        self.approve(self.s);self.s.action_prepare_dispatch();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'Synthetic demonstration profile','company_id':self.company.id})

    def scenario(self,quantities,date='2026-11-01 12:00:00',partial=False):
        b=self.batch(rows=[(self.s.amazon_shipment_id,m.merchant_sku,m.fnsku,q) for m,q in zip(self.maps,quantities) if q is not None],
                     asof=date,coverage='partial' if partial else 'full')
        b.action_apply();r=self.s.current_reconciliation_id
        logging.getLogger(__name__).info('SYNTHETIC DEMO %s dispatched=%s received=%s matched=%s shortage=%s overage=%s unexpected=%s unreported=%s exposure=%s coverage=%s classification=%s',self._testMethodName,r.dispatched_units,r.received_units,r.matched_units,r.shortage_units,r.overage_units,r.unexpected_units,r.unreported_units,r.known_exposure,r.dispatch_unit_coverage_pct,r.classification)
        return r

    def test_T65_demo_A(self):
        self.status('receiving');r=self.scenario([180,130,140])
        self.assertEqual((r.dispatched_units,r.received_units,r.matched_units,r.shortage_units,r.known_exposure),(500,450,450,50,380))
        self.assertEqual(r.classification,'provisional');self.assertEqual(r.frozen_dispatch_cost,4000)

    def test_T66_T67_T68_demo_B(self):
        self.status('receiving');a=self.scenario([180,130,140]);self.status('closed')
        b=self.scenario([190,135,145],date='2026-11-02 12:00:00')
        self.assertEqual((b.received_units,b.shortage_units,b.known_exposure,b.matched_dispatch_pct,b.known_shortage_pct),(470,30,230,94,6))
        self.assertEqual(b.classification,'shortage');self.review(b);self.assertEqual(b.readiness,'ready')
        self.assertEqual(a.known_exposure,380);self.assertEqual(a.classification,'provisional')
        comparison=b.comparison(a.id)
        self.assertEqual(sum(l['received_change'] for l in comparison['rows']),20)
        self.assertEqual(sum(l['shortage_change'] for l in comparison['rows']),-20)
        self.assertEqual(sum(l['exposure_change'] for l in comparison['rows']),-150)

    def test_T69_demo_C(self):
        self.status('closed');r=self.scenario([190,160,150])
        self.assertEqual((r.received_units,r.matched_units,r.shortage_units,r.overage_units,r.known_exposure),(500,490,10,10,50))
        self.assertEqual(r.classification,'mixed')

    def test_T70_T71_demo_D(self):
        self.status('closed');a=self.scenario([180,130,140]);b=self.scenario([190,135,None],date='2026-11-02 12:00:00',partial=True)
        self.assertEqual((b.received_units,b.shortage_units,b.unreported_units,b.known_exposure,b.dispatch_unit_coverage_pct),(325,25,150,170,70))
        self.assertEqual(b.exposure_completeness,'partial');self.assertEqual(self.s.latest_complete_reconciliation_id,a)
        self.assertEqual(b.line_ids.filtered('unreported').shortage_qty,0)
        with self.assertRaises(UserError) as err:self.review(b)
        self.assertIn('coverage',str(err.exception))

    def test_T72_demo_E(self):
        r=self.scenario([200,150,0]);self.assertEqual((r.received_units,r.shortage_units,r.known_exposure),(350,150,1800))
        self.assertEqual(r.coverage_status,'complete');self.assertEqual(len(r.line_ids.filtered('explicit_zero')),1)

    def test_demo_F(self):
        p=self.env['product.product'].create({'name':'Synthetic unexpected SKU-004'})
        m=self.make_mapping(p,'SKU-004','FNSKU-004');self.maps.append(m)
        b=self.batch(rows=[(self.s.amazon_shipment_id,m.merchant_sku,m.fnsku,q) for m,q in zip(self.maps,[200,150,150,10])])
        l=b.line_ids.filtered('unexpected')
        self.menv['gt.fba.import.resolution'].create({'line_id':l.id,'product_id':p.id,'reason':'Synthetic verified unexpected SKU','company_id':self.company.id}).action_approve()
        b.action_apply();r=self.s.current_reconciliation_id
        self.assertEqual((r.dispatched_units,r.received_units,r.matched_units,r.shortage_units,r.overage_units,r.unexpected_units,r.known_exposure),(500,510,500,0,10,10,0))

    def test_demo_G(self):
        a=self.scenario([180,130,140]);self.products[0].standard_price=999
        b=self.scenario([190,135,145],date='2026-11-02 12:00:00')
        self.assertEqual(a.known_exposure,380);self.assertEqual(b.known_exposure,230)
        self.assertEqual(a.line_ids.sorted('merchant_sku').mapped('unit_cost'),[5,8,12])

    def test_demo_H(self):
        self.status('receiving');a=self.scenario([190,135,145]);self.status('closed');b=self.s.current_reconciliation_id
        self.assertEqual(a.classification,'provisional');self.assertEqual(b.classification,'shortage')
        self.assertEqual(a.receipt_id,b.receipt_id);self.assertNotEqual(a.status_observation_id,b.status_observation_id)
        self.assertEqual(a.state,'superseded');self.assertEqual(b.readiness,'pending')
