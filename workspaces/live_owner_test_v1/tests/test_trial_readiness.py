import pytest,base64,json,sqlite3,hashlib
from pathlib import Path
from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor
from test_ab import env,call,ok,ORIGIN
from test_f import imported_case,caseview
from test_disposition import fingerprint
from test_batch_operations import assign,fetch
from test_rate_period import generated,period,review,report
from app import core as c,maintenance

SECRET='Synthetic-private-B5!'
def login(env,name,password):
 cl=TestClient(env[0],base_url=ORIGIN);cl.headers.update({'Origin':ORIGIN,'X-LedgerGuard-Client':'41A'});r=cl.post('/api/v2/login',json={'username':name,'password':password});assert r.status_code==200,r.text;cl.headers['X-CSRF-Token']=r.json()['csrf'];env[1][name]=cl;return cl
def admin(env):return env[1].get('admin') or login(env,'admin','Admin-demo-B5!')
def account(env,name):
 return next(x['record'] for x in admin(env).get('/api/v2/admin/accounts').json()['items'] if x['record']['data']['user_id']==name)
def make(env,name='finance2',role='FINANCE',scope='DEMO-C1'):
 admin(env);return ok(call(env,'create_account',who='admin',username=name,role=role,password=SECRET,active=True,grants=[{'customer_id':scope,'warehouse_id':'WH-LA01'}]))
def change(env,a,**kw):return call(env,'change_account',a,who='admin',**{'role':a['data']['role'],'active':a['data']['active'],'grants':a['data']['grants'],**kw})
def upload(env,case,raw=b'SYNTHETIC evidence candidate only',filename='evidence.txt',parent=None,who='finance',key=None):
 return call(env,'upload_attachment',case,who=who,key=key,filename=filename,content_base64=base64.b64encode(raw).decode(),parent_attachment_id=parent['object_id'] if parent else None,synthetic_only_ack=True)
def current(env,r):return env[1]['finance'].get('/api/v2/records/'+r['object_id']).json()['record']

def test_new_account_least_scope_and_no_automatic_future_grant(env):
 a=make(env);cl=login(env,'finance2',SECRET);assert cl.get('/api/v2/state').json()['customer'][0]['object_id']=='DEMO-C1'
 other=ok(call(env,'create_customer',name='B5新合成客户'))
 assert cl.get('/api/v2/records/'+other['object_id']).status_code==404
 assert len(cl.get('/api/v2/state').json()['customer'])==1
 assert env[1]['finance'].get('/api/v2/records/'+a['object_id']).status_code==404

def test_disable_and_revoke_invalidate_existing_session(env):
 a=make(env);cl=login(env,'finance2',SECRET);ok(change(env,a,active=False));assert cl.get('/api/v2/me').status_code==401
 a=account(env,'finance2');a=ok(change(env,a,active=True));cl=login(env,'finance2',SECRET);ok(call(env,'revoke_account_sessions',a,who='admin'));assert cl.get('/api/v2/state').status_code==401
 assert env[0].state.session_count('finance2')==0

def test_role_scope_changes_and_password_reset_require_relogin(env):
 a=make(env);cl=login(env,'finance2',SECRET);a=ok(change(env,a,role='WAREHOUSE'));assert cl.get('/api/v2/me').status_code==401
 cl=login(env,'finance2',SECRET);assert call(env,'create_customer',who='finance2',name='不能创建客户').status_code==403
 a=ok(call(env,'reset_account_password',a,who='admin',password='New-synthetic-password-B5!'));assert cl.get('/api/v2/me').status_code==401
 r=cl.post('/api/v2/login',json={'username':'finance2','password':SECRET});assert r.status_code==401
 login(env,'finance2','New-synthetic-password-B5!')

def test_pending_work_requires_handoff_before_disabling_or_scope_removal(env):
 admin(env);_,case=imported_case(env);t=ok(call(env,'open_ticket',case));a=account(env,'warehouse');before=fingerprint(env)
 r=change(env,a,active=False);assert r.status_code==409 and r.json()['detail']['code']=='HANDOFF_REQUIRED' and fingerprint(env)==before
 ok(assign(env,[t]));a=ok(change(env,a,active=False));assert env[1]['warehouse'].get('/api/v2/me').status_code==401
 assert env[1]['finance'].get('/api/v2/records/'+t['object_id']).json()['record']['data']['assignee']=='warehouse2'

