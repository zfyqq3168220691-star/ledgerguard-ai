"""Generate the fictional release scenarios through the normal business commands."""

import base64
import json
from calendar import monthrange
from contextlib import ExitStack
from uuid import uuid4

from fastapi.testclient import TestClient
from app.main import create_app

ORIGIN = 'http://127.0.0.1:18272'


def seed(path, day):
    app = create_app(path, ORIGIN, True)
    with ExitStack() as stack:
        clients = {}
        for role in ('finance', 'warehouse', 'supervisor'):
            client = stack.enter_context(TestClient(app, base_url=ORIGIN))
            client.headers.update({'Origin': ORIGIN, 'X-LedgerGuard-Client': '41A'})
            response = client.post('/api/v2/login', json={
                'username': role, 'password': role.capitalize() + '-ledgerguard-local!',
            })
            response.raise_for_status()
            client.headers['X-CSRF-Token'] = response.json()['csrf']
            clients[role] = client

        def command(action, target=None, *, role='finance', **fields):
            ident = target['object_id'] if target else '_'
            response = clients[role].post('/api/v2/commands/' + action + '/' + ident, json={
                'expected_version': target['version'] if target else 0,
                'reason': '评审空间示例业务办理', 'fields': fields,
            }, headers={'Idempotency-Key': uuid4().hex})
            if not response.is_success:
                raise RuntimeError(f'{action}: {response.status_code} {response.text}')
            return response.json()['record']

        def get(route, role='finance'):
            response = clients[role].get('/api/v2' + route)
            response.raise_for_status()
            return response.json()

        start = day.replace(day=1).isoformat()
        end = day.replace(day=monthrange(day.year, day.month)[1]).isoformat()
        windows = {'period_start': start, 'period_end': end}
        service_day = day.isoformat()

        def imported_case(name, identifier, *, missing=False, billed='21.00'):
            customer = command('create_customer', name=name, warehouse_id='WH-LA01')
            quote = command('create_quote', customer_id=customer['object_id'], unit_price='0.20',
                            valid_from=start, valid_to=end)
            quote = command('activate_quote', quote, role='supervisor', demo_policy_ack=True)
            sku = 'TAG-' + identifier
            request = command('create_request', quote_id=quote['id'], sku=sku, requested_qty='100',
                              service_day=service_day)
            request = command('submit_request', request)
            request = command('confirm_request', request, role='supervisor')
            work = command('create_work', role='warehouse', request_id=request['id'], sku=sku,
                           operation_id='OP-' + identifier, status='DONE',
                           completed_qty=None if missing else '100', completed_at=service_day + 'T17:00:00Z',
                           evidence_ref='WMS-' + identifier, attested=not missing)
            charge = command('import_charge', request_id=request['object_id'], work_id=work['object_id'],
                             charge_id='FEE-' + identifier, fee_qty='100', unit_price='0.20',
                             amount_ex_tax=billed, charge_date=service_day,
                             source_document='费用台账.xlsx / 贴标费用 / 第2行')
            case = command('audit_charge', charge)
            return customer, quote, request, work, charge, case

        customer, quote, request, work, charge, case = imported_case('云帆商贸', 'LG-1001')
        view = get('/cases/' + case['object_id'])
        assert view['current_run']['data']['result']['audit_result'] == 'MISMATCH'
        case = command('review_case', view['case'], run_id=view['current_run']['id'],
                       decision='CONFIRMED_EXCEPTION')
        case = command('propose_disposition', case, treatment='EXTERNAL_CORRECTION', next_owner='finance',
                       basis='贴标已完成100件，按每件0.20美元核得20美元，核对外部费用差额。')
        case = command('decide_disposition', case, role='supervisor', decision='APPROVE')
        view = get('/cases/' + case['object_id'])
        snapshot = view['input']['data']['snapshot']
        operation = snapshot['data']['wms_operations'][0]
        case = command('report_correction', case, original_charge_id=charge['id'],
                       base_input_id=view['input']['id'], quote_id=snapshot['bindings']['quote'],
                       work_id=snapshot['bindings']['work'], sho_id=operation['sho_id'],
                       operation_id=operation['operation_id'], sku=operation['sku'],
                       external_charge_id='EXT-LG-1001', document_ref='外部更正凭证-LG-1001',
                       fee_qty='100', unit_price='0.20', amount_ex_tax='20.00', charge_date=service_day)
        case = command('verify_disposition', case)
        case = command('close_disposition', case, role='supervisor')
        assert case['data']['disposition_status'] == 'CLOSED'
        period = command('create_period', customer_id=customer['object_id'], **windows)
        assessment = command('assess_period', period)
        period = command('prepare_period', period, role='supervisor', assessment_id=assessment['id'])
        assert get('/periods/' + period['object_id'])['report']['prepared_effective']
        prep = command('prepare_handoff', customer_id=customer['object_id'], warehouse_id='WH-LA01',
                       recipient_identifier='SIM-FINANCE', **windows, items=[{
                           'source_id': case['object_id'], 'expected_version': case['version'],
                           'purpose': 'VERIFIED_RESULT',
                       }])
        package = command('create_handoff_package', preparation_id=prep['id'])
        archive = clients['finance'].get('/api/v2/handoff/packages/' + package['id'] + '/download.zip')
        archive.raise_for_status()
        receipt = get('/handoff/packages/' + package['id'] + '/simulated-receipt.json')
        command('import_handoff_receipt', package, filename='receipt-LG-1001.json',
                content_base64=base64.b64encode(json.dumps(receipt, ensure_ascii=False).encode()).decode())
        result = get('/handoff/packages/' + package['id'])
        assert result['receipt_status'] == 'ALL_REPORTED_RECEIVED'
        pending_customer, _, _, _, _, pending = imported_case('林序家居', 'LG-1002', missing=True, billed='20.00')
        ticket = command('open_ticket', pending, assignee='warehouse')
        tasks = get('/workbench?view=mine', 'warehouse')['items']
        assert any(item['id'] == pending['object_id'] for item in tasks)
        blocked_period = command('create_period', customer_id=pending_customer['object_id'], **windows)
        command('assess_period', blocked_period)
        assert get('/periods/' + blocked_period['object_id'])['report']['status'] == 'BLOCKED'

        review_customer, _, _, _, _, reviewed_case = imported_case('澄野家居', 'LG-1003', billed='20.00')
        review_view = get('/cases/' + reviewed_case['object_id'])
        reviewed_case = command('review_case', review_view['case'], run_id=review_view['current_run']['id'],
                                decision='EVIDENCE_GAP_RESOLVED')
        pending_handoff = command('prepare_handoff', customer_id=review_customer['object_id'], warehouse_id='WH-LA01',
                                  recipient_identifier='SIM-WMS', **windows, items=[{
                                      'source_id': reviewed_case['object_id'], 'expected_version': reviewed_case['version'],
                                      'purpose': 'VERIFIED_RESULT',
                                  }])
        pending_package = command('create_handoff_package', preparation_id=pending_handoff['id'])
        clients['finance'].get('/api/v2/handoff/packages/' + pending_package['id'] + '/download.zip').raise_for_status()
        assert get('/health')['model_calls'] == 0
    return {'closed_case': case['object_id'], 'completed_charge': 'FEE-LG-1001',
            'pending_case': pending['object_id'], 'warehouse_ticket': ticket['object_id'],
            'period': period['object_id'], 'handoff_package': package['object_id'], 'billing_window': windows}

