from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,field_validator
from decimal import Decimal
from business_ai.tools import Args

TASKS=('FEE','QUANTITY','QUOTE','MISSING','COVERAGE','HISTORY','HANDOFF','COMPREHENSIVE')
class AgentError(ValueError):pass
class Strict(BaseModel):model_config=ConfigDict(extra='forbid',strict=True)
class Call(Strict):
 name:str=Field(min_length=3,max_length=60)
 arguments:Args
 purpose:Literal['CHECK_FEE','CHECK_RATE','CHECK_REQUEST','CHECK_WORK','CHECK_AUDIT','CHECK_CASE','CHECK_COVERAGE','CHECK_HANDOFF']
class Plan(Strict):
 checks:list[Literal['AMOUNT','RATE','QUANTITY','VERSION','COMPLETENESS','AUTHORIZATION','HANDOFF','COVERAGE']]=Field(max_length=8)
 calls:list[Call]=Field(max_length=2)
 finish:bool
 evidence_ids:list[str]=Field(max_length=120)
 reason:Literal['CONTINUE','SUFFICIENT','NO_MORE_SOURCES','MISSING','CONFLICT','UNAVAILABLE']
class Policy(Strict):
 version:str='7.1d-policy-v1'
 live_authorized:bool=False
 live_stage_max_calls:int=Field(default=0,ge=0,le=100)
 combined_max_calls:int=Field(default=103,ge=103,le=1000)
 combined_usd:str='1'
 max_tools:int=Field(default=5,ge=1,le=5)
 max_revisions:int=Field(default=3,ge=0,le=3)
 max_model_rounds:int=Field(default=3,ge=1,le=3)
 max_seconds:float|int=Field(default=45,ge=.01,le=90)
 max_input_tokens:int=Field(default=16384,ge=2048,le=16384)
 max_output_tokens:int=Field(default=1024,ge=1,le=1024)
 max_total_tokens:int=Field(default=32768,ge=2048,le=65536)
 max_investigation_usd:str='0.02'
 max_daily_calls:int=Field(default=10,ge=1,le=100)
 max_account_calls:int=Field(default=10,ge=1,le=100)
 max_concurrent_per_user:int=Field(default=1,ge=1,le=1)
 max_global_concurrent:int=Field(default=2,ge=1,le=2)
 max_investigations_per_user:int=Field(default=50,ge=1,le=50)
 retry_count:int=Field(default=0,ge=0,le=0)
 @field_validator('max_investigation_usd','combined_usd')
 @classmethod
 def valid_cost(cls,v):
  if not Decimal(v).is_finite() or not Decimal('0')<Decimal(v)<=Decimal('1'):raise ValueError('Invalid budget')
  return v
