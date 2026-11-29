"""Scoped SQL pagination, explicit handoffs and local inbox. No business approvals."""
import csv,io,json,hashlib,secrets
from datetime import datetime,timezone
from fastapi import Request,Query
from fastapi.responses import Response
from pydantic import Field,field_validator
from . import core as c,schemas as m,audit,billing

LIST_KINDS=('customer','quote','request','work','draft','imported','case','ticket','evidence_request','import_batch','billing_period')
def init(path):
 db=c.connect(path);db.execute('BEGIN IMMEDIATE')
 db.execute('CREATE TABLE IF NOT EXISTS user_status(user_id TEXT PRIMARY KEY REFERENCES users(id),active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)))')
 db.execute('INSERT OR IGNORE INTO user_status SELECT id,1 FROM users')
 if not db.execute("SELECT 1 FROM users WHERE id='warehouse2'").fetchone():
  salt=secrets.token_hex(16);ph=hashlib.pbkdf2_hmac('sha256',b'Warehouse2-ledgerguard-local!',bytes.fromhex(salt),310000).hex()
  db.execute('INSERT INTO users VALUES(?,?,?,?,?,?)',('warehouse2','WAREHOUSE','DEMO-TENANT','ORG-01',salt,ph));db.execute("INSERT INTO grants SELECT 'warehouse2',customer_id,warehouse_id FROM grants WHERE user_id='warehouse'");db.execute("INSERT INTO user_status VALUES('warehouse2',1)")
 db.execute('CREATE INDEX IF NOT EXISTS records_object_row ON records(object_id,version)')
 db.execute("CREATE INDEX IF NOT EXISTS records_case ON records(kind,json_extract(payload,'$.data.case_object_id'))")
 db.execute('CREATE TABLE IF NOT EXISTS work_queue(object_id TEXT PRIMARY KEY,current_id TEXT NOT NULL,tenant_id TEXT NOT NULL,organization_id TEXT NOT NULL,customer_id TEXT NOT NULL,warehouse_id TEXT NOT NULL,assignee TEXT,stage TEXT NOT NULL,due_at TEXT,pending INTEGER NOT NULL,payload TEXT NOT NULL)')
 db.execute('CREATE INDEX IF NOT EXISTS queue_owner ON work_queue(tenant_id,organization_id,assignee,pending,due_at,object_id)')
 db.commit();db.close()
def active(db,ident):return bool(db.execute('SELECT 1 FROM user_status WHERE user_id=? AND active=1',(ident,)).fetchone())
def valid_assignee(db,user,record,ident,role):
 r=db.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone()
 scoped=bool(r and db.execute('SELECT 1 FROM grants WHERE user_id=? AND customer_id=? AND warehouse_id=?',(ident,record['customer_id'],record['warehouse_id'])).fetchone()) if record['kind']=='handoff_item' else bool(r and c.permitted(db,dict(r),record))
 if not r or not active(db,ident) or r['role']!=role or r['tenant_id']!=user['tenant_id'] or r['organization_id']!=user['organization_id'] or not scoped:c.fail('ACTIVE_SCOPED_ASSIGNEE_REQUIRED',422)
def eligible_owner(db,record,role,preferred=None):
 if role=='NONE':return None
 candidates=[dict(r) for r in db.execute('SELECT u.* FROM users u JOIN user_status s ON s.user_id=u.id WHERE s.active=1 AND u.role=? AND u.tenant_id=? AND u.organization_id=? ORDER BY u.id',(role,record['tenant_id'],record['organization_id'])) if c.permitted(db,dict(r),record)]
 return preferred if any(r['id']==preferred for r in candidates) else candidates[0]['id'] if candidates else None
def assignment(db,target):
 row=db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind='responsibility' AND json_extract(r.payload,'$.data.target_id')=?",(target['object_id'],)).fetchone()
 return c.unpack(row)
