import json,sqlite3,time,threading,uuid,re
from pathlib import Path
from datetime import datetime,timezone
from pydantic import BaseModel,ConfigDict,Field,ValidationError,JsonValue
from fastapi import HTTPException
from app import core as c,workbench,audit,rate_history,coverage,handoff

class Args(BaseModel):
 model_config=ConfigDict(extra='forbid',strict=True)
 identifier:str=Field(min_length=3,max_length=120,pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
 limit:int=Field(default=5,ge=1,le=10)

REGISTRY={
 'get_case_overview':{'kinds':['case'],'roles':['FINANCE','SUPERVISOR','WAREHOUSE'],'purpose':'指定案件综合状态；仓库只获分配案件'},
 'get_fee_detail':{'kinds':['draft','imported'],'roles':['FINANCE','SUPERVISOR'],'purpose':'费用原值与独立更正声明'},
 'get_audit_history':{'kinds':['draft','imported','case'],'roles':['FINANCE','SUPERVISOR'],'purpose':'稽核历史及当前输入有效性'},
 'get_application_detail':{'kinds':['request'],'roles':['FINANCE','SUPERVISOR','WAREHOUSE'],'purpose':'申请及对应履约，不推断收费授权'},
 'get_fulfillment_records':{'kinds':['request','work'],'roles':['FINANCE','SUPERVISOR','WAREHOUSE'],'purpose':'履约当前版本与修订，不合计版本'},
 'get_quote_history':{'kinds':['request','quote'],'roles':['FINANCE','SUPERVISOR'],'purpose':'报价及模拟适用状态，不认可真实授权'},
 'get_coverage_findings':{'kinds':['request','coverage_finding','coverage_run'],'roles':['FINANCE','SUPERVISOR'],'purpose':'限定范围覆盖发现，不确认漏收'},
 'get_handoff_status':{'kinds':['case','handoff_package'],'roles':['FINANCE','SUPERVISOR'],'purpose':'交接包/逐项回执；不等于真实执行'},
}
LABELS={'origin':'费用来源','charge_id':'费用编号','fee_qty':'收费数量','unit_price':'单价','amount_ex_tax':'原始费用金额','currency':'币种','status':'当前业务状态','owner_role':'当前责任岗位','current_input_id':'当前证据输入版本','current_run_id':'当前稽核运行','missing':'当前缺证或限制','next_step':'下一步','done':'案件已处理','stale':'来源是否过期','audit':'当前稽核结论','evidence_version_count':'输入版本数','pending_tasks':'待办数量','reported_correction':'外部更正金额声明（独立列示）','completed_qty':'原作业完成数量','business_authorization':'真实收费授权审查','requested_qty':'申请数量','is_current':'是否当前有效','input_id':'运行输入版本','audit_result':'稽核结论','findings':'触发规则','is_current_version':'是否当前报价版本','valid_from':'生效起日','valid_to':'生效止日','receipt_status':'模拟回执状态','export_status':'导出状态','completed_at':'作业完成时间','operation_id':'操作编号','review_status':'人工核查状态','result_category':'覆盖核查分类'}
ROLE_ACCESS={
 'FINANCE':('财务','可查授权客户与仓库的报价、费用、申请、履约、稽核及交接。',
            ['如何找到费用差异？','FEE-0005 的原始金额是多少？']),
 'SUPERVISOR':('主管','可查授权客户与仓库的报价、履约、费用、复核记录及交接。',
               ['主管如何核对报价适用性？','FEE-0005 的稽核历史是什么？']),
 'WAREHOUSE':('仓库','可查授权范围的服务申请和作业，只在获分派或提交过材料的案件中查询补证信息。财务金额、报价费率和交接结果由相应岗位核对。',
              ['如何提交完工凭证？','如何处理退回的补证？']),
 'ADMIN':('管理员','可查询当前账号获准的操作知识。业务记录由授权岗位查询。',
          ['如何管理账号与授权范围？','如何查看操作手册？']),
}
NO_FACT_RESULTS={
 'ACCESS_DENIED':'当前岗位无权查询此类业务信息，请向负责岗位核对。',
 'ACCESS_DENIED_OR_UNRESOLVED':'当前授权范围内没有可提供的记录，请核对编号或案件分派。',
 'NOT_FOUND_IN_AUTHORIZED_SCOPE':'当前授权范围内未找到该编号，请核对编号和业务范围。',
 'RELATION_NOT_RESOLVED':'未找到唯一适用的业务关联，请提供对应申请、作业或案件编号。',
 'DATA_NOT_CONNECTED':'当前记录没有已关联的运行或材料。',
 'AMBIGUOUS_RELATION':'存在多个关联，请提供精确的业务编号。',
 'QUERY_TIMEOUT':'业务查询超时，暂未取得可用事实。',
}
WRITE_ACTIONS={sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_ALTER_TABLE,sqlite3.SQLITE_DROP_TABLE,sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_ATTACH,sqlite3.SQLITE_DETACH,sqlite3.SQLITE_CREATE_TRIGGER,sqlite3.SQLITE_DROP_TRIGGER}
def forbid_write(action,*args):return sqlite3.SQLITE_DENY if action in WRITE_ACTIONS else sqlite3.SQLITE_OK
def stamp():return datetime.now(timezone.utc).isoformat()

class Tools:
 def __init__(self,path,log,timeout=2,max_rows=1500):self.issued={};self.path=Path(path);self.log=log;self.timeout=timeout;self.max_rows=max_rows;self.slots=threading.BoundedSemaphore(2)
 def registry(self,user):return [{'name':n,**v,'read_only':True,'max_returned_records':10,'timeout_seconds':self.timeout,'input_schema':Args.model_json_schema(),'output_schema':ToolResult.model_json_schema()} for n,v in REGISTRY.items() if user['role'] in v['roles']]
 def access_profile(self,user):
  label,summary,examples=ROLE_ACCESS.get(user['role'],('未识别岗位','当前岗位没有 AI 数据访问权限。',[]))
  tools=self.registry(user)
  return {'role_label':label,'summary':summary,'examples':examples,'business_query':bool(tools),
          'investigation':bool(tools),'read_only':True,'scope':'按账号的组织、客户、仓库及案件分派授权'}
 def warehouse_target_authorized(self,user,ident):
  with sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=self.timeout) as db:
   rows=db.execute("""SELECT r.kind FROM heads h JOIN records r ON h.current_id=r.id
    WHERE r.kind IN ('request','work') AND r.tenant_id=? AND r.organization_id=?
    AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id)
    AND (r.id=? OR r.object_id=? OR json_extract(r.payload,'$.data.sho_id')=? OR json_extract(r.payload,'$.data.operation_id')=?) LIMIT 2""",
    (user['tenant_id'],user['organization_id'],user['id'],ident,ident,ident,ident)).fetchall()
  return len(rows)==1 or not rows and self.warehouse_case_authorized(user,ident)
 def warehouse_case_authorized(self,user,ident):
  # Resolve authorization metadata before creating any business-data snapshot.
  began=time.monotonic()
  with sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True) as db:
   db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON');db.set_authorizer(forbid_write)
   db.set_progress_handler(lambda:int(time.monotonic()-began>self.timeout),500)
   args=(user['tenant_id'],user['organization_id'],user['id'],ident,ident,ident,ident,ident)
   roots=db.execute("SELECT r.payload FROM records r JOIN heads h ON h.current_id=r.id WHERE r.kind='case' AND r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) AND (r.id=? OR r.object_id=? OR json_extract(r.payload,'$.data.charge_id')=? OR json_extract(r.payload,'$.data.charge_object_id')=? OR json_extract(r.payload,'$.data.charge_version_id')=?) LIMIT 2",args).fetchall()
   if len(roots)!=1:return False
   root=c.unpack(roots[0]);scope=[root[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')]
   # Only assignment/author metadata is selected; quantities, amounts and submitted text are absent.
   rows=db.execute("SELECT r.id,r.object_id,r.kind,json_extract(r.payload,'$.created_by') actor,json_extract(r.payload,'$.data.assignee') assignee,json_extract(r.payload,'$.data.status') status,json_extract(r.payload,'$.data.case_object_id') case_id,h.current_id FROM records r LEFT JOIN heads h ON h.object_id=r.object_id WHERE r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=? AND r.kind IN ('ticket','evidence_request','submission','late_submission','typed_material') AND json_extract(r.payload,'$.data.case_object_id')=? LIMIT 1501",[*scope,root['object_id']]).fetchall()
   if len(rows)>1500:return False
   meta=[{'id':r['id'],'object_id':r['object_id'],'kind':r['kind'],'created_by':r['actor'],'data':{'case_object_id':r['case_id'],'assignee':r['assignee'],'status':r['status']}} for r in rows]
   projection=object.__new__(workbench.Projection);projection.db=db;projection.user=user;projection.warehouse=True;projection.rows={r['id']:r for r in meta};current={r['current_id'] for r in rows};projection.heads={r['object_id']:r for r in meta if r['id'] in current}
   return projection.root_allowed(root)
 def _snapshot(self,user,ident):
  start=time.monotonic();src=sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True);src.row_factory=sqlite3.Row;src.execute('PRAGMA query_only=ON');src.execute('BEGIN');src.set_authorizer(forbid_write);src.set_progress_handler(lambda:int(time.monotonic()-start>self.timeout),500)
  target=None
  try:
   # Scope predicate is part of the FIRST business-record query. Never probe a foreign ID globally.
   rows=src.execute('''SELECT r.payload FROM records r JOIN heads h ON h.current_id=r.id WHERE r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) AND (r.id=? OR r.object_id=? OR (r.kind IN ('draft','imported') AND json_extract(r.payload,'$.data.charge_id')=?) OR (r.kind='request' AND json_extract(r.payload,'$.data.sho_id')=?) OR (r.kind='work' AND json_extract(r.payload,'$.data.operation_id')=?)) LIMIT 3''',(user['tenant_id'],user['organization_id'],user['id'],ident,ident,ident,ident,ident)).fetchall()
   if not rows:return None,None,'NOT_FOUND_IN_AUTHORIZED_SCOPE'
   if len(rows)>1:return None,None,'AMBIGUOUS_RELATION'
   target=c.unpack(rows[0]);scope=[target[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')]
   records=src.execute('SELECT payload FROM records WHERE tenant_id=? AND organization_id=? AND customer_id=? AND warehouse_id=? ORDER BY rowid LIMIT ?',[*scope,self.max_rows+1]).fetchall()
   if len(records)>self.max_rows:return None,None,'QUERY_LIMIT_EXCEEDED'
   mem=sqlite3.connect(':memory:',isolation_level=None);mem.row_factory=sqlite3.Row
   for row in src.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'").fetchall():mem.execute(row['sql'])
   # Existing projections operate on a private scope-filtered snapshot, not a second business DB.
   payloads=[json.loads(x[0]) for x in records];ids={r['id'] for r in payloads};objects={r['object_id'] for r in payloads}
   for r in payloads:mem.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?)',(r['id'],r['object_id'],r['kind'],r['version'],r['tenant_id'],r['organization_id'],r['customer_id'],r['warehouse_id'],r['parent_id'],c.canonical(r)))
   for r in src.execute('SELECT h.object_id,h.current_id FROM heads h JOIN records r ON r.id=h.current_id WHERE r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=?',scope):
    if r['current_id'] in ids:mem.execute('INSERT INTO heads VALUES(?,?)',tuple(r))
   for r in src.execute('SELECT k.* FROM business_keys k JOIN heads h ON h.object_id=k.object_id JOIN records r ON r.id=h.current_id WHERE r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=?',scope):
    if r['object_id'] in objects:mem.execute('INSERT INTO business_keys VALUES(?,?,?)',tuple(r))
   for r in src.execute('SELECT source_id,target_id,relation FROM edges e JOIN records r ON r.id=e.source_id WHERE r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=?',scope):
    if r[0] in ids and r[1] in ids:mem.execute('INSERT INTO edges VALUES(?,?,?)',tuple(r))
   for r in src.execute("SELECT seq,e.payload FROM events e WHERE json_extract(e.payload,'$.scope.tenant_id')=? AND json_extract(e.payload,'$.scope.organization_id')=? AND json_extract(e.payload,'$.scope.customer_id')=? AND json_extract(e.payload,'$.scope.warehouse_id')=? ORDER BY seq LIMIT ?",[*scope,self.max_rows*3]):
    if json.loads(r[1]).get('record_id') in ids:mem.execute('INSERT INTO events VALUES(?,?)',tuple(r))
   for r in src.execute('SELECT * FROM grants WHERE user_id=?',(user['id'],)):mem.execute('INSERT INTO grants VALUES(?,?,?)',tuple(r))
   for r in src.execute('SELECT u.id,u.role,u.tenant_id,u.organization_id,s.active FROM users u JOIN user_status s ON s.user_id=u.id WHERE u.tenant_id=? AND u.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=u.id AND g.customer_id=? AND g.warehouse_id=?)',scope):
    mem.execute('INSERT INTO users VALUES(?,?,?,?,?,?)',(*r[:4],'',''))
    mem.execute('INSERT INTO user_status VALUES(?,?)',(r[0],r[4]));mem.execute('INSERT OR IGNORE INTO grants VALUES(?,?,?)',(r[0],scope[2],scope[3]))
   # Work queue is also scope-predicated before reading.
   if src.execute("SELECT 1 FROM sqlite_master WHERE name='work_queue'").fetchone():
    for r in src.execute("SELECT q.* FROM work_queue q WHERE q.tenant_id=? AND q.organization_id=? AND EXISTS(SELECT 1 FROM records r WHERE r.id=json_extract(q.payload,'$.record.id') AND r.customer_id=? AND r.warehouse_id=?)",scope):
     if json.loads(r['payload']).get('record',{}).get('id') in ids:mem.execute('INSERT INTO work_queue VALUES('+','.join('?' for _ in r)+')',tuple(r))
   mem.execute('PRAGMA query_only=ON');mem.set_authorizer(forbid_write);mem.set_progress_handler(lambda:int(time.monotonic()-start>self.timeout),500)
   return mem,target,'FOUND'
  finally:src.close()
 def call(self,user,name,arguments):
  request_id='TOOL-'+uuid.uuid4().hex;begin=time.monotonic();at=stamp();db=None;facts=[];state='QUERY_FAILED';target=None
  try:
   if name not in REGISTRY:state='TOOL_NOT_ALLOWED';return self.result(request_id,name,state,at,[])
   if user['role'] not in REGISTRY[name]['roles']:state='ACCESS_DENIED';return self.result(request_id,name,state,at,[])
   try:args=Args.model_validate(arguments)
   except ValidationError:state='INVALID_ARGUMENTS';return self.result(request_id,name,state,at,[])
   if not self.slots.acquire(blocking=False):state='QUERY_BUSY';return self.result(request_id,name,state,at,[])
   try:
    if user['role']=='WAREHOUSE':
     check=self.warehouse_case_authorized if name=='get_case_overview' else self.warehouse_target_authorized
     if not check(user,args.identifier):state='ACCESS_DENIED_OR_UNRESOLVED';return self.result(request_id,name,state,at,[])
    db,target,state=self._snapshot(user,args.identifier)
    if state!='FOUND':return self.result(request_id,name,state,at,[])
    original_target=target
    p=workbench.Projection(db,user)
    kinds=REGISTRY[name]['kinds']
    def fee_to_case(r):
     if r['kind']=='case':return r
     cases=[x for x in p.heads.values() if x['kind']=='case' and x['data'].get('charge_object_id')==r['object_id']]
     return cases[0] if len(cases)==1 else None
    if name in ('get_case_overview','get_handoff_status') and target['kind'] in ('draft','imported'):target=fee_to_case(target)
    if name in ('get_quote_history','get_application_detail','get_fulfillment_records','get_coverage_findings') and target and target['kind'] in ('draft','imported','case'):
     charge=c.get(db,user,target['data']['charge_version_id']) if target['kind']=='case' else target
     key='quote_id' if name=='get_quote_history' else 'request_id'
     target=c.get(db,user,charge['data'][key])
    if not target or target['kind'] not in kinds:state='RELATION_NOT_RESOLVED';return self.result(request_id,name,state,at,[])
    if not c.permitted(db,user,target):state='ACCESS_DENIED';return self.result(request_id,name,state,at,[])
    def add(r,field,value,label=None):
     if len(facts)<24:
      fact={'fact_id':'BF-'+c.sha([request_id,r['id'],field])[:16],'field':field,'label':label or LABELS.get(field,field),'value':value,'record_id':r['object_id'],'version_id':r['id'],'version':r['version'],'source_hash':r['sha256'],'updated_at':r['created_at'],'queried_at':at,'source_kind':r['kind']};facts.append(fact)
    def fields(r,keys):
     for k in keys:add(r,k,r['data'].get(k))
    if name=='get_case_overview':
     root=p.root(target['object_id']);v=p.build(root,True)
     for k in ('status','owner_role','missing','next_step','done','stale'):add(root,k,v.get(k))
     if user['role']!='WAREHOUSE':
      for k in ('current_input_id','current_run_id'):add(root,k,v.get(k))
      add(root,'audit',v['dimensions']['audit']);add(root,'evidence_version_count',len(v['input_versions']))
     add(root,'pending_tasks',len(v['tasks']))
    elif name=='get_fee_detail':
     fields(target,('origin','charge_id','fee_qty','unit_price','amount_ex_tax','currency','status'));add(target,'amount_semantics','原始费用金额保留；更正声明单列，不将版本相加')
     case=fee_to_case(target)
     if case:
      v=p.build(p.root(case['object_id']),True);add(case,'reported_correction',v['amount']['reported_correction'] if v['amount'] else None);add(case,'case_id',case['object_id'])
    elif name=='get_audit_history':
     case=fee_to_case(target)
     if not case:state='DATA_NOT_CONNECTED';return self.result(request_id,name,state,at,[])
     v=audit.view(db,user,case)
     for r in v['runs'][-args.limit:]:
      add(r,'audit_result',r['data']['result']['audit_result']);add(r,'input_id',r['data']['input_id']);add(r,'is_current',r['id']==case['data']['run_id']);add(r,'rule_version',r['data'].get('rule_version',r['data']['result'].get('rule_version','未存储为独立字段')));add(r,'findings',[f['code'] for f in r['data']['result']['findings']])
     add(case,'pending_reaudit',v['pending_reaudit']);add(case,'stale_sources',bool(v['stale_sources']))
    elif name=='get_application_detail':
     fields(target,('sho_id','requested_qty','status','requested_at','origin'))
     if user['role']!='WAREHOUSE':fields(target,('quote_id',))
     add(target,'work_count',sum(x['kind']=='work' and x['data'].get('request_object_id')==target['object_id'] for x in p.heads.values()))
    elif name=='get_fulfillment_records':
     work=[target] if target['kind']=='work' else [r for r in p.heads.values() if r['kind']=='work' and r['data'].get('request_object_id')==target['object_id']]
     for r in work[:args.limit]:fields(r,('operation_id','completed_qty','status','completed_at','quantity_validation'));add(r,'has_revision',bool(r['parent_id']))
     if not work:state='DATA_INCOMPLETE'
    elif name=='get_quote_history':
     from app.quote_applicability import for_record
     q,qs,applicability=for_record(db,user,original_target,args.limit)
     add(q,'quote_applicability',applicability)
     for r in qs:fields(r,('status','unit_price','currency','valid_from','valid_to','business_authorization'));add(r,'is_current_version',p.heads[r['object_id']]['id']==r['id'])
    elif name=='get_coverage_findings':
     rs=[r for r in p.heads.values() if r['kind']=='coverage_finding' and (r['object_id']==target['object_id'] or r['data'].get('request_object_id')==target['object_id'] or r['data'].get('coverage_run_id')==target['id'])]
     for r in rs[:args.limit]:fields(r,('result_category','review_status','coverage_run_id','operation_id'));add(r,'current',coverage.run_current(db,user,c.get(db,user,r['data']['coverage_run_id'])))
     if not rs:state='DATA_NOT_CONNECTED'
    elif name=='get_handoff_status':
     if target['kind']=='case':
      v=p.build(p.root(target['object_id']),True)
      for pack in v['handoffs'][-args.limit:]:
       r=c.get(db,user,pack['id']);add(r,'package_status',pack['package_receipt']);add(r,'is_current',pack['current']);add(r,'export',pack['export']);add(r,'items',pack['items'])
      if not v['handoffs']:state='DATA_NOT_CONNECTED'
     else:
      v=handoff.view(db,user,target);add(target,'receipt_status',v['receipt_status']);add(target,'export_status',v['export_status']);add(target,'is_current',handoff.pack_current(db,user,target))
    required={'completed_qty','amount_ex_tax','unit_price','currency','requested_qty','current_input_id','current_run_id'}
    if any(f['value'] is None and f['field'] in required for f in facts):state='DATA_INCOMPLETE'
    return self.result(request_id,name,state,at,facts)
   finally:self.slots.release()
  except (sqlite3.OperationalError,TimeoutError):state='QUERY_TIMEOUT';return self.result(request_id,name,state,at,[])
  except HTTPException:state='ACCESS_DENIED_OR_UNRESOLVED';return self.result(request_id,name,state,at,[])
  finally:
   if db:db.close()
   self.log({'request_id':request_id,'user_id':user['id'],'role':user['role'],'tool':name,'status':state,'returned_facts':len(facts),'latency_ms':round((time.monotonic()-begin)*1000,3),'at':at})
 def result(self,rid,name,status,at,facts):
  value=ToolResult(request_id=rid,tool=name,status=status,queried_at=at,facts=facts).model_dump();self.issued[rid]=c.sha(value);return value

class BusinessFact(BaseModel):
 model_config=ConfigDict(extra='forbid',strict=True)
 fact_id:str
 field:str
 label:str
 value:JsonValue
 record_id:str
 version_id:str
 version:int
 source_hash:str=Field(pattern=r'^[a-f0-9]{64}$')
 updated_at:str
 queried_at:str
 source_kind:str

class ToolResult(BaseModel):
 model_config=ConfigDict(extra='forbid')
 request_id:str
 tool:str
 status:str
 queried_at:str
 facts:list[BusinessFact]=Field(max_length=24)
 read_only:bool=True
 scope:str='AUTHORIZED_LOCAL_SYNTHETIC_DATA_ONLY'
 financial_approval:str='NOT_GRANTED'
