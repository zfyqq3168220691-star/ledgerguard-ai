import json
from test_ab import env,call,ok
from test_f import imported_case,caseview
from test_conflict_41b import initial,candidate_fields,remedy
from app import core as c

def test_timeline_is_exact_stored_events_for_this_case_and_ticket(env):
 ch,case,t,old,v=remedy(env,'100');flow=v['workflow'];assert len(flow['timeline'])>=8
 db=c.connect(env[0].state.db_path);ids={case['object_id'],t['object_id']};events=[json.loads(r[0]) for r in db.execute('SELECT payload FROM events ORDER BY seq')];expected=[e for e in events if e['object_id'] in ids]
 assert [e['event_id'] for e in flow['timeline']]==[e['id'] for e in expected]
 for shown,stored in zip(flow['timeline'],expected):
  assert shown['at']==stored['at'] and shown['reason']==stored['reason'] and shown['actor_id']==stored['actor_id'] and shown['record_id']==stored['record_id']
 assert all(c.raw(db,e['record_id']) is not None for e in flow['timeline']);db.close()
 assert flow['financial_approval']=='NOT_GRANTED' and flow['independent_business_validation']=='NOT_VERIFIED'

def test_pending_candidate_and_pending_new_input_never_look_independently_confirmed(env):
 ch,case,old=initial(env);case=ok(call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old)))
 v=caseview(env,case);flow=v['workflow'];assert flow['stage']=='LATER_EVIDENCE_PENDING_REVIEW' and flow['owner_role']=='FINANCE'
 assert flow['current_input_completed_qty']=='100' and flow['evaluated_completed_qty']=='100' and '尚未接纳' in flow['summary']
 case=ok(call(env,'decide_later_evidence',case,submission_id=case['data']['latest_late_submission_id'],decision='ACCEPT'))
 flow=caseview(env,case)['workflow'];assert flow['current_input_completed_qty']=='90' and flow['evaluated_completed_qty']=='100' and '必须重新稽核' in flow['summary']
 assert [a['action'] for a in flow['available_actions']]==['reaudit_case']

def test_current_responsibility_and_role_actions_follow_stored_ticket_state(env):
 ch,case=imported_case(env);t=ok(call(env,'open_ticket',case))
 for who in ('finance','warehouse','supervisor'):
  v=env[1][who].get('/api/v2/cases/'+case['object_id']).json();assert v['workflow']['owner_role']=='WAREHOUSE'
  assert [a['action'] for a in v['workflow']['available_actions']]==(['submit_evidence'] if who=='warehouse' else [])

def test_changed_fields_include_source_and_rule_but_not_unchanged_amount(env):
 ch,case,t,old,v=remedy(env,'100');d=v['workflow']['deltas'];assert len(d)==2
 assert [x['field'] for x in d[0]['changes']]==['completed_qty','work_version_id','completed_qty_source','audit_result']
 assert d[0]['changes'][0]['before']=='100' and d[0]['changes'][0]['after']=='90'
 assert all(x['field']!='amount_ex_tax' for delta in d for x in delta['changes'])

def test_return_reason_is_the_recorded_finance_reason_not_generated_text(env):
 ch,case=imported_case(env);t=ok(call(env,'open_ticket',case));v=caseview(env,case);fields=candidate_fields(v,None);fields.pop('base_input_id')
 t=ok(call(env,'submit_evidence',t,who='warehouse',**fields));t=ok(call(env,'decide_evidence',t,submission_id=t['data']['latest_submission_id'],decision='RETURN'))
 v=caseview(env,case);assert v['workflow']['last_return_reason']==v['evidence_decision'][-1]['data']['reason'] and v['workflow']['owner_id']=='warehouse'

def test_current_state_has_server_derived_workflow_and_no_fake_completion(env):
 ch,case,t,old,v=remedy(env,'90');state=env[1]['finance'].get('/api/v2/state').json()
 actual=next(r for r in state['case'] if r['object_id']==case['object_id'])
 assert actual['workflow']['current_input_completed_qty']=='90' and '数量存在差异' in actual['workflow']['summary']
 assert state['kpi']['closed_tickets']==0 and actual['workflow']['amount_ex_tax']=='20.00'
