"""Append-only shadow DB, deliberately separate from the business database."""
import json,sqlite3
from pathlib import Path
from .. import core as c

def init(path):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS investigations(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,bundle_hash TEXT NOT NULL,version TEXT NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)),UNIQUE(case_id,bundle_hash,version));
        CREATE TRIGGER IF NOT EXISTS shadow_no_update BEFORE UPDATE ON investigations BEGIN SELECT RAISE(ABORT,'IMMUTABLE_SHADOW'); END;
        CREATE TRIGGER IF NOT EXISTS shadow_no_delete BEFORE DELETE ON investigations BEGIN SELECT RAISE(ABORT,'IMMUTABLE_SHADOW'); END;
        ''')
def history(path,case_id):
    with sqlite3.connect(path) as db:return [json.loads(x[0]) for x in db.execute('SELECT payload FROM investigations WHERE case_id=? ORDER BY rowid DESC',(case_id,))]
def get(path,ident):
    with sqlite3.connect(path) as db:r=db.execute('SELECT payload FROM investigations WHERE id=?',(ident,)).fetchone()
    return json.loads(r[0]) if r else None
def cached(path,case_id,bundle_hash,version):
    with sqlite3.connect(path) as db:r=db.execute('SELECT payload FROM investigations WHERE case_id=? AND bundle_hash=? AND version=?',(case_id,bundle_hash,version)).fetchone()
    return json.loads(r[0]) if r else None
def append(path,result):
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO investigations VALUES(?,?,?,?,?)',(result['investigation_id'],result['audit_case_id'],result['bundle_hash'],result['execution_policy_hash'],c.canonical(result)))
