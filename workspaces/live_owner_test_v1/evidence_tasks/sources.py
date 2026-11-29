import sqlite3,time
from pathlib import Path
from fastapi import HTTPException
from app import core as c
from business_ai.tools import Tools
from business_ai.orchestrator import Orchestrator
from evidence_agent.query_guard import scope_manifest,verify_sources
from types import SimpleNamespace,MethodType

def identity(path,user):
 with sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True) as db:
  row=db.execute('SELECT u.role,u.tenant_id,u.organization_id,s.active FROM users u JOIN user_status s ON s.user_id=u.id WHERE u.id=?',(user['id'],)).fetchone()
  if not row or tuple(row[:3])!=(user['role'],user['tenant_id'],user['organization_id']) or not row[3]:raise HTTPException(401,'TASK_IDENTITY_CHANGED')
 a=SimpleNamespace(path=Path(path));return Orchestrator.scope_hash(a,user)

def normalize(path,user,identifier,tools):
 """Scoped index metadata only. No financial values, notes or global existence probe."""
 with sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=2) as db:
  db.execute('PRAGMA query_only=ON')
  rows=db.execute("SELECT r.payload FROM records r JOIN heads h ON r.id=h.current_id WHERE r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) AND (r.id=? OR r.object_id=? OR (r.kind IN ('draft','imported') AND json_extract(r.payload,'$.data.charge_id')=?) OR (r.kind='work' AND json_extract(r.payload,'$.data.operation_id')=?) OR (r.kind='request' AND json_extract(r.payload,'$.data.sho_id')=?)) LIMIT 3",(user['tenant_id'],user['organization_id'],user['id'],*[identifier]*5)).fetchall()
  if not rows:return {'status':'NOT_FOUND_IN_AUTHORIZED_SCOPE','identifier':identifier}
  if len(rows)>1:return {'status':'AMBIGUOUS_RELATION','identifier':identifier}
  import json
  r=json.loads(rows[0][0]);result={'status':'FOUND','kind':r['kind'],'identifier':identifier,'primary_version':r['id'],'primary_object':r['object_id'],'normalized_identifier':identifier,'record':r}
  if r['kind']=='case':
   if user['role']=='WAREHOUSE' and not tools.warehouse_case_authorized(user,identifier):return {'status':'ACCESS_DENIED','identifier':identifier}
   # Reuse exact case -> charge version linkage. c.get rechecks complete scope.
   db.row_factory=sqlite3.Row;ch=c.get(db,user,r['data']['charge_version_id'])
   result['normalized_identifier']=ch['data'].get('charge_id',ch['id']);result['charge_identifier']=result['normalized_identifier']
  elif r['kind'] in ('draft','imported'):result['charge_identifier']=identifier
  elif r['kind']=='request':result['request_identifier']=r['object_id']
  elif r['kind']=='work':result['request_identifier']=r['data']['request_object_id']
  return result

def reverse_candidates(path,user,root,policy):
 """One counted, role-gated read mapping using existing exact IDs. No Agent tool added."""
 if user['role'] not in ('FINANCE','SUPERVISOR'):return {'status':'ACCESS_DENIED','candidates':[]}
 with sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=2) as db:
  db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON')
  r=c.get(db,user,root['primary_version']);data=r['data'];req=data.get('request_object_id') if r['kind']=='work' else r['object_id']
  rows=db.execute("SELECT r.payload FROM records r JOIN heads h ON r.id=h.current_id WHERE r.kind IN ('draft','imported') AND r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) AND json_extract(r.payload,'$.data.request_object_id')=? ORDER BY r.id LIMIT ?",(user['tenant_id'],user['organization_id'],r['customer_id'],r['warehouse_id'],user['id'],req,policy.max_candidates+1)).fetchall()
  import json
  cs=[json.loads(x[0]) for x in rows]
  if r['kind']=='work':cs=[x for x in cs if x['data'].get('work_id') in (r['id'],r['object_id']) or x['data'].get('request_object_id')==req]
  candidates=[{'record_id':x['object_id'],'version_id':x['id'],'source_hash':x['sha256'],'source_kind':x['kind'],'identifier':x['data'].get('charge_id',x['id']),'relation':'EXPLICIT_REQUEST_OBJECT_ID','is_confirmed_charge_selection':len(cs)==1} for x in cs[:policy.max_candidates]]
  return {'status':'AMBIGUOUS_RELATION' if len(cs)>1 else 'FOUND' if cs else 'RELATION_NOT_RESOLVED','candidates':candidates,'truncated':len(cs)>policy.max_candidates,'max_depth':2,'financial_approval':'NOT_GRANTED'}

def checked(path,user,tools,result):
 if result['status'] not in ('FOUND','DATA_INCOMPLETE'):return []
 if tools.issued.get(result['request_id'])!=c.sha(result) or not result['read_only'] or result['financial_approval']!='NOT_GRANTED':raise ValueError('UNTRUSTED_SOURCE_RESULT')
 current=verify_sources(path,user,result);out=[]
 for f in result['facts']:
  out.append({**f,'evidence_id':'TE-'+c.sha([f['version_id'],f['field'],f['value']])[:24],'source_current':current[f['version_id']],'source_url':'/api/v2/records/'+f['version_id'],'transformation':None,'original_field':f['field']})
 # Explicit versioned adapter. Preserve original facts and exact projection mapping.
 from app.workbench import TEXT
 labels={v:k for k,v in TEXT.items() if k in ('ALL_REPORTED_RECEIVED','PARTIALLY_REPORTED_RECEIVED','REPORTED_REJECTED_OR_RESUBMIT','NOT_REPORTED')}
 additions=[]
 for f in out:
  if f['source_kind']!='handoff_package':continue
  name='receipt_status' if f['field']=='package_status' else 'export_status' if f['field']=='export' else None
  value=labels.get(f['value']) if name=='receipt_status' and isinstance(f['value'],str) else f['value']
  if name and value is not None:additions.append({**f,'field':name,'value':value,'evidence_id':'TE-'+c.sha([f['version_id'],name,value])[:24],'transformation':'HANDOFF_CASE_PROJECTION_V1','original_field':f['field']})
 return out+additions
