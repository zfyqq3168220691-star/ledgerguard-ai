import base64,csv,io,copy,pytest,json,sqlite3
from fastapi.testclient import TestClient
from test_ab import env,call,ok,quote,ORIGIN
from test_f import imported_case,caseview
from test_disposition import fingerprint
from app import core as c,audit

def dataset(n=1,prefix='B3'):
 scope={'organization_id':'ORG-01','warehouse_id':'WH-LA01'}
 d={k:[] for k in ('service_orders','service_order_lines','rate_cards','wms_operations','fee_charges')}
 d['rate_cards']=[{**scope,'rate_id':prefix+'-RATE','fee_type_code':'RELABELING','unit':'PC','currency':'USD','unit_price':'0.20','effective_from':'2026-09-01','effective_to':'2026-09-30'}]
 for i in range(n):
  sho=f'{prefix}-SHO-{i}';op=f'{prefix}-OP-{i}';sku=f'{prefix}-SKU-{i}'
  d['service_orders'].append({**scope,'sho_id':sho,'fee_type_code':'RELABELING','status':'DONE','requested_at':'2026-09-11T09:00:00+00:00'})
  d['service_order_lines'].append({'line_id':f'{prefix}-L-{i}','sho_id':sho,'sku':sku,'sku_qty':'100','fee_qty':'100'})
  d['wms_operations'].append({**scope,'operation_id':op,'sho_id':sho,'sku':sku,'fee_type_code':'RELABELING','status':'DONE','completed_qty':'100','completed_at':'2026-09-11T10:00:00+00:00','note':'合成独立预期100件'})
  d['fee_charges'].append({**scope,'charge_id':f'{prefix}-FEE-{i}','sho_id':sho,'operation_id':op,'sku':sku,'fee_description':'合成贴标','fee_type_code':'RELABELING','fee_qty':'100','unit':'PC','unit_price':'0.20','amount_ex_tax':'20.00','currency':'USD','charge_date':'2026-09-11','is_invoiced':'false','note':'原始合成费用'})
 return d
def files(data):
 result=[]
 for k,rr in data.items():
  out=io.StringIO();w=csv.DictWriter(out,fieldnames=list(rr[0]) if rr else ['INVALID']);w.writeheader();w.writerows(rr)
  result.append({'filename':k+'.csv','content_base64':base64.b64encode(out.getvalue().encode('utf-8')).decode()})
 return result
def preview(env,q,data=None,**over):return call(env,'preview_import',quote_id=q['id'],period_start='2026-09-01',period_end='2026-09-30',files=files(data or dataset()),**over)
def committed(env,n=1,prefix='B3'):
 q=quote(env);p=ok(preview(env,q,dataset(n,prefix)));assert p['data']['status']=='PREVIEW_READY',p['data']['errors'];return q,p,ok(call(env,'commit_import',p))
def counts(db):return {x[0]:x[1] for x in db.execute('SELECT kind,count(*) FROM records GROUP BY kind')}
def fetch(env,ident):return env[1]['finance'].get('/api/v2/records/'+ident).json()['record']
def login2(env):
 cl=TestClient(env[0],base_url=ORIGIN);cl.headers.update({'Origin':ORIGIN,'X-LedgerGuard-Client':'41A'})
 r=cl.post('/api/v2/login',json={'username':'warehouse2','password':'Warehouse2-ledgerguard-local!'});assert r.status_code==200
 cl.headers['X-CSRF-Token']=r.json()['csrf'];env[1]['warehouse2']=cl
def assign(env,records,who='warehouse2',key=None):return call(env,'assign_work',key=key,items=[{'object_id':r['object_id'],'expected_version':r['version']} for r in records],assignee=who,due_at='2026-10-01T09:00:00+00:00')

