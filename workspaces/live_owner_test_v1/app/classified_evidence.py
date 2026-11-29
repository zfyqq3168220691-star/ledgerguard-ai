"""Scoped typed evidence review; acceptance never means financial authorization."""
from decimal import Decimal,ROUND_HALF_UP
from typing import Any,Literal
from pydantic import Field
from . import core as c,schemas as m,audit,disposition,collaboration as coll

SCOPES=['tenant_id','organization_id','customer_id','warehouse_id']
FIELDS={
 'work':['completed_qty','completed_at','status','request_object_id','operation_id','sho_id','sku'],
 'quote':['unit_price','valid_from','valid_to','unit','currency','status','policy','demo_policy_ack'],
 'charge':['fee_qty','unit_price','amount_ex_tax','charge_date','sku','request_object_id','work_id','quote_id','unit','currency'],
 'document':['note','status','signed'],
 'event_note':['note','operation_id','related_operation_id'],
}
PROFILES={
 'QUANTITY':{'title':'数量核验','groups':['work'],'assignee':'warehouse','codes':['R_QTY','R_MISSING_EVIDENCE']},
 'RATE':{'title':'单价与适用报价','groups':['quote'],'assignee':'finance','codes':['R_RATE']},
 'AMOUNT':{'title':'金额与计算依据','groups':['charge','work','quote'],'assignee':'finance','codes':['R_AMOUNT']},
 'AUTHORIZATION':{'title':'收费授权候选材料','groups':['document'],'assignee':'warehouse','codes':[]},
 'DUPLICATE':{'title':'疑似重复候选关系','groups':['event_note'],'assignee':'warehouse','codes':['R_DUPLICATE_EVENT']},
}
CAT=Literal['QUANTITY','RATE','AMOUNT','AUTHORIZATION','DUPLICATE']
class Open(m.Strict):
 category:CAT
 question:str=Field(min_length=4,max_length=400)
class Material(m.Strict):
 base_input_id:str=Field(max_length=100)
 work_id:str=Field(max_length=100)
 document_ref:str=Field(min_length=5,max_length=120)
 facts:dict[str,Any]
class Ref(m.Strict):
 key:str=Field(max_length=100)
 source_version_id:str=Field(max_length=100)
 field:str=Field(max_length=100)
 value:Any
 source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
class Submit(m.Strict):
 refs:list[Ref]=Field(max_length=80)
 explanation:str=Field(min_length=4,max_length=600)
class Decide(m.Strict):
 submission_id:str=Field(max_length=100)
 decision:Literal['ACCEPT','RETURN']

def context(db,user,req):
 case=c.get(db,user,req['data']['case_object_id'],'case',current=True)
 snap=c.get(db,user,req['data']['base_input_id'],'input')['data']['snapshot']
 return case,snap
def is_stale(db,case,req):
 return bool(audit.stale(db,case)) or case['data']['input_id']!=req['data']['base_input_id'] or case['data']['run_id']!=req['data']['base_run_id']
def fresh(db,user,req):
 case,snap=context(db,user,req)
 if case['data']['status']!='OPEN':c.fail('CASE_ALREADY_CLOSED')
 if is_stale(db,case,req):c.fail('EVIDENCE_REQUEST_STALE')
 if case['data'].get('evidence_status')=='LATER_EVIDENCE_PENDING_REVIEW':c.fail('LATER_EVIDENCE_REVIEW_REQUIRED')
 disposition.legacy_guard(db,user,case)
 run=c.raw(db,case['data']['run_id'])
 if run['data']['input_id']!=case['data']['input_id']:c.fail('STALE_RUN_FOR_INPUT')
 return case,snap
def required(category):
 return [group+'.'+field for group in PROFILES[category]['groups'] for field in FIELDS[group]+SCOPES]
def ancestors(db,ident):
 result=set()
 while ident and ident not in result:
  result.add(ident);r=c.raw(db,ident);ident=r.get('parent_id') if r else None
 return result
