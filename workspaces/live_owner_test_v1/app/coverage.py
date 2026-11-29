"""Deterministic, scoped work-to-charge reconciliation. No amounts are generated."""
import csv,io,json,sqlite3
from datetime import date
from typing import Literal
from collections import Counter
from pydantic import Field,model_validator
from fastapi import Request,Query,HTTPException
from fastapi.responses import Response
from . import core as c,schemas as m,upstream as u,billing,operations

POLICY='work-to-charge-single-event-v1'
CATEGORIES=('COVERED','NO_MATCH_IN_SNAPSHOT','MULTIPLE_CANDIDATES','AMBIGUOUS_RELATION','UNSUPPORTED_OR_INELIGIBLE','DATA_SCOPE_INCOMPLETE')
LABELS=dict(zip(CATEGORIES,('已找到明确费用','当前快照未找到费用，待核实','多笔费用候选','关联不明确','不支持或不具候选资格','数据范围不足或查询未完成')))
KINDS=('customer','quote','rate_policy','request','line','work','draft','imported','correction','disposition','resolution_verification','import_batch')
class Scope(m.Strict):
 customer_id:str=Field(max_length=120)
 warehouse_id:str=Field(max_length=100)
 period_start:date
 period_end:date
 native_complete:bool=False
 imported_complete:bool=False
 source_notes:str=Field(min_length=8,max_length=800)
 synthetic_ack:Literal[True]
 import_batch_ids:list[str]=Field(default_factory=list,max_length=100)
 @model_validator(mode='after')
 def valid(self):
  if self.period_end<self.period_start:raise ValueError('invalid date window')
  return self
class Execute(m.Strict):
 max_work_queries:int=Field(default=1000,ge=1,le=1000)
 max_source_records:int=Field(default=8000,ge=1,le=10000)
class Review(m.Strict):
 run_id:str=Field(max_length=120)
 decision:Literal['NEEDS_VERIFICATION','NEEDS_SOURCE_DATA','SCOPED_NOTE_RECORDED']
 conclusion:str=Field(min_length=8,max_length=1000)
 evidence_version_ids:list[str]=Field(default_factory=list,max_length=20)
class Enable(m.Strict):scope_id:str=Field(max_length=120)

def declare(db,user,f,target):
 customer=u.reference(db,user,f.customer_id,'customer');u.fresh(db,customer)
 if f.warehouse_id!=customer['warehouse_id']:c.fail('COVERAGE_WAREHOUSE_MISMATCH',422)
 for ident in f.import_batch_ids:
  batch=u.reference(db,user,ident,'import_batch');u.same(customer,batch)
 return c.add(db,user,'coverage_scope',{**f.model_dump(mode='json'),'customer_id':customer['object_id'],'policy':POLICY,'completeness_meaning':'DECLARED_SYNTHETIC_SCOPE_ONLY_NOT_REAL_WORLD_COMPLETENESS','financial_approval':'NOT_GRANTED'},customer,{'customer':customer['id']})

