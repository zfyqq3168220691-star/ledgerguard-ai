import csv,io,json,sqlite3
from concurrent.futures import ThreadPoolExecutor
import pytest
from test_ab import env,call,ok
from test_f import flow,caseview,imported_case
from app import core as c,disposition as d,audit

def getcase(env,case):return caseview(env,case)['case']
def mismatch(env,decision='CONFIRMED_EXCEPTION'):
 charge,case,t=flow(env,'90');v=caseview(env,case)
 ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision=decision))
 return charge,getcase(env,case)
def proposal(env,case,treatment='EXTERNAL_CORRECTION'):
 return ok(call(env,'propose_disposition',case,treatment=treatment,basis='根据明确的合成凭证和当前报价核验，非正式收费批准',next_owner='finance'))
def approved(env,case,treatment='EXTERNAL_CORRECTION'):
 case=proposal(env,case,treatment)
 return ok(call(env,'decide_disposition',case,who='supervisor',decision='APPROVE'))
def fields(env,case):
 v=caseview(env,case);snap=v['input']['data']['snapshot'];op=snap['data']['wms_operations'][0]
 return dict(original_charge_id=case['data']['charge_version_id'],base_input_id=v['input']['id'],quote_id=snap['bindings']['quote'],work_id=snap['bindings']['work'],sho_id=op['sho_id'],operation_id=op['operation_id'],sku=op['sku'],external_charge_id='EXT-CORRECTED-001',document_ref='SYNTHETIC-EXTERNAL-RECEIPT',fee_qty='90',unit_price='0.20',amount_ex_tax='18.00',charge_date='2026-09-11')
def fingerprint(env):
 db=c.connect(env[0].state.db_path)
 try:return c.sha({t:[tuple(r) for r in db.execute('SELECT rowid,* FROM '+t+' ORDER BY rowid')] for t in ('records','heads','edges','events','receipts','business_keys')})
 finally:db.close()

def test_external_correction_full_chain_preserves_original_and_export(env):
 charge,case=mismatch(env);before=caseview(env,case);original_run=before['current_run'];case=approved(env,case)
 assert call(env,'close_disposition',case,who='supervisor').status_code==409
 case=ok(call(env,'report_correction',case,**fields(env,case)))
 v=caseview(env,case);assert v['disposition']['current']['data']['status']=='REPORTED'
 case=ok(call(env,'verify_disposition',case));v=caseview(env,case);p=v['disposition']['current'];assert p['data']['status']=='VERIFIED'
 verification=next(x for x in v['disposition']['records'] if x['id']==p['data']['verification_id'])
 run=env[1]['finance'].get('/api/v2/records/'+verification['data']['run_id']).json()['record']
 assert run['data']['result']['audit_result']=='NO_ISSUE_FOUND'
 snap=env[1]['finance'].get('/api/v2/records/'+run['data']['input_id']).json()['record']['data']['snapshot']
 assert all(audit.verify_ref(snap,x) for x in run['data']['result']['evidence'])
 assert snap['data']['fee_charges'][0]['amount_ex_tax']=='18.00'
 case=ok(call(env,'close_disposition',case,who='supervisor'));final=caseview(env,case)
 assert final['current_run']==original_run and final['current_run']['data']['result']['audit_result']=='MISMATCH'
 assert final['input']==before['input'];assert final['ticket']['data']['status']=='CLOSED'
 assert env[1]['finance'].get('/api/v2/records/'+charge['id']).json()['record']==charge
 assert final['closure'][-1]['data']['closure_type']=='EXTERNAL_CORRECTION_VERIFIED'
 assert final['closure'][-1]['data']['financial_approval']=='NOT_GRANTED'
 rows=list(csv.DictReader(io.StringIO(env[1]['finance'].get('/api/v2/export.csv').text.lstrip('\ufeff'))))
 assert len(rows)==1 and rows[0]['amount_ex_tax']=='20.00' and rows[0]['reported_correction_amount']=='18.00'
 assert rows[0]['audit_result']=='MISMATCH' and rows[0]['disposition_status']=='CLOSED'
 k=env[1]['finance'].get('/api/v2/state').json()['kpi'];assert k['audit_exceptions']==1 and k['human_confirmed']==1 and k['disposition_closed']==1
 assert call(env,'review_case',case,run_id=original_run['id'],decision='NEED_MORE_EVIDENCE').status_code==409

