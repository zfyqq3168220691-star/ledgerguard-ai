"""Authorized read projection. Original modules remain the only business writers."""
import json
from pathlib import Path
from datetime import date
from fastapi import Request,Query,HTTPException
from . import core as c,audit,coverage,handoff,operations,evidence_projection,disposition
from .customer_names import display_name

VERSION='case-workbench-read-v1'
HELP_CONCEPTS=json.loads((Path(__file__).parent/'knowledge/workbench_concepts.json').read_bytes())
ROLES={'FINANCE':'财务','WAREHOUSE':'仓库','SUPERVISOR':'主管','ADMIN':'管理员','NONE':'当前无需处理'}
TEXT={'PENDING':'等待处理','MISMATCH':'规则发现差异','NO_ISSUE_FOUND':'规则未发现异常','INSUFFICIENT_EVIDENCE':'关键证据不足','NOT_ELIGIBLE':'当前业务不适用','WAITING_EVIDENCE':'等待仓库补证','EVIDENCE_SUBMITTED':'等待财务审查材料','REAUDIT_PENDING':'新输入等待重新稽核','REVIEW_PENDING':'等待财务复核','AWAITING_SUPERVISOR':'等待主管处理','CLOSED':'规定子问题已关闭','AUDIT_REVIEW':'等待财务核查','UPSTREAM_STALE':'来源已变化，需重新核查','COVERAGE_VERIFY':'等待核实作业与费用','COVERAGE_STALE':'覆盖来源已变化','COVERAGE_NOTED':'限定核查意见已记录','NO_MATCH_IN_SNAPSHOT':'本快照未找到费用，待核实','MULTIPLE_CANDIDATES':'存在多笔候选，不能确定重复','AMBIGUOUS_RELATION':'业务关联待确认','DATA_SCOPE_INCOMPLETE':'来源范围不完整或查询未完成','COVERED':'已找到明确费用','UNSUPPORTED_OR_INELIGIBLE':'本原型暂不支持此场景','REPORTED_RECEIVED':'模拟下游报告接收','REJECTED':'对方报告退回','RESUBMIT_REQUESTED':'对方要求补充后重交','NOT_REPORTED':'尚未报告接收','ALL_REPORTED_RECEIVED':'全部事项报告接收','PARTIALLY_REPORTED_RECEIVED':'部分事项报告接收','REPORTED_REJECTED_OR_RESUBMIT':'存在退回或要求重交','SERVER_EXPORT_RECORDED':'服务器已响应导出，不证明下游收到','NOT_EXPORTED':'尚未导出','DISPOSITION_PROPOSED':'等待主管决定处理建议','DISPOSITION_VERIFIED':'核验完成，等待主管结案','DISPOSITION_APPROVED':'等待登记或核验执行材料','DISPOSITION_REPORTED':'等待核验外部更正材料','DISPOSITION_VERIFICATION_FAILED':'核验仍有问题，等待主管处理','HANDOFF_WAIT_RECEIPT':'等待核对模拟回执','HANDOFF_RETURNED':'交接被退回，需处理','HANDOFF_STALE':'交接依据已过期','HISTORICAL':'历史事项，不作当前依据'}
ACTION={'open_ticket':'发起补证工单','submit_evidence':'提交结构化补证','decide_evidence':'接纳或退回证据','reaudit':'重新稽核','reaudit_case':'按新冲突证据重新稽核','review_case':'保存人工复核意见','close_ticket':'人工结案（不批准收费）','report_later_evidence':'报告后续数量冲突材料','decide_later_evidence':'核验后续材料','propose_disposition':'提出异常处理建议','decide_disposition':'主管决定处理建议','report_correction':'登记外部更正材料','verify_disposition':'核验处理结果','close_disposition':'按处理类型人工结案','return_disposition':'退回核验失败的处理'}
TEXT.update({'EVIDENCE_GAP_RESOLVED':'财务已核对当前缺证子问题，不批准收费','NEED_MORE_EVIDENCE':'财务要求继续补证','CONFIRMED_EXCEPTION':'财务确认异常','DISMISSED_EXCEPTION':'财务驳回本次异常','SCOPED_NOTE_RECORDED':'限定范围意见已记录','NEEDS_VERIFICATION':'仍待业务核实','NEEDS_SOURCE_DATA':'需要补充来源数据','HANDOFF_NOT_REPORTED':'待核对模拟下游回执','HANDOFF_PENDING':'模拟下游仍待处理','HANDOFF_REJECTED':'模拟下游报告退回','HANDOFF_RESUBMIT_REQUESTED':'模拟下游要求补充后重交','HANDOFF_HISTORICAL':'旧交接事项，不作当前依据','HANDOFF_REPORTED_RECEIVED':'模拟下游报告接收','PROPOSED':'等待主管决定','APPROVED':'处理建议已获模拟流程确认','REPORTED':'外部更正材料待核验','VERIFIED':'处理核验完成待主管','VERIFICATION_FAILED':'核验仍有问题','DISPOSITION_CLOSED':'规定异常已处理结案','EVIDENCE_GAP_CLOSED':'数量子问题已处理','LATER_EVIDENCE_PENDING_REVIEW':'后续候选材料待财务核验','LATER_EVIDENCE_RETURNED':'后续材料已退回'})
EVENT={**ACTION,'audit_charge':'运行确定性稽核','preview_import':'预校验导入资料','commit_import':'整批导入业务资料','assign_work':'分派现有待办','prepare_handoff':'检查交接准备','create_handoff_package':'生成版本化交接包','HANDOFF_PACKAGE_DOWNLOAD':'服务器响应交接文件下载','import_handoff_receipt':'登记并校验合成回执','run_coverage':'执行作业费用覆盖核查','review_coverage':'保存覆盖核查意见','create_work':'登记履约来源','generate_draft':'根据可信输入生成候选费用','import_charge':'登记外部导入费用'}
TEXT.update({'AUDIT_REVIEW_COMPLETE':'本次稽核已复核','REVIEWED_NO_DIFFERENCE':'财务已确认无差异','NOT_ELIGIBLE':'已排除本次稽核'})
TEXT.update({'WAITING_QUOTE_POLICY':'待主管确认报价适用性','WAITING_QUOTE_REVALIDATION':'待财务核对报价版本'})
STEP={
 'open_ticket':'指派仓库核对完工凭证','submit_evidence':'提交完工凭证',
 'decide_evidence':'审核仓库凭证','reaudit':'按新凭证重新稽核',
 'review_case':'复核稽核结果','close_ticket':'结案',
 'propose_disposition':'提交处理建议','decide_disposition':'审批处理建议',
 'report_correction':'登记外部更正','verify_disposition':'核验处理结果',
 'close_disposition':'结案','return_disposition':'退回财务',
}
SAFE_WAREHOUSE={'ticket','evidence_request','submission','late_submission','typed_material','typed_submission','typed_decision','evidence_decision','work','request','line','handoff_item','responsibility'}
EVENT.update({'agent_review_case':'Agent 自动复核','agent_request_evidence':'Agent 发起标准补证'})
QFIELDS={'completed_qty','fee_qty','requested_qty','operation_id','sho_id','sku','status','document_ref','evidence_ref','completed_at'}
def label(value):return TEXT.get(value,value or '不适用')
def scope(r):return tuple(r[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id'))

def filter_rows(projection,items,filters):
 """Shared list selection for the workbench and cross-page batch selection."""
 view=filters.get('view','all')
 views={'mine':'mine','waiting':'waiting_others','attention':'flags','recent':'recent','done':'done','stale':'stale'}
 if view!='all' and view not in views:c.fail('INVALID_WORKBENCH_VIEW',422)
 for key in ('created_from','created_to','updated_from','updated_to'):
  if filters.get(key):
   try:date.fromisoformat(filters[key])
   except ValueError:c.fail('INVALID_WORKBENCH_DATE',422)
 for prefix in ('created','updated'):
  if filters.get(prefix+'_from') and filters.get(prefix+'_to') and filters[prefix+'_from']>filters[prefix+'_to']:c.fail('INVALID_WORKBENCH_DATE',422)
 selected=[]
 for row in items:
  if any(filters.get(key) and row[field]!=filters[key] for key,field in [('customer','customer_id'),('warehouse','warehouse_id'),('owner','owner_id'),('kind','kind'),('status','status')]):continue
  if filters.get('q') and filters['q'].casefold() not in c.canonical([row['id'],row['ids'],row['customer_name'],[x['object_id'] for x in projection.linked(projection.heads[row['id']])[0].values() if x['kind'].startswith('handoff_')]]).casefold():continue
  if any(filters.get(prefix+'_from') and row[prefix+'_at'][:10]<filters[prefix+'_from'] or filters.get(prefix+'_to') and row[prefix+'_at'][:10]>filters[prefix+'_to'] for prefix in ('created','updated')):continue
  if view!='all' and not bool(row[views[view]]):continue
  selected.append(row)
 selected.sort(key=lambda row:(row['updated_at'],row['id']),reverse=True)
 return selected

class Projection:
 def __init__(self,db,user):
  self.db,self.user=db,user;self.warehouse=user['role']=='WAREHOUSE'
  rows=db.execute('SELECT r.payload FROM records r WHERE r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) ORDER BY r.rowid LIMIT 20001',(user['tenant_id'],user['organization_id'],user['id'])).fetchall()
  if len(rows)>20000:c.fail('WORKBENCH_SCOPE_TOO_LARGE',422)
  self.rows={r['id']:r for x in rows if c.permitted(db,user,r:=c.unpack(x))};heads={x[0] for x in db.execute('SELECT current_id FROM heads')};self.heads={r['object_id']:r for r in self.rows.values() if r['id'] in heads}
  self.events=[json.loads(x[0]) for x in db.execute('SELECT payload FROM events ORDER BY seq')]
  self.edges={}
  for e in db.execute('SELECT source_id,target_id,relation FROM edges'):
   if e[0] in self.rows and e[1] in self.rows:self.edges.setdefault(e[0],[]).append((e[1],e[2]))
  self.queue=[json.loads(x[0]) for x in db.execute('SELECT payload FROM work_queue WHERE tenant_id=? AND organization_id=? AND pending=1',(user['tenant_id'],user['organization_id'])) if json.loads(x[0])['record']['id'] in self.rows]
 def root(self,ident):
  r=self.heads.get(ident) or self.rows.get(ident)
  if not r:c.fail('NOT_FOUND',404)
  if r['kind']=='handoff_item':r=self.heads.get(r['data']['source_object_id'])
  elif self.user['role']=='SUPERVISOR' and r['kind'] in ('quote','request','billing_period'):return self.heads[r['object_id']]
  elif r['kind'] not in ('case','coverage_finding'):r=self.heads.get(r['data'].get('case_object_id'))
  if not r or r['kind'] not in ('case','coverage_finding') or not self.root_allowed(r):c.fail('NOT_FOUND',404)
  return self.heads[r['object_id']]
 def root_allowed(self,r):
  if self.user['role'] not in ('FINANCE','SUPERVISOR','WAREHOUSE'):return False
  if not self.warehouse:return True
  if r['kind']!='case':return False
  for child in self.heads.values():
   if child['kind'] in ('ticket','evidence_request') and child['data'].get('case_object_id')==r['object_id']:
    a=operations.assignment(self.db,child);who=a['data']['assignee'] if a and a['data']['stage']==child['data']['status'] else child['data']['assignee']
    if who==self.user['id']:return True
   if child['kind']=='handoff_item' and child['data']['source_object_id']==r['object_id'] and c.permitted(self.db,self.user,child):return True
  return any(x['created_by']==self.user['id'] and x['data'].get('case_object_id')==r['object_id'] and x['kind'] in ('submission','late_submission','typed_material') for x in self.rows.values())
 def roots(self):
  from .role_tasks import listed
  return [r for r in self.heads.values() if r['kind'] in ('case','coverage_finding') and self.root_allowed(r) or self.user['role']=='SUPERVISOR' and listed(self.db,self.user,r)]
 def linked(self,root):
  selected={r['id']:r for r in self.rows.values() if scope(r)==scope(root) and (r['object_id']==root['object_id'] or r['data'].get('case_object_id')==root['object_id'])}
  items=[r for r in self.heads.values() if r['kind']=='handoff_item' and r['data']['source_object_id']==root['object_id']]
  for r in items:selected[r['id']]=r
  packs={r['data']['package_version_id'] for r in items}
  for r in self.rows.values():
   if r['id'] in packs or r['kind'] in ('handoff_receipt','handoff_validation','handoff_export') and r['data'].get('package_version_id') in packs:selected[r['id']]=r
  # Only parent/source edges. Never join unrelated children through a shared customer or amount.
  pending=list(selected);seen=set()
  while pending:
   ident=pending.pop()
   if ident in seen:continue
   seen.add(ident)
   for target,rel in self.edges.get(ident,[]):
    r=self.rows[target]
    if r['kind'].startswith('handoff_') and r['id'] not in selected:continue
    if r['kind'] in ('account','backup_record','notification'):continue
    if r['id'] not in selected:selected[r['id']]=r;pending.append(r['id'])
   if len(selected)>3000:c.fail('WORKBENCH_RELATION_LIMIT',422)
  return selected,items
 def audit_route(self,v,root):
  result=v['current_run']['data']['result'];findings=result['findings'];ticket=v['ticket']
  if v['stale_sources']:return 'STALE',[]
  if v['pending_reaudit']:return 'RECHECK',[]
  if result['audit_result']=='NO_ISSUE_FOUND':
   return 'CLEAN',[]
  if result['audit_result']=='NOT_ELIGIBLE':return 'EXCLUDED',['HOLD','TRANSFER']
  snapshot=v['input']['data']['snapshot']
  work=self.rows[snapshot['bindings']['work']]['data']
  operation=snapshot['data']['wms_operations'][0]
  missing_quantity=any(f['code']=='R_MISSING_EVIDENCE' and any(ref['field']=='completed_qty' for ref in f['evidence_refs']) for f in findings)
  weak_quantity=disposition.correction_blocker(self.db,self.user,root,findings) is not None
  correctable=all(f['code'] in ('R_RATE','R_QTY','R_AMOUNT') for f in findings)
  if missing_quantity or (correctable and weak_quantity and operation['completed_at'] and work['status']=='DONE'):
   return 'SUPPLEMENT',['HOLD','TRANSFER']
  states=set(v['review_summary']['finding_statuses'].values())
  treatments=['HOLD','TRANSFER']
  if states=={'DISMISSED_EXCEPTION'}:treatments.insert(0,'DISMISS')
  if correctable and not weak_quantity and states=={'CONFIRMED_EXCEPTION'}:treatments.insert(0,'EXTERNAL_CORRECTION')
  if ticket and ticket['data']['status'] not in ('REVIEW_PENDING','WAITING_EVIDENCE'):treatments=[]
  return ('DIFFERENCE' if correctable and not weak_quantity else 'INVESTIGATE'),treatments
 def link(self,r,relation='明确版本引用'):
  if self.warehouse and r['kind'] not in SAFE_WAREHOUSE:return None
  return {'id':r['id'],'object_id':r['object_id'],'kind':r['kind'],'version':r['version'],'relation':relation,'created_at':r['created_at'],'actor':r['created_by'],'role':c.creator_role(self.db,r),'state':label(r['data'].get('status'))}
 def build(self,root,detail=False):
  if root['kind'] in ('quote','request','billing_period'):
   from .role_tasks import row
   return row(self.db,self.user,root)
  rows,items=self.linked(root);objects={r['object_id'] for r in rows.values()};is_case=root['kind']=='case';v=audit.view(self.db,self.user,root) if is_case else None
  tasks=[x for x in self.queue if x['record']['object_id'] in objects and x['record']['kind'] in ('case','ticket','evidence_request','handoff_item','coverage_finding')]
  for task in tasks:
   owner=operations.owner(self.db,self.user,self.heads[task['record']['object_id']]);task.update(owner)
  if self.warehouse:tasks=[x for x in tasks if x['assignee']==self.user['id'] or x['record']['kind'] in ('ticket','evidence_request') and x['record']['data']['assignee']==self.user['id']]
  mine=[x for x in tasks if x['assignee']==self.user['id']];other=[x for x in tasks if x['assignee']!=self.user['id']];owner=(mine or other or [{}])[0]
  base=operations.owner(self.db,self.user,root);owner={**base,**{k:owner[k] for k in ('stage','required_role','assignee','due_at') if k in owner}}
  flags=[];actions=[];versions=[];evidence=[];findings=[];candidates=[];changes=[];progress=[];ids={'case_id':root['object_id'] if is_case else None,'coverage_finding_id':root['object_id'] if not is_case else None}
  dimensions={'audit':'不适用','coverage':'不适用','review':'不适用','supplement':'不适用','supervisor':'不适用','handoff':'尚未准备交接','receipt':'尚未报告','responsibility':label(owner['stage'])}
  amount=None;issue='';missing='';accepted_id=None;rule_id=None;business_actions=[];branch=None;submitted=None;assignees=[]
  verification=None;disposition_note=None;quote_block=None
  if is_case:
   wf=v['workflow'];snap=v['input']['data']['snapshot'];fee=snap['data']['fee_charges'][0];op=snap['data']['wms_operations'][0];customer=self.heads.get(root['customer_id']);ids.update(wf['business_ids']);ids.update(charge_id=wf['charge_id'],charge_object_id=root['data']['charge_object_id'],operation_id=op['operation_id'],service_request_id=wf['business_ids']['request_id']);accepted_id=v['input']['id'];rule_id=v['current_run']['id']
   if self.warehouse:issue=f"本任务收费数量{fee['fee_qty']}件，当前采用的模拟完成数量{op['completed_qty'] if op['completed_qty'] is not None else '未提供'}件。请核对本次履约来源；收费批准仍由业务人员另行核验。"
   else:issue=wf['summary'];amount={'original':fee['amount_ex_tax'],'currency':fee['currency'],'reported_correction':None}
   dimensions.update(audit=label(v['current_run']['data']['result']['audit_result']),review=label(v['review_summary']['review_status']),supplement=label(v['ticket']['data']['status']) if v['ticket'] else '未建立补证任务',supervisor=label(root['data'].get('disposition_status')) if root['data'].get('disposition_status') else ('待主管核查' if wf['owner_role']=='SUPERVISOR' else '本阶段不需要主管动作'))
   if self.warehouse:dimensions['audit']='请按本补证任务核实履约，不展示完整财务结果'
   if v['stale_sources']:flags.append('来源已变化，旧复核不能作为当前依据')
   if v['pending_reaudit']:flags.append('新输入尚未重新稽核，当前规则属于旧输入')
   for f in v['current_run']['data']['result']['findings']:
    if self.warehouse and f['code'] in ('R_AMOUNT','R_RATE'):continue
    findings.append({'code':f['code'],'explanation':f['explanation'] if not self.warehouse else '存在履约或来源核查要求，请依据被分配任务补证','expected':f['expected'] if not self.warehouse else None,'actual':f['actual'] if not self.warehouse else None})
    if f['code']=='R_MISSING_EVIDENCE':flags.append('旧运行曾报告缺证；新输入需重稽核后判断' if v['pending_reaudit'] else '关键来源证据缺失')
   missing='；'.join(x['explanation'] for x in findings) if findings else '当前规则未列缺证项；不证明现实授权完整'
   if self.warehouse:missing=wf['last_return_reason'] or '按申请、作业、SKU核对实际完成数量与合成凭证编号，不猜测或为通过检查改数'
   if v['pending_reaudit']:missing='当前已采用新的证据输入，但尚未对它执行规则。所示缺证发现仍属于旧运行；请先重新稽核，再判断是否仍需补充材料。'
   for a in wf['available_actions']:
    target=self.rows.get(a['version_id']);role=self.user['role']
    if target:actions.append({'kind':'command','action':a['action'],'label':ACTION.get(a['action'],a['action']),'target_id':target['object_id'],'version':target['version'],'role':role,'enabled':True,'why':wf['next_step'],'effect':'通过原命令保存新版本并保留历史，不批准收费'})
   if not self.warehouse:
    for a in v['disposition']['actions']:
     if not any(x.get('action')==a for x in actions):
      ready=not v['pending_reaudit'] and not v['stale_sources'] and not v['disposition']['stale'] and root['data'].get('evidence_status')!='LATER_EVIDENCE_PENDING_REVIEW'
      actions.append({'kind':'command','action':a,'label':ACTION.get(a,a),'target_id':root['object_id'],'version':root['version'],'role':self.user['role'],'enabled':ready,'why':'先核验后续材料/重稽核并确认来源版本；当前不能基于旧运行处置。' if not ready else '沿用原处理类型前置条件；外部更正/驳回须先复核，证据不足可按原权限暂缓或转交。','effect':'不修改原费用和原规则结果'})
    p=v['disposition']['current'];corr=self.rows.get(p['data'].get('correction_id')) if p else None
    if corr:amount['reported_correction']=corr['data']['amount_ex_tax']
    if detail and p:
     verified=self.rows.get(p['data'].get('verification_id'))
     if verified:verification={'result':verified['data']['result'],'run_id':verified['data']['run_id']}
     if p['data']['status']=='RETURNED':
      decision=self.rows.get(p['data'].get('return_id') or p['data'].get('decision_id'))
      if decision:disposition_note=decision['data']['reason']
   if self.warehouse:
    branch='SUPPLEMENT';treatments=[]
   else:branch,treatments=self.audit_route(v,root)
   if detail and v['ticket'] and v['ticket']['data']['latest_submission_id']:
    sub=self.rows.get(v['ticket']['data']['latest_submission_id'])
    if sub:submitted={'id':sub['id'],'fields':sub['data']['fields'],'submitted_by':sub['created_by'],'submitted_at':sub['created_at']}
   for action in actions:
    name=action['action']
    if not action['enabled']:continue
    if name=='open_ticket' and branch!='SUPPLEMENT':continue
    if name=='review_case' and branch in ('SUPPLEMENT','EXCLUDED') and not v['ticket']:continue
    if name=='propose_disposition' and not treatments:continue
    options={}
    if name=='propose_disposition':options={'treatment':treatments}
    if name=='review_case':
     options={'decision':{
      'CLEAN':['EVIDENCE_GAP_RESOLVED'] if v['ticket'] else ['REVIEWED_NO_DIFFERENCE'],
      'DIFFERENCE':['CONFIRMED_EXCEPTION','DISMISSED_EXCEPTION'],
     }.get(branch,['NEED_MORE_EVIDENCE'] if v['ticket'] and branch=='SUPPLEMENT' else ['NEED_MORE_EVIDENCE','DISMISSED_EXCEPTION'])}
    if name=='decide_evidence':
     options={'decision':['RETURN'] if not submitted or submitted['fields']['completed_qty'] is None else ['ACCEPT','RETURN']}
    if name=='open_ticket' and detail:
     for row in self.db.execute("SELECT u.* FROM users u JOIN user_status s ON s.user_id=u.id WHERE u.role='WAREHOUSE' AND s.active=1 ORDER BY u.id"):
      if c.permitted(self.db,dict(row),root):assignees.append(row['id'])
     if not assignees:continue
    business_actions.append({**action,'label':STEP.get(name,action['label']),'options':options})
   if branch=='STALE':
    mine=[]
    changed_quote=next((s for s in v['stale_sources'] if s['kind']=='quote'),None)
    if changed_quote and not self.warehouse:
     bound=c.get(self.db,self.user,changed_quote['record_id'],'quote')
     current=self.heads.get(bound['object_id'])
     policy_needed=not changed_quote.get('policy_id') or changed_quote.get('code')=='RATE_DISABLED'
     only_quote=len(v['stale_sources'])==1
     quote_block={'bound_version':bound['version'],'current_version':current['version'] if current else None,
                  'current_status':current['data']['status'] if current else None,
                  'business_day':fee['charge_date'],'policy_needed':policy_needed,'only_quote':only_quote}
     if only_quote:
      required='SUPERVISOR' if policy_needed else 'FINANCE'
      stage='WAITING_QUOTE_POLICY' if policy_needed else 'WAITING_QUOTE_REVALIDATION'
      assignee=operations.eligible_owner(self.db,root,required,required.lower())
      owner={**owner,'stage':stage,'required_role':required,'assignee':assignee}
      dimensions['responsibility']=label(stage)
     mine=self.user['id']==owner['assignee'] and only_quote
     other=bool(owner['assignee']) and owner['assignee']!=self.user['id']
     business_actions.append({'kind':'module','module':'contracts','record_id':bound['object_id'],
                              'label':'查看报价历史与适用政策','enabled':True})
     if not policy_needed and only_quote and self.user['role']=='FINANCE':
      business_actions.append({'kind':'module','module':'audit','record_id':root['object_id'],
                               'label':'进入报价重新核验','enabled':True})
   has_disposition=any(a.get('action')=='propose_disposition' and any(x in a['options']['treatment'] for x in ('EXTERNAL_CORRECTION','DISMISS')) for a in business_actions)
   business_actions.sort(key=lambda a:a.get('action')=='review_case' if has_disposition else a.get('action')=='propose_disposition')
   inputs={r['data']['input_id']:r for r in v['runs']};inputs.setdefault(accepted_id,None)
   first=v['comparison'][0]
   for ident,run in inputs.items():
    inp=self.rows.get(ident)
    if not inp:continue
    s=inp['data']['snapshot'];f=s['data']['fee_charges'][0];w=s['data']['wms_operations'][0];source=s['field_sources'].get('completed_qty',w['source_ref']);version={'input_id':ident,'run_id':run['id'] if run else None,'created_at':inp['created_at'],'actor':inp['created_by'],'role':c.creator_role(self.db,inp),'completed_qty':w['completed_qty'],'fee_qty':f['fee_qty'],'operation_id':w['operation_id'],'source_version':source['object_version_id'],'state':'当前采用，尚未重新稽核' if ident==accepted_id and not run else '当前采用并已运行' if ident==accepted_id else '历史输入，保留','adoption':'已进入明确的稽核输入，真实性仍为合成声明'}
    if not self.warehouse:version.update(unit_price=f['unit_price'],amount_ex_tax=f['amount_ex_tax'])
    versions.append(version)
   changes=evidence_projection.fields(self.rows,root,v,self.warehouse)
   for ref in v['current_run']['data']['result']['evidence']:
    node=self.rows.get(ref.get('object_version_id'))
    if node and (not self.warehouse or ref['field'] in QFIELDS):evidence.append({k:ref.get(k) for k in ('file','sheet','row','source_record_id','object_version_id','field','value','sha256')})
   for r in rows.values():
    if r['kind'] in ('submission','late_submission','typed_material','attachment'):
     ds=[x for x in rows.values() if x['kind'] in ('evidence_decision','typed_decision') and x['data'].get('submission_id')==r['id']];decision=sorted(ds,key=lambda x:x['created_at'])[-1] if ds else None;facts=r['data'].get('fields',r['data']);candidates.append({'id':r['id'],'kind':r['kind'],'at':r['created_at'],'actor':r['created_by'],'qty':facts.get('completed_qty'),'document':facts.get('document_ref',facts.get('filename')),'adoption':decision['data']['decision'] if decision else '未接纳的候选，不作为当前输入','reason':decision['data']['reason'] if decision else '候选材料存在不等于已核实业务事实'})
   for phase,exists,state in [('导入来源',bool(fee.get('source_ref') and self.rows[root['data']['charge_version_id']]['data'].get('import_batch_id')),'COMPLETED'),('规则稽核',True,'STALE' if v['stale_sources'] or v['pending_reaudit'] else 'COMPLETED'),('补证处理',bool(v['ticket']), 'WAITING_OTHER' if owner['required_role'] not in (self.user['role'],'NONE') else 'IN_PROGRESS'),('当前人工复核',True,'BLOCKED' if v['pending_reaudit'] else 'COMPLETED' if v['review_summary']['review_status']!='PENDING' else 'IN_PROGRESS')]:progress.append({'phase':phase,'state':state if exists else 'NOT_APPLICABLE','explanation':'仅据当前持久化记录判断，不强制经过所有分支'})
  else:
   d=root['data'];run=self.rows[d['coverage_run_id']];current=coverage.run_current(self.db,self.user,run);issue=d['explanation'];missing='；'.join(d['missing_conditions']) or '仍需核对费用同步与关联，不确定漏收或重复';ids.update(work_version_id=d['work_version_id'],operation_id=d['operation_id'],service_request_id=d['request_object_id']);dimensions.update(coverage=label(d['result_category']),review=label(d['review_status']),audit='覆盖发现没有独立收费案件，不适用费用审批')
   if not current:flags.append('覆盖来源已过期，需要新运行')
   if d['result_category'] in ('MULTIPLE_CANDIDATES','AMBIGUOUS_RELATION','DATA_SCOPE_INCOMPLETE'):flags.append(label(d['result_category']))
   evidence=d['evidence_refs'];rule_id=run['id'];accepted_id=run['data']['snapshot_hash'];candidates=[{'id':x['version_id'],'kind':'候选费用，未自动合并案件','adoption':x['relation'],'reason':'；'.join(x['reasons']) or '明确作业关系；候选存在不证明重复收费'} for x in d['candidate_charges']]
   actions.append({'kind':'module','module':'audit','record_id':root['object_id'],'label':'核对覆盖发现并保存意见','role':'FINANCE','enabled':self.user['role']=='FINANCE' and current,'why':'来源有效且由财务核实；不自动新增费用','effect':'复用覆盖意见及原待办，分类原值不变'})
   business_actions=[a for a in actions if a['enabled']]
   progress=[{'phase':'作业费用覆盖核查','state':'COMPLETED' if current else 'STALE','explanation':label(d['result_category'])}]
  packages=[];returned=False;stale_package=False;waiting_external=False
  for pid in sorted({x['data']['package_version_id'] for x in items}):
   pack=self.rows.get(pid)
   if not pack:continue
   matching=[x for x in items if x['data']['package_version_id']==pid];current=handoff.pack_current(self.db,self.user,pack);stale_package|=not current
   if self.warehouse:continue
   pv=handoff.view(self.db,self.user,pack);ownids={x['object_id'] for x in matching};receipts=[]
   for rec in pv['receipts']:
    relevant=[e for e in rec['data']['document']['items'] if e['handoff_item_id'] in ownids]
    if relevant:receipts.append({'id':rec['id'],'at':rec['created_at'],'verification':rec['data']['verification_result'],'items':relevant})
   validations=[{'id':r['id'],'reason_code':r['data']['reason_code'],'at':r['created_at'],'scope':'包级校验失败，不冒充本项已接收'} for r in pv['validations']]
   states=[{'id':r['object_id'],'status':r['data']['receipt_status'],'label':label(r['data']['receipt_status']),'reason':r['data'].get('reason_text'),'execution':r['data']['declared_execution_status']} for r in matching]
   returned|=current and any(x['status'] in ('REJECTED','RESUBMIT_REQUESTED') for x in states);waiting_external|=current and any(x['status'] in ('NOT_REPORTED','PENDING') for x in states)
   packages.append({'id':pack['id'],'object_id':pack['object_id'],'version':pack['version'],'recipient':pack['data']['recipient_identifier'],'at':pack['created_at'],'actor':pack['created_by'],'current':current,'zip_sha256':pack['data']['zip_sha256'],'export':label(pv['export_status']),'package_receipt':label(pv['receipt_status']),'items':states,'receipts':receipts,'validations':validations,'download_url':'/api/v2/handoff/packages/'+pack['id']+'/download.zip','scope_note':'仅本案件事项；包级汇总可能包含其他获准事项，不等于本案结案'})
   last_valid=max([r['at'] for r in receipts if r['verification']=='VALIDATED_SIMULATED_DECLARATION'] or [''])
   if current and any(r['at']>last_valid for r in validations):flags.append('当前有较新的回执校验拒绝，需核对原因')
  if returned:flags.append('当前交接事项被退回，需处理')
  if stale_package and not any(p['current'] for p in packages) and not self.warehouse:flags.append('当前交接依据已过期，需要重新准备；旧包保留')
  if not self.warehouse:
   dimensions['handoff']='有当前交接包' if any(p['current'] for p in packages) else '旧交接依据已过期' if packages else '尚未准备交接';dimensions['receipt']='本项存在退回' if returned else '等待模拟下游报告' if waiting_external else '查看逐项接收与执行报告' if packages else '尚未报告'
   actions.append({'kind':'handoff','label':'查看本案交接与回执' if packages else '准备本案交接','role':self.user['role'],'enabled':True,'source_id':root['object_id'],'package_id':packages[-1]['id'] if packages else None,'why':'预填来源，不自动选择业务结论或登记回执','effect':'继续使用Stage2交接工作台的原校验'})
  blocked=not actions or all(not a['enabled'] for a in actions)
  if blocked:actions.append({'kind':'explanation','label':'当前不能代办该步骤','role':owner['required_role'],'enabled':False,'why':missing if flags else '当前由'+ROLES.get(owner['required_role'],owner['required_role'])+'处理；请等待或由有权限人员交接','effect':'不会绕过权限或自动改变状态'})
  timeline=[]
  for e in self.events:
   record=rows.get(e['record_id'])
   if not record or e['object_id'] not in objects:continue
   if self.warehouse and record['kind'] not in SAFE_WAREHOUSE:continue
   parent=self.rows.get(record['parent_id']);statekeys=('status','review_status','evidence_status','disposition_status','receipt_status','input_id','run_id')
   timeline.append({'event_id':e['id'],'at':e['at'],'actor':e['actor_id'],'role':e['role'],'title':EVENT.get(e['action'],'保存'+record['kind']+'业务记录'),'action':e['action'],'reason':e['reason'],'object_id':record['object_id'],'version_id':record['id'],'version':record['version'],'before':{k:parent['data'][k] for k in statekeys if parent and k in parent['data']},'after':{k:record['data'][k] for k in statekeys if k in record['data']},'related':[link for target,relation in self.edges.get(record['id'],[]) if (link:=self.link(self.rows[target],relation))]})
  for event in timeline:
   event_changes=[key for key in event['after'] if event['before'].get(key)!=event['after'][key]]
   event['impact']='；'.join(({'status':'业务状态','review_status':'人工复核','evidence_status':'证据状态','disposition_status':'异常处理','receipt_status':'接收报告','input_id':'采用的输入版本','run_id':'采用的规则运行'}[key])+': '+label(event['before'].get(key))+' → '+label(event['after'][key]) for key in event_changes) if event_changes else '保存了该版本及责任记录；不代表收费或审批状态已改变。'
  touched=any(e['actor']==self.user['id'] and self.rows[e['version_id']]['kind'] not in ('customer','quote','request','line','work','draft','imported','import_batch') for e in timeline);latest=max([root['created_at']]+[e['at'] for e in timeline]);customer=self.heads.get(root['customer_id'])
  status=owner['stage'];done=branch!='STALE' and not tasks and not waiting_external and (root['data'].get('status') in ('DISPOSITION_CLOSED','EVIDENCE_GAP_CLOSED') or branch=='CLEAN' and status=='AUDIT_REVIEW_COMPLETE' if is_case else root['data'].get('review_status')=='SCOPED_NOTE_RECORDED')
  if self.warehouse:
   versions=[{k:v for k,v in x.items() if k not in ('unit_price','amount_ex_tax')} for x in versions];dimensions['handoff']='仅查看获分配的补证交接事项';dimensions['receipt']='；'.join(label(x['data']['receipt_status']) for x in items) or '不适用'
  result={'id':root['object_id'],'version_id':root['id'],'version':root['version'],'type':'费用稽核案件' if is_case else '作业覆盖发现','kind':root['kind'],'customer_id':root['customer_id'],'customer_name':display_name(customer) if customer else root['customer_id'],'warehouse_id':root['warehouse_id'],'ids':ids,'status':status,'status_label':label(status),'owner_role':owner['required_role'],'owner_label':ROLES.get(owner['required_role'],owner['required_role']),'owner_id':owner['assignee'],'created_at':min(x['created_at'] for x in rows.values() if x['object_id']==root['object_id']),'updated_at':latest,'issue':issue,'missing':missing,'amount':amount,'dimensions':dimensions,'flags':list(dict.fromkeys(flags)),'mine':bool(mine),'waiting_others':bool(other) or waiting_external,'recent':touched,'done':done,'stale':any('过期' in x or '变化' in x for x in flags),'next_step':actions[0]['label'] if actions else '由当前责任人核实','projection_version':VERSION,'financial_approval':'NOT_GRANTED'}
  result.update(business_branch=branch,business_next_step=business_actions[0]['label'] if business_actions else None)
  if is_case:
   result['business_issue']=('核对作业 '+op['operation_id']+' 的完工凭证' if self.warehouse else
    '费用与当前稽核输入一致' if branch=='CLEAN' else '已接纳新凭证，等待重新稽核' if branch=='RECHECK' else
    '原报价适用性待确认' if quote_block else '履约或其他来源已更新' if branch=='STALE' else findings[0]['explanation'] if findings else wf['title'])
  else:result['business_issue']=issue
  if detail:result.update(verification=verification,disposition_note=disposition_note,quote_block=quote_block)
  if is_case:result['review_executor']=root['data'].get('review_executor','HUMAN')
  if detail:result.update(actions=actions,business_actions=business_actions,assignees=assignees,submitted_evidence=submitted,workflow_note=v['workflow']['last_return_reason'] if is_case else None,disposition_basis=p['data']['basis'] if is_case and not self.warehouse and p else None,tasks=[{'id':x['record']['object_id'],'version':x['record']['version'],'stage':label(x['stage']),'owner':x['assignee'],'role':x['required_role'],'due_at':x['due_at']} for x in tasks],progress=progress+[{'phase':'外部交接','state':'STALE' if stale_package and not any(p['current'] for p in packages) else 'WAITING_OTHER' if waiting_external else 'IN_PROGRESS' if packages else 'NOT_APPLICABLE','explanation':dimensions['handoff']}],field_changes=changes,input_versions=versions,current_input_id=accepted_id,current_run_id=rule_id,evidence=evidence,candidate_materials=candidates,findings=findings,timeline=timeline,handoffs=packages,related_objects=[link for r in rows.values() if (link:=self.link(r))],history_note='仅展示持久化关联；无独立事件的历史版本可在来源中查看，历史记录暂不可关联时不虚构步骤。',context_help=self.help(root['kind'],bool(returned)))
  return result
 def help(self,kind,returned=False):
  user=self.user['role'];steps=['来源存在不等于收费授权；稽核、人工复核、交接接收与正式审批分开。']
  if user=='WAREHOUSE':steps+=['先核对任务的申请、作业编号与SKU，再提交有来源的实际数量和凭证编号。','候选材料须财务接纳，随后仍需重新稽核；不要为了通过而改数。']
  elif user=='SUPERVISOR':steps+=['先看原始/当前字段、已接纳材料、财务意见和真实处理时间线。','只能按既有权限处理规定异常或数量子问题；结案不批准收费。']
  elif kind=='coverage_finding':steps+=['检查来源范围、候选费用及完整性，保存限定意见；没有费用不填写应收金额。']
  else:steps+=['先读问题说明，再核对字段原始值、当前采用值及来源行。','材料接纳后检查输入/运行是否一致，需重稽核时不能直接结案。']
  if returned:steps+=['在本案外部交接区查看逐项拒绝原因，再进入原流程补证/核验；来源变化后重新生成版本。']
  return {'mode':'STATIC_CONTEXT_HELP_NO_MODEL','source':'现有CaseOverview、HelpCenter与Stage2交接教程的已实现操作说明','version':'workbench-help-v1','steps':steps,'full_guide_module':'help','reused_concepts':HELP_CONCEPTS}

def install(app,path):
 def begin(request):
  user=app.state.authenticate(request)['user'];db=c.connect(path);db.execute('BEGIN');return db,user
 @app.get('/api/v2/workbench')
 def listing(request:Request,q:str=Query('',max_length=120),customer:str='',warehouse:str='',owner:str='',kind:str='',status:str='',view:str='all',created_from:str='',created_to:str='',updated_from:str='',updated_to:str='',offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=50)):
  if view not in ('all','mine','waiting','attention','recent','done','stale'):c.fail('INVALID_WORKBENCH_VIEW',422)
  for value in (created_from,created_to,updated_from,updated_to):
   if value:
    try:date.fromisoformat(value)
    except ValueError:c.fail('INVALID_WORKBENCH_DATE',422)
  if created_from and created_to and created_from>created_to or updated_from and updated_to and updated_from>updated_to:c.fail('INVALID_WORKBENCH_DATE',422)
  db,user=begin(request)
  try:
   projection=Projection(db,user);items=[projection.build(r) for r in projection.roots()]
   filtered=filter_rows(projection,items,dict(q=q,customer=customer,warehouse=warehouse,owner=owner,kind=kind,status=status,view='all',created_from=created_from,created_to=created_to,updated_from=updated_from,updated_to=updated_to))
   counts={'all':len(filtered),**{name:sum(bool(r[field]) for r in filtered) for name,field in [('mine','mine'),('waiting','waiting_others'),('attention','flags'),('recent','recent'),('done','done'),('stale','stale')]}}
   choices=filtered;filtered=[r for r in filtered if view=='all' or bool(r[{'mine':'mine','waiting':'waiting_others','attention':'flags','recent':'recent','done':'done','stale':'stale'}[view]])];filtered.sort(key=lambda r:(r['updated_at'],r['id']),reverse=True)
   owner_options=sorted({(r['owner_id'],r['owner_label']) for r in items if r['owner_id']})
   return {'items':filtered[offset:offset+limit],'total':len(filtered),'counts':counts,'offset':offset,'limit':limit,'role':user['role'],'role_label':ROLES[user['role']],'projection_version':VERSION,'filters':{'customers':sorted({(r['customer_id'],r['customer_name']) for r in items}),'warehouses':sorted({r['warehouse_id'] for r in items}),'owners':sorted({r['owner_id'] for r in choices if r['owner_id']}),'owner_options':[{'id':ident,'role_label':role} for ident,role in owner_options],'statuses':sorted({r['status'] for r in choices}),'status_labels':{r['status']:r['status_label'] for r in choices}},'notice':'各分类可交叉，按案件根计数，不能把卡片相加；等待下游不是实际已接收。','full_business_acceptance':'NOT_RUN'}
  finally:db.close()
 @app.get('/api/v2/workbench/{ident}')
 def detail(ident:str,request:Request):
  db,user=begin(request)
  try:projection=Projection(db,user);return projection.build(projection.root(ident),True)
  finally:db.close()
 @app.get('/api/v2/workbench/{ident}/sources/{version}')
 def source(ident:str,version:str,request:Request):
  db,user=begin(request)
  try:
   projection=Projection(db,user);root=projection.root(ident);nodes,_=projection.linked(root);record=nodes.get(version)
   if not record or not c.permitted(db,user,record) or projection.warehouse and record['kind'] not in SAFE_WAREHOUSE:c.fail('NOT_FOUND',404)
   values=record['data'].get('fields',record['data']);allowed=QFIELDS|{'assignee','work_id','request_object_id','question','category','base_input_id'}
   return {'record':projection.link(record),'fields':{k:v for k,v in values.items() if not isinstance(v,(dict,list)) and (not projection.warehouse or k in allowed)},'location':record['data'].get('legacy_source_ref') or {'file':record['id']+'.json','sheet':record['kind'],'row':1,'sha256':record['sha256']},'notice':'仅本案件内获准字段；存在凭证不等于业务已授权。'}
  finally:db.close()
