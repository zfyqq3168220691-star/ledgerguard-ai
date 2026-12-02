"""Explicit single-event legacy adapter, no rule/financial decision rewriting."""
import calendar,hashlib
from datetime import date
from . import core as c,upstream as u
from .legacy.engine import evaluate,VERSION
from .legacy.fixed import fixed_query
ADAPTER='single-event-five-table-41a-v1'
RULE_SHA=hashlib.sha256((c.ROOT/'app/legacy/engine.py').read_bytes()).hexdigest()
def source(r,typ,ident):
 base=r['data'].get('legacy_source_ref') or {'file':r['id']+'.json','sheet':r['kind'],'row':1,'sha256':r['sha256']}
 return {**base,'source_type':typ,'source_record_id':ident,'object_version_id':r['id']}
def build(db,user,charge,work_override=None,quote_override=None,selection=None):
 if charge['kind'] not in ('draft','imported'):c.fail('UNSUPPORTED_CHARGE_ORIGIN',422)
 d=charge['data'];req=c.head(db,d['request_object_id']);req=c.get(db,user,req['id'],'request')
 q=quote_override or c.get(db,user,d['quote_id'],'quote');w=work_override or c.get(db,user,d['work_id'],'work')
 line=c.get(db,user,req['data']['line_id'],'line')
 from .rate_history import assess
 rate_applicability=assess(db,q,d['charge_date'],True)
 # Preserve the existing audit contract: an expired, exact current rate can be
 # captured as candidate evidence so the rules report missing applicability.
 # This does not permit generation, explicit adoption or period preparation.
 if not rate_applicability['valid'] and not(rate_applicability['code']=='RATE_NOT_EFFECTIVE' and c.head(db,q['object_id'])['id']==q['id']):c.fail(rate_applicability['code'])
 u.fresh(db,w)
 for r in (req,q,w,line):u.same(charge,r)
 if w['data']['request_object_id']!=req['object_id'] or w['data']['sku']!=d['sku']:c.fail('ADAPTER_LINK_CONFLICT',422)
 if q['data']['policy']!='SIMULATED_FIXED_PC' or q['data']['status']!='ACTIVE' or q['data']['unit']!='PC' or q['data']['currency']!='USD':c.fail('UNSUPPORTED_AUDIT_RATE_CONTRACT',422)
 operation=w['data'];sho=req['data']['sho_id'];op=operation['operation_id'];scope={k:charge[k] for k in ('organization_id','warehouse_id')}
 charge_id=d.get('charge_id',charge['object_id']);rate_id=q['data'].get('legacy_rate_id',q['object_id']);line_id=line['data'].get('legacy_line_id',line['object_id'])
 tables={
 'fee_charges':[{**scope,**{k:d[k] for k in ('sku','fee_qty','unit_price','amount_ex_tax','unit','currency','fee_type_code','charge_date')},'charge_id':charge_id,'sho_id':sho,'operation_id':op,'is_invoiced':False,'fee_description':'重新贴标','note':d.get('note','合成按件候选费用；不批准收费'),'source_ref':source(charge,'fee_charges',charge_id)}],
 'service_orders':[{**scope,'sho_id':sho,'fee_type_code':'RELABELING','status':'DONE' if req['data']['status']=='COMPLETED' else 'PROCESSING','requested_at':req['data']['requested_at'],'source_ref':source(req,'service_orders',sho)}],
 'service_order_lines':[{'line_id':line_id,'sho_id':sho,'sku':req['data']['sku'],'sku_qty':line['data']['requested_qty'],'fee_qty':line['data']['requested_qty'],'source_ref':source(line,'service_order_lines',line_id)}],
 'wms_operations':[{**scope,'operation_id':op,'sho_id':sho,'sku':operation['sku'],'fee_type_code':'RELABELING','status':operation['status'],'completed_qty':operation['completed_qty'],'completed_at':operation['completed_at'],'note':'合成作业来源；仅单次作业','source_ref':source(w,'wms_operations',op)}],
 'rate_cards':[{**scope,'rate_id':rate_id,'fee_type_code':'RELABELING','unit':'PC','currency':'USD','unit_price':q['data']['unit_price'],'effective_from':q['data']['valid_from'],'effective_to':q['data']['valid_to'],'source_ref':source(q,'rate_cards',rate_id)}]}
 if d.get('import_batch_id'):
  # Explicitly preserve file values which the single-event native adapter otherwise supplies as defaults.
  for name,node in [('fee_charges',charge),('service_orders',req),('service_order_lines',line),('wms_operations',w)]:
   if node['data'].get('raw_import_row'):
    for field,value in node['data']['raw_import_row'].items():
     if field in tables[name][0] and field not in ('completed_qty',):tables[name][0][field]=value
 day=date.fromisoformat(d['charge_date']);task={**scope,'task_id':charge['object_id'],'customer_id':charge['customer_id'],'period_start':str(day.replace(day=1)),'period_end':str(day.replace(day=calendar.monthrange(day.year,day.month)[1])),'timezone':'America/Los_Angeles'}
 if d.get('import_task'):task.update({k:d['import_task'][k] for k in ('period_start','period_end','timezone')})
 return {'adapter_version':ADAPTER,'data':tables,'task':task,'bindings':{'charge':charge['id'],'request':req['id'],'quote':q['id'],'work':w['id'],'line':line['id'],**({'rate_selection':selection['id']} if selection else {})},'rate_applicability_at_creation':rate_applicability,'missing_evidence':['completed_qty'] if operation['completed_qty'] is None else [],'unsupported_fields':['multi_event_allocation','complex_contract_terms','real_signature_authenticity'],'field_sources':operation.get('field_sources',{}),'rule_version':VERSION,'rule_sha256':RULE_SHA}
