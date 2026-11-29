"""Read-only field comparison from explicit case/input/adoption relationships."""
from . import core as c

def fields(rows,case,view,warehouse=False):
 originals=[r for r in rows.values() if r['kind']=='case' and r['object_id']==case['object_id']]
 original_case=min(originals,key=lambda r:r['version'])
 original=rows.get(original_case['data']['input_id']);current=view['input']
 if not original:c.fail('WORKBENCH_SOURCE_UNAVAILABLE',422)
 old=original['data']['snapshot'];snap=current['data']['snapshot']
 oldop=old['data']['wms_operations'][0];op=snap['data']['wms_operations'][0]
 oldfee=old['data']['fee_charges'][0];fee=snap['data']['fee_charges'][0]
 pointers=[case['data'].get('latest_late_submission_id')]
 if view['ticket']:pointers.append(view['ticket']['data'].get('latest_submission_id'))
 pending=[]
 for ident in dict.fromkeys(pointers):
  sub=rows.get(ident)
  if not sub or sub['kind'] not in ('submission','late_submission'):continue
  if sub['data'].get('input_id',sub['data'].get('base_input_id'))!=current['id']:continue
  decisions=[r for r in rows.values() if r['kind']=='evidence_decision' and r['data']['submission_id']==ident]
  # A conflicting history is disclosed, never resolved by timestamp order.
  decision=decisions[0] if len(decisions)==1 else None
  state='AMBIGUOUS_DECISION' if len(decisions)>1 else decision['data']['decision'] if decision else 'PENDING'
  if state=='ACCEPT':continue
  pending.append({'submission_id':ident,'input_id':current['id'],'value':sub['data']['fields'].get('completed_qty'),'field_present':'completed_qty' in sub['data']['fields'],'status':state,'submitted_at':sub['created_at'],'actor':sub['created_by'],'document_ref':sub['data']['fields'].get('document_ref'),'decision_id':decision['id'] if decision else None,'reason':decision['data']['reason'] if decision else '尚未接纳，不作为当前采用值'})
 result=[]
 for field,title in [('completed_qty','完成数量'),('fee_qty','收费数量'),('operation_id','作业编号')]+([] if warehouse else [('unit_price','收费单价'),('amount_ex_tax','原费用金额')]):
  work=field in ('completed_qty','operation_id');before=(oldop if work else oldfee).get(field);now=(op if work else fee).get(field)
  source=snap.get('field_sources',{}).get(field) if field=='completed_qty' else None
  source=source or (op if work else fee)['source_ref']
  oldsource=(old.get('field_sources',{}).get(field) if field=='completed_qty' else None) or (oldop if work else oldfee)['source_ref']
  accepted=None;sid=source.get('submission_id') if field=='completed_qty' else None
  if sid:
   sub=rows.get(sid);decisions=[r for r in rows.values() if r['kind']=='evidence_decision' and r['data']['submission_id']==sid and r['data']['decision']=='ACCEPT']
   if sub and len(decisions)==1:
    dec=decisions[0];accepted={'value':sub['data']['fields'].get(field),'submission_id':sid,'decision_id':dec['id'],'submitted_at':sub['created_at'],'accepted_at':dec['created_at'],'actor':sub['created_by'],'decided_by':dec['created_by'],'status':'ACCEPT','scope':'模拟调查接纳，不是收费授权'}
  candidates=pending if field=='completed_qty' else []
  result.append({'field':field,'title':title,'original':before,'current':now,'changed':before!=now,'comparison':'CHANGED' if before!=now else 'SAME','original_input_id':original['id'],'current_input_id':current['id'],'original_source':oldsource,'current_source':source,'source_version':source['object_version_id'],'status':'已采用但尚未重稽核' if view['pending_reaudit'] else '当前输入；规则运行已保存','accepted':accepted,'candidates':candidates,'candidate_selection':'EXPLICIT_ACTIVE_SUBMISSION_POINTERS','current_missing':now is None})
 return result
