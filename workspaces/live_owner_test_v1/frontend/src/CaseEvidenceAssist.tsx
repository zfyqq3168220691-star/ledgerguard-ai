import {useEffect,useRef,useState} from 'react'
import {modelAvailability,modelError} from './modelErrors'
import {auditSummary} from './caseAuditSummary'
import FinanceEvidenceReview from './FinanceEvidenceReview'

type RecordData=Record<string,any>
type Props={
 caseView:RecordData
 role:string
 api:(path:string,body?:RecordData)=>Promise<RecordData>
 onClose:()=>void
 onEvidence:()=>void
 onNext:(action:RecordData)=>void
 nextUnavailable:(action:RecordData)=>string
}

export default function CaseEvidenceAssist({caseView,role,api,onClose,onEvidence,onNext,nextUnavailable}:Props){
 const dialog=useRef<HTMLDialogElement>(null)
 const [status,setStatus]=useState<RecordData|null>(null)
 const [thread,setThread]=useState<RecordData|null>(null)
 const [answer,setAnswer]=useState<RecordData|null>(null)
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)
 const [citation,setCitation]=useState<RecordData[]|null>(null)
 const [source,setSource]=useState<RecordData|null>(null)
 const [sourceError,setSourceError]=useState('')
 const [loadingSource,setLoadingSource]=useState(false)

 const warehouse=role==='WAREHOUSE'
 const financeReview=role==='FINANCE'&&caseView.business_actions.some((a:RecordData)=>a.action==='decide_evidence'&&a.enabled)
 const title=(warehouse?caseView.ids.operation_id:caseView.ids.charge_id)||caseView.id
 const input=caseView.input_versions.find((item:RecordData)=>item.input_id===caseView.current_input_id)
 const sourceRecord=caseView.related_objects.find((item:RecordData)=>item.id===input?.source_version)
 const next=caseView.business_actions.find((action:RecordData)=>action.enabled)
 const nextBlocked=next?nextUnavailable(next):''
 const quote=warehouse?null:caseView.quote_block
 const findings:RecordData[]=caseView.findings
 const isHistorical=caseView.done||caseView.business_branch==='STALE'||caseView.business_branch==='RECHECK'
 const unavailable=status?.offline_business_queries?'':modelAvailability(status?.service_state)
 const ready=!unavailable
 const businessFacts:RecordData[]=answer?.business?.facts||[]
 const citedFacts=businessFacts.filter(fact=>answer?.selected_fact_ids?.includes(fact.fact_id)??true)
 const readableFacts=citedFacts.filter(fact=>fact.value===null||typeof fact.value!=='object')

 useEffect(()=>{
  const element=dialog.current
  element?.showModal()
  let active=true
  api('/rag/status').then(value=>{if(active)setStatus(value)}).catch(()=>{if(active)setStatus({service_state:'STATUS_UNAVAILABLE'})})
  return()=>{active=false;if(element?.open)element.close()}
 },[])

 async function ask(){
  if(busy||!ready)return
  setBusy(true);setError('');setAnswer(null);setCitation(null)
  try{
   const fresh=await api('/workbench/'+encodeURIComponent(caseView.id))
   if(fresh.version_id!==caseView.version_id||fresh.current_input_id!==caseView.current_input_id||fresh.current_run_id!==caseView.current_run_id||fresh.status!==caseView.status||fresh.stale!==caseView.stale){
    setError('案件依据已更新。请关闭侧栏并刷新案件后再核对。')
    return
   }
   const conversation=thread||await api('/rag/threads',{})
   setThread(conversation)
   const question=quote?`${caseView.id} 的适用报价及关联版本是什么？`:warehouse?`${caseView.id} 当前需要补交什么材料？`:`${caseView.id} 当前证据缺口和下一步是什么？`
   const result=await api('/rag/ask',{question,thread_id:conversation.id,expected_version:conversation.version,turn_id:crypto.randomUUID()})
   setThread(result.thread)
   setAnswer(result.answer)
  }catch(e){setError(modelError(e,'暂时无法生成建议，仍可查看本案证据。'))}
  finally{setBusy(false)}
 }

 async function readCitation(source:RecordData){
  setError('');setCitation(null)
  try{setCitation((await api(source.source_url.replace('/api/v2',''))).chunks)}
  catch{setError('该知识来源当前无法打开。')}
 }

 async function readSource(version:string){
  setSourceError('');setLoadingSource(true)
  try{setSource(await api(`/workbench/${encodeURIComponent(caseView.id)}/sources/${encodeURIComponent(version)}`))}
  catch{setSourceError('当前无法读取该版本的原始记录。')}
  finally{setLoadingSource(false)}
 }

 return <dialog ref={dialog} className="case-assist" aria-labelledby="case-assist-title" onCancel={event=>{event.preventDefault();onClose()}}>
  <header><div><h2 id="case-assist-title">核对证据</h2><p>{title} · {caseView.customer_name}</p></div><button type="button" className="link" autoFocus onClick={onClose}>关闭侧栏</button></header>
  <div className="case-assist-body">
   {financeReview&&<FinanceEvidenceReview caseView={caseView} api={api} status={status} onNext={onNext} blocked={nextUnavailable}/>}
   {!financeReview&&<section aria-label="核对结论" className="case-review-result">
    <h3>{auditSummary(caseView,warehouse)}</h3>
    {quote&&<p>业务日期 {quote.business_day}，绑定报价 V{quote.bound_version}{quote.current_version!=null?`，当前报价 V${quote.current_version}`:''}{quote.current_status==='DRAFT'?'（草稿）':''}。</p>}
    {warehouse&&caseView.workflow_note&&<p>{caseView.workflow_note}</p>}
   </section>}
   <section aria-label="当前依据"><h3>当前依据</h3>
    {input&&<dl><div><dt>采用的完工数量</dt><dd>{input.completed_qty==null?'待补充':`${input.completed_qty} 件`}</dd></div>{!warehouse&&caseView.amount&&<div><dt>原费用</dt><dd>{caseView.amount.original} {caseView.amount.currency}</dd></div>}{sourceRecord&&<div><dt>证据版本</dt><dd><button type="button" className="link" disabled={loadingSource} onClick={()=>source?setSource(null):void readSource(sourceRecord.id)}>{source?'收起原始来源':`查看原始来源 V${sourceRecord.version}`}</button></dd></div>}</dl>}
    {sourceError&&<p role="alert">{sourceError}</p>}
    {source&&<div aria-label="原始来源" aria-live="polite"><p>{source.location.file} / {source.location.sheet} / 第 {source.location.row} 行</p><dl>{Object.entries(source.fields).map(([key,value])=><div key={key}><dt>{({completed_qty:'完工数量',operation_id:'作业编号',document_ref:'凭证编号',completed_at:'完工时间'} as Record<string,string>)[key]||key}</dt><dd>{value==null?'未提供':String(value)}</dd></div>)}</dl></div>}
    <button type="button" className="link" onClick={onEvidence}>查看本案证据与版本</button>
   </section>
   {!financeReview&&<section aria-label="后续处理"><h3>下一步</h3><p>{caseView.status_label}{caseView.owner_id?` · ${caseView.owner_label} ${caseView.owner_id}`:''}</p>{next&&<button type="button" disabled={!!nextBlocked} onClick={()=>onNext(next)}>{next.label}</button>}{nextBlocked&&<small role="status">{nextBlocked}</small>}</section>}
   {findings.length>0&&<details className="case-review-details"><summary>{isHistorical?'历史规则明细':'规则明细'}（{findings.length}）</summary><ul>{findings.map((finding,index)=><li key={finding.code+index}>{finding.explanation}{!warehouse&&finding.expected!=null&&finding.actual!=null&&<small>预期 {finding.expected} · 原记录 {finding.actual}</small>}</li>)}</ul></details>}
   {!financeReview&&!status?.offline_business_queries&&<section aria-label="AI核对建议"><h3>进一步核对</h3>
    <button type="button" disabled={busy||!ready} onClick={ask}>{busy?'正在核对…':'获取 AI 核对建议'}</button>{unavailable&&<small role="status">{unavailable}</small>}
    {error&&<p role="alert" className="error">{error}</p>}
    {answer&&<div aria-live="polite">
     {businessFacts.length===0?<p>{answer.answer}</p>:<>
      <p>已读取本次核对的依据。</p>
      {readableFacts.length>0&&<details><summary>证据明细（{readableFacts.length}）</summary><dl>{readableFacts.map(fact=><div key={fact.fact_id}><dt>{fact.label}</dt><dd>{fact.value==null?'未提供':String(fact.value)}<small>{fact.record_id} · V{fact.version} · {fact.version_id}</small></dd></div>)}</dl></details>}
      {readableFacts.length<citedFacts.length&&<button type="button" className="link" onClick={onEvidence}>打开本案完整依据</button>}
     </>}
     {(answer.citations||[]).map((item:RecordData)=><button type="button" className="link" key={item.chunk_id} onClick={()=>void readCitation(item)}>{item.document_title} · {item.section_title}</button>)}
    </div>}
    {citation?.map(item=><article key={item.chunk_id}><h4>{item.title} · {item.version}</h4><p>{item.content}</p></article>)}
   </section>}
  </div>
 </dialog>
}
