"""Explicit opt-in scope proof from existing immutable coverage metadata. No business writes."""
import json,sqlite3,time
from pathlib import Path
from fastapi import HTTPException
from app import core as c,coverage
ROLES=('FINANCE','SUPERVISOR')
MEANING='仅核验已声明的合成来源范围及当前快照，不证明现实WMS全量、收费正确或正式批准。'
def outcome(status,reason,message,**extra):
 return {'status':status,'reason_code':reason,'message':message,'scope_verified':status=='SCOPE_VERIFIED','query_counted':False,'query_executed':False,'proofs':[],'meaning':MEANING,**extra}
def not_required():return outcome('SCOPE_NOT_REQUIRED','TASK_DOES_NOT_REQUIRE_SCOPE','本次契约没有范围完整性要求；这不表示整个业务范围已核验完整。')
def proof(r,fields):
 return {'record_id':r['object_id'],'version_id':r['id'],'version':r['version'],'source_type':r['kind'],'source_hash':r['sha256'],'source_url':'/api/v2/records/'+r['id'],'fields':{k:r['data'].get(k) for k in fields}}
def valid_record(r):return r['sha256']==c.sha({k:v for k,v in r.items() if k!='sha256'})
def _read_scope(path,user,request,root,tools):
 if not request.required:return not_required()
 if user['role'] not in ROLES:return outcome('SCOPE_UNAVAILABLE','PERMISSION_RESTRICTED','当前角色不能读取财务范围证明；未查询其他范围是否存在。',permission_restricted=True)
 if request.organization_id and request.organization_id!=user['organization_id']:return outcome('SCOPE_UNAVAILABLE','PERMISSION_RESTRICTED','请求的组织范围不属于当前身份；未查询外部范围。',permission_restricted=True)
 if not request.reference_id:return outcome('SCOPE_UNKNOWN','SCOPE_REFERENCE_REQUIRED','已找到记录不等于范围完整；请明确选择一个已保存的范围核查运行。')
 if root.get('status')!='FOUND':return outcome('SCOPE_UNAVAILABLE','TARGET_SCOPE_UNRESOLVED','当前授权范围无法确认任务对象，不能为其套用其他范围证明。')
 db=None;began=time.monotonic()
 try:
  db,r,state=tools._snapshot(user,request.reference_id)
  base={'query_counted':True,'query_executed':state in ('FOUND','NOT_FOUND_IN_AUTHORIZED_SCOPE'),'queried_at':c.now()}
  if state!='FOUND':return outcome('SCOPE_UNAVAILABLE','QUERY_LIMIT_REACHED' if state=='QUERY_LIMIT_EXCEEDED' else 'SOURCE_NOT_ACCESSIBLE','当前授权范围未能提供范围证明；不会推断隐藏来源。',**base)
  if r['kind']=='coverage_finding':run=c.get(db,user,r['data']['coverage_run_id'],'coverage_run')
  elif r['kind']=='coverage_run':run=r
  elif r['kind']=='coverage_scope':return outcome('SCOPE_UNKNOWN','NO_EXECUTED_SCOPE_SNAPSHOT','只有声明，没有所选执行快照，不能证明范围核查完成。',proofs=[proof(r,('native_complete','imported_complete','period_start','period_end'))],**base)
  else:return outcome('SCOPE_UNAVAILABLE','UNSUPPORTED_SCOPE_SOURCE','需要已有覆盖范围运行/发现作为依据；不能以任意记录替代。',**base)
  sc=c.get(db,user,run['data']['scope_id'],'coverage_scope');proofs=[proof(sc,('native_complete','imported_complete','period_start','period_end','import_batch_ids','completeness_meaning')),proof(run,('snapshot_hash','status','query_count','total_work','eligible_work','source_state','budget'))]
  base.update(proofs=proofs)
  if not valid_record(sc) or not valid_record(run) or c.sha(run['data']['snapshot'])!=run['data']['snapshot_hash']:return outcome('SCOPE_CONFLICTING','SOURCE_INTEGRITY_MISMATCH','范围记录或快照完整性依据不一致，不能使用。',**base)
  target=root['record'];scope_keys=('tenant_id','organization_id','customer_id','warehouse_id')
  if any(sc[k]!=target[k] or run[k]!=sc[k] for k in scope_keys):return outcome('SCOPE_CONFLICTING','TASK_AND_PROOF_SCOPE_DIFFER','已获准来源的客户/仓库范围与任务对象不一致，不能交叉证明。',**base)
  if request.warehouse_id and request.warehouse_id!=sc['warehouse_id']:return outcome('SCOPE_CONFLICTING','REQUESTED_WAREHOUSE_DIFFERS','请求仓库与所选运行不一致。',**base)
  if request.period_start and (request.period_start,request.period_end)!=(sc['data']['period_start'],sc['data']['period_end']):return outcome('SCOPE_CONFLICTING','REQUESTED_PERIOD_DIFFERS','请求期间与所选快照不一致；本原型不会假定更小或更大范围同样完整。',**base)
  if request.snapshot_id and request.snapshot_id!=run['data']['snapshot_hash']:return outcome('SCOPE_CONFLICTING','REQUESTED_SNAPSHOT_DIFFERS','请求快照指纹与实际保存运行不同。',**base)
  if request.source_version and request.source_version!=run['id']:return outcome('SCOPE_STALE','REQUESTED_SOURCE_VERSION_DIFFERS','任务要求的来源版本不是所选运行版本。',**base)
  if not coverage.run_current(db,user,run):return outcome('SCOPE_STALE','SCOPE_SNAPSHOT_STALE','当前业务来源已变化，旧范围运行不能证明现在的范围完整。',**base)
  current_scope={k:sc[k] for k in scope_keys};current_scope.update(period_start=sc['data']['period_start'],period_end=sc['data']['period_end'],snapshot_id=run['data']['snapshot_hash'],source_version=run['id'],fee_type='RELABELING')
  base['declared_scope']=current_scope
  # Target membership is proven within this exact snapshot, not guessed from customer alone.
  data=target['data'];req=data.get('request_object_id')
  if target['kind']=='request':req=target['object_id']
  if target['kind']=='case':req=c.get(db,user,data['charge_version_id'])['data'].get('request_object_id')
  reqrec=next((x for x in run['data']['snapshot']['records'] if x['kind']=='request' and x['object_id']==req),None) if req else None
  if request.application_id and (not reqrec or request.application_id not in (reqrec['id'],reqrec['object_id'],reqrec['data']['sho_id'])):return outcome('SCOPE_CONFLICTING','APPLICATION_RELATION_DIFFERS','指定申请与该任务的明确关联不一致。',**base)
  if req and (not reqrec or not sc['data']['period_start']<=reqrec['data']['service_day']<=sc['data']['period_end']):return outcome('SCOPE_PARTIAL','TARGET_OUTSIDE_PROVEN_SNAPSHOT','此范围快照没有覆盖任务申请对应的业务日期。',**base)
  d=run['data'];ss=d['source_state'];exhaustive=d['status']=='COMPLETED' and d['query_count']==d['eligible_work']==d['total_work']
  base['checks']={'declaration_complete':ss['declared_complete'],'source_state_sufficient':ss['sufficient_for_limited_check'],'no_pending_imports':not ss['pending_imports'],'no_missing_declared_batches':not ss['missing_declared_batches'],'snapshot_current':True,'query_exhaustiveness':exhaustive,'target_relation_confirmed':bool(reqrec) if req else True,'source_integrity':True,'record_coverage':{'queried':d['query_count'],'eligible':d['eligible_work'],'total':d['total_work']}}
  if not exhaustive:return outcome('SCOPE_PARTIAL','COVERAGE_QUERY_NOT_EXHAUSTIVE','逐作业查询存在未查询、不支持或截断部分，首个命中不能代表全部范围。',**base)
  if not ss['sufficient_for_limited_check']:return outcome('SCOPE_PARTIAL','SOURCE_SCOPE_DECLARATION_INCOMPLETE','已找到对应费用，但原生/导入来源声明或批次依据不足，不能确认指定范围完整。',**base)
  if d['total_work']==0:return outcome('SCOPE_UNKNOWN','EMPTY_SCOPE_NEEDS_REVIEW','当前声明快照没有核查对象，不能把空返回自动解释为现实完整。',**base)
  return outcome('SCOPE_VERIFIED','DECLARED_SYNTHETIC_SCOPE_VERIFIED','所选合成范围声明、来源快照、对象关联和查询穷尽条件已核验；不证明现实数据无遗漏或收费获批。',**base)
 except (HTTPException,sqlite3.Error,TimeoutError,KeyError,ValueError):return outcome('SCOPE_UNAVAILABLE','SOURCE_READ_OR_VALIDATION_FAILED','范围证明当前不可读取或核验，请有权人员检查来源。',query_counted=True,query_executed=False)
 finally:
  if db:db.close()

