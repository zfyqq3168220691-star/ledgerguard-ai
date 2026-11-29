"""Prepared Stage3 contracts. NOT_RUN during development; execute only after owner release."""
import json,pytest
from test_ab import env,call,ok
from test_f import imported_case,caseview
from test_handoff import normal,prepare,package,simulated,receive,coverage_sources
from test_batch_operations import login2
from app import core as c

def fingerprint(env):
 with c.connect(env[0].state.db_path) as db:return c.sha({table:[tuple(x) for x in db.execute('SELECT rowid,* FROM '+table+' ORDER BY rowid')] for table in ('records','heads','edges','events','receipts','work_queue')})
def get(env,id=None,who='finance',**query):
 r=env[1][who].get('/api/v2/workbench'+('/'+id if id else ''),params=query);assert r.status_code==200,r.text;return r.json()

def test_finance_projection_is_readonly_and_has_explicit_dimensions(env):
 *_,case=normal(env);before=fingerprint(env);r=get(env,case['object_id']);assert fingerprint(env)==before
 assert len(r['dimensions'])==8 and r['id']==case['object_id'] and r['amount']['original']=='20.00'
 assert r['financial_approval']=='NOT_GRANTED' and r['context_help']['mode']=='STATIC_CONTEXT_HELP_NO_MODEL'

def test_no_second_business_or_task_tables(env):
 _,case=imported_case(env);before=fingerprint(env);get(env);get(env,case['object_id']);assert fingerprint(env)==before
 with c.connect(env[0].state.db_path) as db:assert not db.execute("SELECT name FROM sqlite_master WHERE name IN ('workbench_cases','workbench_tasks','workbench_facts')").fetchall()

def test_warehouse_source_reader_does_not_open_legacy_financial_detail(env):
 _,case=imported_case(env);ok(call(env,'open_ticket',case));r=get(env,case['object_id'],'warehouse');node=next(x for x in r['related_objects'] if x['kind']=='work')
 response=env[1]['warehouse'].get('/api/v2/workbench/'+case['object_id']+'/sources/'+node['id']);assert response.status_code==200
 assert 'amount_ex_tax' not in response.text and 'unit_price' not in response.text
 assert env[1]['warehouse'].get('/api/v2/workbench/'+case['object_id']+'/sources/'+case['data']['charge_version_id']).status_code==404

def test_warehouse_only_assigned_case_and_no_financial_fields(env):
 _,case=imported_case(env);assert env[1]['warehouse'].get('/api/v2/workbench/'+case['object_id']).status_code==404
 t=ok(call(env,'open_ticket',case));r=get(env,case['object_id'],'warehouse');blob=json.dumps(r)
 assert r['amount'] is None and not r['handoffs'] and 'amount_ex_tax' not in blob and 'unit_price' not in blob
 assert any(a.get('action')=='submit_evidence' for a in r['actions'])
 assert r['mine'] and t['object_id'] in [x['id'] for x in r['tasks']]

def test_reassigned_task_hides_case_from_old_uninvolved_warehouse(env):
 login2(env);_,case=imported_case(env);t=ok(call(env,'open_ticket',case));ok(call(env,'assign_work',items=[{'object_id':t['object_id'],'expected_version':t['version']}],assignee='warehouse2',due_at='2026-11-03T10:00:00Z'))
 assert env[1]['warehouse'].get('/api/v2/workbench/'+case['object_id']).status_code==404
 assert get(env,case['object_id'],'warehouse2')['owner_id']=='warehouse2'

def test_coverage_without_fee_is_separate_root_and_never_has_amount(env):
 *_,sources=coverage_sources(env);r=get(env,sources[0]['object_id']);assert r['kind']=='coverage_finding' and r['amount'] is None and r['ids'].get('charge_id') is None
 assert r['ids']['case_id'] is None and r['dimensions']['coverage'] and r['input_versions']==[]

def test_unaccepted_quantity_is_candidate_not_current_evidence(env):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));v=caseview(env,case);op=v['input']['data']['snapshot']['data']['wms_operations'][0]
 t=ok(call(env,'submit_evidence',t,who='warehouse',work_id=v['input']['data']['snapshot']['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],completed_qty='90',document_ref='SYNTHETIC-CANDIDATE'))
 r=get(env,case['object_id']);assert next(x for x in r['field_changes'] if x['field']=='completed_qty')['current'] is None
 assert r['candidate_materials'][0]['qty']=='90' and '未接纳' in r['candidate_materials'][0]['adoption']

def test_accepted_input_before_reaudit_keeps_old_rule_version_visible(env):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));v=caseview(env,case);op=v['input']['data']['snapshot']['data']['wms_operations'][0]
 t=ok(call(env,'submit_evidence',t,who='warehouse',work_id=v['input']['data']['snapshot']['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],completed_qty='90',document_ref='SYNTHETIC-ACCEPTED'));ok(call(env,'decide_evidence',t,submission_id=t['data']['latest_submission_id'],decision='ACCEPT'))
 r=get(env,case['object_id']);assert r['current_run_id']==v['current_run']['id'] and r['current_input_id']!=v['input']['id']
 assert any('尚未重新稽核' in f for f in r['flags']) and any(x['run_id'] is None for x in r['input_versions'])
 assert next(x for x in r['field_changes'] if x['field']=='completed_qty')['current']=='90'
 assert r['amount']['original']=='20.00'
 assert '旧运行' in r['missing'] and all(not a['enabled'] for a in r['actions'] if a.get('action')=='propose_disposition')

def test_handoff_correlation_search_uses_exact_source_and_keeps_receipt_semantics(env):
 *_,case=normal(env);p=package(env,prepare(env,[(case,'VERIFIED_RESULT')]));r=get(env,case['object_id']);assert r['handoffs'][0]['id']==p['id']
 assert get(env,q=p['object_id'])['items'][0]['id']==case['object_id']
 before=fingerprint(env);r=get(env,case['object_id']);assert fingerprint(env)==before
 assert r['handoffs'][0]['items'][0]['status']=='NOT_REPORTED' and not r['done']
 receive(env,p,simulated(env,p,'REJECT_ALL'));r=get(env,case['object_id']);assert any('被退回' in x for x in r['flags'])

@pytest.mark.parametrize('filter,value',[('customer','NOT-A-CUSTOMER'),('warehouse','NOT-A-WAREHOUSE'),('owner','NOT-A-USER'),('q','NOT-AN-ID')])
def test_negative_filter_has_empty_items_without_other_scope_leak(env,filter,value):
 normal(env);r=get(env,**{filter:value});assert r['total']==0 and r['items']==[]

def test_timeline_events_are_actual_persisted_records(env):
 *_,case=normal(env);r=get(env,case['object_id'])
 with c.connect(env[0].state.db_path) as db:
  events={json.loads(x[0])['id']:json.loads(x[0]) for x in db.execute('SELECT payload FROM events')}
  assert r['timeline'] and all(e['event_id'] in events and e['actor']==events[e['event_id']]['actor_id'] for e in r['timeline'])

def test_bad_date_is_not_reported_as_no_cases(env):
 assert env[1]['finance'].get('/api/v2/workbench?created_from=invalid').status_code==422
 assert env[1]['finance'].get('/api/v2/workbench?created_from=2026-11-01&created_to=2026-10-01').status_code==422

def test_closed_same_amount_does_not_auto_merge_with_coverage(env):
 *_,case=normal(env);r=get(env,case['object_id']);assert r['type']=='费用稽核案件'
 assert r['id']==case['object_id'] and r['ids']['coverage_finding_id'] is None
