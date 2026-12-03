"""Synthetic Phase 5 source review, resolution, reporting and security."""
from odoo import Command, fields
from odoo.tests import tagged
from odoo.exceptions import AccessError, UserError, ValidationError
from .test_recovery import TestRecovery
from .common import FbaCase


@tagged('post_install', '-at_install', 'fba_phase5_extended')
class TestRecoveryOperations(FbaCase):
    setUp = TestRecovery.setUp
    batch = TestRecovery.batch
    row = TestRecovery.row
    status = TestRecovery.status
    review = TestRecovery.review
    prepare = TestRecovery.prepare
    policy = TestRecovery.policy
    configure = TestRecovery.configure
    evidence = TestRecovery.evidence
    complete = TestRecovery.complete
    approved = TestRecovery.approved
    submitted = TestRecovery.submitted
    recovery = TestRecovery.recovery
    post = TestRecovery.post
    assert_blocked = TestRecovery.assert_blocked

    # Avoid transplanting a super()-using fixture method.
    def setUp(self):
        super().setUp()
        self.s, self.dispatch, self.carton, self.content = self.ready()
        self.s.action_freeze_dispatch()
        self.profile = self.menv['gt.fba.import.profile'].create({'name': 'SYNTHETIC Phase 5 operations', 'company_id': self.company.id})

    def decision(self, c, operation, **extra):
        vals = {'company_id': c.company_id.id, 'claim_id': c.id, 'operation': operation,
            'reason': 'SYNTHETIC documented internal manager decision; source reviewed.',
            'evidence_ids': [Command.set(c.evidence_ids.ids)]}
        vals.update(extra)
        return self.menv['gt.fba.resolution.wizard'].create(vals)

    def test_receipt_candidate_repeated_cumulative_and_correction(self):
        c = self.submitted()
        baseline = c.submitted_revision_id.snapshot
        self.batch(qty=9, asof='2026-11-02 12:00:00').action_apply()
        review = c.recovery_review_ids
        self.assertEqual((len(review), review.candidate_units, review.state), (1, 1, 'open'))
        self.assertEqual(c.total_recovered_units, 0)
        self.decision(c, 'conflict', review_id=review.id, allocation_authorized=True).action_execute()
        r = self.recovery(c, kind='found', amount=0)
        r.line_ids.write({'receipt_id': review.receipt_id.id, 'review_id': review.id})
        self.post(r)
        self.assertEqual(c.total_recovered_units, 1)
        self.batch(qty=9, asof='2026-11-03 12:00:00').action_apply()
        self.assertEqual(len(c.recovery_review_ids), 1)
        corrected = self.batch(qty=8, asof='2026-11-04 12:00:00')
        corrected.write({'review_reason': 'SYNTHETIC Amazon cumulative correction'})
        corrected.action_manager_apply()
        self.assertEqual(c.pending_conflict_count, 1)
        self.assertEqual(c.total_recovered_units, 1)
        self.assertEqual(c.submitted_revision_id.snapshot, baseline)

    def test_receipt_cash_overlap_blocks_closure(self):
        c = self.submitted()
        self.post(self.recovery(c))
        self.batch(qty=9, asof='2026-11-02 12:00:00').action_apply()
        self.assertEqual(c.recovery_review_ids.kind, 'overlap')
        self.assertEqual(c.pending_conflict_count, 1)
        self.assertEqual(c.recovery_status, 'conflict')
        self.assert_blocked(UserError, self.decision(c, 'unrecovered').action_execute)
        second = self.recovery(c, kind='found', amount=0, ref='SYNTHETIC-OVERLAP')
        self.assert_blocked(UserError, second.action_submit_for_verification)

    def test_full_and_administrative_resolution(self):
        c = self.submitted()
        self.post(self.recovery(c))
        self.assertEqual((c.recovery_status, c.unresolved_cost, c.cash_variance), ('partial', 5, -1))
        self.decision(c, 'unrecovered').action_execute()
        self.assertEqual((c.recovery_resolution, c.unresolved_units, c.unit_recovery_percentage), ('unrecovered', 1, 50))
        self.assertEqual(c.state,'resolved')
        self.assertFalse(c.activity_ids.filtered(lambda a:(a.summary or '').startswith('FBA:%s:'%c.id)))
        self.decision(c, 'reopen').action_execute()
        self.assertEqual(c.state,'awaiting')
        self.post(self.recovery(c, ref='SYNTHETIC-FINAL'))
        self.decision(c, 'recovered').action_execute()
        self.assertEqual((c.recovery_resolution, c.unresolved_units, c.unit_recovery_percentage), ('recovered', 0, 100))
        self.assertEqual(c.state,'resolved')

    def test_dashboard_records_filters_and_currency_scope(self):
        c = self.submitted()
        self.post(self.recovery(c))
        service = self.menv['gt.fba.dashboard']
        data = service.dashboard_data({'company_id': c.company_id.id, 'account_id': c.account_id.id})
        cards = {r['key']: r for r in data['cards']}
        self.assertEqual(cards['ledger_net_cash']['value'], 4)
        self.assertEqual(cards['effective_submitted_units']['value'], 2)
        self.assertEqual(cards['percentage']['value'], 50)
        action = service.dashboard_action('shipments', {'account_id': c.account_id.id})
        self.assertEqual(action['views'],[[False,'list'],[False,'form']])
        self.assertEqual(self.menv[action['res_model']].search_count(action['domain']), cards['shipments']['value'])
        self.assert_blocked(ValidationError, lambda: service.dashboard_data({'date_from': '2026-12-02', 'date_to': '2026-01-01'}))
        self.assert_blocked(ValidationError, lambda: service.dashboard_data({'domain': []}))
        self.assert_blocked(AccessError, lambda: service.with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).dashboard_data({'company_id': self.other.id}))
        empty = service.dashboard_data({'date_from': '2000-01-01', 'date_to': '2000-01-02'})
        self.assertTrue(all(card['value'] == 0 for card in empty['cards']))

    def test_review_security_and_idempotent_cron(self):
        c = self.submitted()
        self.batch(qty=9, asof='2026-11-02 12:00:00').action_apply()
        c.action_review_later_receipts(); c.action_review_later_receipts()
        self.assertEqual(len(c.recovery_review_ids), 1)
        activity_count = len(c.activity_ids)
        self.menv['gt.fba.claim']._cron_recovery_review(); self.menv['gt.fba.claim']._cron_recovery_review()
        self.assertEqual(len(c.activity_ids), activity_count)
        w = self.decision(c, 'conflict', review_id=c.recovery_review_ids.id)
        self.assert_blocked(AccessError, lambda: w.with_user(self.operator).action_execute())
        self.assert_blocked(AccessError, lambda: c.recovery_review_ids.write({'state': 'authorized'}))
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.recovery.event'].create({'kind': 'forged'}))
    def test_submitted_amendment_and_later_cash_allocation(self):
        import json
        c = self.submitted()
        original = c.submitted_revision_id
        payment = self.recovery(c, qty=0, amount=20)
        payment.line_ids.unlink()
        self.post(payment)
        self.assertEqual(c.unallocated_cash, 20)
        self.decision(c, 'allocate', payment_id=payment.id, identity=c.line_ids.identity,
            quantity=1, cash_amount=7, external_reference='SYNTHETIC-ALLOCATION-1').action_execute()
        self.assertEqual((c.actual_net_cash, c.total_recovered_units, c.unallocated_cash), (20, 1, 13))
        payment.invalidate_recordset()
        self.assertEqual((payment.ledger_cash_units,payment.effective_units,payment.ledger_cost_equivalent),(1,1,5))
        self.assert_blocked(ValidationError, self.decision(c, 'allocate', payment_id=payment.id,
            identity=c.line_ids.identity, quantity=1, cash_amount=14, external_reference='SYNTHETIC-OVER-ALLOCATE').action_execute)
        self.decision(c, 'amendment', amendment_mode='replace', quantity_map=json.dumps({c.line_ids.identity: 3}),
            external_reference='SYNTHETIC-REPLACEMENT-SUBMISSION').action_execute()
        self.assertEqual(c.effective_submitted_units, 3)
        self.assertEqual(c.submitted_revision_id, original)
        self.assertEqual(original.approved_qty, 2)
        self.assertEqual(len(c.amendment_ids), 1)
        self.assert_blocked(ValidationError, self.decision(c, 'amendment', amendment_mode='replace',
            quantity_map=json.dumps({c.line_ids.identity: 0}), external_reference='SYNTHETIC-INVALID-REDUCTION').action_execute)

    def test_currency_conversion_freezes_and_reversal_dimensions(self):
        from datetime import timedelta
        c = self.submitted()
        eur = self.env.ref('base.EUR')
        self.env['res.currency.rate'].create({'currency_id': eur.id, 'company_id': c.company_id.id,
            'name': fields.Date.today() - timedelta(days=1), 'rate': 0.5})
        self.env['res.currency.rate'].create({'currency_id': c.currency_id.id, 'company_id': c.company_id.id,
            'name': fields.Date.today() - timedelta(days=1), 'rate': 1})
        r = self.recovery(c)
        r.write({'currency_id': eur.id})
        self.post(r)
        frozen = r.company_amount
        self.assertEqual(frozen, eur._convert(4, c.currency_id, c.company_id, r.recovery_date))
        self.env['res.currency.rate'].create({'currency_id': eur.id, 'company_id': c.company_id.id,
            'name': fields.Date.today(), 'rate': 0.25})
        self.assertEqual(r.company_amount, frozen)
        self.assert_blocked(AccessError, lambda: r.write({'exchange_rate': 99}))
    def test_missing_exchange_rate_and_role_boundaries(self):
        c = self.submitted()
        cur = self.env['res.currency'].create({'name': 'XZQ', 'symbol': 'SYNTHETIC', 'rounding': 0.01})
        r = self.recovery(c)
        r.write({'currency_id': cur.id})
        r.action_submit_for_verification(); r.action_verify_recovery()
        self.assert_blocked(UserError, r.action_post_recovery)
        self.assertEqual((r.state, c.actual_net_cash, c.total_recovered_units), ('verified', 0, 0))
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.recovery'].with_user(self.auditor).create({
            'claim_id': c.id, 'recovery_type': 'cash', 'external_reference': 'FORGED', 'source': 'SYNTHETIC', 'amount': 1}))
        self.assert_blocked(AccessError, lambda: r.with_user(self.operator).action_post_recovery())
        self.assert_blocked(AccessError, lambda: r.with_user(self.operator).action_reverse_recovery())
        self.assert_blocked(AccessError, lambda: r.line_ids.with_user(self.auditor).write({'quantity': 0}))
        self.assert_blocked(AccessError, lambda: self.decision(c, 'unrecovered').with_user(self.operator).action_execute())

    def test_cash_only_reversal_and_closed_resolution_review(self):
        c = self.submitted()
        p = self.recovery(c, qty=2, amount=8)
        self.post(p)
        self.decision(c, 'recovered').action_execute()
        reverse = self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash_reverse',
            'amount': 3, 'currency_id': c.currency_id.id, 'external_reference': 'SYNTHETIC-MONEY-ONLY',
            'source': 'SYNTHETIC cash clawback, no unit evidence', 'reversal_of_id': p.id,
            'reversal_reason': 'SYNTHETIC amount-only clawback', 'evidence_ids': [Command.set(c.evidence_ids.ids)]})
        self.post(reverse)
        self.assertEqual((c.actual_net_cash, c.total_recovered_units, c.recovery_resolution), (5, 2, 'review'))
        self.assertEqual(c.state,'awaiting')
        self.assertTrue(c.pending_conflict_count)
        self.assert_blocked(UserError, self.decision(c, 'recovered').action_execute)

    def test_manager_self_review_policy_and_source_security(self):
        c = self.submitted()
        r = self.recovery(c)
        self.account.write({'recovery_allow_self_approval': False})
        r.action_submit_for_verification()
        self.assert_blocked(UserError, r.action_verify_recovery)
        self.account.write({'recovery_allow_self_approval': True})
        r.action_verify_recovery(); r.action_post_recovery()
        self.assert_blocked(AccessError, lambda: c.write({'recovery_resolution': 'recovered'}))
        self.assert_blocked(AccessError, lambda: r.with_context(default_state='posted', fba_internal=True).write({'company_amount': 999}))
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.recovery.line'].create({'recovery_id': r.id,
            'identity': c.line_ids.identity, 'quantity': 1, 'ledger_units': 999, 'explanation': 'FORGED', 'source_line_reference': 'FORGED'}))
    def test_cross_company_identity_and_history_protection(self):
        c = self.submitted()
        self.assert_blocked(ValidationError, lambda: self.menv['gt.fba.recovery'].create({
            'claim_id': c.id, 'company_id': self.other.id, 'recovery_type': 'cash', 'amount': 1,
            'external_reference': 'SYNTHETIC-CROSS', 'source': 'SYNTHETIC invalid company'}))
        r = self.recovery(c)
        self.assert_blocked(ValidationError, lambda: r.line_ids.write({'identity': 'DIFFERENT-FNSKU'}))
        self.assert_blocked(AccessError, lambda: r.line_ids.with_user(self.operator).with_context(allowed_company_ids=[self.other.id]).read(['identity']))
        self.assert_blocked(AccessError, lambda: r.evidence_ids.with_user(self.operator).with_context(allowed_company_ids=[self.other.id]).read(['title']))
        self.assert_blocked(AccessError, lambda: c.submitted_revision_id.write({'approved_qty': 999}))
        frozen = r.line_ids.unit_cost
        self.product.standard_price = 999
        self.assertEqual(r.line_ids.unit_cost, frozen)
        moves = self.env['stock.move'].search_count([])
        quants = [(q.id, q.quantity, q.reserved_quantity) for q in self.env['stock.quant'].search([])]
        accounting = self.env['account.move'].search_count([]) if 'account.move' in self.env else None
        self.post(r)
        self.assertEqual(self.env['stock.move'].search_count([]), moves)
        self.assertEqual([(q.id, q.quantity, q.reserved_quantity) for q in self.env['stock.quant'].search([])], quants)
        if accounting is not None:
            self.assertEqual(self.env['account.move'].search_count([]), accounting)

    def test_multiple_partial_reversal_limits(self):
        c = self.submitted()
        p = self.recovery(c, qty=2, amount=8)
        self.post(p)
        def reverse(ref, qty, money):
            return self.menv['gt.fba.recovery'].create({'claim_id': c.id, 'recovery_type': 'cash_reverse',
                'currency_id': c.currency_id.id, 'amount': money, 'external_reference': ref,
                'source': 'SYNTHETIC explicit reversal source', 'reversal_of_id': p.id,
                'reversal_reason': 'SYNTHETIC verified partial reversal', 'evidence_ids': [Command.set(c.evidence_ids.ids)],
                'line_ids': [Command.create({'identity': p.line_ids.identity, 'quantity': qty, 'cash_amount': money,
                    'original_line_id': p.line_ids.id, 'explanation': 'SYNTHETIC reversal allocation', 'source_line_reference': ref})]})
        a = reverse('SYNTHETIC-REV-A', 1, 3); self.post(a)
        from psycopg2 import IntegrityError
        self.assert_blocked(IntegrityError, lambda: reverse('SYNTHETIC-REV-A', 1, 3))
        over = reverse('SYNTHETIC-REV-OVER', 1, 6)
        over_quantity = reverse('SYNTHETIC-REV-OVER-QTY', 2, 1)
        self.assert_blocked(ValidationError, over_quantity.action_submit_for_verification)
        self.assert_blocked(ValidationError, over.action_submit_for_verification)
        b = reverse('SYNTHETIC-REV-B', 1, 5); self.post(b)
        self.assertEqual((p.state, p.effective_units, p.effective_amount), ('fully_reversed', 0, 0))
        self.assertEqual((c.total_recovered_units, c.actual_net_cash, c.unresolved_units), (0, 0, 2))
        self.assert_blocked(ValidationError, reverse('SYNTHETIC-REV-C', 1, 1).action_submit_for_verification)

    def test_all_new_views_and_read_only_reporting(self):
        prefix = 'gt_amazon_fba_inbound_shortages.'
        for name in ('recovery_form','recovery_list','recovery_pivot','recovery_graph','recovery_search',
                     'recovery_line_list','recovery_line_pivot','recovery_line_graph','claim_resolution_list',
                     'claim_resolution_pivot','recovery_review_form','recovery_review_list','resolution_wizard_form'):
            view = self.env.ref(prefix + name)
            self.menv[view.model].get_view(view.id, view.type)
        for name in ('menu_dashboard','menu_recoveries','menu_recovery_conflicts','menu_recovery_analysis','menu_recovery_allocations','menu_unresolved_claims'):
            self.assertTrue(self.env.ref(prefix + name).exists())
        c = self.submitted()
        self.assert_blocked(AccessError, lambda: self.menv['gt.fba.resolution.wizard'].with_user(self.auditor).create({'claim_id':c.id,'operation':'recovered','reason':'FORGED'}))

    def test_duplicate_payment_across_claims_rejected(self):
        from datetime import timedelta
        from psycopg2 import IntegrityError
        c = self.submitted()
        self.post(self.recovery(c))
        self.s, self.dispatch, self.carton, self.content = self.ready()
        self.s.action_freeze_dispatch()
        second = self.prepare()
        second._set_deadline(fields.Date.today() - timedelta(days=5), 'SYNTHETIC verified second case date')
        self.complete(second)
        second.line_ids.write({'approved_qty': 2})
        second.action_submit_for_review(); second.action_approve_claim()
        second._record_submission('SYNTHETIC-SECOND-CASE', fields.Date.today(), 'SYNTHETIC second submission')
        self.assert_blocked(IntegrityError, lambda: self.recovery(second))
        self.assertEqual((c.actual_net_cash, second.actual_net_cash), (4, 0))
    def test_submitted_sku_selection(self):
        c = self.submitted()
        r = self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash', 'amount':4,
            'external_reference':'SYNTHETIC-SKU-SELECTOR','source':'SYNTHETIC exact identity source',
            'evidence_ids':[Command.set(c.evidence_ids.ids)],
            'line_ids':[Command.create({'claim_line_id':c.line_ids.id,'quantity':1,'cash_amount':4,
                'explanation':'SYNTHETIC selected submitted SKU','source_line_reference':'SYNTHETIC-LINE-1'})]})
        self.assertEqual(r.line_ids.identity,c.line_ids.identity)
        self.assertEqual(r.line_ids.unit_cost,5)
        self.post(r)
        self.assertEqual(c.total_recovered_units,1)
    def test_idempotent_preparation_duplicate_audit(self):
        c = self.submitted()
        values = {'claim_id':c.id, 'recovery_type':'cash', 'amount':20, 'external_reference':'SYNTHETIC-IDEMPOTENT',
            'source':'SYNTHETIC source document payment identity', 'evidence_ids':[Command.set(c.evidence_ids.ids)]}
        model = self.menv['gt.fba.recovery']
        first = model.prepare_recovery_transaction(values)
        self.post(model.browse(first['id']))
        duplicate_document = self.evidence(c);duplicate_document.action_verify_evidence()
        values['evidence_ids'] = [Command.set(duplicate_document.ids)]
        second = model.prepare_recovery_transaction(values)
        self.assertEqual(first['id'], second['id'])
        self.assertTrue(second['duplicate'])
        self.assertEqual(c.actual_net_cash,20)
        self.assertEqual(len(model.browse(first['id']).event_ids.filtered(lambda e:e.kind=='duplicate_detected')),1)
    def test_failed_posting_rolls_back_official_values(self):
        c = self.submitted()
        a = self.recovery(c, qty=1, ref='SYNTHETIC-FIRST')
        b = self.recovery(c, qty=2, ref='SYNTHETIC-COMPETING')
        for r in (a,b):
            r.action_submit_for_verification(); r.action_verify_recovery()
        a.action_post_recovery()
        events = len(b.event_ids)
        self.assert_blocked(ValidationError, b.action_post_recovery)
        b.invalidate_recordset()
        self.assertEqual((b.state,len(b.event_ids),bool(b.posted_at)),('verified',events,False))
        self.assertEqual((c.total_recovered_units,c.actual_net_cash),(1,4))

    def test_inventory_reversal_without_stock_mutation(self):
        c = self.submitted()
        before = [(q.id,q.quantity,q.reserved_quantity) for q in self.env['stock.quant'].search([])]
        moves = self.env['stock.move'].search_count([])
        original = self.recovery(c,kind='found',qty=2,amount=0)
        self.post(original)
        rev = self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'inventory_reverse',
            'external_reference':'SYNTHETIC-INVENTORY-REV','source':'SYNTHETIC verified inventory correction',
            'reversal_of_id':original.id,'reversal_reason':'SYNTHETIC one-unit inventory reversal',
            'evidence_ids':[Command.set(c.evidence_ids.ids)],'line_ids':[Command.create({'identity':original.line_ids.identity,
                'quantity':1,'original_line_id':original.line_ids.id,'explanation':'SYNTHETIC physical correction',
                'source_line_reference':'SYNTHETIC-INVENTORY-REV-1'})]})
        self.post(rev)
        self.assertEqual((original.state,original.effective_units,c.total_recovered_units,c.actual_net_cash),('posted',1,1,0))
        self.assertEqual(self.env['stock.move'].search_count([]),moves)
        self.assertEqual([(q.id,q.quantity,q.reserved_quantity) for q in self.env['stock.quant'].search([])],before)

    def test_currency_rounding_and_original_currency_aggregation(self):
        c = self.submitted()
        p = self.recovery(c,qty=0,amount=1.01);p.line_ids.unlink();self.post(p)
        first = self.decision(c,'allocate',payment_id=p.id,identity=c.line_ids.identity,
            quantity=0,cash_amount=0.505,external_reference='SYNTHETIC-ROUND-A')
        first.action_execute()
        self.assertEqual(c.cash_allocation_ids.cash_amount,0.51)
        self.assert_blocked(ValidationError,self.decision(c,'allocate',payment_id=p.id,identity=c.line_ids.identity,
            quantity=0,cash_amount=0.505,external_reference='SYNTHETIC-ROUND-B').action_execute)
        self.decision(c,'allocate',payment_id=p.id,identity=c.line_ids.identity,
            quantity=0,cash_amount=0.50,external_reference='SYNTHETIC-ROUND-C').action_execute()
        self.assertEqual((c.unallocated_cash,c.actual_net_cash,c.total_recovered_units),(0,1.01,0))
        eur=self.env.ref('base.EUR')
        draft=self.recovery(c,ref='SYNTHETIC-OTHER-CURRENCY');draft.write({'currency_id':eur.id})
        self.assert_blocked(UserError,lambda:self.menv['gt.fba.recovery']._read_group([('claim_id','=',c.id)],[],['amount:sum']))

    def test_date_basis_and_unknown_deadlines(self):
        from datetime import timedelta
        old_date=fields.Date.today()-timedelta(days=60)
        self.s=self.shipment(dispatch_date=old_date)
        line=self.line(self.s,10);self.pack(line);self.approve(self.s);self.s.action_prepare_dispatch();self.s.action_freeze_dispatch()
        c=self.submitted();self.post(self.recovery(c))
        service=self.menv['gt.fba.dashboard']
        common={'account_id':c.account_id.id,'claim_status':'submitted'}
        dispatch={v['key']:v['value'] for v in service.dashboard_data(dict(common,date_from=str(old_date),date_to=str(old_date)))['cards']}
        self.assertEqual((dispatch['shipments'],dispatch['submitted'],dispatch['ledger_net_cash']),(1,0,0))
        current={v['key']:v['value'] for v in service.dashboard_data(dict(common,date_from=str(fields.Date.today()),date_to=str(fields.Date.today())))['cards']}
        self.assertEqual((current['shipments'],current['submitted'],current['ledger_net_cash']),(0,1,4))

    def test_external_decision_is_not_recovery(self):
        c=self.submitted()
        e=self.evidence(c,'correspondence');e.action_verify_evidence()
        w=self.menv['gt.fba.claim.wizard'].create({'company_id':c.company_id.id,'claim_id':c.id,'operation':'response',
            'reason':'SYNTHETIC reported approval, no payment','external_reference':'SYNTHETIC-APPROVAL','external_status':'approved','evidence_id':e.id})
        w.action_execute()
        self.assertEqual((c.actual_net_cash,c.total_recovered_units,c.unresolved_units),(0,0,2))
        w.write({'external_status':'rejected','reason':'SYNTHETIC case rejection, no recovery'})
        w.action_execute()
        self.assertEqual((c.actual_net_cash,c.total_recovered_units,c.unresolved_units),(0,0,2))
        self.assertEqual(self.s.action_prepare_claim()['res_id'],c.id)

    def test_weighted_percentage_across_different_claim_sizes(self):
        from datetime import timedelta
        a=self.submitted();self.post(self.recovery(a,qty=1,ref='SYNTHETIC-WEIGHT-A'))
        self.s,self.dispatch,self.carton,self.content=self.ready(qty=20);self.s.action_freeze_dispatch()
        b=self.prepare(qty=10)
        b._set_deadline(fields.Date.today()-timedelta(days=5),'SYNTHETIC verified second-case date')
        self.complete(b);b.line_ids.write({'approved_qty':10});b.action_submit_for_review();b.action_approve_claim()
        b._record_submission('SYNTHETIC-WEIGHT-CASE-B',fields.Date.today(),'SYNTHETIC second weighted case')
        self.post(self.recovery(b,qty=9,amount=40,ref='SYNTHETIC-WEIGHT-B'))
        cards={v['key']:v['value'] for v in self.menv['gt.fba.dashboard'].dashboard_data({'account_id':a.account_id.id})['cards']}
        self.assertAlmostEqual(cards['percentage'],100*10/12)
        self.assertNotAlmostEqual(cards['percentage'],(50+90)/2)

    def test_unknown_policy_and_forged_reversal(self):
        c=self.prepare()
        cards={v['key']:v['value'] for v in self.menv['gt.fba.dashboard'].dashboard_data({'account_id':c.account_id.id})['cards']}
        self.assertEqual(cards['unknown'],1)
        self.assertEqual(c.deadline_status,'policy')
        self.configure(c);self.complete(c);c.line_ids.write({'approved_qty':2});c.action_submit_for_review();c.action_approve_claim()
        c._record_submission('SYNTHETIC-FORGED-REV-CASE',fields.Date.today(),'SYNTHETIC manual submission')
        forged=self.recovery(c,kind='cash_reverse',ref='SYNTHETIC-FORGED-REV')
        self.assert_blocked(ValidationError,forged.action_submit_for_verification)
    def test_activity_completion_uses_exact_transaction_marker(self):
        c=self.submitted();r=self.recovery(c)
        r.action_submit_for_verification()
        other_key='recovery-%s0'%r.id
        c._activity(other_key,'SYNTHETIC separate transaction follow-up')
        r.action_verify_recovery();r.action_post_recovery()
        self.assertTrue(c.activity_ids.filtered(lambda a:a.summary=='FBA:%s:%s'%(c.id,other_key)))
        self.assertFalse(c.activity_ids.filtered(lambda a:a.summary=='FBA:%s:recovery-%s'%(c.id,r.id)))
    def test_quantity_only_cash_reversal_after_monetary_clawback(self):
        c=self.submitted();p=self.recovery(c,qty=2,amount=8);self.post(p)
        money=self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash_reverse','amount':4,
            'external_reference':'SYNTHETIC-AMOUNT-ONLY','source':'SYNTHETIC amount-only reversal',
            'reversal_of_id':p.id,'reversal_reason':'SYNTHETIC cash clawback before unit clarification',
            'evidence_ids':[Command.set(c.evidence_ids.ids)]})
        self.post(money)
        quantity=self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash_reverse','amount':0,
            'external_reference':'SYNTHETIC-UNIT-CLARIFICATION','source':'SYNTHETIC later genuine unit confirmation, no additional cash movement',
            'reversal_of_id':p.id,'reversal_reason':'SYNTHETIC one unit confirmed reversed independently from money',
            'evidence_ids':[Command.set(c.evidence_ids.ids)],'line_ids':[Command.create({'identity':p.line_ids.identity,
                'quantity':1,'cash_amount':0,'original_line_id':p.line_ids.id,'explanation':'SYNTHETIC unit-only correction',
                'source_line_reference':'SYNTHETIC-UNIT-1'})]})
        self.post(quantity)
        self.assertEqual((c.actual_net_cash,c.total_recovered_units,c.unresolved_units),(4,1,1))
        self.assertFalse(c.cash_variance_available)
    def test_stored_recompute_respects_record_company(self):
        primary=self.company
        other=self.other
        account=self.make_account('SYNTHETIC second-company recovery',company=other,warehouse=self.other_warehouse)
        mapping=self.make_mapping(self.product,'SYNTHETIC-OTHER-SKU','SYNTHETIC-OTHER-FNSKU',account=account)
        self.company=other;self.account=account;self.warehouse=self.other_warehouse;self.mapping=mapping
        self.menv=self.menv['gt.fba.claim'].with_company(other).env
        self.product.with_company(other).standard_price=5
        self.s,self.dispatch,self.carton,self.content=self.ready();self.s.action_freeze_dispatch()
        self.profile=self.menv['gt.fba.import.profile'].create({'name':'SYNTHETIC other-company receipt','company_id':other.id})
        c=self.submitted()
        system_record=c.sudo().with_context(allowed_company_ids=[primary.id])
        system_record.env.add_to_compute(system_record._fields['effective_submitted_units'],system_record)
        system_record._recompute_recordset()
        self.assertEqual((system_record.effective_submitted_units,system_record.unresolved_cost),(2,10))


    def test_cumulative_source_pool_and_stale_authorization(self):
        c = self.submitted()
        self.batch(qty=9,asof='2026-11-02 12:00:00').action_apply()
        a = c.recovery_review_ids
        self.batch(qty=9,asof='2026-11-03 12:00:00').action_apply()
        b = c.recovery_review_ids - a
        self.assertEqual(len(b),1)
        transactions=[]
        for i,review in enumerate((a,b)):
            self.decision(c,'conflict',review_id=review.id,allocation_authorized=True).action_execute()
            r=self.recovery(c,kind='found',amount=0,ref='SYNTHETIC-SOURCE-%s' % i)
            r.line_ids.write({'receipt_id':review.receipt_id.id,'review_id':review.id})
            r.action_submit_for_verification();r.action_verify_recovery()
            transactions.append(r)
        transactions[0].action_post_recovery()
        self.assertEqual(c.total_recovered_units,1)
        self.assert_blocked(UserError,transactions[1].action_post_recovery)
        self.decision(c,'conflict',review_id=b.id,allocation_authorized=True).action_execute()
        self.assertEqual(b.source_remaining_units,0)
        self.assert_blocked(ValidationError,transactions[1].action_post_recovery)
        self.assertEqual(c.unresolved_units,1)

    def test_cash_changes_require_receipt_reauthorization_and_correction(self):
        c=self.submitted()
        self.batch(qty=9,asof='2026-11-02 12:00:00').action_apply()
        review=c.recovery_review_ids
        self.decision(c,'conflict',review_id=review.id,allocation_authorized=True).action_execute()
        r=self.recovery(c,kind='found',amount=0,ref='SYNTHETIC-STALE-SOURCE')
        r.line_ids.write({'receipt_id':review.receipt_id.id,'review_id':review.id})
        r.action_submit_for_verification();r.action_verify_recovery()
        self.post(self.recovery(c,ref='SYNTHETIC-INDEPENDENT-CASH'))
        self.assert_blocked(UserError,r.action_post_recovery)
        correction=self.decision(c,'recovery_correction',recovery_id=r.id)
        self.assert_blocked(AccessError,lambda:correction.with_user(self.operator).action_execute())
        correction.action_execute()
        self.assertEqual((r.state,r.reviewed_by.id),('draft',False))
        self.assertTrue(r.event_ids.filtered(lambda e:e.kind=='returned_for_correction'))
        self.decision(c,'conflict',review_id=review.id,allocation_authorized=True).action_execute()
        self.post(r)
        self.assertEqual(c.total_recovered_units,2)
        self.assert_blocked(ValidationError,self.decision(c,'recovery_correction',recovery_id=r.id).action_execute)


    def test_dashboard_current_versions_and_net_transaction_charts(self):
        c=self.submitted()
        p=self.recovery(c);self.post(p)
        rev=self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash_reverse',
            'amount':1,'external_reference':'SYNTHETIC-DASH-CLAWBACK','source':'SYNTHETIC money-only source',
            'reversal_of_id':p.id,'reversal_reason':'SYNTHETIC amount correction',
            'evidence_ids':[Command.set(c.evidence_ids.ids)]})
        self.post(rev)
        self.batch(qty=9,asof='2026-11-02 12:00:00').action_apply()
        data=self.menv['gt.fba.dashboard'].dashboard_data({'account_id':c.account_id.id})
        cards={r['key']:r['value'] for r in data['cards']}
        self.assertEqual((cards['shortage_units'],cards['effective_submitted_units'],cards['ledger_net_cash']),(1,2,3))
        self.assertEqual(sum(r['value'] for r in data['charts'][2]['rows']),2)
        cash=data['charts'][4]['rows']
        self.assertEqual((sum(r['gross'] for r in cash),sum(r['reversal'] for r in cash),sum(r['value'] for r in cash)),(4,1,3))
        self.assertEqual(sum(r['value'] for r in data['charts'][3]['rows']),1)
        self.assertTrue(all(len(row['cells'])==len(table['columns']) for table in data['tables'] for row in table['rows']))
        for key in ('shipments','shortages','overages','incomplete','open_claims','evidence','review','approved','submitted','awaiting','additional','deadlines','unknown','stale','conflicts'):
            action=self.menv['gt.fba.dashboard'].dashboard_action(key,{'account_id':c.account_id.id})
            self.assertEqual(self.menv[action['res_model']].search_count(action['domain']),cards[key])
        self.assert_blocked(AccessError,lambda:self.menv['gt.fba.dashboard'].with_user(self.operator).with_context(allowed_company_ids=[self.company.id]).dashboard_data({'company_id':self.other.id}))

    def test_inventory_evidence_and_pending_recovery_status(self):
        c=self.submitted()
        self.assertEqual(c.recovery_status,'none')
        r=self.recovery(c,kind='replacement',amount=0)
        r.write({'evidence_ids':[Command.clear()]})
        self.assert_blocked(ValidationError,r.action_submit_for_verification)
        r.write({'evidence_ids':[Command.set(c.evidence_ids.ids)]})
        r.action_submit_for_verification()
        self.assertEqual(c.recovery_status,'pending')
        r.action_verify_recovery()
        self.assertEqual((c.total_recovered_units,c.unresolved_units),(0,2))
        r.action_post_recovery()
        self.assertEqual((c.inventory_replacement_units,c.recovery_status),(1,'partial'))


    def test_material_unposted_reversal_blocks_closure(self):
        c=self.submitted();p=self.recovery(c,qty=2,amount=8);self.post(p)
        draft=self.menv['gt.fba.recovery'].create({'claim_id':c.id,'recovery_type':'cash_reverse',
            'amount':1,'external_reference':'SYNTHETIC-UNVERIFIED-CLAWBACK','source':'SYNTHETIC reversal awaiting review',
            'reversal_of_id':p.id,'reversal_reason':'SYNTHETIC unresolved cash correction',
            'evidence_ids':[Command.set(c.evidence_ids.ids)]})
        self.assert_blocked(UserError,self.decision(c,'recovered').action_execute)
        draft.action_cancel_recovery()
        self.decision(c,'recovered').action_execute()
        self.assertEqual(c.recovery_resolution,'recovered')


    def test_foreign_cash_allocation_residual_is_not_duplicated(self):
        from datetime import timedelta
        c=self.submitted();cur=self.env['res.currency'].create({'name':'XZR','symbol':'SYNTHETIC','rounding':0.01})
        for currency,rate in [(cur,2),(c.currency_id,1)]:
            self.env['res.currency.rate'].create({'currency_id':currency.id,'company_id':c.company_id.id,'name':fields.Date.today()-timedelta(days=1),'rate':rate})
        p=self.recovery(c,qty=1,amount=0.02)
        p.write({'currency_id':cur.id});p.line_ids.write({'cash_amount':0.01})
        self.post(p)
        self.assertEqual((p.company_amount,p.line_ids.ledger_cash_allocation,c.unallocated_cash),(0.01,0.01,0))
        self.decision(c,'allocate',payment_id=p.id,identity=c.line_ids.identity,quantity=1,cash_amount=0.01,external_reference='SYNTHETIC-FX-RESIDUAL').action_execute()
        split=p._cash_company_split()
        self.assertAlmostEqual(sum(split['lines'].values())+sum(split['allocations'].values()),p.company_amount)
        self.assertEqual((c.actual_net_cash,c.unallocated_cash,c.total_recovered_units),(0.01,0,2))
        self.assertAlmostEqual(c.cash_variance,-9.99)


    def test_native_evidence_binary_values_and_metadata_scope(self):
        import base64
        from odoo.tools.binary import BinaryBytes
        c=self.submitted();raw=b'SYNTHETIC Odoo 20 native binary source.'
        common={'company_id':c.company_id.id,'claim_id':c.id,'category':'additional',
            'title':'SYNTHETIC native binary API','source':'SYNTHETIC source, no actual transaction.'}
        evidence=self.menv['gt.fba.evidence'].with_user(self.operator).with_context(allowed_company_ids=[self.company.id])
        for upload in ({'filename':'SYNTHETIC.txt','content':base64.b64encode(raw).decode()},BinaryBytes(raw)):
            doc=evidence.create(dict(common,filename='SYNTHETIC.txt',upload=upload))
            self.assertEqual((bytes(doc.attachment_id.raw),doc.status,doc.uploaded_by.id),(raw,'pending',self.operator.id))
        for upload in ({'filename':'OTHER.txt','content':base64.b64encode(raw).decode()}, {'filename':'SYNTHETIC.txt'}, {'content':None}):
            self.assert_blocked(ValidationError,lambda:evidence.create(dict(common,filename='SYNTHETIC.txt',upload=upload)))