def test_invalid_target_roles_and_scopes_do_not_write(env):
 admin(env);before=fingerprint(env)
 assert call(env,'create_account',who='finance',username='bad_user',role='FINANCE',password=SECRET,grants=[{'customer_id':'DEMO-C1','warehouse_id':'WH-LA01'}]).status_code==403
 assert call(env,'create_account',who='admin',username='bad_user',role='ADMIN',password=SECRET,grants=[{'customer_id':'DEMO-C1','warehouse_id':'WH-LA01'}]).status_code==422
 assert call(env,'create_account',who='admin',username='bad_user',role='FINANCE',password=SECRET,grants=[{'customer_id':'DENIED-C2','warehouse_id':'WH-LA01'}]).status_code==404
 assert fingerprint(env)==before

def test_bootstrap_admin_protected_and_secrets_not_echoed(env):
 a=account(env,'admin');assert call(env,'revoke_account_sessions',a,who='admin').status_code==403
 r=call(env,'create_account',who='admin',username='test-secret',role='FINANCE',password=SECRET,grants=[{'customer_id':'DEMO-C1','warehouse_id':'WH-LA01'}]);assert r.status_code==200 and SECRET not in r.text
 listing=admin(env).get('/api/v2/admin/accounts');assert SECRET not in listing.text and 'password_hash' not in listing.text and 'salt' not in listing.text
 db=c.connect(env[0].state.db_path);text=' '.join(r[0] for r in db.execute('SELECT payload FROM events UNION ALL SELECT payload FROM records UNION ALL SELECT payload FROM receipts'));db.close();assert SECRET not in text

def test_account_idempotency_and_role_change_race_roll_back(env,monkeypatch):
 a=make(env);before=fingerprint(env);real=c.add
 def broken(db,user,kind,*args,**kw):
  if kind=='account':raise sqlite3.IntegrityError('fault')
  return real(db,user,kind,*args,**kw)
 monkeypatch.setattr(c,'add',broken);assert change(env,a,active=False).status_code==409 and fingerprint(env)==before
 monkeypatch.setattr(c,'add',real);assert account(env,'finance2')['data']['active']

def test_new_spaces_do_not_share_cookies_or_sessions(env,tmp_path):
 from app.main import create_app
 other=create_app(tmp_path/'other.db',ORIGIN,True);cl=TestClient(other,base_url=ORIGIN);cl.cookies.update(env[1]['finance'].cookies);assert cl.get('/api/v2/me').status_code==401
 # A different DB at the same host/origin uses a different cookie name.
 cl.headers.update({'Origin':ORIGIN,'X-LedgerGuard-Client':'41A'});r=cl.post('/api/v2/login',json={'username':'finance','password':'Finance-ledgerguard-local!'});assert r.status_code==200
 original_names=set(env[1]['finance'].cookies.keys());new_names={x.name for x in cl.cookies.jar if x.name not in original_names};assert len(new_names)==1

def test_attachment_upload_versions_download_audit_and_no_rule_changes(env):
 _,case=imported_case(env);before=caseview(env,case);a=ok(upload(env,case));b=ok(upload(env,case,b'SYNTHETIC new revision',parent=a));assert b['version']==2
 assert env[1]['finance'].get('/api/v2/attachment-download/'+a['id']).content==b'SYNTHETIC evidence candidate only'
 assert env[1]['finance'].get('/api/v2/attachment-download/'+b['id']).content==b'SYNTHETIC new revision'
 assert caseview(env,case)['current_run']==before['current_run'] and b['data']['authenticity']=='NOT_VERIFIED'
 db=c.connect(env[0].state.db_path);assert db.execute("SELECT count(*) FROM events WHERE json_extract(payload,'$.action')='DOWNLOAD_SYNTHETIC_ATTACHMENT'").fetchone()[0]==2;db.close()

@pytest.mark.parametrize('name,raw',[
 ('bad.exe',b'plain'),('../file.txt',b'plain'),('report.pdf.txt',b'plain'),('fake.txt',b'%PDF-1.5 fake'),('fake.txt',b'MZ executable'),('fake.txt',b'PK zip'),('bad.txt',b'bad\x00binary'),('bad.txt',b'\xff\xfe'),('bad.txt',b'<script>alert(1)</script>'),('bad.txt',b'EICAR-STANDARD-ANTIVIRUS-TEST-FILE'),('bad.csv',b'id,value\n1,=SUM(A1)\n'),('bad.csv',b'id,value\n1,@SUM(A1)\n'),('empty.txt',b'')])
def test_attachment_content_policy_rejects_unsafe_or_unhandled_files(env,name,raw):
 _,case=imported_case(env);before=fingerprint(env);r=upload(env,case,raw,name);assert r.status_code in (413,422) and fingerprint(env)==before

