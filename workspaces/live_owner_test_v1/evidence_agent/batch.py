"""Stage-scoped durable reservations. No credentials, model calls or business writes."""
import json, sqlite3, uuid
from pathlib import Path
from decimal import Decimal
from datetime import datetime, timezone
from .contracts import AgentError

class Batch:
 def __init__(self,path):
  self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
  with self.connect() as d:
   d.executescript('CREATE TABLE IF NOT EXISTS investigations(id TEXT PRIMARY KEY,at TEXT NOT NULL); CREATE TABLE IF NOT EXISTS reservations(id TEXT PRIMARY KEY,investigation_id TEXT NOT NULL,at TEXT NOT NULL,reserved TEXT NOT NULL,committed TEXT NOT NULL,status TEXT NOT NULL,provider_id TEXT,attempts INTEGER NOT NULL DEFAULT 0);')
 def connect(self):return sqlite3.connect(self.path,timeout=10)
 def stats(self):
  with self.connect() as d:
   n=d.execute('SELECT count(*) FROM investigations').fetchone()[0];r=d.execute('SELECT committed,attempts,status FROM reservations').fetchall()
  return {'investigations':n,'reserved_requests':len(r),'actual_api_attempts':sum(x[1] for x in r),'committed_usd':str(sum((Decimal(x[0]) for x in r),Decimal(0))),'unsettled':sum(x[2]=='RESERVED' for x in r),'limits':{'investigations':5,'requests':20,'investigation_usd':'0.05','batch_usd':'0.25'},'historical_calls_linked':103,'vendor_invoice':'NOT_VERIFIED'}
 def reserve(self,ident,reserve):
  reserve=Decimal(reserve)
  if reserve<=0 or reserve>Decimal('.05'):raise AgentError('LIVE_RESERVATION_INVALID')
  rid='BR-'+uuid.uuid4().hex
  with self.connect() as d:
   d.execute('BEGIN IMMEDIATE')
   if not d.execute('SELECT 1 FROM investigations WHERE id=?',(ident,)).fetchone():
    if d.execute('SELECT count(*) FROM investigations').fetchone()[0]>=5:raise AgentError('LIVE_BATCH_INVESTIGATION_LIMIT')
    d.execute('INSERT INTO investigations VALUES (?,?)',(ident,datetime.now(timezone.utc).isoformat()))
   rows=d.execute('SELECT investigation_id,committed FROM reservations').fetchall()
   if len(rows)>=20:raise AgentError('LIVE_BATCH_REQUEST_LIMIT')
   if sum((Decimal(x[1]) for x in rows),Decimal(0))+reserve>Decimal('.25'):raise AgentError('LIVE_BATCH_COST_LIMIT')
   if sum((Decimal(x[1]) for x in rows if x[0]==ident),Decimal(0))+reserve>Decimal('.05'):raise AgentError('LIVE_INVESTIGATION_COST_LIMIT')
   d.execute('INSERT INTO reservations VALUES (?,?,?,?,?,?,?,0)',(rid,ident,datetime.now(timezone.utc).isoformat(),str(reserve),str(reserve),'RESERVED',None))
  return rid
 def settle(self,rid,result,attempts):
  with self.connect() as d:
   d.execute('BEGIN IMMEDIATE');row=d.execute('SELECT reserved,status FROM reservations WHERE id=?',(rid,)).fetchone()
   if not row or row[1]!='RESERVED':raise AgentError('LIVE_BATCH_DOUBLE_FINALIZATION')
   # Unknown/ambiguous usage retains the full reservation. No financial promise.
   committed=max(Decimal(row[0]),result.estimated_usd) if result.estimated_usd is not None and result.estimated_usd>Decimal(row[0]) else result.estimated_usd if result.usage and result.estimated_usd is not None else Decimal(row[0])
   d.execute('UPDATE reservations SET committed=?,status=?,provider_id=?,attempts=? WHERE id=?',(str(committed),result.status,result.request_id,attempts,rid))