def stage(db,user,r):
 d=r['data']
 if r['kind']=='handoff_item':
  from .handoff import queue_state
  return queue_state(db,user,r)
 if r['kind']=='coverage_finding':
  from .coverage import run_current
  current=run_current(db,user,c.raw(db,d['coverage_run_id']))
  pending=current and d['needs_human'] and d.get('review_status')!='SCOPED_NOTE_RECORDED'
  return ('COVERAGE_VERIFY' if pending else 'COVERAGE_STALE' if not current else 'COVERAGE_NOTED'),'FINANCE' if pending else 'NONE','finance' if pending else None
 if r['kind']=='case' and (d.get('disposition_status')=='CLOSED' or d['status']=='EVIDENCE_GAP_CLOSED'):return 'CLOSED','NONE',None
 if r['kind']=='ticket':
  role={'WAITING_EVIDENCE':'WAREHOUSE','EVIDENCE_SUBMITTED':'FINANCE','REAUDIT_PENDING':'FINANCE','REVIEW_PENDING':'FINANCE','AWAITING_SUPERVISOR':'SUPERVISOR'}.get(d['status'],'NONE')
  return d['status'],role,d['assignee'] if role=='WAREHOUSE' else role.lower()
 if r['kind']=='evidence_request':
  if d['status']=='WAITING_MATERIAL':
   rr=db.execute('SELECT role FROM users WHERE id=?',(d['assignee'],)).fetchone();return d['status'],rr[0] if rr else 'NONE',d['assignee']
  if d['status']=='SUBMITTED':return d['status'],'FINANCE','finance'
  return d['status'],'NONE',None
 wf=audit.view(db,user,r)['workflow'];return wf['stage'],wf['owner_role'],wf['owner_id']
def owner(db,user,r):
 state,role,who=stage(db,user,r);a=assignment(db,r)
 if a and a['data']['stage']==state and a['data']['required_role']==role:who=a['data']['assignee']
 who=eligible_owner(db,r,role,who)
 return {'stage':state,'required_role':role,'assignee':who,'due_at':a['data']['due_at'] if a and a['data']['stage']==state else None,'assignment':a}