def test_csv_import_native_audit_source_counts_and_original_bytes(env):
 q,p,b=committed(env);d=b['data'];assert d['counts']=={'total':5,'failed':0,'valid':5,'duplicate':0,'new_candidates':5,'accepted':5,'error_messages':0,'reused_source_records':0}
 fee=next(fetch(env,x) for x in d['native_ids'] if fetch(env,x)['kind']=='imported');case=ok(call(env,'audit_charge',fee));v=caseview(env,case)
 assert v['current_run']['data']['result']['audit_result']=='NO_ISSUE_FOUND'
 assert all(audit.verify_ref(v['input']['data']['snapshot'],x) for x in v['current_run']['data']['result']['evidence'])
 refs=[x for x in v['current_run']['data']['result']['evidence'] if x['source_type']=='fee_charges'];assert refs and all(x['file']=='fee_charges.csv' and x['row']==2 for x in refs)
 assert env[1]['finance'].get('/api/v2/imports/'+b['object_id']+'/files/0').content==base64.b64decode(files(dataset())[0]['content_base64'])
 req=next(fetch(env,x) for x in d['native_ids'] if fetch(env,x)['kind']=='request');assert call(env,'generate_draft',request_id=req['id']).status_code==409
 assert fee['data']['financial_approval']=='NOT_GRANTED' and p['data']['status']=='PREVIEW_READY'

def test_xlsx_import_supported(env):
 from openpyxl import Workbook
 data=dataset();book=Workbook();book.remove(book.active)
 for k,rr in data.items():
  sh=book.create_sheet(k);sh.append(list(rr[0]));[sh.append(list(r.values())) for r in rr]
 out=io.BytesIO();book.save(out);q=quote(env)
 p=ok(call(env,'preview_import',quote_id=q['id'],period_start='2026-09-01',period_end='2026-09-30',files=[{'filename':'five.xlsx','content_base64':base64.b64encode(out.getvalue()).decode()}]))
 assert p['data']['status']=='PREVIEW_READY';assert ok(call(env,'commit_import',p))['data']['counts']['accepted']==5

@pytest.mark.parametrize('change',['missing_column','invalid_type','cross_org','cross_warehouse','missing_relation','different_sku','multiple_events','quantity_allocation','unit','invoice','bad_rate','outside_date','conflicting_duplicate'])
def test_bad_batch_is_durable_but_never_business_partial_commit(env,change):
 d=dataset();q=quote(env)
 if change=='missing_column':del d['fee_charges'][0]['amount_ex_tax']
 elif change=='invalid_type':d['fee_charges'][0]['fee_qty']='oops'
 elif change=='cross_org':d['service_orders'][0]['organization_id']='DENIED'
 elif change=='cross_warehouse':d['fee_charges'][0]['warehouse_id']='DENIED'
 elif change=='missing_relation':d['fee_charges'][0]['operation_id']='NOT-EXISTS'
 elif change=='different_sku':d['fee_charges'][0]['sku']='OTHER'
 elif change=='multiple_events':d['wms_operations'].append({**d['wms_operations'][0],'operation_id':'SECOND'})
 elif change=='quantity_allocation':d['service_order_lines'][0]['fee_qty']='99'
 elif change=='unit':d['fee_charges'][0]['unit']='BOX'
 elif change=='invoice':d['fee_charges'][0]['is_invoiced']='true'
 elif change=='bad_rate':d['rate_cards'][0]['unit_price']='.30'
 elif change=='outside_date':d['fee_charges'][0]['charge_date']='2026-10-01'
 elif change=='conflicting_duplicate':d['fee_charges'].append({**d['fee_charges'][0],'amount_ex_tax':'21.00'})
 p=ok(preview(env,q,d));assert p['data']['status']=='REJECTED' and p['data']['errors']
 assert call(env,'commit_import',p).status_code==409
 assert env[1]['finance'].get('/api/v2/lists/imported').json()['total']==0
 co=p['data']['counts'];assert co['total']==co['valid']+co['failed'] and co['valid']==co['duplicate']+co['new_candidates']

