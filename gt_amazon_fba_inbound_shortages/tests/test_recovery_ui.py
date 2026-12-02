"""Real browser dashboards and controlled recovery form, with genuine screenshots."""
from unittest.mock import patch
from odoo.tests import tagged
from odoo.tests.common import HttpCase, ChromeBrowser
from .test_recovery_operations import TestRecoveryOperations
from .common import FbaCase


@tagged('post_install', '-at_install', 'fba_phase5_ui')
class TestRecoveryUI(FbaCase, HttpCase):
    def dashboard(self, user, narrow=False):
        action = self.env.ref('gt_amazon_fba_inbound_shortages.action_dashboard')
        code = r'''(async()=>{
          const wait=async(fn)=>{for(let i=0;i<240;i++){
            const error=document.querySelector('.o_error_dialog');if(error)throw new Error(error.innerText);
            if(fn())return;await new Promise(r=>setTimeout(r,250));
          }throw new Error('Dashboard load timed out: '+document.body.innerText.slice(-3500));};
          await wait(()=>document.querySelectorAll('.gt_card').length>20);
          if(document.querySelector('.gt_fba_dashboard .alert-danger'))throw new Error(document.body.innerText);
          const reset=Array.from(document.querySelectorAll('button')).find(b=>b.textContent.includes('Reset filters'));
          reset.click();await wait(()=>!document.querySelector('.gt_fba_dashboard [role="status"]'));
          if(document.querySelectorAll('.gt_charts article').length!==5)throw new Error('Missing five live charts');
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
