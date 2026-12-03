"""Real concurrent PostgreSQL transactions, with Odoo serialization retries."""
import base64
from datetime import timedelta
from odoo import api, fields, Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from .test_concurrency import TestRealConcurrency
from .test_receipt_concurrency import TestReceiptConcurrency


@tagged('post_install','-at_install','fba_phase4','fba_phase4_concurrency')
class TestClaimConcurrency(TransactionCase):
    _fixtures=TestRealConcurrency._fixtures
    _race=TestRealConcurrency._race
    receipt_fixture=TestReceiptConcurrency.fixture

    def fixture(self, review=False):
        f=self.receipt_fixture()
        with self.registry._db.cursor() as cr:
            env=api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']],'tracking_disable':True})
            s=env['gt.fba.shipment'].browse(f['shipment'])
            # Reject the duplicate pending source so exact-version readiness is valid.
            env['gt.fba.import.batch'].browse(f['batches'][1]).action_reject()
            s._observe_status('closed',fields.Datetime.now(),'SYNTHETIC concurrent manager observation.',True)
            env['gt.fba.import.batch'].browse(f['batches'][0]).action_apply()
            r=s.current_reconciliation_id
            r._record_review('ready','SYNTHETIC current version review.','unknown',f['user'])
            if review:
                c=env['gt.fba.claim'].browse(s.action_prepare_claim()['res_id'])
                c.write({'manager_id':f['user'],'investigation_notes':'SYNTHETIC concurrency claim.'})
                p=env['gt.fba.policy'].create({'company_id':f['company'],'name':'SYNTHETIC RACE POLICY',
                    'account_id':s.account_id.id,'marketplace_identifier':s.marketplace_identifier,
                    'effective_start':'2020-01-01','revision':'SYNTHETIC-RACE','anchor_type':'other',
                    'earliest_offset':0,'latest_offset':20,'timezone':'UTC','source_reference':'SYNTHETIC TEST VALUES ONLY',
                    'source_url':'https://example.invalid/synthetic',
                    'requirement_ids':[Command.create({'company_id':f['company'],'name':'SYNTHETIC ownership','category':'ownership'})]})
                p.action_verify_policy(); c._set_deadline(fields.Date.today()-timedelta(days=1),'SYNTHETIC anchor verified.')
                e=env['gt.fba.evidence'].create({'company_id':f['company'],'claim_id':c.id,'category':'ownership',
                    'title':'SYNTHETIC TEST DOCUMENT','filename':'synthetic.txt','upload':base64.b64encode(b'SYNTHETIC TEST ONLY'),
                    'source':'SYNTHETIC original fixture','external_share':True})
                e.action_verify_evidence(); c.checklist_ids.write({'evidence_ids':[Command.set(e.ids)]}); c.checklist_ids.action_verify_requirement()
                c.line_ids.write({'approved_qty':3}); c.action_submit_for_review();f['claim']=c.id
            cr.commit()
        return f

    def test_T06_concurrent_claim_creation(self):
        f=self.fixture()
        action=lambda env:env['gt.fba.shipment'].browse(f['shipment']).action_prepare_claim()
        result=self._race(f,[action,action]);self.assertEqual([r[0] for r in result],['committed','committed'])
        with self.registry._db.cursor() as cr:
            cr.execute('SELECT count(*) FROM gt_fba_claim WHERE shipment_id=%s',[f['shipment']]);self.assertEqual(cr.fetchone()[0],1)

    def test_T60_concurrent_claim_approval(self):
        f=self.fixture(review=True)
        action=lambda env:env['gt.fba.claim'].browse(f['claim']).action_approve_claim()
        result=self._race(f,[action,action]);self.assertEqual([r[0] for r in result],['committed','committed'])
        with self.registry._db.cursor() as cr:
            cr.execute('SELECT number,approved_qty FROM gt_fba_claim_revision WHERE claim_id=%s',[f['claim']]);self.assertEqual(cr.fetchall(),[(1,3)])

    def test_release_concurrent_scheduled_followup(self):
        f = self.fixture(review=True)
        with self.registry._db.cursor() as cr:
            env = api.Environment(cr,f['user'],{'allowed_company_ids':[f['company']]})
            env['gt.fba.claim'].browse(f['claim'])._put({'next_followup':fields.Date.today()})
            cr.commit()
        action = lambda env: env['gt.fba.claim']._cron_claim_reminders()
        result = self._race(f,[action,action])
        self.assertEqual([row[0] for row in result],['committed','committed'])
        with self.registry._db.cursor() as cr:
            cr.execute("SELECT count(*) FROM mail_activity WHERE res_model='gt.fba.claim' AND res_id=%s AND summary LIKE %s",
                       [f['claim'],'FBA:%s:followup-%%'%f['claim']])
            self.assertEqual(cr.fetchone()[0],1)