def source_allowed(db,user,req,snap,node,group):
 if node['kind']=='typed_material':
  return node['data']['case_object_id']==req['data']['case_object_id'] and node['data']['base_input_id']==req['data']['base_input_id'] and node['data']['group']==group and (node['created_by']==req['data']['assignee'] or db.execute("SELECT 1 FROM records WHERE kind='responsibility' AND json_extract(payload,'$.data.target_id')=? AND json_extract(payload,'$.data.previous_assignee')=? AND json_extract(payload,'$.created_at')>=?",(req['object_id'],node['created_by'],node['created_at'])).fetchone() is not None)
 expected={'work':'work','quote':'quote','charge':('draft','imported')}.get(group)
 if expected is None or node['kind'] not in (expected if isinstance(expected,tuple) else (expected,)):return False
 ident=snap['bindings'][{'work':'work','quote':'quote','charge':'charge'}[group]]
 return node['id'] in (ancestors(db,ident) if group in ('work','quote') else {ident})
def get_value(node,field):
 if field in SCOPES:return node[field]
 if not field.startswith('data.'):c.fail('INVALID_EVIDENCE_FIELD',422)
 name=field[5:]
 if name not in node['data']:c.fail('INVALID_EVIDENCE_FIELD',422)
 return node['data'][name]
def refs_for(node,group):
 return [{'key':group+'.'+name,'source_version_id':node['id'],'field':name if name in SCOPES else 'data.'+name,'value':node[name] if name in SCOPES else node['data'][name],'source_sha256':node['sha256']} for name in FIELDS[group]+SCOPES if name in SCOPES or name in node['data']]
def analyze(db,user,req,refs):
 _,snap=context(db,user,req);keys=set();facts=[];nodes={};wanted=set(required(req['data']['category']))
 for ref in refs:
  r=ref.model_dump() if isinstance(ref,Ref) else ref
  if r['key'] not in wanted or r['key'] in keys:c.fail('INVALID_EVIDENCE_DEPENDENCY',422)
  keys.add(r['key']);group,name=r['key'].split('.',1)
  if r['field']!=(name if name in SCOPES else 'data.'+name):c.fail('INVALID_EVIDENCE_FIELD',422)
  node=c.get(db,user,r['source_version_id'])
  if not source_allowed(db,user,req,snap,node,group):c.fail('EVIDENCE_SOURCE_OUT_OF_CASE',422)
  actual=get_value(node,r['field'])
  try:matches=r['source_sha256']==node['sha256'] and c.canonical(actual)==c.canonical(r['value'])
  except (ValueError,TypeError):matches=False
  if not matches:c.fail('EVIDENCE_VALUE_OR_VERSION_MISMATCH',422)
  if group in nodes and nodes[group]['id']!=node['id']:c.fail('MIXED_EVIDENCE_SOURCE_VERSION',422)
  nodes[group]=node
  facts.append({**r,'query_status':'FOUND','queried_at':c.now(),'source_status':'SOURCE_VALUE_MATCHED','source_path':'/api/v2/records/'+node['id'],'file':node['id']+'.json','sheet':node['kind'],'row':1,'semantic_validation':'NOT_INDEPENDENTLY_CONFIRMED'})
 values={r['key']:r['value'] for r in facts}
 missing=sorted(wanted-keys | {k for k,v in values.items() if v is None or v==''})
 relation='CONFIRMED_WITHIN_SYNTHETIC_SCOPE';problems=[]
 for group,node in nodes.items():
  if any(node[k]!=req[k] for k in SCOPES):c.fail('CROSS_SCOPE_REFERENCE',422)
  if group=='work':
   op=snap['data']['wms_operations'][0]
   if any(node['data'].get(k)!=op[k] for k in ('operation_id','sho_id','sku')) or node['data'].get('request_object_id')!=c.raw(db,snap['bindings']['work'])['data']['request_object_id']:problems.append('WORK_BUSINESS_LINK_MISMATCH')
   if node['data'].get('status')!='DONE':problems.append('WORK_NOT_DONE')
  if group=='quote':
   q=node['data'];day=snap['data']['fee_charges'][0]['charge_date']
   from .rate_history import assess
   if not assess(db,node,day,True)['valid']:problems.append('RATE_POLICY_NOT_APPLICABLE')
   if node['kind']!='quote' or q.get('status')!='ACTIVE' or not q.get('demo_policy_ack') or q.get('policy')!='SIMULATED_FIXED_PC':problems.append('DRAFT_OR_UNSUPPORTED_RATE')
   if q.get('unit')!='PC' or q.get('currency')!='USD':problems.append('RATE_UNIT_CURRENCY_MISMATCH')
   if not(q.get('valid_from','~')<=day<=q.get('valid_to','')):problems.append('RATE_NOT_EFFECTIVE')
 category=req['data']['category']
 if category in ('AUTHORIZATION','DUPLICATE'):relation='CANDIDATE_ONLY_NEEDS_HUMAN'
 elif problems:relation='UNRESOLVED'
 calculation=None
 if category=='AMOUNT' and not missing:
  quantity=Decimal(str(values['charge.fee_qty']));price=Decimal(str(values['charge.unit_price']));reported=Decimal(str(values['charge.amount_ex_tax']))
  expected=(quantity*price).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
  calculation={'formula':'fee_qty * unit_price','quantity':str(quantity),'unit_price':str(price),'computed_amount':str(expected),'reported_amount':str(reported),'arithmetic_matches':expected==reported,'fee_quantity_matches_work':quantity==Decimal(str(values['work.completed_qty'])),'unit_price_matches_quote':price==Decimal(str(values['quote.unit_price'])),'financial_approval':'NOT_GRANTED'}
 return {'facts':facts,'missing_fields':missing,'field_refs_complete':not missing,'relationship_status':relation,'relationship_problems':problems,'semantic_validation':'NOT_INDEPENDENTLY_CONFIRMED','calculation':calculation,'query_status':'FOUND' if facts else 'NOT_QUERIED','derived_context':{'fee_type_code':'RELABELING','basis':'single-fee PC/USD prototype contract, not a quoted source field'},'financial_approval':'NOT_GRANTED'}
