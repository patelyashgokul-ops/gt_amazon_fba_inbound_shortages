import json
from odoo.tests import tagged
from odoo.tests.common import HttpCase
from .common import FbaCase
from .test_reconciliation import TestReconciliation


@tagged('post_install','-at_install','fba_phase3_ui')
class TestReconciliationUI(FbaCase,HttpCase):
    batch=TestReconciliation.batch
    status=TestReconciliation.status

    def test_manager_review_from_reconciliation_form(self):
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'Synthetic browser Phase 3','company_id':self.company.id})
        self.status('closed');self.batch().action_apply();r=self.s.current_reconciliation_id
        action=self.env['ir.actions.act_window'].create({'name':'Synthetic reconciliation review','res_model':r._name,'res_id':r.id,'view_mode':'form'})
        code=r"""
        (async()=>{
            const waitFor=async(fn)=>{for(let i=0;i<240;i++){
                let found=fn();if(found)return found;
                const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
                await new Promise(r=>setTimeout(r,250));
            }throw new Error('Reconciliation workflow timeout: '+document.body.innerText.slice(-2500));};
            await waitFor(()=>document.querySelector('button[name="action_review"]'));
            if(!document.body.innerText.includes('Shortage Requires Investigation'))throw new Error('Missing classification');
            document.querySelector('button[name="action_review"]').click();
            const decision=await waitFor(()=>document.querySelector('.modal .o_field_widget[name="decision"] select'));
            const ready=Array.from(decision.options).find(o=>o.textContent.includes('Mark Ready'));
            if(!ready)throw new Error('Manager readiness decision not rendered');
            decision.value=ready.value;decision.dispatchEvent(new Event('change',{bubbles:true}));
            const notes=document.querySelector('.modal .o_field_widget[name="notes"] textarea');
            notes.value='Synthetic browser manager reviewed exact reconciliation, no reimbursement entitlement.';
            notes.dispatchEvent(new Event('input',{bubbles:true}));notes.dispatchEvent(new Event('change',{bubbles:true}));
            document.querySelector('.modal button[name="action_record"]').click();
            await waitFor(()=>!document.querySelector('.modal'));
            await waitFor(()=>document.body.innerText.includes('Reviewed for Claim Preparation'));
            console.log('Real browser manager review recorded against exact current reconciliation.');
            console.log('test successful');
        })();
        """
        self.browser_js('/odoo/action-%s'%action.id,code,login=self.manager.login,timeout=100)
        r.invalidate_recordset();self.assertEqual(r.readiness,'ready');self.assertEqual(r.review_id.reconciliation_id,r)
