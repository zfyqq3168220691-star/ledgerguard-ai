type Finding={code:string}
type CaseSummaryInput={
 business_branch?:string
 business_issue?:string
 done:boolean
 status:string
 status_label:string
 owner_role:string
 verification?:{result:string}
 quote_block?:{policy_needed:boolean}
 findings:Finding[]
}

const findingNames:Record<string,string>={
 R_AMOUNT:'金额差异',R_RATE:'单价差异',R_QTY:'数量差异',R_STATUS_BLOCKED:'业务状态不符',
 R_SOURCE_CONFLICT:'来源冲突',R_MISSING_EVIDENCE:'缺少凭证',R_DUPLICATE_EVENT:'疑似重复关联',R_UNIT_CURRENCY:'单位或币种不符',
}

export function auditSummary(record:Partial<CaseSummaryInput>,warehouse:boolean){
 if(record.quote_block)return record.quote_block.policy_needed?'报价适用性待确认':'报价版本待核对'
 if(record.business_branch==='RECHECK')return '新凭证待重新稽核'
 if(record.business_branch==='STALE')return '来源有更新，待重新核对'
 if(record.done&&record.status==='CLOSED')return record.verification?.result==='VERIFIED_NO_RULE_ISSUE'?'费用差异已核验并结案':'案件已结案'
 if(warehouse)return record.owner_role==='WAREHOUSE'?'需核对完工凭证':record.status_label||'待核对履约记录'
 if(record.verification?.result==='UNRESOLVED')return '更正后仍有差异'
 if(record.business_branch==='CLEAN')return '本次稽核未发现异常'
 if(record.business_branch==='SUPPLEMENT')return '完工凭证待补充'
 if(record.business_branch==='EXCLUDED')return '费用已排除'
 const names=[...new Set((record.findings||[]).map(finding=>findingNames[finding.code]).filter(Boolean))]
 if(names.length)return names.length===1?names[0]:`发现${names.length}类问题（${names.slice(0,2).join('、')}${names.length>2?'等':''}）`
 return record.business_issue||record.status_label||'待核对稽核结果'
}
