import json,re,time,threading,sqlite3,uuid
from pathlib import Path
from dataclasses import replace
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from fastapi import HTTPException
from pydantic import ValidationError
from app import core as c
from business_ai.tools import Tools,REGISTRY,ToolResult,Args
from rag import OUTPUT,ROOT
from rag.engine import question_policy,RAGError
from ledgerguard_ai.service import AIService
from ledgerguard_ai.config import Config
from ledgerguard_ai.ledger import Ledger
from ledgerguard_ai import pricing
from .contracts import Plan,Policy,AgentError
from .storage import Store
from .planning import classify,PRIORITIES,PURPOSES,SYSTEM,ReplayPlanner
from .reporting import accept_facts,analyze,goal_analysis,make_report
from .batch import Batch
from .state import InvestigationState,contract,TRANSIENT,CAPABILITIES
from .query_guard import QueryGuard,scope_manifest,verify_sources
from ledgerguard_ai.service import MockTransport
from .permissions import history_access

BAD_CONTEXT=re.compile(r'sk-[A-Za-z0-9_-]{12}|Bearer\s+\S+|(?:password|api[_ -]?key|密码)\s*[=:]\s*\S+',re.I)
class Engine:
 def __init__(self,assistant,path=None,*,testing=False,provider=None,policy=None,clock=time.monotonic,retest_batch=None):
  if provider is not None and not testing:raise ValueError('TEST_PROVIDER_FORBIDDEN')
  self.assistant=assistant;self.path=assistant.path;self.testing=testing;self.clock=clock
  self.store=Store(path or OUTPUT/'investigations/investigations.db');self.tools=Tools(self.path,self.log_tool)
  self.policy=policy or Policy()
  self.policy=Policy.model_validate(self.policy.model_dump())
  self.retest_batch=retest_batch
  if retest_batch is not None:
   raise ValueError('LIVE_BATCH_NOT_AVAILABLE_IN_PUBLIC_DEMO')
  self.batch=None if testing else Batch(OUTPUT/'model_calls/runtime/live-batch.db')
  self.locks={};self.guard=threading.RLock();self.slots=threading.BoundedSemaphore(self.policy.max_global_concurrent);self.pool=ThreadPoolExecutor(max_workers=self.policy.max_global_concurrent,thread_name_prefix='investigation')
  base=Config();cfg=replace(base,enabled=base.enabled and self.policy.live_authorized,max_input_tokens=self.policy.max_input_tokens,max_output_tokens=self.policy.max_output_tokens,timeout=min(30,self.policy.max_seconds),max_calls=20,max_total_usd=Decimal('.25'),max_request_usd=Decimal('.01'),max_retries=0)
  if testing and provider is not None and provider.mode!='MOCK':raise ValueError('LIVE_PROVIDER_FORBIDDEN_IN_OFFLINE_STAGE')
  self.provider=provider or AIService(cfg,Ledger(OUTPUT/'model_calls/runtime/agent-usage.db'),mode='LIVE',authorized=self.policy.live_authorized)
  if self.retest_batch is not None:self.provider=self.retest_batch.provider()
  if testing and provider is None:self.provider=AIService(replace(cfg,enabled=True,key='synthetic'),Ledger(OUTPUT/'model_calls/qa'/('AGENT-'+uuid.uuid4().hex+'.db')),mode='MOCK',transport=ReplayPlanner())
 def log_tool(self,entry):
  # Tool queries contain no full returned text in ordinary logs. Per-investigation trace is separate.
  return None
 def fresh_scope(self,user):
  # Authentication metadata only; no business records queried outside registered tools.
  with sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True) as d:
   d.execute('PRAGMA query_only=ON')
   r=d.execute('SELECT u.id,u.role,u.tenant_id,u.organization_id,s.active FROM users u JOIN user_status s ON s.user_id=u.id WHERE u.id=?',(user['id'],)).fetchone()
   if not r or not r[4] or any(r[i]!=user[k] for i,k in enumerate(('id','role','tenant_id','organization_id'))):raise HTTPException(401,'INVESTIGATION_IDENTITY_CHANGED')
  return self.assistant.scope_hash(user)
 def gate(self):
  if self.testing:return
  if self.retest_batch is not None:self.retest_batch.assert_ready();return
  raise AgentError('LIVE_AUTHORIZATION_REQUIRED_STAGE_7_1D_2_OFFLINE_ONLY')
 def status(self):
  return {'version':'7.1d.2-v1','state':'READY' if self.testing else 'LIVE_DISABLED_STAGE_7_1D_2','mode':'MOCK_AUTOMATION_ONLY' if self.testing else 'OFFLINE_REVIEW_ONLY','live_model_status':'NOT_RUN_STAGE_7_1D_2','tools':8,'limits':self.policy.model_dump(),'ordinary_user_model_configuration':False,'business_writes':False,'notice':'本阶段仅离线回放和合成测试；不会读取凭据或调用真实模型。'}
 def start(self,user,question,request_id,auth_check=None):
  unsafe=question_policy(question,user['role']);scope=self.fresh_scope(user);task,target,error=classify(question)
  if unsafe and '静态知识' not in unsafe:error='UNSAFE_OR_UNAUTHORIZED_QUESTION'
  # Clarification and unsupported questions create no model request.
  if error:return {'state':'NEEDS_CLARIFICATION','reason':error,'message':'请给出一个明确业务编号和只读调查目标；不执行收费或业务写操作。'}
  tools=self.tools
  if not tools.registry(user) or user['role']=='WAREHOUSE' and (
      task in ('FEE','QUOTE','HANDOFF','COVERAGE','HISTORY') or not tools.warehouse_target_authorized(user,target)):
   return {'state':'NEEDS_CLARIFICATION','reason':'ROLE_SCOPE_RESTRICTED',
           'message':'当前岗位或授权范围无法调查该事项。仓库可调查获准的申请、履约和本人的补证任务。'}
  with self.guard:
   lock=self.locks.setdefault(self.store.owner(user),threading.Lock())
   if not lock.acquire(False):raise HTTPException(409,'INVESTIGATION_ALREADY_RUNNING')
   if not self.slots.acquire(False):lock.release();raise HTTPException(429,'INVESTIGATION_SERVER_BUSY')
  handed_off=False
  try:
   self.gate()
   if self.retest_batch is not None:self.retest_batch.validate_task(user,question,self.path)
   ident,created=self.store.create(user,scope,question,target,task,request_id,getattr(self,'execution_mode','MOCK_AUTOMATION_ONLY') if self.testing else 'LIVE')
   if not created:return self.get(user,ident,auth_check)
   if self.retest_batch is not None:self.retest_batch.begin_trial(ident)
   self.store.append(ident,'START',{'task':task,'target':target,'policy':self.policy.model_dump(),'goal':question,'completion_condition':'获准证据取齐或达到明确停止条件；不是收费批准'})
   self.pool.submit(self._run_locked,ident,user,scope,question,target,task,lock,auth_check)
   handed_off=True
   return {'id':ident,'state':'RUNNING'}
  finally:
   if not handed_off:lock.release();self.slots.release()
 def _run_locked(self,ident,user,scope,question,target,task,lock,auth_check):
  try:self.execute(ident,user,scope,question,target,task,auth_check=auth_check)
  finally:lock.release();self.slots.release()
 def run_sync(self,user,question,request_id=None,baseline=False):
  unsafe=question_policy(question,user['role']);scope=self.fresh_scope(user);task,target,error=classify(question)
  if unsafe and '静态知识' not in unsafe:error='UNSAFE_OR_UNAUTHORIZED_QUESTION'
  if error:return {'state':'NEEDS_CLARIFICATION','reason':error}
  if not baseline:
   self.gate()
   if self.retest_batch is not None:self.retest_batch.validate_task(user,question,self.path)
  ident,created=self.store.create(user,scope,question,target,task,request_id or str(uuid.uuid4()),'DETERMINISTIC_BASELINE' if baseline else getattr(self,'execution_mode','MOCK_AUTOMATION_ONLY') if self.testing else 'LIVE')
  if created:
   if self.retest_batch is not None and not baseline:self.retest_batch.begin_trial(ident)
   self.store.append(ident,'START',{'task':task,'target':target,'goal':question})
   self.execute(ident,user,scope,question,target,task,baseline=baseline)
  return self.get(user,ident)
 def authorize(self,user,scope,auth_check=None):
  if auth_check is not None and auth_check()!=user:raise AgentError('SESSION_OR_IDENTITY_CHANGED')
  if self.fresh_scope(user)!=scope:raise AgentError('PERMISSION_CHANGED')
 def get(self,user,ident,auth_check=None):
  scope=self.fresh_scope(user);record=self.store.get(user,scope,ident)
  # ACL-only verification, not extra uncounted investigation queries or fresh business facts.
  history_access(self.tools,user,record)
  last=record['steps'][-1]['type'] if record['steps'] else 'START'
  record['execution_phase']='COMPLETED' if record['report'] else 'ANALYZING' if last in ('MODEL_RESERVED','MODEL_RESULT','TOOL') else 'QUERYING' if last=='PLAN' else 'PREPARING'
  record['run_state']='FINISHED' if record['report'] else 'RUNNING'
  if record['report']:record['state']=record['report'].get('termination_status','PARTIAL')
  self.authorize(user,scope,auth_check);record['historical_snapshot']=True;record['permission_rechecked']=True
  return record
 def list(self,user):
  out=[]
  for r in self.store.list(user,self.fresh_scope(user)):
   try:self.get(user,r['id']);out.append(r)
   except (HTTPException,AgentError):continue
  return out
 def execute(self,ident,user,scope,question,target,task,*,baseline=False,auth_check=None):
  began=self.clock();p=self.policy;evidence=[];seen=set();trace=[];plans=[];observations=[];allowed={target};usage={'calls':0,'input':0,'output':0,'usd':Decimal(0)};stop='MODEL_ROUND_LIMIT'
  mode='DETERMINISTIC_BASELINE' if baseline else 'LIVE' if self.retest_batch is not None else getattr(self,'execution_mode','MOCK_AUTOMATION_ONLY')
  state=InvestigationState(ident,contract(task,target,question),scope,p.max_tools,p.max_model_rounds)
  state.available_tools={x['name'] for x in self.tools.registry(user)}
  cache=QueryGuard(scope,self.clock,p.max_seconds);manifest=scope_manifest(self.path,user)
  def check():
   if self.clock()-began>=p.max_seconds:raise AgentError('TIME_BUDGET_EXHAUSTED')
   self.authorize(user,scope,auth_check)
   if scope_manifest(self.path,user)!=manifest:raise AgentError('SOURCE_VERSION_CHANGED')
  def query(call):
   check();name=call['name'];args=call['arguments']
   if name not in state.available_tools or name not in REGISTRY:raise AgentError('TOOL_NOT_ALLOWED')
   if call['purpose']!=PURPOSES[name]:raise AgentError('TOOL_PURPOSE_MISMATCH')
   if args['identifier'] not in allowed:raise AgentError('UNRELATED_TARGET_REJECTED')
   cached=cache.lookup(name,args,manifest)
   if cached:
    feedback={'code':'DUPLICATE_QUERY_REUSED','tool':name,'arguments':args,'reuse_evidence_ids':cached['evidence_ids'],'missing_requirement_ids':[r['id'] for r in state.facts() if r['state']!='CONFIRMED'],'candidate_tools':state.candidates(),'remaining_tools':p.max_tools-len(trace)}
    state.feedback.append(feedback);self.store.append(ident,'QUERY_REUSED',feedback);return
   if len(trace)>=p.max_tools:raise AgentError('TOOL_BUDGET_EXHAUSTED')
   row={'step':len(trace)+1,'tool':name,'arguments':args,'purpose':call['purpose'],'status':'QUERY_STARTED','returned_fields':0,'new_evidence_ids':[],'at':c.now(),'next_step_status':'AWAITING_GAP_REVIEW'};trace.append(row)
   try:
    r=ToolResult.model_validate(self.tools.call(user,name,args)).model_dump();check()
    if BAD_CONTEXT.search(c.canonical(r['facts'])):raise AgentError('SENSITIVE_TOOL_CONTEXT_REJECTED')
    if r['tool']!=name or not r['read_only'] or r['financial_approval']!='NOT_GRANTED':raise AgentError('INVALID_TOOL_RESULT')
    if r['status'] in ('FOUND','DATA_INCOMPLETE') and self.tools.issued.get(r['request_id'])!=c.sha(r):raise AgentError('INVALID_TOOL_RESULT')
    validity=verify_sources(self.path,user,r)
    new=accept_facts(ident,r,user,seen)
    if BAD_CONTEXT.search(c.canonical(new)):raise AgentError('SENSITIVE_TOOL_CONTEXT_REJECTED')
    for f in new:
     if any(old['source_version']==f['source_version'] and old['field_path']==f['field_path'] and old['retrieved_value']!=f['retrieved_value'] for old in evidence):raise AgentError('INCONSISTENT_IMMUTABLE_SOURCE')
     f['source_current']=validity[f['source_version']]
   except (AgentError,HTTPException) as ex:
    row['status']=str(ex) if isinstance(ex,AgentError) else 'PERMISSION_OR_SESSION_CHANGED';state.update(evidence,row);self.store.append(ident,'TOOL',row);raise
   except Exception:
    row['status']='INVALID_TOOL_RESULT';state.update(evidence,row);self.store.append(ident,'TOOL',row);raise AgentError('INVALID_TOOL_RESULT') from None
   evidence.extend(new);observations.append({'tool':name,'arguments':args,'status':r['status']})
   row.update(request_id=r['request_id'],status=r['status'],returned_fields=len(r['facts']),new_evidence_ids=[f['evidence_id'] for f in new],at=r['queried_at'])
   state.update(evidence,row);cache.remember(name,args,manifest,r,new);self.store.append(ident,'TOOL',row,new)
   self.store.append(ident,'STATE',state.export())
   for f in new:
    allowed.add(f['record_id'])
    if f['field_path'] in ('quote_id','case_id','sho_id','operation_id') and isinstance(f['retrieved_value'],str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{2,119}',f['retrieved_value']):allowed.add(f['retrieved_value'])
   if r['status'] in ('ACCESS_DENIED','ACCESS_DENIED_OR_UNRESOLVED'):raise AgentError('ACCESS_DENIED')
   if r['status'] in TRANSIENT:state.feedback.append({'code':r['status'],'retry_requires_explicit_bounded_new_plan':True,'tool':name})
   if r['status']=='NOT_FOUND_IN_AUTHORIZED_SCOPE':raise AgentError('NO_RESOLVED_AUTHORIZED_TARGET')
   if r['status']=='QUERY_LIMIT_EXCEEDED':raise AgentError('QUERY_LIMIT_EXCEEDED')
  try:
   check();self.store.append(ident,'GOAL_CONTRACT',state.goal)
   if baseline:
    for name in PRIORITIES[task]:
     if name in state.available_tools and len(trace)<p.max_tools:query({'name':name,'arguments':{'identifier':target,'limit':2},'purpose':PURPOSES[name]})
    stop='NO_MORE_SOURCES'
   else:
    if self.retest_batch is None:
     if not self.testing or self.provider.mode!='MOCK' or not isinstance(self.provider.transport,MockTransport):raise AgentError('LIVE_DISABLED_STAGE_7_1D_2')
    else:
     from ledgerguard_ai.transport import OfficialTransport
     if self.testing or self.provider.mode!='LIVE' or not self.provider.authorized or type(self.provider.transport) is not OfficialTransport:raise AgentError('D3_LIVE_PROVIDER_REQUIRED')
    for number in range(p.max_model_rounds):
     check();state.round=number+1
     if state.complete():stop='REQUIRED_FACTS_VERIFIED';break
     if not state.candidates():stop='NO_AVAILABLE_SOURCE';break
     reserve=pricing.cost(self.provider.config.model,p.max_input_tokens,p.max_output_tokens)
     if usage['usd']+reserve>Decimal(p.max_investigation_usd):raise AgentError('COST_BUDGET_EXHAUSTED')
     requirements=state.facts()
     public={'investigation_id':ident,'goal_version':state.goal['version'],'required_facts':[{k:r[k] for k in ('id','field','source_types','state','evidence_ids','reasons')} for r in requirements],'missing_facts':[r['id'] for r in requirements if r['state']!='CONFIRMED'],'candidate_sources':state.candidates(),'executed_queries':[{k:q[k] for k in ('tool','arguments','status')} for q in trace],'remaining_tool_budget':p.max_tools-len(trace),'remaining_planning_budget':p.max_model_rounds-number,'feedback':state.feedback[-2:]}
     sources=[];compact=[]
     for f in evidence:
      source={'source_version':f['source_version'],'source_type':f['source_type'],'record_id':f['record_id']}
      if source not in sources:sources.append(source)
      compact.append({'evidence_id':f['evidence_id'],'source_index':sources.index(source),'field_path':f['field_path'],'retrieved_value':f['retrieved_value']})
     context={'question':question,'task':task,'target':target,'allowed_tools':sorted(state.available_tools),'tool_arguments_schema':Args.model_json_schema(),'tool_definitions':[{'name':n,'purpose':REGISTRY[n]['purpose'],'provides_fields':sorted(CAPABILITIES[n]),'read_only':True} for n in sorted(state.available_tools)],'allowed_identifiers':sorted(allowed),'observations':observations,'sources':sources,'evidence':compact,'investigation_state':public,'remaining_tools':p.max_tools-len(trace),'remaining_model_rounds':p.max_model_rounds-number}
     raw_context=c.canonical(context)
     if BAD_CONTEXT.search(raw_context):raise AgentError('SENSITIVE_CONTEXT_REJECTED')
     if len(raw_context.encode())+len(SYSTEM.encode())+4096>p.max_input_tokens:raise AgentError('INPUT_TOKEN_BUDGET_EXHAUSTED')
     self.store.append(ident,'PLANNER_INPUT',{'round':number+1,'system_prompt_hash':c.sha(SYSTEM),'context':context,'mode':mode})
     self.store.append(ident,'MODEL_RESERVED',{'round':number+1,'estimated_max_usd':str(reserve),'mode':'LIVE' if self.retest_batch else 'MOCK_ONLY'})
     remaining=p.max_seconds-(self.clock()-began)
     scoped=AIService(replace(self.provider.config,timeout=max(.1,min(30,remaining))),self.provider.ledger,mode='LIVE' if self.retest_batch else 'MOCK',transport=self.provider.transport,authorized=self.retest_batch is not None)
     raw=self.retest_batch.generate(ident,scoped,SYSTEM,raw_context) if self.retest_batch else scoped.generate(SYSTEM,raw_context);usage['calls']+=1
     if raw.usage:usage['input']+=raw.usage.input_tokens;usage['output']+=raw.usage.output_tokens
     usage['usd']+=raw.estimated_usd if raw.estimated_usd is not None else reserve
     self.store.append(ident,'MODEL_RESULT',{'round':number+1,'request_id':raw.request_id,'status':raw.status,'error_code':raw.error_code,'mode':'LIVE' if self.retest_batch else 'MOCK_ONLY','usage':raw.usage.__dict__ if raw.usage else None,'estimated_usd':str(raw.estimated_usd) if raw.estimated_usd is not None else None,'latency_ms':raw.latency_ms})
     check()
     if usage['input']+usage['output']>p.max_total_tokens:raise AgentError('TOTAL_TOKEN_BUDGET_EXHAUSTED')
     if raw.status!='SUCCESS':raise AgentError(raw.error_code or 'MODEL_UNAVAILABLE')
     try:plan=Plan.model_validate_json(raw.text)
     except ValidationError:raise AgentError('INVALID_PLAN_SCHEMA') from None
     if any(i not in {f['evidence_id'] for f in evidence} for i in plan.evidence_ids):raise AgentError('FAKE_EVIDENCE_REFERENCE')
     if plan.finish==bool(plan.calls):raise AgentError('INVALID_PLAN_STATE')
     if number>p.max_revisions:raise AgentError('PLAN_REVISION_BUDGET_EXHAUSTED')
     saved={'round':number+1,'revision':number,**plan.model_dump()};plans.append(saved);self.store.append(ident,'PLAN',saved)
     if plan.finish:stop='PREMATURE_STOP' if plan.reason=='SUFFICIENT' and not state.complete() else plan.reason;break
     for call in plan.calls:
      query(call.model_dump())
      if state.complete():break
     if state.complete():stop='REQUIRED_FACTS_VERIFIED';break
     if len(trace)>=p.max_tools:stop='TOOL_BUDGET_EXHAUSTED';break
     if not state.candidates():stop='NO_AVAILABLE_SOURCE';break
  except (AgentError,RAGError) as ex:stop=str(ex)
  except HTTPException:stop='PERMISSION_OR_SESSION_CHANGED'
  except Exception:stop='INTERNAL_FAILURE_NO_UNVERIFIED_REPORT'
  state.stop_reason=stop;outcome=state.terminal(stop)
  if stop in ('QUERY_TIMEOUT','QUERY_FAILED','QUERY_BUSY'):outcome='PROVIDER_ERROR'
  conclusions={'COMPLETED':'SUPPORTED','PARTIAL':'PARTIALLY_SUPPORTED','INSUFFICIENT_EVIDENCE':'INSUFFICIENT_EVIDENCE','CONFLICTING_EVIDENCE':'CONFLICTING_EVIDENCE','NO_AVAILABLE_SOURCE':'NOT_INVESTIGABLE','PERMISSION_DENIED':'NOT_INVESTIGABLE','INVALID_INVESTIGATION':'NOT_INVESTIGABLE','BUDGET_EXHAUSTED':'PARTIALLY_SUPPORTED' if evidence else 'NOT_INVESTIGABLE','PROVIDER_ERROR':'PARTIALLY_SUPPORTED' if evidence else 'NOT_INVESTIGABLE'}
  analysis=goal_analysis(task,evidence,observations)
  analysis['goal']={'required_fields':[r['field'] for r in state.facts()],'not_queried_fields':[r['field'] for r in state.facts() if r['state']!='CONFIRMED'],'source_contract_version':state.goal['version']}
  result={'schema_version':'7.1d.2-report-v1','investigation_id':ident,'target':target,'task_type':task,'conclusion':conclusions.get(outcome,'NOT_INVESTIGABLE'),'termination_status':outcome,'run_state':'FINISHED','stop_reason':stop,'decision_source':'DETERMINISTIC_BACKEND_VERIFIER','summary':'终态依据获准事实来源完整性计算；完成不代表收费批准，部分结果不显示为完成。','findings':evidence,'path':trace,'plans':plans,'investigation_state':state.export(),'evidence_relationships':analysis,'validation':{'required':len(state.facts()),'confirmed':sum(r['state']=='CONFIRMED' for r in state.facts()),'missing':[r for r in state.facts() if r['state']!='CONFIRMED'],'complete':outcome=='COMPLETED','source_snapshot':manifest,'business_authorization':'NOT_GRANTED'},'next_actions':[{'action':'按未取得字段或冲突联系有权限的业务人员核验，不自动批准收费','responsible_role':'FINANCE','requires_human_confirmation':True}],'cost':{'tool_calls':len(trace),'model_calls':usage['calls'],'actual_live_api_requests':self.retest_batch.attempts_for(ident) if self.retest_batch else 0,'input_tokens':usage['input'],'output_tokens':usage['output'],'estimated_usd':str(usage['usd']),'usage_source':'PROVIDER_REPORTED_WHEN_AVAILABLE' if self.retest_batch else 'MOCK_SYNTHETIC_NOT_LIVE','vendor_invoice':'NOT_VERIFIED' if self.retest_batch else 'NOT_APPLICABLE','real_cost_usd':'NOT_VERIFIED' if self.retest_batch else '0'},'elapsed_ms':round((self.clock()-began)*1000,3),'mode':mode,'financial_approval':'NOT_GRANTED','business_writes':0,'knowledge_sources':[],'knowledge_notice':'业务事实来自本次只读工具，不是知识文档、模型或测试答案。','limitations':['Stage7.1D.3受控真实DeepSeek复测；仅此报告有真实调用，不代表生产准入' if self.retest_batch else 'Stage7.1D.2策略的离线回归；未验证真实模型','来源存在、调查完成均不等于业务收费获批','明确的源版本元数据复核不作为额外取证结果；工具调用仍逐次计数','字段范围/版本参数不受当前Args支持；不伪造工具能力']}
  if type(self.retest_batch).__name__=='OwnerTestBatch':
   result['schema_version']='owner-live-report-v1'
   result['limitations'][0]='负责人授权的只读真实DeepSeek测试；不是生产Agent准入或新增质量评测成绩'
  try:result['knowledge_sources']=[{k:h[k] for k in ('chunk_id','document_title','version','title','source_url','content_hash')} for h in self.assistant.static.index.retrieve(question,user['role'])[:2]]
  except Exception:result['limitations'].append('静态帮助来源暂不可用，未编造引用')
  self.store.append(ident,'FINAL',result)
