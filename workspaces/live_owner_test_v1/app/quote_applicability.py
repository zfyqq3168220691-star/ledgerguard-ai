"""Read-only explanation of existing synthetic rate eligibility; never an authorization service."""
from datetime import date
from . import core as c
VERSION='quote-applicability-7.3b-p0-v1'
SCOPE=('tenant_id','organization_id','customer_id','warehouse_id')
def intact(r):return bool(r and r.get('sha256')==c.sha({k:v for k,v in r.items() if k!='sha256'}))
def persisted(db,r):
 stored=c.raw(db,r['id']);return bool(stored and stored==r)
def reference(r):return {'record_id':r['object_id'],'version_id':r['id'],'version':r['version'],'kind':r['kind'],'source_hash':r['sha256'],'source_url':'/api/v2/records/'+r['id']}

def explain(db,q,day,legacy,subject=None,policy=None):
 from .rate_history import current_policy
 head=c.head(db,q['object_id']);p=policy if policy is not None else current_policy(db,q['id']);pd=p['data'] if p else {};d=q['data'];subject=subject or q
 refs={r['id']:r for r in (q,head,p) if r};scope_ok=all(subject.get(k)==q[k] for k in SCOPE) and subject.get('data',{}).get('fee_type_code','RELABELING')=='RELABELING'
 policy_match=not p or all(p[k]==q[k] for k in SCOPE) and pd.get('source_quote_id')==q['id'] and pd.get('quote_object_id')==q['object_id'] and bool(c.head(db,p['object_id']) and c.head(db,p['object_id'])['id']==p['id'])
 evidence_ok=all(intact(r) and persisted(db,r) for r in (q,head,p) if r);missing=[]
 try:
  date.fromisoformat(str(day));date_ok=d['valid_from']<=str(day)<=d['valid_to']
  if pd.get('policy')=='FUTURE_ONLY':date_ok=date_ok and bool(pd.get('cutover_day')) and str(day)<pd['cutover_day']
 except (ValueError,TypeError):date_ok=False;missing.append('BUSINESS_DATE_UNAVAILABLE')
 hist=not head or head['id']!=q['id'];recorded=bool(p and policy_match);eligible=bool(legacy['valid'] and evidence_ok and scope_ok and policy_match)
 if not scope_ok:status='OUT_OF_SCOPE';missing.append('SUBJECT_SCOPE_OR_FEE_TYPE_MISMATCH')
 elif not policy_match:status='CONFLICTING_EVIDENCE';missing.append('POLICY_EXACT_BINDING_MISMATCH')
 elif not evidence_ok:status='INSUFFICIENT_EVIDENCE';missing.append('SOURCE_HASH_INVALID')
 elif p and not pd.get('support_ref'):status='INSUFFICIENT_EVIDENCE';missing.append('POLICY_SUPPORT_REFERENCE_MISSING');eligible=False
 elif not date_ok or legacy['code'] in ('RATE_NOT_CONFIRMED','RATE_REVOKED','RATE_HISTORY_CORRECTED','RATE_DISABLED','NEW_RATE_BINDING_REQUIRED'):status='NOT_APPLICABLE';missing.append(legacy['code'] or 'RATE_NOT_EFFECTIVE')
 elif hist:status='AUTHORIZATION_UNVERIFIED';missing.append('EXCEPTION_AUTHORIZATION_NOT_VERIFIED')
 elif not legacy['valid']:status='INSUFFICIENT_EVIDENCE';missing.append(legacy['code'] or 'ELIGIBILITY_NOT_CONFIRMED')
 else:status='APPLICABLE'
 messages={'APPLICABLE':'满足当前合成原型报价条件；不代表真实合同或收费批准。','AUTHORIZATION_UNVERIFIED':'历史报价事实可核验；历史保留或例外正式授权尚未验证，不能据此确认现实收费。','NOT_APPLICABLE':'不满足本次合成原型的状态、日期或政策条件；历史记录仍保留。','OUT_OF_SCOPE':'业务对象与报价范围或费项不一致，不采用该关联。','CONFLICTING_EVIDENCE':'政策与报价精确关联冲突，需要核对来源。','INSUFFICIENT_EVIDENCE':'来源或必要条件不足，不能确认适用性。'}
 return {'contract_version':VERSION,'assessment_scope':'SYNTHETIC_PROTOTYPE_ONLY','bound_version':q['id'],'current_version':head['id'] if head else None,'is_historical':hist,'business_day':str(day),'effective_for_date':bool(date_ok),'exception_recorded':recorded,'exception_record_id':p['id'] if p else None,'exception_policy':pd.get('policy'),'exception_authorized':False,'exception_authorization_status':'NOT_VERIFIED' if recorded else 'NOT_RECORDED','formal_business_authorized':False,'prototype_eligible':eligible,'legacy_eligibility_code':legacy['code'],'status':status,'evidence_valid':evidence_ok and policy_match and scope_ok,'missing_conditions':missing,'source_references':[reference(r) for r in refs.values()],'financial_approval':'NOT_GRANTED','message':messages[status]}

