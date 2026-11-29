from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
class Strict(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Command(Strict):
 expected_version:int=Field(ge=0)
 reason:str=Field(min_length=4,max_length=600)
 fields:dict=Field(default_factory=dict)
class Login(Strict):
 username:str=Field(min_length=1,max_length=40)
 password:str=Field(min_length=1,max_length=128)
class Empty(Strict):pass
class Customer(Strict):
 name:str=Field(min_length=2,max_length=100)
 warehouse_id:Literal['WH-LA01']='WH-LA01'
class Quote(Strict):
 customer_id:str=Field(max_length=100)
 unit_price:str=Field(max_length=20)
 valid_from:date
 valid_to:date
 unit:str=Field(default='PC',max_length=20)
 currency:str=Field(default='USD',max_length=20)
 policy:str=Field(default='SIMULATED_FIXED_PC',max_length=50)
 @model_validator(mode='after')
 def valid(self):
  price(self.unit_price)
  if self.valid_to<self.valid_from:raise ValueError('invalid dates')
  return self
class Activate(Strict):demo_policy_ack:Literal[True]
class RequestFields(Strict):
 quote_id:str=Field(max_length=100)
 sku:str=Field(min_length=1,max_length=80)
 requested_qty:str=Field(max_length=20)
 service_day:date
 @field_validator('requested_qty')
 @classmethod
 def qty(cls,v):return quantity(v)
class Work(Strict):
 request_id:str=Field(max_length=100)
 operation_id:str=Field(min_length=1,max_length=100)
 sku:str=Field(min_length=1,max_length=80)
 status:Literal['PROCESSING','DONE']
 completed_qty:str|None=Field(default=None,max_length=20)
 completed_at:datetime|None=None
 evidence_ref:str=Field(min_length=3,max_length=120)
 attested:bool=False
 @field_validator('completed_qty')
 @classmethod
 def qty(cls,v):return quantity(v) if v is not None else None
 @field_validator('completed_at')
 @classmethod
 def aware(cls,v):
  if v is not None and v.tzinfo is None:raise ValueError('timezone required')
  return v
class Generate(Strict):request_id:str=Field(max_length=100)
class Import(Strict):
 request_id:str=Field(max_length=100)
 work_id:str=Field(max_length=100)
 charge_id:str=Field(min_length=1,max_length=100)
 fee_qty:str=Field(max_length=20)
 unit_price:str=Field(max_length=20)
 amount_ex_tax:str=Field(max_length=20)
 charge_date:date
 note:str=Field(default='合成外部导入费用',max_length=400)
 source_document:str=Field(min_length=3,max_length=120)
 @model_validator(mode='after')
 def valid(self):
  quantity(self.fee_qty);price(self.unit_price);price(self.amount_ex_tax)
  return self
class Ticket(Strict):assignee:str=Field(default='warehouse',min_length=1,max_length=40)
class Evidence(Strict):
 work_id:str=Field(max_length=100)
 operation_id:str=Field(max_length=100)
 sho_id:str=Field(max_length=100)
 sku:str=Field(max_length=80)
 completed_qty:str|None=Field(default=None,max_length=20)
 document_ref:str=Field(min_length=3,max_length=120)
 @field_validator('completed_qty')
 @classmethod
 def qty(cls,v):return quantity(v) if v is not None else None
class Decision(Strict):
 submission_id:str=Field(max_length=100)
 decision:Literal['ACCEPT','RETURN']
class LaterEvidence(Evidence):
 base_input_id:str=Field(max_length=100)
class Review(Strict):
 run_id:str=Field(max_length=100)
 finding_code:str|None=Field(default=None,max_length=80)
 decision:Literal['CONFIRMED_EXCEPTION','DISMISSED_EXCEPTION','NEED_MORE_EVIDENCE','EVIDENCE_GAP_RESOLVED','REVIEWED_NO_DIFFERENCE']
def quantity(v):
 try:d=Decimal(v)
 except InvalidOperation:raise ValueError('invalid quantity')
 if not d.is_finite() or not 0<=d<=1000000 or d!=d.to_integral_value():raise ValueError('invalid whole PC quantity')
 return str(int(d))
def price(v):
 try:d=Decimal(v)
 except InvalidOperation:raise ValueError('invalid price')
 if not d.is_finite() or not 0<=d<=1000000 or d.as_tuple().exponent < -4:raise ValueError('invalid price')
 return d