def open_request(db,user,f,case):
 from .operations import valid_assignee,eligible_owner
 assignee=eligible_owner(db,case,'WAREHOUSE' if PROFILES[f.category]['assignee']=='warehouse' else 'FINANCE',PROFILES[f.category]['assignee'])
 if not assignee:c.fail('NO_ACTIVE_SCOPED_ASSIGNEE')
 valid_assignee(db,user,case,assignee,'WAREHOUSE' if PROFILES[f.category]['assignee']=='warehouse' else 'FINANCE')
 if case['data']['status']!='OPEN':c.fail('CASE_ALREADY_CLOSED')
 audit.require_current(db,case);disposition.legacy_guard(db,user,case)
 if case['data'].get('evidence_status')=='LATER_EVIDENCE_PENDING_REVIEW':c.fail('LATER_EVIDENCE_REVIEW_REQUIRED')
 if c.raw(db,case['data']['run_id'])['data']['input_id']!=case['data']['input_id']:c.fail('STALE_RUN_FOR_INPUT')
 key=c.sha([case['object_id'],case['data']['input_id'],case['data']['run_id'],f.category])
 if db.execute('SELECT 1 FROM business_keys WHERE namespace=? AND key=?',('typed_request',key)).fetchone():c.fail('EVIDENCE_REQUEST_ALREADY_EXISTS')
 run=c.raw(db,case['data']['run_id']);indices=[str(i) for i,x in enumerate(run['data']['result']['findings']) if x['code'] in PROFILES[f.category]['codes']]
 req=c.add(db,user,'evidence_request',{'case_object_id':case['object_id'],'base_input_id':case['data']['input_id'],'base_run_id':case['data']['run_id'],'category':f.category,'question':f.question,'finding_indices':indices,'assignee':assignee,'status':'WAITING_MATERIAL','latest_submission_id':None,'latest_decision_id':None,'financial_approval':'NOT_GRANTED'},case,{'case':case['id'],'input':case['data']['input_id'],'run':case['data']['run_id']})
 db.execute('INSERT INTO business_keys VALUES(?,?,?)',('typed_request',key,req['object_id']));return req
