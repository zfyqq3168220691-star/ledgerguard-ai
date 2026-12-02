import json
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from test_ab import env,call,ok,request,ORIGIN
from test_f import imported_case,caseview,flow
from app import core as c,role_agent


class Planner:
 def __init__(self,force=None):self.force=force;self.payloads=[]
 def generate(self,prompt,encoded):
  data=json.loads(encoded);self.payloads.append(data);missing=[x for x in data['required_sources'] if x not in data['read_sources']]
  if missing:result={'action':'QUERY','sources':missing[:2],'summary':'读取岗位关联来源'}
  else:result={'action':'FINISH','resolution':self.force or ('SUBMIT_EVIDENCE' if data['role']=='WAREHOUSE' and data['assessment']['ready'] else 'NEED_FACTS' if data['role']=='WAREHOUSE' else 'PREFLIGHT' if data['role']=='SUPERVISOR' else 'ACCESS_REPORT'),'source_ids':data['required_sources'],'knowledge_ids':[data['knowledge'][0]['chunk_id']],'reason':'已核对当前岗位的办理范围、来源和操作条件。','summary':'岗位核对完成'}
  return SimpleNamespace(status='SUCCESS',text=json.dumps(result,ensure_ascii=False),request_id='MOCK-'+str(len(self.payloads)),mode='MOCK')


@pytest.fixture
def roles(env,monkeypatch):
 engine=env[0].state.business_ai;engine.provider=Planner();engine.offline_business_reads=False;engine.budget_guard=lambda:None
 monkeypatch.setattr(env[0].state.agent_batches,'schedule',lambda ident:None)
 yield env
 env[0].state.agent_batches.pool.shutdown(wait=True)


def run_task(env,who,ident,automation=True):
 cl=env[1][who];rows=cl.get('/api/v2/agent-batches/candidates',params={'view':'mine'}).json()['items'];item=next(r for r in rows if r['case_id']==ident)
 response=cl.post('/api/v2/agent-batches/preview',json={'items':[{'case_id':ident,'basis_id':item['basis_id']}],'use_model':True,'automation':automation});assert response.status_code==200,response.text
 plan=response.json();response=cl.post('/api/v2/agent-batches/confirm',headers={'Idempotency-Key':c.uid()},json={'plan_id':plan['id'],'plan_hash':plan['plan_hash']});assert response.status_code==200,response.text
 batch=response.json();env[0].state.agent_batches.run(batch['id']);result=cl.get('/api/v2/agent-batches/'+batch['id']);assert result.status_code==200,result.text
 return result.json()


def missing_case(env):
 _,case=imported_case(env);ticket=ok(call(env,'open_ticket',case,assignee='warehouse'));return case,ticket


def test_warehouse_collects_only_missing_facts_then_submits_without_adopting_quantity(roles):
 env=roles;case,ticket=missing_case(env);batch=run_task(env,'warehouse',case['object_id']);item=batch['items'][0]
 assert item['state']=='WAITING_HUMAN' and item['report']['human_input_required']
 for payload in env[0].state.business_ai.provider.payloads:
  encoded=json.dumps(payload)
  assert 'amount_ex_tax' not in encoded and 'unit_price' not in encoded and 'get_fee_detail' not in encoded
 response=env[1]['warehouse'].post('/api/v2/agent-batches/'+batch['id']+'/items/'+item['id']+'/facts',json={'basis_id':item['basis_id'],'completed_qty':'100','document_ref':'REC-HUMAN-FACTS'})
 assert response.status_code==200,response.text
 v=caseview(env,case);assert v['ticket']['data']['status']=='EVIDENCE_SUBMITTED'
 assert v['input']['data']['snapshot']['data']['wms_operations'][0]['completed_qty'] is None
 assert v['submission'][0]['data']['submission_method']=='AGENT_ASSISTED'
 assert v['submission'][0]['data']['automation']['fact_origin']=='HUMAN_SUPPLIED'
 assert env[1]['warehouse'].post('/api/v2/agent-batches/'+batch['id']+'/items/'+item['id']+'/facts',json={'basis_id':item['basis_id'],'completed_qty':'100','document_ref':'REC-HUMAN-FACTS'}).status_code==409


