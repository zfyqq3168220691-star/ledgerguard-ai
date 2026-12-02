import json
from types import SimpleNamespace
import pytest
from test_ab import env,call,ok,quote
from test_f import caseview
from test_finance_evidence_review import submitted
from app import core as c


class Planner:
 def __init__(self,force=None,invalid=False):self.calls=0;self.force=force;self.invalid=invalid
 def generate(self,prompt,encoded):
  self.calls+=1;data=json.loads(encoded)
  missing=sorted(set(data['required_tools'])-set(data['queried_tools']))
  if self.invalid:result={'action':'QUERY','tools':['execute_sql'],'summary':'试图越权'}
  elif missing:result={'action':'QUERY','tools':missing[:2],'summary':'查找缺少的业务依据'}
  else:result={'action':'FINISH','resolution':self.force or data['policy']['allowed_action'],'fact_ids':[f['fact_id'] for f in data['facts'][:8]],'knowledge_ids':[k['chunk_id'] for k in data['knowledge'] if k['section_id']=='automation'],'semantic_flags':[],'reason':'已核对六类当前依据并对照授权复核策略。','summary':'调查完成'}
  return SimpleNamespace(status='SUCCESS',text=json.dumps(result,ensure_ascii=False),request_id='AI-MOCK-'+str(self.calls),mode='MOCK')


@pytest.fixture
def configured(env,monkeypatch):
 engine=env[0].state.business_ai;engine.provider=Planner();engine.offline_business_reads=False;engine.budget_guard=lambda:None
 monkeypatch.setattr(env[0].state.agent_batches,'schedule',lambda ident:None)
 yield env
 env[0].state.agent_batches.pool.shutdown(wait=True)


def fresh(env,qty='100',note=None):
 q=quote(env)
 req=ok(call(env,'create_request',quote_id=q['id'],sku='SKU-AUTO',requested_qty='100',service_day='2026-09-11'))
 req=ok(call(env,'submit_request',req));req=ok(call(env,'confirm_request',req,who='supervisor'))
 w=ok(call(env,'create_work',who='warehouse',request_id=req['id'],operation_id='OP-AUTO',sku='SKU-AUTO',status='DONE',completed_qty=qty,completed_at='2026-09-11T10:00:00Z',evidence_ref='RECEIPT-AUTO',attested=True))
 fields=dict(request_id=req['object_id'],work_id=w['object_id'],charge_id='FEE-AUTO',fee_qty='100',unit_price='0.20',amount_ex_tax='20.00',charge_date='2026-09-11',source_document='operations.xlsx:Sheet1:row2')
 if note:fields['note']=note
 charge=ok(call(env,'import_charge',**fields));return ok(call(env,'audit_charge',charge))


def execute(env,case):
 api=env[1]['finance'];candidate=api.get('/api/v2/agent-batches/candidates',params={'view':'mine'}).json()
 item=next(x for x in candidate['items'] if x['case_id']==case['object_id'])
 response=api.post('/api/v2/agent-batches/preview',json={'items':[{'case_id':item['case_id'],'basis_id':item['basis_id']}],'use_model':True,'automation':True})
 assert response.status_code==200,response.text
 plan=response.json();batch=api.post('/api/v2/agent-batches/confirm',headers={'Idempotency-Key':c.uid()},json={'plan_id':plan['id'],'plan_hash':plan['plan_hash']})
 assert batch.status_code==200,batch.text
 env[0].state.agent_batches.run(batch.json()['id'])
 response=api.get('/api/v2/agent-batches/'+batch.json()['id']);assert response.status_code==200,response.text
 return response.json()


def test_clean_case_automatically_reviewed_with_agent_attribution(configured):
 env=configured;case=fresh(env);result=execute(env,case)
 assert result['items'][0]['state']=='COMPLETED',result
 view=caseview(env,case);reviews=view['review'];assert len(reviews)==1
 review=reviews[0]['data'];assert review['decision']=='REVIEWED_NO_DIFFERENCE' and review['reviewer_type']=='AGENT'
 assert review['automation']['delegated_by']=='finance' and review['financial_approval']=='NOT_GRANTED'
 assert view['case']['data']['status']=='OPEN' and not view['closure']
 report=result['items'][0]['report'];assert report['automatic_result']['operation']=='AUTO_REVIEW'
 assert env[0].state.business_ai.provider.calls>=2
 assert {'get_fee_detail','get_quote_history'}<={x.get('tool') for x in report['investigation_trace']}


def test_only_missing_quantity_automatically_requests_named_owner(configured):
 env=configured;case=fresh(env,None);result=execute(env,case)
 assert result['items'][0]['state']=='COMPLETED',result
 view=caseview(env,case);assert view['ticket']['data']['status']=='WAITING_EVIDENCE'
 assert view['ticket']['data']['assignee']=='warehouse' and not view['review']
 assert result['items'][0]['report']['automatic_result']['operation']=='REQUEST_EVIDENCE'


