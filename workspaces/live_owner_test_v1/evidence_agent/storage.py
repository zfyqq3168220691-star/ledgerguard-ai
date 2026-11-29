import sqlite3,json,threading,uuid
from pathlib import Path
from fastapi import HTTPException
from app import core as c

class Store:
 def __init__(self,path):
  self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True);self.lock=threading.RLock()
  with self.connect() as d:
   d.executescript('''CREATE TABLE IF NOT EXISTS investigations(id TEXT PRIMARY KEY,owner TEXT NOT NULL,scope TEXT NOT NULL,request_id TEXT NOT NULL,created_at TEXT NOT NULL,payload TEXT NOT NULL,UNIQUE(owner,request_id));
CREATE TABLE IF NOT EXISTS entries(seq INTEGER PRIMARY KEY AUTOINCREMENT,investigation_id TEXT NOT NULL REFERENCES investigations(id),at TEXT NOT NULL,type TEXT NOT NULL,payload TEXT NOT NULL,previous_hash TEXT NOT NULL,hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence(id TEXT PRIMARY KEY,investigation_id TEXT NOT NULL REFERENCES investigations(id),payload TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS final_once ON entries(investigation_id,type) WHERE type='FINAL';''')
   for table in ('investigations','entries','evidence'):
    for verb in ('UPDATE','DELETE'):d.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_{verb} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'APPEND_ONLY_INVESTIGATION');END")
 def connect(self):
  d=sqlite3.connect(self.path,timeout=5);d.row_factory=sqlite3.Row;d.execute('PRAGMA foreign_keys=ON');return d
 def owner(self,u):return c.sha([u['tenant_id'],u['organization_id'],u['id']])
 def create(self,u,scope,question,target,task,request_id,mode):
  owner=self.owner(u)
  with self.lock,self.connect() as d:
   prior=d.execute('SELECT id,scope,payload FROM investigations WHERE owner=? AND request_id=?',(owner,request_id)).fetchone()
   if prior:
    if prior['scope']!=scope:raise HTTPException(409,'INVESTIGATION_SCOPE_CHANGED')
    if json.loads(prior['payload'])['question']!=question:raise HTTPException(409,'INVESTIGATION_IDEMPOTENCY_CONFLICT')
    return prior['id'],False
   if d.execute('SELECT count(*) FROM investigations WHERE owner=?',(owner,)).fetchone()[0]>=50:raise HTTPException(409,'INVESTIGATION_HISTORY_LIMIT')
   ident='INV-'+uuid.uuid4().hex;at=c.now();p={'question':question,'target':target,'task':task,'mode':mode}
   d.execute('INSERT INTO investigations VALUES(?,?,?,?,?,?)',(ident,owner,scope,request_id,at,c.canonical(p)))
  return ident,True
 def append(self,ident,kind,payload,evidence=()):
  with self.lock,self.connect() as d:
   d.execute('BEGIN IMMEDIATE')
   if d.execute("SELECT 1 FROM entries WHERE investigation_id=? AND type='FINAL'",(ident,)).fetchone():raise ValueError('INVESTIGATION_FINAL_IMMUTABLE')
   prev=d.execute('SELECT hash FROM entries WHERE investigation_id=? ORDER BY seq DESC LIMIT 1',(ident,)).fetchone();prev=prev[0] if prev else 'GENESIS';at=c.now();h=c.sha([ident,kind,payload,at,prev])
   d.execute('INSERT INTO entries(investigation_id,at,type,payload,previous_hash,hash) VALUES(?,?,?,?,?,?)',(ident,at,kind,c.canonical(payload),prev,h))
   for e in evidence:d.execute('INSERT INTO evidence VALUES(?,?,?)',(e['evidence_id'],ident,c.canonical(e)))
 def get(self,u,scope,ident):
  with self.connect() as d:
   r=d.execute('SELECT * FROM investigations WHERE id=? AND owner=? AND scope=?',(ident,self.owner(u),scope)).fetchone()
   if not r:raise HTTPException(404,'INVESTIGATION_NOT_ACCESSIBLE')
   steps=[{'seq':e['seq'],'at':e['at'],'type':e['type'],'data':json.loads(e['payload'])} for e in d.execute('SELECT * FROM entries WHERE investigation_id=? ORDER BY seq',(ident,))]
   return {'id':ident,'created_at':r['created_at'],**json.loads(r['payload']),'steps':steps,'evidence':[json.loads(e[0]) for e in d.execute('SELECT payload FROM evidence WHERE investigation_id=?',(ident,))],'report':next((e['data'] for e in steps if e['type']=='FINAL'),None),'state':'COMPLETED' if any(e['type']=='FINAL' for e in steps) else 'RUNNING'}
 def list(self,u,scope):
  with self.connect() as d:
   rows=d.execute('SELECT id,created_at,payload FROM investigations WHERE owner=? AND scope=? ORDER BY created_at DESC LIMIT 50',(self.owner(u),scope)).fetchall()
   return [{'id':r['id'],'created_at':r['created_at'],**json.loads(r['payload'])} for r in rows]
 def verify(self,ident):
  with self.connect() as d:
   prev='GENESIS';count=0
   for e in d.execute('SELECT * FROM entries WHERE investigation_id=? ORDER BY seq',(ident,)):
    if e['previous_hash']!=prev or e['hash']!=c.sha([ident,e['type'],json.loads(e['payload']),e['at'],prev]):return False
    prev=e['hash'];count+=1
   return count>0
