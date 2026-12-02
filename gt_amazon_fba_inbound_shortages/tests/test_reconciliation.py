"""Phase 3 acceptance: synthetic sources, real Odoo ORM, no production data."""
from unittest.mock import patch
from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from .common import FbaCase, PREFIX
from .test_receipts import TestReceipts
from ..models import reconciliation_engine as engine


@tagged('post_install', '-at_install', 'fba_phase3')
class TestReconciliation(FbaCase):
    batch = TestReceipts.batch
    row = TestReceipts.row
    foreign = TestReceipts.foreign

    def setUp(self):
        super().setUp()
        self.s,self.dispatch,self.carton,self.content=self.ready()
        self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'Synthetic Phase 3','company_id':self.company.id})

    def apply(self, **kw):
        self.batch(**kw).action_apply()
        return self.s.current_reconciliation_id

    def status(self, status='closed', verified=True):
        with self.env.cr.savepoint():
            return self.s._observe_status(status,fields.Datetime.now(),'Synthetic verified Seller Central observation',verified)

    def review(self, r, decision='ready', user=None):
        env=self.menv if user is None else self.env(user=user,context={'allowed_company_ids':[self.company.id]})
        return env['gt.fba.investigation.wizard'].create({'company_id':r.company_id.id,
            'reconciliation_id':r.id,'decision':decision,'reason':'unknown','notes':'Synthetic investigation review, no entitlement asserted.',
            'owner_id':self.manager.id}).action_record()

    def closed(self, **kw):
        self.status()
        return self.apply(**kw)

    def test_T01_matched(self):
        r=self.closed(qty=10);self.assertEqual(r.classification,'matched');self.assertEqual(r.matched_units,10)

    def test_T02_shortage(self):
        l=self.apply().line_ids;self.assertEqual((l.variance,l.shortage_qty,l.matched_qty),(2,2,8))

    def test_T03_overage(self):
        r=self.apply(qty=12);self.assertEqual((r.overage_units,r.shortage_units,r.line_ids.variance),(2,0,-2))

    def test_T04_explicit_zero(self):
        l=self.apply(qty=0).line_ids
        self.assertTrue(l.received_known and l.explicit_zero);self.assertEqual(l.shortage_qty,10);self.assertEqual(l.received_display,'0')

    def unexpected(self):
        self.make_mapping(self.product,'UNEXPECTED','UNEXPECTED-FN')
        b=self.batch(rows=[self.row(qty=10),self.row(sku='UNEXPECTED',fnsku='UNEXPECTED-FN',qty=3)])
        resolution=self.menv['gt.fba.import.resolution'].create({'line_id':b.line_ids.filtered(lambda l:l.unexpected).id,
            'company_id':self.company.id,'product_id':self.product.id,'reason':'Synthetic verified distinct unexpected inventory identity'})
        resolution.action_approve();b.action_apply()
        return self.s.current_reconciliation_id

    def test_T05_unexpected(self):
        r=self.unexpected();l=r.line_ids.filtered('unexpected')
        self.assertEqual(l.dispatched_qty,0);self.assertEqual(l.classification,'unexpected');self.assertEqual(l.received_qty,3)

    def partial(self):
        other=self.shipment()
        for i in range(2):
            m=self.make_mapping(self.product,'PART-%s'%i,'PARTFN-%s'%i)
            l=self.line(other,10,mapping=m);self.pack(l,identifier='PART-%s'%i)
        self.approve(other);other.action_prepare_dispatch();other.action_freeze_dispatch()
        b=self.batch(shipment=other,rows=[(other.amazon_shipment_id,'PART-0','PARTFN-0',8)],coverage='partial')
        b.action_apply();return other.current_reconciliation_id

    def test_T06_missing_row(self):
        r=self.partial();l=r.line_ids.filtered('unreported')
        self.assertFalse(l.received_known);self.assertIn('Unknown',l.received_display)
        self.assertEqual((l.shortage_display,l.overage_display,l.exposure_display),('Unknown','Unknown','Unknown'))
        self.assertEqual((l.variance,l.shortage_qty,l.overage_qty,l.exposure),(0,0,0,0));self.assertFalse(l.exposure_available)

    def test_T07_partial_snapshot(self):
        r=self.partial();self.assertEqual((r.unreported_units,r.shortage_units,r.known_exposure),(10,2,10));self.assertEqual(r.coverage_status,'incomplete')

    def test_T08_negative(self):
        with self.assertRaises(ValueError):engine.compare(-1,0,5,True,self.company.currency_id.round)
        with self.assertRaises(ValueError):engine.compare(1,-1,5,True,self.company.currency_id.round)

    def test_T09_fractional(self):
        for qty in (1.5,float('nan'),float('inf')):
            with self.assertRaises(ValueError):engine.compare(10,qty,5,True,self.company.currency_id.round)

    def test_T10_same_product(self):
        r=self.partial();self.assertEqual(len(r.line_ids),2);self.assertEqual(len(r.line_ids.product_id),1)
        self.assertEqual(len(set(r.line_ids.mapped('canonical_identity'))),2)

    def mixed(self):
        r=self.partial();s=r.shipment_id
        b=self.batch(shipment=s,asof='2026-11-02 12:00:00',rows=[(s.amazon_shipment_id,'PART-0','PARTFN-0',9),(s.amazon_shipment_id,'PART-1','PARTFN-1',11)])
        s._observe_status('closed',fields.Datetime.now(),'Synthetic manager observation',True);b.action_apply()
        return s.current_reconciliation_id

    def test_T11_T12_mixed_no_offset(self):
        r=self.mixed();self.assertEqual((r.dispatched_units,r.received_units,r.matched_units,r.shortage_units,r.overage_units),(20,20,19,1,1))
        self.assertEqual(r.classification,'mixed')

    def test_T13_unexpected_subset(self):
        r=self.unexpected();self.assertEqual((r.overage_units,r.unexpected_units),(3,3))

    def test_T14_T15_complete_invariants(self):
        r=self.mixed();self.assertEqual(r.dispatched_units,r.matched_units+r.shortage_units)
        self.assertEqual(r.received_units,r.matched_units+r.overage_units)
        self.assertEqual(r.shortage_units,sum(r.line_ids.mapped('shortage_qty')))

    def test_T16_incomplete_invariants(self):
        r=self.partial();self.assertEqual(r.dispatched_units,r.matched_units+r.shortage_units+r.unreported_units)

    def test_T17_T18_exposure(self):
        r=self.apply();self.assertEqual(r.line_ids.exposure,10);self.assertEqual(r.known_exposure,10)

    def test_T19_currency_rounding(self):
        c=self.company.currency_id
        lines=[engine.compare(1,0,0.335,True,c.round) for _ in range(3)]
        self.assertEqual([x['exposure'] for x in lines],[0.34]*3)
        self.assertEqual(engine.totals(lines,c.round)['known_exposure'],1.02)

    def test_T20_frozen_cost(self):
        r=self.apply();self.product.standard_price=99
        self.assertEqual(r.line_ids.unit_cost,5);self.assertEqual(r.known_exposure,10)
        self.batch(qty=9,asof='2026-11-02 12:00:00').action_apply()
        self.assertEqual(self.s.current_reconciliation_id.known_exposure,5);self.assertEqual(r.known_exposure,10)

    def test_T21_verified_zero(self):
        l=engine.compare(10,0,0,True,self.company.currency_id.round)
        self.assertTrue(l['exposure_available']);self.assertTrue(l['cost_verified']);self.assertEqual(l['exposure'],0)

    def test_T22_missing_cost(self):
        l=engine.compare(10,0,None,False,self.company.currency_id.round)
        self.assertFalse(l['exposure_available']);self.assertEqual(engine.totals([l],self.company.currency_id.round)['exposure_completeness'],'unavailable')

    def test_T23_unverified_cost(self):
        l=engine.compare(10,0,5,False,self.company.currency_id.round);self.assertFalse(l['cost_verified']);self.assertFalse(l['exposure_available'])

    def test_T24_overage_exposure(self):
        r=self.mixed();self.assertEqual(r.known_exposure,5)

    def test_T25_T26_partial_exposure(self):
        r=self.partial();self.assertEqual(r.exposure_completeness,'partial');self.assertEqual(r.line_ids.filtered('unreported').exposure,0)

    def test_T27_currency_reporting(self):
        a=self.apply()
        self.other.currency_id=self.env.ref('base.EUR')
        self.product.with_company(self.other).standard_price=5
        account=self.make_account('Synthetic EUR seller',company=self.other,warehouse=self.other_warehouse)
        mapping=self.make_mapping(self.product,'EUR-SKU',account=account)
        shipment=self.shipment(account=account,warehouse_id=self.other_warehouse.id)
        line=self.line(shipment,10,mapping=mapping);self.pack(line)
        self.approve(shipment);shipment.action_prepare_dispatch();shipment.action_freeze_dispatch()
        profile=self.menv['gt.fba.import.profile'].create({'name':'Synthetic EUR profile','company_id':self.other.id})
        b=self.batch(shipment=shipment,profile=profile,rows=[(shipment.amazon_shipment_id,'EUR-SKU','',8)])
        b.action_apply();r=shipment.current_reconciliation_id
        self.assertNotEqual(a.currency_id,r.currency_id)
        model=self.menv['gt.fba.reconciliation.line']
        with self.assertRaises(UserError):model._read_group([('reconciliation_id','in',(a|r).ids)],[],['exposure:sum'])
        self.assertEqual(model._read_group([('reconciliation_id','=',r.id)],[],['exposure:sum']),[(10,)])
        action=self.env.ref(PREFIX+'action_shortage_analysis');self.assertIn('company_id',action.domain)
        self.assertIn('allowed_company_ids',action.domain)

    def test_T28_provisional(self):
        self.status('receiving');self.assertEqual(self.apply().classification,'provisional')

    def test_T29_closed(self):
        self.assertEqual(self.closed().classification,'shortage')

    def test_T30_unknown_status(self):
        self.s.amazon_status='closed';self.assertEqual(self.apply().classification,'status_verification')

    def test_T31_incomplete_readiness(self):
        r=self.partial()
        with self.assertRaises(UserError):self.review(r)

    def test_T32_cancelled(self):
        self.status('cancelled');r=self.apply();self.assertEqual(r.classification,'manual_investigation')
        with self.assertRaises(UserError):self.review(r)

    def test_T33_fully_matched(self):
        r=self.closed(qty=10);self.assertEqual(r.classification,'matched')
        with self.assertRaises(UserError):self.review(r)

    def test_T34_mixed_classification(self):
        self.assertEqual(self.mixed().classification,'mixed')

    def test_T35_manager_review(self):
        r=self.closed();self.review(r,'reviewed');self.assertEqual(r.readiness,'reviewed')
        self.review(r);self.assertEqual(r.readiness,'ready');self.assertEqual(r.review_id.reviewed_by,self.manager)
        contract=self.s.current_investigation_ready();self.assertEqual(contract['reviewed_reconciliation_id'],r.id)
        self.assertEqual(contract['shortages'][0]['carton_ids'],self.carton.ids)
        self.review(r,'withdrawn');self.assertEqual(r.readiness,'withdrawn')
        with self.assertRaises(UserError):r.investigation_contract()

    def test_T36_operator_review(self):
        r=self.closed()
        with self.assertRaises(AccessError):self.review(r,user=self.operator)
        self.review(r,'note',self.operator);self.assertEqual(r.readiness,'pending')

    def test_T37_T38_superseded_review(self):
        a=self.closed();self.review(a);b=self.apply(qty=9,asof='2026-11-02 12:00:00')
        self.assertEqual(a.readiness,'ready');self.assertEqual(b.readiness,'pending')
        self.assertEqual(a.state,'superseded')
        with self.assertRaises(UserError):self.review(a)
        with self.assertRaises(UserError):a.investigation_contract()

    def test_T39_status_invalidates(self):
        a=self.closed();self.review(a);self.status('receiving');b=self.s.current_reconciliation_id
        self.assertNotEqual(a,b);self.assertEqual(b.readiness,'pending');self.assertEqual(b.classification,'provisional')
        self.assertEqual(a.amazon_status,'closed')
        with self.assertRaises(UserError):a.investigation_contract()

    def test_T40_missing_cost_blocks(self):
        # Simulate inconsistent legacy approval only; never silently repair frozen facts.
        self.env.cr.execute('UPDATE gt_fba_shipment_line SET cost_approved=false WHERE id=%s',[self.dispatch.id])
        self.dispatch.invalidate_recordset()
        r=self.closed();self.assertFalse(r.cost_complete);self.assertEqual(r.exposure_completeness,'unavailable')
        with self.assertRaises(UserError):self.review(r)

    def test_T41_initial_creation(self):
        r=self.apply();self.assertEqual(r.version,1);self.assertEqual(r.receipt_version,1);self.assertEqual(r.dispatch_fingerprint,self.s.fingerprint)

    def test_T42_T43_version_history(self):
        a=self.apply();before=a.line_ids.read(['received_qty','shortage_qty','exposure','unit_cost'])
        b=self.apply(qty=9,asof='2026-11-02 12:00:00');self.assertEqual(b.version,2);self.assertEqual(b.previous_id,a)
        self.assertEqual(before,a.line_ids.read(['received_qty','shortage_qty','exposure','unit_cost']))

    def test_T44_idempotent(self):
        a=self.apply();self.s.action_reconcile_current_receipt();self.assertEqual(a,self.s.current_reconciliation_id);self.assertEqual(len(self.s.reconciliation_ids),1)

    def test_T45_identical_new_observation(self):
        a=self.apply();b=self.apply(asof='2026-11-02 12:00:00');self.assertNotEqual(a.fingerprint,b.fingerprint)
        self.assertEqual(a.known_exposure,b.known_exposure);self.assertNotEqual(a.receipt_id,b.receipt_id)

    def test_T46_older_cannot_replace(self):
        a=self.apply(asof='2026-11-02 12:00:00');b=self.batch(asof='2026-11-01 12:00:00')
        with self.assertRaises(UserError):b.action_apply()
        self.assertEqual(self.s.current_reconciliation_id,a)

    def test_T47_T48_atomic_failure(self):
        a=self.apply();b=self.batch(qty=9,asof='2026-11-02 12:00:00')
        with patch.object(type(self.s),'_set_reconciliation_pointers',side_effect=UserError('Injected failure after calculated records created')):
            with self.assertRaises(UserError):b.action_apply()
        self.assertEqual(self.s.effective_receipt_id,a.receipt_id);self.assertEqual(self.s.current_reconciliation_id,a)
        self.assertEqual(a.state,'current');self.assertEqual(a.receipt_id.state,'applied');self.assertEqual(b.state,'ready')
        self.assertEqual(len(self.s.reconciliation_ids),1)

    def test_T51_one_current(self):
        self.apply();self.apply(qty=9,asof='2026-11-02 12:00:00')
        self.assertEqual(len(self.s.reconciliation_ids.filtered(lambda r:r.state=='current')),1)

    def test_T52_unknown_comparison(self):
        b=self.partial();s=b.shipment_id
        a=self.batch(shipment=s,asof='2026-11-02 12:00:00',rows=[(s.amazon_shipment_id,'PART-1','PARTFN-1',9)],coverage='partial')
        a.action_apply();result=s.current_reconciliation_id.comparison(b.id)
        self.assertTrue(all(x['shortage_change'] is None for x in result['rows']))
        self.assertEqual(s.latest_complete_reconciliation_id.id,False)

    def test_T53_operator_reconcile(self):
        self.apply();action=self.s.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).action_reconcile_current_receipt();self.assertEqual(action['res_id'],self.s.current_reconciliation_id.id)

    def test_T54_manager_access(self):
        r=self.closed();self.review(r);self.assertTrue(r.with_user(self.manager).read(['review_id']))

    def test_T55_auditor(self):
        r=self.apply();self.assertEqual(r.with_user(self.auditor).shortage_units,2)
        with self.assertRaises(AccessError):self.s.with_user(self.auditor).action_reconcile_current_receipt()
        with self.assertRaises(AccessError):r.with_user(self.auditor).action_review()

    def test_T56_create_forbidden(self):
        for model in ('gt.fba.reconciliation','gt.fba.reconciliation.line','gt.fba.status.observation','gt.fba.investigation.review'):
            with self.assertRaises(AccessError):self.menv[model].create({'company_id':self.company.id})

    def test_T57_T58_immutable(self):
        r=self.apply()
        for record,vals in ((r,{'shortage_units':999}),(r.line_ids,{'received_qty':999}),(r.line_ids,{'unit_cost':999}),(r,{'known_exposure':999})):
            with self.assertRaises(AccessError):record.write(vals)

    def test_T59_no_deletion(self):
        r=self.apply()
        for record in (r,r.line_ids,r.receipt_id):
            with self.assertRaises(AccessError):record.unlink()

    def test_T60_forged_review(self):
        r=self.closed()
        with self.assertRaises(AccessError):r.write({'readiness':'ready'})
        with self.assertRaises(AccessError):r.write({'review_id':1})
        with self.assertRaises(AccessError):self.s.write({'status_observation_id':1})

    def test_T61_T62_company_isolation(self):
        r=self.apply()
        for record in (r,r.line_ids):
            with self.assertRaises(AccessError):self.foreign(record).read(['company_id'])
        self.status();obs=self.s.status_observation_id
        with self.assertRaises(AccessError):self.foreign(obs).read(['status'])

    def test_T63_reporting_isolation(self):
        r=self.apply();model=self.foreign(r.line_ids)
        self.assertEqual(model._read_group([('id','in',r.line_ids.ids)],[],['shortage_qty:sum']),[(0,)])

    def test_T64_context_bypass(self):
        r=self.apply()
        with self.assertRaises(AccessError):r.with_context(fba_internal=True,skip_validation=True).write({'shortage_units':999})
        with self.assertRaises(AccessError):self.s.with_user(self.auditor).with_context(fba_internal=True).action_reconcile_current_receipt()
        with self.assertRaises(AccessError):self.menv['gt.fba.reconciliation'].with_context(default_state='current').create({})

    def test_T73_T74_T75_T76_T77_T78_no_source_mutation(self):
        snapshot=self.s.snapshot;fp=self.s.fingerprint;qty=self.content.quantity
        stock={m:self.env[m].search([]).read(['id','quantity']) for m in ('stock.move','stock.move.line','stock.quant')}
        accounts=self.env['account.move'].search_count([]) if 'account.move' in self.env else None
        b=self.batch();attachment=b.attachment_id;checksum=b.raw_checksum;b.action_apply()
        self.assertEqual((self.s.snapshot,self.s.fingerprint,self.content.quantity),(snapshot,fp,qty))
        self.assertEqual(self.dispatch.actual_qty,10)
        self.assertEqual(b.attachment_id,attachment);self.assertEqual(b.raw_checksum,checksum);b._source()
        self.assertEqual(stock,{m:self.env[m].search([]).read(['id','quantity']) for m in stock})
        if accounts is not None:self.assertEqual(accounts,self.env['account.move'].search_count([]))
        self.assertFalse(self.env['gt.fba.claim'].search([('shipment_id','=',self.s.id)]))
        self.assertFalse(self.env['gt.fba.recovery'].search([('shipment_id', '=', self.s.id)]))

    def test_T79_current_report_default(self):
        a=self.apply();b=self.apply(qty=9,asof='2026-11-02 12:00:00')
        self.assertEqual(self.menv['gt.fba.reconciliation.line']._read_group([('shipment_id','=',self.s.id),('state','=','current')],[],['shortage_qty:sum']),[(1,)])
        self.assertIn('search_default_current',self.env.ref(PREFIX+'action_shortage_analysis').context)

    def test_T80_views_actions(self):
        for name in ('reconciliation_form','reconciliation_line_form','reconciliation_shipment_form','shortage_analysis_pivot','shortage_analysis_graph','investigation_wizard_form','status_wizard_form','comparison_wizard_form'):
            v=self.env.ref(PREFIX+name);self.menv[v.model].get_view(v.id,v.type)
        for name in ('action_reconciliations','action_shortage_review','action_shortage_analysis','menu_reconciliations','menu_shortage_review','menu_shortage_analysis'):
            self.assertTrue(self.env.ref(PREFIX+name).exists())

    def test_unprocessed_source_blocks_readiness(self):
        r=self.closed();self.batch(qty=9,asof='2026-11-02 12:00:00')
        with self.assertRaises(UserError):self.review(r)

    def test_full_omission_is_incomplete(self):
        r=self.partial();s=r.shipment_id
        b=self.batch(shipment=s,rows=[(s.amazon_shipment_id,'PART-0','PARTFN-0',9)],asof='2026-11-02 12:00:00',coverage='full')
        b.action_apply();self.assertEqual(s.current_reconciliation_id.coverage_status,'incomplete')
        self.assertNotEqual(s.current_reconciliation_id.classification,'matched')
    def test_legacy_missing_cost_is_unknown(self):
        # Explicit synthetic DB inconsistency to exercise historical compatibility.
        import json
        snapshot=dict(self.s.snapshot)
        snapshot['lines']=[dict(l,unit_cost=None) for l in snapshot['lines']]
        self.env.cr.execute('UPDATE gt_fba_shipment SET snapshot=%s, fingerprint=%s WHERE id=%s',
                            [json.dumps(snapshot),self.s._digest(snapshot),self.s.id])
        self.s.invalidate_recordset()
        r=self.closed()
        self.assertFalse(r.line_ids.cost_available);self.assertFalse(r.line_ids.exposure_available)
        self.assertFalse(r.cost_complete);self.assertEqual(r.exposure_completeness,'unavailable')
        with self.assertRaises(UserError):self.review(r)

    def test_status_and_review_history_company_rules(self):
        r=self.closed();self.review(r)
        for record in (r.review_ids,self.s.status_observation_id):
            with self.assertRaises(AccessError):self.foreign(record).read(['company_id'])

    def test_status_wizard_is_manager_only(self):
        r=self.apply()
        with self.assertRaises(AccessError):self.s.with_user(self.operator).action_verify_amazon_status()
        w=self.menv['gt.fba.status.wizard'].create({'shipment_id':self.s.id,'company_id':self.company.id,
            'status':'closed','provenance':'Synthetic verified manager provenance'})
        w.action_verify();self.assertNotEqual(r,self.s.current_reconciliation_id)
        self.assertEqual(self.s.current_reconciliation_id.classification,'shortage')

    def test_explicit_distinct_fnsku_cannot_merge(self):
        self.make_mapping(self.product,'DISTINCT','DISTINCT-FN')
        b=self.batch(rows=[self.row(sku='DISTINCT',fnsku='DISTINCT-FN')])
        with self.assertRaises(ValidationError):
            self.menv['gt.fba.import.resolution'].create({'line_id':b.line_ids.id,'company_id':self.company.id,
                'product_id':self.product.id,'shipment_line_id':self.dispatch.id,'reason':'Attempt to merge separate identity'})
    def test_zero_denominators_and_invalid_cost(self):
        result=engine.totals([],self.company.currency_id.round)
        for field in ('dispatch_unit_coverage_pct','sku_coverage_pct','matched_dispatch_pct','known_shortage_pct','sku_matching_pct'):
            self.assertEqual(result[field],0)
        for value in (-1,float('nan'),float('inf')):
            with self.assertRaises(ValueError):engine.compare(10,8,value,True,self.company.currency_id.round)
