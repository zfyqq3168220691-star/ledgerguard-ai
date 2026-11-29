"""Versioned public goal contracts and evidence-derived investigation state. No answer values."""
import re
from decimal import Decimal,InvalidOperation
from app import core as c

# Fields and source kinds are contracts, not case-specific values or private oracles.
CAPABILITIES={
 'get_fee_detail':{'amount_ex_tax','fee_qty','unit_price','case_id'},
 'get_quote_history':{'unit_price','business_authorization','is_current_version'},
 'get_application_detail':{'requested_qty','quote_id','work_count'},
 'get_fulfillment_records':{'completed_qty','operation_id','quantity_validation'},
 'get_audit_history':{'audit_result','input_id','is_current'},
 'get_case_overview':{'missing','current_run_id','current_input_id'},
 'get_coverage_findings':{'result_category','current'},
 'get_handoff_status':{'receipt_status','package_status'}}
SCALARS={'get_fee_detail','get_case_overview','get_application_detail'}
TRANSIENT={'QUERY_TIMEOUT','QUERY_BUSY','QUERY_FAILED'}
def req(key,field,kinds,tool):return {'id':key,'field':field,'source_types':kinds,'candidate_tools':[] if tool is None else [tool],'meaning':'Technical sourced field, never financial approval'}
def contract(task,target,question=''):
 fee=req('FEE_AMOUNT','amount_ex_tax',['imported','draft'],'get_fee_detail')
 rate=req('BOUND_QUOTE_RATE','unit_price',['quote'],'get_quote_history')
 audit=req('CURRENT_AUDIT','audit_result',['run'],'get_audit_history')
 work=req('WORK_QUANTITY','completed_qty',['work'],'get_fulfillment_records')
 application=req('REQUEST_QUANTITY','requested_qty',['request'],'get_application_detail')
 goals={
 'FEE':[fee,rate,audit],
 'QUOTE':[req('CHARGED_RATE','unit_price',['imported','draft'],'get_fee_detail'),req('QUOTE_BINDING','quote_id',['request'],'get_application_detail'),rate],
 'QUANTITY':[application,work],
 'MISSING':[req('CASE_GAPS','missing',['case'],'get_case_overview'),work,audit],
 'COVERAGE':[req('COVERAGE_RESULT','result_category',['coverage_finding'],'get_coverage_findings'),req('COVERAGE_CURRENT','current',['coverage_finding'],'get_coverage_findings')],
 'HISTORY':[audit,req('CURRENT_INPUT','input_id',['run'],'get_audit_history')],
 'HANDOFF':[req('RECEIPT_STATE','receipt_status',['handoff_package'],'get_handoff_status')],
 'COMPREHENSIVE':[req('CASE_RUN','current_run_id',['case'],'get_case_overview'),fee,work]}
 result=[dict(x) for x in goals[task]]
 if task=='QUOTE' and target.upper().startswith('QUOTE-'):result=[rate]
 if re.search('接纳状态|已接纳凭证|授权原件|签字材料',question):result.append(req('ACCEPTED_AUTHORITY','accepted_authorization',['approved_authority'],None))
 if re.search('备注|自由文本线索',question):result.append(req('BUSINESS_NOTE','business_note',['business_note'],None))
 return {'version':'7.1d.2-goal-v1','task':task,'target':target,'required_facts':result,'financial_approval':'NOT_GRANTED'}

