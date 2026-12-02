import base64
import json
from pathlib import Path
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import FbaCase, PREFIX


@tagged('post_install', '-at_install', 'fba_phase2')
class TestReceipts(FbaCase):
    def setUp(self):
        super().setUp()
        self.s,self.dispatch,self.carton,self.content=self.ready()
        self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'Synthetic generic cumulative','company_id':self.company.id})

    def batch(self, qty=8, asof='2026-11-01 12:00:00', rows=None, coverage='full', user=None, shipment=None, profile=None):
        shipment=shipment or self.s
        env=self.menv if user is None else self.env(user=user,context={'allowed_company_ids':[self.company.id],'tracking_disable':True})
        batch=env['gt.fba.import.batch'].create({'shipment_id':shipment.id,'company_id':shipment.company_id.id,
            'profile_id':(profile or self.profile).id,'original_filename':'synthetic.csv','manual_asof':asof,
            'manual_provenance':'Synthetic fixture metadata, not upload time','coverage':coverage})
        if rows is None:rows=[(shipment.amazon_shipment_id,self.mapping.merchant_sku,self.mapping.fnsku,str(qty))]
        import csv,io
        stream=io.StringIO(newline='');writer=csv.writer(stream)
        writer.writerow(['Shipment ID','Merchant SKU','FNSKU','Received Quantity'])
        writer.writerows(rows)
        batch._upload(base64.b64encode(stream.getvalue().encode()))
        batch.action_validate()
        return batch

    def row(self, sku=None, fnsku='', qty=8):
        return (self.s.amazon_shipment_id,sku or self.mapping.merchant_sku,fnsku,str(qty))

    def assert_blocked(self,batch):
        self.assertEqual(batch.state,'failed',batch.validation_summary)
        with self.assertRaises(UserError):batch.action_apply()

    def test_T18_merchant_sku(self):
        b=self.batch(rows=[self.row()]);self.assertEqual(b.line_ids.shipment_line_id,self.dispatch)

    def test_T19_fnsku(self):
        b=self.batch(rows=[self.row(sku=' ',fnsku=self.mapping.fnsku)])
        self.assertEqual(b.line_ids.product_id,self.product)

    def test_T20_leading_zero(self):
        b=self.batch();self.assertEqual(b.line_ids.merchant_sku,'000SKU-A')

    def test_T21_case_sensitive(self):
        b=self.batch(rows=[self.row(sku='000sku-a')]);self.assert_blocked(b)
        self.assertEqual(b.line_ids.merchant_sku,'000sku-a')

    def test_T22_conflicting_identifiers(self):
        other=self.env['product.product'].create({'name':'Other product'})
        m=self.make_mapping(other,'OTHER-SKU','OTHER-FNSKU')
        b=self.batch(rows=[self.row(fnsku=m.fnsku)])
        self.assertEqual(b.line_ids.mapping_status,'conflicting');self.assert_blocked(b)

    def test_T23_ambiguous_identity(self):
        # Same product through a different, unverified source identity cannot bypass review.
        self.make_mapping(self.product,'ALIAS','ALIAS-FN')
        b=self.batch(rows=[self.row(sku='ALIAS')]);self.assert_blocked(b)
        # Several frozen SKUs may share a product; an unknown alias to that product
        # cannot unambiguously select either historical SKU even after a proposal.
        shipment=self.shipment()
        for i in range(2):
            mapping=self.make_mapping(self.product,'AMBIGUOUS-%s'%i)
            line=self.line(shipment,mapping=mapping);self.pack(line,identifier='AMB-%s'%i)
        self.approve(shipment);shipment.action_prepare_dispatch();shipment.action_freeze_dispatch()
        b=self.batch(shipment=shipment,rows=[(shipment.amazon_shipment_id,'UNRECOGNIZED-ALIAS','','1')])
        r=self.proposal(b);r.action_approve()
        self.assert_blocked(b)

    def test_T24_unknown(self):
        b=self.batch(rows=[self.row(sku='UNKNOWN-999')]);self.assertEqual(b.unmapped_rows,1);self.assert_blocked(b)

    def test_T25_asin_only(self):
        b=self.batch(rows=[self.row(sku=' ')]);self.assert_blocked(b)

    def proposal(self,batch,product=None,user=None):
        env=self.menv if user is None else self.env(user=user,context={'allowed_company_ids':[self.company.id]})
        return env['gt.fba.import.resolution'].create({'line_id':batch.line_ids[:1].id,'company_id':self.company.id,
            'product_id':(product or self.product).id,'reason':'Verified source identity against private shipment evidence.'})

    def test_T26_authorized_resolution(self):
        b=self.batch(rows=[self.row(sku='UNKNOWN-999')])
        r=self.proposal(b,user=self.operator)
        r.shipment_line_id=self.dispatch
        with self.assertRaises(AccessError):r.action_approve()
        r.with_user(self.manager).action_approve();b.invalidate_recordset()
        self.assertEqual(b.state,'ready');b.action_apply()
        self.assertEqual(b.line_ids.shipment_line_id,self.dispatch)
        self.assertEqual(self.dispatch.merchant_sku,'000SKU-A')

    def test_T27_unexpected(self):
        product=self.env['product.product'].create({'name':'Unexpected verified product'})
        mapping=self.make_mapping(product,'UNEXPECTED-001')
        b=self.batch(rows=[self.row(),self.row(sku=mapping.merchant_sku,qty=2)])
        self.assert_blocked(b)
        line=b.line_ids.filtered(lambda l:l.merchant_sku==mapping.merchant_sku)
        r=self.menv['gt.fba.import.resolution'].create({'line_id':line.id,'company_id':self.company.id,
            'product_id':product.id,'reason':'Verified unexpected received item; dispatch unchanged.'})
        r.action_approve();b.action_apply()
        self.assertEqual(b.received_units,10);self.assertTrue(line.unexpected)
        self.assertFalse(line.shipment_line_id);self.assertEqual(self.s.dispatched_units,10)

    def test_T28_frozen_identity(self):
        self.mapping.active=False
        b=self.batch();self.assertEqual(b.state,'ready');self.assertEqual(b.line_ids.shipment_line_id,self.dispatch)

    def test_distinct_unexpected_skus_same_product(self):
        product=self.env['product.product'].create({'name':'Unexpected product with separate seller SKUs'})
        for sku in ('UNEXPECTED-A','UNEXPECTED-B'):self.make_mapping(product,sku)
        b=self.batch(rows=[self.row(),self.row(sku='UNEXPECTED-A',qty=1),self.row(sku='UNEXPECTED-B',qty=2)])
        for line in b.line_ids.filtered(lambda l:l.unexpected):
            r=self.menv['gt.fba.import.resolution'].create({'line_id':line.id,'product_id':product.id,
                'reason':'Verified separate seller SKU; same product does not imply the same receipt identity.'})
            r.action_approve()
        self.assertEqual(b.state,'ready');self.assertEqual(b.duplicate_rows,0)
        b.action_apply()
        unexpected=b.line_ids.filtered('unexpected')
        self.assertEqual(len(set(unexpected.mapped('canonical_identity'))),2)
        self.assertEqual(b.received_units,11)

    def test_T29_account_isolation(self):
        account=self.make_account('Different seller');self.make_mapping(self.product,'CROSS-ACCOUNT',account=account)
        b=self.batch(rows=[self.row(sku='CROSS-ACCOUNT')]);self.assert_blocked(b)

    def test_T30_initial(self):
        b=self.batch();b.action_apply();self.assertEqual((self.s.receipt_version,self.s.receipt_units),(1,8))

    def two_snapshots(self):
        a=self.batch(qty=8);a.action_apply()
        b=self.batch(qty=9,asof='2026-11-02 12:00:00');b.action_apply()
        return a,b

    def test_T31_newer(self):
        a,b=self.two_snapshots();self.assertEqual(a.state,'superseded');self.assertEqual(b.snapshot_version,2)

    def test_T32_not_accumulated(self):
        self.two_snapshots();self.assertEqual(self.s.receipt_units,9)

    def test_T33_exact_duplicate(self):
        a=self.batch();a.action_apply();b=self.batch();action=b.action_apply()
        self.assertEqual(a.raw_checksum,b.raw_checksum);self.assertEqual(action['res_id'],a.id)
        self.assertEqual(self.s.receipt_version,1);self.assertEqual(b.duplicate_import_id,a)

    def test_T34_equivalent_payload(self):
        a=self.batch(rows=[self.row()]);a.action_apply()
        b=self.batch(rows=[self.row(sku=' 000SKU-A ')])
        self.assertNotEqual(a.raw_checksum,b.raw_checksum)
        self.assertEqual(a.payload_fingerprint,b.payload_fingerprint)
        self.assertEqual(b.action_apply()['res_id'],a.id)

    def test_T35_newer_identical(self):
        a=self.batch();a.action_apply();b=self.batch(asof='2026-11-02 12:00:00');b.action_apply()
        self.assertEqual(b.snapshot_version,2);self.assertNotEqual(a.payload_fingerprint,b.payload_fingerprint)

    def test_T36_older(self):
        a,b=self.two_snapshots();old=self.batch(qty=7)
        with self.assertRaises(UserError):old.action_apply()
        self.assertEqual(self.s.effective_receipt_id,b)

    def test_T37_same_timestamp(self):
        a=self.batch();a.action_apply();b=self.batch(qty=9)
        self.assertTrue(b.manager_review)
        with self.assertRaises(UserError):b.action_apply()
        self.assertEqual(self.s.effective_receipt_id,a)

    def test_T38_correction(self):
        a=self.batch();a.action_apply();b=self.batch(qty=9)
        b.review_reason='Corrected source report verified against seller export.';b.action_manager_apply()
        self.assertEqual(b.correction_of_id,a);self.assertEqual(a.state,'superseded')
        self.assertEqual(b.review_user_id,self.manager)

    def test_T39_decrease(self):
        a=self.batch();a.action_apply();b=self.batch(qty=7,asof='2026-11-02 12:00:00')
        self.assertTrue(b.manager_review)
        with self.assertRaises(UserError):b.action_apply()
        b.review_reason='Verified Amazon corrected cumulative received count.';b.action_manager_apply()
        self.assertEqual(self.s.receipt_units,7)

    def test_T40_missing_not_zero(self):
        b=self.batch(rows=[self.row(sku='UNKNOWN-999')]);self.assertEqual(b.coverage_detail[0]['quantity'],None)
        self.assertTrue(b.coverage_detail[0]['unreported'])

    def test_T41_partial(self):
        a=self.batch();a.action_apply()
        # A partial file reporting one identity is still explicitly partial.
        b=self.batch(qty=9,asof='2026-11-02 12:00:00',coverage='partial');b.action_apply()
        self.assertEqual(self.s.receipt_coverage,'incomplete');self.assertEqual(self.s.latest_complete_receipt_id,a)
        self.assertEqual(self.s.receipt_snapshot(complete=True)['import_id'],a.id)

    def test_omitted_frozen_identity_and_explicit_zero(self):
        shipment=self.shipment()
        mapping=self.make_mapping(self.product,'SECOND-SKU')
        first=self.line(shipment);self.pack(first,identifier='C1')
        second=self.line(shipment,mapping=mapping);self.pack(second,identifier='C2')
        self.approve(shipment);shipment.action_prepare_dispatch();shipment.action_freeze_dispatch()
        b=self.batch(shipment=shipment,rows=[(shipment.amazon_shipment_id,'000SKU-A','','0')])
        self.assertEqual(b.coverage_status,'incomplete');b.action_apply()
        rows=shipment.receipt_snapshot()['rows']
        self.assertEqual(len(rows),2)
        explicit=next(r for r in rows if not r['unreported']);missing=next(r for r in rows if r['unreported'])
        self.assertTrue(explicit['explicit_zero']);self.assertEqual(explicit['received_qty'],0)
        self.assertFalse(missing['explicit_zero']);self.assertIsNone(missing['received_qty'])
        self.assertFalse(shipment.latest_complete_receipt_id)

    def test_status_and_date_provenance(self):
        mapping=dict(self.profile.column_mapping,status='Amazon Status',asof='Report Timestamp')
        self.profile.column_mapping=mapping
        b=self.menv['gt.fba.import.batch'].create({'shipment_id':self.s.id,'profile_id':self.profile.id,
            'original_filename':'synthetic_status.csv'})
        raw=('Shipment ID,Merchant SKU,Received Quantity,Report Timestamp,Amazon Status\n%s,000SKU-A,8,2026-11-01T12:00:00Z,NEW_UNKNOWN_STATUS\n'%self.s.amazon_shipment_id).encode()
        b._upload(base64.b64encode(raw));b.action_apply()
        self.assertEqual(b.date_provenance,'source');self.assertEqual(b.line_ids.normalized_status,'unknown')
        self.assertEqual(self.s.amazon_status,'unknown');self.assertIn('Unrecognized',b.validation_summary)
        self.assertEqual(b.line_ids.report_asof,fields.Datetime.to_datetime('2026-11-01 12:00:00'))

    def test_profile_and_parent_authorization(self):
        b=self.batch()
        line,attachment=b.line_ids,b.attachment_id
        # The native Odoo 20 access operator also honors shipment restrictions
        # stricter than the baseline company rule.
        self.env['ir.access'].create({'name':'Test restricted shipment','model_id':self.env['ir.model']._get_id('gt.fba.shipment'),
            'operation':'r','domain':"[('id', '!=', %s)]"%self.s.id})
        for record,names in ((b,['name']),(line,['raw_data']),(attachment,['raw'])):
            with self.assertRaises(AccessError):record.with_user(self.operator).read(names)

    def test_import_profile_manager_only(self):
        with self.assertRaises(AccessError):self.profile.with_user(self.operator).write({'delimiter':'\t'})
        with self.assertRaises(AccessError):self.profile.with_user(self.auditor).write({'notes':'edit'})

    def test_T42_duplicates(self):
        b=self.batch(rows=[self.row(qty=7),self.row(qty=8)]);self.assertEqual(b.duplicate_rows,2);self.assert_blocked(b)

    def test_T43_event_rejected(self):
        with self.assertRaises(ValidationError):self.profile.semantics='event'

    def test_T44_multi_shipment(self):
        b=self.batch(rows=[self.row(),('OTHER-SHIPMENT','WHATEVER','', '999')])
        self.assertEqual((b.total_rows,b.selected_rows,b.other_rows,b.received_units),(2,1,1,8))
        self.assertEqual(b.excluded_shipments,{'OTHER-SHIPMENT':1})

    def test_T45_failure_preserves(self):
        a=self.batch();a.action_apply();b=self.batch(rows=[self.row(qty=-1)],asof='2026-11-02 12:00:00')
        with self.assertRaises(UserError):b.action_apply()
        self.assertEqual(self.s.effective_receipt_id,a);self.assertEqual(a.state,'applied')
        eligible=self.batch(qty=9,asof='2026-11-02 12:00:00')
        # Inject a failure after the old observation has been superseded to
        # exercise savepoint rollback of partially executed activation.
        with patch.object(type(self.s),'_activate_receipt',side_effect=UserError('Injected activation failure')):
            with self.assertRaises(UserError):eligible.action_apply()
        self.assertEqual(self.s.effective_receipt_id,a);self.assertEqual(a.state,'applied')
        self.assertEqual(eligible.state,'ready');self.assertEqual(eligible.snapshot_version,0)

    def test_T48_immutable(self):
        a,b=self.two_snapshots()
        for batch in (a,b):
            for operation in (lambda:batch.write({'state':'ready'}),lambda:batch.unlink(),
                              lambda:batch.line_ids.write({'received_qty':999}),lambda:batch.line_ids.unlink()):
                with self.assertRaises((AccessError,UserError)):operation()

    def test_T49_profile_history(self):
        a=self.batch();a.action_apply();config=dict(a.profile_config)
        self.profile.write({'delimiter':'\t'})
        self.assertEqual(self.profile.revision,2);self.assertEqual(a.profile_config,config)

    def test_T50_operator(self):
        b=self.batch(user=self.operator);b.action_apply();self.assertEqual(b.applied_by,self.operator)

    def test_T51_operator_correction(self):
        a=self.batch();a.action_apply();b=self.batch(qty=9,user=self.operator)
        with self.assertRaises(AccessError):b.action_manager_apply()
        with self.assertRaises(AccessError):b.write({'review_reason':'Operator bypass'})

    def test_T52_manager_resolution(self):
        b=self.batch(rows=[self.row(sku='UNKNOWN-999')]);r=self.proposal(b)
        r.action_approve();self.assertEqual(r.resolved_by,self.manager)

    def test_T53_auditor(self):
        b=self.batch();aud=b.with_user(self.auditor)
        self.assertEqual(aud.name,b.name)
        for operation in (lambda:aud.action_preview(),lambda:aud.action_validate(),lambda:aud.action_apply(),
                          lambda:aud.action_reject(),lambda:aud.write({'state':'applied'}),lambda:self.batch(user=self.auditor)):
            with self.assertRaises(AccessError):operation()

    def foreign(self, record):
        # User may know IDs but has only the other company in the active scope.
        return record.with_user(self.manager).with_context(allowed_company_ids=[self.other.id])

    def test_T54_company_batch(self):
        b=self.batch()
        with self.assertRaises(AccessError):self.foreign(b).read(['original_filename'])
        with self.assertRaises(AccessError):self.foreign(b).action_apply()

    def test_T55_company_line(self):
        b=self.batch()
        with self.assertRaises(AccessError):self.foreign(b.line_ids).read(['received_qty'])

    def test_T56_attachment_read(self):
        b=self.batch()
        with self.assertRaises(AccessError):self.foreign(b.attachment_id).read(['raw'])
        self.assertFalse(b.attachment_id.public)
        with self.assertRaises(AccessError):b.attachment_id.with_user(self.auditor).write({'name':'changed'})
        with self.assertRaises(AccessError):b.attachment_id.write({'company_id':self.other.id})

    def test_T57_attachment_immutable(self):
        b=self.batch();b.action_apply()
        for vals in ({'raw':b'changed'},{'public':True},{'res_id':self.s.id,'res_model':'gt.fba.shipment'},
                     {'company_id':self.other.id},{'access_token':'exposed'}):
            with self.assertRaises((AccessError,UserError)):b.attachment_id.write(vals)
        with self.assertRaises((AccessError,UserError)):b.attachment_id.unlink()

    def test_T58_direct_orm(self):
        b=self.batch()
        for vals in ({'state':'applied'},{'payload_fingerprint':'forged'},{'applied_by':self.operator.id},
                     {'received_units':999},{'profile_config':{}},{'shipment_id':self.s.id}):
            with self.assertRaises(AccessError):b.write(vals)
        with self.assertRaises(AccessError):self.menv['gt.fba.import.line'].create({'batch_id':b.id,'company_id':self.company.id,'source_row':999})
        with self.assertRaises(AccessError):self.s.write({'effective_receipt_id':b.id})

    def test_T59_context_bypass(self):
        b=self.batch()
        with self.assertRaises(AccessError):b.with_user(self.auditor).with_context(fba_internal=True,skip_validation=True).action_apply()
        model=self.menv['gt.fba.import.batch'].with_context(default_state='applied',default_applied_by=self.operator.id,default_payload_fingerprint='forged')
        draft=model.create({'shipment_id':self.s.id,'profile_id':self.profile.id,'original_filename':'synthetic.csv'})
        self.assertEqual(draft.state,'draft');self.assertFalse(draft.applied_by);self.assertFalse(draft.payload_fingerprint)

    def test_T60_dispatch_unchanged(self):
        snapshot=json.dumps(self.s.snapshot,sort_keys=True);digest=self.s.fingerprint
        self.batch().action_apply()
        self.assertEqual(json.dumps(self.s.snapshot,sort_keys=True),snapshot);self.assertEqual(self.s.fingerprint,digest)

    def test_T61_phase1_workflow(self):
        self.assertEqual(self.s.state,'frozen');self.assertEqual(self.s.dispatched_units,10)
        self.assertEqual(self.s.dispatch_cost,50)

    def test_T62_carton_unchanged(self):
        self.batch().action_apply();self.assertEqual(self.content.quantity,10);self.assertEqual(self.carton.packed_units,10)

    def test_T63_stock_unchanged(self):
        models=['stock.move','stock.move.line','stock.quant']
        before={m:self.env[m].search([]).read(['id','quantity']) for m in models}
        self.batch().action_apply()
        self.assertEqual(before,{m:self.env[m].search([]).read(['id','quantity']) for m in models})

    def test_T64_views(self):
        for xmlid in ('receipt_wizard_form','receipt_batch_form','receipt_profile_form','shipment_receipt_form','menu_receipt_imports'):
            self.assertTrue(self.env.ref(PREFIX+xmlid).exists())

    def test_T66_demo_470(self):
        shipment=self.shipment(amazon_shipment_id='FBA-DEMO-001')
        for i,(qty,cost) in enumerate(((200,5),(150,8),(150,12)),1):
            product=self.env['product.product'].create({'name':'Synthetic demo '+str(i),'standard_price':cost})
            mapping=self.make_mapping(product,'SKU-%03d'%i)
            line=self.line(shipment,qty,mapping=mapping);self.pack(line,identifier='DEMO-%s'%i)
        self.approve(shipment);shipment.action_prepare_dispatch();shipment.action_freeze_dispatch()
        fixtures=Path(__file__).resolve().parents[1]/'.test'/'fixtures'
        batches=[]
        for letter,asof in (('A','2026-11-01 12:00:00'),('B','2026-11-02 12:00:00')):
            b=self.menv['gt.fba.import.batch'].create({'shipment_id':shipment.id,'company_id':self.company.id,
                'profile_id':self.profile.id,'original_filename':'synthetic_report_'+letter+'.csv',
                'manual_asof':asof,'manual_provenance':'Synthetic fixture metadata'})
            b._upload(base64.b64encode((fixtures/('report_'+letter+'.csv')).read_bytes()));b.action_apply();batches.append(b)
        self.assertEqual((shipment.dispatched_units,shipment.dispatch_cost),(500,4000))
        self.assertEqual((shipment.receipt_units,shipment.receipt_version),(470,2))
        self.assertEqual(batches[0].received_units,450);self.assertEqual(batches[0].state,'superseded')

    def test_T67_preview_no_snapshot(self):
        wizard=self.menv['gt.fba.import.wizard'].create({'company_id':self.company.id,'account_id':self.account.id,
            'shipment_id':self.s.id,'profile_id':self.profile.id,'filename':'synthetic.csv',
            'upload':base64.b64encode(('Shipment ID,Merchant SKU,Received Quantity\n%s,000SKU-A,8\n'%self.s.amazon_shipment_id).encode()).decode('ascii'),
            'manual_asof':'2026-11-01 12:00:00','manual_provenance':'Synthetic fixture metadata'})
        wizard.action_preview();self.assertFalse(self.s.effective_receipt_id)
        self.assertEqual(wizard.batch_id.state,'parsed');wizard.batch_id.action_validate()
        self.assertFalse(self.s.effective_receipt_id)

    def test_T68_no_accounting_claims(self):
        before={m:self.env[m].search_count([]) for m in ('account.move',) if m in self.env}
        self.batch().action_apply()
        self.assertEqual(before,{m:self.env[m].search_count([]) for m in before})
        # Phase 4 adds the model; importing receipts must still never create a claim.
        self.assertFalse(self.env['gt.fba.claim'].search([('shipment_id','=',self.s.id)]))
