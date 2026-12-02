"""User-facing role outcomes derived from recorded checks, without changing decisions."""

FAILURES={
 'INVALID_ROLE_SOURCE_CITATION':'AI 返回的来源引用未通过校验，尚未形成有效调查结论。',
 'ROLE_SOURCE_INCOMPLETE':'本次调查未读齐必要来源，尚未完成审批核查。',
 'INVALID_ROLE_KNOWLEDGE_CITATION':'AI 引用的业务条款未通过校验，尚未形成有效调查结论。',
 'INVALID_ROLE_REASON':'AI 返回的调查意见格式不合格，尚未形成有效调查结论。',
 'PLANNING_BUDGET_REACHED':'本次调查在限定轮次内未完成，需要继续调查。',
 'ROLE_SOURCE_FORBIDDEN':'AI 尝试查询本任务以外的来源，系统已阻止该请求。',
 'INVALID_ROLE_CONCLUSION':'AI 提出的操作超出当前岗位授权，系统未执行。',
 'ROLE_ACTION_FORBIDDEN':'AI 返回了不受支持的操作，系统未执行。',
 'MODEL_NOT_CONNECTED':'模型连接不可用，本次调查未完成。',
 'INPUT_LIMIT':'本次调查资料超过单次处理上限，未取得完整调查结论。',
 'TIMEOUT':'模型响应超时，本次调查未完成。',
}
BLOCKERS={'CURRENT':'业务来源或稽核版本已更新，需要先核对当前依据。','FINANCE_REVIEW':'缺少与当前稽核版本一致的财务复核意见。','NO_RULE_ISSUE':'当前稽核仍有未解决的规则异常。','PROPOSAL_BOUND':'处理建议与当前稽核依据不一致。','RATE_VALID':'报价字段、适用期或重叠报价检查未通过。','QUOTE_APPLICABLE':'申请日期对应的报价或当前适用版本尚未确认。','REQUEST_QUANTITY':'申请数量校验未通过。','PERIOD_READY':'账期资料尚不齐全，仍有未决事项。','HUMAN_DECISION':'当前事项需要主管判断具体处理条件。'}


def outcome(role,report):
 status=report.get('model_status')
 if status and status!='SUCCESS':return {'category':'INVESTIGATION_FAILED','title':'调查未完成','reason':FAILURES.get(status,'本次 AI 调查未通过完整性或结果校验，尚未形成有效结论。'),'next_step':'重新调查','retryable':status not in ('ROLE_SOURCE_FORBIDDEN','INVALID_ROLE_CONCLUSION','SENSITIVE_CONTEXT_REJECTED')}
 if report.get('automatic_result'):return {'category':'COMPLETED','title':'本阶段已完成','reason':report['automatic_result']['summary'],'next_step':'查看结果','retryable':False}
 if role=='WAREHOUSE' and report.get('human_input_required'):
  names={'completed_qty':'实际完成数量','document_ref':'凭证编号'}
  missing=report.get('assessment',{}).get('missing_fields',[])
  return {'category':'NEEDS_INFORMATION','title':'待补充现场事实','reason':'已有履约资料缺少'+ '、'.join(names.get(k,k) for k in missing)+'，需由现场人员补充后提交。','next_step':'补充并提交','retryable':False}
 if role=='SUPERVISOR':
  if report.get('resolution')=='MANUAL':return {'category':'BUSINESS_EXCEPTION','title':'需人工判断','reason':report.get('draft_reason') or '调查发现需主管判断的例外，请核对相关依据。','next_step':'核对例外','retryable':False}
  checks=report.get('assessment',{}).get('checks',[]);failed=[BLOCKERS.get(x['id'],x['detail']) for x in checks if not x['ok']]
  if failed:return {'category':'BUSINESS_EXCEPTION','title':'审批条件未齐','reason':'；'.join(failed),'next_step':'核对阻断项','retryable':False}
  sources=report.get('sources',{});item=sources.get('current_item',{});versions=sources.get('version_comparison',{});kind=item.get('kind')
  reason={'quote':'报价字段、适用期和重叠检查已通过；是否启用该报价，须由主管签批。','request':'申请数量和适用报价已核对；是否确认该服务申请，须由主管签批。','billing_period':'账期资料已核查；是否登记账期准备结果，须由主管签批。'}.get(kind)
  if not reason:
   proposal=versions.get('proposal') if isinstance(versions,dict) else None
   if proposal:
    treatment={'EXTERNAL_CORRECTION':'外部更正','DISMISS':'驳回异常','HOLD':'暂缓处理','TRANSFER':'转交处理'}.get(proposal.get('treatment'),'异常处理')
    reason='财务建议'+treatment+'，当前版本核查已通过；是否批准该处理建议，须由主管签批。'
    amount=next((f for f in item.get('findings',[]) if f.get('code')=='R_AMOUNT'),None)
    if amount:reason=f"费用金额 {amount['actual']} USD，按当前依据应计 {amount['expected']} USD。"+reason
   else:reason='财务复核和当前依据已核对；是否完成本事项结案，须由主管签批。'
  return {'category':'READY_FOR_APPROVAL','title':'待主管签批','reason':reason,'next_step':'去审批','retryable':False}
 return {'category':'BUSINESS_EXCEPTION','title':'需人工核实','reason':report.get('draft_reason') or report.get('summary') or '请核对当前事项的业务依据。','next_step':'查看事项','retryable':False}
