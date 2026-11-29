"""Local synthetic identities. Administration is separate from financial decisions."""
import hashlib,secrets,json
from typing import Literal
from pydantic import Field
from fastapi import Request
from . import core as c,schemas as m,operations

ROLE=Literal['FINANCE','WAREHOUSE','SUPERVISOR']
class Grant(m.Strict):
 customer_id:str=Field(max_length=100)
 warehouse_id:str=Field(max_length=100)
class Create(m.Strict):
 username:str=Field(pattern=r'^[a-z][a-z0-9_-]{2,39}$')
 role:ROLE
 password:str=Field(min_length=12,max_length=128)
 active:bool=True
 grants:list[Grant]=Field(min_length=1,max_length=20)
class Change(m.Strict):
 role:ROLE
 active:bool
 grants:list[Grant]=Field(min_length=1,max_length=20)
class Password(m.Strict):password:str=Field(min_length=12,max_length=128)
def init(path):
 db=c.connect(path);db.execute('BEGIN IMMEDIATE')
 try:
  db.execute('CREATE TABLE IF NOT EXISTS account_security(user_id TEXT PRIMARY KEY REFERENCES users(id),epoch INTEGER NOT NULL DEFAULT 0,bootstrap INTEGER NOT NULL DEFAULT 0)')
  db.execute('INSERT OR IGNORE INTO account_security SELECT id,0,1 FROM users')
  if not db.execute("SELECT 1 FROM users WHERE id='admin'").fetchone():
   salt=secrets.token_hex(16);pw=hashlib.pbkdf2_hmac('sha256',b'Admin-demo-B5!',bytes.fromhex(salt),310000).hex()
   db.execute('INSERT INTO users VALUES(?,?,?,?,?,?)',('admin','ADMIN','DEMO-TENANT','ORG-01',salt,pw));db.execute("INSERT INTO user_status VALUES('admin',1)");db.execute("INSERT INTO account_security VALUES('admin',0,1)");db.execute("INSERT INTO grants SELECT 'admin',customer_id,warehouse_id FROM grants WHERE user_id='supervisor'")
  actor={'id':'SYSTEM-SEED','role':'SYSTEM','tenant_id':'DEMO-TENANT','organization_id':'ORG-01','reason':'初始化本地合成身份管理，不创建真实用户'}
  for row in db.execute('SELECT id FROM users').fetchall():
   if not account_for(db,row[0]):
    # Immutable account metadata records bootstrap identity/time/reason. Keep
    # the existing business event chain unchanged; human admin commands append
    # their own events through the unified transaction handler.
    record(db,actor,row[0])
  db.commit()
 except BaseException:db.rollback();raise
 finally:db.close()
def account_for(db,ident):
 row=db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind='account' AND json_extract(r.payload,'$.data.user_id')=?",(ident,)).fetchone();return c.unpack(row)
def epoch(db,ident):
 r=db.execute('SELECT epoch FROM account_security WHERE user_id=?',(ident,)).fetchone();return r[0] if r else -1
def validate_session(db,info):
 user=info['user'];r=db.execute('SELECT role FROM users WHERE id=?',(user['id'],)).fetchone()
 if not r or r[0]!=user['role'] or not operations.active(db,user['id']) or epoch(db,user['id'])!=info.get('epoch'):c.fail('SESSION_REVOKED',401)
def record(db,actor,ident,parent=None):
 row=db.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone();grants=[{'customer_id':r[0],'warehouse_id':r[1]} for r in db.execute('SELECT customer_id,warehouse_id FROM grants WHERE user_id=? ORDER BY customer_id,warehouse_id',(ident,))]
 scope={**c.scoped(actor),'tenant_id':row['tenant_id'],'organization_id':row['organization_id']}
 return c.add(db,actor,'account',{'user_id':ident,'role':row['role'],'active':operations.active(db,ident),'grants':grants,'security_epoch':epoch(db,ident),'local_synthetic_only':True},scope,parent=parent)
def check_grants(db,actor,grants):
 values=[(g.customer_id,g.warehouse_id) for g in grants]
 if len(set(values))!=len(values):c.fail('DUPLICATE_GRANT',422)
 for customer,warehouse in values:
  r=c.get(db,actor,customer,'customer',current=True)
  if r['warehouse_id']!=warehouse:c.fail('GRANT_SCOPE_MISMATCH',422)
 return values