@pytest.mark.parametrize('field',['original_charge_id','base_input_id','quote_id','work_id','sho_id','operation_id','sku','charge_date'])
def test_wrong_business_field_rejected_no_writes(env,field):
 _,case=mismatch(env);case=approved(env,case);f=fields(env,case);f[field]='2026-09-12' if field=='charge_date' else 'OTHER-RECORD'
 before=fingerprint(env);r=call(env,'report_correction',case,**f)
 assert r.status_code==422 and fingerprint(env)==before

@pytest.mark.parametrize('field,value',[('fee_qty',None),('unit_price','NaN'),('amount_ex_tax','-1'),('fee_qty','1.5'),('document_ref','')])
def test_missing_invalid_fields_rejected(env,field,value):
 _,case=mismatch(env);case=approved(env,case);f=fields(env,case);f[field]=value
 assert call(env,'report_correction',case,**f).status_code==422

@pytest.mark.parametrize('fields_override',[{'amount_ex_tax':'17.00'},{'fee_qty':'100','amount_ex_tax':'20.00'},{'unit_price':'0.25','amount_ex_tax':'22.50'}])
def test_wrong_correction_runs_rules_and_blocks_closure(env,fields_override):
 _,case=mismatch(env);case=approved(env,case);case=ok(call(env,'report_correction',case,**{**fields(env,case),**fields_override}))
 case=ok(call(env,'verify_disposition',case));v=caseview(env,case)
 assert v['disposition']['current']['data']['status']=='VERIFICATION_FAILED'
 assert call(env,'close_disposition',case,who='supervisor').status_code==409
 case=ok(call(env,'return_disposition',case,who='supervisor'));assert case['data']['disposition_status']=='RETURNED'
 assert proposal(env,case)['data']['disposition_status']=='PROPOSED'

def test_all_findings_must_be_reviewed_and_missing_basis_cannot_be_fixed_by_guessing(env):
 _,case,t=flow(env,'90');assert call(env,'propose_disposition',getcase(env,case),treatment='EXTERNAL_CORRECTION',basis='合成依据足够长但并未复核').status_code==409
 _,case=imported_case(env)
 assert call(env,'propose_disposition',case,treatment='EXTERNAL_CORRECTION',basis='不能猜测缺失数量').status_code==409

def test_multiple_findings_partial_review_cannot_close(env):
 from test_cd import work
 # Native imported fee differs in both price and amount; do not mutate frozen fixtures.
 _,req,event=work(env)
 charge=ok(call(env,'import_charge',request_id=req['object_id'],work_id=event['object_id'],charge_id='MULTI-ERROR',fee_qty='100',unit_price='0.30',amount_ex_tax='40.00',charge_date='2026-09-11',source_document='SYNTHETIC-MULTI:row2'))
 case=ok(call(env,'audit_charge',charge));v=caseview(env,case);assert len(v['current_run']['data']['result']['findings'])>=2
 case=ok(call(env,'review_case',case,run_id=v['current_run']['id'],finding_code='0',decision='CONFIRMED_EXCEPTION'))
 assert call(env,'propose_disposition',case,treatment='EXTERNAL_CORRECTION',basis='只处理第一条不应关闭全案').status_code==409

@pytest.mark.parametrize('action,who',[('propose_disposition','warehouse'),('decide_disposition','finance'),('report_correction','warehouse'),('verify_disposition','warehouse'),('close_disposition','finance'),('close_disposition','warehouse')])
def test_role_rejected_before_command_processing(env,action,who):
 _,case=mismatch(env);before=fingerprint(env)
 assert call(env,action,case,who=who).status_code==403 and fingerprint(env)==before

