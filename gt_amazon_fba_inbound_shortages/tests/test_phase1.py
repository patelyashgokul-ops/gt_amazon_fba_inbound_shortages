import ast
from pathlib import Path

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from psycopg2 import IntegrityError

from .common import FbaCase, PREFIX


@tagged('post_install', '-at_install', 'fba_phase1')
class TestPhase1(FbaCase):
    def test_T01_installation(self):
        module=self.env['ir.module.module'].search([('name','=','gt_amazon_fba_inbound_shortages')])
        self.assertEqual(module.state,'installed')
        for name in ['gt.fba.account','gt.fba.sku.map','gt.fba.shipment','gt.fba.shipment.line','gt.fba.carton','gt.fba.carton.line','gt.fba.dispatch.source']:
            self.assertIn(name,self.env)

    def test_T02_dependencies(self):
        manifest=ast.literal_eval((Path(__file__).parents[1]/'__manifest__.py').read_text())
        self.assertEqual(set(manifest['depends']),{'stock','mail'})
        self.assertEqual(manifest['license'],'OPL-1')
        self.assertIn('mailto:',manifest['live_test_url'])

    def test_T03_account_unique(self):
        with self.assertRaises(IntegrityError),self.cr.savepoint():self.make_account('Seller 00001')

    def test_T04_shipment_unique(self):
        a=self.shipment()
        with self.assertRaises(IntegrityError),self.cr.savepoint():self.shipment(amazon_shipment_id=a.amazon_shipment_id)

    def test_T05_seller_scoped_sku(self):
        account=self.make_account()
        mapping=self.make_mapping(self.product,self.mapping.merchant_sku,self.mapping.fnsku,account)
        self.assertNotEqual(mapping,self.mapping)
        self.assertEqual(self.menv['gt.fba.sku.map'].lookup_exact(account,mapping.merchant_sku,mapping.fnsku),mapping)

    def test_T06_mapping_conflicts(self):
        with self.assertRaises(IntegrityError),self.cr.savepoint():self.make_mapping(self.product,self.mapping.merchant_sku,'OTHER')
        with self.assertRaises(IntegrityError),self.cr.savepoint():self.make_mapping(self.product,'OTHER',self.mapping.fnsku)
        with self.assertRaises(ValidationError):self.menv['gt.fba.sku.map'].lookup_exact(self.account,'000SKU-A','wrong')

    def test_T07_exact_identifiers(self):
        m=self.make_mapping(self.product,'  000AbC  ','  00000123  ')
        self.assertEqual(m.merchant_sku,'000AbC');self.assertEqual(m.fnsku,'00000123')
        with self.assertRaises(ValidationError):m.lookup_exact(self.account,'000abc')

    def test_T08_cross_company_account(self):
        account=self.make_account('Other',self.other,self.other_warehouse)
        with self.assertRaises((ValidationError,UserError)),self.cr.savepoint():self.shipment(account=account,company_id=self.company.id)

    def test_T09_cross_company_product(self):
        p=self.env['product.product'].create({'name':'Other restricted product','company_id':self.other.id})
        with self.assertRaises((ValidationError,UserError)),self.cr.savepoint():self.make_mapping(p,'BAD')
        self.assertFalse(self.mapping.product_id.company_id)

    def test_T10_draft(self):
        shipment=self.shipment();self.assertEqual(shipment.state,'draft');self.assertTrue(shipment.name.startswith(str(self.company.id)+'/FBA/'))

    def test_T11_completed_selection(self):
        p=self.transfer();s=self.shipment('stock');self.allocate(s,p);s.action_generate_lines();self.assertEqual(s.line_ids.actual_qty,10)

    def test_T12_incomplete_cancelled(self):
        p=self.transfer(completed=False);s=self.shipment('stock')
        with self.assertRaises(ValidationError),self.cr.savepoint():self.allocate(s,p)
        p.action_cancel()
        with self.assertRaises(ValidationError),self.cr.savepoint():self.allocate(s,p)

    def test_T13_duplicate_allocation(self):
        p=self.transfer();s=self.shipment('stock');self.allocate(s,p)
        with self.assertRaises(IntegrityError),self.cr.savepoint():self.allocate(self.shipment('stock'),p)
        s.action_cancel();other=self.shipment('stock');self.assertTrue(self.allocate(other,p))

    def test_T14_done_not_demand(self):
        p=self.transfer(done=7,demand=100);s=self.shipment('stock');self.allocate(s,p);s.action_generate_lines();self.assertEqual(s.dispatched_units,7)

    def test_T15_conversion(self):
        dozen=self.env.ref('uom.product_uom_dozen');p=self.transfer(done=2,demand=2,unit=dozen);s=self.shipment('stock');self.allocate(s,p);s.action_generate_lines();self.assertEqual(s.dispatched_units,24)

    def test_T16_fractional(self):
        p=self.transfer(done=1.5,demand=1.5);s=self.shipment('stock');self.allocate(s,p)
        with self.assertRaises(ValidationError):s.action_generate_lines()
        with self.assertRaises((ValidationError,IntegrityError)),self.cr.savepoint():self.line(self.shipment(),1.5)

    def test_T17_chain_boundary(self):
        p=self.transfer(picking_type=self.warehouse.int_type_id,destination=self.warehouse.wh_output_stock_loc_id)
        with self.assertRaises(ValidationError),self.cr.savepoint():self.allocate(self.shipment('stock'),p)

    def test_T18_carton_unique(self):
        s=self.shipment();l=self.line(s);self.pack(l,5)
        with self.assertRaises(IntegrityError),self.cr.savepoint():self.pack(l,5)

    def test_T19_invalid_quantity(self):
        l=self.line(self.shipment())
        for qty in [0,-1,1.5]:
            with self.assertRaises((ValidationError,IntegrityError)),self.cr.savepoint():self.pack(l,qty)

    def test_T20_overpacking(self):
        l=self.line(self.shipment())
        with self.assertRaises(ValidationError),self.cr.savepoint():self.pack(l,11)
        self.pack(l,6)
        with self.assertRaises(ValidationError),self.cr.savepoint():self.pack(l,5,'CTN-002')

    def test_T21_underpacking(self):
        s=self.shipment();l=self.line(s);self.pack(l,9);self.approve(s);s.action_prepare_dispatch()
        with self.assertRaises(ValidationError):s.action_freeze_dispatch()
        self.assertEqual(s.state,'prepared');self.assertFalse(s.snapshot)

    def test_T22_unrelated_content(self):
        l=self.line(self.shipment());c,_=self.pack(l,1);other=self.line(self.shipment())
        with self.assertRaises(ValidationError),self.cr.savepoint():self.menv['gt.fba.carton.line'].create({'carton_id':c.id,'shipment_line_id':other.id,'company_id':self.company.id,'quantity':1})

    def test_T23_missing_mapping(self):
        self.mapping.active=False;p=self.transfer();s=self.shipment('stock');self.allocate(s,p)
        with self.assertRaises(ValidationError):s.action_generate_lines()
        self.assertFalse(s.line_ids)

    def test_T24_unverified_cost(self):
        s=self.shipment();l=self.line(s);self.pack(l);s.external_review_note='Checked';s.action_review_external();s.action_prepare_dispatch()
        with self.assertRaises(ValidationError):s.action_freeze_dispatch()
        self.product.standard_price=0
        with self.assertRaises(ValidationError),self.cr.savepoint():
            l.cost_review_note='Cannot use absent standard cost';l.action_approve_cost()

    def test_T25_manager_freeze(self):
        s,l,c,cl=self.ready();s.action_freeze_dispatch();self.assertEqual(s.state,'frozen');self.assertEqual(s.snapshot['total_units'],10);self.assertEqual(s.snapshot['total_cost'],50);self.assertEqual(s.fingerprint,s._digest(s.snapshot))

    def test_T26_operator_cannot_freeze(self):
        s,*_=self.ready()
        with self.assertRaises(AccessError):s.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).action_freeze_dispatch()

    def test_T27_auditor_read_only(self):
        s,l,c,cl=self.ready()
        for record in [s,l,c,cl,self.account,self.mapping,s.source_ids]:
            if not record:continue
            r=record.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id])
            r.check_access('read')
            with self.assertRaises(AccessError):r.write({'company_id':self.company.id})
            with self.assertRaises(AccessError):r.unlink()
        with self.assertRaises(AccessError):s.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]).action_prepare_dispatch()

    def test_T28_invalid_transitions(self):
        s=self.shipment()
        with self.assertRaises(UserError):s.action_freeze_dispatch()
        s.action_cancel()
        with self.assertRaises(UserError):s.action_prepare_dispatch()
        with self.assertRaises(UserError):s.action_cancel()

    def test_T29_protected_state(self):
        s=self.shipment()
        for ctx in [{},{'fba_internal':True,'skip_security':True}]:
            with self.assertRaises(AccessError):s.with_context(**ctx).write({'state':'frozen'})
        with self.assertRaises(AccessError):self.shipment(state='frozen')

    def test_T30_frozen_line(self):
        s,l,*_=self.ready();s.action_freeze_dispatch()
        with self.assertRaises(UserError):l.write({'actual_qty':9})
        with self.assertRaises(AccessError):l.write({'frozen_unit_cost':1})

    def test_T31_frozen_cartons(self):
        s,l,c,cl=self.ready();s.action_freeze_dispatch()
        with self.assertRaises(UserError):cl.write({'quantity':9})
        with self.assertRaises(UserError):c.write({'identifier':'NEW'})
        with self.assertRaises((UserError,AccessError)):self.pack(l,1,'NEW')

    def test_T32_frozen_deletion(self):
        s,l,c,cl=self.ready();s.action_freeze_dispatch()
        for r in [s,l,c,cl]:
            with self.assertRaises(UserError):r.unlink()
        with self.assertRaises(UserError):s.action_cancel()
        with self.assertRaises(IntegrityError),self.cr.savepoint():self.mapping.unlink()

    def test_T33_cost_preserved(self):
        s,l,*_=self.ready();s.action_freeze_dispatch();before=s.snapshot;self.product.standard_price=999
        self.assertEqual(l.frozen_unit_cost,5);self.assertEqual(s.snapshot,before);self.assertEqual(s.dispatch_cost,50)

    def test_T34_idempotent_freeze(self):
        s,*_=self.ready();s.action_freeze_dispatch();digest=s.fingerprint;date=s.freeze_date;s.action_freeze_dispatch();self.assertEqual(s.fingerprint,digest);self.assertEqual(s.freeze_date,date)

    def test_T35_failed_freeze_atomic(self):
        s=self.shipment();l=self.line(s);self.pack(l,1);self.approve(s);s.action_prepare_dispatch()
        with self.assertRaises(ValidationError):s.action_freeze_dispatch()
        self.assertFalse(s.snapshot);self.assertFalse(s.fingerprint);self.assertFalse(s.freeze_user_id);self.assertEqual(s.state,'prepared')

    def test_T36_database_concurrency_primitives(self):
        # Real independent-transaction races are additionally run by .test/concurrency.py.
        self.cr.execute("SELECT indexdef FROM pg_indexes WHERE tablename='gt_fba_dispatch_source' AND indexname LIKE '%exclusive%'")
        definition=self.cr.fetchone()[0];self.assertIn('UNIQUE',definition);self.assertIn('WHERE active_allocation',definition)

    def test_T37_company_record_rules(self):
        a=self.make_account('Other',self.other,self.other_warehouse)
        a=a.with_user(self.operator).with_context(allowed_company_ids=[self.company.id])
        with self.assertRaises(AccessError):a.read(['name'])
        self.assertFalse(a.search([('id','=',a.id)]))
        with self.assertRaises(AccessError):self.shipment().with_user(self.operator).with_context(allowed_company_ids=[self.other.id]).read(['name'])

    def test_T38_cross_company_child(self):
        l=self.line(self.shipment())
        with self.assertRaises((ValidationError,UserError)),self.cr.savepoint():self.menv['gt.fba.carton'].create({'shipment_id':l.shipment_id.id,'company_id':self.other.id,'identifier':'BAD'})
        with self.assertRaises((ValidationError,UserError)),self.cr.savepoint():self.line(l.shipment_id,company_id=self.other.id,mapping=self.make_mapping(self.product,'OTHER'))

    def test_T39_external_provenance(self):
        s=self.shipment(evidence_reference=False);self.line(s)
        with self.assertRaises(ValidationError):s.action_prepare_dispatch()
        s.evidence_reference='PRIVATE REF';s.action_prepare_dispatch()
        with self.assertRaises(ValidationError):s.action_freeze_dispatch()

    def test_T40_stock_unchanged(self):
        p=self.transfer(done=7,demand=100);s=self.shipment('stock');self.allocate(s,p);s.action_generate_lines();self.pack(s.line_ids);self.approve(s)
        before=[(ml.id,ml.quantity,ml.state,ml.location_id.id,ml.location_dest_id.id) for ml in p.move_line_ids]
        quants=self.env['stock.quant'].search([('product_id','=',self.product.id)]);quant_before=quants.read(['quantity','reserved_quantity'])
        s.action_prepare_dispatch();s.action_freeze_dispatch();s.amazon_status='closed'
        self.assertEqual(before,[(ml.id,ml.quantity,ml.state,ml.location_id.id,ml.location_dest_id.id) for ml in p.move_line_ids]);self.assertEqual(quant_before,quants.read(['quantity','reserved_quantity']))

    def test_T41_synthetic_demo_totals(self):
        s=self.shipment();lines=[]
        for i,(qty,cost) in enumerate([(200,5),(150,8),(150,12)]):
            p=self.env['product.product'].create({'name':'Synthetic '+str(i),'standard_price':cost,'uom_id':self.unit.id})
            lines.append(self.line(s,qty,self.make_mapping(p,'DEMO-'+str(i))))
        for num,contents in [(1,[(0,100),(1,50)]),(2,[(0,100),(1,50)]),(3,[(1,50),(2,50)]),(4,[(2,100)])]:
            carton=self.menv['gt.fba.carton'].create({'shipment_id':s.id,'company_id':self.company.id,'identifier':'Carton %03d'%num,'packed_by_id':self.manager.id})
            for ix,qty in contents:self.menv['gt.fba.carton.line'].create({'carton_id':carton.id,'company_id':self.company.id,'shipment_line_id':lines[ix].id,'quantity':qty})
        self.assertEqual(s.dispatched_units,500);self.assertEqual(s.dispatch_cost,4000);self.assertEqual(sum(s.carton_ids.mapped('packed_units')),500)

    def test_T42_views_actions_menus(self):
        for key in ['shipment_list','shipment_form','shipment_search','carton_form','account_form','sku_map_form']:
            view=self.env.ref(PREFIX+key);self.assertTrue(view.arch_db);view._check_xml()
        for key in ['shipments','cartons','accounts','mappings']:
            self.assertTrue(self.env.ref(PREFIX+'action_'+key).res_model);self.assertTrue(self.env.ref(PREFIX+'menu_'+key).action)

    def test_planning_review_and_zero_alternative(self):
        s=self.shipment();l=self.line(s,planned_provided=True,planned_qty=12);self.pack(l)
        l.write({'cost_review_note':'Supplier credit verifies a genuinely zero acquisition cost; reference Z-001','use_alternative_cost':True,'proposed_unit_cost':0});l.action_approve_cost()
        s.external_review_note='Reviewed';s.action_review_external();s.action_prepare_dispatch()
        with self.assertRaises(ValidationError):s.action_freeze_dispatch()
        s.planning_review_note='Reviewed planned 12 versus actual 10';s.action_review_planning();s.action_freeze_dispatch();self.assertEqual(s.dispatch_cost,0)

    def test_private_attachments(self):
        s=self.shipment();model=self.menv['ir.attachment']
        vals={'name':'private evidence','res_model':s._name,'res_id':s.id,'raw':b'test'}
        a=model.create(vals)
        for update in [{'public':True},{'access_token':'share'},{'res_id':self.shipment().id}]:
            with self.assertRaises(AccessError):a.write(update)
        with self.assertRaises(AccessError):model.create(dict(vals,public=True))
        public=model.create({'name':'Public file','raw':b'test','public':True})
        with self.assertRaises(AccessError):public.write({'res_model':s._name,'res_id':s.id})
        with self.assertRaises(AccessError):a.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]).write({'name':'changed'})

    def test_identity_archive_history(self):
        s=self.shipment();l=self.line(s)
        with self.assertRaises(UserError):self.account.write({'seller_identifier':'NEW'})
        with self.assertRaises(UserError):self.mapping.write({'fnsku':'NEW'})
        self.mapping.active=False;self.assertEqual(l.fnsku,'000FNSKU-A')

    def test_operator_draft_work_and_configuration_denied(self):
        s=self.shipment();operator_s=s.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]);operator_s.write({'notes':'Operator draft note'})
        with self.assertRaises(AccessError):self.account.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).write({'notes':'Forbidden'})
        with self.assertRaises(AccessError):operator_s.action_cancel()

    def test_external_review_cannot_be_forged_or_reused(self):
        s=self.shipment();self.line(s);self.approve(s)
        with self.assertRaises(AccessError):s.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).write({'external_review_note':'Forged'})
        self.pack(s.line_ids);s.write({'external_reference':'CHANGED'})
        s.action_prepare_dispatch()
        with self.assertRaises(ValidationError):s.action_freeze_dispatch()
        s.action_review_external();s.action_freeze_dispatch()

    def test_shared_products_and_separate_fnsku(self):
        mapping=self.make_mapping(self.product,'OTHER-SKU','OTHER-FNSKU')
        s=self.shipment();a=self.line(s,5);b=self.line(s,5,mapping)
        self.assertEqual(len(s.line_ids),2)
        self.assertNotEqual(a.fnsku,b.fnsku)
        self.make_mapping(self.product,'NO-FNSKU-1')
        self.make_mapping(self.product,'NO-FNSKU-2')
        stock=self.shipment('stock');self.allocate(stock,self.transfer())
        with self.assertRaises(ValidationError):stock.action_generate_lines()

    def test_all_custom_children_hidden_in_other_company(self):
        a=self.make_account('Other hidden account',self.other,self.other_warehouse)
        mapping=self.make_mapping(self.product,'HIDDEN',account=a)
        s=self.shipment(account=a,warehouse_id=self.other_warehouse.id)
        line=self.line(s,mapping=mapping);carton,content=self.pack(line)
        for record in [a,mapping,s,line,carton,content]:
            r=record.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id])
            with self.assertRaises(AccessError):r.read(['company_id'])
            self.assertFalse(r.search([('id','=',r.id)]))

    def test_multiple_completed_sources_and_return_rejection(self):
        s=self.shipment('stock');self.allocate(s,self.transfer(done=3));self.allocate(s,self.transfer(done=7));s.action_generate_lines()
        self.assertEqual(s.dispatched_units,10);self.assertEqual(len(s.line_ids.move_line_ids),2)
        returned=self.transfer();returned.return_id=s.picking_ids[0]
        with self.assertRaises(ValidationError),self.cr.savepoint():self.allocate(self.shipment('stock'),returned)

    def test_auditor_can_read_only_linked_stock(self):
        p=self.transfer();unrelated=self.transfer();s=self.shipment('stock');self.allocate(s,p);s.action_generate_lines()
        for record in [p,p.move_ids,p.move_line_ids,s.source_ids]:
            r=record.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]);r.read(['id'])
            with self.assertRaises(AccessError):r.check_access('write')
        with self.assertRaises(AccessError):unrelated.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]).read(['name'])

    def test_cost_review_prepared_and_currency_rounding(self):
        s=self.shipment();l=self.line(s,3);self.pack(l);s.action_prepare_dispatch()
        self.assertEqual(l.action_review_cost()['res_id'],l.id)
        l.write({'cost_review_note':'Verified invoice ALT-01 unit cost in company currency','use_alternative_cost':True,'proposed_unit_cost':1.23});l.action_approve_cost()
        self.assertEqual(l.total_cost,self.company.currency_id.round(3*1.23))
        s.external_review_note='Checked external provenance';s.action_review_external();s.action_freeze_dispatch()

    def test_invalid_dimensions_and_units(self):
        s=self.shipment();l=self.line(s)
        c,_=self.pack(l)
        for vals in [{'weight':-1},{'length':10},{'length':10,'width':-1,'height':3}]:
            with self.assertRaises(ValidationError),self.cr.savepoint():c.write(vals)
        c.write({'weight':1,'length':10,'width':5,'height':3})
        p=self.env['product.product'].create({'name':'Weight product','uom_id':self.env.ref('uom.product_uom_kgm').id})
        m=self.make_mapping(p,'NOT-SELLABLE')
        with self.assertRaises(ValidationError),self.cr.savepoint():self.line(self.shipment(),mapping=m)

    def test_frozen_currency_preserved(self):
        s,l,*_=self.ready();s.action_freeze_dispatch()
        currency=s.currency_id;total=s.dispatch_cost
        self.company.currency_id=self.env.ref('base.EUR')
        self.assertEqual(s.currency_id,currency);self.assertEqual(l.currency_id,currency)
        self.assertEqual(s.dispatch_cost,total);self.assertEqual(s.snapshot['currency'],'USD')

    def test_manager_reopens_only_unfrozen_preparation(self):
        s,l,c,cl=self.ready()
        with self.assertRaises(AccessError):s.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).action_reopen_preparation()
        s.action_reopen_preparation();self.assertEqual(s.state,'draft');self.assertFalse(s.external_review_hash)
        cl.write({'quantity':9});cl.write({'quantity':10})
        self.approve(s);s.action_prepare_dispatch();s.action_freeze_dispatch()
        with self.assertRaises(UserError):s.action_reopen_preparation()
