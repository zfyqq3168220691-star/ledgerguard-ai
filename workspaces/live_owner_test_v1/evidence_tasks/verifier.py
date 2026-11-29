from decimal import Decimal,InvalidOperation
from .contracts import SPECS,LABELS
def group(facts,kind,field):return [f for f in facts if f['source_kind'] in (('draft','imported') if kind=='charge' else (kind,)) and f['field']==field]
def value(facts,kind,field,default=None):
 fs=group(facts,kind,field);return fs[0]['value'] if fs else default
def numeric(v):
 try:return Decimal(str(v)).is_finite()
 except (InvalidOperation,ValueError):return False
def select(facts,spec):
 fs=group(facts,spec['source_type'],spec['field'])
 # Current run and explicitly bound quote selection, never latest numeric value.
 if spec['source_type']=='run':
  ids={f['version_id'] for f in facts if f['source_kind']=='run' and f['field']=='is_current' and f['value'] is True};fs=[f for f in fs if f['version_id'] in ids]
 if spec['source_type']=='quote':
  app=value(facts,'quote','quote_applicability') or {};bound=app.get('bound_version',value(facts,'request','quote_id'));fs=[f for f in fs if f['version_id']==bound]
 if spec['source_type'] not in ('run','quote'):fs=[f for f in fs if f['source_current']]
 return fs