def test_attachment_limit_and_scope_warehouse_assignment(env):
 _,case=imported_case(env);assert upload(env,case,b'x'*(1024*1024+1)).status_code==413
 assert upload(env,case,who='warehouse').status_code==403
 t=ok(call(env,'open_ticket',case));case=current(env,case);a=ok(upload(env,case,who='warehouse'));assert env[1]['warehouse'].get('/api/v2/attachment-download/'+a['id']).status_code==200
 make(env,'warehouse3','WAREHOUSE');cl=login(env,'warehouse3',SECRET);assert cl.get('/api/v2/attachment-download/'+a['id']).status_code==404

def test_review_purge_keeps_metadata_and_blocks_old_bytes(env):
 admin(env);_,case=imported_case(env);a=ok(upload(env,case));old=a;a=ok(call(env,'review_attachment',a,decision='ARCHIVE_REFERENCE_ONLY',explanation='仅作为合成参考归档，不确认业务事实'))
 assert a['data']['status']=='REVIEWED_REFERENCE_ONLY';a=ok(call(env,'purge_attachment',a,who='admin'));assert a['data']['status']=='PURGED'
 assert env[1]['finance'].get('/api/v2/attachment-download/'+old['id']).status_code==410
 assert env[1]['finance'].get('/api/v2/records/'+old['id']).json()['record']==old
 assert call(env,'purge_attachment',a,who='finance').status_code==403

def test_candidate_attachment_blocks_preparation_until_reference_review(env):
 q,req,w,ch,case=generated(env);review(env,case);p=period(env);assert report(env,p)['status']=='READY_FOR_INTERNAL_REVIEW_PACK'
 a=ok(upload(env,current(env,case)));assert 'B5_ATTACHMENT_REVIEW_REQUIRED' in {b['code'] for b in report(env,p)['blockers']}
 ok(call(env,'review_attachment',a,decision='ARCHIVE_REFERENCE_ONLY',explanation='已整理候选附件，正式依据仍为原生字段'));assert report(env,p)['status']=='READY_FOR_INTERNAL_REVIEW_PACK'

def test_attachment_midwrite_failure_and_hash_mismatch_never_verified(env,monkeypatch):
 _,case=imported_case(env);before=fingerprint(env);real=c.event
 def broken(*a,**k):raise sqlite3.IntegrityError('injected')
 monkeypatch.setattr(c,'event',broken);assert upload(env,case).status_code==409 and fingerprint(env)==before;monkeypatch.setattr(c,'event',real)
 a=ok(upload(env,case));db=c.connect(env[0].state.db_path);db.execute('UPDATE attachment_bytes SET content=? WHERE record_id=?',(b'TAMPERED',a['id']));db.close();assert env[1]['finance'].get('/api/v2/attachment-download/'+a['id']).status_code==409

def test_creator_role_stays_historical_after_staff_role_change(env):
 from test_classified_evidence import req,material,submit,accept
 from app import classified_evidence as ce
 admin(env);_,case=imported_case(env);r=req(env,case);mat=material(env,case,r);r=submit(env,r,ce.refs_for(mat,'work'));r=ok(accept(env,r))
 a=account(env,'warehouse');ok(change(env,a,role='FINANCE'));assert c.creator_role(c.connect(env[0].state.db_path),mat)=='WAREHOUSE'
 assert call(env,'apply_quantity_evidence',r).status_code==200

def test_backup_contains_attachment_bytes_and_restore_into_new_space(env,monkeypatch):
 admin(env);_,case=imported_case(env);a=ok(upload(env,case));b=ok(call(env,'create_business_backup',who='admin'));folder=Path(env[0].state.db_path).parent/'backups'/b['data']['backup_id'];manifest=json.loads((folder/'manifest.json').read_bytes());assert manifest['sessions']=='EXCLUDED' and manifest['model_keys']=='EXCLUDED'
 # Copy the checked pack to the new batch's allowed scratch root, then restore.
 import shutil
 allowed=c.ROOT.parents[1]/'outputs/live_owner_test_v1';scratch=allowed/'restore-tests'/c.uid();shutil.copytree(folder,scratch)
 target=allowed/'runtime/sessions'/c.uid('restore-unit');result=maintenance.restore(scratch,target);assert result['fingerprint_matched']
 db=c.connect(target/'ledgerguard_2.db');assert db.execute('SELECT content FROM attachment_bytes WHERE record_id=?',(a['id'],)).fetchone()[0]==b'SYNTHETIC evidence candidate only';assert c.raw(db,case['data']['run_id']);db.close()
 with pytest.raises(ValueError):maintenance.restore(scratch,target)
 assert env[1]['warehouse'].get('/api/v2/admin/operations').status_code==403