class InvestigationState:
 def __init__(self,ident,goal,scope,max_tools=5,max_rounds=3):
  self.id=ident;self.goal=goal;self.scope=scope;self.evidence=[];self.queries=[];self.feedback=[];self.round=0;self.max_tools=max_tools;self.max_rounds=max_rounds;self.denied=False;self.out_of_scope=False;self.unavailable=set();self.transient=[];self.stop_reason=None;self.available_tools=set(CAPABILITIES)
 def update(self,evidence,query):
  self.evidence=evidence;self.queries.append(query)
  if query['status'] in ('ACCESS_DENIED','ACCESS_DENIED_OR_UNRESOLVED'):self.denied=True
  if query['status'] in ('DATA_NOT_CONNECTED','RELATION_NOT_RESOLVED','NOT_FOUND_IN_AUTHORIZED_SCOPE','AMBIGUOUS_RELATION'):self.unavailable.add(query['tool'])
  if query['status'] in TRANSIENT:self.transient.append(query['tool'])
  if query['status']=='NOT_FOUND_IN_AUTHORIZED_SCOPE':self.out_of_scope=True
 def facts(self):
  results=[]
  byversion={}
  for e in self.evidence:byversion.setdefault(e['source_version'],{})[e['field_path']]=e['retrieved_value']
  bindings={e['retrieved_value'] for e in self.evidence if e['source_type']=='request' and e['field_path']=='quote_id' and isinstance(e['retrieved_value'],str)}
  for r in self.goal['required_facts']:
   found=[e for e in self.evidence if e['source_type'] in r['source_types'] and e['field_path']==r['field']]
   valid=[];reasons=[]
   for e in found:
    group=byversion[e['source_version']]
    if e.get('source_current') is False and e['source_type']!='quote':reasons.append('HISTORICAL_VERSION_NOT_CURRENT');continue
    if e['source_type']=='run' and group.get('is_current') is not True:reasons.append('HISTORICAL_RUN_NOT_CURRENT');continue
    if e['source_type']=='quote':
     bound=e['source_version'] in bindings or e['record_id'] in bindings
     if group.get('status') not in ('ACTIVE',) or (group.get('is_current_version') is False and not bound):reasons.append('QUOTE_VERSION_APPLICABILITY_UNVERIFIED');continue
    if e['retrieved_value'] is None:reasons.append('RETURNED_NULL');continue
    valid.append(e)
   values={c.canonical(e['retrieved_value']) for e in valid};objects={e['record_id'] for e in valid}
   state='CONFIRMED' if valid else 'UNVERIFIED' if found else 'MISSING'
   if len(values)>1 or (r['source_types']==['work'] and len(objects)>1):state='CONFLICTING' if len(values)>1 else 'UNVERIFIED';reasons.append('MULTIPLE_CANDIDATES_NO_AGGREGATION')
   if (self.denied or (r['candidate_tools'] and not any(t in self.available_tools for t in r['candidate_tools']))) and not valid:state='INACCESSIBLE'
   elif not r['candidate_tools'] or all(t in self.unavailable for t in r['candidate_tools']):
    if not valid:state='UNAVAILABLE'
   if self.out_of_scope and not valid:state='OUT_OF_SCOPE';reasons.append('NOT_RESOLVED_WITHIN_AUTHORIZED_SCOPE_NO_GLOBAL_PROBE')
   results.append({**r,'state':state,'evidence_ids':[e['evidence_id'] for e in valid or found],'reasons':reasons,'business_authorization':'NOT_GRANTED'})
  return results
 def candidates(self):
  out=[];used={q['tool'] for q in self.queries if q['status'] in ('FOUND','DATA_INCOMPLETE')}
  for r in self.facts():
   if r['state']=='CONFIRMED':continue
   for t in r['candidate_tools']:
    if t in self.available_tools and t not in self.unavailable and t not in used and t not in out:out.append(t)
   if r['source_types']==['quote'] and 'get_application_detail' in self.available_tools and 'get_application_detail' not in used and 'get_application_detail' not in self.unavailable and 'get_application_detail' not in out:out.append('get_application_detail')
  return out
 def conflicts(self):
  out=[];fees=[e for e in self.evidence if e['field_path']=='fee_qty' and e['retrieved_value'] is not None];works=[e for e in self.evidence if e['field_path']=='completed_qty' and e['retrieved_value'] is not None]
  for f in fees:
   for w in works:
    try:
     if Decimal(str(f['retrieved_value']))!=Decimal(str(w['retrieved_value'])):out.append({'code':'CHARGED_VS_COMPLETED_DIFFER','evidence_ids':[f['evidence_id'],w['evidence_id']],'boundary':'Not a fee approval or multi-event sum'})
    except InvalidOperation:pass
  requested=[e for e in self.evidence if e['field_path']=='requested_qty' and e['retrieved_value'] is not None]
  if len({e['record_id'] for e in works})==1:
   for r in requested:
    for w in works:
     try:
      if Decimal(str(r['retrieved_value']))!=Decimal(str(w['retrieved_value'])):out.append({'code':'REQUESTED_VS_COMPLETED_DIFFER','evidence_ids':[r['evidence_id'],w['evidence_id']],'boundary':'单次合成作业数值差异，仅要求人工核对，不是重复收费或收费合理性裁定'})
     except InvalidOperation:pass
  return out
 def complete(self):return bool(self.facts()) and all(f['state']=='CONFIRMED' for f in self.facts()) and not self.conflicts() and not self.stale()
 def stale(self):return any((e['field_path'] in ('stale','stale_sources','pending_reaudit') and e['retrieved_value'] is True) or (e['field_path']=='current' and e['retrieved_value'] is False) for e in self.evidence)
 def export(self):
  facts=self.facts()
  return {'investigation_id':self.id,'goal':self.goal,'target_entity':self.goal['target'],'known_facts':[{'requirement_id':r['id'],'state':r['state'],'evidence_ids':r['evidence_ids']} for r in facts],'required_facts':facts,'missing_facts':[r for r in facts if r['state']!='CONFIRMED'],'conflicting_facts':self.conflicts()+[r for r in facts if r['state']=='CONFLICTING'],'candidate_sources':self.candidates(),'executed_queries':self.queries,'remaining_tool_budget':max(0,self.max_tools-len(self.queries)),'remaining_planning_budget':max(0,self.max_rounds-self.round),'last_tool_result':self.queries[-1] if self.queries else None,'feedback':self.feedback[-3:],'stop_reason':self.stop_reason,'financial_approval':'NOT_GRANTED'}
 def terminal(self,reason):
  if self.denied or any(r['state']=='INACCESSIBLE' for r in self.facts()) or reason in ('PERMISSION_CHANGED','PERMISSION_OR_SESSION_CHANGED','SESSION_OR_IDENTITY_CHANGED','ACCESS_DENIED','TOOL_NOT_ALLOWED'):return 'PERMISSION_DENIED'
  if reason in ('INVALID_PLAN_SCHEMA','FAKE_EVIDENCE_REFERENCE','INVALID_TOOL_RESULT','INCONSISTENT_IMMUTABLE_SOURCE','SOURCE_VERSION_CHANGED','SENSITIVE_TOOL_CONTEXT_REJECTED','SENSITIVE_CONTEXT_REJECTED','UNRELATED_TARGET_REJECTED','TOOL_PURPOSE_MISMATCH','INVALID_PLAN_STATE','INTERNAL_FAILURE_NO_UNVERIFIED_REPORT'):return 'INVALID_INVESTIGATION'
  if any(x['state']=='CONFLICTING' for x in self.facts()) or self.conflicts():return 'CONFLICTING_EVIDENCE'
  if self.complete():return 'COMPLETED'
  if self.stale():return 'INSUFFICIENT_EVIDENCE'
  if reason in ('MODEL_ROUND_LIMIT','TOOL_BUDGET_EXHAUSTED','TIME_BUDGET_EXHAUSTED','COST_BUDGET_EXHAUSTED','INPUT_TOKEN_BUDGET_EXHAUSTED','TOTAL_TOKEN_BUDGET_EXHAUSTED','PLAN_REVISION_BUDGET_EXHAUSTED','QUERY_LIMIT_EXCEEDED'):return 'BUDGET_EXHAUSTED'
  if reason in ('TIMEOUT','MODEL_UNAVAILABLE','INVALID_RESPONSE','PROVIDER_DISABLED','RATE_LIMITED','MODEL_UNAVAILABLE','PROVIDER_REJECTED','PROVIDER_UNAVAILABLE','NETWORK_ERROR','AUTHENTICATION_FAILED'):return 'PROVIDER_ERROR'
  if not self.evidence and (not self.candidates() or reason=='NO_RESOLVED_AUTHORIZED_TARGET'):return 'NO_AVAILABLE_SOURCE'
  if any('RETURNED_NULL' in r['reasons'] for r in self.facts()) or self.stale():return 'INSUFFICIENT_EVIDENCE'
  return 'PARTIAL' if self.evidence else 'NO_AVAILABLE_SOURCE'
