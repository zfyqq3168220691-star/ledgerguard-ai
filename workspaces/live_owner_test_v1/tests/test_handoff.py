"""Synthetic protocol expectations fixed before implementation; no external network."""
import base64,csv,io,json,copy,zipfile,sqlite3
import pytest
from test_ab import env,call,ok
from test_rate_period import generated,review,read
from test_coverage import scope,run,view,import_fee
from test_cd import work
from test_f import imported_case
from test_disposition import approved,fields as correction_fields
from app import core as c,handoff

def normal(env):
 q,req,w,ch,case=generated(env);case=review(env,case);return q,req,w,ch,case
def prepare(env,sources=None,**changes):
 if sources is None:sources=[(normal(env)[-1],'VERIFIED_RESULT')]
 fields=dict(customer_id='DEMO-C1',warehouse_id='WH-LA01',period_start='2026-09-01',period_end='2026-09-30',recipient_identifier='SIM-FINANCE',items=[{'source_id':r['object_id'],'expected_version':r['version'],'purpose':p} for r,p in sources]);fields.update(changes)
 return ok(call(env,'prepare_handoff',**fields))
def package(env,prep=None,parent=None):return ok(call(env,'create_handoff_package',preparation_id=(prep or prepare(env))['id'],parent_package_id=parent['object_id'] if parent else None,expected_parent_version=parent['version'] if parent else 0))
def packview(env,p):
 r=env[1]['finance'].get('/api/v2/handoff/packages/'+p['id']);assert r.status_code==200,r.text;return r.json()
def simulated(env,p,mode='ACCEPT_ALL'):
 r=env[1]['finance'].get('/api/v2/handoff/packages/'+p['id']+'/simulated-receipt.json?mode='+mode);assert r.status_code==200,r.text;return r.json()
def receive(env,p,doc):return ok(call(env,'import_handoff_receipt',p,filename='synthetic-receipt.json',content_base64=base64.b64encode(json.dumps(doc,ensure_ascii=False).encode()).decode()))
def formal(env):
 with c.connect(env[0].state.db_path) as db:return c.sha([tuple(r) for r in db.execute("SELECT id,payload FROM records WHERE kind NOT LIKE 'handoff_%' AND kind NOT IN ('responsibility','notification','assignment_batch') ORDER BY id")])
