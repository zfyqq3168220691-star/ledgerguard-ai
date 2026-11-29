import type {ReactNode} from 'react'
import './finance-views.css'

type R=Record<string,any>
export type FinanceListKind='draft'|'imported'|'case'|'billing_period'

const headings:Record<FinanceListKind,string>={draft:'系统生成费用',imported:'外部导入费用',case:'稽核记录列表',billing_period:'选择账期'}
const columns:Record<FinanceListKind,string[]>={
 draft:['费用编号','客户 / 仓库','计费日期','原金额','费用状态','操作'],
 imported:['费用编号','客户 / 仓库','计费日期','原金额','费用状态','操作'],
 case:['费用编号','客户 / 仓库','规则结果','结论有效性','人工复核','操作'],
 billing_period:['账期','客户 / 仓库','准备状态','阻断事项','操作'],
}
const updatedStatus:Record<string,string>={
 BLOCKED:'有阻断',READY_FOR_INTERNAL_REVIEW_PACK:'可准备',NO_ISSUE_FOUND:'未发现异常',MISMATCH:'发现差异',
 INSUFFICIENT_EVIDENCE:'证据不足',NOT_ELIGIBLE:'不适用',AUDIT_REVIEW:'待财务复核',
}

export function FinanceList({kind,records,total,customers,pretty,onOpen,actions}:{
 kind:FinanceListKind;records:R[];total:number;customers:R[];pretty:(value:any)=>string
 onOpen:(record:R)=>void;actions:(record:R)=>ReactNode
}){
 const isPeriod=kind==='billing_period'
 const isAudit=kind==='case'
 const label=(value:any)=>updatedStatus[value]||pretty(value)
 const customerNames=new Map(customers.map(customer=>[customer.object_id,customer.display_name||customer.data.name]))

 return <section className="finance-list" data-testid={'list-'+kind}>
  <div className="finance-view-heading"><h2>{headings[kind]}</h2><small>共 {total} 条</small></div>
  {records.length===0?<div className="finance-empty"><p>{isPeriod?'当前范围内没有账期。':'当前范围内没有符合条件的记录。'}</p></div>:<div className="table-scroll"><table aria-label={headings[kind]}>
   <thead><tr>{columns[kind].map(column=><th scope="col" key={column}>{column}</th>)}</tr></thead>
   <tbody>{records.map(record=>{
    const data=record.data,prep=record.preparation,effective=record.effective
    const rowTitle=isPeriod?`${data.period_start} 至 ${data.period_end}`:data.charge_id||record.object_id
    const scope=<td>{customerNames.get(record.customer_id)||record.customer_id}<small>{record.warehouse_id}</small></td>
    return <tr key={record.id} data-object-id={record.object_id}>
     <td><button type="button" className="link" onClick={()=>onOpen(record)}>{rowTitle}</button></td>{scope}
     {isPeriod?<><td><strong>{prep?.prepared_effective?'资料已准备':label(prep?.status||data.status)}</strong>{data.status==='PREPARED_INTERNAL_ONLY'&&!prep?.prepared_effective&&<small>原准备确认已失效</small>}</td><td>{prep?`${prep.blocker_count} 项`:'待检查'}</td><td><button type="button" className="link" onClick={()=>onOpen(record)}>查看准备情况</button></td></>:
      isAudit?<><td>{label(effective?.audit_result||data.status)}</td><td>{effective?.stale?'来源变更，待重新核对':effective?.pending_reaudit?'新凭证待重新稽核':effective?'当前依据有效':'待检查'}</td><td>{label(effective?.review_status||'未登记')}</td><td><button type="button" className="link" onClick={()=>onOpen(record)}>打开案件</button></td></>:
      <><td>{data.charge_date||'未登记'}</td><td className="finance-amount">{data.amount_ex_tax??'—'} {data.currency||''}</td><td>{label(data.status)}</td><td>{actions(record)}</td></>}
    </tr>
   })}</tbody>
  </table></div>}
 </section>
}
