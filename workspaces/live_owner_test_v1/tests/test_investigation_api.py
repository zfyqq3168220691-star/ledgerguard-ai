import hashlib,json,sqlite3,pytest
from pathlib import Path
from test_ab import env,call,ok
from app import core as c
from app.investigation.bundle import load,readonly
from app.investigation import storage
from test_investigation_validation import Fault

def fingerprint(path):
 with readonly(path) as db:
  return c.sha({t:[tuple(x) for x in db.execute('SELECT rowid,* FROM '+t+' ORDER BY rowid')] for t in ('records','heads','edges','events','receipts','business_keys')})

def case_with_candidates(env,count=4):
 ch=ok(call(env,'load_import_demo'));case=ok(call(env,'audit_charge',ch))
 # Test-only authored sources: real immutable native records, not mock tool replies.
 db=c.connect(env[0].state.db_path);db.execute('BEGIN IMMEDIATE')
 for i in range(count):
  op=c.raw(db,case['data']['input_id'])['data']['snapshot']['data']['wms_operations'][0]
  actor={'id':'finance','role':'FINANCE','tenant_id':case['tenant_id'],'organization_id':case['organization_id'],'reason':'预先声明合成调查材料，非正式补证'}
  r=c.add(db,actor,'material',{'case_object_id':case['object_id'],'status':'DRAFT','note':'合成未签认材料，不能批准收费',
      'request_object_id':ch['data']['request_object_id'],'operation_id':op['operation_id'],'sku':op['sku'],'completed_qty':str(90+i),'signed':False},case,{'case':case['id']})
  c.event(db,actor,'SEED_INVESTIGATION_MATERIAL',actor['reason'],r)
 db.commit();db.close();return case

def preview(env,case,who='finance'):return env[1][who].get('/api/v2/investigations/'+case['object_id'])
def start(env,case,p,who='finance',**extra):
 return env[1][who].post('/api/v2/investigations/'+case['object_id'],headers={'Idempotency-Key':'SHADOW-KEY-001'},json={'expected_input_id':p['input_version_id'],'expected_bundle_hash':p['bundle_hash'],'reason':'仅在离线模式核验当前材料来源','provider':'mock',**extra})

def test_real_case_sources_mock_execution_isolated_and_deduplicated(env):
 case=case_with_candidates(env);before=fingerprint(env[0].state.db_path);p=preview(env,case).json()
 assert p['router']['eligible'] and p['history']==[]
 r=start(env,case,p);assert r.status_code==200,r.text;out=r.json()
 assert out['status']=='NEEDS_HUMAN' and out['model_metadata']['mock_steps']>0
 assert out['audit_case_id']==case['object_id'] and out['input_version_id']==case['data']['input_id']
 assert out['formal_bundle_unchanged'] and not out['deduplicated'] and before==fingerprint(env[0].state.db_path)
 again=start(env,case,p).json();assert again['deduplicated'] and again['investigation_id']==out['investigation_id']
 assert len(preview(env,case).json()['history'])==1
 assert env[0].state.db_path!=env[0].state.shadow_db_path

@pytest.mark.parametrize('who',['warehouse'])
def test_warehouse_cannot_view_or_start_shadow(env,who):
 case=case_with_candidates(env);p=preview(env,case).json()
 assert preview(env,case,who).status_code==403 and start(env,case,p,who).status_code==403

def test_supervisor_can_view_but_cannot_start(env):
 case=case_with_candidates(env);p=preview(env,case,'supervisor');assert p.status_code==200
 assert start(env,case,p.json(),'supervisor').status_code==403

@pytest.mark.parametrize('extra',[{'provider':'openai'},{'provider':'deepseek'},{'api_key':'SYNTHETIC-SHOULD-NOT-ECHO'},{'tenant_id':'FORGED'},{'base_url':'http://127.0.0.1'}])
def test_real_provider_keys_scope_and_endpoint_rejected_without_echo(env,extra):
 case=case_with_candidates(env);p=preview(env,case).json();r=start(env,case,p,**extra)
 assert r.status_code==422 and 'SYNTHETIC-SHOULD-NOT-ECHO' not in r.text
 assert storage.history(env[0].state.shadow_db_path,case['object_id'])==[]

def test_stale_input_rejected_and_saved_history_marked_expired(env):
 case=case_with_candidates(env);p=preview(env,case).json();r=start(env,case,p).json()
 ticket=ok(call(env,'open_ticket',case))
 old=start(env,case,p);assert old.status_code==409
 latest=preview(env,case).json();assert latest['history'][0]['stale']
 record=env[1]['supervisor'].get('/api/v2/investigation-records/'+r['investigation_id']).json();assert record['stale']

def test_current_simple_case_has_skip_reason_and_no_provider_attempts(env):
 case=case_with_candidates(env,0);p=preview(env,case).json();assert not p['router']['eligible']
 r=start(env,case,p).json();assert r['status']=='SKIPPED' and r['model_metadata']['mock_steps']==0

@pytest.mark.parametrize('fault',['invalid','fake_ref','unavailable','write'])
def test_failed_shadow_keeps_formal_evidence_and_ticket_usable(env,fault):
 case=case_with_candidates(env);p=preview(env,case).json();before=fingerprint(env[0].state.db_path)
 env[0].state.investigation_provider=Fault(fault)
 r=start(env,case,p);assert r.status_code==200 and r.json()['status']=='INVESTIGATION_INCOMPLETE'
 assert before==fingerprint(env[0].state.db_path)
 ticket=ok(call(env,'open_ticket',case));assert ticket['data']['status']=='WAITING_EVIDENCE'

@pytest.mark.parametrize('boundary',['tenant_id','organization_id','customer_id','warehouse_id'])
def test_actual_foreign_case_and_shadow_record_are_hidden(env,boundary):
 case=case_with_candidates(env);p=preview(env,case).json();r=start(env,case,p).json()
 # Change the trusted authenticated identity/grant, not a client-provided role.
 sessions=env[0].state.sessions
 if boundary in ('tenant_id','organization_id'):
  for item in sessions.values():
   if item['user']['id']=='supervisor':item['user'][boundary]='NOT-AUTHORIZED'
 else:
  # Customer/warehouse authority comes from real server-side grants, not
  # fictitious customer_id fields in the authenticated principal.
  with sqlite3.connect(env[0].state.db_path) as db:
   db.execute('DELETE FROM grants WHERE user_id=?',('supervisor',))
   db.execute('INSERT INTO grants VALUES(?,?,?)',('supervisor','OTHER-CUSTOMER' if boundary=='customer_id' else case['customer_id'],'OTHER-WAREHOUSE' if boundary=='warehouse_id' else case['warehouse_id']))
 denied=env[1]['supervisor'].get('/api/v2/investigation-records/'+r['investigation_id']);assert denied.status_code==404

def test_real_business_connection_cannot_write_and_shadow_rows_are_immutable(env):
 case=case_with_candidates(env);p=preview(env,case).json();r=start(env,case,p).json()
 with readonly(env[0].state.db_path) as db:
  with pytest.raises(sqlite3.OperationalError):db.execute('DELETE FROM heads')
 with sqlite3.connect(env[0].state.shadow_db_path) as db:
  for sql in ('UPDATE investigations SET version="x"','DELETE FROM investigations'):
   with pytest.raises(sqlite3.IntegrityError):db.execute(sql)
