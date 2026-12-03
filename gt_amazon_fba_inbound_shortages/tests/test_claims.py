"""Phase 4 synthetic acceptance. Grouped assertions map to T01–T126 in .test traceability."""
import base64
import io
import json
import logging
import zipfile
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools.pdf import PdfFileReader
from .common import FbaCase
from .test_reconciliation import TestReconciliation
from .test_reconciliation_demo import TestReconciliationDemo
from ..models.claim_tools import digest, window, local_date, document_type, safe_name, csv_bytes, canonical


@tagged('post_install', '-at_install', 'fba_phase4')
class TestClaims(FbaCase):
    batch = TestReconciliation.batch
    row = TestReconciliation.row
    status = TestReconciliation.status
    review = TestReconciliation.review

    def setUp(self):
        super().setUp()
        self.s, self.dispatch, self.carton, self.content = self.ready()
        self.s.action_freeze_dispatch()
        self.profile = self.menv['gt.fba.import.profile'].create({'name': 'SYNTHETIC Phase 4', 'company_id': self.company.id})

    def prepare(self, qty=8):
        self.status()
        self.batch(qty=qty).action_apply()
        r = self.s.current_reconciliation_id
        if r.shortage_units:
            self.review(r)
        action = self.s.action_prepare_claim()
        c = self.menv['gt.fba.claim'].browse(action['res_id'])
        c.write({'manager_id': self.manager.id, 'investigation_notes': 'SYNTHETIC TEST: checked source discrepancy, documents and identity.'})
        return c

    def policy(self, account=False, **extra):
        vals = {'name': 'SYNTHETIC TEST POLICY — NOT AMAZON RULES', 'company_id': self.company.id,
            'marketplace_identifier': self.account.marketplace_identifier, 'account_id': self.account.id if account else False,
            'effective_start': '2020-01-01', 'revision': 'SYNTHETIC-1', 'anchor_type': 'other',
            'earliest_offset': 0, 'latest_offset': 45, 'timezone': 'UTC',
            'source_url': 'https://example.invalid/synthetic-policy',
            'source_reference': 'SYNTHETIC TEST FIXTURE. These offsets are not an Amazon policy.',
            'requirement_ids': [Command.create({'company_id': self.company.id, 'name': 'SYNTHETIC '+cat,
                'category': cat, 'scope': 'claim'}) for cat in ('ownership', 'packing', 'tracking', 'receipt', 'delivery')]}
        vals.update(extra)
        return self.menv['gt.fba.policy'].create(vals)

    def configure(self, c, **extra):
        p = self.policy(**extra)
        p.action_verify_policy()
        c._set_deadline(fields.Date.today() - timedelta(days=5), 'SYNTHETIC TEST anchor verified by manager; not an actual delivery record.')
        return p

    def evidence(self, c, category='ownership', **extra):
        vals = {'claim_id': c.id, 'company_id': c.company_id.id, 'category': category,
            'title': 'SYNTHETIC TEST DOCUMENT — '+category, 'filename': category+'.txt',
            'source': 'Synthetic automated test fixture; not issued by Amazon, supplier or carrier.',
            'upload': base64.b64encode(('SYNTHETIC TEST DATA ONLY\n'+category).encode()), 'external_share': True}
        vals.update(extra)
        return self.menv['gt.fba.evidence'].create(vals)

    def complete(self, c, count=5):
        for req in c.checklist_ids[:count]:
            if req.status == 'verified':
                continue
            e = self.evidence(c, req.category)
            e.action_verify_evidence()
            req.write({'evidence_ids': [Command.set(e.ids)]})
            req.action_verify_requirement()

    def approved(self):
        c = self.prepare()
        self.configure(c)
        self.complete(c)
        c.line_ids.write({'approved_qty': 2})
        c.action_submit_for_review()
        c.action_approve_claim()
        return c

    def assert_blocked(self, error, call):
        with self.assertRaises(error), self.env.cr.savepoint():
            call()

    def test_release_native_inline_edits_retain_child_guards(self):
        c=self.prepare();self.configure(c)
        line=c.line_ids
        c.write({'line_ids':[Command.update(line.id,{'approved_qty':1})]})
        self.assertEqual(line.approved_qty,1)
        self.assert_blocked(AccessError,lambda:c.with_user(self.operator).write({
            'line_ids':[Command.update(line.id,{'approved_qty':2})]}))
        self.assert_blocked(AccessError,lambda:c.write({'line_ids':[Command.update(line.id,{'unit_cost':999})]}))
        evidence=self.evidence(c);evidence.action_verify_evidence()
        req=c.checklist_ids.filtered(lambda r:r.category=='ownership')
        c.write({'checklist_ids':[Command.update(req.id,{'evidence_ids':[Command.set(evidence.ids)]})]})
        req.action_verify_requirement();self.assertEqual(req.status,'verified')
        self.assert_blocked(AccessError,lambda:c.with_user(self.auditor).write({
            'line_ids':[Command.update(line.id,{'proposed_qty':1})]}))
        for command in (Command.clear(),Command.set(line.ids),Command.link(line.id),
                        Command.unlink(line.id),Command.delete(line.id),Command.create({'approved_qty':1})):
            self.assert_blocked(AccessError,lambda command=command:c.write({'line_ids':[command]}))
        line.write({'approved_qty':2});self.complete(c);c.action_submit_for_review();c.action_approve_claim()
        self.assert_blocked(UserError,lambda:c.write({'line_ids':[Command.update(line.id,{'approved_qty':1})]}))
        self.assertEqual(c.revision_id.approved_qty,2)

    def test_release_inline_ownership_and_atomic_rollback(self):
        c=self.prepare();self.configure(c);line=c.line_ids;req=c.checklist_ids[:1]
        with self.assertRaises(AccessError):
            c.write({'line_ids':[Command.update(line.id,{'proposed_qty':1})],
                'checklist_ids':[Command.update(req.id,{'status':'verified'})]})
        line.invalidate_recordset();self.assertEqual(line.proposed_qty,2)
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        other=self.prepare()
        self.assert_blocked(AccessError,lambda:c.write({'line_ids':[Command.update(other.line_ids.id,{'approved_qty':1})]}))
        self.assertEqual(other.line_ids.claim_id,other);self.assertEqual(c.line_ids,line)

    def test_T01_T05_T07_creation_idempotent_identity(self):
        c = self.prepare()
        self.assertEqual(c.id, self.s.action_prepare_claim()['res_id'])
        self.assertEqual((c.original_shortage, c.proposed_qty, c.exposure), (2, 2, 10))
        self.assertEqual(c.line_ids.identity, c.reconciliation_id.shortage_line_ids.canonical_identity)
        self.assertEqual(c.review_id, c.reconciliation_id.review_id)
        self.assertEqual(self.s.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).action_prepare_claim()['res_id'],c.id)
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.claim'].create({'shipment_id': self.s.id}))

    def test_T02_T03_T04_creation_guards(self):
        self.status(); self.batch(qty=10).action_apply()
        self.assert_blocked(UserError, self.s.action_prepare_claim)
        b=self.batch(qty=8, asof='2026-11-02 12:00:00')
        b.review_reason='Synthetic documented receipt correction'; b.action_manager_apply()
        self.assert_blocked(UserError, self.s.action_prepare_claim)
        r = self.s.current_reconciliation_id; self.review(r)
        self.status('receiving')
        self.assert_blocked(UserError, self.s.action_prepare_claim)

    def test_T08_T15_quantity_cost_and_frozen_facts(self):
        c = self.prepare(); l = c.line_ids
        for vals in ({'proposed_qty': 3}, {'approved_qty': 3}, {'proposed_qty': -1}, {'proposed_qty': 1.5}, {'approved_qty': float('nan')}, {'excluded_qty': 1, 'proposed_qty': 1}):
            self.assert_blocked(ValidationError, lambda vals=vals: l.write(vals))
        l.write({'proposed_qty': 1, 'approved_qty': 1, 'excluded_qty': 1, 'exclusion_reason': 'SYNTHETIC documented exclusion.'})
        self.assertEqual((c.approved_qty, c.excluded_qty, c.cost_basis, c.exposure), (1, 1, 5, 10))
        self.product.standard_price = 100
        self.assertEqual(l.unit_cost, 5)
        self.assert_blocked(AccessError, lambda: l.write({'unit_cost': 99}))
        self.assertEqual(l.cost_basis, c.currency_id.round(l.approved_qty*l.unit_cost))

    def test_T16_T19_policy_selection_version_and_overlap(self):
        c = self.prepare(); p = self.policy(); specific = self.policy(account=True, revision='SYNTHETIC-SPECIFIC')
        self.assertEqual(self.menv['gt.fba.policy']._select(c), specific)
        self.assert_blocked(ValidationError, lambda: self.policy(revision='OVERLAP'))
        specific.action_verify_policy()
        self.assert_blocked(UserError, lambda: specific.write({'latest_offset': 99}))
        self.assert_blocked(AccessError, lambda: specific.requirement_ids.write({'name': 'altered'}))
        self.assert_blocked(AccessError, lambda: p.write({'verification': 'verified'}))
        self.assert_blocked(AccessError, lambda: self.policy(verification='verified'))

    def test_T20_T29_date_engine_boundaries(self):
        self.assertEqual(window(date(2024, 1, 31), 0, 1, 'months'), (date(2024,1,31), date(2024,2,29)))
        self.assertEqual(window(date(2023,1,31), 0, 1, 'months')[1], date(2023,2,28))
        self.assertEqual(window(date(2024,2,28), 0, 2, inclusive_start=False, inclusive_end=False), (date(2024,2,29), date(2024,2,29)))
        self.assertEqual(local_date('America/Los_Angeles', datetime(2026,12,2,1,tzinfo=timezone.utc)), date(2026,12,1))
        self.assert_blocked(ValueError, lambda: window(None, 0, 1))
        self.assert_blocked(ValidationError, lambda: self.policy(earliest_offset=50, latest_offset=1))
        c = self.prepare(); p = self.policy()
        self.assertTrue(c.deadline_unknown); self.assertEqual(c.evidence_pct, 0)
        c._set_deadline(fields.Date.today()-timedelta(days=5), 'SYNTHETIC unverified policy anchor.')
        self.assertEqual(c.deadline_status, 'policy')
        self.assert_blocked(UserError, c.action_submit_for_review)

    def test_T22_T23_T28_T29_unknown_early_expired(self):
        c = self.prepare(); p = self.policy(earliest_offset=10, latest_offset=15); p.action_verify_policy()
        c._put({'policy_id': p.id})
        self.assertEqual(c.deadline_status, 'anchor')
        c._set_deadline(fields.Date.today(), 'SYNTHETIC anchor today.')
        self.assertEqual(c.deadline_status, 'early'); self.assert_blocked(UserError, c.action_submit_for_review)
        c._set_deadline(fields.Date.today()-timedelta(days=40), 'SYNTHETIC expired anchor.')
        self.assertEqual(c.deadline_status, 'passed'); self.assert_blocked(UserError, c.action_submit_for_review)

    def test_T31_T33_reminders_idempotent_cleanup(self):
        c = self.prepare()
        self.menv['gt.fba.claim']._cron_claim_reminders()
        self.menv['gt.fba.claim']._cron_claim_reminders()
        self.assertEqual(len(c.activity_ids.filtered(lambda a: 'verify-deadline' in (a.summary or ''))),1)
        self.configure(c, latest_offset=6)
        self.menv['gt.fba.claim']._cron_claim_reminders(); self.menv['gt.fba.claim']._cron_claim_reminders()
        self.assertFalse(c.activity_ids.filtered(lambda a: 'verify-deadline' in (a.summary or '')))
        self.assertEqual(len(c.activity_ids.filtered(lambda a: 'deadline-' in (a.summary or ''))),1)
        c._decision('cancel', 'SYNTHETIC cancellation reason'); self.assertFalse(c.activity_ids)

    def test_T34_T39_upload_validation_and_hash(self):
        c = self.prepare(); e = self.evidence(c)
        self.assertEqual(e.checksum, digest(e.attachment_id.raw)); self.assertFalse(e.attachment_id.public)
        for filename, data in [('empty.txt', b''), ('bad.pdf', b'not a PDF'), ('bad.png', b'not png'), ('bad.csv', b'<script>alert(1)</script>'), ('bad.exe', b'MZxxx'), ('bad.zip', b'PKxxx'), ('../bad.txt', b'X')]:
            self.assert_blocked(ValidationError, lambda filename=filename, data=data: self.evidence(c, filename=filename, upload=base64.b64encode(data)))
        self.assert_blocked(ValueError, lambda: document_type(b'x'*100,'large.txt',10))
        self.assertEqual(e.status, 'pending')

    def test_T40_T46_T54_T119_T120_checklist_percentage(self):
        c = self.prepare(); self.assertEqual(c.evidence_pct,0)
        self.configure(c); self.complete(c,count=4)
        self.assertEqual((c.evidence_pct,c.missing_count),(80,1))
        self.assert_blocked(UserError,c.action_submit_for_review)
        self.complete(c,count=5)
        self.assertEqual((c.evidence_pct,c.missing_count),(100,0))
        req = c.checklist_ids[0]; e = self.evidence(c,'ownership')
        req.write({'evidence_ids':[Command.set(e.ids)]})
        self.assertEqual(c.evidence_pct,80)
        e._reject('SYNTHETIC unreadable document')
        self.assertEqual(c.evidence_pct,80)
        self.assert_blocked(UserError,req.action_verify_requirement)
        self.assert_blocked(ValidationError,lambda: c.checklist_ids[-1].write({'evidence_ids':[Command.set(c.evidence_ids[:1].ids)]}))

    def test_T47_T48_policy_alternative_controls(self):
        c=self.prepare(); self.configure(c)
        req=c.checklist_ids[0]
        self.assert_blocked(AccessError,lambda:req.write({'status':'exception','waiver_reason':'bypass'}))
        w=self.menv['gt.fba.claim.wizard'].create({'claim_id':c.id,'company_id':c.company_id.id,'operation':'exception','reason':'Synthetic unsupported exception','requirement_id':req.id})
        self.assert_blocked(UserError,w.action_execute)

    def test_T49_T50_T61_history_immutability(self):
        c=self.approved(); rev=c.revision_id; e=rev.evidence_ids[0]
        self.assert_blocked(AccessError,lambda:e.write({'title':'forged'}))
        self.assert_blocked(AccessError,lambda:e.attachment_id.write({'raw':b'forged'}))
        self.assert_blocked(AccessError,e.attachment_id.unlink)
        self.assert_blocked(AccessError,lambda:rev.write({'snapshot':{}}))
        self.assert_blocked(AccessError,rev.unlink)
        replacement=self.evidence(c,e.category,supersedes_id=e.id)
        self.assertEqual(bytes(e.attachment_id.raw),('SYNTHETIC TEST DATA ONLY\n'+e.category).encode())
        self.assertEqual(c.state,'evidence_pending'); self.assertEqual(rev.status,'withdrawn')
        self.assert_blocked(UserError,c.action_submit_for_review)
        replacement.action_verify_evidence()
        req=c.checklist_ids.filtered(lambda r:e in r.evidence_ids)
        req.write({'evidence_ids':[Command.set(replacement.ids)]});req.action_verify_requirement()
        c.action_submit_for_review();c.action_approve_claim()
        self.assertIn(replacement,c.revision_id.evidence_ids);self.assertNotIn(e,c.revision_id.evidence_ids)
        self.assertIn(e,rev.evidence_ids)

    def test_T52_T59_T58_approval_revision(self):
        c=self.approved(); r=c.revision_id; c.action_approve_claim()
        self.assertEqual(len(c.revision_ids),1)
        self.assertEqual(r.fingerprint,digest(canonical(r.snapshot).encode()))
        self.assertEqual(r.snapshot['reconciliation_id'],c.reconciliation_id.id)
        self.assertEqual(r.snapshot['lines'][0]['approved_qty'],2)
        self.assertEqual(c.external_status,'none'); self.assertFalse(c.case_id)
        self.assert_blocked(AccessError,lambda:c.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).action_approve_claim())
        self.assert_blocked(UserError,lambda:c.line_ids.write({'approved_qty':1}))

    def test_T62_rejection_and_return(self):
        c=self.approved(); r=c.revision_id
        self.assert_blocked(UserError,lambda:c._decision('reject',''))
        c._decision('return','SYNTHETIC correction required')
        self.assertEqual((c.state,r.status),('investigating','withdrawn'))
        self.assertEqual(len(c.revision_ids),1)

    def test_T63_T67_new_receipt_invalidates_unsubmitted(self):
        c=self.approved(); r=c.revision_id; before=r.snapshot
        self.batch(qty=9,asof='2026-11-02 12:00:00').action_apply()
        self.assertTrue(c.stale); self.assertEqual(r.status,'withdrawn')
        self.assertEqual(c.action_export_claim_package()['tag'],'display_notification')
        self.assert_blocked(UserError,c.action_submit_for_review)
        self.review(self.s.current_reconciliation_id)
        c.action_refresh_claim_from_reconciliation()
        self.assertFalse(c.stale); self.assertEqual(c.proposed_qty,1); self.assertEqual(c.approved_qty,0)
        self.assertEqual(r.snapshot,before); self.assertEqual(len(self.s.claim_ids),1)

    def test_T65_T88_T92_T97_submitted_source_change(self):
        c=self.approved(); rev=c.revision_id
        self.assert_blocked(AccessError,lambda:c.with_user(self.operator).with_context(allowed_company_ids=[self.company.id])._record_submission('000001',fields.Date.today(),'Synthetic'))
        c._record_submission('000001',fields.Date.today(),'SYNTHETIC manually submitted test case; no Amazon call.')
        self.assertEqual(c.case_id,'000001'); self.assertEqual(c.external_status,'open')
        self.batch(qty=9,asof='2026-11-02 12:00:00').action_apply()
        self.assertEqual(c.submitted_revision_id,rev); self.assertEqual(rev.approved_qty,2)
        self.assertTrue(c.material_changes); self.assertTrue(c.activity_ids.filtered(lambda a:'material-source' in a.summary))
        self.assert_blocked(UserError,c.action_refresh_claim_from_reconciliation)
        self.assertEqual(c.case_id,'000001'); self.assertEqual(self.s.action_prepare_claim()['res_id'],c.id)

    def test_T68_T87_pdf_zip_actual_integrity(self):
        c=self.approved(); c.action_generate_claim_pdf(); c.action_export_claim_package()
        export=c.export_ids.filtered(lambda e:e.export_type=='zip'); raw=bytes(export.attachment_id.raw)
        self.assertEqual(digest(raw),export.checksum)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names=z.namelist(); prefix=c.name+'/'
            self.assertTrue(z.read(prefix+'00_Claim_Summary.pdf').startswith(b'%PDF-'))
            reader=PdfFileReader(io.BytesIO(z.read(prefix+'00_Claim_Summary.pdf')))
            text=' '.join(page.extract_text() for page in reader.pages)
            self.assertIn('Approvedunits:2', ''.join(text.split()))
            self.assertIn('10.00',text)
            self.assertIn('not an Amazon-issued document',text)
            manifest=json.loads(z.read(prefix+'08_Evidence_Manifest.json'))
            self.assertEqual(manifest['revision_fingerprint'],c.revision_id.fingerprint)
            for item in manifest['evidence']:
                self.assertEqual(digest(z.read(item['archive_path'])),item['checksum'])
                self.assertEqual(z.read(item['archive_path']),bytes(self.menv['gt.fba.evidence'].browse(item['id']).attachment_id.raw))
            for row in z.read(prefix+'09_SHA256SUMS.txt').decode().splitlines():
                checksum,path=row.split('  ',1); self.assertEqual(digest(z.read(prefix+path)),checksum)
            self.assertTrue(all(not n.startswith('/') and '..' not in n and '\\' not in n for n in names))
        count=len(c.export_ids); c.action_export_claim_package(); self.assertEqual(len(c.export_ids),count)
        evidence_dir=Path(__file__).resolve().parents[1]/'.test'/'phase4_samples'
        evidence_dir.mkdir(exist_ok=True)
        (evidence_dir/'synthetic_claim.zip').write_bytes(raw)
        (evidence_dir/'synthetic_claim.pdf').write_bytes(bytes(c.export_ids.filtered(lambda e:e.export_type=='pdf').attachment_id.raw))
        (evidence_dir/'integrity.json').write_text(json.dumps({'zip_sha256':digest(raw),'entries':names,'manifest':manifest},indent=2))
        logging.getLogger(__name__).info('REAL PDF AND ZIP GENERATED: %s SHA256=%s',evidence_dir, digest(raw))

    def test_T51_T86_integrity_failure_and_render_failure(self):
        c=self.approved()
        e=c.revision_id.evidence_ids[0]
        self.env.cr.execute('UPDATE gt_fba_evidence SET checksum=%s WHERE id=%s',['0'*64,e.id]); e.invalidate_recordset()
        self.assertEqual(c.action_export_claim_package()['tag'],'display_notification')
        self.assertFalse(c.export_ids.filtered(lambda e:e.status=='success'))
        self.assertTrue(c.event_ids.filtered(lambda e:e.event_type=='integrity'))
        self.env.cr.execute('UPDATE gt_fba_evidence SET checksum=%s WHERE id=%s',[digest(e.attachment_id.raw),e.id]); e.invalidate_recordset()
        with patch.object(type(c),'_pdf',side_effect=UserError('Synthetic renderer failure')):
            self.assertEqual(c.action_export_claim_package()['tag'],'display_notification')
        self.assertFalse(c.export_ids.filtered(lambda e:e.status=='success'))

    def test_T78_T79_T83_export_names_and_csv(self):
        self.assertTrue(csv_bytes([['=1+1',' +CMD','@SUM(A1)','normal']]).decode('utf-8-sig').startswith("'=1+1,' +CMD,'@SUM"))
        for name in ('../x','a/b','C:evil','a\\b','..'):
            self.assert_blocked(ValueError,lambda name=name:safe_name(name))
        c=self.prepare(); self.configure(c); self.complete(c)
        extra=self.evidence(c,filename='ownership.txt'); extra.action_verify_evidence()
        c.line_ids.write({'approved_qty':2}); c.action_submit_for_review(); c.action_approve_claim()
        self.assertEqual(len(c.revision_id.evidence_ids.filtered(lambda e:e.filename=='ownership.txt')),2)
        c.action_export_claim_package()
        with zipfile.ZipFile(io.BytesIO(bytes(c.export_ids.filtered(lambda e:e.export_type=='zip' and e.status=='success').attachment_id.raw))) as archive:
            names=archive.namelist()
            self.assertEqual(len(names),len(set(n.casefold() for n in names)))
            self.assertEqual(len([n for n in names if n.endswith('_ownership.txt')]),2)

    def test_T89_T91_T98_submission_correction_cancellation(self):
        c=self.prepare(); self.assert_blocked(UserError,lambda:c._record_submission('000007',fields.Date.today(),'Synthetic'))
        self.configure(c); self.complete(c); c.line_ids.write({'approved_qty':2}); c.action_submit_for_review(); c.action_approve_claim()
        self.assert_blocked(UserError,lambda:c._record_submission('000007',fields.Date.today()+timedelta(days=1),'Synthetic'))
        c._record_submission('000007',fields.Date.today(),'SYNTHETIC submission manually recorded.')
        self.menv['gt.fba.claim.wizard'].create({'claim_id':c.id,'company_id':c.company_id.id,'operation':'correct_case','reason':'SYNTHETIC transcription correction','case_id':'000008'}).action_execute()
        self.assertEqual(c.case_id,'000008'); self.assertTrue(c.event_ids.filtered(lambda e:e.event_type=='correction'))
        c._decision('cancel','SYNTHETIC documented case withdrawal, not external confirmation.')
        self.assertEqual(c.case_id,'000008'); self.assertEqual(c.submitted_revision_id.status,'submitted')

    def test_T93_T96_additional_evidence_external_decision(self):
        c=self.approved(); c._record_submission('000009',fields.Date.today(),'SYNTHETIC submission')
        rev=c.submitted_revision_id; fingerprint=rev.fingerprint
        w=self.menv['gt.fba.claim.wizard'].create({'claim_id':c.id,'company_id':c.company_id.id,'operation':'additional',
            'reason':'SYNTHETIC Amazon response requests another packing record.','external_reference':'SYNTHETIC-RESPONSE-01',
            'next_followup':fields.Date.today()+timedelta(days=2),'requested_category':'additional','owner_id':self.manager.id})
        w.action_execute(); self.assertEqual(c.state,'additional'); self.assertEqual(c.submitted_revision_id,rev)
        self.assertEqual(rev.fingerprint,fingerprint); self.assertEqual(len(self.s.claim_ids),1)
        e=self.evidence(c,'correspondence'); e.action_verify_evidence()
        w.write({'operation':'response','external_status':'approved','evidence_id':e.id,'reason':'SYNTHETIC verified external response, no cash receipt.'})
        w.action_execute(); self.assertEqual(c.external_status,'approved'); self.assertNotEqual(c.state,'resolved')
        w.write({'external_status':'rejected','reason':'SYNTHETIC Amazon-reported rejection; no duplicate claim or recovery.'})
        w.action_execute();self.assertEqual(c.external_status,'rejected')
        self.assertEqual(self.s.action_prepare_claim()['res_id'],c.id);self.assertEqual(len(self.s.claim_ids),1)

    def test_T99_T113_security_direct_orm_and_companies(self):
        c=self.prepare(); e=self.evidence(c)
        for user in (self.operator,self.auditor):
            self.assert_blocked(AccessError,lambda user=user:c.with_user(user).with_context(allowed_company_ids=[self.company.id]).write({'state':'approved'}))
            self.assert_blocked(AccessError,lambda user=user:e.with_user(user).with_context(allowed_company_ids=[self.company.id]).write({'status':'verified'}))
        self.assert_blocked(AccessError,lambda:c.line_ids.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).write({'approved_qty':1}))
        self.assert_blocked(AccessError,lambda:self.menv['gt.fba.evidence'].with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]).create({}))
        self.assert_blocked(AccessError,lambda:e.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).action_verify_evidence())
        self.assert_blocked(AccessError,lambda:self.menv['gt.fba.claim.revision'].with_context(default_status='submitted',approved=True).create({'claim_id':c.id}))
        self.assert_blocked(AccessError,lambda:c.event_ids.write({'summary':'forged'}))
        self.assert_blocked(AccessError,lambda:c.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]).action_generate_claim_pdf())
        self.assert_blocked(AccessError,lambda:e.attachment_id.write({'company_id':self.other.id}))
        self.assert_blocked(AccessError,lambda:e.attachment_id.write({'public':True}))
        foreign=c.with_context(allowed_company_ids=[self.other.id])
        self.assert_blocked(AccessError,lambda:foreign.read(['name']))
        self.assert_blocked(AccessError,lambda:e.with_context(allowed_company_ids=[self.other.id]).read(['title']))
        self.assert_blocked(AccessError,lambda:c.line_ids.with_context(allowed_company_ids=[self.other.id]).read(['identity']))
        self.assert_blocked(AccessError,lambda:e.attachment_id.with_context(allowed_company_ids=[self.other.id]).raw)

    def test_T114_T116_T121_T124_no_stock_or_accounting_mutation(self):
        frozen=self.s.snapshot; fingerprint=self.s.fingerprint
        moves=self.env['stock.move'].search_count([])
        quants=[(q.id,q.quantity,q.reserved_quantity) for q in self.env['stock.quant'].search([])]
        accounting=self.env['account.move'].search_count([]) if 'account.move' in self.env else None
        c=self.prepare()
        r=c.reconciliation_id; facts=[(l.id,l.shortage_qty,l.unit_cost) for l in r.line_ids]
        receipts=[(b.id,b.raw_checksum,bytes(b.attachment_id.raw)) for b in self.s.receipt_import_ids]
        self.configure(c);self.complete(c);c.line_ids.write({'approved_qty':2})
        c.action_submit_for_review();c.action_approve_claim()
        self.assertEqual((self.s.snapshot,self.s.fingerprint),(frozen,fingerprint))
        self.assertEqual(self.env['stock.move'].search_count([]),moves)
        self.assertEqual([(q.id,q.quantity,q.reserved_quantity) for q in self.env['stock.quant'].search([])],quants)
        if accounting is not None:self.assertEqual(self.env['account.move'].search_count([]),accounting)
        self.assertEqual([(l.id,l.shortage_qty,l.unit_cost) for l in r.line_ids],facts)
        self.assertEqual([(b.id,b.raw_checksum,bytes(b.attachment_id.raw)) for b in self.s.receipt_import_ids],receipts)
        self.assertFalse(c.submission_date)
        self.assertFalse(self.env['gt.fba.recovery'].search([('claim_id', '=', c.id)]))

    def test_T02_incomplete_coverage(self):
        r=TestReconciliation.partial(self)
        self.assertEqual(r.coverage_status,'incomplete')
        self.assert_blocked(UserError,r.shipment_id.action_prepare_claim)

    def test_T15_currency_rounding_fractional_cost(self):
        other=self.shipment(); l=self.line(other,10); self.pack(l)
        l.write({'use_alternative_cost':True,'proposed_unit_cost':1.23,'cost_review_note':'SYNTHETIC verified fractional unit cost.'})
        self.approve(other); other.action_prepare_dispatch(); other.action_freeze_dispatch()
        self.s=other; c=self.prepare()
        c.line_ids.write({'approved_qty':2})
        self.assertEqual(c.cost_basis,self.company.currency_id.round(2*1.23))

    def test_T36_T80_upload_package_limits(self):
        c=self.prepare(); self.account.evidence_max_mb=1
        self.assert_blocked(ValidationError,lambda:self.evidence(c,upload=base64.b64encode(b'X'*(1024*1024+1))))
        self.configure(c); self.complete(c)
        for i in range(2):
            self.evidence(c,'additional',filename='large%s.txt'%i,upload=base64.b64encode(b'SYNTHETIC TEST ONLY\n'+b'X'*600000)).action_verify_evidence()
        c.line_ids.write({'approved_qty':2});c.action_submit_for_review();c.action_approve_claim()
        self.account.package_max_files=4
        self.assertEqual(c.action_export_claim_package()['tag'],'display_notification')
        self.assertFalse(c.export_ids.filtered(lambda e:e.status=='success'))
        self.account.write({'package_max_files':200,'package_max_mb':1})
        self.assertEqual(c.action_export_claim_package()['tag'],'display_notification')
        self.assertFalse(c.export_ids.filtered(lambda e:e.status=='success'))
        self.assert_blocked(ValidationError,lambda:self.account.write({'package_max_mb':101}))

    def test_T43_T44_optional_and_scoped_requirements(self):
        c=self.prepare();p=self.policy()
        p.requirement_ids[-1].write({'mandatory':False,'scope':'sku'})
        p.action_verify_policy();c._set_deadline(fields.Date.today()-timedelta(days=1),'SYNTHETIC verified scope anchor.')
        self.complete(c,4);self.assertEqual((c.required_count,c.evidence_pct),(4,100))
        req=c.checklist_ids[-1];e=self.evidence(c,'delivery');e.action_verify_evidence()
        self.assert_blocked(ValidationError,lambda:req.write({'evidence_ids':[Command.set(e.ids)]}))
        e2=self.evidence(c,'delivery',line_ids=[Command.set(c.line_ids.ids)]);e2.action_verify_evidence()
        req.write({'evidence_ids':[Command.set(e2.ids)]});req.action_verify_requirement()
        self.assertEqual(c.verified_count,4)

    def test_T48_supported_alternative(self):
        c=self.prepare();p=self.policy()
        p.requirement_ids[0].write({'alternative_allowed':True,'alternative_reference':'SYNTHETIC policy explicitly permits non-applicability for this fixture only.'})
        p.action_verify_policy(); c._set_deadline(fields.Date.today()-timedelta(days=1),'SYNTHETIC verified anchor.')
        req=c.checklist_ids[0]
        self.menv['gt.fba.claim.wizard'].create({'claim_id':c.id,'company_id':c.company_id.id,'operation':'exception','reason':'SYNTHETIC policy-supported alternative review.','requirement_id':req.id}).action_execute()
        self.assertEqual(req.status,'exception');self.assertEqual(c.verified_count,1)

    def test_T49_supersede_unapproved_document(self):
        c=self.prepare();old=self.evidence(c);old.action_verify_evidence()
        new=self.evidence(c,supersedes_id=old.id);new.action_verify_evidence()
        original=bytes(old.attachment_id.raw);old.action_supersede_evidence()
        self.assertEqual(old.status,'superseded');self.assertEqual(bytes(old.attachment_id.raw),original)

    def test_T53_T55_T56_T57_approval_revalidates(self):
        c=self.prepare();self.configure(c);self.complete(c);c.line_ids.write({'approved_qty':2});c.action_submit_for_review()
        c._put({'deadline_verified':False})
        self.assert_blocked(UserError,c.action_approve_claim);c._put({'deadline_verified':True})
        c._put({'stale':True});self.assert_blocked(UserError,c.action_approve_claim);c._put({'stale':False})
        c.line_ids._update({'approved_qty':0});self.assert_blocked(UserError,c.action_approve_claim)
        self.assert_blocked(AccessError,lambda:c.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).action_approve_claim())

    def test_partial_manager_approval_requires_documented_exclusion(self):
        c=self.prepare();self.configure(c);self.complete(c)
        c.line_ids.write({'approved_qty':1});c.action_submit_for_review()
        self.assert_blocked(UserError,c.action_approve_claim)
        c._decision('return','SYNTHETIC manager must document the excluded unit.')
        c.line_ids.write({'excluded_qty':1,'exclusion_reason':'SYNTHETIC manager documented partial eligibility.'})
        c.action_submit_for_review();c.action_approve_claim()
        self.assertEqual((c.proposed_qty,c.approved_qty,c.excluded_qty,c.cost_basis),(2,1,1,5))
        self.assertEqual(c.revision_id.snapshot['lines'][0]['eligibility'],'partial')

    def test_T66_resolved_shortage_refresh(self):
        c=self.approved();rev=c.revision_id
        self.batch(qty=10,asof='2026-11-02 12:00:00').action_apply()
        r=self.s.current_reconciliation_id;self.review(r,'reviewed')
        c.action_refresh_claim_from_reconciliation()
        self.assertEqual((c.proposed_qty,c.approved_qty),(0,0));self.assertEqual(rev.approved_qty,2)
        self.assert_blocked(UserError,c.action_submit_for_review)

    def test_T30_historical_outside_window_recording(self):
        c=self.prepare();self.configure(c);self.complete(c)
        e=self.evidence(c,'correspondence');e.action_verify_evidence()
        c.line_ids.write({'approved_qty':2});c.action_submit_for_review();c.action_approve_claim()
        date=c.earliest_date-timedelta(days=1)
        self.assert_blocked(UserError,lambda:c._record_submission('HIST-0001',date,'Synthetic ordinary out-of-window record.'))
        c._record_submission('HIST-0001',date,'SYNTHETIC explicit historical manager review with correspondence; no timeliness assertion.',historical=True,evidence=e)
        self.assertEqual(c.submission_date,date)
        self.assertTrue(c.event_ids.filtered(lambda e:'Historical outside-window' in e.summary))

    def test_T30_late_historical_record_with_verified_evidence(self):
        c=self.prepare();self.configure(c);self.complete(c)
        e=self.evidence(c,'correspondence');e.action_verify_evidence()
        c.line_ids.write({'approved_qty':2});c.action_submit_for_review();c.action_approve_claim()
        late=c.deadline+timedelta(days=1)
        with patch('odoo.addons.gt_amazon_fba_inbound_shortages.models.claim.local_date',return_value=late+timedelta(days=2)):
            self.assert_blocked(UserError,lambda:c._record_submission('LATE-0001',late,'SYNTHETIC late ordinary submission.'))
            c._record_submission('LATE-0001',late,'SYNTHETIC historical late manual recording; verified evidence, no timeliness claim.',historical=True,evidence=e)
        self.assertEqual(c.submission_date,late)

    def test_T90_conflicting_case_id_constraint(self):
        from psycopg2 import IntegrityError
        c=self.approved();c._record_submission('000DUPLICATE',fields.Date.today(),'SYNTHETIC first case.')
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        second=self.prepare();second._set_deadline(fields.Date.today()-timedelta(days=1),'SYNTHETIC second verified anchor.')
        self.complete(second);second.line_ids.write({'approved_qty':2});second.action_submit_for_review();second.action_approve_claim()
        with self.assertRaises(IntegrityError),self.env.cr.savepoint():
            second._record_submission('000DUPLICATE',fields.Date.today(),'SYNTHETIC conflicting case.')
            second.flush_recordset()

    def test_T94_supplement_preserves_original_baseline(self):
        c=self.approved();c._record_submission('SUPPLEMENT-0001',fields.Date.today(),'SYNTHETIC manual original case.')
        original=c.submitted_revision_id; original_snapshot=original.snapshot
        self.menv['gt.fba.claim.wizard'].create({'claim_id':c.id,'company_id':c.company_id.id,'operation':'additional',
            'reason':'SYNTHETIC request for supplementary source.','external_reference':'SYNTHETIC-REQ-01',
            'next_followup':fields.Date.today()+timedelta(days=2),'owner_id':self.manager.id,'requested_category':'additional'}).action_execute()
        e=self.evidence(c,'additional');e.action_verify_evidence()
        req=c.checklist_ids.filtered(lambda r:not r.requirement_id)
        req.write({'evidence_ids':[Command.set(e.ids)]});req.action_verify_requirement()
        c.action_approve_supplement();supp=c.revision_id
        self.assertEqual(supp.snapshot['package_kind'],'supplement');self.assertEqual(supp.evidence_ids,e)
        self.assertEqual(c.submitted_revision_id,original);self.assertEqual(original.snapshot,original_snapshot)
        self.menv['gt.fba.claim.wizard'].create({'claim_id':c.id,'company_id':c.company_id.id,'operation':'supplement',
            'reason':'SYNTHETIC manually provided additional file.','external_reference':'SYNTHETIC-PROVIDED-01'}).action_execute()
        self.assertEqual(c.state,'awaiting');self.assertEqual(c.case_id,'SUPPLEMENT-0001')
        self.assertEqual(c.recovery_contract()['submitted_revision_id'],original.id)

    def test_T81_T82_confidential_not_exported(self):
        c=self.prepare();self.configure(c);self.complete(c)
        private=self.evidence(c,'additional',confidential=True,external_share=False);private.action_verify_evidence()
        c.line_ids.write({'approved_qty':2});c.action_submit_for_review();c.action_approve_claim()
        self.assertNotIn(private,c.revision_id.evidence_ids)
        self.assertNotIn(private.id,[e['id'] for e in c.revision_id.snapshot['evidence']])
        c.action_export_claim_package()
        with zipfile.ZipFile(io.BytesIO(bytes(c.export_ids.filtered(lambda e:e.export_type=='zip' and e.status=='success').attachment_id.raw))) as archive:
            manifest=json.loads(archive.read(c.name+'/08_Evidence_Manifest.json'))
            self.assertNotIn(private.id,[e['id'] for e in manifest['evidence']])

    def test_T72_frozen_report_and_malicious_text_escaping(self):
        c=self.prepare();self.configure(c);self.complete(c)
        c.investigation_notes='<script>forged()</script> SYNTHETIC text must be escaped.'
        c.line_ids.write({'approved_qty':2});c.action_submit_for_review();c.action_approve_claim();rev=c.revision_id
        html,_=self.menv['ir.actions.report']._render_qweb_html('gt_amazon_fba_inbound_shortages.report_claim_summary',rev.ids)
        self.assertIn(b'&lt;script&gt;',html);self.assertNotIn(b'<script>forged()',html)
        self.product.name='ALTERED LIVE NAME'
        html2,_=self.menv['ir.actions.report']._render_qweb_html('gt_amazon_fba_inbound_shortages.report_claim_summary',rev.ids)
        self.assertNotIn(b'ALTERED LIVE NAME',html2)

    def test_T71_draft_report_clearly_marked(self):
        c=self.prepare()
        html,_=self.menv['ir.actions.report']._render_qweb_html('gt_amazon_fba_inbound_shortages.report_claim_draft',c.ids)
        self.assertIn(b'DRAFT',html);self.assertIn(b'NOT APPROVED FOR SUBMISSION',html)
        pdf,kind=self.menv['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf('gt_amazon_fba_inbound_shortages.report_claim_draft',c.ids)
        self.assertEqual(kind,'pdf');self.assertTrue(pdf.startswith(b'%PDF-'))

    def test_T18_T19_policy_ambiguity_and_revision_preservation(self):
        c=self.approved();old=c.revision_id;old_policy=old.snapshot['policy']
        c._decision('return','SYNTHETIC new policy revision review.')
        c.policy_id.active=False
        new=self.policy(revision='SYNTHETIC-2');new.action_verify_policy()
        c._set_deadline(fields.Date.today()-timedelta(days=1),'SYNTHETIC documented deadline correction under new policy.')
        self.assertEqual(old.snapshot['policy'],old_policy);self.assertEqual(c.policy_revision,'SYNTHETIC-2')
        conflict=self.policy(revision='SYNTHETIC-CONFLICT',active=False)
        with self.env.cr.savepoint():
            self.env.cr.execute('UPDATE gt_fba_policy SET active=true WHERE id=%s',[conflict.id]);conflict.invalidate_recordset()
            self.assert_blocked(UserError,lambda:self.menv['gt.fba.policy']._select(c))

    def test_authorized_source_attachment_linking(self):
        c=self.prepare()
        source=self.menv['ir.attachment'].create({'name':'source.txt','raw':b'SYNTHETIC authorized original record attachment.',
            'res_model':'gt.fba.shipment','res_id':self.s.id,'company_id':self.company.id})
        e=self.menv['gt.fba.evidence']._link_authorized_attachment(c,source,'dispatch','Synthetic dispatch source','SYNTHETIC source provenance.')
        self.assertEqual(bytes(e.attachment_id.raw),bytes(source.raw));self.assertEqual(e.status,'pending')
        self.assertEqual(e.source_attachment_id,source)

    def test_T73_T85_T101_historical_auditor_access(self):
        c=self.approved();rev=c.revision_id;c.action_generate_claim_pdf()
        export=c.export_ids.filtered(lambda e:e.status=='success')
        c._decision('return','SYNTHETIC historical approval withdrawal.')
        action=export.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]).action_download();self.assertIn('/web/content/',action['url'])
        html,_=self.menv['ir.actions.report']._render_qweb_html('gt_amazon_fba_inbound_shortages.report_claim_summary',rev.ids)
        self.assertIn(b'HISTORICAL',html)
        self.assert_blocked(AccessError,lambda:export.with_user(self.auditor).with_context(allowed_company_ids=[self.company.id]).write({'attachment_id':False}))
        self.assert_blocked(AccessError,lambda:self.menv['ir.actions.report'].with_context(allowed_company_ids=[self.other.id])._render_qweb_html('gt_amazon_fba_inbound_shortages.report_claim_summary',rev.ids))

    def test_pdf_multiple_pages_repeated_evidence_headers(self):
        c=self.prepare();self.configure(c);self.complete(c)
        for i in range(20):
            self.evidence(c,'additional',filename='synthetic_additional_%02d.txt'%i,
                title='SYNTHETIC supplementary evidence %02d: original supporting test record with a deliberately long descriptive title.'%i,
                issuer='SYNTHETIC TEST ISSUER, not a carrier or Amazon').action_verify_evidence()
        c.line_ids.write({'approved_qty':2});c.action_submit_for_review();c.action_approve_claim();c.action_generate_claim_pdf()
        raw=bytes(c.export_ids.filtered(lambda e:e.export_type=='pdf' and e.status=='success').attachment_id.raw)
        reader=PdfFileReader(io.BytesIO(raw));self.assertGreaterEqual(len(reader.pages),2)
        text=''.join(''.join(page.extract_text().split()) for page in reader.pages)
        self.assertGreaterEqual(text.count('Evidencereference'),2)
        for i in range(20):self.assertIn('supplementaryevidence%02d'%i,text)
        self.assertIn('notanAmazon-issued',text)
        folder=Path(__file__).resolve().parents[1]/'.test/phase4_samples';folder.mkdir(exist_ok=True)
        (folder/'multipage_claim.pdf').write_bytes(raw)

    def test_refresh_added_identity_preserves_initial_observation(self):
        s=self.shipment();second=self.make_mapping(self.product,'NEW-SKU','NEW-FNSKU')
        for index,mapping in enumerate((self.mapping,second)):
            self.pack(self.line(s,10,mapping=mapping),identifier='SYNTHETIC-NEW-%s'%index)
        self.approve(s);s.action_prepare_dispatch();s.action_freeze_dispatch();self.s=s
        self.status()
        self.batch(rows=[(s.amazon_shipment_id,self.mapping.merchant_sku,self.mapping.fnsku,8),
                         (s.amazon_shipment_id,second.merchant_sku,second.fnsku,10)]).action_apply()
        self.review(s.current_reconciliation_id)
        c=self.menv['gt.fba.claim'].browse(s.action_prepare_claim()['res_id'])
        self.assertEqual((c.original_shortage,c.exposure),(2,10))
        b=self.batch(asof='2026-11-02 12:00:00',rows=[(s.amazon_shipment_id,self.mapping.merchant_sku,self.mapping.fnsku,9),
                         (s.amazon_shipment_id,second.merchant_sku,second.fnsku,8)])
        b.review_reason='SYNTHETIC documented correction introducing a newly missing identity.';b.action_manager_apply()
        self.review(s.current_reconciliation_id);c.action_refresh_claim_from_reconciliation()
        self.assertEqual((c.original_shortage,c.exposure,c.affected_count),(2,10,2))
        self.assertEqual(c.proposed_qty,3)
        added=c.line_ids.filtered(lambda l:l.merchant_sku=='NEW-SKU')
        self.assertEqual((added.original_shortage,added.applicable_shortage),(0,2))


