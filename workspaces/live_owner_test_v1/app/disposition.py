"""Versioned synthetic exception handling. Never overwrite the original charge/run."""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from pydantic import Field, model_validator
from . import core as c, schemas as m, audit

TYPES=('EXTERNAL_CORRECTION','DISMISS','HOLD','TRANSFER')
FINAL={'RETURNED','DEFERRED'}
class Proposal(m.Strict):
 treatment:Literal['EXTERNAL_CORRECTION','DISMISS','HOLD','TRANSFER']
 basis:str=Field(min_length=8,max_length=600)
 next_owner:Literal['finance','warehouse','supervisor']='finance'
class Decision(m.Strict):
 decision:Literal['APPROVE','RETURN']
class Correction(m.Strict):
 original_charge_id:str=Field(max_length=100)
 base_input_id:str=Field(max_length=100)
 quote_id:str=Field(max_length=100)
 work_id:str=Field(max_length=100)
 sho_id:str=Field(max_length=100)
 operation_id:str=Field(max_length=100)
 sku:str=Field(max_length=80)
 external_charge_id:str=Field(min_length=3,max_length=100)
 document_ref:str=Field(min_length=5,max_length=120)
 fee_qty:str=Field(max_length=20)
 unit_price:str=Field(max_length=20)
 amount_ex_tax:str=Field(max_length=20)
 charge_date:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
 @model_validator(mode='after')
 def numeric(self):
  self.fee_qty=m.quantity(self.fee_qty);m.price(self.unit_price);m.price(self.amount_ex_tax)
  return self

def current(db,user,case):
 ident=case['data'].get('disposition_object_id')
 return c.get(db,user,ident,'disposition',current=True) if ident else None
def freshness(db,case,p):
 audit.require_current(db,case)
 if p and any(case['data'][k]!=p['data'][k] for k in ('input_id','run_id')):c.fail('DISPOSITION_STALE')
 r=c.raw(db,case['data']['run_id'])
 if r['data']['input_id']!=case['data']['input_id']:c.fail('STALE_RUN_FOR_INPUT')
 if case['data'].get('evidence_status')=='LATER_EVIDENCE_PENDING_REVIEW':c.fail('LATER_EVIDENCE_REVIEW_REQUIRED')
def findings_states(db,user,case):
 r=c.get(db,user,case['data']['run_id'],'run');states={str(i):'PENDING' for i in range(len(r['data']['result']['findings']))}
 for x in c.all_heads(db,user,'review'):
  if x['data']['case_object_id']==case['object_id'] and x['data']['run_id']==r['id']:
   for i in x['data']['finding_indices']:states[i]=x['data']['decision']
 return r,states
def legacy_guard(db,user,target):
 if target['kind'] not in ('case','ticket'):return
 case=target if target['kind']=='case' else c.get(db,user,target['data']['case_object_id'],'case',current=True)
 p=current(db,user,case)
 if p and p['data']['status'] not in FINAL:c.fail('DISPOSITION_FLOW_ACTIVE')
def require(db,user,case,status):
 p=current(db,user,case)
 if not p or p['data']['status'] not in status:c.fail('DISPOSITION_ILLEGAL_STATE')
 freshness(db,case,p);return p
def advance(db,user,case,p,data,refs=None):
 q=c.add(db,user,'disposition',{**p['data'],**data},p,{'case':case['id'],**(refs or {})},parent=p)
 return audit.revise_case(db,user,case,{'disposition_object_id':q['object_id'],'disposition_status':q['data']['status']},{'disposition':q['id']})
def correction_blocker(db,user,case,findings):
 if any(x['code'] not in ('R_QTY','R_RATE','R_AMOUNT') for x in findings):return 'UNSUPPORTED_DISPOSITION_SCOPE'
 inp=c.raw(db,case['data']['input_id']);op=inp['data']['snapshot']['data']['wms_operations'][0]
 work=c.get(db,user,inp['data']['snapshot']['bindings']['work'],'work')
 if op['completed_qty'] is None or not op['completed_at'] or work['data'].get('quantity_validation') not in ('SIMULATED_ATTESTED','SIMULATED_ACCEPTED'):
  return 'INCOMPLETE_BILLING_BASIS'
 return None
