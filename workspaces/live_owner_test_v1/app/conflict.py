"""Later reported evidence is a candidate until finance adopts a version for re-audit."""
from . import core as c,upstream as u,audit

def report(db,user,f,target):
 audit.require_current(db,target)
 if target['data']['origin']!='GENERATED' or target['data']['status']!='OPEN' or target['data']['ticket_object_id']:c.fail('LATER_EVIDENCE_NOT_ALLOWED')
 if target['data'].get('evidence_status') in ('LATER_EVIDENCE_PENDING_REVIEW','CONFLICT_INPUT_PENDING'):c.fail('PENDING_EVIDENCE_EXISTS')
 run=c.get(db,user,target['data']['run_id'],'run')
 if run['data']['result']['audit_result']!='NO_ISSUE_FOUND' or run['data']['input_id']!=target['data']['input_id']:c.fail('LATER_EVIDENCE_REQUIRES_CURRENT_BASELINE')
 if f.base_input_id!=target['data']['input_id']:c.fail('INPUT_VERSION_MISMATCH')
 inp=c.get(db,user,f.base_input_id,'input');snap=inp['data']['snapshot'];w=c.get(db,user,snap['bindings']['work'],'work');op=snap['data']['wms_operations'][0]
 if f.work_id not in (w['id'],w['object_id']) or any(getattr(f,k)!=op[k] for k in ('operation_id','sho_id','sku')):c.fail('EVIDENCE_BUSINESS_LINK_MISMATCH',422)
 if f.completed_qty==op['completed_qty']:c.fail('NO_QUANTITY_CONFLICT',422)
 sub=c.add(db,user,'late_submission',{'case_object_id':target['object_id'],'base_input_id':inp['id'],'work_id':w['id'],'fields':f.model_dump(mode='json'),'status':'SUBMITTED_CANDIDATE','provenance':'SYNTHETIC_LATER_RECEIPT','independent_business_validation':'NOT_VERIFIED','supersedes_id':target['data'].get('latest_late_submission_id')},target,{'case':target['id'],'base_input':inp['id'],'work':w['id']})
 return audit.revise_case(db,user,target,{'latest_late_submission_id':sub['id'],'evidence_status':'LATER_EVIDENCE_PENDING_REVIEW','review_status':'PENDING','latest_review_id':None},{'late_submission':sub['id']})

def decide(db,user,f,target):
 audit.require_current(db,target)
 if target['data'].get('evidence_status')!='LATER_EVIDENCE_PENDING_REVIEW' or f.submission_id!=target['data'].get('latest_late_submission_id'):c.fail('SUBMISSION_VERSION_MISMATCH')
 sub=c.get(db,user,f.submission_id,'late_submission')
 if sub['data']['case_object_id']!=target['object_id'] or sub['data']['base_input_id']!=target['data']['input_id']:c.fail('CROSS_TASK_SUBMISSION',422)
 fields=sub['data']['fields']
 if f.decision=='ACCEPT' and fields['completed_qty'] is None:c.fail('INCOMPLETE_EVIDENCE',422)
 decision=c.add(db,user,'evidence_decision',{'case_object_id':target['object_id'],'submission_id':sub['id'],'decision':f.decision,'reason':user['reason'],'purpose':'ADOPT_FOR_CONFLICT_INVESTIGATION','authorization_validation':'NOT_VERIFIED'},target,{'submission':sub['id'],'input':target['data']['input_id']})
 if f.decision=='RETURN':return audit.revise_case(db,user,target,{'evidence_status':'LATER_EVIDENCE_RETURNED'},{'late_decision':decision['id']})
 oldinput=c.get(db,user,target['data']['input_id'],'input');oldwork=c.get(db,user,oldinput['data']['snapshot']['bindings']['work'],'work')
 provenance={'file':sub['id']+'.json','sheet':'structured_later_receipt','row':1,'sha256':sub['sha256'],'object_version_id':sub['id'],'submission_id':sub['id']}
 w=c.add(db,user,'work',{**oldwork['data'],'completed_qty':fields['completed_qty'],'quantity_validation':'SIMULATED_ACCEPTED','quantity_evidence_scope':'CURRENT_SIMULATED_INVESTIGATION_ONLY','field_sources':{'completed_qty':provenance}},oldwork,{'late_submission':sub['id'],'request':oldwork['data']['request_id']},parent=oldwork)
 charge=c.get(db,user,target['data']['charge_version_id'])
 inp=audit.make_input(db,user,charge,w,oldinput,sub)
 return audit.revise_case(db,user,target,{'input_id':inp['id'],'evidence_status':'CONFLICT_INPUT_PENDING','review_status':'PENDING','latest_review_id':None,'investigation_scope':'QUANTITY_CONFLICT_ONLY'},{'late_decision':decision['id']})

def reaudit(db,user,f,target):
 audit.require_current(db,target)
 if target['data'].get('evidence_status')!='CONFLICT_INPUT_PENDING' or target['data']['ticket_object_id']:c.fail('NO_PENDING_CONFLICT_INPUT')
 oldrun=c.get(db,user,target['data']['run_id'],'run');inp=c.get(db,user,target['data']['input_id'],'input')
 if oldrun['data']['input_id']==inp['id']:c.fail('NO_PENDING_CONFLICT_INPUT')
 run=audit.run(db,user,inp,oldrun)
 link=c.add(db,user,'reaudit_link',{'case_object_id':target['object_id'],'ticket_object_id':None,'old_input_id':oldrun['data']['input_id'],'new_input_id':inp['id'],'old_run_id':oldrun['id'],'new_run_id':run['id'],'reason':'ADOPTED_LATER_QUANTITY_EVIDENCE'},target,{'old_run':oldrun['id'],'new_run':run['id'],'old_input':oldrun['data']['input_id'],'new_input':inp['id']})
 return audit.revise_case(db,user,target,{'run_id':run['id'],'review_status':'PENDING','latest_review_id':None,'evidence_status':'QUANTITY_CONFLICT' if run['data']['result']['audit_result']!='NO_ISSUE_FOUND' else 'INVESTIGATION_REVIEW_PENDING'},{'reaudit_link':link['id']})
