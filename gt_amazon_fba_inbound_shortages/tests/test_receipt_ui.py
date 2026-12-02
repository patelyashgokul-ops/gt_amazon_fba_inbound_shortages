import json

from odoo.tests import tagged
from odoo.tests.common import HttpCase
from odoo.tests.common import new_test_user
from odoo.tools.binary import BinaryBytes

from .common import FbaCase, PREFIX


@tagged('post_install', '-at_install', 'fba_phase2_ui')
class TestReceiptUI(FbaCase, HttpCase):
    def test_private_report_download_scope(self):
        shipment,*_=self.ready();shipment.action_freeze_dispatch()
        profile=self.menv['gt.fba.import.profile'].create({'name':'Private download test profile','company_id':self.company.id})
        wizard=self.menv['gt.fba.import.wizard'].create({'company_id':self.company.id,'account_id':self.account.id,
            'shipment_id':shipment.id,'profile_id':profile.id,'filename':'synthetic_private.csv',
            'upload':BinaryBytes(('Shipment ID,Merchant SKU,Received Quantity\n%s,000SKU-A,8\n'%shipment.amazon_shipment_id).encode()),
            'manual_asof':'2026-11-01 12:00:00','manual_provenance':'Synthetic download fixture'})
        wizard.action_apply()
        attachment=wizard.batch_id.attachment_id
        self.authenticate(self.auditor.login,self.auditor.login)
        response=self.url_open('/web/content/%s?download=true'%attachment.id)
        self.assertEqual(response.status_code,200);self.assertIn(b'000SKU-A',response.content)
        foreign=new_test_user(self.env,login='fba_foreign_download',groups=PREFIX+'group_auditor',company_id=self.other.id)
        self.authenticate(foreign.login,foreign.login)
        response=self.url_open('/web/content/%s?download=true'%attachment.id)
        self.assertIn(response.status_code,(403,404))

    def test_operator_upload_preview_validate_apply(self):
        shipment,*_=self.ready();shipment.action_freeze_dispatch()
        profile=self.menv['gt.fba.import.profile'].create({'name':'Synthetic browser profile','company_id':self.company.id})
        action=self.env['ir.actions.act_window'].create({'name':'Receipt import browser smoke test',
            'res_model':'gt.fba.import.wizard','view_mode':'form','target':'new','context':json.dumps({
                'default_company_id':self.company.id,'default_account_id':self.account.id,'default_shipment_id':shipment.id,
                'default_profile_id':profile.id,'default_manual_asof':'2026-11-01 12:00:00',
                'default_manual_provenance':'Synthetic browser fixture metadata'})})
        code=r"""
        (async()=>{
            const waitFor=async(fn)=>{
                for(let i=0;i<240;i++){
                    const result=fn();if(result)return result;
                    const error=document.querySelector('.o_error_dialog');
                    if(error)throw new Error(error.innerText);
                    await new Promise(r=>setTimeout(r,250));
                }
                throw new Error('Receipt browser workflow timed out: '+document.body.innerText.slice(-2500));
            };
            const input=await waitFor(()=>document.querySelector('.o_field_widget[name="upload"] input[type="file"]'));
            console.log('Receipt upload field rendered');
            const data=new DataTransfer();
            data.items.add(new File([SOURCE],'synthetic_browser_receipt.csv',{type:'text/csv'}));
            input.files=data.files;input.dispatchEvent(new Event('change',{bubbles:true}));
            await waitFor(()=>document.querySelector('.o_field_widget[name="upload"] .o_clear_file_button'));
            console.log('Receipt upload selected');
            (await waitFor(()=>document.querySelector('button[name="action_preview"]'))).click();
            await waitFor(()=>document.body.innerText.includes('Receipt Lines') && document.querySelector('.o_arrow_button_current')?.innerText.includes('Parsed'));
            console.log('Browser uploaded real file; preview rendered without activation');
            document.querySelector('button[name="action_validate"]').click();
            await waitFor(()=>document.querySelector('.o_arrow_button_current')?.innerText.includes('Ready'));
            (await waitFor(()=>document.querySelector('button[name="action_apply"]'))).click();
            await waitFor(()=>document.querySelector('.o_arrow_button_current')?.innerText.includes('Applied'));
            console.log('Browser receipt upload, preview, validate and application succeeded');
            console.log('test successful');
        })();
        """.replace('SOURCE',json.dumps('Shipment ID,Merchant SKU,Received Quantity\n%s,000SKU-A,8\n'%shipment.amazon_shipment_id))
        self.browser_js('/odoo/action-%s'%action.id,code,login=self.operator.login,timeout=100)
        shipment.invalidate_recordset()
        self.assertEqual(shipment.receipt_units,8)
        self.assertEqual(shipment.effective_receipt_id.uploaded_by,self.operator)
        self.assertEqual(shipment.effective_receipt_id.applied_by,self.operator)