def attach(snapshot,obj):
 if isinstance(obj,dict):
  if obj.get('source_type')=='wms_operations' and obj.get('field') in snapshot['field_sources']:
   obj.update(snapshot['field_sources'][obj['field']])
   if isinstance(obj.get('source'),dict):obj['source']={**obj['source'],**snapshot['field_sources'][obj['field']]}
  for child in obj.values():attach(snapshot,child)
 elif isinstance(obj,list):
  for child in obj:attach(snapshot,child)
def verify_ref(snapshot,ref):
 if ref.get('source_type') not in snapshot['data']:return False
 keys={'fee_charges':'charge_id','service_orders':'sho_id','service_order_lines':'line_id','wms_operations':'operation_id','rate_cards':'rate_id'}
 rows=[r for r in snapshot['data'][ref['source_type']] if r[keys[ref['source_type']]]==ref.get('source_record_id')]
 if len(rows)!=1 or ref.get('field') not in rows[0] or rows[0][ref['field']]!=ref.get('value'):return False
 expected={**rows[0]['source_ref']}
 if ref['source_type']=='wms_operations' and ref['field'] in snapshot['field_sources']:expected.update(snapshot['field_sources'][ref['field']])
 return all(ref.get(k)==expected.get(k) for k in ('file','sheet','row','sha256','object_version_id'))
def make_input(db,user,charge,work=None,parent=None,submission=None,quote=None,selection=None):
 if parent and quote is None:
  quote=c.get(db,user,parent['data']['snapshot']['bindings']['quote'],'quote')
  if parent['data']['snapshot']['bindings'].get('rate_selection'):selection=c.get(db,user,parent['data']['snapshot']['bindings']['rate_selection'],'rate_selection')
 snapshot=build(db,user,charge,work,quote,selection)
 refs={k:v for k,v in snapshot['bindings'].items()}
 if submission:refs['submission']=submission['id']
 return c.add(db,user,'input',{'snapshot':snapshot,'input_hash':c.sha(snapshot),'parent_input_id':parent['id'] if parent else None},charge,refs)
def run(db,user,inp,parent=None):
 snapshot=inp['data']['snapshot'];data=snapshot['data'];charge=data['fee_charges'][0]
 result=evaluate(charge,data,snapshot['task']);attach(snapshot,result)
 if not all(verify_ref(snapshot,r) for r in result['evidence']):c.fail('INVALID_RULE_REFERENCE',500)
 fixed=fixed_query(charge,data,snapshot['task'],inp['id'],result);attach(snapshot,fixed)
 for fact in fixed['facts']:
  ref={**fact['source'],'field':fact['field'],'value':fact['value'],'source_record_id':fact['record_id']}
  if not verify_ref(snapshot,ref):c.fail('INVALID_FIXED_REFERENCE',500)
 return c.add(db,user,'run',{'status':'COMPLETED','input_id':inp['id'],'input_hash':inp['data']['input_hash'],'engine_version':VERSION,'engine_sha256':RULE_SHA,'result':result,'fixed_query':fixed,'parent_run_id':parent['id'] if parent else None,'agent_enabled':False},inp,{'input':inp['id'],**({'parent_run':parent['id']} if parent else {})})