def for_record(db,user,target,limit=2):
 """Use the exact active audit input, otherwise original charge/request binding."""
 from .rate_history import assess
 charge=target if target['kind'] in ('draft','imported') else None;case=target if target['kind']=='case' else None;req=None;inp=None
 if charge:
  cases=[r for r in c.all_heads(db,user,'case') if r['data']['charge_object_id']==charge['object_id']]
  if len(cases)>1:c.fail('AMBIGUOUS_CASE_RATE_BINDING')
  case=cases[0] if cases else None
 if case:charge=c.get(db,user,case['data']['charge_version_id']);inp=c.get(db,user,case['data']['input_id'],'input')
 if charge:req=c.get(db,user,charge['data']['request_id'],'request')
 elif target['kind']=='request':req=target
 if inp:
  q=c.get(db,user,inp['data']['snapshot']['bindings']['quote'],'quote');day=inp['data']['snapshot']['data']['fee_charges'][0]['charge_date'];basis='CURRENT_AUDIT_INPUT'
 elif charge:q=c.get(db,user,charge['data']['quote_id'],'quote');day=charge['data']['charge_date'];basis='ORIGINAL_CHARGE_BINDING'
 elif req:q=c.get(db,user,req['data']['quote_id'],'quote');day=req['data']['service_day'];basis='REQUEST_BINDING'
 else:q=target;day=q['data']['valid_from'];basis='QUOTE_REFERENCE_ONLY'
 for r in (req,charge,case,inp):
  if r and any(r[k]!=q[k] for k in SCOPE):c.fail('CROSS_SCOPE_REFERENCE',422)
 legacy=assess(db,q,day,True);a=explain(db,q,day,legacy,charge or req or q)
 refs={x['version_id']:x for x in a['source_references']}
 for r in (req,charge,case,inp):
  if r:refs[r['id']]=reference(r)
 rows=[c.unpack(x) for x in db.execute('SELECT payload FROM records WHERE object_id=? ORDER BY version',(q['object_id'],))];head=c.head(db,q['object_id'])
 priority=[q]+([head] if head and head['id']!=q['id'] else []);ids={r['id'] for r in priority};selected=(priority+[r for r in reversed(rows) if r['id'] not in ids])[:limit]
 if not all(intact(r) for r in (req,charge,case,inp) if r):a.update(status='INSUFFICIENT_EVIDENCE',evidence_valid=False,prototype_eligible=False);a['missing_conditions'].append('CONTEXT_SOURCE_HASH_INVALID')
 a.update(binding_basis=basis,request_bound_version=req['data']['quote_id'] if req else None,original_charge_bound_version=charge['data']['quote_id'] if charge else None,binding_record_id=(inp or charge or req or q)['id'],source_references=list(refs.values()),history_total_versions=len(rows),history_returned_versions=[r['id'] for r in selected],history_exhaustive=len(rows)<=limit,bound_and_current_returned=bool(head and {q['id'],head['id']}<={r['id'] for r in selected}))
 return q,selected,a
