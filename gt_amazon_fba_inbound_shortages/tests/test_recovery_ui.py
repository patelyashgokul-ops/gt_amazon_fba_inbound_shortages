"""Real browser dashboards and controlled recovery form, with genuine screenshots."""
from unittest.mock import patch
from odoo.tests import tagged
from odoo.tests.common import HttpCase, ChromeBrowser
from .test_recovery_operations import TestRecoveryOperations
from .common import FbaCase


@tagged('post_install', '-at_install', 'fba_phase5_ui')
class TestRecoveryUI(FbaCase, HttpCase):
    def dashboard(self, user, narrow=False):
        self.shipment(amazon_shipment_id='SYNTHETIC-DASHBOARD-UI-'+user.login)
        action = self.env.ref('gt_amazon_fba_inbound_shortages.action_dashboard')
        code = r'''(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            if(fn())return;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Dashboard load timed out: '+document.body.innerText.slice(-3500));};
          await wait(()=>document.querySelectorAll('.gt_card').length>20);
          if(document.querySelector('.gt_fba_dashboard .alert-danger'))throw new Error(document.body.innerText);
          const reset=Array.from(document.querySelectorAll('button')).find(b=>b.textContent.includes('Reset filters'));
          reset.click();await new Promise(r=>setTimeout(r,250));await wait(()=>!document.querySelector('.gt_fba_dashboard [role="status"]'));
          if(document.querySelectorAll('.gt_charts article').length!==5)throw new Error('Missing five live charts');
          // Delay one genuinely unauthorized response, then issue a newer reset.
          // The old response must not replace the newer successful dashboard.
          const baselineMetrics=Array.from(document.querySelectorAll('.gt_card strong')).map(e=>e.textContent).join('|');
          const originalSend=XMLHttpRequest.prototype.send;
          XMLHttpRequest.prototype.send=function(body){
            if(typeof body==='string' && body.includes('SYNTHETIC-STALE')){
              setTimeout(()=>originalSend.call(this,body),400);return;
            }return originalSend.call(this,body);
          };
          const market=document.querySelector('.gt_filters input[name="marketplace"]');
          market.value='SYNTHETIC-STALE';market.dispatchEvent(new Event('change',{bubbles:true}));
          reset.click();await new Promise(r=>setTimeout(r,1200));
          XMLHttpRequest.prototype.send=originalSend;
          await wait(()=>!document.querySelector('.gt_fba_dashboard [role="status"]'));
          if(document.querySelector('.gt_fba_dashboard .alert-danger'))throw new Error('Stale response overwrote the dashboard');
          if(Array.from(document.querySelectorAll('.gt_card strong')).map(e=>e.textContent).join('|')!==baselineMetrics)throw new Error('Old filter response replaced newer metric values');

          if(document.querySelector('.gt_fba_dashboard').scrollWidth>document.querySelector('.gt_fba_dashboard').clientWidth+5)throw new Error('Dashboard overflows viewport');
          console.log('test successful');
        })();'''
        original = ChromeBrowser._wait_code_ok
        def capture(browser, *args, **kwargs):
            if narrow:
                browser._websocket_request('Emulation.setDeviceMetricsOverride', params={'width':390,'height':844,'deviceScaleFactor':1,'mobile':False})
            result = original(browser, *args, **kwargs)
            browser.take_screenshot(prefix='phase5_dashboard_%s_' % ('narrow' if narrow else user.login)).result(timeout=10)
            return result
        with patch.object(ChromeBrowser, '_wait_code_ok', capture):
            self.browser_js('/odoo/action-%s' % action.id, code, login=user.login, timeout=130)

    def test_dashboard_manager(self):
        self.dashboard(self.manager)

    def test_dashboard_operator_narrow(self):
        self.dashboard(self.operator, narrow=True)

    def test_dashboard_auditor(self):
        self.dashboard(self.auditor)
    def test_recovery_form_posting_manager(self):
        # Reuse the existing real stock/receipt/claim fixture helpers in this HttpCase.
        helper = TestRecoveryOperations
        self.s, self.dispatch, self.carton, self.content = self.ready()
        self.s.action_freeze_dispatch()
        self.profile = self.menv['gt.fba.import.profile'].create({'name': 'SYNTHETIC recovery browser', 'company_id': self.company.id})
        c = self.submitted()
        r = self.recovery(c)
        action = self.env['ir.actions.act_window'].create({'name': 'SYNTHETIC recovery browser', 'res_model': r._name, 'res_id': r.id, 'view_mode': 'form'})
        code = r'''(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const err=document.querySelector('.o_error_dialog');if(err)throw new Error(err.innerText);
            const value=fn();if(value)return value;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Recovery workflow timeout: '+document.body.innerText.slice(-3500));};
          const visible=name=>Array.from(document.querySelectorAll('button[name="'+name+'"]')).find(e=>e.offsetParent!==null);
          (await wait(()=>visible('action_submit_for_verification'))).click();
          (await wait(()=>visible('action_verify_recovery'))).click();
          (await wait(()=>visible('action_post_recovery'))).click();
          await wait(()=>visible('action_reverse_recovery'));
          console.log('test successful');
        })();'''
        original = ChromeBrowser._wait_code_ok
        def capture(browser, *args, **kwargs):
            result = original(browser, *args, **kwargs)
            browser.take_screenshot(prefix='phase5_recovery_posted_').result(timeout=10)
            return result
        with patch.object(ChromeBrowser, '_wait_code_ok', capture):
            self.browser_js('/odoo/action-%s' % action.id, code, login=self.manager.login, timeout=130)
        r.invalidate_recordset()
        self.assertEqual(r.state, 'posted')


    def test_dashboard_restricted_company_manager(self):
        from odoo.tests.common import new_test_user
        from .common import PREFIX
        restricted = new_test_user(self.env, login='fba_restricted_dashboard_test', groups=PREFIX+'group_manager',
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)])
        self.dashboard(restricted)


    def test_reversal_posting_manager(self):
        from odoo import Command
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'SYNTHETIC reversal UI','company_id':self.company.id})
        c=self.submitted();original=self.recovery(c)
        original.action_submit_for_verification();original.action_verify_recovery();original.action_post_recovery()
        rev=self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash_reverse','amount':4,
            'external_reference':'SYNTHETIC-BROWSER-REV','source':'SYNTHETIC verified reversal source',
            'reversal_of_id':original.id,'reversal_reason':'SYNTHETIC full correction with explicit units',
            'evidence_ids':[Command.set(c.evidence_ids.ids)],'line_ids':[Command.create({'identity':c.line_ids.identity,
                'quantity':1,'cash_amount':4,'original_line_id':original.line_ids.id,
                'explanation':'SYNTHETIC explicit reversed allocation','source_line_reference':'SYNTHETIC-BROWSER-REV-1'})]})
        action=self.env['ir.actions.act_window'].create({'name':'SYNTHETIC reversal browser','res_model':rev._name,'res_id':rev.id,'view_mode':'form'})
        code=r"""(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            const result=fn();if(result)return result;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Reversal UI timeout');};
          const visible=name=>Array.from(document.querySelectorAll('button[name="'+name+'"]')).find(e=>e.offsetParent!==null);
          (await wait(()=>visible('action_submit_for_verification'))).click();
          (await wait(()=>visible('action_verify_recovery'))).click();
          (await wait(()=>visible('action_post_recovery'))).click();
          await wait(()=>!visible('action_post_recovery'));
          console.log('test successful');
        })();"""
        method=ChromeBrowser._wait_code_ok
        def capture(browser,*args,**kwargs):
            result=method(browser,*args,**kwargs)
            browser.take_screenshot(prefix='phase5_reversal_posted_').result(timeout=10)
            return result
        with patch.object(ChromeBrowser,'_wait_code_ok',capture):
            self.browser_js('/odoo/action-%s'%action.id,code,login=self.manager.login,timeout=130)
        rev.invalidate_recordset();original.invalidate_recordset()
        self.assertEqual((rev.state,original.state,c.actual_net_cash),('posted','fully_reversed',0))


    def test_operator_prepares_cash_draft_in_browser(self):
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'SYNTHETIC operator preparation','company_id':self.company.id})
        c=self.submitted()
        context={'default_claim_id':c.id,'default_company_id':c.company_id.id,'default_currency_id':c.currency_id.id,
            'default_recovery_type':'cash','default_evidence_ids':[(6,0,c.evidence_ids.ids)]}
        action=self.env['ir.actions.act_window'].create({'name':'SYNTHETIC new cash recovery','res_model':'gt.fba.recovery','view_mode':'form','context':str(context)})
        code=r"""(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            const result=fn();if(result)return result;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Draft preparation timeout: '+document.body.innerText.slice(-3000));};
          const fill=(name,value)=>{const input=document.querySelector('.o_field_widget[name="'+name+'"] input,.o_field_widget[name="'+name+'"] textarea');input.value=value;input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));};
          await wait(()=>document.querySelector('.o_field_widget[name="amount"] input'));
          fill('amount','20');
          const tab=await wait(()=>Array.from(document.querySelectorAll('.o_notebook_headers .nav-link')).find(e=>e.textContent.trim()==='Transaction Information'));
          tab.click();await wait(()=>document.querySelector('.o_field_widget[name="external_reference"] input'));
          fill('external_reference','SYNTHETIC-OPERATOR-UI');fill('source','SYNTHETIC payment source entered in the real operator form, no unit evidence.');
          const save=await wait(()=>document.querySelector('.o_form_button_save'));save.click();
          await new Promise(r=>setTimeout(r,250));
          await wait(()=>document.querySelector('.o_field_widget[name="name"]')?.textContent.includes('FBA-RCV-'));
          if(document.querySelector('.o_field_invalid'))throw new Error('Required field validation blocked draft preparation');
          await wait(()=>Array.from(document.querySelectorAll('button[name="action_submit_for_verification"]')).find(e=>e.offsetParent!==null));
          await new Promise(r=>setTimeout(r,500));
          if(document.querySelector('.o_error_dialog'))throw new Error(document.body.innerText);
          console.log('test successful');
        })();"""
        self.browser_js('/odoo/action-%s'%action.id,code,login=self.operator.login,timeout=130)
        record=self.menv['gt.fba.recovery'].search([('external_reference','=','SYNTHETIC-OPERATOR-UI')])
        self.assertEqual((len(record),record.state,record.amount,record.create_uid.id),(1,'draft',20,self.operator.id))
        self.assertEqual(c.actual_net_cash,0)


    def test_auditor_reporting_and_dashboard_drilldown(self):
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'SYNTHETIC report browser','company_id':self.company.id})
        c=self.submitted();r=self.recovery(c)
        r.action_submit_for_verification();r.action_verify_recovery();r.action_post_recovery()
        for mode,selector in [('pivot','.o_pivot table'),('graph','.o_graph_renderer canvas')]:
            view=self.env.ref('gt_amazon_fba_inbound_shortages.recovery_'+mode)
            action=self.env['ir.actions.act_window'].create({'name':'SYNTHETIC actual recovery '+mode,
                'res_model':'gt.fba.recovery','view_mode':mode,'view_id':view.id,'domain':str([('claim_id','=',c.id)])})
            code="""(async()=>{for(let i=0;i<240;i++){
              const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
              if(document.querySelector(%s)){console.log('test successful');return;}
              await new Promise(r=>setTimeout(r,250));
            }throw new Error('Native recovery report did not render: '+document.body.innerText.slice(-2000));})();""" % repr(selector)
            method=ChromeBrowser._wait_code_ok
            def capture(browser,*args,**kwargs):
                result=method(browser,*args,**kwargs)
                browser.take_screenshot(prefix='phase5_report_'+mode+'_').result(timeout=10)
                return result
            with patch.object(ChromeBrowser,'_wait_code_ok',capture):
                self.browser_js('/odoo/action-%s'%action.id,code,login=self.auditor.login,timeout=130)
        action=self.env.ref('gt_amazon_fba_inbound_shortages.action_dashboard')
        self.browser_js('/odoo/action-%s'%action.id,r"""(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            if(fn())return;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Dashboard drill-down timeout');};
          await wait(()=>document.querySelectorAll('.gt_card').length>20);
          const card=Array.from(document.querySelectorAll('.gt_card')).find(e=>e.textContent.includes('Net recovered units'));
          card.click();await wait(()=>document.querySelector('.o_list_view'));
          if(document.querySelector('.o_list_button_add'))throw new Error('Auditor has a business creation button');
          console.log('test successful');
        })();""",login=self.auditor.login,timeout=130)


    def test_real_evidence_upload_verification_pdf_and_zip(self):
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'SYNTHETIC evidence UI','company_id':self.company.id})
        c=self.submitted()
        action=self.env['ir.actions.act_window'].create({'name':'SYNTHETIC evidence upload','res_model':'gt.fba.evidence','view_mode':'form',
            'context':str({'default_claim_id':c.id,'default_company_id':c.company_id.id,'default_category':'additional',
                'default_title':'SYNTHETIC native browser source','default_source':'SYNTHETIC native browser upload. No genuine Amazon transaction.'})})
        self.browser_js('/odoo/action-%s'%action.id,r"""(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            const result=fn();if(result)return result;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Evidence upload timeout: '+document.body.innerText.slice(-2500));};
          const input=await wait(()=>document.querySelector('.o_field_widget[name="upload"] input[type="file"]'));
          const transfer=new DataTransfer();transfer.items.add(new File(['SYNTHETIC native browser upload.'], 'SYNTHETIC-BROWSER-SOURCE.txt',{type:'text/plain'}));
          input.files=transfer.files;input.dispatchEvent(new Event('change',{bubbles:true}));
          await wait(()=>document.querySelector('.o_field_widget[name="filename"] input')?.value==='SYNTHETIC-BROWSER-SOURCE.txt');
          document.querySelector('.o_form_button_save').click();
          await wait(()=>document.querySelector('.o_field_widget[name="name"]')?.textContent.includes('FBA-EVD-'));
          console.log('test successful');
        })();""",login=self.operator.login,timeout=130)
        c.invalidate_recordset(['evidence_ids'])
        evidence=c.evidence_ids.filtered(lambda e:e.filename=='SYNTHETIC-BROWSER-SOURCE.txt')
        self.assertEqual((len(evidence),evidence.status,evidence.uploaded_by.id),(1,'pending',self.operator.id))
        self.assertEqual(bytes(evidence.attachment_id.raw),b'SYNTHETIC native browser upload.')
        action=self.env['ir.actions.act_window'].create({'name':'SYNTHETIC evidence review','res_model':'gt.fba.evidence','res_id':evidence.id,'view_mode':'form'})
        self.browser_js('/odoo/action-%s'%action.id,r"""(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            if(fn())return;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Evidence verification UI timeout');};
          await wait(()=>document.querySelector('button[name="action_verify_evidence"]'));
          document.querySelector('button[name="action_verify_evidence"]').click();
          await wait(()=>document.querySelector('.o_field_widget[name="verified_by"]')?.textContent.trim());
          console.log('test successful');
        })();""",login=self.manager.login,timeout=130)
        evidence.invalidate_recordset();self.assertEqual(evidence.status,'verified')
        action=self.env['ir.actions.act_window'].create({'name':'SYNTHETIC claim export UI','res_model':'gt.fba.claim','res_id':c.id,'view_mode':'form'})
        code=r"""(async()=>{
          const wait=async(fn)=>{for(let i=0;i<320;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            const result=fn();if(result)return result;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Claim export browser timeout');};
          const downloads=[];const send=XMLHttpRequest.prototype.send;
          XMLHttpRequest.prototype.send=function(body){
            if(typeof body==='string' && (body.includes('action_generate_claim_pdf') || body.includes('action_export_claim_package'))){
              this.addEventListener('load',()=>{const result=JSON.parse(this.responseText).result;if(result?.url)downloads.push(result.url);});
            }return send.call(this,body);
          };
          for(const [index,name] of ['action_generate_claim_pdf','action_export_claim_package'].entries()){
            const button=await wait(()=>Array.from(document.querySelectorAll('button[name="'+name+'"]')).find(e=>e.offsetParent!==null));
            button.click();await wait(()=>downloads.length>index);
            const response=await fetch(downloads[index],{credentials:'same-origin'});
            if(!response.ok)throw new Error('Generated export download denied');
            const bytes=new Uint8Array(await response.arrayBuffer());
            if(index===0 && new TextDecoder().decode(bytes.slice(0,5))!=='%PDF-')throw new Error('Invalid downloaded PDF');
            if(index===1 && (bytes[0]!==80 || bytes[1]!==75))throw new Error('Invalid downloaded ZIP');
          }
          XMLHttpRequest.prototype.send=send;
          console.log('test successful');
        })();"""
        method=ChromeBrowser._wait_code_ok
        def capture(browser,*args,**kwargs):
            result=method(browser,*args,**kwargs)
            browser.take_screenshot(prefix='phase5_claim_exports_').result(timeout=10)
            return result
        with patch.object(ChromeBrowser,'_wait_code_ok',capture):
            self.browser_js('/odoo/action-%s'%action.id,code,login=self.manager.login,timeout=180)
        c.invalidate_recordset(['export_ids'])
        self.assertEqual(set(c.export_ids.filtered(lambda e:e.status=='success').mapped('export_type')),{'pdf','zip'})


for _helper in ('batch','row','status','review','prepare','policy','configure','evidence','complete','approved','submitted','recovery'):
    setattr(TestRecoveryUI, _helper, getattr(TestRecoveryOperations, _helper))