def propose(db,user,f,case):
 if case['data']['status']!='OPEN':c.fail('CASE_ALREADY_CLOSED')
 previous=current(db,user,case)
 if previous and previous['data']['status'] not in FINAL:c.fail('DISPOSITION_ALREADY_ACTIVE')
 freshness(db,case,None)
 ticket=c.head(db,case['data']['ticket_object_id']) if case['data']['ticket_object_id'] else None
 if ticket and ticket['data']['status'] not in ('REVIEW_PENDING','WAITING_EVIDENCE'):c.fail('TICKET_NOT_READY_FOR_DISPOSITION')
 r,states=findings_states(db,user,case);findings=r['data']['result']['findings']
 if not findings:c.fail('NO_FINDING_TO_HANDLE')
 if f.treatment in ('EXTERNAL_CORRECTION','DISMISS'):
  expected='CONFIRMED_EXCEPTION' if f.treatment=='EXTERNAL_CORRECTION' else 'DISMISSED_EXCEPTION'
  if not states or set(states.values())!={expected}:c.fail('ALL_FINDINGS_REVIEW_REQUIRED')
 if f.treatment=='EXTERNAL_CORRECTION':
  blocker=correction_blocker(db,user,case,findings)
  if blocker:c.fail(blocker)
 p=c.add(db,user,'disposition',{'status':'PROPOSED','case_object_id':case['object_id'],'input_id':case['data']['input_id'],'run_id':case['data']['run_id'],'treatment':f.treatment,'basis':f.basis,'next_owner':f.next_owner,'finding_indices':list(states),'financial_approval':'NOT_GRANTED','business_authorization':'NOT_VERIFIED'},case,{'input':case['data']['input_id'],'run':r['id'],**({'previous':previous['id']} if previous else {})})
 return audit.revise_case(db,user,case,{'disposition_object_id':p['object_id'],'disposition_status':'PROPOSED'},{'disposition':p['id']})
def decide(db,user,f,case):
 p=require(db,user,case,['PROPOSED'])
 decision=c.add(db,user,'disposition_decision',{'case_object_id':case['object_id'],'proposal_id':p['id'],'decision':f.decision,'reason':user['reason'],'financial_approval':'NOT_GRANTED'},case,{'proposal':p['id']})
 status='RETURNED' if f.decision=='RETURN' else 'DEFERRED' if p['data']['treatment'] in ('HOLD','TRANSFER') else 'APPROVED'
 return advance(db,user,case,p,{'status':status,'decision_id':decision['id']},{'decision':decision['id']})
def report(db,user,f,case):
 p=require(db,user,case,['APPROVED'])
 if p['data']['treatment']!='EXTERNAL_CORRECTION':c.fail('WRONG_TREATMENT')
 inp=c.get(db,user,case['data']['input_id'],'input');snap=inp['data']['snapshot'];fee=snap['data']['fee_charges'][0];op=snap['data']['wms_operations'][0]
 expected={'original_charge_id':case['data']['charge_version_id'],'base_input_id':inp['id'],'quote_id':snap['bindings']['quote'],'work_id':snap['bindings']['work'],'sho_id':op['sho_id'],'operation_id':op['operation_id'],'sku':op['sku'],'charge_date':fee['charge_date']}
 if any(getattr(f,k)!=v for k,v in expected.items()):c.fail('CORRECTION_BUSINESS_LINK_MISMATCH',422)
 if f.external_charge_id==fee['charge_id']:c.fail('CORRECTION_ID_MUST_DIFFER',422)
 r=c.add(db,user,'correction',{'case_object_id':case['object_id'],**f.model_dump(),'origin':'EXTERNAL_CORRECTION_REPORTED','currency':'USD','unit':'PC','financial_approval':'NOT_GRANTED','authenticity':'NOT_VERIFIED'},case,{'original_charge':f.original_charge_id,'input':inp['id'],'quote':f.quote_id,'work':f.work_id,'disposition':p['id']})
 namespace='external_correction:'+case['tenant_id']+':'+case['warehouse_id']
 if db.execute('SELECT 1 FROM business_keys WHERE namespace=? AND key=?',(namespace,f.external_charge_id)).fetchone():c.fail('DUPLICATE_CORRECTION_ID')
 db.execute('INSERT INTO business_keys VALUES(?,?,?)',(namespace,f.external_charge_id,r['object_id']))
 return advance(db,user,case,p,{'status':'REPORTED','correction_id':r['id']},{'correction':r['id']})
def verify(db,user,f,case):
 p=require(db,user,case,['APPROVED','REPORTED'])
 if p['data']['treatment']=='DISMISS':
  _,states=findings_states(db,user,case)
  if set(states.values())!={'DISMISSED_EXCEPTION'}:c.fail('ALL_FINDINGS_REVIEW_REQUIRED')
  v=c.add(db,user,'resolution_verification',{'case_object_id':case['object_id'],'disposition_id':p['id'],'result':'HUMAN_DISMISSAL_REVIEWED','input_id':case['data']['input_id'],'run_id':case['data']['run_id'],'basis':p['data']['basis'],'financial_approval':'NOT_GRANTED'},case,{'disposition':p['id'],'run':case['data']['run_id']})
  return advance(db,user,case,p,{'status':'VERIFIED','verification_id':v['id']},{'verification':v['id']})
 if p['data']['treatment']!='EXTERNAL_CORRECTION' or p['data']['status']!='REPORTED':c.fail('EXECUTION_EVIDENCE_REQUIRED')
 corr=c.get(db,user,p['data']['correction_id'],'correction');old=c.get(db,user,case['data']['input_id'],'input');snap=deepcopy(old['data']['snapshot']);fee=snap['data']['fee_charges'][0];data=corr['data']
 for field in ('fee_qty','unit_price','amount_ex_tax','charge_date'):fee[field]=data[field]
 fee['charge_id']=data['external_charge_id'];fee['source_ref']=audit.source(corr,'fee_charges',fee['charge_id']);snap['bindings']['charge']=corr['id'];snap['adapter_version']='external-correction-b1-v1'
 inp=c.add(db,user,'input',{'snapshot':snap,'input_hash':c.sha(snap),'parent_input_id':old['id'],'purpose':'CORRECTION_VERIFICATION_ONLY'},case,{**snap['bindings'],'parent_input':old['id']})
 run=audit.run(db,user,inp,c.raw(db,case['data']['run_id']))
 passed=run['data']['result']['audit_result']=='NO_ISSUE_FOUND'
 v=c.add(db,user,'resolution_verification',{'case_object_id':case['object_id'],'disposition_id':p['id'],'correction_id':corr['id'],'input_id':inp['id'],'run_id':run['id'],'result':'VERIFIED_NO_RULE_ISSUE' if passed else 'UNRESOLVED','financial_approval':'NOT_GRANTED'},case,{'disposition':p['id'],'correction':corr['id'],'input':inp['id'],'run':run['id']})
 return advance(db,user,case,p,{'status':'VERIFIED' if passed else 'VERIFICATION_FAILED','verification_id':v['id']},{'verification':v['id']})