@tagged('post_install','-at_install','fba_phase4')
class TestClaimDemo(TestReconciliationDemo):
    # A distinct fixture verifies the exact three-identity commercial demonstration.
    scenario=TestReconciliationDemo.scenario

    def prepare(self, qty=8):
        self.status(); r=self.scenario([190,135,145]); self.review(r)
        c=self.menv['gt.fba.claim'].browse(self.s.action_prepare_claim()['res_id'])
        c.write({'manager_id':self.manager.id,'investigation_notes':'SYNTHETIC FBA-DEMO-001 claim investigation.'})
        return c

    # Avoid inheriting every one-SKU test with incompatible demo setup.
    def test_T117_T120_demo_full_partial_evidence(self):
        c=self.prepare(); c._put({'name':'FBA-CLM-DEMO-001'}); self.configure(c); self.complete(c,4)
        self.assertEqual((c.original_shortage,c.exposure,c.evidence_pct,c.missing_count),(30,230,80,1))
        self.assert_blocked(UserError,c.action_submit_for_review)
        self.complete(c)
        for l in c.line_ids:
            if l.merchant_sku=='SKU-002':
                l.write({'proposed_qty':12,'approved_qty':12,'excluded_qty':3,'exclusion_reason':'SYNTHETIC documented partial eligibility.'})
            else:l.write({'approved_qty':l.proposed_qty})
        self.assertEqual((c.approved_qty,c.excluded_qty,c.cost_basis,c.exposure,c.evidence_pct),(27,3,206,230,100))
        l=c.line_ids.filtered(lambda l:l.merchant_sku=='SKU-002')
        l.write({'proposed_qty':15,'approved_qty':15,'excluded_qty':0})
        c.action_submit_for_review(); c.action_approve_claim()
        self.assertEqual((c.approved_qty,c.cost_basis),(30,230))
        c.action_generate_claim_pdf();c.action_export_claim_package()
        evidence_dir=Path(__file__).resolve().parents[1]/'.test'/'phase4_samples'
        evidence_dir.mkdir(exist_ok=True)
        exports=c.export_ids.filtered(lambda e:e.status=='success')
        for export in exports:
            (evidence_dir/export.filename).write_bytes(bytes(export.attachment_id.raw))
        (evidence_dir/'demo_results.json').write_text(json.dumps({'claim':c.name,'shipment':c.amazon_shipment_id,
            'dispatched':500,'received':470,'observed_shortage':30,'exposure':230,
            'missing_evidence_pct':80,'complete_evidence_pct':100,'partial_qty':27,'partial_cost':206,
            'approved_qty':c.approved_qty,'approved_cost':c.cost_basis,'revision':c.revision_id.number,
            'exports':[{'filename':e.filename,'sha256':e.checksum,'size':e.file_size} for e in exports]},indent=2))

    def test_T13_overage_identity_cannot_enter_claim(self):
        self.status();r=self.scenario([190,160,150]);self.review(r)
        c=self.menv['gt.fba.claim'].browse(self.s.action_prepare_claim()['res_id'])
        self.assertEqual(c.line_ids.mapped('merchant_sku'),['SKU-001'])
        self.assertEqual(c.proposed_qty,10)

    def full_claim(self):
        c=self.prepare();self.configure(c);self.complete(c)
        for line in c.line_ids:line.write({'approved_qty':line.proposed_qty})
        c.action_submit_for_review();c.action_approve_claim()
        return c

    def test_demo_E_stale_30_to_20_before_submission(self):
        c=self.full_claim();old=c.revision_id
        r=self.scenario([195,140,145],date='2026-11-02 12:00:00')
        self.assertTrue(c.stale);self.assertEqual(old.status,'withdrawn')
        self.assertEqual(old.approved_qty,30);self.assertEqual(old.cost_basis,230)
        self.review(r);c.action_refresh_claim_from_reconciliation()
        self.assertEqual(sum(c.line_ids.mapped('applicable_shortage')),20)
        self.assertEqual(c.original_shortage,30);self.assertEqual(c.approved_qty,0)

    def test_demo_F_submitted_baseline_30_to_20(self):
        c=self.full_claim();c._record_submission('000DEMO-CASE',fields.Date.today(),'SYNTHETIC manually recorded demonstration submission.')
        old=c.submitted_revision_id
        self.scenario([195,140,145],date='2026-11-02 12:00:00')
        self.assertEqual(old.approved_qty,30);self.assertEqual(c.case_id,'000DEMO-CASE')
        self.assertTrue(c.material_changes);self.assertEqual(len(self.s.claim_ids),1)
        self.assertEqual(sum(l['shortage'] for l in c.recovery_contract()['current_lines']),20)
        self.assertEqual(c.recovery_contract()['submitted_snapshot'],old.snapshot)


# Reuse helpers without discovering the parent suite again for demo fixtures.
for _name in list(TestReconciliationDemo.__dict__):
    if _name.startswith('test_') and callable(getattr(TestReconciliationDemo, _name)):
        setattr(TestClaimDemo, _name, None)
for _name in ('policy','configure','evidence','complete','assert_blocked'):
    setattr(TestClaimDemo, _name, getattr(TestClaims, _name))
