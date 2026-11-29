from enum import Enum
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator,StrictBool
from datetime import date
import re
VERSION='task-contract-7.3b-p0-v4'
SCOPE_STATUSES=['SCOPE_VERIFIED','SCOPE_PARTIAL','SCOPE_UNKNOWN','SCOPE_STALE','SCOPE_CONFLICTING','SCOPE_UNAVAILABLE','SCOPE_NOT_REQUIRED']
class ScopeInput(BaseModel):
 model_config=ConfigDict(extra='forbid')
 required:StrictBool=False
 reference_id:str|None=Field(default=None,min_length=3,max_length=120,pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
 organization_id:str|None=Field(default=None,max_length=120)
 warehouse_id:str|None=Field(default=None,max_length=120)
 application_id:str|None=Field(default=None,max_length=120)
 fee_type:str='RELABELING'
 period_start:str|None=None
 period_end:str|None=None
 snapshot_id:str|None=Field(default=None,pattern=r'^[a-f0-9]{64}$')
 source_version:str|None=Field(default=None,max_length=120)
 expected_record_count:int|None=Field(default=None,ge=0,le=10000,strict=True)
 warehouse_ids:list[str]=Field(default_factory=list,max_length=4)
 requested_scope_level:str='WAREHOUSE_PERIOD'
 business_confirmation_required:StrictBool=False
 independent_verification_required:StrictBool=False
 @model_validator(mode='after')
 def constraints(self):
  if self.fee_type!='RELABELING':raise ValueError('Only existing synthetic RELABELING scope supported')
  if self.requested_scope_level not in ('WAREHOUSE_PERIOD','APPLICATION','ORGANIZATION_PERIOD'):raise ValueError('Unsupported requested scope level')
  if len(set(self.warehouse_ids))!=len(self.warehouse_ids):raise ValueError('Duplicate warehouse scope')
  if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,119}',x) for x in self.warehouse_ids):raise ValueError('Invalid warehouse identifier')
  if bool(self.period_start)!=bool(self.period_end):raise ValueError('Both period boundaries required')
  if self.period_start:
   start=date.fromisoformat(self.period_start);end=date.fromisoformat(self.period_end)
   if start>end:raise ValueError('Invalid date range')
  if not self.required and any((self.reference_id,self.organization_id,self.warehouse_id,self.application_id,self.period_start,self.snapshot_id,self.source_version,self.expected_record_count is not None,self.warehouse_ids,self.requested_scope_level!='WAREHOUSE_PERIOD',self.business_confirmation_required,self.independent_verification_required)):raise ValueError('Unused scope constraints must not imply verification')
  return self
class Goal(str,Enum):
 FEE_EXCEPTION='FEE_EXCEPTION'
 QUOTE_VALIDITY='QUOTE_VALIDITY'
 FULFILLMENT_STATUS='FULFILLMENT_STATUS'
 AUDIT_RESULT='AUDIT_RESULT'
 EVIDENCE_STATUS='EVIDENCE_STATUS'
 COVERAGE_STATUS='COVERAGE_STATUS'
 CASE_STATUS='CASE_STATUS'
 HANDOFF_STATUS='HANDOFF_STATUS'
 EVIDENCE_RESPONSIBILITY='EVIDENCE_RESPONSIBILITY'
 SCOPE_PROVENANCE='SCOPE_PROVENANCE'