def test_duplicates_in_batch_and_new_file_same_records_reused(env):
 q=quote(env);d=dataset();d['fee_charges'].append(copy.deepcopy(d['fee_charges'][0]));p=ok(preview(env,q,d));assert p['data']['counts']['duplicate']==1
 b=ok(call(env,'commit_import',p));assert b['data']['counts']['accepted']==5 and b['data']['counts']['duplicate']==1
 assert ok(preview(env,q,d))['id']==b['id']
 # Changed note in raw file is a conflict, not a new fee.
 dd=dataset();fs=files(dd);fs[0]['content_base64']=base64.b64encode(base64.b64decode(fs[0]['content_base64'])+b'\n').decode()
 p2=ok(call(env,'preview_import',quote_id=q['id'],period_start='2026-09-01',period_end='2026-09-30',files=fs));assert p2['data']['counts']['duplicate']==5
 b2=ok(call(env,'commit_import',p2));assert b2['data']['counts']['accepted']==0 and env[1]['finance'].get('/api/v2/lists/imported').json()['total']==1
 dd['fee_charges'][0]['amount_ex_tax']='22.00';assert ok(preview(env,q,dd))['data']['status']=='REJECTED'

def test_commit_rollback_failure_and_retry(env,monkeypatch):
 q=quote(env);p=ok(preview(env,q));before=fingerprint(env);real=c.add
 def fail(db,user,kind,*a,**kw):
  if kind=='imported':raise sqlite3.IntegrityError('injected')
  return real(db,user,kind,*a,**kw)
 monkeypatch.setattr(c,'add',fail);assert call(env,'commit_import',p).status_code==409;assert fingerprint(env)==before
 monkeypatch.setattr(c,'add',real);assert ok(call(env,'commit_import',p))['data']['counts']['accepted']==5

def test_missing_quantity_stays_missing_and_original_amount(env):
 q=quote(env);d=dataset();d['wms_operations'][0]['completed_qty']='';p=ok(preview(env,q,d));b=ok(call(env,'commit_import',p));fee=next(fetch(env,x) for x in b['data']['native_ids'] if fetch(env,x)['kind']=='imported');case=ok(call(env,'audit_charge',fee))
 assert caseview(env,case)['current_run']['data']['result']['audit_result']=='INSUFFICIENT_EVIDENCE' and fee['data']['amount_ex_tax']=='20.00'

def test_preview_commit_version_and_scope(env):
 q=quote(env);p=ok(preview(env,q));q=ok(call(env,'disable_quote',q,who='supervisor'))
 assert call(env,'commit_import',p).status_code==409
 assert env[1]['finance'].get('/api/v2/imports/DENIED-C2').status_code==404
 assert preview(env,q,who='warehouse').status_code==403

@pytest.mark.parametrize('bad',[[],[{'filename':'empty.csv','content_base64':''}],[{'filename':'../bad.csv','content_base64':'AA=='}],[{'filename':'bad.csv','content_base64':'not base64'}]])
def test_empty_or_invalid_file_blocks(env,bad):
 q=quote(env);r=call(env,'preview_import',quote_id=q['id'],period_start='2026-09-01',period_end='2026-09-30',files=bad)
 if r.status_code==200:assert r.json()['record']['data']['status']=='REJECTED'
 else:assert r.status_code in (422,413)

def test_pagination_snapshot_stability_filters_and_scope(env):
 q,p,b=committed(env,12);cl=env[1]['finance'];first=cl.get('/api/v2/lists/imported?limit=5').json();assert first['total']==12
 allids=[]
 for offset in (0,5,10):allids +=[r['object_id'] for r in cl.get(f"/api/v2/lists/imported?limit=5&offset={offset}&snapshot={first['snapshot']}").json()['items']]
 assert len(set(allids))==len(allids)==12
 assert cl.get('/api/v2/lists/imported?customer=DENIED-C2').json()['total']==0
 assert cl.get('/api/v2/lists/imported?warehouse=WH-DENIED').json()['total']==0
 assert cl.get('/api/v2/lists/imported?start=2026-10-01').json()['total']==0
 assert cl.get('/api/v2/lists/imported?q=B3-FEE-1').json()['total']==3
 # A revision after the snapshot must not remove/duplicate a row in the stable snapshot.
 db=c.connect(env[0].state.db_path);user=env[0].state.sessions[next(iter(env[0].state.sessions))]['user'];r=c.head(db,allids[0]);db.execute('BEGIN IMMEDIATE');c.add(db,user,'imported',{**r['data'],'note':'revision control'},r,parent=r);db.commit();db.close()
 again=cl.get(f"/api/v2/lists/imported?limit=50&snapshot={first['snapshot']}").json();assert {x['object_id'] for x in again['items']}==set(allids)