def record_material(db,user,f,req):
 _,snap=fresh(db,user,req)
 if user['id']!=req['data']['assignee']:c.fail('EVIDENCE_NOT_ASSIGNED',403)
 if req['data']['status']!='WAITING_MATERIAL':c.fail('EVIDENCE_ILLEGAL_STATE')
 category=req['data']['category'];group={'QUANTITY':'work','AUTHORIZATION':'document','DUPLICATE':'event_note'}.get(category)
 if not group:c.fail('USE_NATIVE_BUSINESS_SOURCE',422)
 if f.base_input_id!=req['data']['base_input_id'] or f.work_id!=snap['bindings']['work']:c.fail('EVIDENCE_BUSINESS_LINK_MISMATCH',422)
 if set(f.facts)-set(FIELDS[group]):c.fail('INVALID_EVIDENCE_FIELD',422)
 op=snap['data']['wms_operations'][0];facts=dict(f.facts)
 if group=='work':
  if any(facts.get(k)!=op[k] for k in ('operation_id','sho_id','sku')) or facts.get('request_object_id')!=c.raw(db,f.work_id)['data']['request_object_id']:c.fail('EVIDENCE_BUSINESS_LINK_MISMATCH',422)
  if facts.get('completed_qty') is not None:
   try:facts['completed_qty']=m.quantity(str(facts['completed_qty']))
   except ValueError:c.fail('INVALID_FIELDS',422)
  if facts.get('status') not in ('DONE','PROCESSING'):c.fail('INVALID_FIELDS',422)
  if facts.get('completed_at') is not None:
   from datetime import datetime
   try:stamp=datetime.fromisoformat(facts['completed_at']);assert stamp.tzinfo is not None
   except (ValueError,TypeError,AssertionError):c.fail('INVALID_FIELDS',422)
 if group=='document' and (not isinstance(facts.get('signed'),bool) or facts.get('status') not in ('DRAFT','REPORTED_APPROVED','UNKNOWN')):c.fail('INVALID_FIELDS',422)
 if group=='event_note' and facts.get('operation_id')!=op['operation_id']:c.fail('EVIDENCE_BUSINESS_LINK_MISMATCH',422)
 for name,v in facts.items():
  if name=='signed':continue
  if v is not None and (not isinstance(v,str) or len(v)>600):c.fail('INVALID_FIELDS',422)
 return c.add(db,user,'typed_material',{'case_object_id':req['data']['case_object_id'],'base_input_id':f.base_input_id,'group':group,'document_ref':f.document_ref,'provenance':'USER_DECLARED_SYNTHETIC_NOT_AUTHENTICATED',**facts},req,{'request':req['id'],'work':f.work_id,'input':f.base_input_id})
def submit(db,user,f,req):
 fresh(db,user,req)
 if user['id']!=req['data']['assignee']:c.fail('EVIDENCE_NOT_ASSIGNED',403)
 if req['data']['status']!='WAITING_MATERIAL':c.fail('EVIDENCE_ILLEGAL_STATE')
 check=analyze(db,user,req,f.refs)
 sub=c.add(db,user,'typed_submission',{'case_object_id':req['data']['case_object_id'],'request_object_id':req['object_id'],'base_input_id':req['data']['base_input_id'],'explanation':f.explanation,'explanation_status':'SUBMITTER_STATEMENT_NOT_INDEPENDENTLY_VERIFIED','refs':[r.model_dump() for r in f.refs],'check':check},req,{'request':req['id'],**{'source_'+str(i):ref.source_version_id for i,ref in enumerate(f.refs)}})
 return c.add(db,user,'evidence_request',{**req['data'],'status':'SUBMITTED','latest_submission_id':sub['id']},req,{'submission':sub['id']},parent=req)
