"""Read the authorized fees from one committed import and their current audit links."""
from fastapi import Request

from . import core as c


def install(app, path):
    @app.get('/api/v2/imports/{ident}/audit-items')
    def audit_items(ident: str, request: Request):
        user = app.state.authenticate(request)['user']
        if user['role'] not in ('FINANCE', 'SUPERVISOR'):
            c.fail('ROLE_FORBIDDEN', 403)
        db = c.connect(path)
        try:
            db.execute('BEGIN')
            batch = c.get(db, user, ident, 'import_batch', current=True)
            if batch['data']['status'] != 'COMMITTED':
                c.fail('IMPORT_NOT_COMMITTED')
            quote = c.get(db, user, batch['data']['quote_id'], 'quote')
            fees = []
            for version in batch['data']['native_ids']:
                record = c.get(db, user, version)
                if record['kind'] != 'imported':
                    continue
                charge = c.get(db, user, record['object_id'], 'imported', current=True)
                link = db.execute(
                    "SELECT object_id FROM business_keys WHERE namespace='case' AND key=?",
                    (charge['object_id'],),
                ).fetchone()
                case = c.get(db, user, link[0], 'case', current=True) if link else None
                fee = charge['data']
                fees.append({
                    'object_id': charge['object_id'], 'version': charge['version'],
                    'charge_id': fee['charge_id'], 'amount': fee['amount_ex_tax'],
                    'currency': fee['currency'], 'charge_date': fee['charge_date'],
                    'case_id': case['object_id'] if case else None,
                })
            customer = c.get(db, user, batch['customer_id'], 'customer', current=True)
            return {
                'batch_id': batch['object_id'], 'customer': customer['data']['name'],
                'warehouse_id': batch['warehouse_id'], 'quote_version_id': quote['id'],
                'period_start': batch['data']['task']['period_start'],
                'period_end': batch['data']['task']['period_end'],
                'items': fees,
            }
        finally:
            db.close()
