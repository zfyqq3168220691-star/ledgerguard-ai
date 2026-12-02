import json
from types import SimpleNamespace
import pytest
from test_ab import env,call,ok
from test_f import imported_case,caseview
from app import core as c,audit,evidence_review as er


def submitted(env, qty=None):
 _, case=imported_case(env)
 ticket=ok(call(env,'open_ticket',case))
 view=caseview(env,case)
 snap=view['input']['data']['snapshot'];op=snap['data']['wms_operations'][0]
 fields=dict(work_id=snap['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],document_ref='RECEIPT-DEC-01',completed_qty=qty)
 ticket=ok(call(env,'submit_evidence',ticket,who='warehouse',**fields))
 return case,ticket,fields


def report(env,case,who='finance'):
 return env[1][who].get('/api/v2/workbench/'+case['object_id']+'/evidence-review')


@pytest.mark.parametrize('qty,allowed,check',[ (None,['RETURN'],'BLOCK'),('100',['ACCEPT','RETURN'],'PASS'),('90',['ACCEPT','RETURN'],'ATTENTION')])
def test_readonly_scoped_material_comparison(env,qty,allowed,check):
 case,ticket,_=submitted(env,qty)
 with c.connect(env[0].state.db_path) as db:
  before=[db.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in ('records','events','receipts')]
 result=report(env,case);assert result.status_code==200,result.text
 r=result.json()
 assert r['mode']=='RULE_REVIEW' and r['allowed_decisions']==allowed
 assert len(r['checks'])>=5 and len(r['knowledge'])==5
 assert all(k['status']=='APPROVED' and 'FINANCE' in k['roles'] and k['source_hash'] for k in r['knowledge'])
 assert next(x for x in r['checks'] if x['id']==('COMPLETION_QTY' if qty is None else 'QUANTITY_DIFFERENCE'))['status']==check
 assert all(x['source']['record_id']==r['submission_id'] and x['source']['field'] for x in r['checks'])
 assert report(env,case).json()['review_basis_id']==r['review_basis_id']
 with c.connect(env[0].state.db_path) as db:
  assert [db.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in ('records','events','receipts')]==before


def test_role_scope_and_missing_not_ready(env):
 case,_,_=submitted(env)
 assert report(env,case,'warehouse').status_code==403
 assert report(env,case,'supervisor').status_code==403
 assert env[1]['finance'].get('/api/v2/workbench/CASE-OBJ-missing/evidence-review').status_code==404
 with c.connect(env[0].state.db_path) as db:
  db.execute('DELETE FROM grants WHERE user_id=? AND customer_id=?',('finance',case['customer_id']))
 assert report(env,case).status_code==404


def test_return_history_new_submission_and_stale_opinion(env):
 case,ticket,fields=submitted(env)
 first=report(env,case).json()
 ticket=ok(call(env,'decide_evidence',ticket,submission_id=ticket['data']['latest_submission_id'],decision='RETURN',review_basis_id=first['review_basis_id']))
 assert report(env,case).status_code==409
 ticket=ok(call(env,'submit_evidence',ticket,who='warehouse',**{**fields,'completed_qty':'100'}))
 second=report(env,case).json()
 assert first['review_basis_id']!=second['review_basis_id'] and len(second['history'])==1
 assert second['history'][0]['submission_id']==first['submission_id']
 assert next(x for x in second['checks'] if x['id']=='PREVIOUS_RETURN')['status']=='PENDING'
 assert call(env,'decide_evidence',ticket,submission_id=second['submission_id'],decision='ACCEPT',review_basis_id=first['review_basis_id']).json()['detail']=='EVIDENCE_REVIEW_STALE'
 ticket=ok(call(env,'decide_evidence',ticket,submission_id=second['submission_id'],decision='ACCEPT',review_basis_id=second['review_basis_id']))
 assert ticket['data']['status']=='REAUDIT_PENDING'
 v=caseview(env,case)
 assert v['pending_reaudit'] and v['current_run']['data']['result']['audit_result']=='INSUFFICIENT_EVIDENCE'
 assert v['evidence_decision'][-1]['data']['review_basis_id']==second['review_basis_id']


def test_stale_case_cannot_apply_draft_even_when_ticket_unchanged(env):
 case,ticket,_=submitted(env,'100');r=report(env,case).json()
 with c.connect(env[0].state.db_path) as db:
  user=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone())
  root=c.head(db,case['object_id']);audit.revise_case(db,user,root,{'review_status':'PENDING'})
 assert call(env,'decide_evidence',ticket,submission_id=r['submission_id'],decision='ACCEPT',review_basis_id=r['review_basis_id']).status_code==409


class Provider:
 def __init__(self,text):self.text=text;self.calls=0
 def generate(self,prompt,payload):
  self.calls+=1;self.payload=json.loads(payload)
  return SimpleNamespace(status='SUCCESS',text=self.text,request_id='AI-test',mode='MOCK')


def engine(provider,offline=False):
 return SimpleNamespace(offline_business_reads=offline,provider=provider,budget_guard=lambda:None)


def test_model_structured_opinion_is_advisory_and_grounded(env):
 case,_,_=submitted(env,'100');r=report(env,case).json()
 p=Provider(json.dumps({'decision':'MANUAL','check_ids':['BUSINESS_LINK','AUTHENTICITY'],'knowledge_ids':[r['knowledge'][0]['chunk_id']],'review_note':'材料字段一致，凭证真实性仍待人工核验。'}))
 result=er.analyze(engine(p),{'role':'FINANCE'},r)
 assert result['mode']=='MODEL_REVIEW' and result['model_mode']=='MOCK' and result['suggested_decision']==''
 assert result['review_basis_id']==r['review_basis_id'] and result['checks']==r['checks']
 assert p.calls==1 and p.payload['material']==r['material']
 assert er.analyze(engine(p,True),{},r)['mode']=='RULE_REVIEW' and p.calls==1
 assert er.analyze(engine(p),{},r,SimpleNamespace(can_invoke=lambda u:False))['model_status']=='ROLE_RESTRICTED'
 assert p.calls==1


@pytest.mark.parametrize('answer',['not json','{}',json.dumps({'decision':'ACCEPT','check_ids':['BUSINESS_LINK'],'knowledge_ids':['invented'],'review_note':'直接通过并批准收费'}),json.dumps({'decision':'MANUAL','check_ids':['UNKNOWN'],'knowledge_ids':[],'review_note':'材料有效'})])
def test_invalid_model_opinion_keeps_original_checks(env,answer):
 case,_,_=submitted(env);r=report(env,case).json()
 result=er.analyze(engine(Provider(answer)),{},r)
 assert result['mode']=='RULE_REVIEW' and result['model_status']=='ANSWER_VALIDATION_FAILED'
 assert result['allowed_decisions']==['RETURN'] and result['draft_reason']==r['draft_reason']


def test_analysis_offline_returns_truthful_fallback_and_validates_basis(env):
 case,_,_=submitted(env);r=report(env,case).json()
 env[0].state.business_ai=engine(Provider(''),True)
 url='/api/v2/workbench/'+case['object_id']+'/evidence-review/analyze'
 response=env[1]['finance'].post(url,json={'review_basis_id':r['review_basis_id']})
 assert response.status_code==200 and response.json()['model_status']=='LOCAL_REVIEW'
 assert env[1]['finance'].post(url,json={'review_basis_id':'0'*64}).status_code==409
 assert env[1]['warehouse'].post(url,json={'review_basis_id':r['review_basis_id']}).status_code==403


def test_missing_material_cannot_be_accepted_by_bypassing_dropdown(env):
 case,ticket,_=submitted(env);r=report(env,case).json()
 response=call(env,'decide_evidence',ticket,submission_id=r['submission_id'],decision='ACCEPT',review_basis_id=r['review_basis_id'])
 assert response.status_code==422
 assert caseview(env,case)['ticket']['data']['status']=='EVIDENCE_SUBMITTED'


def test_analysis_discards_output_if_case_changes_during_generation(env):
 case,_,_=submitted(env,'100');r=report(env,case).json()
 class ChangingProvider(Provider):
  def generate(self,prompt,payload):
   with c.connect(env[0].state.db_path) as db:
    user=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone())
    audit.revise_case(db,user,c.head(db,case['object_id']),{'review_status':'PENDING'})
   return super().generate(prompt,payload)
 p=ChangingProvider(json.dumps({'decision':'MANUAL','check_ids':['AUTHENTICITY'],'knowledge_ids':[r['knowledge'][0]['chunk_id']],'review_note':'请人工核验原始凭证。'}))
 env[0].state.business_ai=engine(p)
 response=env[1]['finance'].post('/api/v2/workbench/'+case['object_id']+'/evidence-review/analyze',json={'review_basis_id':r['review_basis_id']})
 assert p.calls==1 and response.status_code==409 and response.json()['detail']=='EVIDENCE_REVIEW_STALE'
