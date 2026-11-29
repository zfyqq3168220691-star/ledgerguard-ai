"""Unified immutable records, scoped edges and transactional aggregate heads."""
import hashlib,json,secrets,sqlite3
from datetime import datetime,timezone
from pathlib import Path
from fastapi import HTTPException

ROOT=Path(__file__).resolve().parents[1]
def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(v):return hashlib.sha256(canonical(v).encode()).hexdigest()
def uid(prefix='V'):return prefix+'-'+secrets.token_hex(8)
def now():return datetime.now(timezone.utc).isoformat()
def fail(code,status=409):raise HTTPException(status,detail=code)
def connect(path):
 c=sqlite3.connect(path,timeout=15,isolation_level=None);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
def unpack(row):return json.loads(row['payload']) if row else None
def raw(db,ident):return unpack(db.execute('SELECT payload FROM records WHERE id=?',(ident,)).fetchone())
def head(db,object_id):
 h=db.execute('SELECT current_id FROM heads WHERE object_id=?',(object_id,)).fetchone()
 return raw(db,h[0]) if h else None
def creator_role(db,record):
 if record.get('created_role'):return record['created_role']
 row=db.execute("SELECT json_extract(payload,'$.role') FROM events WHERE json_extract(payload,'$.record_id')=? ORDER BY seq LIMIT 1",(record['id'],)).fetchone()
 return row[0] if row else None
def permitted(db,user,record):
 if record['tenant_id']!=user['tenant_id'] or record['organization_id']!=user['organization_id'] or not db.execute('SELECT 1 FROM grants WHERE user_id=? AND customer_id=? AND warehouse_id=?',(user['id'],record['customer_id'],record['warehouse_id'])).fetchone():return False
 if record['kind'].startswith('handoff_'):
  from .handoff import allowed_record
  if not allowed_record(db,user,record):return False
 if record['kind'].startswith('coverage_') and user['role'] not in ('FINANCE','SUPERVISOR','ADMIN'):return False
 if record['kind']=='account' and user['role']!='ADMIN':return False
 if record['kind']=='attachment':
  from .attachments import allowed
  if not allowed(db,user,record):return False
 if record['kind']=='notification' and record['data']['recipient']!=user['id']:return False
 return record['tenant_id']==user['tenant_id'] and record['organization_id']==user['organization_id'] and bool(db.execute('SELECT 1 FROM grants WHERE user_id=? AND customer_id=? AND warehouse_id=?',(user['id'],record['customer_id'],record['warehouse_id'])).fetchone())
def get(db,user,ident,kind=None,current=False):
 r=head(db,ident) if current else raw(db,ident)
 if not r or not permitted(db,user,r):fail('RESOURCE_NOT_ACCESSIBLE',404)
 if kind and r['kind'] not in (kind if isinstance(kind,(list,tuple)) else (kind,)):fail('WRONG_RESOURCE_KIND',422)
 return r
def all_heads(db,user,kind=None):
 where='r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id)'
 args=[user['tenant_id'],user['organization_id'],user['id']]
 if kind:where+=' AND r.kind=?';args.append(kind)
 rows=db.execute('SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE '+where+' ORDER BY r.rowid',args).fetchall()
 return [r for row in rows if permitted(db,user,r:=unpack(row))]
def scoped(actor,customer_id='DEMO-C1',warehouse_id='WH-LA01'):
 return dict(tenant_id=actor['tenant_id'],organization_id=actor['organization_id'],customer_id=customer_id,warehouse_id=warehouse_id)
