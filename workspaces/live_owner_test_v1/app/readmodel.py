"""Read-only, scope-checked E/F explanations built from stored versions and actual events."""
import json
from . import core as c
ROLE={'FINANCE':'财务','WAREHOUSE':'仓库','SUPERVISOR':'主管','NONE':'已处理'}
ACTION_TITLES={'audit_charge':'首次稽核并建立案件','report_later_evidence':'仓库报告后续候选材料','decide_later_evidence':'财务核验后续材料','reaudit_case':'按已接纳冲突材料重新稽核','open_ticket':'财务创建并指派补证工单','submit_evidence':'仓库提交结构化凭证','decide_evidence':'财务接纳或退回凭证','reaudit':'按补证输入重新稽核','review_case':'财务复核当前运行','close_ticket':'主管关闭数量子问题'}

def build(db,user,case,v):
 run=v['current_run'];inp=v['input'];snap=inp['data']['snapshot'];charge=c.get(db,user,case['data']['charge_version_id'])
 fee=snap['data']['fee_charges'][0];op=snap['data']['wms_operations'][0];ticket=v['ticket'];stage=ticket['data']['status'] if ticket else 'AUDIT_REVIEW'
 if v['stale_sources']:stage='UPSTREAM_STALE'
 elif case['data'].get('evidence_status')=='LATER_EVIDENCE_PENDING_REVIEW':stage='LATER_EVIDENCE_PENDING_REVIEW'
 elif v['pending_reaudit']:stage='REAUDIT_PENDING'
 elif ticket is None and case['data'].get('evidence_status')=='LATER_EVIDENCE_RETURNED':stage='LATER_EVIDENCE_RETURNED'
 elif ticket is None and v['review_summary']['review_status']=='REVIEWED_NO_DIFFERENCE':stage='AUDIT_REVIEW_COMPLETE'
 instructions={
  'UPSTREAM_STALE':('FINANCE','上游版本已变化','查看变化的来源，当前旧复核不能用于结案。本原型没有通用自动迁移路径，先保留人工核验。'),
  'LATER_EVIDENCE_PENDING_REVIEW':('FINANCE','收到后续候选材料','核对原作业、后续凭证和业务关系，接纳用于调查或退回；原规则暂未覆盖候选材料。'),
  'LATER_EVIDENCE_RETURNED':('WAREHOUSE','后续材料已退回','查看财务退回原因，依据合成凭证补齐或更正候选材料，不能为通过而改数量。'),
  'WAITING_EVIDENCE':('WAREHOUSE','待仓库补证','由被指派账户核对申请、作业、SKU，提交实际完成数量及合成凭证编号。'),
  'EVIDENCE_SUBMITTED':('FINANCE','待财务判断证据','核对刚提交的具体版本与来源；缺数量不能接纳，可退回并写明原因。'),
  'REAUDIT_PENDING':('FINANCE','待重新稽核','已有新输入，旧规则结果仍针对旧输入；请重新稽核，不要直接复核结案。'),
  'REVIEW_PENDING':('FINANCE','待财务复核','检查最新运行、字段变化及证据边界；有差异则仍需补证，没有差异也不代表收费获批。'),
  'AWAITING_SUPERVISOR':('SUPERVISOR','待主管核查','核对最新财务意见与输入/运行版本，仅关闭规定的数量子问题。'),
  'CLOSED':('NONE','数量子问题已关闭','保留所有历史，结案不代表收费授权、开票或正式财务审批。'),
  'AUDIT_REVIEW':('FINANCE','待财务核查','核对规则发现及其业务依据。'),
  'AUDIT_REVIEW_COMPLETE':('NONE','本次稽核已复核','查看复核记录及依据。')}
 owner,title,next_step=instructions.get(stage,instructions['AUDIT_REVIEW'])
 qty=op['completed_qty'];result=run['data']['result']['audit_result']
 evaluated=c.get(db,user,run['data']['input_id'],'input')['data']['snapshot']['data']['wms_operations'][0]['completed_qty']
 if stage=='LATER_EVIDENCE_PENDING_REVIEW':
  candidate_qty=v['late_submission'][-1]['data']['fields']['completed_qty']
  summary=f"原收费{fee['fee_qty']}件；收到候选完成数量{candidate_qty if candidate_qty is not None else '未提供'}件的后续材料，尚未接纳。当前规则仍评估原输入，不代表新材料已确认。原金额{fee['amount_ex_tax']} USD不变。"
 elif v['pending_reaudit']:summary=f"收费{fee['fee_qty']}件，当前新输入完成数量{qty if qty is not None else '缺失'}；旧运行仍评估{evaluated if evaluated is not None else '缺失'}。必须重新稽核，原金额不变。"
 elif qty is None:summary=f"收费{fee['fee_qty']}件，但缺少可用于规则核验的完成数量。原费用{fee['amount_ex_tax']} USD保留，不能用申请数替代。"
 elif qty!=fee['fee_qty']:summary=f"收费数量{fee['fee_qty']}件，最新已接纳的模拟履约证据{qty}件，数量存在差异，需人工核实。系统不会自动修改{fee['amount_ex_tax']} USD原金额。"
 else:summary=f"收费和当前用于核验的完成数量均为{qty}件。{'当前规则未发现异常' if result=='NO_ISSUE_FOUND' else '仍须检查其他规则发现'}；来源存在与数量一致不能证明正式收费授权。"
 available=[]
 def allow(action,target,role):
  if user['role']==role:available.append({'action':action,'target_kind':target['kind'],'object_id':target['object_id'],'version_id':target['id']})
 if not v['stale_sources']:
  if stage=='LATER_EVIDENCE_PENDING_REVIEW':allow('decide_later_evidence',case,'FINANCE')
  elif v['pending_reaudit']:allow('reaudit' if ticket else 'reaudit_case',ticket or case,'FINANCE')
  elif ticket:
   if stage=='WAITING_EVIDENCE' and ticket['data']['assignee']==user['id']:allow('submit_evidence',ticket,'WAREHOUSE')
   elif stage=='EVIDENCE_SUBMITTED':allow('decide_evidence',ticket,'FINANCE')
   elif stage=='REVIEW_PENDING':allow('review_case',case,'FINANCE')
   elif stage=='AWAITING_SUPERVISOR':allow('close_ticket',ticket,'SUPERVISOR')
  elif case['data']['status']=='OPEN':
   if result!='NO_ISSUE_FOUND':allow('open_ticket',case,'FINANCE')
   if stage!='AUDIT_REVIEW_COMPLETE':allow('review_case',case,'FINANCE')
   if result=='NO_ISSUE_FOUND' and case['data']['origin']=='GENERATED':allow('report_later_evidence',case,'WAREHOUSE')
 latest_decision=v['evidence_decision'][-1] if v['evidence_decision'] else None
 last_return=latest_decision['data']['reason'] if latest_decision and latest_decision['data']['decision']=='RETURN' else None
 if stage=='WAITING_EVIDENCE' and v['review'] and v['review'][-1]['data']['decision']=='NEED_MORE_EVIDENCE':last_return=v['review'][-1]['data']['reason']
 object_ids={case['object_id']}|({ticket['object_id']} if ticket else set())
 timeline=[]
 for row in db.execute('SELECT payload FROM events ORDER BY seq'):
  e=json.loads(row[0])
  if e['object_id'] not in object_ids:continue
  record=c.get(db,user,e['record_id'])
  refs=[{'relation':x['relation'],'record_id':c.get(db,user,x['target_id'])['id']} for x in db.execute('SELECT * FROM edges WHERE source_id=?',(record['id'],))]
  timeline.append({'event_id':e['id'],'action':e['action'],'title':ACTION_TITLES.get(e['action'],e['action']),'actor_id':e['actor_id'],'role':e['role'],'at':e['at'],'reason':e['reason'],'object_id':e['object_id'],'record_id':e['record_id'],'version':e['version'],'status_at_event':record['data'].get('status'),'related_versions':refs})
 deltas=[]
 for before,after in zip(v['comparison'],v['comparison'][1:]):
  changes=[{'field':field,'label':label,'before':before[field],'after':after[field]} for field,label in [('completed_qty','完成数量'),('work_version_id','采用的作业证据版本'),('completed_qty_source','数量字段的原始来源版本'),('audit_result','规则结果'),('amount_ex_tax','原费用金额')] if before[field]!=after[field]]
  deltas.append({'from_run_id':before['run_id'],'to_run_id':after['run_id'],'changes':changes})
 customer=c.get(db,user,case['customer_id'],'customer',current=True)
 return {'stage':stage,'title':title,'owner_role':owner,'owner_label':ROLE[owner],'owner_id':ticket['data']['assignee'] if ticket and owner=='WAREHOUSE' else owner.lower() if owner!='NONE' else None,'summary':summary,'next_step':next_step,'available_actions':available,'last_return_reason':last_return,'required_fields':['completed_qty','document_ref'],'business_ids':{'request_id':charge['data']['request_object_id'],'work_version_id':snap['bindings']['work'],'operation_id':op['operation_id'],'sho_id':op['sho_id'],'sku':op['sku']},'charge_id':case['data']['charge_id'],'origin':case['data']['origin'],'amount_ex_tax':fee['amount_ex_tax'],'fee_qty':fee['fee_qty'],'current_input_completed_qty':qty,'evaluated_completed_qty':evaluated,'customer_name':customer['data']['name'],'current_input_id':inp['id'],'current_run_id':run['id'],'financial_approval':'NOT_GRANTED','independent_business_validation':'NOT_VERIFIED','remaining_limits':['合成凭证，不证明现实真实性','固定按件原型，不确认真实合同授权','数量子问题处理不等于收费批准或开票'],'timeline':timeline,'deltas':deltas}