def decide(db,user,f,req):
 fresh(db,user,req)
 if req['data']['status']!='SUBMITTED' or f.submission_id!=req['data']['latest_submission_id']:c.fail('SUBMISSION_VERSION_MISMATCH')
 sub=c.get(db,user,f.submission_id,'typed_submission')
 if sub['data']['request_object_id']!=req['object_id'] or sub['data']['base_input_id']!=req['data']['base_input_id']:c.fail('CROSS_TASK_SUBMISSION',422)
 check=analyze(db,user,req,sub['data']['refs'])
 if f.decision=='ACCEPT' and (check['missing_fields'] or check['relationship_problems']):c.fail('EVIDENCE_INCOMPLETE_OR_UNRELATED',422)
 decision=c.add(db,user,'typed_decision',{'case_object_id':req['data']['case_object_id'],'request_object_id':req['object_id'],'submission_id':sub['id'],'decision':f.decision,'reason':user['reason'],'check':check,'financial_approval':'NOT_GRANTED'},req,{'request':req['id'],'submission':sub['id']})
 refs={'decision':decision['id']};status='WAITING_MATERIAL'
 if f.decision=='ACCEPT':
  old=[r for r in c.all_heads(db,user,'evidence_review_set') if r['data']['case_object_id']==req['data']['case_object_id']]
  parent=old[-1] if old else None;entries=dict(parent['data']['entries']) if parent else {};previous=entries.get(req['data']['category'])
  entry={'request_object_id':req['object_id'],'decision_id':decision['id'],'submission_id':sub['id'],'base_input_id':req['data']['base_input_id'],'status':'CANDIDATE_RECORDED' if req['data']['category'] in ('AUTHORIZATION','DUPLICATE') else 'ACCEPTED_FOR_REVIEW','facts':check['facts']}
  changes=[];before={r['key']:r for r in previous['facts']} if previous else {}
  for fact in check['facts']:
   prior=before.get(fact['key'])
   if not prior or (prior['value'],prior['source_version_id'])!=(fact['value'],fact['source_version_id']):changes.append({'key':fact['key'],'before':prior['value'] if prior else None,'after':fact['value'],'before_source':prior['source_version_id'] if prior else None,'after_source':fact['source_version_id']})
  entries[req['data']['category']]=entry
  review=c.add(db,user,'evidence_review_set',{'case_object_id':req['data']['case_object_id'],'entries':entries,'changes':changes,'formal_audit_input_changed':False,'financial_approval':'NOT_GRANTED'},req,{'decision':decision['id'],**({'previous':parent['id']} if parent else {})},parent=parent)
  refs['review_set']=review['id'];status=entry['status']
 return c.add(db,user,'evidence_request',{**req['data'],'status':status,'latest_decision_id':decision['id']},req,refs,parent=req)
def apply_quantity(db,user,f,req):
 case,snap=fresh(db,user,req)
 if req['data']['category']!='QUANTITY' or req['data']['status']!='ACCEPTED_FOR_REVIEW':c.fail('QUANTITY_ADOPTION_NOT_ALLOWED')
 decision=c.get(db,user,req['data']['latest_decision_id'],'typed_decision');sub=c.get(db,user,req['data']['latest_submission_id'],'typed_submission')
 check=analyze(db,user,req,sub['data']['refs']);nodes={r['source_version_id'] for r in check['facts']}
 if check['missing_fields'] or check['relationship_problems'] or len(nodes)!=1:c.fail('EVIDENCE_INCOMPLETE_OR_UNRELATED',422)
 material=c.get(db,user,next(iter(nodes)))
 if material['kind']!='typed_material' or c.creator_role(db,material)!='WAREHOUSE':c.fail('WAREHOUSE_MATERIAL_REQUIRED',422)
 from .operations import eligible_owner
 warehouse_owner=eligible_owner(db,case,'WAREHOUSE','warehouse')
 if not case['data']['ticket_object_id'] and not warehouse_owner:c.fail('NO_ACTIVE_SCOPED_ASSIGNEE')
 ticket=c.get(db,user,case['data']['ticket_object_id'],'ticket',current=True) if case['data']['ticket_object_id'] else coll.open_ticket(db,user,m.Ticket(assignee=warehouse_owner),case)
 case=c.get(db,user,case['object_id'],'case',current=True)
 if ticket['data']['status']!='WAITING_EVIDENCE':c.fail('TICKET_NOT_READY_FOR_EVIDENCE')
 op=snap['data']['wms_operations'][0];fields={'work_id':snap['bindings']['work'],'operation_id':op['operation_id'],'sho_id':op['sho_id'],'sku':op['sku'],'completed_qty':material['data']['completed_qty'],'document_ref':material['data']['document_ref']}
 transcribed=c.add(db,user,'submission',{'case_object_id':case['object_id'],'ticket_object_id':ticket['object_id'],'input_id':case['data']['input_id'],'work_id':fields['work_id'],'fields':fields,'status':'SUBMITTED','provenance':'FINANCE_TRANSCRIPTION_OF_ACCEPTED_WAREHOUSE_MATERIAL','material_id':material['id'],'typed_decision_id':decision['id'],'supersedes_id':ticket['data']['latest_submission_id']},ticket,{'material':material['id'],'typed_decision':decision['id'],'ticket':ticket['id'],'input':case['data']['input_id']})
 ticket=coll.ticket_version(db,user,ticket,{'status':'EVIDENCE_SUBMITTED','latest_submission_id':transcribed['id']},{'submission':transcribed['id']})
 ticket=coll.decide(db,user,m.Decision(submission_id=transcribed['id'],decision='ACCEPT'),ticket)
 return c.add(db,user,'evidence_request',{**req['data'],'status':'APPLIED','applied_input_id':ticket['data']['input_id'],'ticket_object_id':ticket['object_id']},req,{'ticket':ticket['id'],'adopted_input':ticket['data']['input_id'],'material':material['id']},parent=req)
