import base64
import hashlib
from io import BytesIO

from openpyxl import Workbook

from test_ab import call, env, ok, quote
from test_batch_operations import dataset, preview
from test_f import imported_case
from test_workbench import get


def workbook(name, sheets):
    book = Workbook()
    book.remove(book.active)
    for sheet, source_rows in sheets.items():
        tab = book.create_sheet(sheet)
        tab.append(list(source_rows[0]))
        for row in source_rows:
            tab.append(list(row.values()))
    with BytesIO() as out:
        book.save(out)
        return {'filename': name, 'content_base64': base64.b64encode(out.getvalue()).decode()}


def test_multiple_xlsx_explicit_mapping_keeps_original_amount_and_file_coordinates(env):
    rate = quote(env)
    data = dataset(prefix='MAPPING')
    fee = data.pop('fee_charges')[0]
    fee.pop('amount_ex_tax')
    fee['费用净额'] = '21.00'
    inputs = [workbook('billing.xlsx', {'费用明细': [fee]}), workbook('operations.xlsx', data)]
    finance = env[1]['finance']
    inspect = finance.post('/api/v2/import-intake/inspect', json={'files': inputs})
    assert inspect.status_code == 200, inspect.text
    response = inspect.json()
    assert response['suggestion_source'] == 'LOCAL_HEADER_SIMILARITY'
    billing = response['sheets'][0]
    assert billing['suggested_table'] == 'fee_charges' and billing['table'] is None
    suggestion = next(c for c in billing['columns'] if c['label'] == '费用净额')
    assert suggestion['suggestions']['fee_charges'][0] == 'amount_ex_tax'
    assert '21.00' not in inspect.text

    fields = {'quote_id': rate['id'], 'period_start': '2026-09-01', 'period_end': '2026-09-30',
              'customer_id': rate['customer_id'], 'warehouse_id': rate['warehouse_id'], 'files': inputs}
    unknown = ok(call(env, 'preview_import', **fields))
    assert unknown['data']['status'] == 'REJECTED'
    mappings = [{'file': 'billing.xlsx', 'sheet': '费用明细', 'table': 'fee_charges',
                 'columns': [{'index': suggestion['index'], 'field': 'amount_ex_tax'}]}]
    draft = ok(call(env, 'preview_import', **fields, mappings=mappings))
    assert draft['data']['status'] == 'PREVIEW_READY', draft['data']['errors']
    saved = ok(call(env, 'commit_import', draft))
    [mapped] = saved['data']['column_mappings']
    original = base64.b64decode(inputs[0]['content_base64'])
    assert mapped['sha256'] == hashlib.sha256(original).hexdigest()
    assert mapped['columns'][0]['source_header'] == '费用净额'
    stored_file = finance.get('/api/v2/imports/'+saved['object_id']+'/files/0')
    assert stored_file.content == original
    charges = finance.get('/api/v2/lists/imported').json()['items']
    [charge] = charges
    assert charge['data']['amount_ex_tax'] == '21.00'
    case = ok(call(env, 'audit_charge', charge))
    run = finance.get('/api/v2/cases/'+case['object_id']).json()['current_run']
    assert run['data']['result']['audit_result'] == 'MISMATCH'
    refs = [ref for ref in run['data']['result']['evidence'] if ref['field'] == 'amount_ex_tax']
    assert [(ref['sheet'], ref['row'], ref['sha256']) for ref in refs] == [('费用明细', 2, mapped['sha256'])]


def test_duplicate_business_sheet_and_reassigned_canonical_column_are_blocked(env):
    rate = quote(env)
    data = dataset()
    a = workbook('data.xlsx', data)
    b = workbook('duplicate.xlsx', {'fee_charges': data['fee_charges']})
    fields = {'quote_id': rate['id'], 'period_start': '2026-09-01', 'period_end': '2026-09-30'}
    rejected = ok(call(env, 'preview_import', **fields, files=[a, b]))
    assert rejected['data']['status'] == 'REJECTED'
    assert any(error['message'] == 'DUPLICATE_IMPORT_TABLE' for error in rejected['data']['errors'])
    assert call(env, 'commit_import', rejected).status_code == 409
    response = call(env, 'preview_import', **fields, files=[a],
                    mappings=[{'file': 'data.xlsx', 'sheet': 'fee_charges', 'table': 'fee_charges',
                               'columns': [{'index': 3, 'field': 'sho_id'}]}])
    assert response.json()['detail'] == 'INVALID_IMPORT_MAPPING'


def test_import_scope_reports_draft_and_period_eligibility(env):
    draft = quote(env, active=False)
    route = '/api/v2/import-intake/options'
    params = {'customer_id': draft['customer_id'], 'warehouse_id': draft['warehouse_id']}
    finance = env[1]['finance']
    before = finance.get(route, params=params).json()
    assert before['status'] == 'DRAFT_ONLY' and before['quotes'] == []
    assert any(item['id'] == draft['customer_id'] for item in before['customers'])
    ok(call(env, 'activate_quote', draft, who='supervisor', demo_policy_ack=True))
    assert finance.get(route, params={**params, 'start': '2026-10-01'}).json()['status'] == 'NO_APPLICABLE_QUOTE'
    assert finance.get(route, params={**params, 'start': '2026-09-10'}).json()['status'] == 'READY'
    assert env[1]['warehouse'].get(route).status_code == 403
    assert finance.get(route, params={**params, 'customer_id': 'DENIED-C3'}).status_code == 404


def test_stale_quote_moves_to_supervisor_and_duplicate_audit_returns_existing_run(env):
    charge, case = imported_case(env)
    finance = env[1]['finance']
    original = finance.get('/api/v2/cases/'+case['object_id']).json()
    qid = original['input']['data']['snapshot']['bindings']['quote']
    rate = finance.get('/api/v2/records/'+qid).json()['record']
    updated = ok(call(env, 'revise_quote', rate, customer_id=rate['customer_id'], unit_price='0.30',
                      valid_from=rate['data']['valid_from'], valid_to=rate['data']['valid_to']))
    case_view = get(env, case['object_id'])
    assert case_view['status'] == 'WAITING_QUOTE_POLICY'
    assert case_view['owner_id'] == 'supervisor' and not case_view['mine']
    assert case_view['quote_block']['current_version'] == updated['version']
    assert any(a.get('module') == 'contracts' for a in case_view['business_actions'])
    listing = get(env, who='supervisor', owner='supervisor', view='mine')
    assert {'id': 'supervisor', 'role_label': '主管'} in listing['filters']['owner_options']
    assert any(r['id'] == case['object_id'] for r in listing['items'])
    duplicate = call(env, 'audit_charge', charge)
    assert duplicate.status_code == 200
    assert duplicate.json()['audit_reused'] is True
    assert duplicate.json()['audit_stale_sources'][0]['kind'] == 'quote'
    assert duplicate.json()['record']['data']['run_id'] == original['current_run']['id']
    ok(call(env, 'change_rate_policy', updated, who='supervisor', source_quote_id=rate['id'],
            policy='RETAIN_HISTORICAL', expected_policy_version=0, support_ref='SYNTHETIC-RATE-POLICY',
            prototype_ack=True))
    recovered = get(env, case['object_id'])
    assert recovered['owner_id'] == 'finance' and recovered['mine']
    assert recovered['quote_block'] is None
    assert recovered['current_run_id'] == original['current_run']['id']
