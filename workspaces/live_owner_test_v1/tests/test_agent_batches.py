import json
import pytest
from test_ab import env,call,ok,quote
from test_f import caseview
from test_finance_evidence_review import submitted
from app import core as c, audit, accounts, agent_batches as ab


@pytest.fixture
def setup(env,monkeypatch):
 runner=env[0].state.agent_batches
 monkeypatch.setattr(runner,'schedule',lambda ident:None)
 yield env
 runner.pool.shutdown(wait=True)


def candidates(env,**filters):
 response=env[1]['finance'].get('/api/v2/agent-batches/candidates',params=filters)
 assert response.status_code==200,response.text
 return response.json()


def preview(env,items,use_model=False):
 return env[1]['finance'].post('/api/v2/agent-batches/preview',json={'items':[{'case_id':x['case_id'],'basis_id':x['basis_id']} for x in items],'use_model':use_model,'reason':'批量核查补证和已接纳材料'})


def confirm(env,plan,key=None):
 return env[1]['finance'].post('/api/v2/agent-batches/confirm',json={'plan_id':plan['id'],'plan_hash':plan['plan_hash']},headers={'Idempotency-Key':key or c.uid()})


def start(env):
 values=[r for r in candidates(env)['items'] if r['eligible']]
 assert values
 plan=preview(env,values).json();response=confirm(env,plan)
 assert response.status_code==200,response.text
 return response.json()


def get(env,batch):
 response=env[1]['finance'].get('/api/v2/agent-batches/'+batch['id'])
 assert response.status_code==200,response.text
 return response.json()


def metrics(env):
 with c.connect(env[0].state.db_path) as db:
  return [db.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in ('records','events','receipts')]


def test_bulk_supplement_investigation_never_accepts_or_rejects_evidence(setup):
 env=setup;case,ticket,_=submitted(env,None)
 before=metrics(env);batch=start(env)
 assert metrics(env)==before
 assert get(env,batch)['status']=='QUEUED'
 env[0].state.agent_batches.run(batch['id'])
 result=get(env,batch)
 assert result['status']=='WAITING_HUMAN' and result['counts']['WAITING_HUMAN']==1
 report=result['items'][0]['report']
 assert report['summary']=='材料需补充：实际完成数量'
 assert report['suggested_decision']=='RETURN' and len(report['evidence']['queries'])>1
 assert len(report['knowledge'])==5 and report['evidence']['model_calls']==0
 assert metrics(env)==before
 assert caseview(env,case)['ticket']['id']==ticket['id']
 history=env[1]['finance'].get('/api/v2/agent-batches').json()
 assert history['unread']==1 and history['batches'][0]['id']==batch['id']
 assert env[1]['finance'].post('/api/v2/agent-batches/'+batch['id']+'/read',json={}).status_code==200
 assert env[1]['finance'].get('/api/v2/agent-batches').json()['unread']==0


def test_confirmation_is_idempotent_and_stale_selection_is_rejected(setup):
 env=setup;case,ticket,_=submitted(env,'100');rows=candidates(env)['items']
 plan=preview(env,rows).json();key=c.uid()
 first=confirm(env,plan,key);second=confirm(env,plan,key)
 assert first.status_code==second.status_code==200
 assert first.json()['id']==second.json()['id']
 assert len(get(env,first.json())['items'])==1
 env[0].state.agent_batches.run(first.json()['id'])
 with c.connect(env[0].state.db_path) as db:
  assert db.execute('SELECT count(*) FROM agent_batch_items').fetchone()[0]==1
 assert confirm(env,plan).status_code==409


def test_source_changed_before_confirm_causes_atomic_rejection(setup):
 env=setup;case,_,_=submitted(env,'100');plan=preview(env,candidates(env)['items']).json()
 with c.connect(env[0].state.db_path) as db:
  user=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone())
  audit.revise_case(db,user,c.head(db,case['object_id']),{'review_status':'PENDING'})
 assert confirm(env,plan).status_code==409
 with c.connect(env[0].state.db_path) as db:
  assert db.execute('SELECT count(*) FROM agent_batch_items').fetchone()[0]==0
  assert db.execute('SELECT count(*) FROM agent_batch_claims').fetchone()[0]==0


