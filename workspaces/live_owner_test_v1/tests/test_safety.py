import json,sqlite3
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from test_ab import env,call,ok,quote,ORIGIN
from test_cd import work
from test_f import imported_case,caseview,flow
from app import core as c
import pytest
@pytest.mark.parametrize('headers',[{'Origin':'http://evil.invalid'},{'Host':'evil.invalid'},{'X-CSRF-Token':'fake'},{'X-Forwarded-For':'127.0.0.1'},{'Forwarded':'for=127.0.0.1'}])
def test_csrf_origin_host_boundary(env,headers):
 cl=env[1]['finance']
 r=cl.post('/api/v2/commands/create_customer/_',json={'expected_version':0,'reason':'未获准来源模拟请求','fields':{'name':'不可保存客户'}},headers={'Idempotency-Key':c.uid(),**headers})
 assert r.status_code==403
 assert len(cl.get('/api/v2/state').json()['customer'])==1
def test_forged_role_and_scope_are_not_accepted(env):
 cl=env[1]['warehouse']
 assert cl.post('/api/v2/commands/create_customer/_',json={'expected_version':0,'reason':'伪造角色测试','fields':{'name':'test','role':'FINANCE'}},headers={'Idempotency-Key':c.uid()}).status_code==403
 assert call(env,'create_customer',name='伪造租户',tenant_id='other').status_code==422
def test_logout_cookies_and_expiry(env):
 app,clients=env;cl=clients['finance']
 assert cl.post('/api/v2/logout',json={}).status_code==200
 assert cl.get('/api/v2/state').status_code==401
 for info in app.state.sessions.values():info['last']-=1801
 assert clients['warehouse'].get('/api/v2/me').status_code==401
def test_credentials_not_echoed_in_validation(env):
 cl=env[1]['finance'];secret='NOT-REAL-SECRET-CONTROL'
 r=cl.post('/api/v2/login',json={'username':'finance','password':secret,'extra':secret})
 assert r.status_code==422 and secret not in r.text
def test_concurrent_same_version_only_one_transition(env):
 q=quote(env,False)
 with ThreadPoolExecutor(2) as pool:codes=list(pool.map(lambda _:call(env,'activate_quote',q,who='supervisor',demo_policy_ack=True).status_code,range(2)))
 assert sorted(codes)==[200,409]
def test_allocation_other_customer_is_rejected_and_no_leak(env):
 app,clients=env;db=c.connect(app.state.db_path)
 user={'id':'other','role':'FINANCE','tenant_id':'OTHER-TENANT','organization_id':'ORG-OTHER'}
 original=c.head(db,'DENIED-C2');db.close()
 assert clients['finance'].get('/api/v2/trace/'+original['id']).status_code==404
 assert clients['warehouse'].get('/api/v2/records/'+original['id']).status_code==404
def test_other_run_not_allowed_for_case_review(env):
 ch,case=imported_case(env)
 q=[x for x in env[1]['finance'].get('/api/v2/state').json()['quote'] if x['data']['status']=='ACTIVE'][0]
 r=ok(call(env,'create_request',quote_id=q['id'],sku='SKU-OTHER',requested_qty='100',service_day='2026-09-11'))
 r=ok(call(env,'submit_request',r));r=ok(call(env,'confirm_request',r,who='supervisor'))
 w=ok(call(env,'create_work',who='warehouse',request_id=r['id'],operation_id='OP-OTHER',sku='SKU-OTHER',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SYNTHETIC-OTHER',attested=True))
 d=ok(call(env,'generate_draft',request_id=r['object_id']));other=ok(call(env,'audit_charge',d))
 assert call(env,'review_case',case,run_id=other['data']['run_id'],decision='NEED_MORE_EVIDENCE').status_code==409
def test_browser_reading_never_changes_business_rows(env):
 ch,case=imported_case(env);app,clients=env
 def fp():
  db=c.connect(app.state.db_path);v=c.sha([tuple(r) for r in db.execute('SELECT * FROM records')]);db.close();return v
 before=fp()
 for _ in range(3):
  assert clients['finance'].get('/api/v2/state').status_code==200
  assert clients['finance'].get('/api/v2/cases/'+case['object_id']).status_code==200
  assert clients['finance'].get('/api/v2/trace/'+case['object_id']).status_code==200
 assert fp()==before
def test_live_investigation_is_rejected_before_using_the_provider(env,monkeypatch):
 from ledgerguard_ai.transport import OfficialTransport
 def unexpected_send(*args,**kwargs):
  pytest.fail('A local investigation must not call the external model transport')
 monkeypatch.setattr(OfficialTransport,'send',unexpected_send)
 imported_case(env)
 finance=env[1]['finance']
 result=finance.post('/api/v2/agent/investigations',json={
  'question':'调查 FEE-0005 的履约数量',
  'request_id':'LOCAL-RELEASE-OFFLINE',
 })
 assert result.status_code==409
 assert result.json()['detail']['code'].startswith('LIVE_AUTHORIZATION_REQUIRED')
 health=finance.get('/api/v2/health').json()
 assert health['agent_enabled'] is False and health['model_calls']==0
@pytest.mark.parametrize('at,accepted',[('2026-09-12T01:00:00Z',True),('2026-09-12T08:00:00Z',False)])
def test_billing_day_matches_warehouse_timezone(env,at,accepted):
 q,r,w=work(env,completed_at=at)
 result=call(env,'generate_draft',request_id=r['object_id'])
 assert result.status_code==(200 if accepted else 409)
def test_failed_command_transaction_keeps_no_partial_rows(env):
 q,r,w=work(env);app,clients=env
 before=clients['finance'].get('/api/v2/state').json()
 bad=call(env,'import_charge',request_id=r['object_id'],work_id='NOT-A-REAL-WORK',charge_id='MISSING',fee_qty='100',unit_price='0.20',amount_ex_tax='20.00',charge_date='2026-09-11',source_document='synthetic.csv')
 assert bad.status_code==404 and clients['finance'].get('/api/v2/state').json()==before

@pytest.mark.parametrize('dimension,value',[('tenant_id','OTHER-TENANT'),('organization_id','OTHER-ORG')])
def test_existing_foreign_organization_and_tenant_records_are_inaccessible(env,dimension,value):
 app,clients=env;db=c.connect(app.state.db_path)
 actor={'id':'SYSTEM-TEST','role':'SYSTEM','tenant_id':'DEMO-TENANT','organization_id':'ORG-01'}
 scope={**c.scoped(actor),dimension:value}
 db.execute('BEGIN IMMEDIATE');foreign=c.add(db,actor,'customer',{'name':'真实存在的隔离阴性对照','status':'ACTIVE'},scope);db.commit()
 assert c.raw(db,foreign['id']) is not None;db.close()
 for who in clients:
  assert clients[who].get('/api/v2/records/'+foreign['id']).status_code==404
  assert clients[who].get('/api/v2/trace/'+foreign['id']).status_code==404
 assert call(env,'create_quote',customer_id=foreign['object_id'],unit_price='0.20',valid_from='2026-09-01',valid_to='2026-09-30').status_code==404

def test_runtime_rejects_database_outside_isolation_before_writing(tmp_path):
 from app.main import create_app
 forbidden=c.ROOT/'rejected-test-database'/('unrelated-'+c.uid()+'.db')
 with pytest.raises(ValueError,match='MUST_BE_ISOLATED'):create_app(forbidden)
 assert not forbidden.exists()
