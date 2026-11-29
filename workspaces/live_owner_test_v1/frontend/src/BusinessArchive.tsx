import type {ReactNode} from 'react'
import './archive.css'

type RecordData=Record<string,any>
export const archiveKinds={customers:'customer',contracts:'quote',requests:'request',work:'work'} as const
export type ArchiveKind=typeof archiveKinds[keyof typeof archiveKinds]
export const archiveTitles:Record<ArchiveKind,string>={customer:'客户档案',quote:'合同报价',request:'服务申请',work:'仓库履约'}
const listTitles:Record<ArchiveKind,string>={customer:'客户列表',quote:'合同列表',request:'申请列表',work:'履约记录'}
export const archiveFilters:Record<ArchiveKind,[string,string][]> = {
 customer:[['ACTIVE','启用'],['DISABLED','已停用']],
 quote:[['DRAFT','草稿 / 待确认'],['ACTIVE','已启用'],['DISABLED','已停用']],
 request:[['DRAFT','草稿'],['SUBMITTED','待主管确认'],['CONFIRMED','待登记履约'],['IN_PROGRESS','履约中'],['COMPLETED','已登记完工']],
 work:[['PROCESSING','作业中'],['DONE','已登记完工']],
}
const pendingStates=new Set(['DRAFT','SUBMITTED','CONFIRMED'])
const archiveButton=(text:string,onClick:()=>void)=> <button className="lg-archive-link" type="button" onClick={onClick}>{text}</button>

export function ArchiveBadge({tone='muted',children}:{tone?:'good'|'pending'|'muted',children:ReactNode}){
 return <span className={'lg-archive-status '+tone}>{children}</span>
}

export function QuoteSelection({record,summary}:{record:RecordData,summary?:RecordData}){
 const state=summary?.state
 if(state==='APPLICABLE')return <><strong>V{record.version}</strong> <ArchiveBadge tone="good">适用中</ArchiveBadge></>
 if(state==='EXISTING_ONLY')return <><strong>V{summary?.previous_active_version}</strong> <ArchiveBadge tone="pending">仅限既有业务</ArchiveBadge></>
 const labels:Record<string,string>={UPCOMING:'尚未生效',EXPIRED:'已过有效期',DRAFT:'待启用',DISABLED:'已停用',NEEDS_POLICY:'待确认历史适用性',BLOCKED:'当前不可用',HISTORY:'查看当前版本'}
 return <ArchiveBadge tone={state==='NEEDS_POLICY'?'pending':'muted'}>{labels[state]||'待核对'}</ArchiveBadge>
}

export function QuoteVersionSummary({record,summary,history}:{record:RecordData,summary?:RecordData,history:RecordData[]}){
 const previous=history.find(r=>r.id===summary?.previous_active_id)
 const pending=summary?.pending_version
 const applicable=summary?.state==='APPLICABLE'?record:summary?.state==='EXISTING_ONLY'?previous:null
 return <>
  <div className="lg-archive-quote-summary">
   <div><small>当前适用报价{summary?.day?' · '+summary.day:''}</small>
    <QuoteSelection record={record} summary={summary}/>
    {applicable&&<small>{archivePrice(applicable.data.unit_price)} USD/件 · {dateRange(applicable)}</small>}
   </div>
   <div><small>待确认版本</small>
    {pending?<><strong>V{pending}</strong> <ArchiveBadge tone="pending">草稿</ArchiveBadge><small>草稿有效期 {dateRange(record)}</small></>:<span>无</span>}
   </div>
  </div>
  {pending&&previous&&<details className="lg-archive-compare">
   <summary>对比 V{previous.version} 与 V{pending}</summary>
   <div className="table-scroll"><table aria-label="报价版本差异">
    <thead><tr><th scope="col">对比项</th><th scope="col">V{previous.version}</th><th scope="col">V{pending}（草稿）</th></tr></thead>
    <tbody>
     <tr><th scope="row">贴标费率</th><td>{archivePrice(previous.data.unit_price)} USD/件</td><td>{archivePrice(record.data.unit_price)} USD/件</td></tr>
     <tr><th scope="row">版本有效期</th><td>{dateRange(previous)}</td><td>{dateRange(record)}</td></tr>
    </tbody>
   </table></div>
  </details>}
 </>
}

