from . import core as c,upstream as u,audit

def case_for(db,user,ticket):return c.get(db,user,ticket['data']['case_object_id'],'case',current=True)
def ticket_version(db,user,ticket,updates,refs=None):
 return c.add(db,user,'ticket',{**ticket['data'],**updates},ticket,refs,parent=ticket)
def open_ticket(db,user,f,target):
 audit.require_current(db,target)
 if target['data']['ticket_object_id']:return c.head(db,target['data']['ticket_object_id'])
 run=c.get(db,user,target['data']['run_id'],'run')
 if run['data']['result']['audit_result']=='NO_ISSUE_FOUND':c.fail('NO_EXCEPTION_TO_INVESTIGATE')
 from .operations import valid_assignee
 valid_assignee(db,user,target,f.assignee,'WAREHOUSE')
 assigned=db.execute('SELECT role FROM users WHERE id=?',(f.assignee,)).fetchone()
 if not assigned or assigned[0]!='WAREHOUSE' or not db.execute('SELECT 1 FROM grants WHERE user_id=? AND customer_id=? AND warehouse_id=?',(f.assignee,target['customer_id'],target['warehouse_id'])).fetchone():c.fail('ASSIGNEE_OUT_OF_SCOPE',422)
 t=c.add(db,user,'ticket',{'status':'WAITING_EVIDENCE','case_object_id':target['object_id'],'assignee':f.assignee,'input_id':target['data']['input_id'],'run_id':target['data']['run_id'],'latest_submission_id':None,'latest_review_id':None,'investigation_scope':target['data'].get('investigation_scope','COMPLETION_QUANTITY_EVIDENCE_GAP_ONLY')},target,{'case':target['id'],'run':run['id']})
 audit.revise_case(db,user,target,{'ticket_object_id':t['object_id']},{'ticket':t['id']});return t
def submit(db,user,f,target,*,automation=None):
 u.state(target,['WAITING_EVIDENCE'])
 if target['data']['assignee']!=user['id']:c.fail('TICKET_NOT_ASSIGNED',403)
 case=case_for(db,user,target);audit.require_current(db,case)
 inp=c.get(db,user,case['data']['input_id'],'input');snap=inp['data']['snapshot'];w=c.get(db,user,snap['bindings']['work'],'work');op=snap['data']['wms_operations'][0]
 if f.work_id not in (w['id'],w['object_id']) or any(getattr(f,k)!=op[k] for k in ('operation_id','sho_id','sku')):c.fail('EVIDENCE_BUSINESS_LINK_MISMATCH',422)
 sub=c.add(db,user,'submission',{'case_object_id':case['object_id'],'ticket_object_id':target['object_id'],'input_id':inp['id'],'work_id':w['id'],'fields':f.model_dump(mode='json'),'status':'SUBMITTED','provenance':'SYNTHETIC_STRUCTURED_RECEIPT','supersedes_id':target['data']['latest_submission_id'],'submission_method':automation['executor'] if automation else 'HUMAN',**({'automation':automation} if automation else {})},target,{'input':inp['id'],'work':w['id'],'ticket':target['id']})
 return ticket_version(db,user,target,{'status':'EVIDENCE_SUBMITTED','latest_submission_id':sub['id']},{'submission':sub['id']})
