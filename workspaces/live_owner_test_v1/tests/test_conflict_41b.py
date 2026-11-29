import pytest,json
from test_ab import env,call,ok
from test_cd import work
from test_f import caseview
from app import core as c,audit

def initial(env):
 q,req,w=work(env);ch=ok(call(env,'generate_draft',request_id=req['object_id']));case=ok(call(env,'audit_charge',ch));return ch,case,caseview(env,case)
def candidate_fields(view,qty='90'):
 op=view['input']['data']['snapshot']['data']['wms_operations'][0]
 return dict(base_input_id=view['input']['id'],work_id=view['input']['data']['snapshot']['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],completed_qty=qty,document_ref='SYNTHETIC-LATER-90')
def conflict_case(env):
 ch,case,old=initial(env);case=ok(call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old)))
 case=ok(call(env,'decide_later_evidence',case,submission_id=case['data']['latest_late_submission_id'],decision='ACCEPT'))
 case=ok(call(env,'reaudit_case',case));return ch,case,old
def remedy(env,qty):
 ch,case,old=conflict_case(env);t=ok(call(env,'open_ticket',case));v=caseview(env,case);fields=candidate_fields(v,qty);fields.pop('base_input_id')
 t=ok(call(env,'submit_evidence',t,who='warehouse',**fields));t=ok(call(env,'decide_evidence',t,submission_id=t['data']['latest_submission_id'],decision='ACCEPT'));t=ok(call(env,'reaudit',t));return ch,case,t,old,caseview(env,case)

def test_same_generated_fee_100_to_90_to100_with_real_versions_and_closure(env):
 ch,case,t,old,v=remedy(env,'100')
 assert ch['data']['origin']=='GENERATED' and ch['data']['amount_ex_tax']=='20.00'
 assert [x['completed_qty'] for x in v['comparison']]==['100','90','100']
 assert [x['audit_result'] for x in v['comparison']]==['NO_ISSUE_FOUND','MISMATCH','NO_ISSUE_FOUND']
 assert {x['amount_ex_tax'] for x in v['comparison']}=={'20.00'} and len(v['reaudit_link'])==2
 assert env[1]['finance'].get('/api/v2/records/'+old['current_run']['id']).json()['record']==old['current_run']
 assert env[1]['finance'].get('/api/v2/records/'+old['input']['id']).json()['record']==old['input']
 db=c.connect(env[0].state.db_path)
 original=c.raw(db,old['input']['data']['snapshot']['bindings']['work']);assert original['data']['completed_qty']=='100' and original['version']==1
 assert c.raw(db,ch['id'])==ch
 for run in v['runs']:
  snap=c.raw(db,run['data']['input_id'])['data']['snapshot'];assert all(audit.verify_ref(snap,x) for x in run['data']['result']['evidence'])
 db.close()
 reviewed=ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))
 t=caseview(env,case)['ticket'];closed=ok(call(env,'close_ticket',t,who='supervisor'));assert closed['data']['status']=='CLOSED'
 final=caseview(env,case);assert final['closure'][0]['data']['closure_scope']=='QUANTITY_CONFLICT_ONLY' and final['closure'][0]['data']['financial_approval']=='NOT_GRANTED'
 readiness=env[1]['finance'].get('/api/v2/billing/'+ch['data']['request_object_id']).json();assert not readiness['allowed'] and readiness['code']=='BILLING_INPUT_CHANGED_NEEDS_REVIEW'
 assert call(env,'generate_draft',request_id=ch['data']['request_object_id']).status_code==409
 assert len(env[1]['finance'].get('/api/v2/state').json()['draft'])==1

def test_unresolved90_remains_mismatch_human_review_and_no_closure(env):
 ch,case,t,old,v=remedy(env,'90')
 assert [x['completed_qty'] for x in v['comparison']]==['100','90','90']
 assert v['current_run']['data']['result']['audit_result']=='MISMATCH'
 assert 'R_QTY' in {x['code'] for x in v['current_run']['data']['result']['findings']}
 assert call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED').status_code==409
 assert call(env,'close_ticket',t,who='supervisor').status_code==409
 ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='NEED_MORE_EVIDENCE'))
 end=caseview(env,case);assert end['case']['data']['review_status']=='NEED_MORE_EVIDENCE' and end['ticket']['data']['status']=='WAITING_EVIDENCE' and not end['closure']
 assert env[1]['finance'].get('/api/v2/records/'+ch['id']).json()['record']['data']['amount_ex_tax']=='20.00'

def test_candidate_is_not_used_until_finance_acceptance_and_explicit_reaudit(env):
 ch,case,old=initial(env);case=ok(call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old)))
 pending=caseview(env,case);assert pending['current_run']==old['current_run'] and pending['input']==old['input'] and pending['late_submission'][0]['data']['status']=='SUBMITTED_CANDIDATE'
 assert call(env,'review_case',case,run_id=old['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED').status_code==409
 assert call(env,'reaudit_case',case).status_code==409
 case=ok(call(env,'decide_later_evidence',case,submission_id=case['data']['latest_late_submission_id'],decision='ACCEPT'))
 accepted=caseview(env,case);assert accepted['pending_reaudit'] and accepted['current_run']==old['current_run']
 assert accepted['input']['data']['snapshot']['data']['wms_operations'][0]['completed_qty']=='90'
 assert call(env,'review_case',case,run_id=old['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED').status_code==409
 case=ok(call(env,'reaudit_case',case));assert caseview(env,case)['current_run']['data']['result']['audit_result']=='MISMATCH'

def test_returned_later_evidence_keeps_initial_work_and_run(env):
 ch,case,old=initial(env);case=ok(call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old)))
 case=ok(call(env,'decide_later_evidence',case,submission_id=case['data']['latest_late_submission_id'],decision='RETURN'))
 v=caseview(env,case);assert v['current_run']==old['current_run'] and v['input']==old['input'] and not v['stale_sources']
 assert v['case']['data']['evidence_status']=='LATER_EVIDENCE_RETURNED'

@pytest.mark.parametrize('field',['work_id','operation_id','sho_id','sku','base_input_id'])
def test_later_evidence_wrong_relationship_or_input_is_rejected(env,field):
 ch,case,old=initial(env);fields=candidate_fields(old);fields[field]='OTHER-CASE-VERSION'
 result=call(env,'report_later_evidence',case,who='warehouse',**fields);assert result.status_code==(409 if field=='base_input_id' else 422)
 assert not caseview(env,case)['late_submission']

@pytest.mark.parametrize('action,who',[('report_later_evidence','finance'),('decide_later_evidence','warehouse'),('reaudit_case','warehouse')])
def test_later_evidence_roles_are_server_enforced(env,action,who):
 ch,case,old=initial(env);assert call(env,action,case,who=who).status_code==403

def test_no_implicit_later100_and_no_duplicate_pending_candidates(env):
 ch,case,old=initial(env)
 assert call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old,'100')).status_code==422
 case=ok(call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old,None)))
 assert call(env,'decide_later_evidence',case,submission_id=case['data']['latest_late_submission_id'],decision='ACCEPT').status_code==422
 assert call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old)).status_code==409

def test_previous_review_does_not_validate_new_conflict_input(env):
 ch,case,old=initial(env);case=ok(call(env,'review_case',case,run_id=old['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))
 case=ok(call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old)))
 assert case['data']['review_status']=='PENDING' and case['data']['latest_review_id'] is None
 assert len(caseview(env,case)['review'])==1