def create(db,actor,f,target):
 values=check_grants(db,actor,f.grants)
 if db.execute('SELECT 1 FROM users WHERE id=?',(f.username,)).fetchone():c.fail('ACCOUNT_ALREADY_EXISTS')
 salt=secrets.token_hex(16);ph=hashlib.pbkdf2_hmac('sha256',f.password.encode(),bytes.fromhex(salt),310000).hex()
 db.execute('INSERT INTO users VALUES(?,?,?,?,?,?)',(f.username,f.role,actor['tenant_id'],actor['organization_id'],salt,ph));db.execute('INSERT INTO user_status VALUES(?,?)',(f.username,int(f.active)));db.execute('INSERT INTO account_security VALUES(?,0,0)',(f.username,))
 db.executemany('INSERT INTO grants VALUES(?,?,?)',[(f.username,*x) for x in values]);return record(db,actor,f.username)
def require_not_admin(target):
 if target['data']['role']=='ADMIN':c.fail('BOOTSTRAP_ADMIN_PROTECTED',403)
def change(db,actor,f,target):
 require_not_admin(target);values=check_grants(db,actor,f.grants);d=target['data'];ident=d['user_id']
 pending=[dict(r) for r in db.execute('SELECT object_id,customer_id,warehouse_id FROM work_queue WHERE assignee=? AND pending=1',(ident,))]
 blocked=[r['object_id'] for r in pending if not f.active or f.role!=d['role'] or (r['customer_id'],r['warehouse_id']) not in values]
 if blocked:c.fail({'code':'HANDOFF_REQUIRED','pending_count':len(blocked),'object_ids':blocked[:50]})
 db.execute('UPDATE users SET role=? WHERE id=?',(f.role,ident));db.execute('UPDATE user_status SET active=? WHERE user_id=?',(int(f.active),ident));db.execute('DELETE FROM grants WHERE user_id=?',(ident,));db.executemany('INSERT INTO grants VALUES(?,?,?)',[(ident,*x) for x in values]);db.execute('UPDATE account_security SET epoch=epoch+1 WHERE user_id=?',(ident,))
 return record(db,actor,ident,target)
def revoke(db,actor,f,target):
 require_not_admin(target);db.execute('UPDATE account_security SET epoch=epoch+1 WHERE user_id=?',(target['data']['user_id'],));return record(db,actor,target['data']['user_id'],target)
def reset_password(db,actor,f,target):
 require_not_admin(target);salt=secrets.token_hex(16);ph=hashlib.pbkdf2_hmac('sha256',f.password.encode(),bytes.fromhex(salt),310000).hex();db.execute('UPDATE users SET salt=?,password_hash=? WHERE id=?',(salt,ph,target['data']['user_id']));return revoke(db,actor,m.Empty(),target)
def install(app,path):
 @app.get('/api/v2/admin/accounts')
 def listing(request:Request):
  user=app.state.authenticate(request)['user']
  if user['role']!='ADMIN':c.fail('ROLE_FORBIDDEN',403)
  db=c.connect(path)
  try:
   rows=c.all_heads(db,user,'account');result=[]
   for r in rows:
    d=r['data'];pending=[x[0] for x in db.execute('SELECT object_id FROM work_queue WHERE assignee=? AND pending=1 ORDER BY object_id',(d['user_id'],))]
    # Customer creation can grant the original synthetic team additional scope.
    # Show current server grants separately; never rewrite the historical snapshot.
    effective=[{'customer_id':x[0],'warehouse_id':x[1]} for x in db.execute('SELECT customer_id,warehouse_id FROM grants WHERE user_id=? ORDER BY customer_id,warehouse_id',(d['user_id'],))]
    result.append({'record':r,'effective_grants':effective,'pending_count':len(pending),'pending_object_ids':pending[:50],'session_count':app.state.session_count(d['user_id'])})
   return {'items':result,'scope_options':[{'customer_id':r['customer_id'],'warehouse_id':r['warehouse_id'],'name':r['data']['name']} for r in c.all_heads(db,user,'customer')],'real_user_enrollment':'NOT_AUTHORIZED'}
  finally:db.close()