def stale(db,case):
 inp=c.raw(db,case['data']['input_id']);snap=inp['data']['snapshot'];changes=[]
 for kind,ident in snap['bindings'].items():
  r=c.raw(db,ident);current=c.head(db,r['object_id'])
  if kind=='quote':
   from .rate_history import assess
   status=assess(db,r,snap['data']['fee_charges'][0]['charge_date'],True)
   if not status['valid'] and not(status['code']=='RATE_NOT_EFFECTIVE' and current and current['id']==ident):changes.append({'kind':'quote','record_id':ident,'current_id':current['id'] if current else None,'code':status['code'],'policy_id':status['policy_id']})
   continue
  if not current or current['id']!=ident:changes.append({'kind':kind,'record_id':ident,'current_id':current['id'] if current else None})
 return changes
def require_current(db,case):
 if stale(db,case):c.fail('UPSTREAM_CHANGED_REAUDIT_REQUIRED')
def open_case(db,user,f,target):
 u.fresh(db,target)
 old=db.execute('SELECT object_id FROM business_keys WHERE namespace=? AND key=?',('case',target['object_id'])).fetchone()
 if old:return c.head(db,old[0])
 inp=make_input(db,user,target);r=run(db,user,inp)
 case=c.add(db,user,'case',{'status':'OPEN','charge_object_id':target['object_id'],'charge_version_id':target['id'],'origin':target['data']['origin'],'charge_id':target['data'].get('charge_id',target['object_id']),'input_id':inp['id'],'run_id':r['id'],'review_status':'PENDING','ticket_object_id':None},target,{'charge':target['id'],'input':inp['id'],'run':r['id']})
 u.key(db,'case',target['object_id'],case);return case
def revise_case(db,user,case,data,refs=None):
 return c.add(db,user,'case',{**case['data'],**data},case,{'charge':case['data']['charge_version_id'],'input':data.get('input_id',case['data']['input_id']),'run':data.get('run_id',case['data']['run_id']),**(refs or {})},parent=case)
def review(db,user,f,target,*,automation=None):
 require_current(db,target)
 if target['data'].get('evidence_status') in ('LATER_EVIDENCE_PENDING_REVIEW','CONFLICT_INPUT_PENDING'):c.fail('LATER_EVIDENCE_REVIEW_REQUIRED')
 if f.run_id!=target['data']['run_id']:c.fail('RUN_VERSION_MISMATCH')
 r=c.get(db,user,f.run_id,'run');result=r['data']['result'];findings=result['findings']
 if r['data']['input_id']!=target['data']['input_id']:c.fail('STALE_RUN_FOR_INPUT')
 ticket=c.head(db,target['data']['ticket_object_id']) if target['data']['ticket_object_id'] else None
 if ticket and ticket['data']['status'] not in ('REVIEW_PENDING',):c.fail('TICKET_NOT_READY_FOR_REVIEW')
 if f.decision=='REVIEWED_NO_DIFFERENCE' and (ticket or result['audit_result']!='NO_ISSUE_FOUND' or findings):
  c.fail('CLEAN_REVIEW_PRECONDITION_FAILED')
 if f.decision=='EVIDENCE_GAP_RESOLVED' and result['audit_result']!='NO_ISSUE_FOUND':c.fail('UNRESOLVED_FINDINGS')
 if f.decision in ('CONFIRMED_EXCEPTION','DISMISSED_EXCEPTION') and not findings:c.fail('NO_FINDING_TO_REVIEW',422)
 if f.finding_code is not None and f.finding_code not in {str(i) for i in range(len(findings))}:c.fail('INVALID_FINDING_REFERENCE',422)
 ids=[f.finding_code] if f.finding_code is not None else [str(i) for i in range(len(findings))]
 rev=c.add(db,user,'review',{'case_object_id':target['object_id'],'run_id':r['id'],'input_id':target['data']['input_id'],'decision':f.decision,'finding_indices':ids,'reason':user['reason'],'financial_approval':'NOT_GRANTED','reviewer_type':'AGENT' if automation else 'HUMAN',**({'automation':automation} if automation else {})},target,{'run':r['id'],'input':target['data']['input_id']})
 result_case=revise_case(db,user,target,{'review_status':f.decision,'latest_review_id':rev['id'],'review_executor':'AGENT' if automation else 'HUMAN'},{'review':rev['id']})
 if ticket and f.decision in ('EVIDENCE_GAP_RESOLVED','NEED_MORE_EVIDENCE'):
  c.add(db,user,'ticket',{**ticket['data'],'status':'AWAITING_SUPERVISOR' if f.decision=='EVIDENCE_GAP_RESOLVED' else 'WAITING_EVIDENCE','latest_review_id':rev['id']},ticket,{'review':rev['id']},parent=ticket)
 return result_case
