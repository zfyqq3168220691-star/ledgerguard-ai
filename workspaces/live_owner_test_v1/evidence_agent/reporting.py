from decimal import Decimal,InvalidOperation
from app import core as c

def accept_facts(ident,result,user,seen):
 out=[]
 for f in result['facts']:
  key=(f['version_id'],f['field'],c.canonical(f['value']))
  if key in seen:continue
  seen.add(key)
  out.append({'evidence_id':'EV-'+c.sha([ident,*key])[:24],'investigation_id':ident,'tool_name':result['tool'],'record_id':f['record_id'],'source_type':f['source_kind'],'field_path':f['field'],'retrieved_value':f['value'],'source_version':f['version_id'],'version':f['version'],'source_hash':f['source_hash'],'fetched_at':f['queried_at'],'updated_at':f['updated_at'],'access_scope':{'tenant_id':user['tenant_id'],'organization_id':user['organization_id'],'role':user['role']},'evidence_status':'RETURNED_FIELD_NOT_BUSINESS_APPROVAL','source_url':'/api/v2/records/'+f['version_id']})
 return out
def analyze(evidence,observations):
 missing=[];conflicts=[];stale=[];supports=[];version_differences=[]
 for e in evidence:
  f=e['field_path'];v=e['retrieved_value']
  if (f in ('completed_qty','unit_price','amount_ex_tax','requested_qty','current_run_id','current_input_id') and v is None) or (f=='missing' and v):missing.append({'code':'MISSING_'+f.upper(),'evidence_ids':[e['evidence_id']]})
  if (f in ('stale','stale_sources','pending_reaudit') and v is True) or (f=='current' and v is False):stale.append(e['evidence_id'])
  supports.append(e['evidence_id'])
 for a in evidence:
  for b in evidence:
   if a['field_path']=='fee_qty' and b['field_path']=='completed_qty' and a['retrieved_value'] is not None and b['retrieved_value'] is not None:
    try:
     if Decimal(str(a['retrieved_value']))!=Decimal(str(b['retrieved_value'])):conflicts.append({'code':'CHARGED_VS_COMPLETED_DIFFER','evidence_ids':[a['evidence_id'],b['evidence_id']],'boundary':'不累计多事件、不认可收费、不修改数量'})
    except InvalidOperation:missing.append({'code':'NON_NUMERIC_QUANTITY','evidence_ids':[a['evidence_id'],b['evidence_id']]})
   if a['field_path']==b['field_path']=='unit_price' and a['source_type'] in ('draft','imported') and b['source_type']=='quote' and a['retrieved_value']!=b['retrieved_value']:version_differences.append({'code':'RATE_VERSION_VALUES_DIFFER','evidence_ids':[a['evidence_id'],b['evidence_id']],'boundary':'不同报价版本可以合法不同，不直接认定证据冲突或收费错误；适用性需核对原绑定与人工政策'})
 for o in observations:
  if o['status'] in ('DATA_NOT_CONNECTED','RELATION_NOT_RESOLVED','DATA_INCOMPLETE'):missing.append({'code':o['status'],'tool':o['tool']})
 return {'supports':supports,'missing':missing,'conflicts':conflicts,'stale_evidence':stale,'version_differences':version_differences}

REQUIREMENTS={'FEE':{'amount_ex_tax','unit_price','audit_result'},'QUANTITY':{'requested_qty','completed_qty'},'QUOTE':{'unit_price','quote_id'},'MISSING':{'missing','audit_result','completed_qty'},'COVERAGE':{'result_category','current'},'HISTORY':{'audit_result','input_id','is_current'},'HANDOFF':{'receipt_status'},'COMPREHENSIVE':{'current_run_id','amount_ex_tax','completed_qty'}}
def goal_analysis(task,evidence,observations):
 a=analyze(evidence,observations);fields={e['field_path'] for e in evidence};required=REQUIREMENTS.get(task,set())
 sources={e['source_type'] for e in evidence};pending_sources=sorted({'quote'}-sources) if task=='QUOTE' else []
 a['goal']={'required_fields':sorted(required),'obtained_fields':sorted(required&fields),'not_queried_fields':sorted(required-fields),'not_queried_source_types':pending_sources,'null_fields':sorted({e['field_path'] for e in evidence if e['field_path'] in required and e['retrieved_value'] is None}),'unavailable_sources':[o for o in observations if o['status'] not in ('FOUND','DATA_INCOMPLETE')],'unattributed_fields':[e['field_path'] for e in evidence if not e.get('record_id') or not e.get('source_version')]}
 for source in pending_sources:a['missing'].append({'code':'NOT_INVESTIGATED_SOURCE_'+source.upper(),'boundary':'费用上的单价不是报价历史来源本身'})
 for f in sorted(required-fields):a['missing'].append({'code':'NOT_INVESTIGATED_'+f.upper(),'boundary':'本轮未取得该字段，不代表现实中不存在'})
 return a

def make_report(ident,target,task,evidence,trace,analysis,stop,usage,elapsed,mode,plans):
 analysis=goal_analysis(task,evidence,[]) if 'goal' not in analysis else analysis
 denied=any(t['status'] in ('ACCESS_DENIED','ACCESS_DENIED_OR_UNRESOLVED') for t in trace)
 if not evidence or denied:conclusion='NOT_INVESTIGABLE'
 elif analysis['conflicts']:conclusion='CONFLICTING_EVIDENCE'
 elif analysis['missing'] or analysis['stale_evidence']:conclusion='INSUFFICIENT_EVIDENCE'
 elif stop in ('SUFFICIENT','NO_MORE_SOURCES'):conclusion='SUPPORTED'
 else:conclusion='PARTIALLY_SUPPORTED'
 return {'schema_version':'7.1d.1-report-v1','investigation_id':ident,'target':target,'task_type':task,'conclusion':conclusion,'stop_reason':stop,'summary':'以下结论仅描述本次获准证据的技术完整性，不是正式财务判断。','findings':evidence,'path':trace,'evidence_relationships':analysis,'next_actions':[{'action':'人工核对原始凭证/适用版本并决定是否走既有补证或复核流程','responsible_role':'FINANCE','requires_human_confirmation':True}],'cost':{'tool_calls':len(trace),'model_calls':usage['calls'],'actual_live_api_requests':usage.get('actual_attempts',0),'input_tokens':None if usage.get('unknown') else usage['input'],'output_tokens':None if usage.get('unknown') else usage['output'],'known_input_tokens':usage['input'],'known_output_tokens':usage['output'],'estimated_usd':str(usage['usd']),'usage_complete':not usage.get('unknown',False),'usage_source':'MOCK_SYNTHETIC' if mode=='MOCK_AUTOMATION_ONLY' else 'PROVIDER_REPORTED' if usage['calls'] else 'NOT_RUN','vendor_invoice':'NOT_VERIFIED'},'elapsed_ms':round(elapsed*1000,3),'mode':mode,'plans':plans,'financial_approval':'NOT_GRANTED','business_writes':0,'limitations':['最多5次工具、每次24字段；不是穷尽全部历史或真实WMS核验','来源存在不等于收费授权；结案不等于收费批准','本报告不会创建工单、接纳材料、修改费用或结案','Mock规划不证明真实模型智能或人工效率'] if mode=='MOCK_AUTOMATION_ONLY' else ['有限合成范围，不是正式财务审批或真实用户验证']}