LABELS={'FEE_EXCEPTION':'费用与异常发现','QUOTE_VALIDITY':'报价及版本有效性','FULFILLMENT_STATUS':'当前仓库履约','AUDIT_RESULT':'当前有效稽核结果','EVIDENCE_STATUS':'证据缺口及责任岗位','COVERAGE_STATUS':'作业费用覆盖状态','CASE_STATUS':'案件处理状态','HANDOFF_STATUS':'外部交接及合成回执','EVIDENCE_RESPONSIBILITY':'补证责任链与当前指派','SCOPE_PROVENANCE':'范围声明与技术依据（非业务确认）'}
STATUSES=['COMPLETED','PARTIAL','INSUFFICIENT_EVIDENCE','CONFLICTING_EVIDENCE','STALE_SOURCE','DATA_UNAVAILABLE','PERMISSION_DENIED','AMBIGUOUS_RELATION','BUDGET_EXHAUSTED','INVALID_TASK']
GAPS=['RECORD_NOT_FOUND','FIELD_NOT_AVAILABLE','SOURCE_NOT_CONNECTED','RELATION_NOT_RESOLVED','SOURCE_STALE','MULTIPLE_CANDIDATES','PERMISSION_RESTRICTED','BUSINESS_MEANING_UNCONFIRMED','QUERY_LIMIT_REACHED','PENDING_REAUDIT']
class TaskInput(BaseModel):
 model_config=ConfigDict(extra='forbid')
 target_identifier:str=Field(min_length=3,max_length=120,pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
 goals:list[Goal]=Field(min_length=1,max_length=10)
 question:str=Field(default='',max_length=600)
 contract_origin:str='USER_CONFIRMED'
 scope_integrity:ScopeInput=Field(default_factory=ScopeInput)
 @model_validator(mode='after')
 def scope_goal(self):
  if Goal.SCOPE_PROVENANCE in self.goals and not self.scope_integrity.required:self.scope_integrity=self.scope_integrity.model_copy(update={'required':True})
  return self
 @field_validator('contract_origin')
 @classmethod
 def origin(cls,v):
  if v not in ('USER_CONFIRMED','SYSTEM_TEMPLATE','BUSINESS_WORKFLOW'):raise ValueError('Invalid origin')
  return v
 @field_validator('question')
 @classmethod
 def safe(cls,v):
  if re.search(r'sk-[A-Za-z0-9_-]{12,}|Bearer\s+\S+|[\x00-\x08]',v,re.I):raise ValueError('Sensitive input rejected')
  return v
 @field_validator('goals')
 @classmethod
 def distinct(cls,v):
  if len(v)!=len(set(v)):raise ValueError('Duplicate goals')
  return v
class Policy(BaseModel):
 model_config=ConfigDict(extra='forbid',frozen=True)
 max_queries:int=Field(default=5,ge=1,le=5)
 max_depth:int=Field(default=2,ge=1,le=2)
 max_records:int=Field(default=10,ge=1,le=10)
 max_candidates:int=Field(default=2,ge=1,le=2)
 max_seconds:float=Field(default=45,gt=0,le=45)
 per_query_limit:int=Field(default=2,ge=1,le=2)

# Facts refer to real current tool fields, never evaluator expected values.
def f(kind,field,tool,**kw):return {'source_type':kind,'field':field,'tool':tool,'required':True,'version_requirement':'CURRENT','access_requirement':'SERVER_AUTHENTICATED_ROLE_AND_RESOURCE_SCOPE',**kw}
FEE='get_fee_detail';APP='get_application_detail';WORK='get_fulfillment_records';QUOTE='get_quote_history';AUDIT='get_audit_history';CASE='get_case_overview';COV='get_coverage_findings';HAND='get_handoff_status'
SPECS={
 'FEE_EXCEPTION':[f('charge','amount_ex_tax',FEE),f('charge','fee_qty',FEE),f('charge','unit_price',FEE),f('charge','currency',FEE),f('run','audit_result',AUDIT),f('run','findings',AUDIT)],
 'QUOTE_VALIDITY':[f('request','quote_id',APP),f('request','requested_at',APP),f('quote','unit_price',QUOTE),f('quote','status',QUOTE),f('quote','currency',QUOTE),f('quote','valid_from',QUOTE),f('quote','valid_to',QUOTE),f('quote','is_current_version',QUOTE)],
 'FULFILLMENT_STATUS':[f('request','requested_qty',APP),f('work','operation_id',WORK),f('work','completed_qty',WORK),f('work','status',WORK),f('work','quantity_validation',WORK)],
 'AUDIT_RESULT':[f('run','audit_result',AUDIT),f('run','input_id',AUDIT),f('run','is_current',AUDIT),f('case','current_input_id',CASE),f('case','pending_reaudit',AUDIT),f('case','stale_sources',AUDIT)],
 'EVIDENCE_STATUS':[f('case','missing',CASE),f('case','owner_role',CASE),f('case','current_input_id',CASE),f('case','pending_reaudit',AUDIT),f('case','stale_sources',AUDIT)],
 'COVERAGE_STATUS':[f('coverage_finding','result_category',COV),f('coverage_finding','current',COV),f('coverage_finding','review_status',COV)],
 'CASE_STATUS':[f('case','status',CASE),f('case','owner_role',CASE),f('case','current_input_id',CASE),f('case','current_run_id',CASE)],
 'HANDOFF_STATUS':[f('handoff_package','receipt_status',HAND),f('handoff_package','is_current',HAND),f('handoff_package','export_status',HAND)],
 'EVIDENCE_RESPONSIBILITY':[f('case',x,'read_evidence_responsibility') for x in ('responsibility_state','responsibility_events','responsibility_current_owner','responsibility_authorized_role')],
 'SCOPE_PROVENANCE':[f('coverage_scope',x,'scope_integrity_read') for x in ('provenance_declaration','provenance_technical_verified','provenance_request_satisfied')],
}
def contract(inp,task_id):
 return {'task_id':task_id,'contract_version':VERSION,'contract_origin':inp.contract_origin,'question':inp.question,'target_entity':{'entity_id':inp.target_identifier,'entity_type':'SERVER_RESOLVED_BUSINESS_IDENTIFIER'},'goals':[{'goal_id':g.value,'goal_type':g.value,'label':LABELS[g.value],'required':True,'required_facts':SPECS[g.value],'completion_condition':'All required facts valid, same authorized relationship and current applicable versions, no blocking conflict'} for g in inp.goals],'scope_integrity':{**inp.scope_integrity.model_dump(),'verification_basis':'EXISTING_DECLARED_SYNTHETIC_COVERAGE_SCOPE_AND_CURRENT_RUN','not_real_world_completeness':True,'completion_condition':'If required, verified declaration + matching scope + intact current snapshot + exhaustive bounded coverage run; exact record alone is insufficient'},'financial_approval':'NOT_GRANTED','business_writes':0,'engine':'DETERMINISTIC_NO_LLM','business_semantics':'Internal synthetic evidence contract, not expert financial authorization'}