def verify(contract,facts,queries,planned,budget_issue=False,root_issue=None):
 results=[];allgaps=[];diagnostics=[]
 attempted={q['tool']:q['status'] for q in queries};stale=value(facts,'case','stale_sources',False);pending=value(facts,'case','pending_reaudit',False)
 for goal in contract['goals']:
  rows=[];reasons=[]
  for spec in goal['required_facts']:
   raw=group(facts,spec['source_type'],spec['field']);fs=select(facts,spec);reason=None;selected=fs[0] if len(fs)==1 else None
   if len({f['record_id'] for f in fs})>1:reason='MULTIPLE_CANDIDATES';selected=None
   elif not fs:
    status=attempted.get(spec['tool'])
    reason='PERMISSION_RESTRICTED' if status in ('ACCESS_DENIED','ACCESS_DENIED_OR_UNRESOLVED') or root_issue=='ACCESS_DENIED' else 'MULTIPLE_CANDIDATES' if root_issue=='AMBIGUOUS_RELATION' and spec['source_type'] in ('charge','run','quote') else 'SOURCE_STALE' if raw else 'QUERY_LIMIT_REACHED' if budget_issue and spec['tool'] not in attempted else 'RECORD_NOT_FOUND' if root_issue=='NOT_FOUND_IN_AUTHORIZED_SCOPE' else 'SOURCE_NOT_CONNECTED' if status=='DATA_NOT_CONNECTED' else 'RELATION_NOT_RESOLVED' if status=='RELATION_NOT_RESOLVED' else 'FIELD_NOT_AVAILABLE'
   elif selected is None:reason='MULTIPLE_CANDIDATES'
   elif selected['value'] is None:reason=selected.get('contract_issue') or 'FIELD_NOT_AVAILABLE'
   elif spec['field'] in ('provenance_technical_verified','provenance_request_satisfied') and selected['value'] is not True:reason='BUSINESS_MEANING_UNCONFIRMED'
   elif not selected['source_current'] and spec['source_type']!='quote':reason='SOURCE_STALE'
   elif spec['field'] in ('amount_ex_tax','unit_price','fee_qty','requested_qty','completed_qty') and not numeric(selected['value']):reason='BUSINESS_MEANING_UNCONFIRMED'
   # Current run must correspond to current input, not merely the stored run pointer.
   if not reason and spec['source_type']=='run':
    if stale:reason='SOURCE_STALE'
    elif pending:reason='PENDING_REAUDIT'
    elif value(facts,'case','current_input_id') is not None and value(facts,'run','input_id')!=value(facts,'case','current_input_id'):reason='PENDING_REAUDIT'
   if not reason and goal['goal_type']=='QUOTE_VALIDITY' and spec['source_type']=='quote':
    app=value(facts,'quote','quote_applicability')
    if app:
     if not app.get('evidence_valid'):reason='BUSINESS_MEANING_UNCONFIRMED'
     elif not app.get('bound_and_current_returned'):reason='QUOTE_CONTEXT_INCOMPLETE'
     elif not app.get('prototype_eligible'):reason='SOURCE_STALE' if app.get('legacy_eligibility_code') in ('STALE_SOURCE_VERSION','RATE_NOT_EFFECTIVE','RATE_REVOKED','RATE_HISTORY_CORRECTED','RATE_DISABLED','NEW_RATE_BINDING_REQUIRED') else 'BUSINESS_MEANING_UNCONFIRMED'
     elif app.get('is_historical') and not app.get('exception_authorized'):reason='EXCEPTION_AUTHORIZATION_UNVERIFIED'
     elif app.get('status')!='APPLICABLE':reason='BUSINESS_MEANING_UNCONFIRMED'
    else:
     # Backwards-compatible verification of stored/manual pre-v4 evidence.
     quote_selected=select(facts,{'source_type':'quote','field':'status'});status=quote_selected[0]['value'] if len(quote_selected)==1 else None
     current=select(facts,{'source_type':'quote','field':'is_current_version'});day=str(value(facts,'request','service_day',value(facts,'request','requested_at','')))[:10]
     start=select(facts,{'source_type':'quote','field':'valid_from'});end=select(facts,{'source_type':'quote','field':'valid_to'})
     if stale or not current or current[0]['value'] is not True:reason='SOURCE_STALE'
     elif status!='ACTIVE':reason='BUSINESS_MEANING_UNCONFIRMED'
     elif not start or not end or not day or not start[0]['value']<=day<=end[0]['value']:reason='SOURCE_STALE'
   if not reason and goal['goal_type']=='FULFILLMENT_STATUS' and spec['source_type']=='work':
    if value(facts,'work','status')!='DONE' or value(facts,'work','quantity_validation') not in ('SIMULATED_ATTESTED','SIMULATED_ACCEPTED'):reason='BUSINESS_MEANING_UNCONFIRMED'
   if not reason and goal['goal_type']=='COVERAGE_STATUS':
    if value(facts,'coverage_finding','current') is not True:reason='SOURCE_STALE'
    elif value(facts,'coverage_finding','result_category') in ('DATA_SCOPE_INCOMPLETE','UNSUPPORTED_OR_INELIGIBLE'):reason='BUSINESS_MEANING_UNCONFIRMED'
   if not reason and goal['goal_type']=='HANDOFF_STATUS' and value(facts,'handoff_package','is_current') is not True:reason='SOURCE_STALE'
   row={'source_type':spec['source_type'],'field':spec['field'],'fact_found':bool(raw),'fact_valid':bool(selected) and reason is None,'evidence_ids':[f['evidence_id'] for f in fs],'reason':reason,'attempted_source':spec['tool'],'can_query_more':spec['tool'] not in attempted and reason not in ('PERMISSION_RESTRICTED',),'requires_human':reason is not None,'version_requirement':spec['version_requirement']};rows.append(row)
   if reason:reasons.append(reason);allgaps.append({'goal_id':goal['goal_id'],**row})
  results.append({'goal_id':goal['goal_id'],'label':goal['label'],'goal_satisfied':all(x['fact_valid'] for x in rows),'status':'SATISFIED' if not reasons else 'MISSING_REQUIRED_FACT','facts':rows,'reasons':sorted(set(reasons))})
 # Cross-goal conflict only when the task explicitly compares fee and work. No revision sums.
 types={g['goal_type'] for g in contract['goals']};conflict=False
 if {'FEE_EXCEPTION','FULFILLMENT_STATUS'}<=types:
  a=value(facts,'charge','fee_qty');b=value(facts,'work','completed_qty')
  if numeric(a) and numeric(b) and Decimal(str(a))!=Decimal(str(b)):
   conflict=True;diagnostics.append({'code':'CHARGED_VS_SINGLE_CURRENT_COMPLETED_DIFFER','financial_approval':'NOT_GRANTED','message':'收费数量与当前单次完工数量不同；不累计修订，不直接判重复收费。'})
   for g in results:
    if g['goal_id'] in ('FEE_EXCEPTION','FULFILLMENT_STATUS'):g.update(goal_satisfied=False,status='CONFLICTING_EVIDENCE');g['reasons'].append('CONFLICTING_EVIDENCE')
 reasons={x['reason'] for x in allgaps};satisfied=sum(g['goal_satisfied'] for g in results)
 if 'PERMISSION_RESTRICTED' in reasons or root_issue=='ACCESS_DENIED':status='PERMISSION_DENIED'
 elif budget_issue or 'QUERY_LIMIT_REACHED' in reasons:status='BUDGET_EXHAUSTED'
 elif 'SOURCE_STALE' in reasons:status='STALE_SOURCE'
 elif 'MULTIPLE_CANDIDATES' in reasons or root_issue=='AMBIGUOUS_RELATION':status='AMBIGUOUS_RELATION'
 elif conflict or 'CONFLICTING_EVIDENCE' in reasons:status='CONFLICTING_EVIDENCE'
 elif satisfied==len(results):status='COMPLETED'
 elif satisfied:status='PARTIAL'
 elif root_issue=='NOT_FOUND_IN_AUTHORIZED_SCOPE' or reasons and reasons<= {'RECORD_NOT_FOUND','FIELD_NOT_AVAILABLE','RELATION_NOT_RESOLVED','SOURCE_NOT_CONNECTED'}:status='DATA_UNAVAILABLE'
 else:status='INSUFFICIENT_EVIDENCE'
 return {'task_status':status,'goals':results,'gaps':allgaps,'blocking_conflicts':diagnostics,'goal_satisfaction':{'satisfied':satisfied,'required':len(results)},'fact_coverage':{'found':sum(x['fact_found'] for g in results for x in g['facts']),'valid':sum(x['fact_valid'] for g in results for x in g['facts']),'required':sum(len(g['facts']) for g in results)},'financial_approval':'NOT_GRANTED','business_writes':0,'completion_meaning':'只表示本次合成证据任务契约满足；不表示收费获批、证据真实、财务通过、案件结案或外部执行。'}
