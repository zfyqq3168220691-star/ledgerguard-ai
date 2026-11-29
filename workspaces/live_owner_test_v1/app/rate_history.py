"""Explicit synthetic rate applicability policy; original records and amounts never change."""
from datetime import date,timedelta
from typing import Literal
from pydantic import Field
from . import core as c,schemas as m,upstream as u

class Policy(m.Strict):
 source_quote_id:str=Field(max_length=100)
 policy:Literal['RETAIN_HISTORICAL','FUTURE_ONLY','REVOKED','HISTORICAL_CORRECTION']
 expected_policy_version:int=Field(ge=0)
 support_ref:str=Field(min_length=5,max_length=160)
 prototype_ack:Literal[True]
class Revalidate(m.Strict):
 quote_id:str=Field(max_length=100)
 base_input_id:str=Field(max_length=100)
 base_run_id:str=Field(max_length=100)
 acknowledge_superseded_work:Literal[True]

def current_policy(db,quote_id):
 row=db.execute("SELECT object_id FROM business_keys WHERE namespace='rate_policy' AND key=?",(quote_id,)).fetchone()
 return c.head(db,row[0]) if row else None
def assess(db,q,day,existing=True):
 d=q['data'];head=c.head(db,q['object_id']);policy=current_policy(db,q['id']);pd=policy['data'] if policy else {};code=None
 if d['status']!='ACTIVE' or d['policy']!='SIMULATED_FIXED_PC' or not d.get('demo_policy_ack') or d['unit']!='PC' or d['currency']!='USD':code='RATE_NOT_CONFIRMED'
 elif pd.get('policy') in ('REVOKED','HISTORICAL_CORRECTION'):code='RATE_REVOKED' if pd['policy']=='REVOKED' else 'RATE_HISTORY_CORRECTED'
 elif not head or head['data']['status']=='DISABLED':code='RATE_DISABLED'
 elif not d['valid_from']<=str(day)<=d['valid_to']:code='RATE_NOT_EFFECTIVE'
 elif q['id']!=head['id']:
  if not existing or pd.get('policy') not in ('RETAIN_HISTORICAL','FUTURE_ONLY'):code='STALE_SOURCE_VERSION'
  elif pd['policy']=='FUTURE_ONLY' and str(day)>=pd['cutover_day']:code='NEW_RATE_BINDING_REQUIRED'
 result={'valid':code is None,'code':code,'quote_version_id':q['id'],'current_quote_id':head['id'] if head else None,'policy_id':policy['id'] if policy else None,'policy':pd.get('policy','CURRENT_VERSION_ONLY'),'business_day':str(day),'effective_from':d['valid_from'],'effective_to':min(d['valid_to'],str(date.fromisoformat(pd['cutover_day'])-timedelta(days=1))) if pd.get('policy')=='FUTURE_ONLY' else d['valid_to'],'recorded_at':policy['created_at'] if policy else q['created_at'],'replacement_quote_id':pd.get('replacement_quote_id'),'financial_approval':'NOT_GRANTED'}
 from .quote_applicability import explain
 result['quote_applicability']=explain(db,q,day,result)
 return result
def require(db,q,day,existing=True):
 a=assess(db,q,day,existing)
 if not a['valid']:c.fail(a['code'])
 return a
