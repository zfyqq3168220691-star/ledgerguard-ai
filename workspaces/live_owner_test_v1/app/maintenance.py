"""Local operational evidence: consistent business backups and restore to NEW spaces only."""
from pathlib import Path
import sqlite3,json,hashlib,shutil,re
from fastapi import Request
from . import core as c,schemas as m

def fingerprint(path):
 with sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True) as db:
  db.execute('BEGIN');integrity=db.execute('PRAGMA integrity_check').fetchone()[0];result={}
  for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
   rows=db.execute('SELECT rowid,* FROM "'+name.replace('"','""')+'" ORDER BY rowid').fetchall()
   norm=lambda v:{'blob_sha256':hashlib.sha256(v).hexdigest(),'bytes':len(v)} if isinstance(v,bytes) else v
   result[name]={'rows':len(rows),'sha256':c.sha([[norm(v) for v in row] for row in rows])}
  schema=c.sha(db.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type,name").fetchall())
 return {'integrity':integrity,'tables':result,'schema_sha256':schema}
def backup(db,user,f,target):
 path=Path(db.execute('PRAGMA database_list').fetchone()[2]).resolve();folder=path.parent/'backups'/c.uid('BACKUP');folder.mkdir(parents=True,exist_ok=False);dest=folder/'business.db'
 try:
  with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as source,sqlite3.connect(dest) as out:source.backup(out)
  check=fingerprint(dest)
  if check['integrity']!='ok':c.fail('BACKUP_INTEGRITY_FAILED')
  digest=hashlib.sha256(dest.read_bytes()).hexdigest();manifest={'version':'case-workbench-stage3-v1','created_at':c.now(),'database_sha256':digest,'fingerprint':check,'scope':'BUSINESS_DB_AND_SYNTHETIC_ATTACHMENT_BYTES_ONLY','sessions':'EXCLUDED','model_keys':'EXCLUDED','shadow_experiments':'NOT_INCLUDED','retention':'LOCAL_SYNTHETIC_BACKUP_7_DAYS_OWNER_DISPOSAL_REQUIRED'}
  (folder/'manifest.json').write_bytes(json.dumps(manifest,ensure_ascii=False,indent=2).encode())
  return c.add(db,user,'backup_record',{'backup_id':folder.name,'database_sha256':digest,'manifest_sha256':hashlib.sha256((folder/'manifest.json').read_bytes()).hexdigest(),'created_at':manifest['created_at'],'scope':manifest['scope'],'recorded_for_database':path.name,'financial_approval':'NOT_GRANTED'},c.scoped(user))
 except BaseException:
  # Keep failed staging output for diagnosis; never delete another backup or DB.
  raise
def restore(backup_folder,target_folder):
 backup_folder=Path(backup_folder).resolve();target_folder=Path(target_folder).resolve();allowed=(c.ROOT.parents[1]/'outputs/live_owner_test_v1').resolve()
 if not backup_folder.is_relative_to(allowed) or not target_folder.is_relative_to(allowed/'runtime/sessions'):raise ValueError('ISOLATED_RESTORE_PATH_REQUIRED')
 if target_folder.exists():raise ValueError('RESTORE_NEVER_OVERWRITES_EXISTING_SPACE')
 manifest=json.loads((backup_folder/'manifest.json').read_bytes());source=backup_folder/'business.db'
 if manifest['version']!='case-workbench-stage3-v1' or hashlib.sha256(source.read_bytes()).hexdigest()!=manifest['database_sha256']:raise ValueError('BACKUP_HASH_MISMATCH')
 before=fingerprint(source)
 if before!=manifest['fingerprint'] or before['integrity']!='ok':raise ValueError('BACKUP_FINGERPRINT_MISMATCH')
 target_folder.mkdir(parents=True);dest=target_folder/'ledgerguard_2.db';shutil.copy2(source,dest);after=fingerprint(dest)
 if after!=before:raise ValueError('RESTORE_FINGERPRINT_MISMATCH')
 report={'backup_id':backup_folder.name,'target_database':str(dest),'integrity':after['integrity'],'fingerprint_matched':True,'tables':len(after['tables']),'row_count':sum(x['rows'] for x in after['tables'].values()),'restored_at':c.now(),'sessions_restored':False,'real_materials_enabled':False}
 (target_folder/'restore-receipt.json').write_bytes(json.dumps(report,ensure_ascii=False,indent=2).encode());return report
def install(app,path):
 @app.get('/api/v2/readiness')
 def readiness(request:Request):
  user=app.state.authenticate(request)['user']
  if user['role'] not in ('FINANCE','SUPERVISOR','ADMIN'):c.fail('ROLE_FORBIDDEN',403)
  return {'engineering':'SEE_VERSIONED_ACCEPTANCE_REPORT','prototype_business':'SYNTHETIC_ONLY','real_trial':'NO_GO','gates':[{'id':'business_expert_review','status':'NOT_VERIFIED'},{'id':'R03_R04','status':'UNRESOLVED_EXCLUDED_FROM_APPROVED_SCORING'},{'id':'participant_consent','status':'NOT_COLLECTED'},{'id':'owner_release','status':'NOT_AUTHORIZED'},{'id':'real_attachment_security','status':'NOT_AUTHORIZED'},{'id':'real_model_calls','status':'DISABLED'}],'reason':'技术准备不能代替专家审查、知情同意或负责人正式放行。'}
 @app.get('/api/v2/admin/operations')
 def status(request:Request):
  user=app.state.authenticate(request)['user']
  if user['role']!='ADMIN':c.fail('ROLE_FORBIDDEN',403)
  db=c.connect(path)
  try:
   integrity=db.execute('PRAGMA integrity_check').fetchone()[0];versions=db.execute('SELECT COUNT(*) FROM records').fetchone()[0];events=db.execute('SELECT COUNT(*) FROM events').fetchone()[0]
   backups=c.all_heads(db,user,'backup_record');attachments=c.all_heads(db,user,'attachment')
   for b in backups:
    folder=Path(path).parent/'backups'/b['data']['backup_id']
    b['available_in_this_space']=(folder/'business.db').is_file() and (folder/'manifest.json').is_file()
   expired=[r for r in attachments if r['data']['expires_at']<c.now() and r['data']['status']!='PURGED']
   return {'database_integrity':integrity,'immutable_versions':versions,'audit_events':events,'attachment_candidates':len(attachments),'expired_candidates':len(expired),'expired_items':[{'case_id':r['data']['case_object_id'],'filename':r['data']['filename'],'attachment_id':r['object_id']} for r in expired[:50]],'backup_records':backups[-20:],'backup_total':len(backups),'request_counters':dict(app.state.request_counters),'real_trial':'NO_GO','materials':'SYNTHETIC_TXT_CSV_ONLY','shadow_backup':'NOT_INCLUDED','scope':'LOCAL_PROTOTYPE_NOT_PRODUCTION_MONITORING'}
  finally:db.close()
