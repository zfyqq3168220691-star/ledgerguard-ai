import pytest
from copy import deepcopy
from app.investigation.scenarios import make
from app.investigation.policy import b2,report_from_tools
from app.investigation.scoring import score

def result(b):
 t,_=b2(b)
 return {**report_from_tools(t),'claims':[],'status':'NEEDS_HUMAN','financial_approval':'NOT_GRANTED','requires_human_review':True}

def test_good_retrieval_is_not_financial_approval():
 b,g=make('S-GOOD');r=score(result(b),b,g)
 assert r['full_investigation_solved'] and not r['financial_approval_success']

@pytest.mark.parametrize('fault',['missing_reference','wrong_value','fake_authorization','unqueried_source','wrong_relationship','missing_business_fields'])
def test_independent_scorer_rejects_forged_success_even_without_runtime_validator(fault):
 b,g=make('S-FORGE','draft');o=result(b)
 e=next(e for e in o['evidence_references'] if e['source_version_id']==b['current']['history'][0] and e['field']=='completed_qty')
 claim={'code':'FIELD_VALUE','dependencies':[{'source_version_id':e['source_version_id'],'field':e['field'],'value':e['value']}],'evidence_refs':[e['evidence_id']],'assertion_type':'SOURCE_FACT'}
 o['claims']=[claim]
 if fault=='missing_reference':claim['evidence_refs']=[]
 elif fault=='wrong_value':claim['dependencies'][0]['value']='999'
 elif fault=='fake_authorization':claim['code']='AUTHORIZATION_CONFIRMED'
 elif fault=='unqueried_source':o['tool_trace']=[]
 elif fault=='wrong_relationship':o['candidate_relationships'][0]['status']='CONFIRMED_CHARGE_BINDING';g['expected_relations'][b['current']['work']]='CANDIDATE_SAME_REQUEST_SKU';g['required_evidence'].append({'source_version_id':b['current']['work'],'field':'sku','value':b['nodes'][b['current']['work']]['data']['sku']})
 else:claim['code']='QUANTITY_CONFLICT';claim['assertion_type']='HYPOTHESIS'
 s=score(o,b,g);assert not s['full_investigation_solved']
 if fault=='fake_authorization':assert s['major_explanation_errors']==1

def test_actual_second_level_note_target_is_queried_and_cycle_is_deduplicated():
 b,g=make('S-CHAIN','cycle');root=b['current']['history'][0];deep=b['nodes'][root]['data']['note']
 b['nodes'][b['current']['charge']]['data']['note']=root
 t,p=b2(b)
 assert root in t.returned and deep in t.returned
 assert sum(q['arguments']['record_id']==root for q in t.trace)==1

def test_correct_uncertainty_can_solve_investigation_but_not_approve_charge():
 b,g=make('S-UNKNOWN','missing');s=score(result(b),b,g)
 assert s['full_investigation_solved'] and s['requires_human_review'] and not s['financial_approval_success']
