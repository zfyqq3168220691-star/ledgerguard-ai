import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app import core as c
ORIGIN='http://127.0.0.1:18111'
@pytest.fixture
def env(tmp_path):
 app=create_app(tmp_path/'app.db',ORIGIN,True);clients={}
 for user,prefix in [('finance','Finance'),('warehouse','Warehouse'),('supervisor','Supervisor')]:
  cl=TestClient(app,base_url=ORIGIN);cl.headers.update({'Origin':ORIGIN,'X-LedgerGuard-Client':'41A'})
  r=cl.post('/api/v2/login',json={'username':user,'password':prefix+'-ledgerguard-local!'});assert r.status_code==200
  cl.headers['X-CSRF-Token']=r.json()['csrf'];clients[user]=cl
 return app,clients
def call(env,action,target=None,who='finance',expected=None,key=None,**fields):
 app,clients=env;cl=clients[who]
 ident=target['object_id'] if target else '_'
 return cl.post(f'/api/v2/commands/{action}/{ident}',json={'expected_version':expected if expected is not None else target['version'] if target else 0,'reason':'合成原型离线验证操作原因','fields':fields},headers={'Idempotency-Key':key or c.uid()})
def ok(r):assert r.status_code==200,r.text;return r.json()['record']
def quote(env,active=True,**extra):
 q=ok(call(env,'create_quote',customer_id='DEMO-C1',unit_price='0.20',valid_from='2026-09-01',valid_to='2026-09-30',**extra))
 return ok(call(env,'activate_quote',q,who='supervisor',demo_policy_ack=True)) if active else q
def request(env,confirmed=True):
 q=quote(env);r=ok(call(env,'create_request',quote_id=q['id'],sku='SKU-01',requested_qty='100',service_day='2026-09-11'))
 if confirmed:
  r=ok(call(env,'submit_request',r));r=ok(call(env,'confirm_request',r,who='supervisor'))
 return q,r
def test_customer_quote_request_links(env):
 q,r=request(env);assert r['data']['status']=='CONFIRMED'
 d=env[1]['finance'].get('/api/v2/records/'+r['object_id']).json()
 assert len(d['history'])==3 and {x['relation'] for x in d['references']}=={'line','quote'}
 assert q['data']['approval_scope']=='PROTOTYPE_CALCULATION_ONLY'
def test_quote_draft_and_inactive_block(env):
 q=quote(env,False)
 assert call(env,'create_request',quote_id=q['id'],sku='SKU',requested_qty='100',service_day='2026-09-11').status_code==409
 q=ok(call(env,'activate_quote',q,who='supervisor',demo_policy_ack=True));q=ok(call(env,'disable_quote',q,who='supervisor'))
 assert call(env,'create_request',quote_id=q['id'],sku='SKU',requested_qty='100',service_day='2026-09-11').status_code==409
@pytest.mark.parametrize('field,value',[('policy','BATCH'),('currency','CNY'),('unit','BOX')])
def test_unreviewed_quote_policy_blocks_activation(env,field,value):
 q=quote(env,False,**{field:value})
 assert call(env,'activate_quote',q,who='supervisor',demo_policy_ack=True).status_code==422
@pytest.mark.parametrize('day',['2026-08-31','2026-10-01'])
def test_quote_date_rejects(env,day):
 q=quote(env)
 assert call(env,'create_request',quote_id=q['id'],sku='SKU',requested_qty='100',service_day=day).status_code==409
def test_immutable_quote_and_stale_request(env):
 q,r=request(env)
 q2=ok(call(env,'revise_quote',q,customer_id='DEMO-C1',unit_price='0.25',valid_from='2026-09-01',valid_to='2026-09-30'))
 assert q2['data']['status']=='DRAFT' and q['data']['unit_price']=='0.20'
 assert call(env,'create_request',quote_id=q['id'],sku='SKU',requested_qty='100',service_day='2026-09-11').status_code==409
def test_role_checks_server_side(env):
 q=quote(env,False)
 assert call(env,'activate_quote',q,who='warehouse',demo_policy_ack=True).status_code==403
 assert call(env,'activate_quote',q,who='finance',demo_policy_ack=True).status_code==403
def test_existing_denied_customer_hidden(env):
 assert env[1]['warehouse'].get('/api/v2/records/DENIED-C2').status_code==404
 assert env[1]['finance'].get('/api/v2/records/DENIED-C3').status_code==404
def test_request_state_preconditions(env):
 q,r=request(env,False)
 assert call(env,'confirm_request',r,who='supervisor').status_code==409
 assert call(env,'create_work',who='warehouse',request_id=r['id'],operation_id='OP-N',sku='SKU-01',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SIM-RECEIPT',attested=True).status_code==409
def test_idempotency_and_optimistic_version(env):
 key=c.uid();a=call(env,'create_customer',key=key,name='新合成客户');b=call(env,'create_customer',key=key,name='新合成客户');assert a.json()==b.json()
 assert call(env,'create_customer',key=key,name='另外的客户').status_code==409
 q=quote(env,False)
 assert call(env,'activate_quote',q,who='supervisor',expected=0,demo_policy_ack=True).status_code==409
