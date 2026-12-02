"""Pure deterministic whole-unit reconciliation. No ORM or source mutations."""
import math

RULES_VERSION = '3.0.0'


def quantity(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or value != int(value):
        raise ValueError('Sellable quantities must be finite non-negative whole units.')
    return int(value)


def compare(dispatched, received, cost, verified, rounding):
    d = quantity(dispatched)
    known = received is not None
    r = quantity(received) if known else 0
    if cost is not None and (not math.isfinite(cost) or cost < 0):
        raise ValueError('Frozen cost must be finite and non-negative.')
    cost_known = bool(verified and cost is not None)
    variance = d - r if known else 0
    shortage = max(variance, 0) if known else 0
    overage = max(-variance, 0) if known else 0
    classification = ('unreported' if not known else 'unexpected' if not d else
                      'shortage' if shortage else 'overage' if overage else 'matched')
    return dict(dispatched_qty=d, received_qty=r, received_known=known,
                matched_qty=min(d, r) if known else 0, variance=variance,
                shortage_qty=shortage, overage_qty=overage,
                unexpected=not d and known, unreported=not known,
                explicit_zero=known and r == 0, classification=classification,
                cost_verified=cost_known, unit_cost=cost if cost is not None else 0, cost_available=cost is not None,
                exposure_available=known and (not shortage or cost_known),
                exposure=rounding(shortage * cost) if known and shortage and cost_known else 0)


def totals(lines, rounding):
    result = {name: sum(l[field] for l in lines) for name, field in (
        ('dispatched_units', 'dispatched_qty'), ('received_units', 'received_qty'),
        ('matched_units', 'matched_qty'), ('shortage_units', 'shortage_qty'),
        ('overage_units', 'overage_qty'))}
    result['unexpected_units'] = sum(l['received_qty'] for l in lines if l['unexpected'])
    result['unreported_units'] = sum(l['dispatched_qty'] for l in lines if not l['received_known'])
    result['known_exposure'] = rounding(sum(l['exposure'] for l in lines))
    result['frozen_dispatch_cost'] = rounding(sum(rounding(l['dispatched_qty'] * l['unit_cost']) for l in lines if l['cost_verified']))
    for c in ('matched', 'shortage', 'overage', 'unreported', 'unexpected'):
        result[c + '_count'] = sum(l['classification'] == c for l in lines)
    dispatched = [l for l in lines if l['dispatched_qty']]
    reported = [l for l in dispatched if l['received_known']]
    result.update(dispatched_identity_count=len(dispatched), reported_identity_count=len(reported),
                  unreported_identity_count=len(dispatched)-len(reported),
                  affected_identity_count=sum(l['classification'] != 'matched' for l in lines))
    d = result['dispatched_units']
    result['dispatch_unit_coverage_pct'] = (d-result['unreported_units']) / d * 100 if d else 0
    result['sku_coverage_pct'] = len(reported) / len(dispatched) * 100 if dispatched else 0
    result['matched_dispatch_pct'] = result['matched_units'] / d * 100 if d else 0
    result['known_shortage_pct'] = result['shortage_units'] / d * 100 if d else 0
    result['sku_matching_pct'] = result['matched_count'] / len(dispatched) * 100 if dispatched else 0
    available = [l for l in dispatched if l['exposure_available']]
    result['exposure_completeness'] = ('complete' if len(available) == len(dispatched) else 'partial' if available else 'unavailable')
    result['cost_complete'] = all(l['cost_verified'] for l in dispatched)
    if d != result['matched_units'] + result['shortage_units'] + result['unreported_units'] or result['received_units'] != result['matched_units'] + result['overage_units']:
        raise ValueError('Reconciliation quantity invariants failed.')
    return result


def classify(totals, coverage, status, reliable):
    if not reliable or status == 'unknown':
        return 'status_verification'
    if status == 'cancelled':
        return 'manual_investigation'
    if coverage != 'complete':
        return 'incomplete'
    s, o = totals['shortage_units'], totals['overage_units']
    if s and o:
        return 'mixed'
    if status != 'closed':
        return 'provisional' if s else 'overage' if o else 'receiving'
    return 'shortage' if s else 'overage' if o else 'matched'
