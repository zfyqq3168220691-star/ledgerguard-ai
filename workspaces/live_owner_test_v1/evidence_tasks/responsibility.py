"""Bounded read-only projection of recorded actions; never operations.owner defaults."""
import json,sqlite3
from fastapi import HTTPException
from app import core as c,operations
from .scope_integrity import proof,valid_record
ROLES=('FINANCE','SUPERVISOR')
READ='read_evidence_responsibility'
FIELDS=('responsibility_state','responsibility_events','responsibility_current_owner','responsibility_authorized_role')
def empty(status,reason):return {'status':status,'reason':reason,'events':[],'proofs':[],'actual_actors':[],'assigned_owner':None,'authorized_role':None,'suggested_next_role':None,'gaps':[reason],'facts':[],'counted_query':False,'financial_approval':'NOT_GRANTED','history_completeness':'UNAVAILABLE'}
def project_fact(record,field,value):
 return {'fact_id':'PF-'+c.sha([record['id'],field,value])[:20],'evidence_id':'TE-'+c.sha([record['id'],field,value])[:24],'field':field,'label':field,'value':value,'record_id':record['object_id'],'version_id':record['id'],'version':record['version'],'source_hash':record['sha256'],'updated_at':record['created_at'],'queried_at':c.now(),'source_kind':record['kind'],'source_current':True,'source_url':'/api/v2/records/'+record['id'],'transformation':'PROVENANCE_CONTRACT_7_2B_P0_V1','original_field':'READ_ONLY_DERIVED_FROM_CITED_RECORDS'}
