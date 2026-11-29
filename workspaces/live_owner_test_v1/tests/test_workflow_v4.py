from test_ab import call, env, ok
from test_batch_operations import committed
from test_handoff import prepare


def test_committed_batch_links_scoped_fees_to_audit_and_clean_finance_review(env):
    _, preview, batch = committed(env, n=2)
    clients = env[1]
    finance = clients['finance']
    path = '/api/v2/imports/' + batch['object_id'] + '/audit-items'

    assert finance.get(path.replace(batch['object_id'], 'UNKNOWN-BATCH')).status_code == 404
    assert clients['warehouse'].get(path).status_code == 403
    preview_items = finance.get('/api/v2/imports/' + preview['id'] + '/audit-items')
    assert preview_items.status_code == 404
    items = finance.get(path).json()['items']
    assert [r['charge_id'] for r in items] == ['B3-FEE-0', 'B3-FEE-1']
    assert clients['supervisor'].get(path).json()['items'] == items
    assert all(r['case_id'] is None for r in items)

    case = ok(call(env, 'audit_charge', items[0]))
    detail_path = '/api/v2/workbench/' + case['object_id']
    view = finance.get(detail_path).json()
    assert view['business_branch'] == 'CLEAN'
    review, = view['business_actions']
    assert review['options']['decision'] == ['REVIEWED_NO_DIFFERENCE']
    assert finance.get(path).json()['items'][0]['case_id'] == case['object_id']
    assert finance.get(path).json()['items'][1]['case_id'] is None
    assert call(env, 'review_case', case, who='supervisor', run_id=view['current_run_id'], decision='REVIEWED_NO_DIFFERENCE').status_code == 403

    updated = ok(call(env, 'review_case', case, run_id=view['current_run_id'], decision='REVIEWED_NO_DIFFERENCE'))
    view = finance.get(detail_path).json()
    assert view['done'] and not view['mine']
    assert view['status'] == 'AUDIT_REVIEW_COMPLETE'
    assert view['current_run_id'] == updated['data']['run_id'] == case['data']['run_id']
    assert updated['data']['review_status'] == 'REVIEWED_NO_DIFFERENCE'
    assert view['financial_approval'] == 'NOT_GRANTED'
    assert prepare(env, [(updated, 'VERIFIED_RESULT')])['data']['status'] == 'READY_FOR_HANDOFF'