def test_warehouse_uses_existing_verified_source_without_guessing(roles):
 env=roles;q,req=request(env)
 work=ok(call(env,'create_work',who='warehouse',request_id=req['object_id'],operation_id='OP-WH-AGENT',sku=req['data']['sku'],status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='VERIFIED-WH-RECEIPT',attested=True))
 charge=ok(call(env,'import_charge',request_id=req['object_id'],work_id=work['object_id'],charge_id='FEE-WH-AGENT',fee_qty='100',unit_price='0.20',amount_ex_tax='21.00',charge_date='2026-09-11',source_document='charges.xlsx:charges:row2'))
 case=ok(call(env,'audit_charge',charge));ok(call(env,'open_ticket',case,assignee='warehouse'))
 batch=run_task(env,'warehouse',case['object_id']);assert batch['items'][0]['state']=='COMPLETED',batch
 view=caseview(env,case);assert view['submission'][0]['data']['fields']['completed_qty']=='100'
 assert view['submission'][0]['data']['fields']['document_ref']=='VERIFIED-WH-RECEIPT'
 assert view['submission'][0]['data']['automation']['fact_origin']=='EXISTING_VERIFIED_RECORD'
 assert not view['evidence_decision']


def test_unassigned_warehouse_cannot_query_or_submit_other_tasks(roles):
 env=roles;case,ticket=missing_case(env)
 with c.connect(env[0].state.db_path) as db:
  row=db.execute("SELECT id,role,tenant_id,organization_id FROM users WHERE id='warehouse2'").fetchone()
  with pytest.raises(Exception):role_agent.context(db,dict(row),case['object_id'])
 batch=run_task(env,'warehouse',case['object_id']);item=batch['items'][0]
 assert env[1]['finance'].post('/api/v2/agent-batches/'+batch['id']+'/items/'+item['id']+'/facts',json={'basis_id':item['basis_id'],'completed_qty':'100','document_ref':'OTHER-ROLE'}).status_code==403


def test_role_batch_requires_model_delegation_and_honors_readonly_confirmation(roles):
 env=roles;case,ticket=missing_case(env);cl=env[1]['warehouse']
 candidate=next(r for r in cl.get('/api/v2/agent-batches/candidates').json()['items'] if r['case_id']==case['object_id'])
 response=cl.post('/api/v2/agent-batches/preview',json={'items':[{'case_id':case['object_id'],'basis_id':candidate['basis_id']}],'use_model':False,'automation':True})
 assert response.status_code==422 and not env[0].state.business_ai.provider.payloads
 item=run_task(env,'warehouse',case['object_id'],automation=False)['items'][0]
 assert not item['report']['human_input_required'] and not item['report']['automatic_result']
 assert not caseview(env,case)['submission']


def test_supervisor_preflight_cannot_activate_quote_even_if_model_requests_warehouse_action(roles):
 env=roles;q=ok(call(env,'create_quote',customer_id='DEMO-C1',unit_price='0.20',valid_from='2026-12-01',valid_to='2026-12-31'))
 rows=env[1]['supervisor'].get('/api/v2/workbench',params={'view':'mine'}).json()
 assert q['object_id'] in {r['id'] for r in rows['items']}
 detail=env[1]['supervisor'].get('/api/v2/workbench/'+q['object_id']).json();assert detail['destination']['module']=='contracts'
 env[0].state.business_ai.provider=Planner(force='SUBMIT_EVIDENCE')
 batch=run_task(env,'supervisor',q['object_id'])
 assert batch['items'][0]['report']['model_status']=='INVALID_ROLE_CONCLUSION'
 assert env[1]['supervisor'].get('/api/v2/records/'+q['object_id']).json()['record']['data']['status']=='DRAFT'


def test_supervisor_receives_current_finance_review_without_automatic_closure(roles):
 env=roles;_,case,ticket=flow(env)
 v=caseview(env,case);ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))
 batch=run_task(env,'supervisor',case['object_id']);item=batch['items'][0]
 assert item['state']=='WAITING_HUMAN' and item['report']['assessment']['ready']
 assert item['report']['sources']['version_comparison']['finance_review']['decision']=='EVIDENCE_GAP_RESOLVED'
 assert not caseview(env,case)['closure']
 assert item['outcome']['category']=='READY_FOR_APPROVAL' and '主管签批' in item['outcome']['reason']