def test_changed_source_during_queue_stops_before_business_write(setup):
 env=setup;case,_,_=submitted(env,'100');batch=start(env);before=metrics(env)
 with c.connect(env[0].state.db_path) as db:
  user=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone())
  audit.revise_case(db,user,c.head(db,case['object_id']),{'review_status':'PENDING'})
 changed=metrics(env)
 env[0].state.agent_batches.run(batch['id'])
 result=get(env,batch)
 assert result['items'][0]['state']=='FAILED' and result['items'][0]['error']=='BATCH_SOURCE_CHANGED'
 assert 'report' not in result['items'][0] and metrics(env)==changed


def test_human_accept_then_resume_only_reaudits_once(setup):
 env=setup;case,ticket,_=submitted(env,'100');batch=start(env)
 env[0].state.agent_batches.run(batch['id'])
 url='/api/v2/agent-batches/'+batch['id']+'/resume-preview'
 assert env[1]['finance'].post(url,json={}).status_code==409
 ticket=ok(call(env,'decide_evidence',ticket,submission_id=ticket['data']['latest_submission_id'],decision='ACCEPT'))
 assert caseview(env,case)['pending_reaudit']
 response=env[1]['finance'].post(url,json={});assert response.status_code==200,response.text
 plan=response.json();assert plan['parent_id']==batch['id'] and len(plan['items_preview'])==1
 assert plan['items_preview'][0]['task']=='REAUDIT'
 continued=confirm(env,plan).json();before=metrics(env)
 env[0].state.agent_batches.run(continued['id'])
 env[0].state.agent_batches.run(continued['id'])
 view=caseview(env,case);result=get(env,continued)
 assert not view['pending_reaudit'] and len(view['runs'])==2
 assert view['ticket']['data']['status']=='REVIEW_PENDING' and view['case']['data']['review_status']=='PENDING'
 assert len(view['review'])==0 and len(view['closure'])==0
 assert result['items'][0]['reaudit_done']==1 and result['items'][0]['state']=='WAITING_HUMAN'
 assert result['items'][0]['report']['financial_approval']=='NOT_GRANTED'
 with c.connect(env[0].state.db_path) as db:
  events=[json.loads(r[0]) for r in db.execute("SELECT payload FROM events WHERE json_extract(payload,'$.action')='reaudit'")]
  assert len(events)==1 and events[0]['details']['agent_batch_id']==continued['id']
 original=get(env,batch)
 assert original['items'][0]['display_state']=='CONTINUED' and not original['items'][0]['can_continue']
 assert env[1]['finance'].post(url,json={}).status_code==409
 view=caseview(env,case)
 ok(call(env,'review_case',view['case'],run_id=view['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))
 resolved=get(env,continued)
 assert resolved['counts']['WAITING_HUMAN']==0 and resolved['items'][0]['display_state']=='COMPLETED'


def test_roles_scope_and_revocation_are_enforced(setup):
 env=setup;case,_,_=submitted(env,'100');batch=start(env)
 for who in ('warehouse','supervisor'):
  assert env[1][who].get('/api/v2/agent-batches/candidates').status_code==200
  assert env[1][who].get('/api/v2/agent-batches/'+batch['id']).status_code==404
 with c.connect(env[0].state.db_path) as db:
  db.execute('DELETE FROM grants WHERE user_id=? AND customer_id=?',('finance',case['customer_id']))
 before=metrics(env);env[0].state.agent_batches.run(batch['id'])
 assert metrics(env)==before
 assert env[1]['finance'].get('/api/v2/agent-batches/'+batch['id']).status_code==404
 with c.connect(env[0].state.db_path) as db:
  item=db.execute('SELECT state,payload FROM agent_batch_items WHERE batch_id=?',(batch['id'],)).fetchone()
  assert item[0]=='FAILED' and 'BATCH_AUTHORIZATION_CHANGED' in item[1]


def test_stop_does_not_execute_queued_tasks(setup):
 env=setup;case,ticket,_=submitted(env,'100');batch=start(env);before=metrics(env)
 response=env[1]['finance'].post('/api/v2/agent-batches/'+batch['id']+'/cancel',json={})
 assert response.status_code==200
 env[0].state.agent_batches.run(batch['id'])
 assert get(env,batch)['status']=='CANCELLED' and get(env,batch)['items'][0]['state']=='CANCELLED'
 assert metrics(env)==before and caseview(env,case)['ticket']['id']==ticket['id']


def test_restart_marks_interrupted_without_replaying_business_operations(setup):
 env=setup;submitted(env,'100');batch=start(env);before=metrics(env)
 ab.init(env[0].state.db_path)
 result=get(env,batch)
 assert result['status']=='INTERRUPTED' and result['items'][0]['error']=='PROCESS_INTERRUPTED'
 assert metrics(env)==before


def test_csrf_model_unavailable_and_invalid_selection(setup):
 env=setup;submitted(env,'100');rows=candidates(env)['items']
 client=env[1]['finance'];saved=client.headers.pop('X-CSRF-Token')
 assert preview(env,rows).status_code==403
 client.headers['X-CSRF-Token']=saved
 assert preview(env,[rows[0],rows[0]]).status_code==422
 env[0].state.business_ai.offline_business_reads=True
 assert preview(env,rows,use_model=True).json()['detail']=='BATCH_MODEL_UNAVAILABLE'
 assert preview(env,rows).status_code==200


@pytest.mark.parametrize('params',[{'view':'invalid'},{'q':'x'*121},{'created_from':'2026-99-99'}])
def test_invalid_candidate_filters_return_422(setup,params):
 assert setup[1]['finance'].get('/api/v2/agent-batches/candidates',params=params).status_code==422


def test_candidates_match_workbench_filters_and_explain_exclusions(setup):
 env=setup;case,ticket,fields=submitted(env,'100')
 for params in [{'view':'mine'},{'view':'all','q':'FEE-0005'},{'view':'all','warehouse':'OTHER'},{'view':'all','owner':'warehouse'}]:
  ordinary=env[1]['finance'].get('/api/v2/workbench',params={**params,'limit':50}).json()
  values=candidates(env,**params)
  assert {i['case_id'] for i in values['items']}=={i['id'] for i in ordinary['items'] if i['kind']=='case'}
 batch=start(env);env[0].state.agent_batches.run(batch['id'])
 values=candidates(env)
 assert values['eligible_total']==0 and '已有调查结果' in values['items'][0]['blocked_reason']


def test_cross_page_selection_includes_off_page_tasks(setup):
 env=setup;q=quote(env)
 for n in range(12):
  request=ok(call(env,'create_request',quote_id=q['id'],sku='BULK-SKU-'+str(n),requested_qty='100',service_day='2026-09-11'))
  request=ok(call(env,'submit_request',request));request=ok(call(env,'confirm_request',request,who='supervisor'))
  work=ok(call(env,'create_work',who='warehouse',request_id=request['object_id'],operation_id='OP-BULK-'+str(n),sku=request['data']['sku'],status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='RECEIPT-BULK-'+str(n),attested=True))
  charge=ok(call(env,'import_charge',request_id=request['object_id'],work_id=work['object_id'],charge_id='FEE-BULK-'+str(n),fee_qty='100',unit_price='0.20',amount_ex_tax='20.00',charge_date='2026-09-11',source_document='warehouse-charges.csv:row'+str(n+2)))
  ok(call(env,'audit_charge',charge))
 first=candidates(env,view='mine',q='FEE-BULK-')
 second=candidates(env,view='mine',q='FEE-BULK-',offset=10)
 all_items=candidates(env,view='mine',q='FEE-BULK-',select_all=True)
 assert len(first['items'])==10 and len(second['items'])==2
 assert len(all_items['items'])==12 and len({i['case_id'] for i in all_items['items']})==12
 assert preview(env,all_items['items']).status_code==200