def add(db,actor,kind,data,scope,refs=None,parent=None,object_id=None):
 ident=uid(kind.upper());object_id=object_id or (parent['object_id'] if parent else uid(kind.upper()+'-OBJ'))
 if parent and head(db,parent['object_id'])['id']!=parent['id']:fail('STALE_VERSION')
 number=parent['version']+1 if parent else 1
 r=dict(id=ident,object_id=object_id,kind=kind,version=number,parent_id=parent['id'] if parent else None,
        **{k:scope[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')},data=data,created_by=actor['id'],created_role=actor['role'],created_at=now(),reason=actor.get('reason','初始化明确标记的合成业务对象'))
 r['sha256']=sha(r)
 db.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?)',(ident,object_id,kind,number,r['tenant_id'],r['organization_id'],r['customer_id'],r['warehouse_id'],r['parent_id'],canonical(r)))
 if parent:
  n=db.execute('UPDATE heads SET current_id=? WHERE object_id=? AND current_id=?',(ident,object_id,parent['id'])).rowcount
  if n!=1:fail('STALE_VERSION')
 else:db.execute('INSERT INTO heads VALUES(?,?)',(object_id,ident))
 for rel,target in (refs or {}).items():
  target=db.execute('SELECT id,tenant_id,organization_id,customer_id,warehouse_id FROM records WHERE id=?',(target,)).fetchone()
  if not target or any(target[k]!=r[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')):fail('CROSS_SCOPE_REFERENCE',422)
  db.execute('INSERT INTO edges VALUES(?,?,?)',(ident,target['id'],rel))
 return r
def event(db,user,action,reason,record,details=None):
 previous=db.execute('SELECT payload FROM events ORDER BY seq DESC LIMIT 1').fetchone()
 data=dict(id=uid('EV'),actor_id=user['id'],role=user['role'],at=now(),action=action,reason=reason,object_id=record['object_id'],record_id=record['id'],version=record['version'],scope={k:record[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')},details=details or {},previous_hash=json.loads(previous[0])['hash'] if previous else 'GENESIS')
 data['hash']=sha(data);db.execute('INSERT INTO events(payload) VALUES(?)',(canonical(data),))
def init(path):
 Path(path).parent.mkdir(parents=True,exist_ok=True);db=connect(path);db.execute('BEGIN IMMEDIATE')
 try:
  db.executescript('''
  CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,role TEXT NOT NULL,tenant_id TEXT NOT NULL,organization_id TEXT NOT NULL,salt TEXT NOT NULL,password_hash TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS grants(user_id TEXT REFERENCES users(id),customer_id TEXT,warehouse_id TEXT,PRIMARY KEY(user_id,customer_id,warehouse_id));
  CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,object_id TEXT NOT NULL,kind TEXT NOT NULL,version INTEGER NOT NULL,tenant_id TEXT NOT NULL,organization_id TEXT NOT NULL,customer_id TEXT NOT NULL,warehouse_id TEXT NOT NULL,parent_id TEXT REFERENCES records(id),payload TEXT NOT NULL CHECK(json_valid(payload)),UNIQUE(object_id,version));
  CREATE TABLE IF NOT EXISTS heads(object_id TEXT PRIMARY KEY,current_id TEXT NOT NULL UNIQUE REFERENCES records(id));
  CREATE TABLE IF NOT EXISTS edges(source_id TEXT REFERENCES records(id),target_id TEXT REFERENCES records(id),relation TEXT NOT NULL,PRIMARY KEY(source_id,relation));
  CREATE TABLE IF NOT EXISTS business_keys(namespace TEXT,key TEXT,object_id TEXT REFERENCES heads(object_id),PRIMARY KEY(namespace,key));
  CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,payload TEXT NOT NULL CHECK(json_valid(payload)));
  CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)));
  CREATE INDEX IF NOT EXISTS records_scope ON records(tenant_id,organization_id,customer_id,warehouse_id,kind);
  ''')
  for table in ('records','edges','business_keys','events','receipts'):
   for verb in ('UPDATE','DELETE'):
    db.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{verb} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'IMMUTABLE_RECORD'); END")
  db.execute('BEGIN IMMEDIATE')
  if not db.execute('SELECT 1 FROM users LIMIT 1').fetchone():
   for name,role,password in [('finance','FINANCE','Finance-ledgerguard-local!'),('warehouse','WAREHOUSE','Warehouse-ledgerguard-local!'),('supervisor','SUPERVISOR','Supervisor-ledgerguard-local!')]:
    salt=secrets.token_hex(16);ph=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),310000).hex()
    db.execute('INSERT INTO users VALUES(?,?,?,?,?,?)',(name,role,'DEMO-TENANT','ORG-01',salt,ph))
    db.execute('INSERT INTO grants VALUES(?,?,?)',(name,'DEMO-C1','WH-LA01'))
   system={'id':'SYSTEM-SEED','role':'SYSTEM','tenant_id':'DEMO-TENANT','organization_id':'ORG-01'}
   c=add(db,system,'customer',{'name':'合成客户一','status':'ACTIVE'},scoped(system),object_id='DEMO-C1')
   event(db,system,'SEED_CUSTOMER','明确标记合成资料，仅本地原型',c)
   # Real, existing negative controls; no ordinary user grant.
   add(db,system,'customer',{'name':'跨客户阴性对照','status':'ACTIVE'},scoped(system,'DENIED-C2'),object_id='DENIED-C2')
   add(db,system,'customer',{'name':'跨仓库阴性对照','status':'ACTIVE'},scoped(system,'DENIED-C3','WH-DENIED'),object_id='DENIED-C3')
  db.commit()
 except BaseException:db.rollback();raise
 finally:db.close()
