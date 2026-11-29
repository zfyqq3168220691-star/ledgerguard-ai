import json,pytest,sqlite3
from test_ab import env,call,ok
from app import core as c,audit
def imported_case(env):
 ch=ok(call(env,'load_import_demo'));case=ok(call(env,'audit_charge',ch))
 return ch,case
def caseview(env,case):return env[1]['finance'].get('/api/v2/cases/'+case['object_id']).json()
def flow(env,qty='100',ret=False):
 ch,case=imported_case(env);t=ok(call(env,'open_ticket',case))
 view=caseview(env,case);op=view['input']['data']['snapshot']['data']['wms_operations'][0]
 w=view['input']['data']['snapshot']['bindings']['work']
 fields=dict(work_id=w,operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],document_ref='SYNTHETIC-RECEIPT',completed_qty=None if ret else qty)
 t=ok(call(env,'submit_evidence',t,who='warehouse',**fields))
 if ret:
  assert call(env,'decide_evidence',t,submission_id=t['data']['latest_submission_id'],decision='ACCEPT').status_code==422
  t=ok(call(env,'decide_evidence',t,submission_id=t['data']['latest_submission_id'],decision='RETURN'))
  t=ok(call(env,'submit_evidence',t,who='warehouse',**{**fields,'completed_qty':qty}))
 t=ok(call(env,'decide_evidence',t,submission_id=t['data']['latest_submission_id'],decision='ACCEPT'))
 before_reaudit=caseview(env,case);assert before_reaudit['pending_reaudit']
 oldrun=before_reaudit['current_run']
 import csv,io
 exported=list(csv.DictReader(io.StringIO(env[1]['finance'].get('/api/v2/export.csv').text.lstrip('\ufeff'))))[0]
 assert exported['pending_reaudit']=='True' and exported['run_input_id']==oldrun['data']['input_id']
 assert exported['current_input_id']==before_reaudit['input']['id'] and exported['run_input_id']!=exported['current_input_id']
 assert call(env,'review_case',before_reaudit['case'],run_id=oldrun['id'],decision='EVIDENCE_GAP_RESOLVED').status_code==409
 t=ok(call(env,'reaudit',t));return ch,case,t
def test_imported_fee_0005_complete_return_accept_reaudit_close(env):
 original_ch,original=imported_case(env);old=caseview(env,original)
 assert old['current_run']['data']['result']['audit_result']=='INSUFFICIENT_EVIDENCE'
 ch,case,t=flow(env,ret=True);v=caseview(env,case)
 assert v['current_run']['data']['result']['audit_result']=='NO_ISSUE_FOUND'
 assert v['current_run']['data']['parent_run_id']==old['current_run']['id']
 assert len(v['runs'])==2 and len(v['submission'])==2 and len(v['reaudit_link'])==1
 assert ch['data']['origin']=='IMPORTED' and ch['data']['amount_ex_tax']=='20.00'
 assert env[1]['finance'].get('/api/v2/records/'+old['input']['id']).json()['record']==old['input']
 snap=v['input']['data']['snapshot'];assert all(audit.verify_ref(snap,ref) for ref in v['current_run']['data']['result']['evidence'])
 completed=[r for r in v['current_run']['data']['result']['evidence'] if r['source_type']=='wms_operations' and r['field']=='completed_qty']
 assert completed[0]['submission_id']==t['data']['latest_submission_id']
 fixed=[x for x in v['current_run']['data']['fixed_query']['facts'] if x['source_type']=='wms_operations' and x['field']=='completed_qty']
 assert fixed[0]['source']['object_version_id']==t['data']['latest_submission_id']
 unchanged=[x for x in v['current_run']['data']['fixed_query']['facts'] if x['source_type']=='wms_operations' and x['field']=='operation_id']
 assert unchanged[0]['source']['object_version_id']==v['input']['data']['snapshot']['bindings']['work']
 assert [x['completed_qty'] for x in v['comparison']]==[None,'100']
 assert [x['amount_ex_tax'] for x in v['comparison']]==['20.00','20.00']
 reviewed=ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))
 t=caseview(env,case)['ticket'];t=ok(call(env,'close_ticket',t,who='supervisor'))
 final=caseview(env,case)
 assert t['data']['status']=='CLOSED' and final['closure'][0]['data']['financial_approval']=='NOT_GRANTED'
 assert original_ch['data']==env[1]['finance'].get('/api/v2/records/'+ch['id']).json()['record']['data']
 db=c.connect(env[0].state.db_path)
 assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
 assert db.execute('SELECT count(*) FROM edges').fetchone()[0]>20
 db.close()
def test_supplement90_keeps_quantity_mismatch(env):
 ch,case,t=flow(env,'90');v=caseview(env,case)
 assert v['current_run']['data']['result']['audit_result']=='MISMATCH'
 assert 'R_QTY' in [x['code'] for x in v['current_run']['data']['result']['findings']]
 assert call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED').status_code==409
 assert call(env,'close_ticket',t,who='supervisor').status_code==409
 ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='NEED_MORE_EVIDENCE'))
 assert caseview(env,case)['ticket']['data']['status']=='WAITING_EVIDENCE'
@pytest.mark.parametrize('field',['work_id','operation_id','sho_id','sku'])
def test_incorrect_evidence_reference_rejected(env,field):
 ch,case=imported_case(env);t=ok(call(env,'open_ticket',case));v=caseview(env,case);op=v['input']['data']['snapshot']['data']['wms_operations'][0]
 fields=dict(work_id=v['input']['data']['snapshot']['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],completed_qty='100',document_ref='SYNTHETIC-TEST')
 fields[field]='OTHER-TASK-RECORD';assert call(env,'submit_evidence',t,who='warehouse',**fields).status_code==422
 assert caseview(env,case)['submission']==[]
@pytest.mark.parametrize('action,who',[('open_ticket','warehouse'),('reaudit','warehouse'),('close_ticket','finance'),('close_ticket','warehouse')])
def test_role_write_denied(env,action,who):
 ch,case=imported_case(env);t=ok(call(env,'open_ticket',case))
 assert call(env,action,case if action=='open_ticket' else t,who=who).status_code==403
def test_upstream_change_invalidates_closure_and_old_review(env):
 ch,case,t=flow(env);v=caseview(env,case)
 ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'));t=caseview(env,case)['ticket']
 q=env[1]['finance'].get('/api/v2/records/'+ch['data']['quote_id']).json()['record']
 ok(call(env,'disable_quote',q,who='supervisor'))
 assert caseview(env,case)['stale_sources']
 assert call(env,'close_ticket',t,who='supervisor').json()['detail']=='UPSTREAM_CHANGED_REAUDIT_REQUIRED'
def test_raw_immutable_tables_and_audit_chain(env):
 ch,case,t=flow(env);db=c.connect(env[0].state.db_path)
 for table in ('records','edges','events','receipts','business_keys'):
  assert db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]>0
  with pytest.raises(sqlite3.IntegrityError):db.execute(f'DELETE FROM {table}')
 previous='GENESIS';events=db.execute('SELECT payload FROM events ORDER BY seq').fetchall()
 assert [json.loads(row[0])['action'] for row in events]==['SEED_CUSTOMER','load_import_demo','audit_charge','open_ticket','submit_evidence','decide_evidence','reaudit']
 for row in events:
  e=json.loads(row[0]);assert e['previous_hash']==previous;previous=e.pop('hash');assert c.sha(e)==previous and e['reason']
 db.close()
