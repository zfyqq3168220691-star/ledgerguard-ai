"""Per-investigation query equivalence, scope/version keys, expiry and safe source checks."""
import sqlite3,time
from pathlib import Path
from business_ai.tools import Args
from app import core as c
from .state import SCALARS,TRANSIENT
from .contracts import AgentError

class QueryGuard:
 def __init__(self,scope,clock=time.monotonic,ttl=45):self.scope=scope;self.clock=clock;self.ttl=ttl;self.cache={};self.aliases={}
 def key(self,name,args,version_context):
  a=Args.model_validate(args).model_dump();identity=self.aliases.get((name,a['identifier']),a['identifier'])
  if name in SCALARS:a.pop('limit',None)
  a['identifier']=identity
  return c.canonical([self.scope,version_context,name,a])
 def lookup(self,name,args,version_context):
  r=self.cache.get(self.key(name,args,version_context))
  return r if r and self.clock()-r['at']<self.ttl else None
 def remember(self,name,args,version_context,result,evidence):
  if result['status'] not in ('FOUND','DATA_INCOMPLETE'):return
  # Only proven primary scalar aliases; never every incidental returned record.
  if name in ('get_fee_detail','get_application_detail') and result['facts']:
   primary=result['facts'][0]
   expected=('draft','imported') if name=='get_fee_detail' else ('request',)
   if primary['source_kind'] in expected:
    canonical=primary['record_id'];self.aliases[(name,args['identifier'])]=canonical;self.aliases[(name,canonical)]=canonical
  self.cache[self.key(name,args,version_context)]={'at':self.clock(),'evidence_ids':[e['evidence_id'] for e in evidence],'prior_status':result['status'],'reuse':'ALREADY_QUERIED_IN_THIS_SCOPE_AND_SNAPSHOT'}

def scope_manifest(path,user):
 # Authorization/version metadata only; no amounts, quantities, notes or new facts.
 with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as d:
  d.execute('PRAGMA query_only=ON')
  rows=d.execute("SELECT r.id,r.object_id,r.kind,json_extract(r.payload,'$.sha256') FROM records r JOIN heads h ON h.current_id=r.id WHERE r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) ORDER BY r.id",(user['tenant_id'],user['organization_id'],user['id'])).fetchall()
 return c.sha(rows)

def verify_sources(path,user,result):
 with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as d:
  d.row_factory=sqlite3.Row;d.execute('PRAGMA query_only=ON')
  current={r[0] for r in d.execute('SELECT h.current_id FROM heads h JOIN records r ON r.id=h.current_id WHERE r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id)',(user['tenant_id'],user['organization_id'],user['id']))}
  validity={}
  for fact in result['facts']:
   row=d.execute('SELECT payload FROM records WHERE id=? AND tenant_id=? AND organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=records.customer_id AND g.warehouse_id=records.warehouse_id)',(fact['version_id'],user['tenant_id'],user['organization_id'],user['id'])).fetchone()
   if not row:raise AgentError('INVALID_TOOL_RESULT')
   r=c.unpack(row)
   if (r['id'],r['object_id'],r['kind'],r['version'],r['sha256'])!=(fact['version_id'],fact['record_id'],fact['source_kind'],fact['version'],fact['source_hash']):raise AgentError('INVALID_TOOL_RESULT')
   # Exact stored fields must match. Derived projection fields are trusted only
   # when the server-issued result digest also matches (checked by Engine).
   if r['kind']!='case' and fact['field'] in r['data'] and r['data'][fact['field']]!=fact['value']:raise AgentError('INVALID_TOOL_RESULT')
   validity[fact['version_id']]=fact['version_id'] in current
 return validity