def test_handoff_changes_actual_submit_permission_inbox_and_history(env):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));login2(env);before=caseview(env,case)['current_run'];a=ok(assign(env,[t]));assert a['data']['count']==1
 new=fetch(env,t['object_id']);assert new['data']['assignee']=='warehouse2'
 v=caseview(env,case);op=v['input']['data']['snapshot']['data']['wms_operations'][0]
 fields=dict(work_id=v['input']['data']['snapshot']['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],document_ref='SYNTHETIC-RECEIPT',completed_qty='100')
 assert call(env,'submit_evidence',new,who='warehouse',**fields).status_code==403
 assert env[1]['warehouse'].get('/api/v2/my-work').json()['total']==0
 inbox=env[1]['warehouse2'].get('/api/v2/my-work').json();assert inbox['total']==1 and inbox['unread']==1 and inbox['items'][0]['overdue']
 n=inbox['notifications'][0];assert ok(call(env,'mark_notice_read',n,who='warehouse2'))['data']['read_at']
 ok(call(env,'submit_evidence',new,who='warehouse2',**fields));assert caseview(env,case)['current_run']==before
 assert fetch(env,t['id'])==t

@pytest.mark.parametrize('bad',['wrong_role','inactive','out_of_scope','stale','missing','warehouse_caller'])
def test_bulk_assignment_atomic_rejections(env,bad):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));login2(env);who='warehouse2';items=[{'object_id':t['object_id'],'expected_version':t['version']}]
 if bad=='wrong_role':who='finance'
 elif bad in ('inactive','out_of_scope'):
  db=c.connect(env[0].state.db_path);db.execute("UPDATE user_status SET active=0 WHERE user_id='warehouse2'") if bad=='inactive' else db.execute("DELETE FROM grants WHERE user_id='warehouse2'");db.close()
 elif bad=='stale':items[0]['expected_version']=999
 elif bad=='missing':items.append({'object_id':'NOT-EXISTS','expected_version':1})
 before=fingerprint(env);r=call(env,'assign_work',who='warehouse' if bad=='warehouse_caller' else 'finance',items=items,assignee=who,due_at='2026-10-01T09:00:00Z')
 assert r.status_code in (403,409) and fingerprint(env)==before and fetch(env,t['object_id'])==t

def test_handoff_idempotency_and_bulk_export(env):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));r=ok(assign(env,[t],key='idem-handoff-1'));assert ok(assign(env,[t],key='idem-handoff-1'))==r
 cl=env[1]['finance'];new=fetch(env,t['object_id']);body={'expected_version':0,'reason':'仅导出合成选定对象','fields':{'items':[{'object_id':new['object_id'],'expected_version':new['version']}]}}
 export=cl.post('/api/v2/operations/export',json=body);assert export.status_code==200 and 'NOT_GRANTED' in export.text and 'warehouse2' in export.text
 row=next(csv.DictReader(io.StringIO(export.text.lstrip('\ufeff'))));assert row['original_amount']=='20.00' and row['audit_result']=='INSUFFICIENT_EVIDENCE' and row['run_id']
 assert env[1]['warehouse'].post('/api/v2/operations/export',json=body).status_code==403
 body['fields']['items'][0]['expected_version']=1;assert cl.post('/api/v2/operations/export',json=body).status_code==409

def test_public_origin_and_inactive_session_block(env):
 cl=env[1]['finance'];assert cl.get('/api/v2/lists/case',headers={'X-Forwarded-Host':'evil'}).status_code==403
 assert cl.post('/api/v2/commands/preview_import/_',json={},headers={'Origin':'https://evil'}).status_code==403
 db=c.connect(env[0].state.db_path);db.execute("UPDATE user_status SET active=0 WHERE user_id='finance'");db.close();assert cl.get('/api/v2/catalog').status_code==401

def test_query_bounds_and_like_negative_control(env):
 cl=env[1]['finance'];assert cl.get('/api/v2/lists/case?limit=51').status_code==422
 assert cl.get('/api/v2/lists/case?start=not-date').status_code==422
 assert cl.get('/api/v2/lists/customer?q=%25').json()['total']==0
 assert cl.get('/api/v2/lists/customer?customer=DENIED-C2').json()['total']==0

