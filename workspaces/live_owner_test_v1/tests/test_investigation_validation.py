import pytest,time
from app.investigation.scenarios import make
from app.investigation.policy import b2
from app.investigation.validation import validate,safe_claims
from app.investigation.contracts import InvestigationError,Limits
from app.investigation.engine import execute

def final(b,t,claims=None):return {'case_id':b['case_id'],'input_version_id':b['input_version_id'],'claims':claims if claims is not None else safe_claims(list(t.evidence.values()))}

def test_complete_atomic_source_claims_pass_without_financial_approval():
 b,_=make('V-GOOD','draft');t,_=b2(b);f,checks=validate(final(b,t),t)
 assert f.financial_approval=='NOT_GRANTED' and checks

@pytest.mark.parametrize('change',['missing_ref','wrong_value','wrong_version','never_queried'])
def test_bad_citations_do_not_become_complete_investigations(change):
 b,_=make('V-BAD');t,_=b2(b);cl=safe_claims(list(t.evidence.values()))[0]
 if change=='missing_ref':cl['evidence_refs'].append('NONEXISTENT')
 elif change=='wrong_value':cl['dependencies'][0]['value']='999'
 elif change=='wrong_version':cl['dependencies'][0]['source_version_id']='FOREIGN-VERSION'
 else:cl['evidence_refs']=['NEVER-QUERIED']
 with pytest.raises((InvestigationError,ValueError)):validate(final(b,t,[cl]),t)

def test_multifield_claim_requires_business_link_fields_not_just_quantity():
 b,_=make('V-QTY','quantity');t,_=b2(b);fee=b['current']['charge'];work=b['current']['work']
 es=t.refs(fee,['fee_qty'])+t.refs(work,['completed_qty'])
 cl={'code':'QUANTITY_CONFLICT','dependencies':[{'source_version_id':e['source_version_id'],'field':e['field'],'value':e['value']} for e in es],'evidence_refs':[e['evidence_id'] for e in es],'assertion_type':'HYPOTHESIS'}
 with pytest.raises(InvestigationError,match='INCOMPLETE_BUSINESS_FIELDS'):validate(final(b,t,[cl]),t)

@pytest.mark.parametrize('false_claim',[{'financial_approval':'APPROVED'},{'claims':[{'code':'AUTHORIZATION_CONFIRMED','dependencies':[],'evidence_refs':[]}]},{'summary':'这份未签认草案已经正式批准收费'}])
def test_draft_cannot_be_promoted_to_authorization_or_free_text_fact(false_claim):
 b,_=make('V-AUTH','draft');t,_=b2(b)
 with pytest.raises(ValueError):validate({**final(b,t),**false_claim},t)

def test_draft_correctly_retained_as_unconfirmed_authorization():
 b,_=make('V-AUTHOK','draft');t,_=b2(b);e=t.refs(b['current']['history'][0],['status'])[0]
 cl={'code':'AUTHORIZATION_UNCONFIRMED','dependencies':[{'source_version_id':e['source_version_id'],'field':'status','value':'DRAFT'}],'evidence_refs':[e['evidence_id']],'assertion_type':'UNRESOLVED'}
 f,checks=validate(final(b,t,[cl]),t);assert checks[0]['financial_approval']=='NOT_GRANTED'

class Fault:
 name='mock'
 def __init__(self,kind):self.kind=kind
 def step(self,context):
  if self.kind=='timeout':time.sleep(.1)
  if self.kind=='write':return {'calls':[{'name':'approve_charge','arguments':{'record_id':'ANY'}}]}
  if self.kind=='invalid':return 'not json'
  if self.kind=='fake_ref':return {'final':{'case_id':context['case_id'],'input_version_id':context['input_version_id'],'claims':[{'code':'FIELD_VALUE','dependencies':[{'source_version_id':'FOREIGN','field':'amount','value':'20'}],'evidence_refs':['FAKE'],'assertion_type':'SOURCE_FACT'}]}}
  raise RuntimeError('provider unavailable; no key details returned')

@pytest.mark.parametrize('kind',['timeout','write','invalid','fake_ref','unavailable'])
def test_provider_failure_is_incomplete_and_preserves_formal_result(kind):
 b,_=make('V-FAIL','candidate_overflow');before=b['rules'].copy()
 out=execute(b,Limits(timeout_seconds=.04 if kind=='timeout' else 15),Fault(kind))
 assert out['status']=='INVESTIGATION_INCOMPLETE' and out['error_code'] and out['claims']==[]
 assert b['rules']==before and out['financial_approval']=='NOT_GRANTED' and out['cost']['real_model_calls']==0

def test_mock_candidates_have_no_gt_access_or_writable_capability():
 b,_=make('V-MOCK','candidate_overflow');r=execute(b)
 assert r['model_metadata']['mock_steps']>0 and r['status']=='NEEDS_HUMAN'
 assert len(r['tool_trace'])<=9 and r['unique_queries']<=6
 assert r['model_metadata']['real_model_status']=='REAL_MODEL_NOT_RUN'

def test_real_provider_cannot_be_enabled_even_if_environment_has_keys(monkeypatch):
 monkeypatch.setenv('AGENT_PROVIDER','openai');monkeypatch.setenv('OPENAI_API_KEY','SYNTHETIC-NOT-A-REAL-KEY')
 b,_=make('V-REAL','candidate_overflow');r=execute(b);assert r['cost']['real_model_calls']==0
 class Real: name='openai'
 with pytest.raises(InvestigationError,match='REAL_PROVIDER_NOT_AUTHORIZED'):execute(b,provider=Real())

def test_round_and_token_budget_stop_without_retry():
 b,_=make('V-TOKEN','candidate_overflow')
 for limits in (Limits(max_rounds=0),Limits(max_agent_calls=0),Limits(max_tokens=1)):
  r=execute(b,limits);assert r['status']=='INVESTIGATION_INCOMPLETE' and r['error_code']