def sync_index(db,user,result):
 """Rebuild affected case projections inside the same business transaction."""
 candidates=[result]
 if result['kind']=='assignment_batch':candidates=[c.raw(db,i) for i in result['data']['targets']]
 from .handoff import sync_queue
 for record in {tuple(x[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')):x for x in candidates}.values():sync_queue(db,user,record)
 coverage_items=[r for r in candidates if r['kind']=='coverage_finding']
 if result['kind']=='coverage_run':coverage_items=[r for r in c.all_heads(db,user,'coverage_finding') if r['data']['coverage_run_id']==result['id']]
 if result['kind']=='account':coverage_items=c.all_heads(db,user,'coverage_finding')
 if result['kind'] in ('quote','rate_policy','request','work','draft','imported','correction','disposition','import_batch'):
  coverage_items=[c.unpack(row) for row in db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind='coverage_finding' AND r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=?",tuple(result[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')))]
 for r in coverage_items:
  o=owner(db,user,r);payload=c.canonical({'record':r,**o})
  db.execute('INSERT INTO work_queue VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(object_id) DO UPDATE SET current_id=excluded.current_id,assignee=excluded.assignee,stage=excluded.stage,due_at=excluded.due_at,pending=excluded.pending,payload=excluded.payload',(r['object_id'],r['id'],r['tenant_id'],r['organization_id'],r['customer_id'],r['warehouse_id'],o['assignee'],o['stage'],o['due_at'],int(o['required_role']!='NONE'),payload))
 cases=set()
 if result['kind']=='account':cases.update(r['object_id'] for r in c.all_heads(db,user,'case'))
 for r in candidates:
  if r['kind']=='case':cases.add(r['object_id'])
  elif r['data'].get('case_object_id'):cases.add(r['data']['case_object_id'])
 for ident in cases:
  case=c.get(db,user,ident,'case',current=True)
  children=[c.unpack(x) for x in db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind IN ('ticket','evidence_request') AND json_extract(r.payload,'$.data.case_object_id')=?",(ident,))]
  has_children=case['data'].get('ticket_object_id') or any(x['kind']=='evidence_request' and x['data']['status'] in ('WAITING_MATERIAL','SUBMITTED') for x in children)
  for r in [case,*children]:
   o=owner(db,user,r);pending=o['required_role']!='NONE' and not(r['kind']=='case' and has_children)
   if o['required_role'] in ('FINANCE','SUPERVISOR') and o['assignee'] and o['assignee']!=o['required_role'].lower() and (not o['assignment'] or o['assignment']['data']['stage']!=o['stage']):
    a=c.add(db,user,'responsibility',{'target_id':r['object_id'],'target_version_id':r['id'],'stage':o['stage'],'required_role':o['required_role'],'previous_assignee':None,'assignee':o['assignee'],'due_at':None,'reason':'根据已授予职责和资源范围选择当前有效责任人，不作业务审批'},r,{'target':r['id']},parent=o['assignment'])
    c.event(db,user,'ASSIGN_ACTIVE_ROLE_OWNER','当前有效职责与资源范围的默认分派',a);o['assignment']=a
   payload=c.canonical({'record':r,**o})
   db.execute('INSERT INTO work_queue VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(object_id) DO UPDATE SET current_id=excluded.current_id,assignee=excluded.assignee,stage=excluded.stage,due_at=excluded.due_at,pending=excluded.pending,payload=excluded.payload',(r['object_id'],r['id'],r['tenant_id'],r['organization_id'],r['customer_id'],r['warehouse_id'],o['assignee'],o['stage'],o['due_at'],int(pending),payload))
class Item(m.Strict):
 object_id:str=Field(max_length=120)
 expected_version:int=Field(ge=1)
class Assign(m.Strict):
 items:list[Item]=Field(min_length=1,max_length=50)
 assignee:str=Field(min_length=1,max_length=40)
 due_at:datetime
 @field_validator('due_at')
 @classmethod
 def aware(cls,v):
  if v.tzinfo is None:raise ValueError('timezone required')
  return v.astimezone(timezone.utc)
def assign(db,user,f,target):
 if len({x.object_id for x in f.items})!=len(f.items):c.fail('DUPLICATE_SELECTION',422)
 errors=[];items=[]
 for i in f.items:
  try:
   r=c.get(db,user,i.object_id,('case','ticket','evidence_request','coverage_finding','handoff_item'),current=True)
   if r['version']!=i.expected_version:c.fail('STALE_VERSION')
   o=owner(db,user,r)
   if o['required_role']=='NONE':c.fail('WORK_NOT_PENDING')
   valid_assignee(db,user,r,f.assignee,o['required_role']);items.append((r,o))
  except Exception as e:
   from fastapi import HTTPException
   if not isinstance(e,HTTPException):raise
   errors.append({'object_id':i.object_id,'error':e.detail})
 if errors:c.fail({'code':'BATCH_ASSIGNMENT_REJECTED','committed':0,'errors':errors})
 changed=[]
 for r,o in items:
  old=o['assignment'];a=c.add(db,user,'responsibility',{'target_id':r['object_id'],'target_version_id':r['id'],'stage':o['stage'],'required_role':o['required_role'],'previous_assignee':o['assignee'],'assignee':f.assignee,'due_at':f.due_at.isoformat(),'reason':user['reason']},r,{'target':r['id']},parent=old)
  c.event(db,user,'HANDOFF',user['reason'],a)
  if r['kind'] in ('ticket','evidence_request') and o['required_role']=='WAREHOUSE' or r['kind']=='evidence_request' and o['stage']=='WAITING_MATERIAL':
   changed_target=c.add(db,user,r['kind'],{**r['data'],'assignee':f.assignee},r,{'handoff':a['id'],'previous':r['id']},parent=r)
  else:
   # Revision binds CAS to each assignment even if business state is unchanged.
   changed_target=c.add(db,user,r['kind'],{**r['data'],'responsibility_id':a['id']},r,{'handoff':a['id']},parent=r)
  notice=c.add(db,user,'notification',{'recipient':f.assignee,'target_id':r['object_id'],'assignment_id':a['id'],'due_at':f.due_at.isoformat(),'text':'收到工作交接，请核对当前业务版本；不是审批或结案。'},r,{'assignment':a['id'],'target':changed_target['id']})
  c.event(db,user,'INBOX_NOTICE',user['reason'],notice);changed.append(changed_target['id'])
 return c.add(db,user,'assignment_batch',{'status':'ASSIGNED','count':len(changed),'targets':changed,'assignee':f.assignee,'due_at':f.due_at.isoformat(),'transaction_policy':'ALL_OR_NOTHING'},items[0][0],{f'target_{i}':r for i,r in enumerate(changed)}) if all(c.raw(db,x)['customer_id']==items[0][0]['customer_id'] and c.raw(db,x)['warehouse_id']==items[0][0]['warehouse_id'] for x in changed) else c.add(db,user,'assignment_batch',{'status':'ASSIGNED','count':len(changed),'targets':changed,'transaction_policy':'ALL_OR_NOTHING'},items[0][0])
def mark_read(db,user,f,target):
 if target['data']['recipient']!=user['id']:c.fail('NOT_YOUR_NOTIFICATION',403)
 if target['data'].get('read_at'):return target
 return c.add(db,user,'notification',{**target['data'],'read_at':c.now()},target,{'original':target['id']},parent=target)

def visible(user):return "r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id)",[user['tenant_id'],user['organization_id'],user['id']]
def enrich(db,user,r):
 if r['kind']=='customer':
  from .customer_names import display_name
  r['display_name']=display_name(r)
 if r['kind']=='billing_period':
  from .periods import evaluate
  report=evaluate(db,user,r);r['preparation']={'status':report['status'],'prepared_effective':report['prepared_effective'],'blocker_count':len(report['blockers'])}
 if r['kind']=='case':
  view=audit.view(db,user,r);run=view['current_run']
  r['effective']={'stale':bool(view['stale_sources']),'audit_result':run['data']['result']['audit_result'],'pending_reaudit':view['pending_reaudit'],'review_status':view['review_summary']['review_status']}
  r['workflow']=view['workflow']
 elif r['kind']=='ticket':r['workflow']=audit.view(db,user,c.head(db,r['data']['case_object_id']))['workflow']
 elif r['kind']=='request':r['billing']=billing.readiness(db,user,r['id'])
 return r
def page(db,user,kind,limit=20,offset=0,snapshot=None,q='',status='',customer='',warehouse='',start='',end='',assignee='',sort='created',archive=False):
 if kind not in LIST_KINDS:c.fail('UNSUPPORTED_LIST_KIND',422)
 if kind=='billing_period' and user['role'] not in ('FINANCE','SUPERVISOR'):c.fail('ROLE_FORBIDDEN',403)
 if sort not in ('created','amount'):c.fail('INVALID_SORT',422)
 maximum=db.execute('SELECT COALESCE(MAX(rowid),0) FROM records').fetchone()[0]
 snapshot=maximum if snapshot is None else snapshot
 if snapshot<0 or snapshot>maximum:c.fail('INVALID_SNAPSHOT',422)
 w,args=visible(user);w+=' AND r.kind=? AND r.rowid<=? AND NOT EXISTS(SELECT 1 FROM records n WHERE n.object_id=r.object_id AND n.version>r.version AND n.rowid<=?)';args +=[kind,snapshot,snapshot]
 for col,val in [('customer_id',customer),('warehouse_id',warehouse)]:
  if val:w+=' AND r.'+col+'=?';args.append(val)
 if q:
  escaped='%'+q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
  w+=" AND (r.object_id LIKE ? ESCAPE '\\' OR r.payload LIKE ? ESCAPE '\\'";args += [escaped,escaped]
  if kind in ('draft','imported','case','billing_period') or (archive and kind in ('quote','request','work')):
   w+=""" OR EXISTS(SELECT 1 FROM heads ch JOIN records cr ON cr.id=ch.current_id
             WHERE cr.kind='customer' AND cr.object_id=r.customer_id AND cr.tenant_id=r.tenant_id
             AND cr.organization_id=r.organization_id AND cr.customer_id=r.customer_id AND cr.warehouse_id=r.warehouse_id
             AND json_extract(cr.payload,'$.data.name') LIKE ? ESCAPE '\\')"""
   args.append(escaped)
  from .customer_names import matches
  aliases=matches(q)
  if aliases:
   w+=" OR r.customer_id IN ("+','.join('?' for ident in aliases)+")";args.extend(aliases)
  w+=')'
 day="COALESCE(json_extract(r.payload,'$.data.charge_date'),json_extract(r.payload,'$.data.service_day'),substr(json_extract(r.payload,'$.created_at'),1,10))"
 if kind=='case':day="substr((SELECT json_extract(ch.payload,'$.data.charge_date') FROM records ch WHERE ch.id=json_extract(r.payload,'$.data.charge_version_id')),1,10)"
 for op,val in [('>=',start),('<=',end)]:
  if val:
   try:datetime.strptime(val,'%Y-%m-%d')
   except ValueError:c.fail('INVALID_PERIOD',422)
   w+=' AND '+day+op+'?';args.append(val)
 if status:
  w+=" AND (json_extract(r.payload,'$.data.status')=? OR (SELECT json_extract(rr.payload,'$.data.result.audit_result') FROM records rr WHERE rr.id=json_extract(r.payload,'$.data.run_id'))=?)";args +=[status,status]
 if assignee:
  # Historical assignment at this list's snapshot. Case default owner is finance;
  # active handoffs use an explicit stage, not a global business status.
  ticket=f"(SELECT t.payload FROM records t WHERE t.object_id=json_extract(r.payload,'$.data.ticket_object_id') AND t.rowid<={int(snapshot)} ORDER BY t.version DESC LIMIT 1)"
  stage=f"CASE WHEN r.kind='case' THEN CASE WHEN json_extract(r.payload,'$.data.disposition_status')='CLOSED' OR json_extract(r.payload,'$.data.status')='EVIDENCE_GAP_CLOSED' THEN 'CLOSED' WHEN json_extract(r.payload,'$.data.disposition_status') IN ('PROPOSED','APPROVED','REPORTED','VERIFIED','VERIFICATION_FAILED') THEN 'DISPOSITION_'||json_extract(r.payload,'$.data.disposition_status') ELSE COALESCE(json_extract({ticket},'$.data.status'),'AUDIT_REVIEW') END ELSE json_extract(r.payload,'$.data.status') END"
  default=f"CASE WHEN ({stage}) IN ('CLOSED','APPLIED','ACCEPTED_FOR_REVIEW','CANDIDATE_RECORDED') THEN NULL WHEN ({stage}) IN ('AWAITING_SUPERVISOR','DISPOSITION_PROPOSED','DISPOSITION_VERIFIED','DISPOSITION_VERIFICATION_FAILED') THEN 'supervisor' WHEN ({stage})='WAITING_EVIDENCE' THEN CASE WHEN r.kind='case' THEN json_extract({ticket},'$.data.assignee') ELSE json_extract(r.payload,'$.data.assignee') END WHEN ({stage})='WAITING_MATERIAL' THEN json_extract(r.payload,'$.data.assignee') WHEN r.kind IN ('case','ticket','evidence_request') THEN 'finance' ELSE json_extract(r.payload,'$.data.assignee') END"
  w+=" AND COALESCE((SELECT json_extract(a.payload,'$.data.assignee') FROM records a WHERE a.kind='responsibility' AND json_extract(a.payload,'$.data.target_id')=r.object_id AND a.rowid<=? AND json_extract(a.payload,'$.data.stage')="+stage+" ORDER BY a.version DESC LIMIT 1),"+default+")=?";args +=[snapshot,assignee]
 total=db.execute('SELECT COUNT(*) FROM records r WHERE '+w,args).fetchone()[0]
 order="CAST(COALESCE(json_extract(r.payload,'$.data.amount_ex_tax'),'0') AS REAL) DESC," if sort=='amount' else ''
 rr=db.execute('SELECT r.payload FROM records r WHERE '+w+' ORDER BY '+order+"json_extract(r.payload,'$.created_at') DESC,r.object_id ASC LIMIT ? OFFSET ?",[*args,limit,offset]).fetchall()
 result=[]
 if archive:
  from . import archive as directory
  day=directory.business_today()
 for row in rr:
  r=c.unpack(row)
  if kind=='import_batch':r['data']={k:v for k,v in r['data'].items() if k not in ('data','native_ids')}
  enriched=enrich(db,user,r)
  if archive and kind in directory.KINDS:enriched['archive']=directory.context(db,user,r,day)
  result.append(enriched)
 return {'items':result,'total':total,'limit':limit,'offset':offset,'snapshot':snapshot,'order':'created_at DESC, object_id ASC' if sort=='created' else 'amount DESC, created_at DESC, object_id ASC'}

def install(app,path):
 from . import batch_import
 @app.get('/api/v2/lists/{kind}')
 def listing(kind:str,request:Request,limit:int=Query(20,ge=1,le=50),offset:int=Query(0,ge=0,le=100000),snapshot:int|None=None,q:str=Query('',max_length=120),status:str=Query('',max_length=80),customer:str='',warehouse:str='',start:str='',end:str='',assignee:str='',sort:str='created',archive:bool=False):
  user=app.state.authenticate(request)['user'];db=c.connect(path)
  try:return page(db,user,kind,limit,offset,snapshot,q,status,customer,warehouse,start,end,assignee,sort,archive)
  finally:db.close()
 @app.get('/api/v2/catalog')
 def catalog(request:Request,q:str=Query('',max_length=120)):
  user=app.state.authenticate(request)['user'];db=c.connect(path)
  try:
   data={k:page(db,user,k,50,q=q)['items'] for k in ('customer','quote','request','work','draft','imported','case','ticket')};data['reference_options_limit']=50
   w,args=visible(user)
   counts={r[0]:r[1] for r in db.execute('SELECT r.kind,COUNT(*) FROM heads h JOIN records r ON r.id=h.current_id WHERE '+w+' GROUP BY r.kind',args)}
   sums=db.execute("SELECT SUM(json_extract(r.payload,'$.data.status')='DONE') FROM heads h JOIN records r ON r.id=h.current_id WHERE "+w+" AND r.kind='work'",args).fetchone()
   cases=db.execute("SELECT SUM(json_extract(rr.payload,'$.data.result.audit_result')='MISMATCH'),SUM(json_extract(rr.payload,'$.data.result.audit_result')='INSUFFICIENT_EVIDENCE'),SUM(json_extract(rr.payload,'$.data.result.audit_result')='NOT_ELIGIBLE'),SUM(json_extract(rr.payload,'$.data.input_id')!=json_extract(r.payload,'$.data.input_id')) FROM heads h JOIN records r ON r.id=h.current_id JOIN records rr ON rr.id=json_extract(r.payload,'$.data.run_id') WHERE "+w+" AND r.kind='case'",args).fetchone()
   data['kpi']={'requests':counts.get('request',0),'drafts':counts.get('draft',0),'imported':counts.get('imported',0),'work_done':sums[0] or 0,**dict(zip(('audit_exceptions','insufficient_evidence','not_eligible','pending_reaudit'),[x or 0 for x in cases]))}
   # Human and closure aggregates remain separate and are computed from scoped cases.
   for key in ('human_confirmed','disposition_closed','open_tickets','closed_tickets'):data['kpi'][key]=0
   for r in c.all_heads(db,user,'case'):
    from . import disposition
    data['kpi']['human_confirmed']+=int('CONFIRMED_EXCEPTION' in disposition.findings_states(db,user,r)[1].values())
    data['kpi']['disposition_closed']+=int(r['data'].get('disposition_status')=='CLOSED' and not audit.stale(db,r))
   for t in c.all_heads(db,user,'ticket'):
    data['kpi']['open_tickets']+=t['data']['status']!='CLOSED';data['kpi']['closed_tickets']+=t['data']['status']=='CLOSED' and not audit.stale(db,c.head(db,t['data']['case_object_id']))
   return data
  finally:db.close()
 @app.get('/api/v2/assignees/{ident}')
 def assignees(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(path)
  try:
   r=c.get(db,user,ident,current=True);o=owner(db,user,r);people=[]
   for rr in db.execute('SELECT * FROM users WHERE role=?',(o['required_role'],)):
    allowed=bool(rr['tenant_id']==user['tenant_id'] and rr['organization_id']==user['organization_id'] and db.execute('SELECT 1 FROM grants WHERE user_id=? AND customer_id=? AND warehouse_id=?',(rr['id'],r['customer_id'],r['warehouse_id'])).fetchone()) if r['kind']=='handoff_item' else c.permitted(db,dict(rr),r)
    if active(db,rr['id']) and allowed:people.append({'id':rr['id'],'role':rr['role']})
   return {**o,'people':people}
  finally:db.close()
 @app.get('/api/v2/my-work')
 def my_work(request:Request,limit:int=Query(20,ge=1,le=50),offset:int=Query(0,ge=0),mine:bool=True):
  user=app.state.authenticate(request)['user'];db=c.connect(path)
  try:
   w,args=visible(user);w+=' AND r.pending=1'
   if user['role'] not in ('FINANCE','SUPERVISOR','ADMIN'):w+=" AND json_extract(r.payload,'$.record.kind')!='coverage_finding'"
   if user['role']=='WAREHOUSE':w+=" AND (json_extract(r.payload,'$.record.kind')!='handoff_item' OR r.assignee=?)";args.append(user['id'])
   if mine:w+=' AND r.assignee=?';args.append(user['id'])
   total=db.execute('SELECT COUNT(*) FROM work_queue r WHERE '+w,args).fetchone()[0]
   items=[json.loads(x[0]) for x in db.execute("SELECT r.payload FROM work_queue r WHERE "+w+" ORDER BY COALESCE(r.due_at,'9999'),r.object_id LIMIT ? OFFSET ?",[*args,limit,offset])]
   for x in items:x['overdue']=bool(x['due_at'] and x['due_at']<c.now())
   nw,na=visible(user);nw+=" AND r.kind='notification' AND json_extract(r.payload,'$.data.recipient')=?";na.append(user['id'])
   ncount,unread=db.execute("SELECT COUNT(*),SUM(json_extract(r.payload,'$.data.read_at') IS NULL) FROM heads h JOIN records r ON r.id=h.current_id WHERE "+nw,na).fetchone()
   notices=[c.unpack(x) for x in db.execute('SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE '+nw+' ORDER BY r.rowid DESC LIMIT 50',na)]
   return {'items':items,'total':total,'notifications':notices,'notifications_truncated':ncount>50,'unread':unread or 0}
  finally:db.close()
 @app.get('/api/v2/imports/{ident}')
 def import_view(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(path)
  try:
   r=c.get(db,user,ident,'import_batch',current=True)
   return {'record':r,'source_file_count':db.execute('SELECT COUNT(*) FROM import_files WHERE batch_id=?',(r['object_id'],)).fetchone()[0]}
  finally:db.close()
 @app.get('/api/v2/imports/{ident}/files/{ordinal}')
 def download(ident:str,ordinal:int,request:Request):
  user=app.state.authenticate(request)['user']
  if user['role'] not in ('FINANCE','SUPERVISOR'):c.fail('ROLE_FORBIDDEN',403)
  db=c.connect(path)
  try:
   r=c.get(db,user,ident,'import_batch',current=True);row=db.execute('SELECT * FROM import_files WHERE batch_id=? AND ordinal=?',(r['object_id'],ordinal)).fetchone()
   if not row:c.fail('FILE_NOT_FOUND',404)
   if hashlib.sha256(row['content']).hexdigest()!=row['sha256']:c.fail('IMPORT_FILE_INTEGRITY',500)
   from urllib.parse import quote
   return Response(row['content'],media_type='application/octet-stream',headers={'Content-Disposition':f"attachment; filename=source-{ordinal}.bin; filename*=UTF-8''{quote(row['name'],safe='')}",'X-Source-SHA256':row['sha256']})
  finally:db.close()
 @app.post('/api/v2/operations/export')
 def export(body:m.Command,request:Request):
  info=app.state.authenticate(request,True);user={**info['user'],'reason':body.reason}
  if user['role'] not in ('FINANCE','SUPERVISOR'):c.fail('ROLE_FORBIDDEN',403)
  from pydantic import TypeAdapter,ValidationError
  try:items=TypeAdapter(list[Item]).validate_python(body.fields.get('items'))
  except ValidationError:c.fail('INVALID_SELECTION',422)
  if not 1<=len(items)<=50 or len({i.object_id for i in items})!=len(items):c.fail('SELECTION_LIMIT',422)
  db=c.connect(path)
  try:
   from .accounts import validate_session
   db.execute('BEGIN IMMEDIATE');validate_session(db,info);records=[]
   for i in items:
    r=c.get(db,user,i.object_id,LIST_KINDS,current=True)
    if r['version']!=i.expected_version:c.fail('STALE_VERSION')
    records.append(r)
   out=io.StringIO();writer=csv.writer(out);writer.writerow(['object_id','version','kind','customer','warehouse','status','original_amount','audit_result','run_id','assignee','financial_approval'])
   for r in records:
    who=owner(db,user,r)['assignee'] if r['kind'] in ('case','ticket','evidence_request') else ''
    case=r if r['kind']=='case' else c.head(db,r['data']['case_object_id']) if r['kind'] in ('ticket','evidence_request') else None
    amount=c.get(db,user,case['data']['charge_version_id'])['data']['amount_ex_tax'] if case else r['data'].get('amount_ex_tax','')
    run=c.get(db,user,case['data']['run_id']) if case else None
    values=[r['object_id'],r['version'],r['kind'],r['customer_id'],r['warehouse_id'],r['data'].get('status',''),amount,run['data']['result']['audit_result'] if run else '',run['id'] if run else '',who,'NOT_GRANTED'];writer.writerow(["'"+str(v) if str(v).startswith(('=','+','-','@')) else v for v in values])
   log=c.add(db,user,'export_record',{'record_ids':[r['id'] for r in records],'count':len(records),'scope':'EXPLICIT_AUTHORIZED_SELECTION'},records[0]);c.event(db,user,'BULK_EXPORT',body.reason,log);db.commit()
   return Response('\ufeff'+out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="ledgerguard-selected.csv"'})
  except BaseException:db.rollback();raise
  finally:db.close()
