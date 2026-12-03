"""Final release observations: real HTTP downloads and exact financial example.

All source documents, policy offsets and commercial transactions are synthetic.
No Amazon-native report compatibility or policy approval is inferred.
"""
import hashlib
import base64
import io
import json
from pathlib import Path, PurePosixPath
from unittest.mock import patch
import zipfile

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import HttpCase, ChromeBrowser, new_test_user
from odoo.tools.binary import BinaryBytes
from .test_recovery_demo import TestRecoveryDemo
from .test_claims import TestClaims


@tagged('post_install', '-at_install', 'fba_phase6')
class TestRelease(TestRecoveryDemo, HttpCase):
    def _save(self, folder, name, raw):
        destination = Path(__file__).resolve().parents[1] / '.test/phase_06' / folder
        destination.mkdir(parents=True, exist_ok=True)
        (destination / name).write_bytes(raw)

    def test_release_downloaded_package_and_financial_example(self):
        c, cash = self.combined()
        r = c.reconciliation_id
        observed = {'synthetic': True, 'dispatch': r.dispatched_units,
                    'received': r.received_units, 'shortage': r.shortage_units,
                    'exposure': r.known_exposure, 'coverage': r.dispatch_unit_coverage_pct,
                    'matched': r.matched_dispatch_pct}
        self.assertEqual(tuple(observed[k] for k in ('dispatch','received','shortage','exposure','coverage','matched')),
                         (500,470,30,230,100,94))
        observed['recovery_before_reversal'] = c.read(['effective_submitted_units','inventory_found_units','inventory_replacement_units',
            'cash_reimbursed_units','total_recovered_units','actual_net_cash','unresolved_units',
            'unresolved_cost','unit_recovery_percentage','cash_variance'])[0]
        self.assertAlmostEqual(c.unit_recovery_percentage, 100*25/30)
        source = cash.line_ids.filtered(lambda l:l.merchant_sku == 'SKU-002')
        reverse = self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash_reverse',
            'currency_id':c.currency_id.id,'amount':16,'reversal_of_id':cash.id,
            'external_reference':'SYNTHETIC-P06-REVERSAL','reversal_reason':'SYNTHETIC two-unit reversal',
            'source':'SYNTHETIC independent unit and cash evidence','evidence_ids':[Command.set(c.evidence_ids.ids)],
            'line_ids':[Command.create({'identity':source.identity,'quantity':2,'cash_amount':16,
                'original_line_id':source.id,'explanation':'SYNTHETIC verified units and money',
                'source_line_reference':'SYNTHETIC-P06-REVERSAL-002'})]})
        reverse.action_submit_for_verification(); reverse.action_verify_recovery(); reverse.action_post_recovery()
        self.assertEqual((c.inventory_found_units+c.inventory_replacement_units,c.cash_reimbursed_units,c.total_recovered_units,
                          c.actual_net_cash,c.unresolved_units,c.unresolved_cost),(10,13,23,94,7,64))
        self.assertAlmostEqual(c.unit_recovery_percentage,100*23/30)
        observed['recovery_after_reversal'] = c.read(['inventory_found_units','inventory_replacement_units','cash_reimbursed_units',
            'total_recovered_units','actual_net_cash','unresolved_units','unresolved_cost','unit_recovery_percentage'])[0]
        dashboard = self.menv['gt.fba.dashboard'].dashboard_data({'account_id':c.account_id.id})
        cards = {row['key']:row['value'] for row in dashboard['cards']}
        self.assertEqual((cards['total_recovered_units'],cards['unresolved_units'],cards['unresolved_cost'],cards['ledger_net_cash']), (23,7,64,94))
        observed['dashboard'] = cards
        self.authenticate(self.manager.login,self.manager.login)
        exports = []
        for export in c.export_ids.filtered(lambda e:e.status == 'success'):
            response = self.url_open(export.action_download()['url'])
            self.assertEqual(response.status_code,200)
            raw = response.content
            self.assertEqual(raw,bytes(export.attachment_id.raw))
            self.assertEqual(hashlib.sha256(raw).hexdigest(),export.checksum)
            self._save('exports' if export.export_type == 'zip' else 'reports',export.filename,raw)
            exports.append({'filename':export.filename,'sha256':export.checksum,'bytes':len(raw),
                            'revision':export.revision_id.number,'downloaded_http':True})
            if export.export_type == 'zip':
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    self.assertIsNone(z.testzip())
                    names = z.namelist(); self.assertEqual(len(names),len(set(names)))
                    for name in names:
                        self.assertFalse(PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts or '\\' in name)
                    prefix = c.name + '/'
                    for line in z.read(prefix+'09_SHA256SUMS.txt').decode().splitlines():
                        sha,path = line.split('  ',1)
                        self.assertEqual(hashlib.sha256(z.read(prefix+path)).hexdigest(),sha)
                    manifest = json.loads(z.read(prefix+'08_Evidence_Manifest.json'))
                    for item in manifest['evidence']:
                        original = self.menv['gt.fba.evidence'].browse(item['id'])
                        self.assertEqual(z.read(item['archive_path']),bytes(original.attachment_id.raw))
        observed['downloads'] = exports
        self._save('regression','commercial_example.json',json.dumps(observed,indent=2,default=str).encode())

    def test_release_pdf_long_evidence_and_historical(self):
        self.products[0].name = 'SYNTHETIC long product description: ' + ('protective mobile cover with reinforced edges and retail packaging; ' * 5)
        c = self.prepare(); self.configure(c); self.complete(c)
        for i in range(20):
            self.evidence(c,'additional',filename='SYNTHETIC-%02d.txt'%i,
                title='SYNTHETIC supporting document %02d with long descriptive reference for page layout verification'%i,
                issuer='SYNTHETIC QA issuer').action_verify_evidence()
        for line in c.line_ids: line.write({'approved_qty':line.proposed_qty})
        c.action_submit_for_review(); c.action_approve_claim()
        self._save('reports','multi_sku_long_evidence.pdf',c._pdf(c.revision_id))
        c.action_export_claim_package()
        c._record_submission('SYNTHETIC-P06-PDF',fields.Date.today(),'SYNTHETIC manual case submission')
        self._save('reports','historical_submitted.pdf',c._pdf(c.submitted_revision_id))

    def test_release_single_sku_and_draft_pdf(self):
        self.s,self.dispatch,self.carton,self.content = self.ready()
        self.s.action_freeze_dispatch()
        c = TestClaims.prepare(self)
        raw,kind = self.menv['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(
            'gt_amazon_fba_inbound_shortages.report_claim_draft',res_ids=c.ids)
        self.assertEqual(kind,'pdf'); self._save('reports','draft_single_sku.pdf',raw)
        self.configure(c); self.complete(c); c.line_ids.write({'approved_qty':2})
        c.action_submit_for_review(); c.action_approve_claim()
        self._save('reports','single_sku.pdf',c._pdf(c.revision_id))

    def test_release_pdf_other_currency_and_logo(self):
        self.company.currency_id = self.env.ref('base.EUR')
        self.company.logo = BinaryBytes((Path(__file__).resolve().parents[1]/'static/description/icon.png').read_bytes())
        self.s,self.dispatch,self.carton,self.content = self.ready()
        self.s.action_freeze_dispatch()
        c = TestClaims.prepare(self)
        self.configure(c); self.complete(c); c.line_ids.write({'approved_qty':2})
        c.action_submit_for_review(); c.action_approve_claim()
        self.assertEqual(c.currency_id.name,'EUR')
        self._save('reports','eur_custom_logo.pdf',c._pdf(c.revision_id))

    def test_release_authentic_ui_screens(self):
        c,cash = self.combined()
        wizard=self.menv['gt.fba.import.wizard'].create({'company_id':self.company.id,'account_id':self.account.id,
            'shipment_id':self.s.id,'profile_id':self.profile.id,'filename':'SYNTHETIC-preview.csv',
            'upload':BinaryBytes(b'Shipment ID,Merchant SKU,Received Quantity\nFBA-DEMO-001,SKU-001,190\n'),
            'manual_asof':'2026-11-03 12:00:00','manual_provenance':'SYNTHETIC QA normalized data'})
        targets = [('01_dashboard',self.env.ref('gt_amazon_fba_inbound_shortages.action_dashboard')),
                   ('02_seller_accounts',self.account),('03_sku_mapping',self.maps[0]),
                   ('05_shipment_form',self.s),('06_carton_contents',self.s.carton_ids[0]),
                   ('08_receipt_import_wizard',wizard),('10_receipt_snapshot_history',c.receipt_id),
                   ('11_sku_reconciliation',c.reconciliation_id),('13_claim_form',c),
                   ('15_evidence_documents',c.evidence_ids[0]),('16_deadline_tracking',c.policy_id),
                   ('14_evidence_checklist',c),('17_claim_approval',c),('19_evidence_zip_export',c),
                   ('20_amazon_case_tracking',c),('21_recovery_register',cash)]
        for prefix,record in targets:
            action = record if record._name == 'ir.actions.client' else self.env['ir.actions.act_window'].create({
                'name':'SYNTHETIC QA '+prefix,'res_model':record._name,'res_id':record.id,'view_mode':'form'})
            code = r'''(async()=>{
                for(let i=0;i<200;i++){
                    const err=document.querySelector('.o_error_dialog');if(err)throw new Error(err.innerText);
                    if(document.querySelector('.o_form_view .o_field_widget') || document.querySelectorAll('.gt_card').length>20){
                        await new Promise(r=>setTimeout(r,1400));
                        for(let j=0;j<100;j++){
                            if(!document.querySelector('.o_loading_indicator:not(.o_hidden)'))break;
                            await new Promise(r=>setTimeout(r,100));
                        }
                        const title=TAB_TITLE;
                        if(title){
                            const tab=Array.from(document.querySelectorAll('.o_notebook .nav-link')).find(e=>e.textContent.trim()===title);
                            if(!tab)throw new Error('Missing notebook tab '+title);
                            tab.click();await new Promise(r=>setTimeout(r,900));
                            document.querySelector('.o_notebook').scrollIntoView({block:'start'});
                            await new Promise(r=>setTimeout(r,200));
                        }
                        console.log('test successful');return;
                    }await new Promise(r=>setTimeout(r,200));
                }throw new Error('Form did not load');
            })();'''
            title={'14_evidence_checklist':'Evidence Checklist','17_claim_approval':'Claim Revisions',
                   '19_evidence_zip_export':'Export History','20_amazon_case_tracking':'Amazon Case'}.get(prefix,'')
            code=code.replace('TAB_TITLE',json.dumps(title))
            original = ChromeBrowser._wait_code_ok
            def capture(browser,*args,**kwargs):
                result = original(browser,*args,**kwargs)
                browser.take_screenshot(prefix='phase6_'+prefix+'_').result(timeout=15)
                return result
            with patch.object(ChromeBrowser,'_wait_code_ok',capture):
                self.browser_js('/odoo/action-%s'%action.id,code,login=self.manager.login,timeout=100)

    def test_release_rpc_roles_and_private_downloads(self):
        c = self.full_claim(); c.action_export_claim_package()
        ordinary = new_test_user(self.env,login='fba_release_ordinary',groups='base.group_user',
            company_id=self.company.id,company_ids=[Command.set(self.company.ids)])
        restricted = new_test_user(self.env,login='fba_release_restricted',
            groups='gt_amazon_fba_inbound_shortages.group_manager',company_id=self.other.id,
            company_ids=[Command.set(self.other.ids)])
        def rpc(model,method,args,context=None):
            payload={'jsonrpc':'2.0','method':'call','id':1,'params':{'model':model,'method':method,
                'args':args,'kwargs':{'context':context or {}}}}
            return self.url_open('/web/dataset/call_kw',data=json.dumps(payload),
                headers={'Content-Type':'application/json'}).json()
        observations=[]
        package = c.export_ids.filtered(lambda e:e.export_type == 'zip' and e.status == 'success')
        for user in (self.manager,self.operator,self.auditor,ordinary,restricted):
            self.authenticate(user.login,user.login)
            allowed = user in (self.manager,self.operator,self.auditor)
            response=rpc('gt.fba.dashboard','dashboard_data',[{'company_id':self.company.id}])
            self.assertEqual('error' not in response,allowed)
            response=rpc('gt.fba.shipment','write',[[self.s.id],{'snapshot':{'forged':True}}],
                {'allowed_company_ids':[user.company_id.id],'skip_security':True,'default_state':'draft'})
            self.assertIn('error',response)
            response=rpc('gt.fba.claim','_put',[[c.id],{'state':'approved'}])
            self.assertIn('error',response)
            if user != self.manager:
                self.assertIn('error',rpc('gt.fba.claim','action_approve_claim',[[c.id]]))
            downloaded=self.url_open('/web/content/%s?download=true'%package.attachment_id.id)
            self.assertEqual(downloaded.status_code == 200,allowed)
            if allowed:self.assertEqual(downloaded.content,bytes(package.attachment_id.raw))
            observations.append({'role_user':user.login,'company':user.company_id.id,
                'dashboard_authorized':allowed,'frozen_mutation_rejected':True,
                'private_rpc_rejected':True,'package_http_status':downloaded.status_code})
        self._save('security','rpc_roles.json',json.dumps(observations,indent=2).encode())

    def test_release_two_company_complete_ledgers(self):
        a,_cash_a = self.combined()
        company_a = self.company
        company_b = self.other
        company_b.currency_id = self.env.ref('base.EUR')
        self.company = company_b
        self.warehouse = self.other_warehouse
        self.account = self.make_account('SYNTHETIC second-company seller',company=company_b,warehouse=self.warehouse)
        self.menv = self.menv['res.company'].with_company(company_b).env
        self.s = self.shipment(amazon_shipment_id='SYNTHETIC-COMPANY-B')
        self.maps=[];self.products=[]
        for i,(quantity,cost) in enumerate(((200,5),(150,8),(150,12)),1):
            product=self.env['product.product'].with_company(company_b).create({
                'name':'SYNTHETIC Company B product %s'%i,'company_id':company_b.id,'standard_price':cost})
            mapping=self.make_mapping(product,'SKU-%03d'%i,'FNSKU-%03d'%i,account=self.account)
            line=self.line(self.s,quantity,mapping=mapping);self.pack(line,identifier='SYNTHETIC-B-%s'%i)
            self.maps.append(mapping);self.products.append(product)
        self.approve(self.s);self.s.action_prepare_dispatch();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'company_id':company_b.id,'name':'SYNTHETIC company B normalized'})
        b,_cash_b=self.combined()
        self.assertEqual(set(a.line_ids.mapped('merchant_sku')),set(b.line_ids.mapped('merchant_sku')))
        self.assertEqual((a.currency_id.name,b.currency_id.name),('USD','EUR'))
        restricted=new_test_user(self.env,login='fba_release_company_a',
            groups='gt_amazon_fba_inbound_shortages.group_manager',company_id=company_a.id,
            company_ids=[Command.set(company_a.ids)])
        only_a=self.env(user=restricted,context={'allowed_company_ids':[company_a.id]})
        visible=only_a['gt.fba.claim'].search([('id','in',[a.id,b.id])])
        self.assertEqual(visible.ids,a.ids)
        for record,fields_to_read in [(b,['name','actual_net_cash']),
            (b.line_ids,['identity']), (b.recovery_ids,['amount']),
            (b.evidence_ids,['checksum']), (b.evidence_ids[0].attachment_id,['raw'])]:
            self.assert_blocked(AccessError,lambda record=record,fields_to_read=fields_to_read:
                record.with_env(only_a).read(fields_to_read))
        self.assert_blocked(AccessError,lambda:only_a['gt.fba.dashboard'].dashboard_data({'company_id':company_b.id}))
        self.assert_blocked(AccessError,lambda:only_a['ir.actions.report']._render_qweb_html(
            'gt_amazon_fba_inbound_shortages.report_claim_summary',b.submitted_revision_id.ids))
        observed=[]
        for claim in (a,b):
            data=self.menv['gt.fba.dashboard'].dashboard_data({'company_id':claim.company_id.id,'account_id':claim.account_id.id})
            cards={row['key']:row['value'] for row in data['cards']}
            self.assertEqual((cards['total_recovered_units'],cards['unresolved_units'],cards['ledger_net_cash']),(25,5,110))
            observed.append({'company':claim.company_id.id,'currency':data['currency'],
                'claim':claim.id,'recovered':cards['total_recovered_units'],'cash':cards['ledger_net_cash']})
        self.assert_blocked(UserError,lambda:self.menv['gt.fba.claim']._read_group(
            [('id','in',[a.id,b.id])],[],['unresolved_cost:sum']))
        self.authenticate(restricted.login,restricted.login)
        for claim,allowed in ((a,True),(b,False)):
            export=claim.export_ids.filtered(lambda e:e.export_type=='zip' and e.status=='success')
            response=self.url_open('/web/content/%s?download=true'%export.attachment_id.id)
            self.assertEqual(response.status_code==200,allowed)
        self._save('multi_company','two_complete_ledgers.json',json.dumps({'synthetic':True,'ledgers':observed,
            'same_sku_strings':True,'cross_company_read_report_export_rejected':True,
            'mixed_currency_monetary_aggregate_rejected':True},indent=2).encode())

    def test_release_manual_timestamp_browser_timezone(self):
        self.manager.tz='Asia/Kolkata'
        wizard=self.menv['gt.fba.import.wizard'].create({'company_id':self.company.id,'account_id':self.account.id,
            'shipment_id':self.s.id,'profile_id':self.profile.id,'filename':'SYNTHETIC-timezone.csv',
            'upload':BinaryBytes(b'Shipment ID,Merchant SKU,Received Quantity\nFBA-DEMO-001,SKU-001,190\n'),
            'manual_asof':'2026-11-03 12:00:00','manual_provenance':'SYNTHETIC timezone input QA'})
        action=self.env['ir.actions.act_window'].create({'name':'Import Receipt Report',
            'res_model':wizard._name,'res_id':wizard.id,'view_mode':'form'})
        code=r'''(async()=>{
            const wait=async(fn)=>{for(let i=0;i<200;i++){
                const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
                const value=fn();if(value)return value;await new Promise(r=>setTimeout(r,200));
            }throw new Error('Timezone wizard did not render');};
            const field=await wait(()=>document.querySelector('.o_field_widget[name="manual_asof"]'));
            const trigger=field.querySelector('button');if(trigger){trigger.focus();trigger.click();}
            const input=await wait(()=>document.querySelector('.o_field_widget[name="manual_asof"] input'));
            const before=input.value;
            if(!/(17:30|5:30)/.test(before))throw new Error('Expected Kolkata display for 12:00 UTC, got '+before);
            input.value=before.replace('17:30','18:30').replace('5:30','6:30');
            input.dispatchEvent(new Event('input',{bubbles:true}));
            input.dispatchEvent(new Event('change',{bubbles:true}));input.dispatchEvent(new Event('blur',{bubbles:true}));
            (await wait(()=>document.querySelector('.o_form_button_save'))).click();
            await new Promise(r=>setTimeout(r,1200));
            if(document.querySelector('.o_field_invalid'))throw new Error('Datetime input was rejected');
            console.log('Kolkata manual report input edited from '+before+' to '+input.value);
            console.log('test successful');
        })();'''
        original=ChromeBrowser._wait_code_ok
        def capture(browser,*args,**kwargs):
            result=original(browser,*args,**kwargs)
            browser.take_screenshot(prefix='phase6_08_receipt_import_wizard_').result(timeout=15)
            return result
        with patch.object(ChromeBrowser,'_wait_code_ok',capture):
            self.browser_js('/odoo/action-%s'%action.id,code,login=self.manager.login,timeout=100)
        wizard.invalidate_recordset()
        self.assertEqual(fields.Datetime.to_string(wizard.manual_asof),'2026-11-03 13:00:00')
        self._save('ui','timezone_input.json',json.dumps({'user_timezone':'Asia/Kolkata',
            'initial_stored_utc':'2026-11-03 12:00:00','initial_expected_local':'2026-11-03 17:30:00',
            'edited_expected_local':'2026-11-03 18:30:00','observed_stored_utc':str(wizard.manual_asof),
            'result':'PASSED','method':'Actual native browser datetime input and save, followed by ORM read'},indent=2).encode())
