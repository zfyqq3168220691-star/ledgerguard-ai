from test_ab import env,call,ok,quote
from test_cd import work
from app import core as c


def test_large_partial_fulfillment_is_explained_and_does_not_create_a_charge(env):
 q=quote(env)
 request=ok(call(env,'create_request',quote_id=q['id'],sku='SKU-01',requested_qty='10000',service_day='2026-09-11'))
 request=ok(call(env,'submit_request',request))
 request=ok(call(env,'confirm_request',request,who='supervisor'))
 completion=ok(call(env,'create_work',who='warehouse',request_id=request['id'],operation_id='OP-PARTIAL',
                    sku='SKU-01',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',
                    evidence_ref='SYNTHETIC-COMPLETION',attested=True))
 client=env[1]['finance']
 before=client.get('/api/v2/state').json()
 ready=client.get('/api/v2/billing/'+request['object_id']).json()
 assert ready['requested_qty']=='10000' and ready['trusted_completed_qty']=='100' and ready['work_count']==1 and not ready['allowed']
 assert '10000' in ready['summary'] and '100' in ready['summary'] and ready['work_version_id']==completion['id']
 result=call(env,'generate_draft',request_id=request['object_id'])
 assert result.status_code==409 and result.json()['detail']=='UNSUPPORTED_PARTIAL_FULFILLMENT' and result.json()['billing']==ready
 assert client.get('/api/v2/state').json()==before

def test_precheck_and_execution_share_decision_and_real_quantities(env):
 q,r,w=work(env,'90');ready=env[1]['finance'].get('/api/v2/billing/'+r['object_id']).json()
 assert ready['requested_qty']=='100' and ready['trusted_completed_qty']=='90' and ready['status']=='UNSUPPORTED'
 result=call(env,'generate_draft',request_id=r['object_id'])
 assert result.status_code==409 and result.json()['billing']==ready and env[1]['finance'].get('/api/v2/state').json()['draft']==[]

def test_complete_quantity_is_ready_and_duplicate_is_explained(env):
 q,r,w=work(env);ready=env[1]['finance'].get('/api/v2/billing/'+r['object_id']).json()
 assert ready['allowed'] and ready['status']=='READY'
 d=ok(call(env,'generate_draft',request_id=r['object_id']))
 ready2=env[1]['finance'].get('/api/v2/billing/'+r['object_id']).json()
 assert ready2['status']=='ALREADY_GENERATED' and ready2['existing_draft_id']==d['object_id']
 assert ok(call(env,'generate_draft',request_id=r['object_id']))['id']==d['id']

def test_missing_quantity_is_not_assumed_to_match_request(env):
 q,r,w=work(env,None);ready=env[1]['finance'].get('/api/v2/billing/'+r['object_id']).json()
 assert ready['trusted_completed_qty'] is None and ready['code']=='INSUFFICIENT_BILLING_EVIDENCE'
 assert ready['recorded_completed_qty'] is None and not ready['allowed']

def test_readiness_is_read_only_and_scope_checked(env):
 q,r,w=work(env);db=c.connect(env[0].state.db_path);before=db.execute('SELECT count(*) FROM records').fetchone()[0]
 for _ in range(3):assert env[1]['finance'].get('/api/v2/billing/'+r['object_id']).status_code==200
 assert db.execute('SELECT count(*) FROM records').fetchone()[0]==before;db.close()
 assert env[1]['finance'].get('/api/v2/billing/DENIED-C2').status_code==404
