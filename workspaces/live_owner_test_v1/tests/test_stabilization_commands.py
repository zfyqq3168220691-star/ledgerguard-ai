from concurrent.futures import ThreadPoolExecutor
import pytest
from test_ab import env,call,ok
from test_f import imported_case,caseview
from test_rate_period import generated
from app import core as c

@pytest.mark.parametrize('who',['warehouse','supervisor','admin'])
def test_direct_command_does_not_trust_frontend_role(env,who):
 if who=='admin':
  from test_trial_readiness import admin
  admin(env)
 _,case=imported_case(env)
 assert call(env,'open_ticket',case,who=who).status_code==403
 assert caseview(env,case)['ticket'] is None

def test_valid_direct_command_uses_server_contract_without_client_ready_flag(env):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));assert t['data']['status']=='WAITING_EVIDENCE'
 assert t['data']['input_id']==case['data']['input_id'] and t['data']['run_id']==case['data']['run_id']

@pytest.mark.parametrize('kind',['same_key','new_key_current_version','response_lost_retry','two_tabs'])
def test_duplicate_ticket_protection(env,kind):
 _,case=imported_case(env);key=c.uid()
 if kind=='two_tabs':
  with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(lambda _:call(env,'open_ticket',case),range(2)))
  assert sorted(r.status_code for r in responses)==[200,409]
 else:
  first=call(env,'open_ticket',case,key=key);assert first.status_code==200
  target=caseview(env,case)['case'] if kind=='new_key_current_version' else case
  second=call(env,'open_ticket',target,key=c.uid() if kind=='new_key_current_version' else key)
  assert second.status_code==200 and second.json()['record']['id']==first.json()['record']['id']
 with c.connect(env[0].state.db_path) as db:assert db.execute("SELECT count(*) FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind='ticket'").fetchone()[0]==1

def test_no_exception_case_cannot_open_ticket(env):
 *_,case=generated(env);assert call(env,'open_ticket',case).status_code==409
 assert caseview(env,case)['ticket'] is None

@pytest.mark.parametrize('field,value',[('assignee','NOT-AN-ACCOUNT'),('assignee','finance'),('role','SUPERVISOR')])
def test_invalid_or_missing_server_preconditions(env,field,value):
 _,case=imported_case(env);r=call(env,'open_ticket',case,**{field:value});assert r.status_code in (403,404,422)
 assert caseview(env,case)['ticket'] is None

def test_stale_version_cannot_bypass_current_business_version(env):
 _,case=imported_case(env);ok(call(env,'open_ticket',case));r=call(env,'open_ticket',case)
 assert r.status_code==409 and r.json()['detail']=='STALE_VERSION'
