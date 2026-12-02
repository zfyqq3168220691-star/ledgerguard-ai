import time,threading,copy
from fastapi import HTTPException
from app import core as c
from business_ai.tools import Tools,REGISTRY
from evidence_agent.query_guard import scope_manifest
from .contracts import Policy,TaskInput,contract,FEE,APP,WORK,QUOTE,AUDIT,CASE,COV,HAND
from .sources import identity,normalize,reverse_candidates,checked
from .verifier import verify
from .storage import Store
from .scope_integrity import read_scope,apply_scope,outcome,ROLES
from . import responsibility as responsibility_reader
ORDER=[FEE,APP,QUOTE,WORK,AUDIT,CASE,COV,HAND,responsibility_reader.READ]
MESSAGES={'COMPLETED':'本次所选目标的必需证据契约已满足；不表示收费获批或案件结案。','PARTIAL':'部分目标已取得有效证据，仍有目标缺少必要事实，请查看下方缺口。','INSUFFICIENT_EVIDENCE':'已取得部分来源，但当前证据或业务含义不足以满足所选目标。','CONFLICTING_EVIDENCE':'取得的明确来源存在阻断差异，请由业务人员核对；系统不会改账。','STALE_SOURCE':'来源版本或上游依据已变化，旧证据不能直接满足当前目标。','DATA_UNAVAILABLE':'当前授权工具或数据不足，无法取得必需字段；不代表记录在其他范围不存在。','PERMISSION_DENIED':'所选目标中存在当前身份无权读取的部分，仅显示获准内容。','AMBIGUOUS_RELATION':'存在多个候选或关联不明，系统未自动确定收费归属。','BUDGET_EXHAUSTED':'达到固定查询或时间上限，未取得的目标保持未完成。','INVALID_TASK':'任务或目标不合法，请使用明确编号及支持的目标。'}
class Engine:
 def __init__(self,path,store_path,policy=None,clock=time.monotonic,rate_limit=12):
  if not 1<=rate_limit<=60:raise ValueError('TASK_RATE_LIMIT_INVALID')
  self.rate_limit=rate_limit
  self.path=path;self.store=Store(store_path);self.policy=policy or Policy();self.clock=clock;self.lock=threading.RLock();self.tools=Tools(path,lambda e:None);self.slots=threading.BoundedSemaphore(2);self.requests={}
 def execute(self,user,inp,key):
  if not isinstance(inp,TaskInput):inp=TaskInput.model_validate(inp)
  scope=identity(self.path,user);fp=c.sha(inp.model_dump(mode='json'))
  with self.lock:
   old=self.store.cached(user,scope,key,fp)
   if old:return self.read(user,old['task_id'])
   now=self.clock();calls=self.requests.setdefault(self.store.owner(user),[]);calls[:]=[t for t in calls if now-t<60]
   if len(calls)>=self.rate_limit:raise HTTPException(429,'TASK_RATE_LIMIT')
   if not self.slots.acquire(False):raise HTTPException(429,'TASK_BUSY')
   calls.append(now)
  try:
   result=self._execute(user,scope,inp)
   with self.lock:
    old=self.store.cached(user,scope,key,fp)
    if old:return self.read(user,old['task_id'])
    self.store.add(user,scope,key,fp,result)
   return result
  finally:self.slots.release()
 def _execute(self,user,scope,inp):
  started=self.clock();p=self.policy;task_id=c.uid('TASK');con=contract(inp,task_id);manifest=scope_manifest(self.path,user);facts=[];queries=[];seen=set();budget=False;responsibility_result=None
  private_goals={'EVIDENCE_RESPONSIBILITY','SCOPE_PROVENANCE'};private_only=all(g.value in private_goals for g in inp.goals) and user['role'] not in ROLES
  root={'status':'ACCESS_DENIED','identifier':inp.target_identifier} if private_only else normalize(self.path,user,inp.target_identifier,self.tools);root_issue=None if root['status']=='FOUND' else root['status'];target=root.get('normalized_identifier',inp.target_identifier);charge_target=root.get('charge_identifier');request_target=root.get('request_identifier');candidates=[]
  if 'EVIDENCE_RESPONSIBILITY' in {g.value for g in inp.goals} and user['role'] not in responsibility_reader.ROLES:
   responsibility_result=responsibility_reader.empty('PERMISSION_DENIED','PERMISSION_RESTRICTED');queries.append({'tool':responsibility_reader.READ,'identifier':inp.target_identifier,'status':'ACCESS_DENIED','returned_fields':0,'counted_query':False})
  wanted={f['tool'] for g in con['goals'] for f in g['required_facts']}
  def guard():
   if identity(self.path,user)!=scope:raise HTTPException(401,'TASK_SCOPE_CHANGED')
   if scope_manifest(self.path,user)!=manifest:raise HTTPException(409,'TASK_SOURCE_CHANGED_DURING_QUERY')
  reserved_scope=1 if inp.scope_integrity.required and inp.scope_integrity.reference_id else 0
  def room():return sum(q['counted_query'] for q in queries)<p.max_queries-reserved_scope and self.clock()-started<p.max_seconds
  if not root_issue and root.get('kind') in ('work','request') and (FEE in wanted or AUDIT in wanted or CASE in wanted or HAND in wanted):
   guard();rev=reverse_candidates(self.path,user,root,p);queries.append({'tool':'existing_relation_mapping','identifier':inp.target_identifier,'status':rev['status'],'returned_fields':0,'counted_query':True});candidates=rev['candidates']
   if rev['status']=='FOUND':charge_target=candidates[0]['identifier']
   else:root_issue=rev['status']
  plan=[name for name in ORDER if name in wanted]
  for name in plan:
   if name==responsibility_reader.READ and responsibility_result and responsibility_result['status']=='PERMISSION_DENIED':continue
   if root['status']!='FOUND':break
   # Unresolved financial candidate cannot be replaced by arbitrary selection.
   if root_issue in ('AMBIGUOUS_RELATION','RELATION_NOT_RESOLVED','ACCESS_DENIED') and name in (FEE,AUDIT,CASE,HAND):
    status='ACCESS_DENIED' if root_issue=='ACCESS_DENIED' else root_issue
    queries.append({'tool':name,'status':status,'identifier':target,'returned_fields':0,'counted_query':False});continue
   if name!=responsibility_reader.READ and user['role'] not in REGISTRY[name]['roles']:
    queries.append({'tool':name,'identifier':target,'status':'ACCESS_DENIED','returned_fields':0,'counted_query':False});continue
   if not room():budget=True;break
   guard()
   if name==responsibility_reader.READ:
    responsibility_result=responsibility_reader.read(self.path,user,inp.target_identifier,self.tools,max_sources=8 if inp.scope_integrity.required else p.max_records)
    rr=responsibility_result;queries.append({'tool':name,'identifier':inp.target_identifier,'status':'ACCESS_DENIED' if rr['status']=='PERMISSION_DENIED' else 'FOUND' if rr['facts'] else 'NOT_FOUND_IN_AUTHORIZED_SCOPE','returned_fields':len(rr['facts']),'counted_query':rr['counted_query'],'request_id':c.uid('RESP_READ') if rr['counted_query'] else None})
    if rr['status']=='BUDGET_EXHAUSTED':budget=True
    facts.extend(rr['facts']);guard();continue
   ident=charge_target if name in (FEE,AUDIT,CASE,HAND) and charge_target else request_target if name in (APP,WORK,QUOTE,COV) and request_target else target
   cache_key=(scope,manifest,name,ident,p.per_query_limit)
   if cache_key in seen:continue
   seen.add(cache_key)
   before=self.clock();result=self.tools.call(user,name,{'identifier':ident,'limit':p.per_query_limit})
   entry={'tool':name,'identifier':ident,'status':result['status'],'returned_fields':len(result['facts']),'counted_query':True,'request_id':result['request_id'],'elapsed_ms':round((self.clock()-before)*1000,3)};queries.append(entry)
   try:checked_facts=checked(self.path,user,self.tools,result)
   except Exception:entry['status']='INVALID_SOURCE_RESULT';checked_facts=[]
   for f in checked_facts:
    if f['version_id'] not in {x['version_id'] for x in facts} and len({x['version_id'] for x in facts})>=p.max_records:budget=True;continue
    if not any(x['version_id']==f['version_id'] and x['field']==f['field'] and x['value']==f['value'] for x in facts):facts.append(f)
   guard()
  if self.clock()-started>=p.max_seconds:budget=True
  if inp.scope_integrity.required and self.clock()-started>=p.max_seconds:
   scope_result=outcome('SCOPE_UNAVAILABLE','QUERY_LIMIT_REACHED','任务总时间上限已达到，范围条件未核验。');budget=True
  else:
   guard();scope_result=read_scope(self.path,user,inp.scope_integrity,root,self.tools);guard()
  if 'SCOPE_PROVENANCE' in {g.value for g in inp.goals}:facts.extend(scope_result.get('provenance',{}).get('facts',[]))
  if self.clock()-started>=p.max_seconds:budget=True
  versions={f['version_id'] for f in facts};proofs=scope_result['proofs']
  quote_refs={r['version_id'] for f in facts if f['field']=='quote_applicability' for r in f['value']['source_references']}
  # A derived explanation does not get an uncounted allowance for its source chain.
  if len(versions|quote_refs)>p.max_records:
   budget=True;facts=[f for f in facts if f['field']!='quote_applicability'];versions={f['version_id'] for f in facts}
  else:versions|=quote_refs
  responsibility_proofs=responsibility_result['proofs'] if responsibility_result else []
  if len(versions|{f['version_id'] for f in proofs+responsibility_proofs})>p.max_records:
   budget=True
   # Never return an uncited truncated timeline as a full responsibility chain.
   if responsibility_result:
    responsibility_result=responsibility_reader.empty('BUDGET_EXHAUSTED','SOURCE_RECORD_BUDGET_EXCEEDED');responsibility_proofs=[];facts=[f for f in facts if f['field'] not in responsibility_reader.FIELDS];versions={f['version_id'] for f in facts}
  if len(versions|{f['version_id'] for f in proofs})>p.max_records:
   scope_result=outcome('SCOPE_PARTIAL','QUERY_LIMIT_REACHED','返回来源版本数达到上限，范围证明不能按完整采用。',proofs=proofs[:max(0,p.max_records-len(versions))],query_counted=scope_result['query_counted'],query_executed=scope_result['query_executed']);budget=True
  if inp.scope_integrity.required:
   queries.append({'tool':'scope_integrity_read','identifier':inp.scope_integrity.reference_id,'status':'FOUND' if scope_result['query_executed'] and scope_result['proofs'] else 'NOT_FOUND_IN_AUTHORIZED_SCOPE' if scope_result['query_executed'] else 'ACCESS_DENIED' if scope_result.get('permission_restricted') else 'NOT_EXECUTED','scope_status':scope_result['status'],'counted_query':scope_result['query_counted'],'returned_fields':sum(len(x['fields']) for x in scope_result['proofs']),'request_id':c.uid('SCOPE_READ') if scope_result['query_counted'] else None})
  report=verify(con,facts,queries,plan,budget,root_issue)
  quote_context=[f['value'] for f in facts if f['field']=='quote_applicability']
  if quote_context:report['quote_applicability']=quote_context[0]
  if report['task_status']=='COMPLETED' and not all(g['goal_satisfied'] for g in report['goals']):raise AssertionError('FALSE_COMPLETION_BLOCKED')
  report.update(task_id=task_id,contract=con,created_at=c.now(),mode='DETERMINISTIC_NO_LLM',summary=MESSAGES[report['task_status']],evidence=facts,query_plan=plan,queries=queries,candidates=candidates,source_manifest=manifest,scope_hash=scope,policy=p.model_dump(),tool_calls=sum(q['counted_query'] for q in queries),physical_tool_calls=sum(q.get('request_id') is not None for q in queries),deduplicated_query_plan=True,elapsed_ms=round((self.clock()-started)*1000,3),model_calls=0,new_api_cost_usd='0',historical_snapshot=False)
  report=apply_scope(report,scope_result,budget);report['summary']=MESSAGES[report['task_status']]
  if responsibility_result:report['responsibility_chain']=responsibility_result
  report['responsibility_proofs']=responsibility_proofs
  if report['task_status']=='PARTIAL' and report['goal_satisfaction']['satisfied']==report['goal_satisfaction']['required']:report['summary']='已满足所选子目标，但本次要求的范围条件未满足，任务仍未完成。'
  if inp.scope_integrity.required and not scope_result['scope_verified']:report['summary']+=' '+scope_result['message']
  if report['task_status']=='COMPLETED' and (not all(g['goal_satisfied'] for g in report['goals']) or inp.scope_integrity.required and not scope_result['scope_verified']):raise AssertionError('SCOPE_FALSE_COMPLETION_BLOCKED')
  guard()
  return report
 def read(self,user,ident):
  scope=identity(self.path,user);r=self.store.get(user,scope,ident)
  # Current role/assignment is checked again, including original evidence tool permissions.
  for q in r['queries']:
   if not q.get('returned_fields'):continue
   if q['tool'] in REGISTRY and user['role'] not in REGISTRY[q['tool']]['roles']:raise HTTPException(404,'TASK_TOOL_ACCESS_CHANGED')
   if user['role']=='WAREHOUSE' and q['tool']==CASE and not self.tools.warehouse_case_authorized(user,q['identifier']):raise HTTPException(404,'TASK_ASSIGNMENT_CHANGED')
  if r.get('responsibility_chain') and user['role'] not in responsibility_reader.ROLES:raise HTTPException(404,'RESPONSIBILITY_ACCESS_CHANGED')
  # Current scoped source metadata is revalidated before any stored values are returned.
  result={'facts':[{k:f[k] for k in ('fact_id','field','label','value','record_id','version_id','version','source_hash','updated_at','queried_at','source_kind')} for f in r['evidence'] if not f.get('transformation')]}
  from evidence_agent.query_guard import verify_sources
  try:verify_sources(self.path,user,result)
  except Exception:raise HTTPException(404,'TASK_SOURCES_NO_LONGER_ACCESSIBLE') from None
  quote_proofs=r.get('quote_applicability',{}).get('source_references',[])
  if r.get('scope_integrity',{}).get('proofs') or r.get('responsibility_proofs') or quote_proofs:
   if user['role'] not in ROLES:raise HTTPException(404,'SCOPE_PROOF_NOT_ACCESSIBLE')
   import sqlite3
   with sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True) as db:
    for proof in r.get('scope_integrity',{}).get('proofs',[])+r.get('responsibility_proofs',[])+quote_proofs:
     row=db.execute("SELECT json_extract(r.payload,'$.sha256') FROM records r WHERE r.id=? AND r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id)",(proof['version_id'],user['tenant_id'],user['organization_id'],user['id'])).fetchone()
     if not row or row[0]!=proof['source_hash']:raise HTTPException(404,'SCOPE_PROOF_NOT_ACCESSIBLE')
  changed=scope_manifest(self.path,user)!=r['source_manifest'];r=copy.deepcopy(r);r['historical_snapshot']=True;r['original_task_status']=r['task_status'];r['current_source_status']='STALE_SNAPSHOT' if changed else 'UNCHANGED_SNAPSHOT'
  if changed:r.update(task_status='STALE_SOURCE',summary='该任务基于历史快照；授权范围内业务来源已变化，请新建核查，旧报告保留。')
  if 'completion_semantics' in r:
   r['original_completion_semantics']=copy.deepcopy(r['completion_semantics']);r['completion_semantics']['TASK_COMPLETED']=r['task_status']=='COMPLETED'
  if 'scope_integrity' in r:
   r['original_scope_status']=r['scope_integrity']['status']
   if changed and r['scope_integrity']['status']!='SCOPE_NOT_REQUIRED':
    r['scope_integrity'].update(status='SCOPE_STALE',scope_verified=False,reason_code='HISTORY_SOURCE_CHANGED',message='这是执行时的范围证明；当前来源已变化，需要新建核验。')
    r['completion_semantics']['scope_condition_satisfied']=False
  if changed and r.get('responsibility_chain'):
   r['responsibility_chain']['original_status']=r['responsibility_chain']['status'];r['responsibility_chain']['status']='STALE_SOURCE';r['responsibility_chain']['current_view_warning']='原执行时责任记录；当前来源已变化，请重新核查。'
  if changed and r.get('scope_integrity',{}).get('provenance'):
   p=r['scope_integrity']['provenance'];p['original_technical_status']=p['technical_status'];p['technical_status']='STALE'
  return r
 def history(self,user):
  scope=identity(self.path,user);out=[]
  for r in self.store.list(user,scope):
   try:x=self.read(user,r['task_id'])
   except HTTPException:continue
   out.append({k:x[k] for k in ('task_id','contract','task_status','created_at','summary','historical_snapshot','current_source_status')})
  return out
