"""Account-owned local conversation storage, independent from business records."""
import sqlite3,json,uuid,time,threading
from pathlib import Path
from fastapi import HTTPException
from app import core as c

class History:
 def __init__(self,path):
  self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True);self.lock=threading.RLock()
  with self.connect() as d:d.executescript('''CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY,owner TEXT NOT NULL,scope_hash TEXT NOT NULL,title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1);CREATE INDEX IF NOT EXISTS thread_owner ON threads(owner,updated_at);CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT,thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,turn_id TEXT NOT NULL,role TEXT NOT NULL,payload TEXT NOT NULL,at TEXT NOT NULL);CREATE UNIQUE INDEX IF NOT EXISTS turn_roles ON messages(thread_id,turn_id,role);CREATE TABLE IF NOT EXISTS tool_log(seq INTEGER PRIMARY KEY,at TEXT NOT NULL,payload TEXT NOT NULL);''')
 def connect(self):
  d=sqlite3.connect(self.path,timeout=5);d.row_factory=sqlite3.Row;d.execute('PRAGMA foreign_keys=ON');return d
 def owner(self,user):return c.sha([user['tenant_id'],user['organization_id'],user['id']])
 def list(self,user,scope_hash):
  with self.connect() as d:return [dict(r) for r in d.execute('SELECT id,title,created_at,updated_at,version FROM threads WHERE owner=? AND scope_hash=? ORDER BY updated_at DESC LIMIT 50',(self.owner(user),scope_hash))]
 def create(self,user,scope_hash):
  ident='CHAT-'+uuid.uuid4().hex;at=c.now()
  with self.lock,self.connect() as d:
   if d.execute('SELECT count(*) FROM threads WHERE owner=?',(self.owner(user),)).fetchone()[0]>=50:raise HTTPException(409,'CHAT_LIMIT_DELETE_OLD_CONVERSATIONS')
   d.execute('INSERT INTO threads VALUES(?,?,?,?,?,?,1)',(ident,self.owner(user),scope_hash,'新对话',at,at))
  return {'id':ident,'title':'新对话','version':1}
 def get(self,user,scope_hash,ident):
  with self.connect() as d:
   t=d.execute('SELECT * FROM threads WHERE id=? AND owner=? AND scope_hash=?',(ident,self.owner(user),scope_hash)).fetchone()
   if not t:raise HTTPException(404,'CHAT_NOT_ACCESSIBLE')
   return {'id':t['id'],'title':t['title'],'version':t['version'],'messages':[{'id':r['id'],'turn_id':r['turn_id'],'role':r['role'],**json.loads(r['payload']),'saved_at':r['at']} for r in d.execute('SELECT * FROM messages WHERE thread_id=? ORDER BY id',(ident,))]}
 def rename(self,user,scope_hash,ident,title,expected_version):
  self.get(user,scope_hash,ident)
  with self.connect() as d:
   n=d.execute('UPDATE threads SET title=?,version=version+1 WHERE id=? AND owner=? AND scope_hash=? AND version=?',(title,ident,self.owner(user),scope_hash,expected_version)).rowcount
   if n!=1:raise HTTPException(409,'CHAT_VERSION_CONFLICT')
  return self.get(user,scope_hash,ident)
 def delete(self,user,scope_hash,ident):
  self.get(user,scope_hash,ident)
  with self.connect() as d:d.execute('DELETE FROM threads WHERE id=? AND owner=? AND scope_hash=?',(ident,self.owner(user),scope_hash))
  return {'deleted':True}
 def append(self,user,scope_hash,ident,expected_version,turn_id,question,answer):
  with self.lock,self.connect() as d:
   d.execute('BEGIN IMMEDIATE')
   t=d.execute('SELECT * FROM threads WHERE id=? AND owner=? AND scope_hash=?',(ident,self.owner(user),scope_hash)).fetchone()
   if not t:raise HTTPException(404,'CHAT_NOT_ACCESSIBLE')
   if d.execute('SELECT 1 FROM messages WHERE thread_id=? AND turn_id=?',(ident,turn_id)).fetchone():raise HTTPException(409,'TURN_ALREADY_SAVED')
   if t['version']!=expected_version:raise HTTPException(409,'CHAT_VERSION_CONFLICT')
   count=d.execute('SELECT count(*) FROM messages WHERE thread_id=?',(ident,)).fetchone()[0]
   if count>=100:raise HTTPException(409,'THREAD_FULL_START_NEW_CONVERSATION')
   at=c.now()
   for role,payload in [('user',{'text':question}),('assistant',answer)]:d.execute('INSERT INTO messages(thread_id,turn_id,role,payload,at) VALUES(?,?,?,?,?)',(ident,turn_id,role,c.canonical(payload),at))
   d.execute('UPDATE threads SET version=version+1,title=?,updated_at=? WHERE id=?',(question[:28] if t['title']=='新对话' else t['title'],at,ident))
  return self.get(user,scope_hash,ident)
 def log(self,entry):
  with self.connect() as d:d.execute('INSERT INTO tool_log(at,payload) VALUES(?,?)',(c.now(),c.canonical(entry)))