def view(db,user,case):
 r=c.get(db,user,case['data']['run_id'],'run');inp=c.get(db,user,case['data']['input_id'],'input')
 # Only records for this case are needed; large import payloads are not read here.
 records=[c.unpack(x) for x in db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE json_extract(r.payload,'$.data.case_object_id')=?",(case['object_id'],)) if c.permitted(db,user,c.unpack(x))]
 linked={k:[v for v in records if v['kind']==k and v['data'].get('case_object_id')==case['object_id']] for k in ('review','submission','late_submission','evidence_decision','closure','reaudit_link')}
 runs=[c.unpack(x) for x in db.execute("SELECT rr.payload FROM records rr JOIN heads h ON h.current_id=rr.id WHERE rr.kind='run' AND json_extract(rr.payload,'$.data.input_id') IN (SELECT e.target_id FROM edges e JOIN records r ON r.id=e.source_id WHERE r.object_id=? AND e.relation='input') ORDER BY rr.rowid",(case['object_id'],)) if c.permitted(db,user,c.unpack(x))]
 states={str(i):'PENDING' for i,f in enumerate(r['data']['result']['findings'])}
 for rev in linked['review']:
  if rev['data']['run_id']==r['id']:
   for index in rev['data']['finding_indices']:states[index]=rev['data']['decision']
 summary='PENDING' if 'PENDING' in states.values() else 'NEED_MORE_EVIDENCE' if 'NEED_MORE_EVIDENCE' in states.values() else case['data']['review_status']
 comparison=[]
 for old in runs:
  oldinput=c.get(db,user,old['data']['input_id'],'input');data=oldinput['data']['snapshot']['data'];fee=data['fee_charges'][0];op=data['wms_operations'][0]
  osnap=oldinput['data']['snapshot'];quantity_source=osnap['field_sources'].get('completed_qty',op['source_ref'])
  comparison.append({'quote_version_id':osnap['bindings']['quote'],'quoted_unit_price':osnap['data']['rate_cards'][0]['unit_price'],'run_id':old['id'],'input_id':oldinput['id'],'completed_qty':op['completed_qty'],'fee_qty':fee['fee_qty'],'unit_price':fee['unit_price'],'amount_ex_tax':fee['amount_ex_tax'],'audit_result':old['data']['result']['audit_result'],'work_version_id':osnap['bindings']['work'],'completed_qty_source':quantity_source['object_version_id']})
 result={'case':case,'current_run':r,'input':inp,'stale_sources':stale(db,case),'pending_reaudit':r['data']['input_id']!=inp['id'],'review_summary':{'review_status':summary,'finding_statuses':states},'runs':runs,'comparison':comparison,**linked,'ticket':c.head(db,case['data']['ticket_object_id']) if case['data']['ticket_object_id'] else None}
 from .readmodel import build
 result['workflow']=build(db,user,case,result)
 from . import disposition
 result['disposition']=disposition.view(db,user,case)
 p=result['disposition']['current']
 if p and p['data']['status'] not in disposition.FINAL:
  status=p['data']['status'];wf=result['workflow']
  titles={'PROPOSED':'处理建议待主管决定','APPROVED':'待登记执行材料或核验','REPORTED':'外部更正材料待核验','VERIFIED':'处理核验完成，待主管结案','VERIFICATION_FAILED':'更正后仍有问题，待主管退回','CLOSED':'指定异常已按类型处理结案'}
  wf['available_actions']=[];wf['stage']='DISPOSITION_'+status;wf['title']=titles.get(status,status)
  wf['owner_role']='NONE' if status=='CLOSED' else 'SUPERVISOR' if status in ('PROPOSED','VERIFIED','VERIFICATION_FAILED') else 'FINANCE'
  wf['owner_label']={'NONE':'已处理','SUPERVISOR':'主管','FINANCE':'财务'}[wf['owner_role']];wf['owner_id']=None if status=='CLOSED' else wf['owner_role'].lower()
  wf['next_step']={
   'PROPOSED':'核对差异和处理依据，批准建议或退回财务。',
   'APPROVED':'按批准的建议登记外部更正，或核对驳回依据。',
   'REPORTED':'用原稽核依据核验所登记的更正记录。',
   'VERIFIED':'核对处理决定和核验结果后结案。',
   'VERIFICATION_FAILED':'查看未通过项，退回财务重新处理。',
   'CLOSED':'已记录处理结果。'
  }[status]
 from .operations import eligible_owner
 result['workflow']['owner_id']=eligible_owner(db,case,result['workflow']['owner_role'],result['workflow'].get('owner_id'))
 from .quote_applicability import for_record
 result['quote_applicability']=for_record(db,user,case)[2]
 return result
