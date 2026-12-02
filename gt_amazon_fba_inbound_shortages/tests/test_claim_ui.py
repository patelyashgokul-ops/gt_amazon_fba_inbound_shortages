import json
from unittest.mock import patch
from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import HttpCase
from odoo.tests.common import ChromeBrowser
from .common import FbaCase
from .test_claims import TestClaims


@tagged('post_install','-at_install','fba_phase4_ui')
class TestClaimUI(FbaCase, HttpCase):
    batch=TestClaims.batch
    row=TestClaims.row
    status=TestClaims.status
    review=TestClaims.review
    prepare=TestClaims.prepare
    policy=TestClaims.policy
    configure=TestClaims.configure
    evidence=TestClaims.evidence
    complete=TestClaims.complete

    def setUp(self):
        super().setUp()
        self.s,self.dispatch,self.carton,self.content=self.ready()
        self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'SYNTHETIC browser Phase 4','company_id':self.company.id})

    def test_T125_browser_claim_review_approval_submission(self):
        c=self.prepare(); self.configure(c); self.complete(c)
        c.line_ids.write({'approved_qty':2})
        action=self.env['ir.actions.act_window'].create({'name':'SYNTHETIC claim browser workflow','res_model':c._name,'res_id':c.id,'view_mode':'form'})
        code=r"""
        (async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const err=document.querySelector('.o_error_dialog');if(err)throw new Error(err.innerText);
            const result=fn();if(result)return result;
            await new Promise(resolve=>setTimeout(resolve,250));
          }throw new Error('Claim workflow timed out: '+document.body.innerText.slice(-3000));};
          const visible=selector=>Array.from(document.querySelectorAll(selector)).find(e=>e.offsetParent!==null);
          (await wait(()=>visible('button[name="action_start_investigation"]'))).click();
          await wait(()=>!visible('button[name="action_start_investigation"]'));
          (await wait(()=>visible('button[name="action_submit_for_review"]'))).click();
          (await wait(()=>visible('button[name="action_approve_claim"]'))).click();
          const submit=await wait(()=>visible('button[name="action_record_external_submission"]'));
          if(!document.body.innerText.includes('Approved for Submission'))throw new Error('Missing internal approval status');
          submit.click();
          const caseInput=await wait(()=>document.querySelector('.modal .o_field_widget[name="case_id"] input'));
          caseInput.value='000BROWSER-TEST';caseInput.dispatchEvent(new Event('input',{bubbles:true}));caseInput.dispatchEvent(new Event('change',{bubbles:true}));
          const notes=document.querySelector('.modal .o_field_widget[name="reason"] textarea');
          notes.value='SYNTHETIC manual submission provenance entered in real browser. No Amazon call performed.';
          notes.dispatchEvent(new Event('input',{bubbles:true}));notes.dispatchEvent(new Event('change',{bubbles:true}));
          document.querySelector('.modal button[name="action_execute"]').click();
          await wait(()=>!document.querySelector('.modal'));
          await wait(()=>visible('button[name="action_record_response"]'));
          console.log('Real browser claim investigation, manager review, immutable approval and manual case recording succeeded.');
          console.log('test successful');
        })();
        """
        original = ChromeBrowser._wait_code_ok
        def capture(browser, *args, **kwargs):
            result = original(browser, *args, **kwargs)
            browser.take_screenshot(prefix='phase4_claim_submitted_').result(timeout=10)
            return result
        with patch.object(ChromeBrowser, '_wait_code_ok', capture):
            self.browser_js('/odoo/action-%s'%action.id,code,login=self.manager.login,timeout=130)
        c.invalidate_recordset()
        self.assertEqual(c.case_id,'000BROWSER-TEST'); self.assertEqual(c.state,'submitted')
        self.assertEqual(c.submitted_revision_id.approved_qty,2)

    def test_T105_attachment_http_authorization(self):
        c=self.prepare(); e=self.evidence(c)
        attachment=e.attachment_id
        self.authenticate(self.manager.login,self.manager.login)
        response=self.url_open('/web/content/%s?download=true'%attachment.id)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.content,bytes(attachment.raw))
        self.authenticate(None,None)
        self.assertNotEqual(self.url_open('/web/content/%s?download=true'%attachment.id,allow_redirects=False).status_code,200)
        self.authenticate(self.auditor.login,self.auditor.login)
        self.assertEqual(self.url_open('/web/content/%s?download=true'%attachment.id).status_code,200)
        # A company-restricted unrelated manager receives no document bytes.
        self.authenticate(self.operator.login,self.operator.login)
        self.operator.write({'company_ids':[(6,0,self.other.ids)],'company_id':self.other.id})
        self.assertNotEqual(self.url_open('/web/content/%s?download=true'%attachment.id).status_code,200)