def decide(db,user,f,target,*,automation=None):
 u.state(target,['EVIDENCE_SUBMITTED']);case=case_for(db,user,target);audit.require_current(db,case)
 if f.review_basis_id:
  from .evidence_review import validate_basis
  review_context=validate_basis(db,user,case,f.review_basis_id)
  if f.decision not in review_context['allowed_decisions']:c.fail('INCOMPLETE_EVIDENCE',422)
 if f.submission_id!=target['data']['latest_submission_id']:c.fail('SUBMISSION_VERSION_MISMATCH')
 sub=c.get(db,user,f.submission_id,'submission')
 if sub['data']['ticket_object_id']!=target['object_id'] or sub['data']['input_id']!=case['data']['input_id']:c.fail('CROSS_TASK_SUBMISSION',422)
 fields=sub['data']['fields']
 if f.decision=='ACCEPT' and fields['completed_qty'] is None:c.fail('INCOMPLETE_EVIDENCE',422)
 decision=c.add(db,user,'evidence_decision',{'case_object_id':case['object_id'],'submission_id':sub['id'],'decision':f.decision,'reason':user['reason'],'authorization_validation':'NOT_VERIFIED','reviewer_type':'AGENT' if automation else 'HUMAN',**({'automation':automation} if automation else {}),**({'review_basis_id':f.review_basis_id,'review_context':{'input_id':review_context['input_id'],'run_id':review_context['run_id'],'knowledge':[{'chunk_id':k['chunk_id'],'version':k['version'],'content_hash':k['content_hash']} for k in review_context['knowledge']]}} if f.review_basis_id else {})},target,{'submission':sub['id']})
 if f.decision=='RETURN':return ticket_version(db,user,target,{'status':'WAITING_EVIDENCE'},{'decision':decision['id']})
 oldinp=c.get(db,user,case['data']['input_id'],'input');oldwork=c.get(db,user,oldinp['data']['snapshot']['bindings']['work'],'work')
 # Only the one supplemented field changes. Source linkage is checked before acceptance.
 provenance={'file':sub['id']+'.json','sheet':'structured_receipt','row':1,'sha256':sub['sha256'],'object_version_id':sub['id'],'submission_id':sub['id']}
 w=c.add(db,user,'work',{**oldwork['data'],'completed_qty':fields['completed_qty'],'quantity_validation':'SIMULATED_ACCEPTED','field_sources':{'completed_qty':provenance}},oldwork,{'submission':sub['id'],'request':oldwork['data']['request_id']},parent=oldwork)
 charge=c.get(db,user,case['data']['charge_version_id'])
 inp=audit.make_input(db,user,charge,w,oldinp,sub)
 audit.revise_case(db,user,case,{'input_id':inp['id'],'review_status':'PENDING','latest_review_id':None},{'decision':decision['id']})
 return ticket_version(db,user,target,{'status':'REAUDIT_PENDING','input_id':inp['id'],'latest_review_id':None},{'decision':decision['id'],'input':inp['id']})
def reaudit(db,user,f,target):
 u.state(target,['REAUDIT_PENDING']);case=case_for(db,user,target);audit.require_current(db,case)
 inp=c.get(db,user,case['data']['input_id'],'input');oldrun=c.get(db,user,case['data']['run_id'],'run')
 r=audit.run(db,user,inp,oldrun)
 link=c.add(db,user,'reaudit_link',{'case_object_id':case['object_id'],'ticket_object_id':target['object_id'],'old_input_id':oldrun['data']['input_id'],'new_input_id':inp['id'],'old_run_id':oldrun['id'],'new_run_id':r['id']},case,{'old_run':oldrun['id'],'new_run':r['id'],'old_input':oldrun['data']['input_id'],'new_input':inp['id']})
 updates={'run_id':r['id'],'review_status':'PENDING','latest_review_id':None}
 if case['data'].get('investigation_scope')=='QUANTITY_CONFLICT_ONLY':updates['evidence_status']='RESOLVED_EVIDENCE_PENDING_REVIEW' if r['data']['result']['audit_result']=='NO_ISSUE_FOUND' else 'QUANTITY_CONFLICT'
 audit.revise_case(db,user,case,updates,{'reaudit_link':link['id']})
 return ticket_version(db,user,target,{'status':'REVIEW_PENDING','run_id':r['id']},{'run':r['id'],'reaudit_link':link['id']})
def close(db,user,f,target):
 u.state(target,['AWAITING_SUPERVISOR']);case=case_for(db,user,target);audit.require_current(db,case)
 r=c.get(db,user,case['data']['run_id'],'run');rev=c.get(db,user,target['data']['latest_review_id'],'review')
 if r['data']['input_id']!=case['data']['input_id'] or rev['data']['run_id']!=r['id'] or rev['data']['input_id']!=case['data']['input_id'] or rev['data']['decision']!='EVIDENCE_GAP_RESOLVED' or r['data']['result']['audit_result']!='NO_ISSUE_FOUND':c.fail('CLOSURE_PRECONDITION_FAILED')
 closure=c.add(db,user,'closure',{'case_object_id':case['object_id'],'ticket_object_id':target['object_id'],'run_id':r['id'],'input_id':case['data']['input_id'],'review_id':rev['id'],'closure_scope':target['data'].get('investigation_scope','COMPLETION_QUANTITY_EVIDENCE_GAP_ONLY'),'financial_approval':'NOT_GRANTED','business_authorization':'NOT_VERIFIED','reason':user['reason']},case,{'run':r['id'],'input':case['data']['input_id'],'review':rev['id']})
 audit.revise_case(db,user,case,{'status':'EVIDENCE_GAP_CLOSED'},{'closure':closure['id']})
 return ticket_version(db,user,target,{'status':'CLOSED','closure_id':closure['id']},{'closure':closure['id']})
