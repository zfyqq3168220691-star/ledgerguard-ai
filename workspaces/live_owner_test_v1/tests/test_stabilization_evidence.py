"""Predetermined state matrix, commands create facts, SQL and API independently read them."""
import json,pytest
from test_ab import env,call,ok
from test_f import imported_case,caseview
from test_conflict_41b import initial,candidate_fields
from app import core as c

SCENARIOS=['original_only','accepted90','candidate90','returned90','accepted90_candidate95','accepted95','same_original_current','missing_original','missing_candidate_field','multiple_history','refresh_read','relogin_read','roles_read','different_entry']

def scenario(env,name):
 if name in ('missing_original','missing_candidate_field'):
  _,case=imported_case(env)
  if name=='missing_original':return case,None,None,None
  ticket=ok(call(env,'open_ticket',case));v=caseview(env,case);f=candidate_fields(v,None);f.pop('base_input_id')
  f.pop('completed_qty');ok(call(env,'submit_evidence',ticket,who='warehouse',**f));return case,None,None,'PENDING'
 _,case,old=initial(env)
 if name in ('original_only','roles_read','different_entry','refresh_read','relogin_read'):return case,'100','100',None
 case=ok(call(env,'report_later_evidence',case,who='warehouse',**candidate_fields(old)))
 if name=='candidate90':return case,'100','100','PENDING'
 case=ok(call(env,'decide_later_evidence',case,submission_id=case['data']['latest_late_submission_id'],decision='RETURN' if name=='returned90' else 'ACCEPT'))
 if name=='returned90':return case,'100','100','RETURN'
 if name=='accepted90':return case,'100','90',None
 case=ok(call(env,'reaudit_case',case));ticket=ok(call(env,'open_ticket',case));v=caseview(env,case)
 f=candidate_fields(v,'100' if name=='same_original_current' else '95');f.pop('base_input_id')
 ticket=ok(call(env,'submit_evidence',ticket,who='warehouse',**f))
 if name=='accepted90_candidate95':return case,'100','90','PENDING'
 ok(call(env,'decide_evidence',ticket,submission_id=ticket['data']['latest_submission_id'],decision='ACCEPT'))
 return case,'100','100' if name=='same_original_current' else '95',None

@pytest.mark.parametrize('name',SCENARIOS)
def test_evidence_matrix_database_api_immutability(env,name):
 case,original,current,candidate=scenario(env,name);client=env[1]['finance'];v=caseview(env,case)
 with c.connect(env[0].state.db_path) as db:
  before=[tuple(x) for x in db.execute('SELECT id,payload FROM records ORDER BY id')];events=[json.loads(x[0]) for x in db.execute('SELECT payload FROM events ORDER BY seq')]
  stored=c.raw(db,v['input']['id']);assert stored['data']['snapshot']['data']['wms_operations'][0]['completed_qty']==current
  raw_original=min([json.loads(x[1]) for x in before if json.loads(x[1])['kind']=='case' and json.loads(x[1])['object_id']==case['object_id']],key=lambda x:x['version'])
  assert c.raw(db,raw_original['data']['input_id'])['data']['snapshot']['data']['wms_operations'][0]['completed_qty']==original
 r=client.get('/api/v2/workbench/'+case['object_id']);assert r.status_code==200,r.text
 result=r.json();field=next(x for x in result['field_changes'] if x['field']=='completed_qty')
 assert (field['original'],field['current'])==(original,current)
 assert field['changed']==(original!=current) and field['current_input_id']==v['input']['id']
 assert all(isinstance(x,dict) and 'field' in x for x in result['field_changes'])
 if candidate:
  assert field['candidates'][0]['status']==candidate
  assert field['candidates'][0]['value']==(None if name=='missing_candidate_field' else '95' if name=='accepted90_candidate95' else '90')
 else:assert not field['candidates']
 if name.startswith('accepted') or name in ('multiple_history','same_original_current'):
  assert field['accepted']['value']==current and field['accepted']['decision_id']
  with c.connect(env[0].state.db_path) as db:
   assert any(e['action'] in ('decide_evidence','decide_later_evidence') and db.execute('SELECT 1 FROM edges WHERE source_id=? AND target_id=?',(e['record_id'],field['accepted']['decision_id'])).fetchone() for e in events)
 if name=='roles_read':
  for who in ('finance','supervisor'):
   row=env[1][who].get('/api/v2/workbench/'+case['object_id']).json();assert row['field_changes']==result['field_changes']
 if name=='relogin_read':
  from test_trial_readiness import login
  fresh=login(env,'finance','Finance-ledgerguard-local!');assert fresh.get('/api/v2/workbench/'+case['object_id']).json()['field_changes']==result['field_changes']
 assert client.get('/api/v2/cases/'+case['object_id']).json()['input']==v['input']
 assert client.get('/api/v2/workbench/'+case['object_id']).json()['field_changes']==result['field_changes']
 with c.connect(env[0].state.db_path) as db:
  assert before==[tuple(x) for x in db.execute('SELECT id,payload FROM records ORDER BY id')]
  assert not db.execute('PRAGMA foreign_key_check').fetchall()
 assert events and all(e['actor_id'] and e['reason'] and e['record_id'] for e in events)

def test_warehouse_fields_use_same_version_without_financial_leak(env):
 _,case=imported_case(env);ok(call(env,'open_ticket',case))
 r=env[1]['warehouse'].get('/api/v2/workbench/'+case['object_id']);assert r.status_code==200
 assert 'unit_price' not in r.text and 'amount_ex_tax' not in r.text
 assert next(x for x in r.json()['field_changes'] if x['field']=='completed_qty')['current'] is None
