from uuid import uuid4

from app import core
from business_ai.orchestrator import Orchestrator, route
from test_ab import call, env, ok
from test_f import imported_case


def test_ai_roles_gate_related_fulfillment_before_model_and_keep_scoped_direct_reads(env, tmp_path):
    app, clients = env
    engine = Orchestrator(app.state.db_path, tmp_path / 'history.db')
    engine.offline_business_reads = True
    app.state.business_ai = engine
    charge, case = imported_case(env)
    with core.connect(app.state.db_path) as db:
        finance, warehouse = [
            dict(db.execute('SELECT id,role,tenant_id,organization_id FROM users WHERE id=?', (name,)).fetchone())
            for name in ('finance', 'warehouse')
        ]
    fee = charge['data']['charge_id']
    request_id = charge['data']['request_object_id']
    assert route(request_id + ' 目前是什么状态？')[0] == 'get_application_detail'
    assert engine.tools.call(finance, 'get_fulfillment_records', {'identifier': fee})['facts']
    denied = engine.tools.call(warehouse, 'get_fulfillment_records', {'identifier': fee})
    assert denied['status'] == 'ACCESS_DENIED_OR_UNRESOLVED' and not denied['facts']
    authorized = engine.tools.call(warehouse, 'get_application_detail', {'identifier': request_id})
    assert {'requested_qty', 'status'} <= {f['field'] for f in authorized['facts']}
    assert 'quote_id' not in {f['field'] for f in authorized['facts']}
    thread = clients['warehouse'].post('/api/v2/rag/threads', json={}).json()
    before = engine.provider.ledger.stats('LIVE')['attempts']
    response = clients['warehouse'].post('/api/v2/rag/ask', json={
        'question': fee + ' 的原始金额是多少？', 'thread_id': thread['id'],
        'expected_version': thread['version'], 'turn_id': uuid4().hex,
    })
    assert response.status_code == 200, response.text
    answer = response.json()['answer']
    assert answer['mode'] == 'DETERMINISTIC_ACCESS_RESULT'
    assert not answer['business']['facts']
    response = clients['warehouse'].post('/api/v2/agent/investigations', json={
        'question': '调查' + fee + '的履约差异', 'request_id': uuid4().hex,
    })
    assert response.status_code == 200 and response.json()['reason'] == 'ROLE_SCOPE_RESTRICTED'
    assert engine.provider.ledger.stats('LIVE')['attempts'] == before
    ok(call(env, 'open_ticket', case, assignee='warehouse'))
    result = engine.tools.call(warehouse, 'get_case_overview', {'identifier': case['object_id']})
    assert result['facts']
    assert not {'amount_ex_tax', 'current_run_id', 'audit'} & {f['field'] for f in result['facts']}


def test_access_profile_matches_read_only_registry(env):
    _, clients = env
    for role in ('finance', 'warehouse', 'supervisor'):
        response = clients[role].get('/api/v2/ai/tools')
        assert response.status_code == 200
        result = response.json()
        assert result['access']['read_only'] and result['access']['business_query']
        tools = {t['name'] for t in result['tools']}
        assert 'get_fulfillment_records' in tools
        assert ('get_fee_detail' in tools) is (role != 'warehouse')