def coverage_sources(env,n=1):
 q,req,w=work(env)
 for i in range(1,n):
  r=ok(call(env,'create_request',quote_id=q['id'],sku='SKU-'+str(i),requested_qty='100',service_day='2026-09-11'));r=ok(call(env,'submit_request',r));r=ok(call(env,'confirm_request',r,who='supervisor'))
  ok(call(env,'create_work',who='warehouse',request_id=r['id'],operation_id='COV-MORE-'+str(i),sku='SKU-'+str(i),status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SYNTHETIC-COVERAGE',attested=True))
 result=run(env);found=view(env,result)['findings'];reviewed=[]
 for finding in found:reviewed.append(ok(call(env,'review_coverage',finding,run_id=result['id'],decision='NEEDS_VERIFICATION',conclusion='本次限定快照无对应费用，待核实，不确认损失')))
 return q,req,w,result,reviewed

def test_normal_prepare_zip_hashes_sources_and_distinct_export_receipt(env):
 prep=prepare(env);assert prep['data']['status']=='READY_FOR_HANDOFF';p=package(env,prep);v=packview(env,p)
 assert v['generation_status']=='GENERATED' and v['export_status']=='NOT_EXPORTED' and v['receipt_status']=='NOT_REPORTED'
 response=env[1]['finance'].get('/api/v2/handoff/packages/'+p['id']+'/download.zip');assert response.status_code==200
 assert handoff.sha_bytes(response.content)==p['data']['zip_sha256']
 with zipfile.ZipFile(io.BytesIO(response.content)) as z:
  assert set(z.namelist())=={'manifest.json','handoff_records.csv','source_references.csv','field_mapping.csv','README.txt'}
  m=json.loads(z.read('manifest.json'));assert m['package_id']==p['object_id'] and m['total_records']==1
  assert all(handoff.sha_bytes(z.read(name))==digest for name,digest in m['files'].items())
  rows=list(csv.DictReader(io.StringIO(z.read('handoff_records.csv').decode('utf-8-sig'))));assert rows[0]['amount_original']=='20.00' and rows[0]['handoff_action_type']=='VERIFIED_RESULT'
  refs=list(csv.DictReader(io.StringIO(z.read('source_references.csv').decode('utf-8-sig'))));assert refs and any(x['field']=='completed_qty' for x in refs)
 assert packview(env,p)['export_status']=='SERVER_EXPORT_RECORDED' and packview(env,p)['receipt_status']=='NOT_REPORTED'
 before=formal(env);receipt=receive(env,p,simulated(env,p));assert receipt['data']['verification_result']=='VALIDATED_SIMULATED_DECLARATION'
 assert packview(env,p)['receipt_status']=='ALL_REPORTED_RECEIVED' and packview(env,p)['execution_reported_count']==0 and formal(env)==before

def test_unreviewed_normal_result_needs_review(env):
 q,req,w,ch,case=generated(env);prep=prepare(env,[(case,'VERIFIED_RESULT')]);assert prep['data']['status']=='NEEDS_REVIEW'
 assert call(env,'create_handoff_package',preparation_id=prep['id']).status_code==409

def test_missing_quantity_request_is_legal_without_closure(env):
 ch,case=imported_case(env);prep=prepare(env,[(case,'REQUEST_EVIDENCE')],recipient_identifier='SIM-WMS');assert prep['data']['status']=='READY_FOR_HANDOFF'
 p=package(env,prep);before=formal(env);receive(env,p,simulated(env,p,'RESUBMIT'));v=packview(env,p)
 assert v['receipt_status']=='REPORTED_REJECTED_OR_RESUBMIT' and formal(env)==before
 queue=env[1]['warehouse'].get('/api/v2/my-work').json();assert any(x['record']['kind']=='handoff_item' and x['required_role']=='WAREHOUSE' for x in queue['items'])
 item=v['items'][0];assert env[1]['warehouse'].get('/api/v2/records/'+item['object_id']).status_code==200
 assert env[1]['warehouse'].get('/api/v2/handoff/packages/'+p['id']).status_code==403
 assert env[1]['warehouse'].get('/api/v2/records/'+p['id']).status_code==404

def test_no_charge_coverage_handoff_has_no_fabricated_amount(env):
 _,_,_,_,sources=coverage_sources(env);p=package(env,prepare(env,[(sources[0],'REQUEST_INVESTIGATION')]))
 row=packview(env,p)['items'][0]['data']['row'];assert row['charge_id'] is None and row['amount_original'] is None and row['amount_corrected_if_reported'] is None
 receive(env,p,simulated(env,p));assert row['coverage_finding_id'] and packview(env,p)['receipt_status']=='ALL_REPORTED_RECEIVED'
 assert env[1]['finance'].get('/api/v2/state').json()['draft']==[]

def test_partial_three_items_and_remaining_subset_version(env):
 _,_,_,_,sources=coverage_sources(env,3);prep=prepare(env,[(r,'REQUEST_INVESTIGATION') for r in sources]);p=package(env,prep);receive(env,p,simulated(env,p,'PARTIAL'));v=packview(env,p)
 assert v['receipt_status']=='PARTIALLY_REPORTED_RECEIVED' and [x['data']['receipt_status'] for x in v['items']]==['REPORTED_RECEIVED','REJECTED','PENDING']
 rejected=[x for x in v['items'] if x['data']['receipt_status']!='REPORTED_RECEIVED'];selection=[(read(env,x['data']['source_object_id']),'REQUEST_INVESTIGATION') for x in rejected]
 new=package(env,prepare(env,selection),p);assert new['version']==2 and len(new['data']['item_ids'])==2
 assert not packview(env,p)['current'] and packview(env,new)['receipt_status']=='NOT_REPORTED'
 old_receipt=receive(env,new,simulated(env,p,'ACCEPT_ALL'));assert old_receipt['data']['verification_result']=='OLD_VERSION_RECORDED_NOT_APPLIED'
 assert packview(env,new)['receipt_status']=='NOT_REPORTED'

@pytest.mark.parametrize('mode,code',[('BAD_HASH','PACKAGE_CONTENT_HASH_MISMATCH'),('WRONG_RECIPIENT','RECIPIENT_MISMATCH')])
def test_invalid_receipt_cannot_change_state(env,mode,code):
 p=package(env);before=formal(env);r=receive(env,p,simulated(env,p,mode));assert r['kind']=='handoff_validation' and r['data']['reason_code']==code
 assert packview(env,p)['receipt_status']=='NOT_REPORTED' and formal(env)==before

@pytest.mark.parametrize('field,value,code',[('package_id','OTHER','PACKAGE_ID_MISMATCH'),('package_version',99,'PACKAGE_VERSION_NOT_FOUND'),('handoff_item_id','OTHER','ITEM_ID_NOT_IN_PACKAGE')])
def test_wrong_package_version_or_item_is_rejected(env,field,value,code):
 p=package(env);d=simulated(env,p)
 if field=='handoff_item_id':d['items'][0][field]=value
 else:d[field]=value
 assert receive(env,p,d)['data']['reason_code']==code
 assert packview(env,p)['receipt_status']=='NOT_REPORTED'

def test_duplicate_and_conflicting_receipt_events(env):
 p=package(env);d=simulated(env,p);first=receive(env,p,d);assert receive(env,p,d)==first
 conflict=copy.deepcopy(d);conflict['items'][0]['receipt_status']='REJECTED';assert receive(env,p,conflict)['data']['reason_code']=='CONFLICTING_RECEIPT_ID'
 fresh=simulated(env,p,'REJECT_ALL');fresh['items'][0]['previous_receipt_id']=None;assert receive(env,p,fresh)['data']['reason_code']=='CONFLICTING_ITEM_RECEIPT_REQUIRES_PREVIOUS'
 newer=receive(env,p,simulated(env,p,'REJECT_ALL'));assert newer['kind']=='handoff_receipt' and packview(env,p)['items'][0]['data']['receipt_status']=='REJECTED'

def test_source_change_stales_preparation_old_package_and_receipt(env):
 q,req,w,ch,case=normal(env);prep=prepare(env,[(case,'VERIFIED_RESULT')]);p=package(env,prep);old=simulated(env,p)
 case=read(env,case['object_id']);review(env,case)
 assert not packview(env,p)['current'] and call(env,'create_handoff_package',preparation_id=prep['id']).status_code==409
 new=package(env,prepare(env,[(read(env,case['object_id']),'VERIFIED_RESULT')]),p)
 assert new['version']==2 and receive(env,new,old)['data']['verification_result']=='OLD_VERSION_RECORDED_NOT_APPLIED'
 assert packview(env,new)['receipt_status']=='NOT_REPORTED'
 assert env[1]['finance'].get('/api/v2/handoff/packages/'+p['id']+'/download.zip').headers['X-Handoff-Historical']=='true'

def test_same_snapshot_same_intent_reuses_original_package(env):
 prep=prepare(env);p=package(env,prep);assert package(env,prep)==p
 source=read(env,prep['data']['items'][0]['source_object_id']);newprep=prepare(env,[(source,'VERIFIED_RESULT')]);assert newprep['data']['snapshot_hash']==prep['data']['snapshot_hash'] and package(env,newprep)==p

def test_verified_correction_has_two_amount_columns_and_guarded_execution(env):
 q,req,w=work(env);ch=import_fee(env,req,w,amount='21.00');case=ok(call(env,'audit_charge',ch));case=ok(call(env,'review_case',case,run_id=case['data']['run_id'],decision='CONFIRMED_EXCEPTION'));case=approved(env,case)
 data={**correction_fields(env,case),'fee_qty':'100','amount_ex_tax':'20.00'};case=ok(call(env,'report_correction',case,**data));case=ok(call(env,'verify_disposition',case));p=package(env,prepare(env,[(case,'VERIFIED_RESULT')]))
 row=packview(env,p)['items'][0]['data']['row'];assert row['amount_original']=='21.00' and row['amount_corrected_if_reported']=='20.00' and 'total_amount' not in row
 before=formal(env);receive(env,p,simulated(env,p,'EXECUTE_CORRECTION'));assert packview(env,p)['execution_reported_count']==1 and formal(env)==before
 assert read(env,ch['id'])['data']['amount_ex_tax']=='21.00'

def test_execution_claim_without_verified_refs_denied(env):
 p=package(env);d=simulated(env,p);d['items'][0]['declared_execution_status']='REPORTED_EXECUTED'
 assert receive(env,p,d)['data']['reason_code']=='EXECUTION_REFERENCE_NOT_VERIFIABLE' and packview(env,p)['execution_reported_count']==0

@pytest.mark.parametrize('bad',[b'not json',b'{"receipt_id":"a","receipt_id":"b"}',b'{"role":"SUPERVISOR"}',b'<script>test</script>',b'\xff\xfe'])
def test_malformed_receipt_files_are_logged_not_applied(env,bad):
 p=package(env);r=ok(call(env,'import_handoff_receipt',p,filename='receipt.json',content_base64=base64.b64encode(bad).decode()));assert r['kind']=='handoff_validation' and packview(env,p)['receipt_status']=='NOT_REPORTED'

@pytest.mark.parametrize('text',['=1+1','+CMD','-1+2','@SUM(A1)',' \t=1','\n=1','\ufeff=1'])
def test_csv_safe_representation_keeps_original(text):
 result=handoff.csv_bytes(['x'],[{'x':text}]);actual=list(csv.DictReader(io.StringIO(result.decode('utf-8-sig'))))[0]['x'];assert actual=="'"+text

def test_roles_cross_scope_and_filename_paths(env):
 p=package(env);doc=simulated(env,p)
 assert call(env,'prepare_handoff',who='warehouse',customer_id='DEMO-C1',warehouse_id='WH-LA01',period_start='2026-09-01',period_end='2026-09-30',recipient_identifier='SIM-WMS',items=[]).status_code==403
 assert call(env,'import_handoff_receipt',p,who='supervisor',filename='r.json',content_base64=base64.b64encode(json.dumps(doc).encode()).decode()).status_code==403
 assert call(env,'import_handoff_receipt',p,filename='../r.json',content_base64='e30=').status_code==422
 assert env[1]['warehouse'].get('/api/v2/handoff/packages/'+p['id']+'/download.zip').status_code==403
 source=p['data']['preparation_id'];assert env[1]['warehouse'].get('/api/v2/records/'+source).status_code==404

def test_package_failure_rolls_back_items_and_artifact(env,monkeypatch):
 prep=prepare(env);original=c.add
 with c.connect(env[0].state.db_path) as db:before=db.execute('SELECT COUNT(*) FROM records').fetchone()[0]
 def fail(db,user,kind,*args,**kwargs):
  if kind=='handoff_item':raise RuntimeError('isolated fault')
  return original(db,user,kind,*args,**kwargs)
 monkeypatch.setattr(c,'add',fail)
 with pytest.raises(RuntimeError):package(env,prep)
 with c.connect(env[0].state.db_path) as db:assert db.execute('SELECT COUNT(*) FROM records').fetchone()[0]==before

def test_wrong_purpose_and_missing_case_closure_stay_blocked(env):
 q,req,w,ch,case=normal(env)
 assert prepare(env,[(case,'REQUEST_EVIDENCE')])['data']['status']=='BLOCKED'
 assert prepare(env,[(case,'NO_FURTHER_ACTION')])['data']['status']=='NEEDS_REVIEW'

def test_b3_original_files_and_import_batch_reachable_from_package(env):
 from test_batch_operations import committed,fetch
 _,_,batch=committed(env)
 charge=next(fetch(env,x) for x in batch['data']['native_ids'] if fetch(env,x)['kind']=='imported')
 case=review(env,ok(call(env,'audit_charge',charge)));prep=prepare(env,[(case,'VERIFIED_RESULT')]);p=package(env,prep)
 frozen=prep['data']['items'][0]['snapshot']['records'];assert any(r['id']==batch['id'] for r in frozen)
 refs=packview(env,p)['items'][0]['data']['references'];assert any(r.get('file')=='fee_charges.csv' and r.get('row')==2 for r in refs)
 before=formal(env);receive(env,p,simulated(env,p));assert formal(env)==before

@pytest.mark.parametrize('field,value',[('customer_id','DEMO-C2'),('warehouse_id','WH-OTHER')])
def test_prepare_cannot_mix_explicit_scope(env,field,value):
 source=normal(env)[-1];r=call(env,'prepare_handoff',**{**dict(customer_id='DEMO-C1',warehouse_id='WH-LA01',period_start='2026-09-01',period_end='2026-09-30',recipient_identifier='SIM-WMS',items=[dict(source_id=source['object_id'],expected_version=source['version'],purpose='VERIFIED_RESULT')]),field:value})
 assert r.status_code in (404,422)

def test_cross_customer_receipt_and_unauthorized_customer_user(env):
 p=package(env);other=ok(call(env,'create_customer',name='实际存在的隔离阴性客户'))
 q=ok(call(env,'create_quote',customer_id=other['id'],unit_price='0.20',valid_from='2026-09-01',valid_to='2026-09-30'));q=ok(call(env,'activate_quote',q,who='supervisor',demo_policy_ack=True))
 req=ok(call(env,'create_request',quote_id=q['id'],sku='SECOND',requested_qty='100',service_day='2026-09-11'));req=ok(call(env,'submit_request',req));req=ok(call(env,'confirm_request',req,who='supervisor'))
 w=ok(call(env,'create_work',who='warehouse',request_id=req['id'],operation_id='HO-SECOND',sku='SECOND',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SYNTHETIC-SECOND',attested=True));ch=ok(call(env,'generate_draft',request_id=req['object_id']));case=review(env,ok(call(env,'audit_charge',ch)))
 p2=package(env,prepare(env,[(case,'VERIFIED_RESULT')],customer_id=other['object_id']))
 assert receive(env,p,simulated(env,p2))['data']['reason_code']=='PACKAGE_ID_MISMATCH'
 with c.connect(env[0].state.db_path) as db:db.execute('DELETE FROM grants WHERE user_id=? AND customer_id=?',('finance',other['object_id']));db.commit()
 assert env[1]['finance'].get('/api/v2/handoff/packages/'+p2['id']).status_code==404
 assert env[1]['finance'].get('/api/v2/handoff/packages/'+p2['id']+'/download.zip').status_code==404
 assert all(x['customer_id']!=other['object_id'] for x in env[1]['finance'].get('/api/v2/handoff').json()['packages'])

def test_read_only_period_dimension_preserves_period_assessment(env):
 _,_,_,_,case=normal(env);p=package(env,prepare(env,[(case,'VERIFIED_RESULT')]));period=ok(call(env,'create_period',customer_id='DEMO-C1',period_start='2026-09-01',period_end='2026-09-30'))
 before=formal(env);response=env[1]['finance'].get('/api/v2/handoff/periods/'+period['object_id']);assert response.status_code==200
 assert response.json()['handoffs'][0]['record']['id']==p['id'] and formal(env)==before
 assert response.json()['policy']=='READ_ONLY_SEPARATE_DIMENSION_NO_NEW_PREPARATION_BLOCK'

def test_receipt_fault_rolls_back_receipt_and_items(env,monkeypatch):
 p=package(env);doc=simulated(env,p);original=c.add
 with c.connect(env[0].state.db_path) as db:before=db.execute('SELECT COUNT(*) FROM records').fetchone()[0]
 def fail(db,user,kind,*args,**kwargs):
  if kind=='handoff_item':raise RuntimeError('receipt transaction fault')
  return original(db,user,kind,*args,**kwargs)
 monkeypatch.setattr(c,'add',fail)
 with pytest.raises(RuntimeError):receive(env,p,doc)
 with c.connect(env[0].state.db_path) as db:assert db.execute('SELECT COUNT(*) FROM records').fetchone()[0]==before
 assert packview(env,p)['receipt_status']=='NOT_REPORTED'

def test_query_failure_never_saves_fake_ready(env,monkeypatch):
 case=normal(env)[-1]
 with c.connect(env[0].state.db_path) as db:before=db.execute("SELECT count(*) FROM records WHERE kind='handoff_preparation'").fetchone()[0]
 monkeypatch.setattr(handoff,'capture',lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError('isolated query fault')))
 with pytest.raises(sqlite3.OperationalError):prepare(env,[(case,'VERIFIED_RESULT')])
 with c.connect(env[0].state.db_path) as db:assert db.execute("SELECT count(*) FROM records WHERE kind='handoff_preparation'").fetchone()[0]==before

def test_accepted_unchanged_item_not_in_resubmission_subset(env):
 *_,sources=coverage_sources(env,3);p=package(env,prepare(env,[(r,'REQUEST_INVESTIGATION') for r in sources]));receive(env,p,simulated(env,p,'PARTIAL'))
 prep=prepare(env,[(sources[0],'REQUEST_INVESTIGATION'),(sources[1],'REQUEST_INVESTIGATION')])
 assert call(env,'create_handoff_package',preparation_id=prep['id'],parent_package_id=p['object_id'],expected_parent_version=p['version']).json()['detail']=='RESUBMIT_ACCEPTED_ITEM_NOT_ALLOWED'

def test_stale_coverage_new_finding_for_same_work_can_be_next_version(env):
 q,req,w,r,sources=coverage_sources(env);p=package(env,prepare(env,[(sources[0],'REQUEST_INVESTIGATION')]))
 # New source statement creates a different finding identity for the same real work.
 r2=run(env);f=view(env,r2)['findings'][0];f=ok(call(env,'review_coverage',f,run_id=r2['id'],decision='NEEDS_VERIFICATION',conclusion='重核查同一作业，仍需核对是否有未同步记录'))
 newer=package(env,prepare(env,[(f,'REQUEST_INVESTIGATION')]),p);assert newer['version']==2
 assert packview(env,newer)['items'][0]['data']['extra']['work_object_id']==w['object_id']

def test_previous_date_and_extra_fields_are_rejected(env):
 p=package(env);doc=simulated(env,p);doc['receipt_time']='2000-01-01T00:00:00Z';assert receive(env,p,doc)['data']['reason_code']=='RECEIPT_TIME_PRECEDES_PACKAGE'
 doc=simulated(env,p);doc['role']='SUPERVISOR';assert receive(env,p,doc)['data']['reason_code']=='INVALID_RECEIPT_FILE'

def test_handoff_assignment_reuses_queue_and_restricts_other_warehouse(env):
 from test_batch_operations import login2
 login2(env);_,case=imported_case(env);p=package(env,prepare(env,[(case,'REQUEST_EVIDENCE')]));receive(env,p,simulated(env,p,'RESUBMIT'));item=packview(env,p)['items'][0]
 assignees=env[1]['finance'].get('/api/v2/assignees/'+item['object_id']);assert assignees.status_code==200 and {x['id'] for x in assignees.json()['people']}=={'warehouse','warehouse2'}
 ok(call(env,'assign_work',items=[{'object_id':item['object_id'],'expected_version':item['version']}],assignee='warehouse2',due_at='2026-11-03T10:00:00Z'))
 assert env[1]['warehouse'].get('/api/v2/records/'+item['object_id']).status_code==404
 assert env[1]['warehouse2'].get('/api/v2/records/'+item['object_id']).status_code==200
 assert any(x['record']['object_id']==item['object_id'] for x in env[1]['warehouse2'].get('/api/v2/my-work').json()['items'])
 assert not any(x['record']['object_id']==item['object_id'] for x in env[1]['warehouse'].get('/api/v2/my-work?mine=false').json()['items'])

def test_maximum_decoded_receipt_is_not_blocked_by_base64_http_envelope(env):
 p=package(env);doc=simulated(env,p);blob=json.dumps(doc).encode().ljust(65536,b' ');assert len(blob)==65536
 before=formal(env);r=ok(call(env,'import_handoff_receipt',p,filename='limit.json',content_base64=base64.b64encode(blob).decode()))
 assert r['kind']=='handoff_receipt' and r['data']['source_file_hash']==handoff.sha_bytes(blob) and formal(env)==before
 too_big=blob+b' ';r=ok(call(env,'import_handoff_receipt',p,filename='limit.json',content_base64=base64.b64encode(too_big).decode()));assert r['kind']=='handoff_validation' and r['data']['reason_code']=='INVALID_RECEIPT_FILE'

def test_invalid_file_hash_means_decoded_file_bytes_not_transport_string(env):
 p=package(env);blob=b'invalid-json';r=ok(call(env,'import_handoff_receipt',p,filename='invalid.json',content_base64=base64.b64encode(blob).decode()))
 assert r['data']['source_file_hash']==handoff.sha_bytes(blob) and r['data']['encoded_content_sha256'] is None
 r=ok(call(env,'import_handoff_receipt',p,filename='invalid.json',content_base64='%%%'))
 assert r['data']['source_file_hash'] is None and r['data']['encoded_content_sha256']==handoff.sha_bytes(b'%%%')