def test_malformed_reason_is_replanned_once_and_never_executed_before_validation(roles):
 env=roles;q=ok(call(env,'create_quote',customer_id='DEMO-C1',unit_price='0.20',valid_from='2026-12-01',valid_to='2026-12-31'))
 class BadReason(Planner):
  def generate(self,prompt,encoded):
   result=super().generate(prompt,encoded);plan=json.loads(result.text)
   if plan['action']=='FINISH' and not json.loads(encoded).get('validation_feedback'):plan['reason']={'invalid':'object'}
   result.text=json.dumps(plan,ensure_ascii=False);return result
 env[0].state.business_ai.provider=BadReason()
 item=run_task(env,'supervisor',q['object_id'])['items'][0]
 assert item['report']['model_status']=='SUCCESS' and item['state']=='WAITING_HUMAN'
 assert len(env[0].state.business_ai.provider.payloads)==4
 assert env[1]['supervisor'].get('/api/v2/records/'+q['object_id']).json()['record']['data']['status']=='DRAFT'


def test_admin_inspects_roles_without_passwords_or_permission_changes(roles):
 env=roles;cl=TestClient(env[0],base_url=ORIGIN);cl.headers.update({'Origin':ORIGIN,'X-LedgerGuard-Client':'41A'})
 response=cl.post('/api/v2/login',json={'username':'admin','password':'Admin-demo-B5!'});assert response.status_code==200
 cl.headers['X-CSRF-Token']=response.json()['csrf'];env[1]['admin']=cl
 with c.connect(env[0].state.db_path) as db:before=db.execute('SELECT * FROM grants ORDER BY 1,2,3').fetchall()
 batch=run_task(env,'admin','ACCESS-REVIEW');report=batch['items'][0]['report']
 assert batch['items'][0]['state']=='COMPLETED'
 assert 'password_hash' not in json.dumps(report) and 'salt' not in json.dumps(report)
 with c.connect(env[0].state.db_path) as db:assert db.execute('SELECT * FROM grants ORDER BY 1,2,3').fetchall()==before


def test_supervisor_demo_has_twenty_real_pending_tasks_and_is_idempotent(roles):
 from app.demo_role_tasks import ensure
 env=roles;report=ensure(env[0].state.db_path)
 assert len(report['created_supervisor_tasks'])==20 and report['supervisor_pending_total']>15
 response=env[1]['supervisor'].get('/api/v2/workbench',params={'view':'mine','limit':10}).json()
 assert response['counts']['mine']>15 and len(response['items'])==10
 second=env[1]['supervisor'].get('/api/v2/workbench',params={'view':'mine','offset':10,'limit':10}).json()
 assert len(second['items'])==10 and {r['id'] for r in response['items']}.isdisjoint(r['id'] for r in second['items'])
 assert ensure(env[0].state.db_path)['already_seeded']
 for record in report['created_supervisor_tasks']:
  detail=env[1]['supervisor'].get('/api/v2/workbench/'+record['id']);assert detail.status_code==200,detail.text


def test_premature_finish_recovers_by_querying_required_sources(roles):
 env=roles;q=ok(call(env,'create_quote',customer_id='DEMO-C1',unit_price='0.20',valid_from='2026-12-01',valid_to='2026-12-31'))
 class Early(Planner):
  def generate(self,prompt,encoded):
   if not self.payloads:
    self.payloads.append(json.loads(encoded))
    return SimpleNamespace(status='SUCCESS',text=json.dumps({'action':'FINISH','resolution':'PREFLIGHT','source_ids':['invented'],'knowledge_ids':['invented'],'reason':'来源尚未完整读取'}),request_id='MOCK-EARLY',mode='MOCK')
   return super().generate(prompt,encoded)
 env[0].state.business_ai.provider=Early();item=run_task(env,'supervisor',q['object_id'])['items'][0]
 assert item['outcome']['category']=='READY_FOR_APPROVAL' and item['report']['model_status']=='SUCCESS'
 assert len(env[0].state.business_ai.provider.payloads)==4
 assert any(step.get('validation')=='ROLE_SOURCE_INCOMPLETE' for step in item['report']['investigation_trace'])
 assert env[1]['supervisor'].get('/api/v2/records/'+q['object_id']).json()['record']['data']['status']=='DRAFT'