def test_real_trial_readiness_never_auto_released(env):
 r=env[1]['finance'].get('/api/v2/readiness');assert r.status_code==200 and r.json()['real_trial']=='NO_GO'
 assert 'NOT_VERIFIED' in r.text and 'NOT_COLLECTED' in r.text

def test_new_cases_use_active_finance_and_filters_match_real_owner(env):
 make(env);a=account(env,'finance');ok(change(env,a,active=False));cl=login(env,'finance2',SECRET)
 ch=ok(call(env,'load_import_demo',who='finance2'));case=ok(call(env,'audit_charge',ch,who='finance2'))
 assert cl.get('/api/v2/my-work').json()['items'][0]['assignee']=='finance2'
 assert cl.get('/api/v2/lists/case?assignee=finance2').json()['total']==1

def test_scope_shrink_revokes_tokens_and_denies_removed_customer(env):
 admin(env);other=ok(call(env,'create_customer',name='范围变更用合成客户'));a=make(env)
 a=ok(change(env,a,grants=[{'customer_id':'DEMO-C1','warehouse_id':'WH-LA01'},{'customer_id':other['object_id'],'warehouse_id':'WH-LA01'}]));cl=login(env,'finance2',SECRET);assert cl.get('/api/v2/records/'+other['object_id']).status_code==200
 ok(change(env,a));assert cl.get('/api/v2/me').status_code==401
 a=account(env,'finance2');ok(change(env,a,grants=[{'customer_id':'DEMO-C1','warehouse_id':'WH-LA01'}]));cl=login(env,'finance2',SECRET);assert cl.get('/api/v2/records/'+other['object_id']).status_code==404

def test_large_valid_attachment_and_purge_fault_transaction(env,monkeypatch):
 admin(env);_,case=imported_case(env);raw=b'SYNTHETIC '+b'x'*100000;a=ok(upload(env,case,raw));assert env[1]['finance'].get('/api/v2/attachment-download/'+a['id']).content==raw
 real=c.add
 def broken(db,user,kind,*args,**kw):
  if kind=='attachment':raise sqlite3.IntegrityError('purge rollback')
  return real(db,user,kind,*args,**kw)
 monkeypatch.setattr(c,'add',broken);assert call(env,'purge_attachment',a,who='admin').status_code==409;monkeypatch.setattr(c,'add',real)
 assert env[1]['finance'].get('/api/v2/attachment-download/'+a['id']).content==raw

def test_write_transaction_rechecks_revoked_session(env,monkeypatch):
 make(env);cl=login(env,'finance2',SECRET);real=env[0].state.authenticate
 def injected(request,write=False):
  info=real(request,write)
  if write and info['user']['id']=='finance2':
   db=c.connect(env[0].state.db_path);db.execute("UPDATE account_security SET epoch=epoch+1 WHERE user_id='finance2'");db.close()
  return info
 monkeypatch.setattr(env[0].state,'authenticate',injected);r=call(env,'create_customer',who='finance2',name='会话失效不能写入');assert r.status_code==401
 assert len(env[1]['finance'].get('/api/v2/state').json()['customer'])==1

def test_tampered_backup_refused_without_overwriting_existing(env):
 admin(env);b=ok(call(env,'create_business_backup',who='admin'));folder=Path(env[0].state.db_path).parent/'backups'/b['data']['backup_id'];import shutil
 allowed=c.ROOT.parents[1]/'outputs/system_stabilization_stage6';scratch=allowed/'restore-tests'/c.uid();shutil.copytree(folder,scratch);(scratch/'business.db').write_bytes(b'corrupted')
 target=allowed/'runtime/sessions'/c.uid('reject-restore')
 with pytest.raises(ValueError):maintenance.restore(scratch,target)
 assert not target.exists()

def test_account_listing_current_grants_are_not_stale_historical_snapshot(env):
 admin(env);old=account(env,'finance');customer=ok(call(env,'create_customer',name='合成团队新增授权范围'))
 item=next(x for x in env[1]['admin'].get('/api/v2/admin/accounts').json()['items'] if x['record']['data']['user_id']=='finance')
 assert item['record']==old
 assert customer['object_id'] in {x['customer_id'] for x in item['effective_grants']}
 assert customer['object_id'] not in {x['customer_id'] for x in old['data']['grants']}