def view(db,user,case):
 reqs=[r for r in c.all_heads(db,user,'evidence_request') if r['data']['case_object_id']==case['object_id']]
 all_rows=c.all_heads(db,user);result=[]
 for req in reqs:
  stale=is_stale(db,case,req);_,snap=context(db,user,req);sources={}
  for group in PROFILES[req['data']['category']]['groups']:
   sources[group]=[{'record':r,'refs':refs_for(r,group)} for r in all_rows if source_allowed(db,user,req,snap,r,group)]
   # Ancestor versions may not be heads; include them explicitly for honest draft/history review.
   if group in ('work','quote'):
    for ident in ancestors(db,snap['bindings'][group]):
     node=c.get(db,user,ident)
     if all(x['record']['id']!=ident for x in sources[group]):sources[group].append({'record':node,'refs':refs_for(node,group)})
  sub=c.get(db,user,req['data']['latest_submission_id'],'typed_submission') if req['data']['latest_submission_id'] else None
  decisions=[r for r in all_rows if r['kind']=='typed_decision' and r['data']['request_object_id']==req['object_id']]
  work=c.raw(db,snap['bindings']['work']);op=snap['data']['wms_operations'][0]
  defaults={'base_input_id':req['data']['base_input_id'],'work_id':work['id'],'facts':{'completed_qty':None,'completed_at':op['completed_at'],'status':'DONE','request_object_id':work['data']['request_object_id'],'operation_id':op['operation_id'],'sho_id':op['sho_id'],'sku':op['sku']}}
  source_ids={x['source_version_id'] for x in sub['data']['refs']} if sub else set()
  warehouse_material=len(source_ids)==1 and (node:=c.raw(db,next(iter(source_ids))))['kind']=='typed_material' and c.creator_role(db,node)=='WAREHOUSE'
  exceptional=c.raw(db,req['data']['base_run_id'])['data']['result']['audit_result']!='NO_ISSUE_FOUND'
  result.append({'record':req,'stale':stale,'required_fields':required(req['data']['category']),'sources':sources,'submission':sub,'decisions':decisions,'submitter':req['data']['assignee'],'material_defaults':defaults,'can_apply':not stale and exceptional and warehouse_material and req['data']['category']=='QUANTITY' and req['data']['status']=='ACCEPTED_FOR_REVIEW' and user['role']=='FINANCE'})
 reviews=[r for r in all_rows if r['kind']=='evidence_review_set' and r['data']['case_object_id']==case['object_id']]
 history=[]
 if reviews:
  history=[c.unpack(r) for r in db.execute('SELECT payload FROM records WHERE object_id=? ORDER BY version',(reviews[-1]['object_id'],))]
 p=disposition.current(db,user,case)
 mutable=case['data']['status']=='OPEN' and case['data'].get('evidence_status')!='LATER_EVIDENCE_PENDING_REVIEW' and not audit.stale(db,case) and c.raw(db,case['data']['run_id'])['data']['input_id']==case['data']['input_id'] and not(p and p['data']['status'] not in disposition.FINAL)
 return {'profiles':PROFILES,'requests':result,'review_versions':history,'can_mutate':bool(mutable),'financial_approval':'NOT_GRANTED','semantic_validation':'NOT_INDEPENDENTLY_CONFIRMED'}
