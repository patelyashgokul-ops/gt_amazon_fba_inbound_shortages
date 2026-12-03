"""Exact synthetic Phase 5 commercial scenarios, independent transaction fixtures."""
import json
from pathlib import Path
from odoo import Command, fields
from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .test_claims import TestClaimDemo
from .test_recovery_operations import TestRecoveryOperations


@tagged('post_install', '-at_install', 'fba_phase5_demo')
class TestRecoveryDemo(TestClaimDemo):
    decision = TestRecoveryOperations.decision

    def prepare(self, qty=8):
        claim = super().prepare(qty=qty)
        claim._put({'name': 'FBA-CLM-DEMO-001'})
        return claim

    def transaction(self, c, kind, quantities, amounts, ref):
        lines = []
        for line, qty, cash in zip(c.line_ids.sorted('merchant_sku'), quantities, amounts):
            if not (qty or cash):
                continue
            lines.append(Command.create({'identity': line.identity, 'quantity': qty, 'cash_amount': cash,
                'explanation': 'SYNTHETIC verified Amazon-source allocation identifies distinct missing units.',
                'source_line_reference': ref + '-' + line.merchant_sku}))
        r = self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'company_id': c.company_id.id,
            'recovery_type': kind, 'currency_id': c.currency_id.id, 'amount': sum(amounts),
            'external_reference': ref, 'source': 'SYNTHETIC demonstration source; no genuine payment or Amazon document.',
            'evidence_ids': [Command.set(c.evidence_ids.ids)], 'line_ids': lines})
        r.action_submit_for_verification(); r.action_verify_recovery(); r.action_post_recovery()
        return r

    def baseline(self):
        c = self.full_claim()
        c.action_generate_claim_pdf(); c.action_export_claim_package()
        self.original_exports = {e.id:bytes(e.attachment_id.raw) for e in c.export_ids if e.status == 'success'}
        export_dir = Path(__file__).resolve().parents[1] / '.test/phase5_demo_exports'
        export_dir.mkdir(exist_ok=True)
        for export in c.export_ids.filtered(lambda e:e.status == 'success'):
            (export_dir/export.filename).write_bytes(bytes(export.attachment_id.raw))
        c._record_submission('SYNTHETIC-DEMO-P5', fields.Date.today(), 'SYNTHETIC submitted case for demonstration only.')
        self.assertEqual((c.original_shortage, c.exposure, c.effective_submitted_units, c.unresolved_cost), (30, 230, 30, 230))
        self.assertEqual((c.total_recovered_units, c.actual_net_cash), (0, 0))
        return c

    def combined(self):
        c = self.baseline()
        self.transaction(c, 'found', [5, 5, 0], [0, 0, 0], 'SYNTHETIC-FOUND')
        self.assertEqual((c.total_recovered_units, c.inventory_cost_equivalent, c.unresolved_cost), (10, 65, 165))
        cash = self.transaction(c, 'cash', [5, 7, 3], [24, 52, 34], 'SYNTHETIC-CASH')
        self.assertEqual((c.total_recovered_units, c.cash_cost_equivalent, c.actual_net_cash, c.unresolved_units, c.unresolved_cost, c.cash_variance), (25, 117, 110, 5, 48, -7))
        return c, cash

    def test_A_to_G_partial_reversal_and_overlap(self):
        c, cash = self.combined()
        source = cash.line_ids.filtered(lambda l: l.merchant_sku == 'SKU-002')
        reverse = self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash_reverse',
            'currency_id': c.currency_id.id, 'amount': 16, 'reversal_of_id': cash.id,
            'external_reference': 'SYNTHETIC-REVERSE', 'reversal_reason': 'SYNTHETIC explicit two-unit cash clawback',
            'source': 'SYNTHETIC reversal evidence identifying units separately from money.', 'evidence_ids': [Command.set(c.evidence_ids.ids)],
            'line_ids': [Command.create({'identity': source.identity, 'quantity': 2, 'cash_amount': 16,
                'original_line_id': source.id, 'explanation': 'SYNTHETIC exact unit reversal.', 'source_line_reference': 'REVERSE-2'})]})
        reverse.action_submit_for_verification(); reverse.action_verify_recovery(); reverse.action_post_recovery()
        self.assertEqual((c.total_recovered_units, c.cash_reimbursed_units, c.actual_net_cash, c.unresolved_units, c.unresolved_cost), (23, 13, 94, 7, 64))
        cash_only = self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash', 'amount': 20, 'external_reference': 'SYNTHETIC-CASH-ONLY', 'source': 'SYNTHETIC amount-only payment, quantities unknown', 'evidence_ids': [Command.set(c.evidence_ids.ids)]})
        cash_only.action_submit_for_verification(); cash_only.action_verify_recovery(); cash_only.action_post_recovery()
        self.assertEqual(c.unallocated_cash, 20)
        self.assertEqual((c.actual_net_cash, c.unresolved_units), (114, 7))
        self.scenario([196, 140, 145], date='2026-11-02 12:00:00')
        self.assertTrue(c.pending_conflict_count)
        for export in c.export_ids:
            if export.id in self.original_exports:
                self.assertEqual(bytes(export.attachment_id.raw),self.original_exports[export.id])
        self.assertEqual(c.total_recovered_units, 23)
        evidence = {'synthetic': True, 'recovered': c.total_recovered_units, 'net_cash': c.actual_net_cash,
            'unresolved': c.unresolved_units, 'unresolved_cost': c.unresolved_cost, 'cash_variance_after_reversal': c.cash_variance,
            'conflicts': c.pending_conflict_count}
        (Path(__file__).resolve().parents[1] / '.test/phase5_demo_results.json').write_text(json.dumps(evidence, indent=2))

    def test_H_full_recovery(self):
        c, _cash = self.combined()
        self.transaction(c, 'replacement', [0, 3, 2], [0, 0, 0], 'SYNTHETIC-FINAL-REPLACEMENT')
        self.assertEqual((c.total_recovered_units, c.unresolved_units, c.unit_recovery_percentage, c.unresolved_cost), (30, 0, 100, 0))
        self.decision(c, 'recovered').action_execute()
        self.assertEqual(c.recovery_resolution, 'recovered')

    def test_I_administrative_closure(self):
        c, _cash = self.combined()
        self.assert_blocked(ValidationError, lambda:self.transaction(c,'found',[1,0,0],[0,0,0],'SYNTHETIC-EXCESS-FULL-SKU'))
        self.decision(c, 'unrecovered').action_execute()
        self.assertEqual((c.total_recovered_units, c.unresolved_units, c.unresolved_cost), (25, 5, 48))
        self.assertAlmostEqual(c.unit_recovery_percentage, 83.33333333)

    def test_partial_unknown_receipts_and_identity_capacity(self):
        c=self.baseline()
        self.scenario([None,140,145],date='2026-11-02 12:00:00',partial=True)
        self.assertEqual((c.total_recovered_units,c.unresolved_units),(0,30))
        self.assertEqual(len(c.recovery_review_ids),1)
        self.assertEqual(c.recovery_review_ids.candidate_units,5)
        self.assertEqual(c.recovery_review_ids.identity,c.line_ids.filtered(lambda l:l.merchant_sku=='SKU-002').identity)
        data=self.menv['gt.fba.dashboard'].dashboard_data({'account_id':c.account_id.id})
        cards={r['key']:r['value'] for r in data['cards']}
        self.assertEqual(cards['incomplete'],1)
        self.assertEqual(sum(r['unknown_identities'] for r in data['charts'][3]['rows']),1)
