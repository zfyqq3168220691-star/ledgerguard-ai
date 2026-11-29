from decimal import Decimal
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field

VERSION='investigation-4.2-v1'
TOOL_KINDS={
    'lookup_fee_charge':('draft','imported'),
    'lookup_service_order':('request','line'),
    'lookup_wms_operation':('work',),
    'lookup_rate_card':('quote',),
    'lookup_case_history':('submission','late_submission','evidence_decision','ticket','review','closure','reaudit_link','material'),
}
class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',str_max_length=4096,allow_inf_nan=False)
class Limits(Strict):
    max_queries:int=Field(default=9,ge=0,le=9)
    max_records:int=Field(default=6,ge=1,le=6)
    max_depth:int=Field(default=2,ge=0,le=2)
    max_results:int=Field(default=3,ge=1,le=3)
    max_rounds:int=Field(default=4,ge=0,le=4)
    max_agent_calls:int=Field(default=6,ge=0,le=6)
    timeout_seconds:float=Field(default=15,gt=0,le=45)
    max_tokens:int=Field(default=8000,ge=1,le=32000)
    max_output_tokens:int=Field(default=1600,ge=64,le=2400)
    max_case_cost_usd:Decimal=Field(default=Decimal('0'),ge=0,le=Decimal('0.01'))
    real_model_enabled:Literal[False]=False
class Query(Strict):
    record_id:str=Field(min_length=1,max_length=120)
class ToolCall(Strict):
    name:str=Field(max_length=60)
    arguments:Query
class Dependency(Strict):
    source_version_id:str=Field(max_length=120)
    field:str=Field(max_length=80)
    value:str|int|bool|None
class Claim(Strict):
    code:Literal['FIELD_VALUE','QUANTITY_CONFLICT','CANDIDATE_RELATION','AUTHORIZATION_UNCONFIRMED','MISSING_FIELD']
    dependencies:list[Dependency]=Field(min_length=1,max_length=30)
    evidence_refs:list[str]=Field(min_length=1,max_length=30)
    assertion_type:Literal['SOURCE_FACT','HYPOTHESIS','UNRESOLVED']='UNRESOLVED'
class Final(Strict):
    case_id:str
    input_version_id:str
    status:Literal['NEEDS_HUMAN','INVESTIGATION_INCOMPLETE']='NEEDS_HUMAN'
    claims:list[Claim]=Field(default_factory=list,max_length=12)
    next_actions:list[Literal['REQUEST_COMPLETION_PROOF','VERIFY_RELATION','REVIEW_AUTHORIZATION','COMPARE_VERSIONS','HUMAN_REVIEW']]=Field(default_factory=list,max_length=5)
    financial_approval:Literal['NOT_GRANTED']='NOT_GRANTED'
class Step(Strict):
    calls:list[ToolCall]=Field(default_factory=list,max_length=6)
    final:Final|None=None
class Start(Strict):
    expected_input_id:str=Field(min_length=1,max_length=120)
    expected_bundle_hash:str=Field(min_length=64,max_length=64)
    provider:Literal['mock']='mock'
    reason:str=Field(min_length=4,max_length=500)

class InvestigationError(ValueError):pass