const quantity=(value:unknown)=>value===null||value===undefined?'未登记':String(value)+' 件'
export const archivePrice=(value:string)=>value.startsWith('.')?'0'+value:value
const dateRange=(r:RecordData)=>[r.data.valid_from,r.data.valid_to].filter(Boolean).join(' 至 ')
const formatTime=(value?:string)=>{
 if(!value)return '未登记'
 const parsed=new Date(value)
 return Number.isNaN(parsed.getTime())?value:parsed.toISOString().slice(0,16).replace('T',' ')+' UTC'
}
const workEvidence=(r:RecordData)=>['SIMULATED_ACCEPTED','SIMULATED_ATTESTED'].includes(r.data.quantity_validation)?'数量凭证已核对':'数量凭证待核对'
const customer=(r:RecordData,a?:RecordData)=>a?.customer_name||r.customer_id
const recordName=(r:RecordData)=>r.display_name||r.data.name||r.data.operation_id||r.data.sho_id||r.object_id

function RecordStatus({kind,status}:{kind:ArchiveKind,status:string}){
 const label=archiveFilters[kind].find(([key])=>key===status)?.[1]||status
 const tone=pendingStates.has(status)?'pending':['ACTIVE','COMPLETED','DONE'].includes(status)?'good':'muted'
 return <ArchiveBadge tone={tone}>{label}</ArchiveBadge>
}

type ArchiveNavigation={
 onRecord:(id:string)=>void
 onGo:(kind:'customers'|'contracts'|'requests'|'work',id:string)=>void
 onCustomerQuotes:(id:string)=>void
}

