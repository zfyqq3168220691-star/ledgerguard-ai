import json,sqlite3
from pathlib import Path
from fastapi import HTTPException
from app import core as c
class Store:
 def __init__(self,path):
  self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
  with sqlite3.connect(self.path) as d:d.execute('CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,owner TEXT NOT NULL,scope TEXT NOT NULL,request_key TEXT NOT NULL,fingerprint TEXT NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(owner,request_key))')
 def owner(self,user):return c.sha([user['tenant_id'],user['organization_id'],user['id'],user['role']])
 def cached(self,user,scope,key,fingerprint):
  with sqlite3.connect(self.path) as db:r=db.execute('SELECT scope,fingerprint,payload FROM tasks WHERE owner=? AND request_key=?',(self.owner(user),key)).fetchone()
  if not r:return None
  if r[0]!=scope:raise HTTPException(404,'TASK_SCOPE_CHANGED')
  if r[1]!=fingerprint:raise HTTPException(409,'TASK_IDEMPOTENCY_CONFLICT')
  return json.loads(r[2])
 def add(self,user,scope,key,fingerprint,report):
  with sqlite3.connect(self.path) as d:d.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?,?)',(report['task_id'],self.owner(user),scope,key,fingerprint,c.canonical(report),c.now()))
 def get(self,user,scope,ident):
  with sqlite3.connect(self.path) as d:r=d.execute('SELECT scope,payload FROM tasks WHERE id=? AND owner=?',(ident,self.owner(user))).fetchone()
  if not r or r[0]!=scope:raise HTTPException(404,'TASK_NOT_ACCESSIBLE_CURRENT_SCOPE')
  return json.loads(r[1])
 def list(self,user,scope):
  with sqlite3.connect(self.path) as d:rows=d.execute('SELECT payload FROM tasks WHERE owner=? AND scope=? ORDER BY created_at DESC LIMIT 50',(self.owner(user),scope)).fetchall()
  return [json.loads(r[0]) for r in rows]
