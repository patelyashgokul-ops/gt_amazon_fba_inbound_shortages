from odoo.tests import tagged
from odoo.tests.common import HttpCase

from .common import FbaCase, PREFIX


@tagged('post_install', '-at_install', 'fba_ui')
class TestFbaUI(FbaCase, HttpCase):
    def test_manager_shipment_browser(self):
        shipment,*_=self.ready()
        action=self.env.ref(PREFIX+'action_shipments')
        self.browser_js(f'/odoo/action-{action.id}/{shipment.id}', """
            (async () => {
                const waitFor = async (fn) => {
                    for (let i=0; i<240; i++) {
                        const result=fn(); if (result) return result;
                        await new Promise(r=>setTimeout(r,250));
                    }
                    throw new Error('Shipment form did not render');
                };
                await waitFor(()=>document.querySelector('.o_form_view'));
                const text=document.body.innerText;
                for (const label of ['Shipment Lines','Cartons','Dispatch Sources','Dispatch Review','Internal Notes']) {
                    if (!text.includes(label)) throw new Error('Missing shipment page '+label);
                }
                const freeze=await waitFor(()=>document.querySelector('button[name="action_freeze_dispatch"]'));
                freeze.click();
                await waitFor(()=>document.querySelector('.o_arrow_button_current')?.innerText.includes('Dispatch Frozen') && !document.querySelector('button[name="action_freeze_dispatch"]'));
                if (document.querySelector('.o_error_dialog')) throw new Error('Freeze error dialog');
                console.log('FBA manager form rendered and dispatch froze successfully');
                console.log('test successful');
            })();
        """,login=self.manager.login,timeout=90)
        shipment.invalidate_recordset()
        self.assertEqual(shipment.state,'frozen')

    def test_auditor_list_browser(self):
        self.shipment()
        action=self.env.ref(PREFIX+'action_shipments')
        self.browser_js(f'/odoo/action-{action.id}', """
            (async () => {
                for(let i=0;i<240 && !document.querySelector('.o_list_view');i++)
                    await new Promise(r=>setTimeout(r,250));
                if(!document.querySelector('.o_list_view')) throw new Error('Shipment list missing');
                if(document.querySelector('.o_list_button_add')) throw new Error('Auditor has a create button');
                console.log('FBA auditor read-only list rendered successfully');
                console.log('test successful');
            })();
        """,login=self.auditor.login,timeout=90)
