"""Measured synthetic workload, explicitly records actual dataset mix."""
import json
import platform
import time
from pathlib import Path
from odoo import fields
from odoo.tests import tagged
from .test_recovery_operations import TestRecoveryOperations


@tagged('post_install', '-at_install', '-fba_phase5_extended', 'fba_phase5_performance')
class TestRecoveryPerformance(TestRecoveryOperations):
    def test_dashboard_representative_workload(self):
        c = self.submitted()
        mappings = [self.mapping] + [self.make_mapping(self.product, 'SYNTHETIC-PERF-%s' % i, 'PERF-FNSKU-%s' % i) for i in range(9)]
        shipments = self.menv['gt.fba.shipment'].create([{'company_id': self.company.id,
            'account_id': self.account.id, 'warehouse_id': self.warehouse.id, 'source_mode': 'external',
            'source_explanation': 'SYNTHETIC workload, not actual dispatched inventory',
            'amazon_shipment_id': 'SYNTHETIC-PERF-%s' % i, 'dispatch_date': fields.Date.today()} for i in range(1000)])
        self.menv['gt.fba.shipment.line'].create([{'company_id': self.company.id, 'shipment_id': s.id,
            'mapping_id': m.id, 'actual_qty': 10} for s in shipments for m in mappings])
        recoveries = self.menv['gt.fba.recovery'].create([{'claim_id': c.id, 'recovery_type': 'cash',
            'external_reference': 'SYNTHETIC-PERF-TX-%s' % i, 'amount': 1,
            'source': 'SYNTHETIC workload draft: no actual external transaction.'} for i in range(2000)])
        self.env.flush_all()
        self.env.invalidate_all()
        query_start = self.env.cr.sql_log_count
        start = time.perf_counter()
        data = self.menv['gt.fba.dashboard'].dashboard_data({'company_id': self.company.id})
        elapsed = time.perf_counter() - start
        queries = self.env.cr.sql_log_count - query_start
        # Count the real measured company cohort, including any independently
        # committed concurrency fixtures. These metadata queries are outside
        # the timed dashboard request and its query counter.
        domain=[('company_id','=',self.company.id)]
        observed={model:self.menv[model].search_count(domain) for model in (
            'gt.fba.shipment','gt.fba.shipment.line','gt.fba.claim','gt.fba.import.batch',
            'gt.fba.reconciliation','gt.fba.recovery')}
        observed['submitted_claims']=self.menv['gt.fba.claim'].search_count(domain+[('submitted_revision_id','!=',False)])
        observed['posted_recoveries']=self.menv['gt.fba.recovery'].search_count(domain+[('state','in',['posted','fully_reversed'])])
        result = {'synthetic': True, 'environment': platform.platform(), 'odoo': '20.0 local Community source',
            'shipments_added': len(shipments), 'sku_lines_added': 10000, 'claims_added': 1,
            'observed_company_totals':observed,
            'recovery_transactions_added': len(recoveries), 'recovery_mix': '2000 draft cash transactions; no fake posted payments',
            'authorized_companies': 1, 'unauthorized_company_fixture': True,
            'dashboard_seconds': elapsed, 'query_count': queries, 'cards': len(data['cards']),
            'limitations': 'Workload adds one submitted claim; observed totals also include any retained concurrency fixtures. This does not establish performance at 500 submitted claims/2000 posted recoveries.'}
        (Path(__file__).resolve().parents[1] / '.test/phase5_performance.json').write_text(json.dumps(result, indent=2))
        self.assertLess(queries, 200, 'Dashboard queries must remain bounded independently of shipment SKU rows')
        self.assertTrue(all(len(t['rows']) <= 10 for t in data['tables']))
