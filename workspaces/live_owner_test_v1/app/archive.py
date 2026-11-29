"""Scoped display details for customer, quote, request and fulfillment archives."""
from datetime import datetime
from zoneinfo import ZoneInfo

from . import billing, core as c, rate_history, customer_names

KINDS = frozenset(('customer', 'quote', 'request', 'work'))
SCOPE = ('tenant_id', 'organization_id', 'customer_id', 'warehouse_id')


def business_today():
    return datetime.now(ZoneInfo('America/Los_Angeles')).date().isoformat()


def related(db, user, origin, ident, kind, *, current=False):
    if not ident:
        return None
    record = c.head(db, ident) if current else c.raw(db, ident)
    if (record and record['kind'] == kind
            and all(origin[key] == record[key] for key in SCOPE)
            and c.permitted(db, user, record)):
        return record
    return None


def quote_summary(db, user, record, day):
    head = related(db, user, record, record['object_id'], 'quote', current=True)
    if not head or head['id'] != record['id']:
        return {'state': 'HISTORY', 'day': day}
    fields = record['data']
    pending = record['version'] if fields['status'] == 'DRAFT' else None
    previous = None
    for row in db.execute(
        """SELECT payload FROM records WHERE object_id=? AND version<?
           AND json_extract(payload,'$.data.status')='ACTIVE'
           ORDER BY version DESC""",
        (record['object_id'], record['version']),
    ):
        candidate = c.unpack(row)
        if all(candidate[key] == record[key] for key in SCOPE) and c.permitted(db, user, candidate):
            previous = candidate
            break

    if fields['status'] == 'DISABLED':
        state = 'DISABLED'
    elif pending is not None:
        state = 'DRAFT'
        if previous:
            historical = rate_history.assess(db, previous, day, existing=True)
            if historical['valid']:
                state = 'EXISTING_ONLY'
            elif historical['code'] == 'STALE_SOURCE_VERSION':
                state = 'NEEDS_POLICY'
            elif historical['code'] == 'RATE_NOT_EFFECTIVE' and day > previous['data']['valid_to']:
                state = 'EXPIRED'
    else:
        assessed = rate_history.assess(db, record, day, existing=False)
        if assessed['valid']:
            state = 'APPLICABLE'
        elif assessed['code'] == 'RATE_NOT_EFFECTIVE':
            state = 'UPCOMING' if day < fields['valid_from'] else 'EXPIRED'
        else:
            state = 'BLOCKED'
    return {
        'state': state,
        'day': day,
        'pending_version': pending,
        'previous_active_id': previous['id'] if previous else None,
        'previous_active_version': previous['version'] if previous else None,
    }


def context(db, user, record, day, *, detail=False):
    kind, fields = record['kind'], record['data']
    result = {}
    if kind != 'customer':
        customer = related(db, user, record, record['customer_id'], 'customer', current=True)
        if customer:
            result['customer_name'] = customer_names.display_name(customer)
    if kind == 'quote' and user['role'] in ('FINANCE', 'SUPERVISOR'):
        result['quotation'] = quote_summary(db, user, record, day)
    elif kind == 'request':
        if detail and c.head(db, record['object_id'])['id'] == record['id']:
            report = billing.readiness(db, user, record['id'])
            if user['role'] == 'WAREHOUSE':
                report = {key: report[key] for key in ('work_id', 'work_version', 'recorded_completed_qty')}
            result['billing'] = report
    elif kind == 'work':
        request = related(db, user, record, fields.get('request_id'), 'request')
        if request and request['object_id'] == fields.get('request_object_id'):
            result['request_id'] = request['object_id']
            result['request_version'] = request['version']
            result['requested_qty'] = request['data']['requested_qty']
    return result