@pytest.mark.parametrize('dimension',['tenant_id','organization_id','customer_id','warehouse_id'])
def test_scope_rejected_real_server_user(env,dimension):
 _,case=mismatch(env);client=env[1]['finance'];original=env[0].state.authenticate
 # Revoke the actual server-side trusted identity/grant, not a client-supplied scope.
 if dimension in ('tenant_id','organization_id'):
  for v in env[0].state.sessions.values():
   if v['user']['id']=='finance':v['user'][dimension]='DIFFERENT'
 else:
  db=c.connect(env[0].state.db_path);db.execute('DELETE FROM grants WHERE user_id=?',('finance',));db.execute('INSERT INTO grants VALUES(?,?,?)',('finance','OTHER-CUSTOMER' if dimension=='customer_id' else case['customer_id'],'OTHER-WAREHOUSE' if dimension=='warehouse_id' else case['warehouse_id']));db.close()
 before=fingerprint(env);r=call(env,'propose_disposition',case,treatment='HOLD',basis='跨范围访问必须被服务端拒绝')
 assert r.status_code==404 and fingerprint(env)==before

def test_stale_input_and_quote_block(env):
 ch,case=mismatch(env);case=approved(env,case)
 q=env[1]['finance'].get('/api/v2/records/'+ch['data']['quote_id']).json()['record'];ok(call(env,'disable_quote',q,who='supervisor'))
 assert caseview(env,case)['disposition']['stale']
 assert call(env,'report_correction',case,**fields(env,case)).status_code==409

def test_idempotent_concurrent_compare_and_swap(env):
 _,case=mismatch(env);key='same-treatment-request'
 f=dict(treatment='EXTERNAL_CORRECTION',basis='根据明确合成资料提出更正建议')
 a=call(env,'propose_disposition',case,key=key,**f);b=call(env,'propose_disposition',case,key=key,**f)
 assert a.status_code==200 and a.json()==b.json()
 assert call(env,'propose_disposition',case,key=key,**{**f,'basis':'内容变化必须被拒绝'}).status_code==409
 case=a.json()['record']
 with ThreadPoolExecutor(2) as pool:
  results=list(pool.map(lambda _:call(env,'decide_disposition',case,who='supervisor',decision='APPROVE'),range(2)))
 assert sorted(r.status_code for r in results)==[200,409]

def test_transaction_fault_after_business_writes_rolls_back(env,monkeypatch):
 _,case=mismatch(env);before=fingerprint(env)
 def fail(*args,**kwargs):raise RuntimeError('TEST_TRANSACTION_INTERRUPT')
 with monkeypatch.context() as ctx:
  ctx.setattr(c,'event',fail)
  with pytest.raises(RuntimeError):proposal(env,case)
 assert fingerprint(env)==before
 assert proposal(env,case)['data']['disposition_status']=='PROPOSED'

@pytest.mark.parametrize('treatment',['HOLD','TRANSFER'])
def test_defer_not_resolved_and_old_flow_can_resume(env,treatment):
 _,case=mismatch(env);case=approved(env,case,treatment)
 assert case['data']['disposition_status']=='DEFERRED'
 assert call(env,'close_disposition',case,who='supervisor').status_code==409
 v=caseview(env,case);assert not v['closure']
 assert call(env,'review_case',case,run_id=v['current_run']['id'],decision='NEED_MORE_EVIDENCE').status_code==200

def test_human_dismissal_keeps_original_findings(env):
 _,case=mismatch(env,'DISMISSED_EXCEPTION');case=approved(env,case,'DISMISS')
 case=ok(call(env,'verify_disposition',case));case=ok(call(env,'close_disposition',case,who='supervisor'));v=caseview(env,case)
 assert v['current_run']['data']['result']['audit_result']=='MISMATCH'
 assert v['closure'][-1]['data']['closure_type']=='EXCEPTION_DISMISSED_BY_HUMAN'

def test_supervisor_return_history_and_missing_execution(env):
 _,case=mismatch(env);case=proposal(env,case)
 case=ok(call(env,'decide_disposition',case,who='supervisor',decision='RETURN'))
 case=approved(env,case)
 assert call(env,'verify_disposition',case).status_code==409
 assert len([x for x in caseview(env,case)['disposition']['records'] if x['kind']=='disposition_decision'])==2