def read_scope(path,user,request,root,tools):
 result=_read_scope(path,user,request,root,tools)
 p={'version':'scope-provenance-7.2b-p0-v1','declaration_status':'NOT_AVAILABLE','technical_status':'NOT_REQUIRED' if not request.required else 'UNAVAILABLE','business_confirmation_status':'NOT_AVAILABLE','independent_verification_status':'NOT_AVAILABLE','independent_basis':'No independent external source or business signoff is available','expected_record_count':request.expected_record_count,'expected_count_source':'TASK_REQUEST_ASSERTION_NOT_INDEPENDENT_SOURCE' if request.expected_record_count is not None else 'NOT_RECORDED','count_unit':'CURRENT_WORK_EVENTS_IN_DECLARED_PERIOD','observed_record_count':None,'facts':[],'financial_approval':'NOT_GRANTED'}
 result['provenance']=p
 if not request.required or user['role'] not in ROLES or not result['proofs']:return result
 try:
  with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
   db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON');records=[c.get(db,user,x['version_id']) for x in result['proofs']]
   sc=next(r for r in records if r['kind']=='coverage_scope');run=next((r for r in records if r['kind']=='coverage_run'),None)
   if not valid_record(sc) or run and not valid_record(run):raise ValueError('Invalid source hash')
   p.update(declaration_status='SOURCE_DECLARED',declaration_id=sc['id'],scope_id=sc['object_id'],declaration_source='EXISTING_COVERAGE_SCOPE_RECORD',declared_by=sc.get('created_by'),declared_role=sc.get('created_role'),declared_at=sc['created_at'],source_version=sc['id'],declared_boundary={**{k:sc[k] for k in ('organization_id','customer_id','warehouse_id')},'period_start':sc['data']['period_start'],'period_end':sc['data']['period_end'],'scope_level':'WAREHOUSE_PERIOD'},native_complete=sc['data']['native_complete'],imported_complete=sc['data']['imported_complete'],source_hash=sc['sha256'],source_url='/api/v2/records/'+sc['id'],completeness_basis='SOURCE_SELF_DECLARATION_PLUS_LOCAL_SNAPSHOT_CONSISTENCY_NOT_EXTERNAL_COMPLETENESS',requested_boundary=request.model_dump(),business_confirmation_reason='No business signoff field or authorized confirmation workflow in current scope schema')
   p['technical_status']='DECLARED_ONLY' if not run else {'SCOPE_VERIFIED':'TECHNICALLY_VERIFIED','SCOPE_PARTIAL':'PARTIALLY_VERIFIED','SCOPE_UNKNOWN':'PARTIALLY_VERIFIED','SCOPE_STALE':'STALE','SCOPE_CONFLICTING':'CONFLICTING','SCOPE_UNAVAILABLE':'UNAVAILABLE'}.get(result['status'],'UNAVAILABLE')
   if run:
    snap=run['data']['snapshot'];heads=set(snap['heads']);reqs={r['object_id']:r for r in snap['records'] if r['kind']=='request' and r['id'] in heads};works=[r for r in snap['records'] if r['kind']=='work' and r['id'] in heads and (r['data'].get('request_object_id') not in reqs or sc['data']['period_start']<=reqs[r['data']['request_object_id']]['data']['service_day']<=sc['data']['period_end'])]
    observed=len(works);p.update(observed_record_count=observed,stored_run_count=run['data']['total_work'],source_snapshot_id=run['data']['snapshot_hash'],run_version=run['id'],snapshot_manifest_hash=run['data']['snapshot_hash'],checks=result.get('checks',{}),count_matches_snapshot=observed==run['data']['total_work'],expected_count_matches=None if request.expected_record_count is None else observed==request.expected_record_count)
    if observed!=run['data']['total_work'] or request.expected_record_count is not None and request.expected_record_count!=observed:
     result.update(status='SCOPE_CONFLICTING',scope_verified=False,reason_code='RECORD_COUNT_MISMATCH',message='声明/请求的作业数量与保存快照不一致；不能证明范围完整。');p['technical_status']='CONFLICTING'
   if (request.warehouse_ids and request.warehouse_ids!=[sc['warehouse_id']]) or request.requested_scope_level!='WAREHOUSE_PERIOD':
    result.update(status='SCOPE_CONFLICTING',scope_verified=False,reason_code='REQUESTED_SCOPE_NOT_SUPPORTED',message='当前证明仅覆盖单客户、单仓库及声明期间，不能扩大到多仓库或其他范围层级。');p['technical_status']='OUT_OF_SCOPE'
   requested_satisfied=(not request.business_confirmation_required and not request.independent_verification_required)
   if not requested_satisfied:
    result.update(status='SCOPE_PARTIAL',scope_verified=False,reason_code='BUSINESS_OR_INDEPENDENT_CONFIRMATION_UNAVAILABLE',message='技术条件可以单独核对，但当前没有独立外部核验或正式业务范围确认依据；请求的更高层确认未满足。')
   from .responsibility import project_fact
   p['facts']=[project_fact(sc,'provenance_declaration',{'id':sc['id'],'actor':sc.get('created_by'),'at':sc['created_at']} if sc.get('created_by') and sc.get('created_at') and sc.get('created_role') else None),project_fact(sc,'provenance_technical_verified',p['technical_status']=='TECHNICALLY_VERIFIED'),project_fact(sc,'provenance_request_satisfied',requested_satisfied)]
 except (HTTPException,sqlite3.Error,KeyError,StopIteration,ValueError):
  result.update(status='SCOPE_UNAVAILABLE',scope_verified=False,reason_code='PROVENANCE_READ_FAILED',message='声明来源当前不能安全核验。');p.update(technical_status='UNAVAILABLE',facts=[])
 return result