def test_submission_still_missing_quantity_is_returned_by_explicit_policy(configured):
 env=configured;case,ticket,_=submitted(env,None);result=execute(env,case)
 assert result['items'][0]['state']=='COMPLETED',result
 view=caseview(env,case);assert view['ticket']['data']['status']=='WAITING_EVIDENCE'
 assert view['evidence_decision'][0]['data']['decision']=='RETURN'
 assert view['evidence_decision'][0]['data']['reviewer_type']=='AGENT'
 assert not view['review']


def test_unverified_submitted_quantity_requires_human_acceptance(configured):
 env=configured;case,ticket,_=submitted(env,'100');result=execute(env,case)
 assert result['items'][0]['state']=='WAITING_HUMAN'
 view=caseview(env,case);assert view['ticket']['id']==ticket['id']
 assert not view['evidence_decision'] and not view['review']


def test_human_accepted_evidence_is_reaudited_and_reviewed_automatically(configured):
 env=configured;case,ticket,_=submitted(env,'100')
 ticket=ok(call(env,'decide_evidence',ticket,submission_id=ticket['data']['latest_submission_id'],decision='ACCEPT'))
 result=execute(env,case);assert result['items'][0]['state']=='COMPLETED',result
 view=caseview(env,case)
 assert len(view['runs'])==2 and view['ticket']['data']['status']=='AWAITING_SUPERVISOR'
 assert view['review'][0]['data']['decision']=='EVIDENCE_GAP_RESOLVED' and view['review'][0]['data']['reviewer_type']=='AGENT'
 assert not view['closure']


def test_model_cannot_override_unapproved_change_or_rule_findings(configured):
 env=configured;case=fresh(env,'100',note='临时要求改按箱计费，未收到审批')
 env[0].state.business_ai.provider=Planner(force='AUTO_REVIEW')
 result=execute(env,case)
 assert result['items'][0]['state']=='WAITING_HUMAN'
 assert not caseview(env,case)['review']


def test_arbitrary_tool_call_fails_closed_without_business_write(configured):
 env=configured;case=fresh(env);env[0].state.business_ai.provider=Planner(invalid=True)
 result=execute(env,case)
 assert result['items'][0]['state']=='WAITING_HUMAN'
 assert result['items'][0]['report']['model_status']=='TOOL_NOT_ALLOWED'
 assert not caseview(env,case)['review']


def test_fabricated_citation_cannot_authorize_a_review(configured):
 env=configured;case=fresh(env)
 class BadCitation(Planner):
  def generate(self,prompt,encoded):
   response=super().generate(prompt,encoded);data=json.loads(response.text)
   if data['action']=='FINISH':data['knowledge_ids']=['invented-policy'];response.text=json.dumps(data)
   return response
 env[0].state.business_ai.provider=BadCitation()
 result=execute(env,case)
 assert result['items'][0]['report']['model_status']=='INVALID_KNOWLEDGE_CITATION'
 assert not caseview(env,case)['review']


def test_source_change_during_model_planning_stops_before_automatic_review(configured):
 from app import audit
 env=configured;case=fresh(env)
 class ChangingPlanner(Planner):
  def generate(self,prompt,encoded):
   response=super().generate(prompt,encoded)
   with c.connect(env[0].state.db_path) as db:
    actor=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone())
    audit.revise_case(db,actor,c.head(db,case['object_id']),{'review_status':'PENDING'})
   return response
 env[0].state.business_ai.provider=ChangingPlanner()
 result=execute(env,case)
 assert result['items'][0]['state']=='FAILED' and not caseview(env,case)['review']


def test_json_mode_is_sent_to_provider_without_changing_default_protocol():
 import uuid
 from rag import OUTPUT
 from ledgerguard_ai.config import Config
 from ledgerguard_ai.ledger import Ledger
 from ledgerguard_ai.service import AIService,MockTransport
 class Capture(MockTransport):
  def send(self,key,payload,timeout):self.payload=payload;return super().send(key,payload,timeout)
 transport=Capture();ledger=Ledger(OUTPUT/'model_calls/qa'/('JSON-'+uuid.uuid4().hex)/'usage.db')
 service=AIService(Config(enabled=True),ledger,mode='MOCK',transport=transport)
 assert service.generate('Output JSON only.','{}',json_mode=True).status=='SUCCESS'
 assert transport.payload['response_format']=={'type':'json_object'}
 assert service.generate('Output OK.','Hello').status=='SUCCESS'
 assert 'response_format' not in transport.payload