def read(path,user,identifier,tools,max_sources=10):
 if user['role'] not in ROLES:return empty('PERMISSION_DENIED','PERMISSION_RESTRICTED')
 db=None
 try:
  db,target,state=tools._snapshot(user,identifier)
  if state!='FOUND':r=empty('BUDGET_EXHAUSTED' if state=='QUERY_LIMIT_EXCEEDED' else 'DATA_UNAVAILABLE','QUERY_LIMIT_REACHED' if state=='QUERY_LIMIT_EXCEEDED' else 'SOURCE_NOT_ACCESSIBLE');r['counted_query']=True;return r
  rows={r['id']:r for x in db.execute('SELECT payload FROM records') if (r:=c.unpack(x))};heads=dict(db.execute('SELECT object_id,current_id FROM heads'))
  if target['kind']=='case':case=target
  elif target['data'].get('case_object_id'):case=c.get(db,user,target['data']['case_object_id'],'case',current=True)
  elif target['kind'] in ('draft','imported'):
   cs=[r for r in rows.values() if r['kind']=='case' and heads.get(r['object_id'])==r['id'] and r['data'].get('charge_object_id')==target['object_id']]
   if len(cs)!=1:r=empty('DATA_UNAVAILABLE','CASE_RELATION_NOT_UNIQUE');r['counted_query']=True;return r
   case=cs[0]
  else:r=empty('DATA_UNAVAILABLE','CASE_RELATION_NOT_SUPPORTED');r['counted_query']=True;return r
  related=[r for r in rows.values() if r['data'].get('case_object_id')==case['object_id']]
  active=[r for r in related if r['kind'] in ('ticket','evidence_request') and heads.get(r['object_id'])==r['id'] and r['data'].get('status') not in ('CLOSED','APPLIED','ACCEPTED_FOR_REVIEW','CANDIDATE_RECORDED')]
  focus=target if target['kind'] in ('ticket','evidence_request') else active[0] if len(active)==1 else case
  if target['kind'] in ('ticket','evidence_request'):
   sub_ids={r['id'] for r in related if r['data'].get('ticket_object_id',r['data'].get('request_object_id'))==focus['object_id']}
   related=[r for r in related if r['id'] in sub_ids or r['object_id']==focus['object_id'] or r['data'].get('submission_id') in sub_ids]
  state,role,_=operations.stage(db,user,focus)
  gaps=[];events=[];used={case['id']:case,focus['id']:focus}
  if len(active)>1 and focus==case:gaps.append('MULTIPLE_ACTIVE_EVIDENCE_REQUESTS')
  def add_record(r):used[r['id']]=r
  # Each event is one immutable action record, not a sequence inferred from current state.
  action_kinds={'submission':'SUBMITTED','late_submission':'LATER_EVIDENCE_SUBMITTED','typed_submission':'TYPED_EVIDENCE_SUBMITTED','evidence_decision':'DECISION','typed_decision':'TYPED_DECISION','review':'HUMAN_REVIEW','reaudit_link':'REAUDIT_LINKED'}
  for r in sorted(related,key=lambda r:(r.get('created_at') or '',r['id'])):
   if r['kind'] not in action_kinds:continue
   if target['kind'] in ('ticket','evidence_request'):
    requested=r['data'].get('ticket_object_id',r['data'].get('request_object_id'))
    if requested and requested!=focus['object_id']:continue
   if not valid_record(r):gaps.append('ACTION_RECORD_INTEGRITY_FAILED');continue
   add_record(r);d=r['data'];sid=d.get('submission_id')
   if sid:
    sub=rows.get(sid)
    if not sub or sub['data'].get('case_object_id')!=case['object_id']:gaps.append('DECISION_SUBMISSION_RELATION_MISSING');continue
    add_record(sub)
   actor=r.get('created_by');ar=r.get('created_role');at=r.get('created_at')
   if not actor or not ar or not at:gaps.append('ACTOR_OR_TIMESTAMP_NOT_RECORDED')
   if d.get('decision') and ar!='FINANCE':gaps.append('DECISION_ACTOR_NOT_AUTHORIZED_IN_CURRENT_PROTOTYPE')
   if d.get('decision')=='RETURN' and not d.get('reason'):gaps.append('RETURN_REASON_NOT_RECORDED')
   prior=d.get('supersedes_id');prior_record=rows.get(prior) if prior else None
   if prior and (not prior_record or prior_record['data'].get('case_object_id')!=case['object_id']):gaps.append('RESUBMISSION_RELATION_UNCONFIRMED')
   events.append({'action_type':action_kinds[r['kind']]+('_'+d['decision'] if d.get('decision') else ''),'action_timestamp':at,'actor_id':actor,'actor_role':ar,'identity_type':'ACTUAL_ACTOR' if actor and ar and at else 'UNKNOWN','evidence_id':sid or r['id'],'source_record_id':r['object_id'],'source_version':r['id'],'version':r['version'],'source_hash':r['sha256'],'source_url':'/api/v2/records/'+r['id'],'reason':d.get('reason',r.get('reason')),'supersedes_id':prior,'provenance':d.get('provenance'),'decision_for_exact_submission':sid,'current_record_version':heads.get(r['object_id'])==r['id']})
  submissions=[r for r in related if r['kind'] in ('submission','late_submission','typed_submission')]
  decisions=[r for r in related if r['kind'] in ('evidence_decision','typed_decision')]
  versions=[]
  current_ids={r['data'].get('latest_submission_id') for r in active}|{case['data'].get('latest_late_submission_id')}
  adopted=set();inp=rows.get(case['data'].get('input_id'))
  if inp:
   for src in inp['data'].get('snapshot',{}).get('field_sources',{}).values():
    if isinstance(src,dict) and src.get('submission_id'):adopted.add(src['submission_id'])
   # Current work field provenance can also retain the original adoption binding.
   wid=inp['data'].get('snapshot',{}).get('bindings',{}).get('work');wr=rows.get(wid)
   if wr:
    for src in wr['data'].get('field_sources',{}).values():
     if isinstance(src,dict) and src.get('submission_id'):adopted.add(src['submission_id'])
   if adopted:add_record(inp)
  for s in submissions:
   ds=[r for r in decisions if r['data'].get('submission_id')==s['id']]
   if len(ds)>1:gaps.append('CONFLICTING_DECISIONS_FOR_SAME_SUBMISSION')
   dec=ds[0]['data']['decision'] if len(ds)==1 else None
   status='CONFLICTING_DECISIONS' if len(ds)>1 else 'ADOPTED_CURRENT_INPUT' if s['id'] in adopted and dec=='ACCEPT' else 'RETURNED' if dec=='RETURN' else 'ACCEPTED_FOR_REVIEW' if dec=='ACCEPT' else 'PENDING_REVIEW' if s['id'] in current_ids else 'HISTORICAL_NOT_CURRENT'
   versions.append({'evidence_id':s['id'],'version':s['version'],'supersedes_id':s['data'].get('supersedes_id'),'decision_ids':[r['id'] for r in ds],'status':status,'is_current_submission':s['id'] in current_ids,'adopted_current_input':s['id'] in adopted,'source_hash':s['sha256']})
  assignments=[r for r in rows.values() if r['kind']=='responsibility' and r['data'].get('target_id')==focus['object_id'] and heads.get(r['object_id'])==r['id'] and r['data'].get('stage')==state and r['data'].get('required_role')==role]
  owner=None
  if len(assignments)==1:
   a=assignments[0];bound=rows.get(a['data'].get('target_version_id'));add_record(a)
   if bound and bound['object_id']==focus['object_id'] and bound['data'].get('status')==focus['data'].get('status') and all(bound['data'].get(k)==focus['data'].get(k) for k in ('latest_submission_id','input_id','base_input_id')):
    who=a['data'].get('assignee');u=db.execute('SELECT role,tenant_id,organization_id FROM users WHERE id=?',(who,)).fetchone()
    if u and u['role']==role and (u['tenant_id'],u['organization_id'])==(case['tenant_id'],case['organization_id']):owner={'identity_type':'ASSIGNED_OWNER','user_id':who,'duty_scope':state,'assigned_role':role,'basis_record_id':a['id'],'basis_hash':a['sha256'],'assigned_by':a['created_by'],'assigned_at':a['created_at']}
   if not owner:gaps.append('ASSIGNMENT_BASIS_NOT_CURRENT_OR_VALID')
  elif len(assignments)>1:gaps.append('CONFLICTING_ASSIGNMENTS')
  elif focus['kind'] in ('ticket','evidence_request') and role=='WAREHOUSE' and focus['data'].get('assignee'):
   owner={'identity_type':'ASSIGNED_OWNER','user_id':focus['data']['assignee'],'duty_scope':state,'assigned_role':'WAREHOUSE','basis_record_id':focus['id'],'basis_hash':focus['sha256'],'assignment_time':'EXACT_INITIAL_ASSIGNMENT_TIME_NOT_SEPARATELY_READ','basis':'EXPLICIT_WORK_ITEM_ASSIGNEE_FIELD_NOT_QUEUE_DEFAULT'}
  elif role!='NONE':gaps.append('NO_EXPLICIT_CURRENT_ASSIGNMENT')
  if role=='NONE':owner={'identity_type':'NOT_REQUIRED','user_id':None,'duty_scope':state,'basis_record_id':focus['id']}
  if owner and owner.get('user_id'):
   member=db.execute('SELECT u.role,s.active FROM users u JOIN user_status s ON s.user_id=u.id WHERE u.id=? AND u.tenant_id=? AND u.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=u.id AND g.customer_id=? AND g.warehouse_id=?)',(owner['user_id'],case['tenant_id'],case['organization_id'],case['customer_id'],case['warehouse_id'])).fetchone()
   owner['currently_authorized']=bool(member and member['active'] and member['role']==role)
   if not owner['currently_authorized']:gaps.append('ASSIGNEE_CURRENT_AUTHORIZATION_UNAVAILABLE')
  targets={case['object_id']}|{r['object_id'] for r in related if r['kind'] in ('ticket','evidence_request')}
  assignment_history=[r for r in rows.values() if r['kind']=='responsibility' and r['data'].get('target_id') in targets]
  for a in assignment_history:
   add_record(a)
   if valid_record(a):events.append({'action_type':'EXPLICIT_ASSIGNMENT_RECORDED','action_timestamp':a.get('created_at'),'actor_id':a.get('created_by'),'actor_role':a.get('created_role'),'identity_type':'ACTUAL_ACTOR' if a.get('created_by') and a.get('created_role') and a.get('created_at') else 'UNKNOWN','evidence_id':None,'source_record_id':a['object_id'],'source_version':a['id'],'version':a['version'],'source_hash':a['sha256'],'source_url':'/api/v2/records/'+a['id'],'reason':a['data'].get('reason'),'current_record_version':heads.get(a['object_id'])==a['id']})
  if not events:gaps.append('NO_RECORDED_EVIDENCE_ACTIONS')
  truncated=len(used)>max_sources
  if truncated:
   gaps.append('SOURCE_RECORD_BUDGET_EXCEEDED');keep={r['id']:r for r in list(used.values())[:max_sources]};events=[x for x in events if x['source_version'] in keep];versions=[v for v in versions if v['evidence_id'] in keep and all(i in keep for i in v['decision_ids'])];used=keep
   if owner and owner.get('basis_record_id') not in keep:owner=None;gaps.append('ASSIGNMENT_NOT_RETURNED_WITHIN_BUDGET')
  if any(not valid_record(r) for r in used.values()):gaps.append('SOURCE_INTEGRITY_FAILED')
  status='BUDGET_EXHAUSTED' if truncated else 'CONFLICTING_EVIDENCE' if any('CONFLICTING' in g for g in gaps) else 'INSUFFICIENT_EVIDENCE' if gaps else 'COMPLETED'
  if any(not valid_record(r) for r in used.values()):r=empty('DATA_UNAVAILABLE','SOURCE_INTEGRITY_FAILED');r['counted_query']=True;return r
  result={'status':status,'current_state':state,'focus_id':focus['object_id'],'case_id':case['object_id'],'events':sorted(events,key=lambda x:(x['action_timestamp'] or '',x['source_version'])),'evidence_versions':versions,'actual_actors':sorted({(e['actor_id'],e['actor_role']) for e in events if e['identity_type']=='ACTUAL_ACTOR'},key=lambda x:(x[0] or '',x[1] or '')),'assigned_owner':owner,'authorized_role':{'identity_type':'AUTHORIZED_ROLE','role':role,'authority_source':'app/main.py ACTIONS; workflow action/state checks; does not assign a user','accept_return_roles':['FINANCE'],'financial_approval':'NOT_GRANTED'},'suggested_next_role':{'identity_type':'SUGGESTED_NEXT_ROLE','role':role,'basis':'existing workflow stage; not an assignment'},'queue_assignee_used_as_assignment':False,'gaps':sorted(set(gaps)),'proofs':[proof(r,()) for r in used.values()],'counted_query':True,'history_completeness':'RECORDED_FRAGMENTS_ONLY_NOT_ASSUMED_COMPLETE','unrecorded_actions':['INDEPENDENT_BUSINESS_FACT_CHECK_NOT_SEPARATELY_RECORDED'],'financial_approval':'NOT_GRANTED'}
  # One canonical verifier consumes these contract facts; this reader does not score tasks.
  vals=(state,result['events'] if result['events'] and not any(x in gaps for x in ('ACTOR_OR_TIMESTAMP_NOT_RECORDED','DECISION_ACTOR_NOT_AUTHORIZED_IN_CURRENT_PROTOTYPE','RETURN_REASON_NOT_RECORDED','DECISION_SUBMISSION_RELATION_MISSING','CONFLICTING_DECISIONS_FOR_SAME_SUBMISSION','SOURCE_INTEGRITY_FAILED','ACTION_RECORD_INTEGRITY_FAILED','RESUBMISSION_RELATION_UNCONFIRMED')) and not truncated else None,owner if owner and owner.get('currently_authorized',True) else None,result['authorized_role'])
  result['facts']=[project_fact(case,k,v) for k,v in zip(FIELDS,vals)]
  for f in result['facts']:
   if f['value'] is None:f['contract_issue']='BUSINESS_MEANING_UNCONFIRMED'
  if status=='CONFLICTING_EVIDENCE':
   for f in result['facts']:
    if f['value'] is None:f['contract_issue']='CONFLICTING_EVIDENCE'
  return result
 except (HTTPException,sqlite3.Error,KeyError,ValueError):r=empty('DATA_UNAVAILABLE','SOURCE_READ_OR_VALIDATION_FAILED');r['counted_query']=True;return r
 finally:
  if db:db.close()
