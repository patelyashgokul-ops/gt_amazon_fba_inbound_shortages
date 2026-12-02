"""Real PostgreSQL transactions, not test-cursor savepoints or lock mocks."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
import logging

from odoo import Command, api, fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user
from psycopg2 import IntegrityError
from psycopg2.errors import SerializationFailure

from .common import PREFIX


@tagged('post_install', '-at_install', 'fba_concurrency')
class TestRealConcurrency(TransactionCase):
    def _fixtures(self, stock=False, draft=False):
        # Registry.cursor is replaced with TestCursor by TransactionCase. The verified
        # registry database connection opens independent real PostgreSQL transactions.
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,1,{'tracking_disable':True,'no_reset_password':True})
            company=env.company
            wh=env['stock.warehouse'].search([('company_id','=',company.id)],limit=1)
            key=uuid4().hex[:12]
            user=new_test_user(env,login='fba_race_'+key,groups=PREFIX+'group_manager',company_id=company.id)
            env=env(user=user)
            a=env['gt.fba.account'].create({'name':'Race '+key,'seller_identifier':key,'marketplace_identifier':'RACE-US','country_id':env.ref('base.us').id,'company_id':company.id,'currency_id':company.currency_id.id,'dispatch_type_id':wh.out_type_id.id,'dispatch_location_id':env.ref('stock.stock_location_customers').id})
            product=env(user=1)['product.product'].create({'name':'Synthetic race '+key,'uom_id':env.ref('uom.product_uom_unit').id,'standard_price':5})
            mapping=env['gt.fba.sku.map'].create({'company_id':company.id,'account_id':a.id,'product_id':product.id,'merchant_sku':key})
            def shipment(suffix):
                return env['gt.fba.shipment'].create({'amazon_shipment_id':'RACE-'+key+suffix,'company_id':company.id,'account_id':a.id,'warehouse_id':wh.id,'source_mode':'stock' if stock else 'external','source_explanation':'Synthetic independent transaction test','external_reference':'RACE-EXT','evidence_reference':'TEST-PRIVATE','dispatch_date':fields.Date.today()})
            s=shipment('A')
            if stock:
                other=shipment('B')
                admin=env(user=1)
                p=admin['stock.picking'].create({'picking_type_id':wh.out_type_id.id,'location_id':wh.lot_stock_id.id,'location_dest_id':a.dispatch_location_id.id})
                m=admin['stock.move'].create({'product_id':product.id,'product_uom_qty':10,'uom_id':product.uom_id.id,'picking_id':p.id,'location_id':p.location_id.id,'location_dest_id':p.location_dest_id.id,'company_id':company.id})
                m._action_confirm();m.quantity=10;m.picked=True;m._action_done(cancel_backorder=True)
                result={'shipment':s.id,'other':other.id,'picking':p.id}
            else:
                l=env['gt.fba.shipment.line'].create({'shipment_id':s.id,'company_id':company.id,'mapping_id':mapping.id,'actual_qty':10,'cost_review_note':'Manager reviewed synthetic standard cost estimate'})
                l.action_approve_cost()
                c=env['gt.fba.carton'].create({'shipment_id':s.id,'company_id':company.id,'identifier':'RACE-CARTON'})
                cl=env['gt.fba.carton.line'].create({'carton_id':c.id,'shipment_line_id':l.id,'company_id':company.id,'quantity':10})
                s.external_review_note='Manager reviewed synthetic provenance';s.action_review_external()
                if not draft:s.action_prepare_dispatch()
                result={'shipment':s.id,'carton':c.id,'content':cl.id,'line':l.id,'mapping':mapping.id,'account':a.id,'warehouse':wh.id}
            result.update(user=user.id,company=company.id)
            cr.commit()
        return result

    def _race(self, fixture, operations):
        barrier=Barrier(2,timeout=20)
        def worker(operation):
            with self.registry._db.cursor() as cr:
                cr.execute('SET LOCAL lock_timeout TO \'15s\'')
                cr.execute('SELECT pg_backend_pid()');pid=cr.fetchone()[0]
                env=api.Environment(cr,fixture['user'],{'allowed_company_ids':[fixture['company']],'tracking_disable':True})
                barrier.wait()
                retries=0
                while True:
                    try:
                        operation(env)
                        cr.commit()
                        return ('committed',pid,retries)
                    except SerializationFailure:
                        cr.rollback();retries+=1
                        if retries>=3:raise
                    except (IntegrityError,UserError) as e:
                        cr.rollback()
                        return (type(e).__name__,pid,retries)
        with self.registry_test_mode(), ThreadPoolExecutor(max_workers=2) as pool:
            tasks=[pool.submit(worker,op) for op in operations]
            result=[t.result(timeout=45) for t in tasks]
        self.assertNotEqual(result[0][1],result[1][1], 'Workers must use separate PostgreSQL sessions')
        logging.getLogger(__name__).info('REAL TRANSACTION RACE %s: outcome, PostgreSQL backend PID, serialization retries = %s',self._testMethodName,result)
        return result

    def test_T36_concurrent_transfer_allocation(self):
        f=self._fixtures(stock=True)
        def allocate(sid):
            return lambda env:env['gt.fba.dispatch.source'].create({'shipment_id':sid,'company_id':f['company'],'picking_id':f['picking']})
        result=self._race(f,[allocate(f['shipment']),allocate(f['other'])])
        self.assertEqual(sum(r[0]=='committed' for r in result),1,result)
        self.assertEqual(sum(r[0]=='UniqueViolation' for r in result),1,result)
        with self.registry._db.cursor() as cr:
            cr.execute('SELECT count(*) FROM gt_fba_dispatch_source WHERE picking_id=%s AND active_allocation',[f['picking']]);self.assertEqual(cr.fetchone()[0],1)

    def test_T36_concurrent_idempotent_freeze(self):
        f=self._fixtures()
        freeze=lambda env:env['gt.fba.shipment'].browse(f['shipment']).action_freeze_dispatch()
        result=self._race(f,[freeze,freeze])
        self.assertEqual([r[0] for r in result],['committed','committed'])
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']]})
            s=env['gt.fba.shipment'].browse(f['shipment'])
            self.assertEqual(s.state,'frozen');self.assertEqual(s.fingerprint,s._digest(s.snapshot));self.assertEqual(len(s.snapshot['cartons']),1)

    def test_T36_freeze_races_carton_mutation(self):
        f=self._fixtures()
        # A prepared shipment is already protected; both lock orderings must
        # preserve its complete carton snapshot while rejecting the edit.
        result=self._race(f,[lambda env:env['gt.fba.shipment'].browse(f['shipment']).action_freeze_dispatch(),lambda env:env['gt.fba.carton.line'].browse(f['content']).write({'quantity':9})])
        self.assertEqual(result[0][0],'committed');self.assertEqual(result[1][0],'UserError')

    def test_concurrent_carton_overpacking(self):
        f=self._fixtures(draft=True)
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']]})
            env['gt.fba.carton.line'].browse(f['content']).unlink()
            second=env['gt.fba.carton'].create({'shipment_id':f['shipment'],'company_id':f['company'],'identifier':'RACE-SECOND'})
            f['second_carton']=second.id
            cr.commit()
        def pack(cid):
            return lambda env:env['gt.fba.carton.line'].create({'carton_id':cid,'shipment_line_id':f['line'],'company_id':f['company'],'quantity':6})
        result=self._race(f,[pack(f['carton']),pack(f['second_carton'])])
        self.assertEqual(sum(x[0]=='committed' for x in result),1,result)
        self.assertIn('ValidationError',[x[0] for x in result])
        with self.registry._db.cursor() as cr:
            cr.execute('SELECT sum(quantity) FROM gt_fba_carton_line WHERE shipment_line_id=%s',[f['line']]);self.assertEqual(cr.fetchone()[0],6)

    def test_concurrent_mapping_identity_and_new_line(self):
        f=self._fixtures(draft=True)
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']]})
            mapping=env['gt.fba.sku.map'].browse(f['mapping'])
            new=env['gt.fba.sku.map'].create({'company_id':f['company'],'account_id':f['account'],'product_id':mapping.product_id.id,'merchant_sku':'RACE-NEW-'+uuid4().hex[:8]})
            f['new_mapping']=new.id
            cr.commit()
        def add(env):
            env['gt.fba.shipment.line'].create({'shipment_id':f['shipment'],'company_id':f['company'],'mapping_id':f['new_mapping'],'actual_qty':1})
        def rename(env):
            env['gt.fba.sku.map'].browse(f['new_mapping']).write({'merchant_sku':'RENAMED-'+str(f['new_mapping'])})
        result=self._race(f,[add,rename])
        self.assertEqual(result[0][0],'committed')
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']]})
            line=env['gt.fba.shipment.line'].search([('mapping_id','=',f['new_mapping'])])
            self.assertEqual(line.merchant_sku,line.mapping_id.merchant_sku)