def close(db,user,f,case):
 p=require(db,user,case,['VERIFIED'])
 decision=c.get(db,user,p['data']['decision_id'],'disposition_decision')
 v=c.get(db,user,p['data']['verification_id'],'resolution_verification')
 if decision['data']['decision']!='APPROVE' or v['data']['result'] not in ('VERIFIED_NO_RULE_ISSUE','HUMAN_DISMISSAL_REVIEWED'):c.fail('DISPOSITION_CLOSURE_BLOCKED')
 if v['data']['case_object_id']!=case['object_id']:c.fail('CROSS_TASK_VERIFICATION')
 closure=c.add(db,user,'closure',{'case_object_id':case['object_id'],'closure_scope':'EXPLICIT_SYNTHETIC_FINDINGS_ONLY','closure_type':'EXTERNAL_CORRECTION_VERIFIED' if p['data']['treatment']=='EXTERNAL_CORRECTION' else 'EXCEPTION_DISMISSED_BY_HUMAN','original_input_id':p['data']['input_id'],'original_run_id':p['data']['run_id'],'verification_id':v['id'],'decision_id':decision['id'],'financial_approval':'NOT_GRANTED','business_authorization':'NOT_VERIFIED','reason':user['reason']},case,{'disposition':p['id'],'verification':v['id'],'decision':decision['id']})
 result=advance(db,user,case,p,{'status':'CLOSED','closure_id':closure['id']},{'closure':closure['id']})
 result=audit.revise_case(db,user,result,{'status':'DISPOSITION_CLOSED'},{'closure':closure['id']})
 if case['data']['ticket_object_id']:
  ticket=c.get(db,user,case['data']['ticket_object_id'],'ticket',current=True)
  c.add(db,user,'ticket',{**ticket['data'],'status':'CLOSED','closure_id':closure['id'],'closure_type':closure['data']['closure_type']},ticket,{'closure':closure['id']},parent=ticket)
 return result
def view(db,user,case):
 p=current(db,user,case);all_records=c.all_heads(db,user)
 related=[r for r in all_records if r['kind'] in ('disposition','disposition_decision','correction','resolution_verification') and r['data'].get('case_object_id')==case['object_id']]
 stale=bool(audit.stale(db,case)) or bool(p and any(case['data'][k]!=p['data'][k] for k in ('input_id','run_id')))
 actions=[]
 if not stale and case['data']['status']=='OPEN':
  if not p or p['data']['status'] in FINAL:
   if user['role']=='FINANCE':actions=['propose_disposition']
  elif p:
   status=p['data']['status'];t=p['data']['treatment']
   if status=='PROPOSED' and user['role']=='SUPERVISOR':actions=['decide_disposition']
   if status=='APPROVED' and user['role']=='FINANCE':actions=['report_correction'] if t=='EXTERNAL_CORRECTION' else ['verify_disposition']
   if status=='REPORTED' and user['role']=='FINANCE':actions=['verify_disposition']
   if status=='VERIFIED' and user['role']=='SUPERVISOR':actions=['close_disposition']
   if status=='VERIFICATION_FAILED' and user['role']=='SUPERVISOR':actions=['return_disposition']
 return {'current':p,'records':related,'stale':stale,'actions':actions,'financial_approval':'NOT_GRANTED','original_result_preserved':True}
def return_failed(db,user,f,case):
 p=require(db,user,case,['VERIFICATION_FAILED'])
 d=c.add(db,user,'disposition_decision',{'case_object_id':case['object_id'],'proposal_id':p['id'],'decision':'RETURN','reason':user['reason'],'financial_approval':'NOT_GRANTED'},case,{'proposal':p['id']})
 return advance(db,user,case,p,{'status':'RETURNED','return_id':d['id']},{'return':d['id']})
