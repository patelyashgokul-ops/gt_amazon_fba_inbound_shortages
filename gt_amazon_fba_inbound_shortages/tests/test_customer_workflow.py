"""Customer guide workflow through native forms; no business writes over RPC.

Only users, a product and an actually completed standard stock transfer are
fixtures. The browser creates every FBA business record in the target workflow.
"""
import json
import hashlib
import io
from pathlib import Path
from pathlib import PurePosixPath
from unittest.mock import patch
import zipfile

from odoo.tests import tagged
from odoo.tests.common import HttpCase, ChromeBrowser
from .common import FbaCase, PREFIX


@tagged('post_install', '-at_install', 'fba_customer_ui')
class TestCustomerWorkflow(FbaCase, HttpCase):
    def test_customer_configuration_to_resolution(self):
        self.product.name='SYNTHETIC customer cover'
        wh=self.warehouse
        picking=self.env['stock.picking'].create({'picking_type_id':wh.out_type_id.id,
            'location_id':wh.lot_stock_id.id,'location_dest_id':self.env.ref('stock.stock_location_customers').id})
        move=self.env['stock.move'].create({'product_id':self.product.id,'product_uom_qty':10,
            'uom_id':self.product.uom_id.id,'picking_id':picking.id,'location_id':picking.location_id.id,
            'location_dest_id':picking.location_dest_id.id,'company_id':self.company.id})
        move._action_confirm();move.quantity=10;move.picked=True;move._action_done(cancel_backorder=True)
        values={'picking':picking.name,'warehouse':wh.name,'dispatch_type':wh.out_type_id.display_name,
            'destination':self.env.ref('stock.stock_location_customers').display_name,
            'company':self.company.name,'currency':self.company.currency_id.name,'product':self.product.name,
            'manager':self.manager.name}
        code=(Path(__file__).parent/'customer_workflow.js').read_text(encoding='utf-8').replace('__FIXTURES__',json.dumps(values))
        original=ChromeBrowser._wait_code_ok
        def capture(browser,*args,**kwargs):
            result=original(browser,*args,**kwargs)
            observed=browser._websocket_request('Runtime.evaluate',params={
                'expression':'JSON.stringify(window.gtFbaCustomerDownloadMetadata)','returnByValue':True})
            self.browser_downloads=json.loads(observed['result']['value'])
            browser.take_screenshot(prefix='customer_complete_resolution_').result(timeout=10)
            return result
        with patch.object(ChromeBrowser,'_wait_code_ok',capture):
            try:
                self.browser_js('/odoo/action-%s'%self.env.ref(PREFIX+'action_accounts').id,
                    code,login=self.manager.login,timeout=900)
            except AssertionError:
                import time
                target=Path(__file__).resolve().parents[1]/'.test/phase_06/ui';target.mkdir(parents=True,exist_ok=True)
                self.env.invalidate_all()
                claims=self.menv['gt.fba.claim'].search([('amazon_shipment_id','=','SYNTHETIC-CUSTOMER-END-TO-END')])
                (target/('customer_failure_%s.json'%int(time.time()))).write_text(json.dumps({
                    'claims':claims.read(['name','state','anchor_date','earliest_date','deadline','deadline_status','deadline_verified','policy_snapshot','deadline_snapshot']),
                    'policies':self.menv['gt.fba.policy'].search([('marketplace_identifier','=','SYNTHETIC-US-UI')]).read(['effective_start','verification','earliest_offset','latest_offset'])},indent=2,default=str))
                raise
        self.env.invalidate_all()
        shipment=self.menv['gt.fba.shipment'].search([('amazon_shipment_id','=','SYNTHETIC-CUSTOMER-END-TO-END')])
        self.assertEqual(len(shipment),1)
        self.assertEqual(shipment.state,'frozen')
        self.assertEqual(shipment.dispatched_units,10)
        claim=self.menv['gt.fba.claim'].search([('shipment_id','=',shipment.id)])
        self.assertTrue(claim.submitted_revision_id)
        self.assertEqual(claim.state,'resolved')
        self.assertEqual((shipment.receipt_units,claim.total_recovered_units,claim.unresolved_units,claim.actual_net_cash),(7,2,2,5))
        self.assertEqual(len(claim.revision_ids),2)
        self.assertEqual(len(claim.submitted_revision_id.snapshot['lines']),1)
        self.assertFalse(claim.pending_conflict_count)
        self.assertTrue(claim.recovery_review_ids.filtered(lambda r:r.state=='dismissed'))
        self.assertEqual((picking.state,move.quantity),('done',10))
        self.assertTrue(claim.export_ids.filtered(lambda e:e.export_type=='zip' and e.status=='success'))
        self.assertEqual(len(self.browser_downloads),3)
        artifact_root=Path(__file__).resolve().parents[1]/'.test/phase_06'
        for download in self.browser_downloads:
            export=claim.export_ids.filtered(lambda e:e.action_download()['url']==download['url'])
            self.assertEqual(len(export),1)
            raw=bytes(export.attachment_id.raw)
            self.assertEqual((len(raw),hashlib.sha256(raw).hexdigest()),(download['bytes'],download['sha256']))
            destination=artifact_root/('exports' if export.export_type=='zip' else 'reports')/'customer_workflow'
            destination.mkdir(parents=True,exist_ok=True);(destination/export.filename).write_bytes(raw)
            if export.export_type=='zip':
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    self.assertIsNone(archive.testzip())
                    names=archive.namelist();self.assertEqual(len(names),len(set(names)))
                    for name in names:
                        self.assertFalse(PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts or '\\' in name)
                    prefix=claim.name+'/'
                    for checksum in archive.read(prefix+'09_SHA256SUMS.txt').decode().splitlines():
                        digest,path=checksum.split('  ',1)
                        self.assertEqual(hashlib.sha256(archive.read(prefix+path)).hexdigest(),digest)
                    manifest=json.loads(archive.read(prefix+'08_Evidence_Manifest.json'))
                    for item in manifest['evidence']:
                        evidence=self.menv['gt.fba.evidence'].browse(item['id'])
                        self.assertEqual(evidence.claim_id,claim);self.assertTrue(evidence.external_share);self.assertFalse(evidence.confidential)
                        self.assertEqual(archive.read(item['archive_path']),bytes(evidence.attachment_id.raw))
                    report_folder=artifact_root/'reports/customer_workflow';report_folder.mkdir(parents=True,exist_ok=True)
                    (report_folder/(claim.name+'_R%02d_package_summary.pdf'%export.revision_id.number)).write_bytes(archive.read(prefix+'00_Claim_Summary.pdf'))
        result={'status':'PASSED','synthetic':True,'method':'One native browser session, customer configuration through resolution',
            'shipment_id':shipment.id,'claim_id':claim.id,'state':claim.state,'dispatched':shipment.dispatched_units,
            'received':shipment.receipt_units,'submitted':claim.effective_submitted_units,'recovered':claim.total_recovered_units,
            'unresolved':claim.unresolved_units,'net_cash':claim.actual_net_cash,
            'browser_downloads':self.browser_downloads,
            'fixtures':'Users, product, warehouse and completed standard transfer only; target FBA account/mapping/profile/policy/shipment/carton/import/claim/evidence/recoveries created through native UI'}
        target=Path(__file__).resolve().parents[1]/'.test/phase_06/ui';target.mkdir(parents=True,exist_ok=True)
        (target/'customer_complete_workflow.json').write_text(json.dumps(result,indent=2))