def overlaps(db,user,trial,exclude_objects=(),allow_history_replacement=False):
 """Consider current active rates AND explicitly retained historical windows."""
 candidates={r['id']:r for r in c.all_heads(db,user,'quote') if r['data']['status']=='ACTIVE'}
 for p in c.all_heads(db,user,'rate_policy'):
  if p['data']['policy'] in ('RETAIN_HISTORICAL','FUTURE_ONLY'):
   q=c.raw(db,p['data']['source_quote_id']);candidates[q['id']]=q
 for q in candidates.values():
  if q['id']==trial['id']:continue
  if (q['object_id'] in exclude_objects and (allow_history_replacement or current_policy(db,q['id']) is None)) or any(q[k]!=trial[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')):continue
  a=assess(db,q,q['data']['valid_from'])
  if not a['valid']:continue
  if not (a['effective_to']<trial['data']['valid_from'] or a['effective_from']>trial['data']['valid_to']):c.fail('AMBIGUOUS_ACTIVE_RATE')
def change(db,user,f,target):
 old=c.get(db,user,f.source_quote_id,'quote');u.same(old,target)
 if old['object_id']!=target['object_id'] or old['data']['status']!='ACTIVE':c.fail('EXACT_ACTIVE_HISTORY_REQUIRED',422)
 previous=current_policy(db,old['id'])
 if f.expected_policy_version!=(previous['version'] if previous else 0):c.fail('STALE_RATE_POLICY')
 if target['data']['status']=='DISABLED':c.fail('RATE_DISABLED')
 replacement=None;cutover=None
 if f.policy in ('FUTURE_ONLY','HISTORICAL_CORRECTION'):
  if target['data']['status']!='DRAFT' or target['id']==old['id']:c.fail('RATE_REVISION_DRAFT_REQUIRED')
  data={**target['data'],'status':'ACTIVE','demo_policy_ack':True};trial={**target,'data':data};u.policy(trial,data['valid_from'])
  if f.policy=='FUTURE_ONLY':
   if data['valid_from']<=old['data']['valid_from']:c.fail('FUTURE_CUTOVER_REQUIRED',422)
   cutover=data['valid_from']
  elif (data['valid_from'],data['valid_to'])!=(old['data']['valid_from'],old['data']['valid_to']):c.fail('CORRECTION_WINDOW_MUST_MATCH',422)
  overlaps(db,user,trial,(old['object_id'],),True)
  replacement=c.add(db,user,'quote',data,target,{'previous_applicable_quote':old['id'],'customer':c.head(db,target['customer_id'])['id']},parent=target)
  c.event(db,user,'PUBLISH_EXPLICIT_RATE_REVISION',user['reason'],replacement)
 policy=c.add(db,user,'rate_policy',{'source_quote_id':old['id'],'quote_object_id':old['object_id'],'policy':f.policy,'cutover_day':cutover,'replacement_quote_id':replacement['id'] if replacement else None,'support_ref':f.support_ref,'business_effective_from':replacement['data']['valid_from'] if replacement else old['data']['valid_from'],'business_effective_to':replacement['data']['valid_to'] if replacement else old['data']['valid_to'],'recorded_at':c.now(),'prototype_ack':True,'business_authorization':'NOT_VERIFIED','financial_approval':'NOT_GRANTED'},old,{'source_quote':old['id'],**({'replacement':replacement['id']} if replacement else {})},parent=previous)
 if not previous:db.execute('INSERT INTO business_keys VALUES(?,?,?)',('rate_policy',old['id'],policy['object_id']))
 # Retaining a full old window cannot silently authorize overlapping current rates.
 if f.policy=='RETAIN_HISTORICAL':overlaps(db,user,old)
 return policy
def impact(db,user,ident):
 q=c.get(db,user,ident,'quote',current=True) if c.head(db,ident) else c.get(db,user,ident,'quote')
 history=[c.unpack(x) for x in db.execute('SELECT payload FROM records WHERE object_id=? ORDER BY version',(q['object_id'],))]
 ids={x['id'] for x in history};requests=[];charges=[];cases=[]
 for kind,output in [('request',requests),('draft',charges),('imported',charges)]:
  for r in c.all_heads(db,user,kind):
   if r['data'].get('quote_id') in ids:
    chosen=c.raw(db,r['data']['quote_id']);day=r['data'].get('charge_date',r['data'].get('service_day'));output.append({'record':r,'applicability':assess(db,chosen,day)})
 for r in c.all_heads(db,user,'case'):
  inp=c.raw(db,r['data']['input_id']);qid=inp['data']['snapshot']['bindings']['quote']
  if qid in ids:cases.append({'record':r,'applicability':assess(db,c.raw(db,qid),inp['data']['snapshot']['data']['fee_charges'][0]['charge_date'])})
 return {'quote':q,'history':history,'policies':[{'quote_id':x['id'],'policy':current_policy(db,x['id'])} for x in history if x['data']['status']=='ACTIVE'],'requests':requests[:50],'charges':charges[:50],'cases':cases[:50],'counts':{'requests':len(requests),'charges':len(charges),'cases':len(cases)},'policy_is_prototype_only':True}
def revalidate(db,user,f,case):
 from . import audit,collaboration,disposition,operations
 if f.base_input_id!=case['data']['input_id'] or f.base_run_id!=case['data']['run_id']:c.fail('RATE_BINDING_BASE_MISMATCH')
 p=disposition.current(db,user,case)
 if p and p['data']['status'] not in disposition.FINAL:c.fail('DISPOSITION_FLOW_REQUIRES_MANUAL_REOPEN')
 old_input=c.get(db,user,f.base_input_id,'input');old_run=c.get(db,user,f.base_run_id,'run');snap=old_input['data']['snapshot'];q=c.get(db,user,f.quote_id,'quote');u.same(q,case)
 app=require(db,q,snap['data']['fee_charges'][0]['charge_date'],True)
 charge=c.get(db,user,case['data']['charge_version_id']);work=c.get(db,user,snap['bindings']['work']);u.fresh(db,work)
 selection=c.add(db,user,'rate_selection',{'case_object_id':case['object_id'],'old_input_id':old_input['id'],'old_run_id':old_run['id'],'old_quote_id':snap['bindings']['quote'],'selected_quote_id':q['id'],'policy_id':app['policy_id'],'reason':user['reason'],'financial_approval':'NOT_GRANTED'},case,{'old_input':old_input['id'],'old_run':old_run['id'],'quote':q['id'],**({'policy':app['policy_id']} if app['policy_id'] else {})})
 inp=audit.make_input(db,user,charge,work,old_input,quote=q,selection=selection);run=audit.run(db,user,inp,old_run)
 c.add(db,user,'reaudit_link',{'case_object_id':case['object_id'],'old_input_id':old_input['id'],'new_input_id':inp['id'],'old_run_id':old_run['id'],'new_run_id':run['id'],'reason_type':'EXPLICIT_RATE_REVALIDATION'},case,{'old_run':old_run['id'],'new_run':run['id'],'selection':selection['id']})
 result=audit.revise_case(db,user,case,{'status':'OPEN','input_id':inp['id'],'run_id':run['id'],'review_status':'PENDING','latest_review_id':None,'rate_selection_id':selection['id'],'evidence_status':None},{'rate_selection':selection['id']})
 if case['data'].get('ticket_object_id'):
  t=c.get(db,user,case['data']['ticket_object_id'],'ticket',current=True)
  needs_quantity=bool(inp['data']['snapshot']['missing_evidence'])
  collaboration.ticket_version(db,user,t,{'status':'WAITING_EVIDENCE' if needs_quantity or run['data']['result']['audit_result']=='INSUFFICIENT_EVIDENCE' else 'REVIEW_PENDING','input_id':inp['id'],'run_id':run['id'],'latest_submission_id':None,'latest_review_id':None,'reopened_by_rate_selection':selection['id']},{'rate_selection':selection['id'],'input':inp['id'],'run':run['id']})
 for req in c.all_heads(db,user,'evidence_request'):
  if req['data']['case_object_id']==case['object_id'] and req['data']['status'] not in ('APPLIED','SUPERSEDED_BY_RATE_REVALIDATION'):
   c.add(db,user,'evidence_request',{**req['data'],'status':'SUPERSEDED_BY_RATE_REVALIDATION','superseded_input_id':inp['id']},req,{'selection':selection['id']},parent=req)
 return result
