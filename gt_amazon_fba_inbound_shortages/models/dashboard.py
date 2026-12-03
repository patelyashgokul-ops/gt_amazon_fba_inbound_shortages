"""Authorized single-company operational dashboard, no evidence payloads."""
from collections import defaultdict
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from .common import PREFIX


class Dashboard(models.AbstractModel):
    _name = 'gt.fba.dashboard'
    _description = 'FBA operational dashboard service'

    @api.model
    def dashboard_data(self, filters=None):
        if not (self.env.user.has_group(PREFIX + 'group_operator') or self.env.user.has_group(PREFIX + 'group_auditor')):
            raise AccessError(_('FBA access is required.'))
        f = filters or {}
        if not isinstance(f, dict) or set(f) - {'company_id', 'account_id', 'marketplace', 'date_from', 'date_to', 'shipment_status', 'claim_status', 'user_id'}:
            raise ValidationError(_('Unsupported dashboard filters.'))
        try:
            company = self.env['res.company'].browse(int(f.get('company_id') or self.env.company.id))
            if company not in self.env.companies:
                raise AccessError(_('Select one authorized company.'))
            company.check_access('read')
            start = fields.Date.to_date(f.get('date_from')) if f.get('date_from') else None
            end = fields.Date.to_date(f.get('date_to')) if f.get('date_to') else None
            if start and end and start > end:
                raise ValidationError(_('Date range is reversed.'))
            base = [('company_id', '=', company.id)]
            if f.get('account_id'):
                a = self.env['gt.fba.account'].browse(int(f['account_id'])).exists()
                a.check_access('read')
                if not a or a.company_id != company:
                    raise AccessError(_('Seller is outside the selected company.'))
                base += [('account_id', '=', a.id)]
            if f.get('marketplace'):
                if not isinstance(f['marketplace'], str) or len(f['marketplace']) > 128:
                    raise ValidationError(_('Invalid marketplace filter.'))
                base += [('marketplace_identifier', '=', f['marketplace'])]
            if f.get('user_id'):
                u = self.env['res.users'].browse(int(f['user_id'])).exists()
                u.check_access('read')
                if not u or company not in u.company_ids:
                    raise AccessError(_('Responsible user is outside the company.'))
                base += [('user_id', '=', u.id)]
        except (ValueError, TypeError):
            raise ValidationError(_('Invalid dashboard filter value.'))
        def period(domain, datefield):
            return domain + ([(datefield, '>=', start)] if start else []) + ([(datefield, '<=', end)] if end else [])
        shipments = period(base, 'dispatch_date')
        claims = period(base, 'creation_date')
        recoveries = period(base, 'recovery_date')
        if f.get('shipment_status'):
            if f['shipment_status'] not in dict(self.env['gt.fba.shipment']._fields['amazon_status'].selection):
                raise ValidationError(_('Invalid shipment status.'))
            shipments += [('amazon_status', '=', f['shipment_status'])]
            claims += [('shipment_id.amazon_status', '=', f['shipment_status'])]
            recoveries += [('shipment_id.amazon_status', '=', f['shipment_status'])]
        if f.get('claim_status'):
            if f['claim_status'] not in dict(self.env['gt.fba.claim']._fields['state'].selection):
                raise ValidationError(_('Invalid claim status.'))
            claims += [('state', '=', f['claim_status'])]
            shipments += [('claim_ids.state', '=', f['claim_status'])]
            recoveries += [('claim_id.state', '=', f['claim_status'])]
        S, C, R, Q = (self.env[m] for m in ('gt.fba.shipment', 'gt.fba.claim', 'gt.fba.recovery', 'gt.fba.reconciliation'))
        rec = [('state', '=', 'current'), ('shipment_id', 'in', S.search(shipments).ids)]
        today = fields.Date.today()
        from datetime import timedelta
        specs = {
            'shipments': ('Shipments', S, shipments),
            'receiving': ('Receiving in progress', S, shipments + [('amazon_status', '=', 'receiving')]),
            'shortages': ('Shipments with known shortages', Q, rec + [('shortage_units', '>', 0)]),
            'overages': ('Shipments with overages', Q, rec + [('overage_units', '>', 0)]),
            'incomplete': ('Incomplete receipt coverage', S, shipments + ['|', ('current_reconciliation_id', '=', False), ('current_reconciliation_id.coverage_status', '=', 'incomplete')]),
            'open_claims': ('Open claims', C, claims + [('recovery_resolution', 'in', ['open', 'review']), ('state', '!=', 'cancelled')]),
            'evidence': ('Evidence pending', C, claims + [('missing_count', '>', 0)]),
            'review': ('Awaiting manager review', C, claims + [('state', '=', 'review')]),
            'approved': ('Approved for submission', C, claims + [('state', '=', 'approved')]),
            'submitted': ('Submitted claims', C, claims + [('submitted_revision_id', '!=', False)]),
            'awaiting': ('Awaiting Amazon response', C, claims + [('state', 'in', ['submitted', 'awaiting'])]),
            'additional': ('Additional evidence requested', C, claims + [('state', '=', 'additional')]),
            'deadlines': ('Approaching verified deadlines', C, claims + [('deadline_verified', '=', True), ('submission_date', '=', False), ('deadline', '>=', today), ('deadline', '<=', today + timedelta(days=15))]),
            'unknown': ('Unknown deadline policy', C, claims + [('deadline_verified', '=', False)]),
            'stale': ('Stale claims requiring review', C, claims + [('stale', '=', True)]),
            'conflicts': ('Open recovery conflicts', self.env['gt.fba.recovery.review'], [('claim_id', 'in', C.search(claims).ids), ('state', '=', 'open'), ('kind', '!=', 'candidate')]),
        }
        cards = [{'key': key, 'label': label, 'value': model.search_count(domain), 'model': model._name, 'domain': domain} for key, (label, model, domain) in specs.items()]
        def sums(model, domain, names):
            data = model._read_group(domain, [], [n + ':sum' for n in names])
            return dict(zip(names, data[0] if data else [0] * len(names)))
        if Q.search_count(rec + [('currency_id','!=',company.currency_id.id)]) or C.search_count(claims + [('currency_id','!=',company.currency_id.id)]) or R.search_count(recoveries + [('company_currency_id','!=',company.currency_id.id)]):
            raise ValidationError(_('Historical FBA currency differs from the selected company currency. Review historical valuation before aggregating.'))
        q = sums(Q, rec, ['dispatched_units', 'received_units', 'shortage_units', 'known_exposure'])
        frozen_dispatch = sums(self.env['gt.fba.shipment.line'], [('shipment_id', 'in', S.search(shipments + [('state', '=', 'frozen')]).ids)], ['actual_qty'])['actual_qty']
        cards.append({'key': 'all_dispatched', 'label': 'Total frozen dispatched units', 'value': frozen_dispatch, 'model': S._name, 'domain': shipments + [('state', '=', 'frozen')]})
        c = sums(C, claims, ['effective_submitted_units', 'inventory_found_units', 'inventory_replacement_units', 'cash_reimbursed_units', 'total_recovered_units', 'unresolved_units', 'unresolved_cost'])
        for key, label in [('dispatched_units', 'Dispatched units in reconciled shipments'), ('received_units', 'Known received units'), ('shortage_units', 'Current known shortage units'), ('known_exposure', 'Provisional known shortage exposure')]:
            cards.append({'key': key, 'label': label, 'value': q[key], 'model': Q._name, 'domain': rec, 'money': key == 'known_exposure'})
        for key, label in [('effective_submitted_units', 'Submitted units'), ('total_recovered_units', 'Net recovered units'), ('unresolved_units', 'Unresolved submitted units'), ('unresolved_cost', 'Unresolved units at frozen cost'), ('inventory_found_units', 'Inventory found units'), ('inventory_replacement_units', 'Replacement units'), ('cash_reimbursed_units', 'Cash-reimbursed units')]:
            cards.append({'key': key, 'label': label, 'value': c[key], 'model': C._name, 'domain': claims, 'money': key == 'unresolved_cost'})
        cash_domain = recoveries + [('state', 'in', ['posted', 'fully_reversed'])]
        cash = sums(R, cash_domain, ['ledger_net_cash', 'ledger_unallocated_cash'])
        for key, label in [('ledger_net_cash', 'Actual net cash  /  transaction dates'), ('ledger_unallocated_cash', 'Unallocated net cash  /  transaction dates')]:
            cards.append({'key': key, 'label': label, 'value': cash[key], 'model': R._name, 'domain': cash_domain, 'money': True})
        cards.append({'key': 'percentage', 'label': 'Weighted unit recovery %', 'value': 100 * c['total_recovered_units'] / c['effective_submitted_units'] if c['effective_submitted_units'] else 0, 'model': C._name, 'domain': claims})
        charts = []
        charts.append({'title': 'Shipment status  /  current dispatch cohort', 'rows': [{'label': dict(Q._fields['classification'].selection).get(key, key or 'Unknown'), 'value': count} for key, count in Q._read_group(rec, ['classification'], ['__count'])]})
        missing_receipts = S.search_count(shipments + [('current_reconciliation_id', '=', False)])
        if missing_receipts:
            charts[0]['rows'].append({'label': 'No receipt / incomplete coverage', 'value': missing_receipts})
        charts.append({'title': 'Claim pipeline  /  creation dates', 'rows': [{'label': dict(C._fields['state'].selection).get(key, key or 'Unknown'), 'value': count} for key, count in C._read_group(claims, ['state'], ['__count'])]})
        charts.append({'title': 'Recovery breakdown  /  claim cohort', 'rows': [{'label': key.replace('_', ' ').title(), 'value': c[key]} for key in ('inventory_found_units', 'inventory_replacement_units', 'cash_reimbursed_units', 'unresolved_units')]})
        charts.append({'title': 'Current known shortages by dispatch month (not historical as-of)', 'rows': [{'label': str(month), 'value': qty, 'exposure': exposure, 'unknown_identities': unknown} for month, qty, exposure, unknown in Q._read_group(rec, ['dispatch_date:month'], ['shortage_units:sum','known_exposure:sum','unreported_identity_count:sum'])]})
        charts.append({'title': 'Actual cash by transaction month  /  gross / reversal / net', 'rows': [{'label': str(month), 'value': net, 'gross': gross, 'reversal': reversal} for month, gross, reversal, net in R._read_group(cash_domain, ['recovery_date:month'], ['ledger_gross_cash:sum', 'ledger_cash_reversal:sum', 'ledger_net_cash:sum'])]})
        for card in cards:
            card['tone'] = 'danger' if card['key'] in ('unresolved_units','unresolved_cost','known_exposure','shortage_units','conflicts') else 'warning' if card['key'] in ('incomplete','unknown','deadlines','evidence','stale') else 'success' if card['key'] in ('ledger_net_cash','total_recovered_units','inventory_found_units','cash_reimbursed_units','percentage') else 'blue'
        for chart in charts:
            maximum = max([abs(r['value']) for r in chart['rows']] or [1]) or 1
            for row in chart['rows']:
                row['width'] = '%s%%' % (100 * abs(row['value']) / maximum)
        tables = []
        for key, title, order in [('deadlines', 'Upcoming claim deadlines', 'deadline,id'), ('evidence', 'Pending evidence', 'missing_count desc,id'), ('awaiting', 'Pending Amazon responses', 'submission_date,id'), ('conflicts', 'Recovery conflicts', 'id desc'), ('shortages', 'Highest known shortage exposure', 'known_exposure desc,id')]:
            metric_label, model, domain = specs[key]
            records = model.search(domain, order=order, limit=10)
            columns = {
                'shortages':['Marketplace','Known shortage units','Known exposure (%s)' % company.currency_id.name,'Owner'],
                'deadlines':['Shipment','Verified deadline','Days remaining','Owner','Evidence verified'],
                'evidence':['Shipment','Missing requirements','Deadline status','Owner'],
                'awaiting':['Shipment','Amazon case','Submitted','Last response','Next follow-up'],
                'conflicts':['SKU identity','Potential overlap','Conflict type','Review owner'],
            }[key]
            rows = []
            for r in records:
                if key == 'shortages':
                    cells = [r.marketplace_identifier,str(r.shortage_units),str(r.known_exposure),r.user_id.name or 'Unassigned']
                    name = r.shipment_id.display_name
                elif key == 'deadlines':
                    cells = [r.shipment_id.display_name,str(r.deadline),str(r.days_remaining),r.user_id.name or 'Unassigned','%.1f%%' % r.evidence_pct]
                    name = r.name
                elif key == 'evidence':
                    cells = [r.shipment_id.display_name,str(r.missing_count),dict(C._fields['deadline_status'].selection).get(r.deadline_status,'Unknown'),r.user_id.name or 'Unassigned']
                    name = r.name
                elif key == 'awaiting':
                    cells = [r.shipment_id.display_name,r.case_id or 'No case',str(r.submission_date or 'Unknown'),str(r.last_response_date or 'No response'),str(r.next_followup or 'Not scheduled')]
                    name = r.name
                else:
                    cells = [r.identity,str(r.overlap_units),dict(r._fields['kind'].selection).get(r.kind,r.kind),r.claim_id.user_id.name or 'Unassigned']
                    name = r.claim_id.name
                rows.append({'id': r.id, 'name': name, 'cells': cells})
            tables.append({'key': key, 'title': title, 'model': model._name, 'columns':columns,'rows': rows})
        return {'company': company.name, 'currency': company.currency_id.name, 'company_id': company.id, 'cards': cards, 'charts': charts, 'tables': tables,
            'companies': self.env.companies.read(['name']), 'users': self.env['res.users'].search_read([('company_ids', 'in', [company.id]), ('share', '=', False)], ['name'], limit=200), 'accounts': self.env['gt.fba.account'].search_read([('company_id', '=', company.id)], ['name'], limit=500),
            'basis': 'Shipments: dispatch dates. Claims and recovery quantities: claim creation dates, lifetime effective recovery. Cash: transaction dates. Current exposure: latest reconciliation only. Incomplete coverage is provisional; metrics are internal analysis.'}

    @api.model
    def dashboard_action(self, key, filters=None):
        data = self.dashboard_data(filters)
        card = next((c for c in data['cards'] if c['key'] == key), None)
        if not card:
            raise ValidationError(_('Unknown dashboard metric.'))
        return {'type': 'ir.actions.act_window', 'name': card['label'], 'res_model': card['model'], 'view_mode': 'list,form', 'views': [[False,'list'],[False,'form']], 'domain': card['domain'],
            'context': {'allowed_company_ids': [data['company_id']]}}