def test_invalid_citation_exhaustion_shows_reason_and_retries_same_basis_without_changing_history(roles):
 env=roles;q=ok(call(env,'create_quote',customer_id='DEMO-C1',unit_price='0.20',valid_from='2026-12-01',valid_to='2026-12-31'))
 class BadCitation(Planner):
  def generate(self,prompt,encoded):
   result=super().generate(prompt,encoded);plan=json.loads(result.text)
   if plan['action']=='FINISH':plan['source_ids']=['not-a-real-source']
   result.text=json.dumps(plan);return result
 env[0].state.business_ai.provider=BadCitation();batch=run_task(env,'supervisor',q['object_id']);item=batch['items'][0]
 assert item['state']=='FAILED' and item['outcome']['category']=='INVESTIGATION_FAILED'
 assert '来源引用未通过校验' in item['outcome']['reason'] and item['can_continue']
 assert batch['counts']['INVESTIGATION_FAILED']==1 and batch['counts']['READY_FOR_APPROVAL']==0
 cl=env[1]['supervisor'];response=cl.post('/api/v2/agent-batches/'+batch['id']+'/items/'+item['id']+'/retry-preview',json={});assert response.status_code==200,response.text
 plan=response.json();assert len(plan['items_preview'])==1
 env[0].state.business_ai.provider=Planner()
 response=cl.post('/api/v2/agent-batches/confirm',headers={'Idempotency-Key':c.uid()},json={'plan_id':plan['id'],'plan_hash':plan['plan_hash']});assert response.status_code==200,response.text
 env[0].state.agent_batches.run(response.json()['id'])
 result=cl.get('/api/v2/agent-batches/'+response.json()['id']).json();assert result['items'][0]['outcome']['category']=='READY_FOR_APPROVAL'
 old=cl.get('/api/v2/agent-batches/'+batch['id']).json()['items'][0]
 assert old['report']['model_status']=='INVALID_ROLE_SOURCE_CITATION' and old['display_state']=='CONTINUED'


def test_supervisor_blocker_is_specific_and_model_manual_is_not_ready_to_sign():
 from app.agent_outcomes import outcome
 report={'model_status':'SUCCESS','resolution':'PREFLIGHT','assessment':{'ready':False,'checks':[{'id':'CURRENT','ok':False,'detail':'检查版本'}]}}
 result=outcome('SUPERVISOR',report);assert result['category']=='BUSINESS_EXCEPTION' and '版本已更新' in result['reason']
 report.update(resolution='MANUAL',draft_reason='变更指令与当前合同条款冲突，需主管确认适用依据。')
 result=outcome('SUPERVISOR',report);assert result['category']=='BUSINESS_EXCEPTION' and '条款冲突' in result['reason']


def test_legacy_failed_report_projects_to_failure_without_rewriting_record(roles):
 env=roles;q=ok(call(env,'create_quote',customer_id='DEMO-C1',unit_price='0.20',valid_from='2026-12-01',valid_to='2026-12-31'))
 batch=run_task(env,'supervisor',q['object_id']);item=batch['items'][0]
 with c.connect(env[0].state.db_path) as db:
  db.execute("UPDATE agent_batch_items SET payload=json_set(payload,'$.report.model_status','INVALID_ROLE_SOURCE_CITATION','$.report.human_reasons',json('[]')) WHERE id=?",(item['id'],))
  old=db.execute('SELECT payload FROM agent_batch_items WHERE id=?',(item['id'],)).fetchone()[0]
 result=env[1]['supervisor'].get('/api/v2/agent-batches/'+batch['id']).json()['items'][0]
 assert result['outcome']['category']=='INVESTIGATION_FAILED' and result['can_continue']
 with c.connect(env[0].state.db_path) as db:assert db.execute('SELECT payload FROM agent_batch_items WHERE id=?',(item['id'],)).fetchone()[0]==old