export function ArchiveList({kind,items,total,actions,onRecord,onGo,onCustomerQuotes,compact=false}:ArchiveNavigation&{
 kind:ArchiveKind
 items:RecordData[]
 total:number
 actions:(record:RecordData)=>ReactNode
 compact?:boolean
}){
 const columns:Record<ArchiveKind,string[]> = {
  customer:['客户','关联仓库','状态','下一步'],
  quote:[compact?'合同报价':'合同报价编号',...(compact?[]:['客户 / 仓库']),'当前适用报价','待确认版本',...(compact?[]:['操作'])],
  request:['服务申请','客户 / 仓库','SKU / 计费日','申请 / 实际完成','申请状态','下一步'],
  work:['作业编号','客户 / 仓库','申请 / 实际完成','履约状态 / 凭证','下一步'],
 }
 return <section className="lg-archive-list" data-testid={'list-'+kind}>
  <div className="lg-archive-section-heading"><h2>{compact?'合同与报价':listTitles[kind]}</h2><small>共 {total} 条</small></div>
  {items.length===0?<p className="lg-archive-empty">当前范围内没有符合条件的记录。</p>:<div className="table-scroll"><table>
   <thead><tr>{columns[kind].map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead>
   <tbody>{items.map(r=>{
    const a=r.archive, billing=r.billing
    return <tr key={r.id} data-object-id={r.object_id}>
     <td>{archiveButton(recordName(r),()=>onRecord(r.object_id))}{kind==='customer'?<small>{r.object_id}</small>:<small>V{r.version}</small>}</td>
     {kind==='customer'?<>
      <td>{r.warehouse_id}</td><td><RecordStatus kind={kind} status={r.data.status}/></td>
      <td>{archiveButton('查看合同报价',()=>onCustomerQuotes(r.object_id))}{actions(r)}</td>
     </>:kind==='quote'?<>
      {!compact&&<td>{customer(r,a)}<small>{r.warehouse_id}</small></td>}
      <td><QuoteSelection record={r} summary={a?.quotation}/>{r.data.status==='ACTIVE'&&<small>{archivePrice(r.data.unit_price)} USD/件 · {dateRange(r)}</small>}</td>
      <td>{a?.quotation?.pending_version?<><strong>V{a.quotation.pending_version}</strong> <ArchiveBadge tone="pending">草稿</ArchiveBadge><small>{dateRange(r)}</small></>:<span className="lg-archive-muted">无</span>}</td>
      {!compact&&<td>{actions(r)}</td>}
     </>:<>
      <td>{customer(r,a)}<small>{r.warehouse_id}</small></td>
      {kind==='request'?<><td>{r.data.sku}<small>{r.data.service_day}</small></td><td><strong>{quantity(r.data.requested_qty)}</strong><small>实际完成 {quantity(billing?.recorded_completed_qty)}</small></td></>:
       <td><strong>{quantity(a?.requested_qty)}</strong><small>实际完成 {quantity(r.data.completed_qty)}</small></td>}
      <td><RecordStatus kind={kind} status={r.data.status}/>{kind==='work'&&<small>{r.data.evidence_ref||'未登记凭证'}</small>}</td>
      <td>
       {kind==='request'&&billing?.work_id&&archiveButton('查看履约记录',()=>onGo('work',billing.work_id))}
       {kind==='work'&&a?.request_id&&archiveButton('查看服务申请',()=>onGo('requests',a.request_id))}
       {actions(r)}
      </td>
     </>}
    </tr>
   })}</tbody>
  </table></div>}
 </section>
}

export function ArchiveHeader({view,kind,role,onBack,onGo,onCustomerQuotes,children}:{
 view:RecordData
 kind:ArchiveKind
 role:string
 onBack:()=>void
 onGo:ArchiveNavigation['onGo']
 onCustomerQuotes:ArchiveNavigation['onCustomerQuotes']
 children?:ReactNode
}){
 const r=view.record, a=view.archive, billing=a?.billing
 const sections:Record<ArchiveKind,[string,ReactNode][]> = {
  customer:[['客户编号',r.object_id],['归属组织',r.organization_id],['关联仓库',r.warehouse_id]],
  quote:[['报价编号',r.object_id],['所属客户',archiveButton(customer(r,a),()=>onGo('customers',r.customer_id))],['关联仓库',r.warehouse_id]],
  request:[['所属客户',customer(r,a)],['关联仓库',r.warehouse_id],['SKU',r.data.sku],['计费日',r.data.service_day]],
  work:[['所属客户',customer(r,a)],['关联仓库',r.warehouse_id],['SKU',r.data.sku],['关联申请',a?.request_id?archiveButton(a.request_id,()=>onGo('requests',a.request_id)):'未找到关联申请']],
 }
 return <>
  <div className="lg-archive-breadcrumb">{archiveButton(archiveTitles[kind],onBack)}<span aria-hidden="true"> / </span><span>详情</span></div>
  <section className="lg-archive-header" aria-label={archiveTitles[kind]+'详情'}>
   <div className="lg-archive-title">
    <div><h2>{kind==='quote'&&r.data.policy==='SIMULATED_FIXED_PC'?'贴标服务报价':recordName(r)}</h2><RecordStatus kind={kind} status={r.data.status}/><small>V{r.version}</small></div>
    <div className="lg-archive-actions">
     {kind==='customer'&&<button onClick={()=>onCustomerQuotes(r.object_id)}>查看合同报价</button>}
     {kind==='request'&&billing?.work_id&&archiveButton('查看履约记录',()=>onGo('work',billing.work_id))}
     {kind==='work'&&a?.request_id&&archiveButton('查看服务申请',()=>onGo('requests',a.request_id))}
     {children}
    </div>
   </div>
   <dl className="lg-archive-facts">{sections[kind].map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
  </section>
  {kind==='request'&&<section className="lg-archive-list" aria-labelledby="lg-request-fulfillment">
   <div className="lg-archive-section-heading"><h3 id="lg-request-fulfillment">{role==='WAREHOUSE'?'履约数量':'履约与计费条件'}</h3></div>
   <dl className="lg-archive-facts lg-archive-facts-inset">
    <div><dt>申请数量</dt><dd>{quantity(r.data.requested_qty)}</dd></div>
    <div><dt>实际完成</dt><dd>{quantity(billing?.recorded_completed_qty)}</dd></div>
    {role!=='WAREHOUSE'&&billing&&<div><dt>计费条件</dt><dd><ArchiveBadge tone={billing.allowed?'good':'pending'}>{!billing.allowed?'需核验':billing.existing_draft_id?'已有候选费用':'可生成候选费用'}</ArchiveBadge></dd></div>}
   </dl>
   {role!=='WAREHOUSE'&&billing?.summary&&<p className="lg-archive-summary-note">{billing.summary}</p>}
  </section>}
  {kind==='work'&&<section className="lg-archive-list" aria-labelledby="lg-work-evidence">
   <div className="lg-archive-section-heading"><h3 id="lg-work-evidence">完工数量与凭证</h3></div>
   <dl className="lg-archive-facts lg-archive-facts-inset">
    <div><dt>申请数量</dt><dd>{quantity(a?.requested_qty)}</dd></div>
    <div><dt>实际完成</dt><dd>{quantity(r.data.completed_qty)}</dd></div>
    <div><dt>完成时间</dt><dd>{formatTime(r.data.completed_at)}</dd></div>
    <div><dt>完工凭证</dt><dd>{r.data.evidence_ref||'未登记'}</dd><small>{workEvidence(r)}</small></div>
   </dl>
  </section>}
 </>
}