def apply_scope(report,scope,budget=False):
 previous=report['task_status'];report['goal_task_status']=previous;report['scope_integrity']=scope
 if scope['status']!='SCOPE_NOT_REQUIRED' and not scope['scope_verified']:
  if previous=='PERMISSION_DENIED' or scope.get('permission_restricted'):status='PERMISSION_DENIED'
  elif budget or previous=='BUDGET_EXHAUSTED':status='BUDGET_EXHAUSTED'
  elif previous=='STALE_SOURCE' or scope['status']=='SCOPE_STALE':status='STALE_SOURCE'
  elif previous=='AMBIGUOUS_RELATION':status=previous
  elif previous=='CONFLICTING_EVIDENCE' or scope['status']=='SCOPE_CONFLICTING':status='CONFLICTING_EVIDENCE'
  elif previous=='DATA_UNAVAILABLE':status=previous
  else:status='PARTIAL' if report['goal_satisfaction']['satisfied'] else 'INSUFFICIENT_EVIDENCE'
  report['task_status']=status
  report['gaps'].append({'goal_id':'SCOPE_INTEGRITY','source_type':'coverage_scope','field':'scope_integrity','fact_found':bool(scope['proofs']),'fact_valid':False,'evidence_ids':[p['version_id'] for p in scope['proofs']],'reason':scope['reason_code'],'attempted_source':'scope_integrity_read','can_query_more':scope['reason_code']=='SCOPE_REFERENCE_REQUIRED','requires_human':True,'version_requirement':'CURRENT_SCOPE_SNAPSHOT'})
 report['completion_semantics']={'version':'evidence-completion-7.2a.1-v1','QUERY_EXECUTED':any(q.get('counted_query') and q['status'] in ('FOUND','DATA_INCOMPLETE','NOT_FOUND_IN_AUTHORIZED_SCOPE') for q in report['queries']) or scope['query_executed'],'RECORD_MATCHED':bool(report['evidence']),'EVIDENCE_VALID':report['fact_coverage']['valid'],'GOAL_SATISFIED':report['goal_satisfaction'],'scope_requirement_applies':scope['status']!='SCOPE_NOT_REQUIRED','scope_condition_satisfied':scope['status'] in ('SCOPE_VERIFIED','SCOPE_NOT_REQUIRED'),'TASK_COMPLETED':report['task_status']=='COMPLETED','financial_approval':'NOT_GRANTED'}
 return report