def test_assignee_filter_and_private_notification(env):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));ok(assign(env,[t]));login2(env)
 cl=env[1]['finance'];assert cl.get('/api/v2/lists/ticket?assignee=warehouse2').json()['total']==1
 n=env[1]['warehouse2'].get('/api/v2/my-work').json()['notifications'][0]
 assert env[1]['warehouse'].get('/api/v2/records/'+n['id']).status_code==404
 assert call(env,'mark_notice_read',n,who='warehouse').status_code==404
 assert cl.get('/api/v2/lists/ticket?assignee=warehouse').json()['total']==0

def test_typed_handoff_preserves_old_material_and_new_author_permission(env):
 from test_classified_evidence import req,material,submit,accept
 from app import classified_evidence as ce
 _,case=imported_case(env);r=req(env,case);mat=material(env,case,r);ok(assign(env,[r]));r=fetch(env,r['object_id']);login2(env)
 assert call(env,'submit_typed_evidence',r,who='warehouse',refs=ce.refs_for(mat,'work'),explanation='旧责任人不能继续提交').status_code==403
 r=submit(env,r,ce.refs_for(mat,'work'),'warehouse2');r=ok(accept(env,r));assert r['data']['status']=='ACCEPTED_FOR_REVIEW'
 assert fetch(env,mat['id'])==mat

def test_concurrent_commits_deduplicate_and_do_not_partially_write(env):
 from concurrent.futures import ThreadPoolExecutor
 q=quote(env);p=ok(preview(env,q))
 with ThreadPoolExecutor(2) as pool:rr=list(pool.map(lambda _:call(env,'commit_import',p),range(2)))
 assert sorted(x.status_code for x in rr)==[200,409]
 assert env[1]['finance'].get('/api/v2/lists/imported').json()['total']==1

def test_bad_timezone_and_fee_limit_no_business_writes(env):
 q=quote(env);assert preview(env,q,timezone='Not/AZone').status_code==422
 assert preview(env,q,dataset(1001)).status_code==413
 assert env[1]['finance'].get('/api/v2/lists/imported').json()['total']==0

def test_handoff_midwrite_failure_rolls_back_queue_and_notice(env,monkeypatch):
 _,case=imported_case(env);t=ok(call(env,'open_ticket',case));before=fingerprint(env);real=c.add
 def fail(db,user,kind,*a,**kw):
  if kind=='notification':raise sqlite3.IntegrityError('fault injection')
  return real(db,user,kind,*a,**kw)
 monkeypatch.setattr(c,'add',fail);assert assign(env,[t]).status_code==409;assert fingerprint(env)==before
 assert env[1]['warehouse'].get('/api/v2/my-work').json()['total']==1 and env[1]['finance'].get('/api/v2/my-work?mine=false').json()['items'][0]['assignee']=='warehouse'

def test_assignee_filter_follows_stage_not_original_warehouse_field(env):
 from test_f import flow
 _,case,t=flow(env);cl=env[1]['finance']
 assert cl.get('/api/v2/lists/ticket?assignee=finance').json()['total']==1
 assert cl.get('/api/v2/lists/ticket?assignee=warehouse').json()['total']==0
 assert cl.get('/api/v2/lists/case?assignee=finance').json()['total']==1
 v=caseview(env,case);ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))
 assert cl.get('/api/v2/lists/ticket?assignee=supervisor').json()['total']==1

def test_closed_disposition_case_not_pending_work(env):
 from app import operations
 _,case=imported_case(env);db=c.connect(env[0].state.db_path);user={'id':'finance','role':'FINANCE','tenant_id':'DEMO-TENANT','organization_id':'ORG-01'}
 db.execute('BEGIN IMMEDIATE');new=c.add(db,user,'case',{**case['data'],'disposition_status':'CLOSED'},case,parent=case);operations.sync_index(db,user,new);db.commit();db.close()
 assert env[1]['finance'].get('/api/v2/my-work').json()['total']==0