def snapshot(db,user,scope,maximum=10000):
 """A transaction-consistent source set. Authorization BEFORE counting or LIMIT."""
 where='r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=?'
 args=[scope[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')]
 marks=','.join('?' for _ in KINDS)
 sql=' FROM heads h JOIN records r ON r.id=h.current_id WHERE '+where+' AND r.kind IN ('+marks+')'
 count=db.execute('SELECT COUNT(*)'+sql,[*args,*KINDS]).fetchone()[0]
 if count>maximum:c.fail('COVERAGE_SOURCE_BUDGET_EXCEEDED',422)
 records=[c.unpack(x) for x in db.execute('SELECT r.payload'+sql+' ORDER BY r.id',[*args,*KINDS])]
 if any(not c.permitted(db,user,r) for r in records):c.fail('COVERAGE_SCOPE_NOT_AUTHORIZED',403)
 versions={r['id']:r for r in records}
 # Exact historical dependencies are included, even when a quote has a new head.
 for r in records:
  for key in ('quote_id','work_id','request_id','line_id','original_charge_id'):
   ident=r['data'].get(key)
   if not ident or ident in versions:continue
   dep=c.raw(db,ident)
   if dep:
    if not c.permitted(db,user,dep) or any(dep[k]!=scope[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')):c.fail('COVERAGE_CROSS_SCOPE_SOURCE',422)
    versions[dep['id']]=dep
 if len(versions)>maximum:c.fail('COVERAGE_SOURCE_BUDGET_EXCEEDED',422)
 frozen={'policy':POLICY,'scope_version_id':scope['id'],'scope':scope['data'],'records':sorted(versions.values(),key=lambda r:r['id']),'heads':sorted(r['id'] for r in records)}
 if len(c.canonical(frozen).encode())>8*1024*1024:c.fail('COVERAGE_SNAPSHOT_TOO_LARGE',422)
 return frozen,c.sha(frozen),records

def evidence(record,fields):
 base=record['data'].get('legacy_source_ref') or {'file':record['id']+'.json','sheet':record['kind'],'row':1,'sha256':record['sha256']}
 return [{**base,'object_id':record['object_id'],'object_version_id':record['id'],'record_sha256':record['sha256'],'field':k,'value':record['data'].get(k,record.get(k))} for k in fields]

def verify_ref(frozen,ref):
 row=next((x for x in frozen['records'] if x['id']==ref.get('object_version_id')),None)
 return bool(row and ref in evidence(row,[ref.get('field')]) and (ref.get('field') in row['data'] or ref.get('field') in row))

def source_state(scope,records):
 d=scope['data'];batches=[r for r in records if r['kind']=='import_batch' and r['data'].get('task',{}).get('period_start',d['period_start'])<=d['period_end'] and r['data'].get('task',{}).get('period_end',d['period_end'])>=d['period_start']]
 pending=[r['id'] for r in batches if r['data']['status']!='COMMITTED']
 selected={c0 for c0 in d['import_batch_ids']}
 missing=selected-{r['id'] for r in batches}-{r['object_id'] for r in batches}
 complete=d['native_complete'] and d['imported_complete'] and not pending and not missing
 return {'declared_complete':bool(d['native_complete'] and d['imported_complete']),'sufficient_for_limited_check':bool(complete),'pending_imports':pending,'missing_declared_batches':sorted(missing),'meaning':'仅当前合成来源声明，不保证现实费用全量完整'}

def exact_lookup(work,request,charges,by_id,window):
 exact=[];uncertain=[]
 for ch in charges:
  d=ch['data'];bound=by_id.get(d.get('work_id'));same_work=bound and bound['object_id']==work['object_id']
  same_request=d.get('request_object_id')==request['object_id']
  if not same_work and not same_request:continue
  reasons=[]
  if not same_work:reasons.append('WORK_RELATION_NOT_PROVEN')
  if not same_request:reasons.append('REQUEST_RELATION_CONFLICT')
  if d.get('work_id')!=work['id']:reasons.append('WORK_VERSION_NOT_CURRENT')
  for k,expected in [('sku',work['data']['sku']),('fee_type_code','RELABELING'),('unit','PC'),('currency','USD')]:
   if d.get(k)!=expected:reasons.append('CHARGE_'+k.upper()+'_CONFLICT')
  raw=d.get('raw_import_row',{})
  for key,expected in [('operation_id',work['data']['operation_id']),('sho_id',request['data']['sho_id'])]:
   if key in raw and raw[key]!=expected:reasons.append('RAW_'+key.upper()+'_NOT_PROVEN')
  if not window[0]<=d.get('charge_date','')<=window[1]:reasons.append('CHARGE_OUTSIDE_WINDOW')
  item={'object_id':ch['object_id'],'version_id':ch['id'],'origin':d['origin'],'charge_id':d.get('charge_id',ch['object_id']),'relation':'EXACT_SOURCE_LINK' if not reasons else 'CANDIDATE_ONLY','reasons':reasons}
  (uncertain if reasons else exact).append(item)
 return exact,uncertain

def execute(db,user,f,scope):
 frozen,digest,records=snapshot(db,user,scope,f.max_source_records)
 business_key=c.sha([scope['id'],digest,POLICY,f.model_dump()])
 previous=db.execute("SELECT object_id FROM business_keys WHERE namespace='coverage_run' AND key=?",(business_key,)).fetchone()
 if previous:return c.get(db,user,previous[0],'coverage_run',current=True)
 d=scope['data'];by_id={r['id']:r for r in frozen['records']};reqs={r['object_id']:r for r in records if r['kind']=='request'}
 works=[r for r in records if r['kind']=='work'];charges=[r for r in records if r['kind'] in ('draft','imported')]
 selected=[w for w in works if w['data'].get('request_object_id') not in reqs or d['period_start']<=reqs[w['data']['request_object_id']]['data']['service_day']<=d['period_end']]
 selected.sort(key=lambda w:w['object_id']);state=source_state(scope,records);findings=[];queried=0
 for work in selected:
  req=reqs.get(work['data'].get('request_object_id'));missing=[];refs=evidence(work,['operation_id','sku','status','completed_qty','completed_at','quantity_validation'])
  if req:
   refs+=evidence(req,['sho_id','sku','requested_qty','service_day','status','quote_id','line_id'])
   try:
    check,_,q,_=billing.inspect(db,user,req['object_id'])
    refs+=evidence(q,['unit_price','unit','currency','valid_from','valid_to','status','policy','demo_policy_ack'])
    missing=[x['code'] for x in check['checks'] if not x['ok'] and x['id']!='existing_charge_source']
   except HTTPException as ex:missing=['SOURCE_NOT_VERIFIABLE:'+str(ex.detail)]
   lines=[x for x in records if x['kind']=='line' and x['data'].get('request_object_id')==req['object_id']]
   if len(lines)!=1 or lines[0]['id']!=req['data']['line_id'] or lines[0]['data'].get('sku')!=req['data']['sku'] or lines[0]['data'].get('requested_qty')!=req['data']['requested_qty']:missing.append('SINGLE_CONSISTENT_REQUEST_LINE_REQUIRED')
   for line in lines:refs+=evidence(line,['request_object_id','sku','requested_qty'])
  else:missing=['REQUEST_NOT_VERIFIABLE']
  status='NOT_QUERIED';exact=[];uncertain=[];corrections=[];error=None
  if missing:category='UNSUPPORTED_OR_INELIGIBLE';explanation='作业未满足当前单次完整履约合成资格；不判断漏计。'
  elif queried>=f.max_work_queries:category='DATA_SCOPE_INCOMPLETE';explanation='逐作业查询预算不足，本条未执行查询。'
  else:
   queried+=1
   try:
    exact,uncertain=exact_lookup(work,req,charges,by_id,(d['period_start'],d['period_end']))
    status='FOUND' if exact or uncertain else 'NOT_FOUND'
    related={x['version_id'] for x in exact+uncertain}
    for corr in [r for r in records if r['kind']=='correction' and r['data'].get('original_charge_id') in related]:
     disp=next((r for r in records if r['kind']=='disposition' and r['data'].get('correction_id')==corr['id']),None)
     verified=bool(disp and disp['data']['status']=='CLOSED' and disp['data'].get('verification_id'))
     corrections.append({'version_id':corr['id'],'object_id':corr['object_id'],'original_charge_id':corr['data']['original_charge_id'],'relation':'CORRECTION_NOT_ADDITIONAL_CHARGE','verified_process':verified})
     refs+=evidence(corr,['original_charge_id','amount_ex_tax','external_charge_id','document_ref'])
    for item in exact+uncertain:refs+=evidence(by_id[item['version_id']],['request_object_id','work_id','sku','fee_type_code','unit','currency','charge_date','amount_ex_tax','origin'])
    if len(exact)>1:category='MULTIPLE_CANDIDATES';explanation='多条独立费用来源候选；不确定重复收费，不合计金额。'
    elif uncertain or any(not x['verified_process'] for x in corrections):category='AMBIGUOUS_RELATION';explanation='存在未证实的来源关系、旧版本或待核验更正；需人工核实。'
    elif exact:category='COVERED';explanation='已找到一条精确关联费用；金额与授权仍须独立核验。'
    elif not state['sufficient_for_limited_check']:category='DATA_SCOPE_INCOMPLETE';explanation='本次查无匹配，但来源范围不足，不认定未计费。'
    else:category='NO_MATCH_IN_SNAPSHOT';explanation='本次核查的数据范围内未找到对应费用记录，疑似未计费，待财务核实。'
   except (RuntimeError,sqlite3.Error):
    category='DATA_SCOPE_INCOMPLETE';status='QUERY_FAILED';error='READ_QUERY_FAILED';explanation='查询发生错误，本条不能认定查无费用。'
  refs=[dict(t) for t in {c.canonical(x):x for x in refs}.values()]
  if not all(verify_ref(frozen,x) for x in refs):c.fail('COVERAGE_INVALID_EVIDENCE',422)
  findings.append({'work_object_id':work['object_id'],'work_version_id':work['id'],'request_object_id':req['object_id'] if req else None,'operation_id':work['data']['operation_id'],'result_category':category,'query_status':status,'query_error':error,'query_sources':['GENERATED_CURRENT_HEADS','IMPORTED_CURRENT_HEADS'],'query_scope':{k:scope[k] for k in ('customer_id','warehouse_id')},'candidate_charges':exact+uncertain,'related_corrections':corrections,'independent_charge_count':len(exact),'missing_conditions':missing,'evidence_refs':refs,'explanation':explanation,'needs_human':category!='COVERED','potential_unbilled':category=='NO_MATCH_IN_SNAPSHOT','financial_approval':'NOT_GRANTED','source_state':state})
 counts={k:sum(r['result_category']==k for r in findings) for k in CATEGORIES};incomplete=any(r['query_status']=='QUERY_FAILED' for r in findings) or any(r['query_status']=='NOT_QUERIED' and not r['missing_conditions'] for r in findings)
 run=c.add(db,user,'coverage_run',{'scope_id':scope['id'],'policy':POLICY,'snapshot':frozen,'snapshot_hash':digest,'budget':f.model_dump(),'query_count':queried,'total_work':len(findings),'excluded_outside_window':len(works)-len(selected),'eligible_work':sum(not x['missing_conditions'] for x in findings),'counts':counts,'status':'PARTIAL' if incomplete else 'COMPLETED','source_state':state,'financial_approval':'NOT_GRANTED'},scope,{'scope':scope['id']})
 for data in findings:c.add(db,user,'coverage_finding',{**data,'coverage_run_id':run['id'],'review_status':'PENDING','financial_approval':'NOT_GRANTED'},scope,{'run':run['id'],'work':data['work_version_id']})
 db.execute('INSERT INTO business_keys VALUES(?,?,?)',('coverage_run',business_key,run['object_id']))
 return run

def run_current(db,user,run):
 scope=c.raw(db,run['data']['scope_id'])
 if not scope or any(scope[k]!=user[k] for k in ('tenant_id','organization_id')) or not db.execute('SELECT 1 FROM grants WHERE user_id=? AND customer_id=? AND warehouse_id=?',(user['id'],scope['customer_id'],scope['warehouse_id'])).fetchone():return False
 try:_,digest,_=snapshot(db,user,scope)
 except HTTPException:return False
 return digest==run['data']['snapshot_hash']

def review(db,user,f,finding):
 run=c.get(db,user,f.run_id,'coverage_run')
 if run['id']!=finding['data']['coverage_run_id']:c.fail('CROSS_COVERAGE_RUN',422)
 if not run_current(db,user,run):c.fail('COVERAGE_REVIEW_STALE')
 frozen=run['data']['snapshot'];allowed={r['id'] for r in frozen['records']}
 if not set(f.evidence_version_ids)<=allowed:c.fail('COVERAGE_REFERENCE_NOT_IN_SNAPSHOT',422)
 previous=finding['data'].get('latest_review_id')
 note=c.add(db,user,'coverage_review',{**f.model_dump(),'finding_id':finding['id'],'finding_object_id':finding['object_id'],'snapshot_hash':run['data']['snapshot_hash'],'financial_approval':'NOT_GRANTED','meaning':'核实意见不改变覆盖分类，不是收费批准'},finding,{'finding':finding['id'],'run':run['id'],**{f'source_{i}':v for i,v in enumerate(f.evidence_version_ids)}})
 return c.add(db,user,'coverage_finding',{**finding['data'],'latest_review_id':note['id'],'review_status':f.decision},finding,{'review':note['id'],'run':run['id'],'work':finding['data']['work_version_id']},parent=finding)

def enable(db,user,f,period):
 scope=u.reference(db,user,f.scope_id,'coverage_scope');u.same(scope,period)
 if any(scope['data'][k]!=period['data'][k] for k in ('period_start','period_end')):c.fail('COVERAGE_PERIOD_WINDOW_MISMATCH',422)
 return c.add(db,user,'billing_period',{**period['data'],'coverage_required':True,'coverage_scope_id':scope['id']},period,{'coverage_scope':scope['id']},parent=period)

def period_status(db,user,period):
 required=bool(period['data'].get('coverage_required'));ident=period['data'].get('coverage_scope_id')
 if not ident:return {'required':False,'status':'NOT_CHECKED','meaning':'原费用资料检查不代表作业覆盖通过。','run_id':None}
 runs=[r for r in c.all_heads(db,user,'coverage_run') if r['data']['scope_id']==ident]
 run=runs[-1] if runs else None
 if not run:return {'required':required,'status':'NOT_CHECKED','run_id':None}
 valid=run_current(db,user,run);d=run['data'];clear=valid and d['status']=='COMPLETED' and d['source_state']['sufficient_for_limited_check'] and d['total_work']>0 and d['counts']['COVERED']==d['total_work']
 return {'required':required,'status':'SCOPED_COVERAGE_CLEAR' if clear else 'STALE' if not valid else 'NEEDS_VERIFICATION','run_id':run['id'],'snapshot_hash':d['snapshot_hash'],'counts':d['counts'],'source_state':d['source_state'],'total_work':d['total_work'],'financial_approval':'NOT_GRANTED'}

def view(db,user,run):
 findings=[r for r in c.all_heads(db,user,'coverage_finding') if r['data']['coverage_run_id']==run['id']]
 return {'record':run,'current':run_current(db,user,run),'findings':findings,'labels':LABELS}

def install(app,path):
 def allowed(request):
  user=app.state.authenticate(request)['user']
  if user['role'] not in ('FINANCE','SUPERVISOR'):c.fail('ROLE_FORBIDDEN',403)
  return user
 @app.get('/api/v2/coverage')
 def catalog(request:Request):
  user=allowed(request);db=c.connect(path)
  try:
   db.execute('BEGIN')
   return {'scopes':c.all_heads(db,user,'coverage_scope'),'runs':[{**r,'data':{k:v for k,v in r['data'].items() if k!='snapshot'}} for r in c.all_heads(db,user,'coverage_run')],'labels':LABELS}
  finally:db.close()
 @app.get('/api/v2/coverage/runs/{ident}')
 def report(ident:str,request:Request,category:str='',offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=50)):
  user=allowed(request);db=c.connect(path)
  try:
   db.execute('BEGIN');run=u.reference(db,user,ident,'coverage_run');v=view(db,user,run)
   if category and category not in CATEGORIES:c.fail('INVALID_COVERAGE_CATEGORY',422)
   found=[x for x in v['findings'] if not category or x['data']['result_category']==category]
   return {**v,'findings':found[offset:offset+limit],'finding_total':len(found),'record':{**run,'data':{k:v for k,v in run['data'].items() if k!='snapshot'}}}
  finally:db.close()
 @app.get('/api/v2/coverage/runs/{ident}/export.csv')
 def export(ident:str,request:Request):
  user=allowed(request);db=c.connect(path)
  try:
   db.execute('BEGIN');run=u.reference(db,user,ident,'coverage_run');v=view(db,user,run);out=io.StringIO();w=csv.writer(out)
   w.writerow(['run_id','snapshot_hash','current','work_id','work_version','category','query_status','candidate_charge_ids','correction_ids_not_added','source_complete','explanation','financial_approval'])
   for r in v['findings']:
    d=r['data'];row=[run['id'],run['data']['snapshot_hash'],v['current'],d['work_object_id'],d['work_version_id'],d['result_category'],d['query_status'],'|'.join(x['version_id'] for x in d['candidate_charges']),'|'.join(x['version_id'] for x in d['related_corrections']),d['source_state']['sufficient_for_limited_check'],d['explanation'],'NOT_GRANTED'];w.writerow(["'"+str(x) if str(x).startswith(('=','+','-','@')) else x for x in row])
   return Response('\ufeff'+out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="work-charge-coverage.csv"'})
  finally:db.close()