def test_legacy_parallel_path_and_immutability(env):
 _,case=mismatch(env);case=proposal(env,case);v=caseview(env,case)
 assert call(env,'review_case',case,run_id=v['current_run']['id'],decision='NEED_MORE_EVIDENCE').status_code==409
 t=v['ticket'];assert call(env,'close_ticket',t,who='supervisor').status_code==409
 db=c.connect(env[0].state.db_path)
 with pytest.raises(sqlite3.IntegrityError):db.execute("DELETE FROM records WHERE kind='disposition'")
 assert db.execute('PRAGMA foreign_key_check').fetchall()==[];db.close()

def test_statistics_do_not_call_missing_evidence_confirmed_error(env):
 _,case=imported_case(env);k=env[1]['finance'].get('/api/v2/state').json()['kpi']
 assert k['audit_exceptions']==0 and k['insufficient_evidence']==1 and k['human_confirmed']==0

def test_changed_input_without_upstream_change_still_expires_disposition(env):
 _,case=mismatch(env);case=approved(env,case)
 db=c.connect(env[0].state.db_path);db.execute('BEGIN IMMEDIATE')
 actor={'id':'finance','role':'FINANCE','tenant_id':case['tenant_id'],'organization_id':case['organization_id'],'reason':'离线故障注入：模拟新增输入尚待重新稽核'}
 inp=c.raw(db,case['data']['input_id']);new=c.add(db,actor,'input',inp['data'],case,{'previous':inp['id']},parent=inp)
 changed=audit.revise_case(db,actor,case,{'input_id':new['id']});db.commit();db.close()
 assert caseview(env,case)['disposition']['stale']
 assert call(env,'report_correction',changed,**fields(env,changed)).status_code==409

def test_duplicate_external_id_rolls_back_and_is_not_revenue(env):
 _,case=mismatch(env);case=approved(env,case)
 case=ok(call(env,'report_correction',case,**{**fields(env,case),'amount_ex_tax':'17.00'}))
 case=ok(call(env,'verify_disposition',case));case=ok(call(env,'return_disposition',case,who='supervisor'))
 case=approved(env,case);before=fingerprint(env)
 assert call(env,'report_correction',case,**fields(env,case)).status_code==409
 assert fingerprint(env)==before

def test_cross_case_ids_same_customer_are_rejected(env):
 _,case=mismatch(env);case=approved(env,case);snap=caseview(env,case)['input']['data']['snapshot']
 req=ok(call(env,'create_request',quote_id=snap['bindings']['quote'],sku='OTHER-SKU',requested_qty='100',service_day='2026-09-11'))
 req=ok(call(env,'submit_request',req));req=ok(call(env,'confirm_request',req,who='supervisor'))
 event=ok(call(env,'create_work',who='warehouse',request_id=req['object_id'],operation_id='OTHER-EVENT',sku='OTHER-SKU',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SYNTHETIC-OTHER-RECEIPT',attested=True))
 ch=ok(call(env,'import_charge',request_id=req['object_id'],work_id=event['object_id'],charge_id='OTHER-CASE',fee_qty='100',unit_price='0.25',amount_ex_tax='25.00',charge_date='2026-09-11',source_document='SYNTHETIC-OTHER:row2'))
 other=ok(call(env,'audit_charge',ch))
 f=fields(env,case);f['base_input_id']=other['data']['input_id']
 assert call(env,'report_correction',case,**f).status_code==422

def test_unattested_quantity_is_not_correction_basis(env):
 from test_cd import work
 _,req,event=work(env,'90',attested=False)
 ch=ok(call(env,'import_charge',request_id=req['object_id'],work_id=event['object_id'],charge_id='UNATTESTED',fee_qty='100',unit_price='0.20',amount_ex_tax='20.00',charge_date='2026-09-11',source_document='SYNTHETIC-UNATTESTED:row2'))
 case=ok(call(env,'audit_charge',ch));v=caseview(env,case)
 case=ok(call(env,'review_case',case,run_id=v['current_run']['id'],decision='CONFIRMED_EXCEPTION'))
 r=call(env,'propose_disposition',case,treatment='EXTERNAL_CORRECTION',basis='存在数字但没有经过模拟凭证核实')
 assert r.status_code==409 and r.json()['detail']=='INCOMPLETE_BILLING_BASIS'
