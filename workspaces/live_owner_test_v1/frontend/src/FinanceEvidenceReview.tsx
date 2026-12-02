import {useEffect,useState} from 'react'
import {modelAvailability} from './modelErrors'

type R=Record<string,any>
export default function FinanceEvidenceReview({caseView,api,status,onNext,blocked}:{caseView:R,api:(path:string,body?:R)=>Promise<R>,status:R|null,onNext:(action:R)=>void,blocked:(action:R)=>string}){
 const [report,setReport]=useState<R|null>(null)
 const [error,setError]=useState('')
 const [loading,setLoading]=useState(true)
 const [busy,setBusy]=useState(false)
 const [reason,setReason]=useState('')
 const [decision,setDecision]=useState('')
 const [verified,setVerified]=useState(false)
 const action=caseView.business_actions.find((a:R)=>a.action==='decide_evidence'&&a.enabled)
 const path='/workbench/'+encodeURIComponent(caseView.id)+'/evidence-review'
 function useReport(value:R){setReport(value);setReason(value.draft_reason);setDecision(value.suggested_decision);setVerified(false)}
 useEffect(()=>{
  let active=true
  api(path).then(value=>{if(active)useReport(value)}).catch(()=>{if(active)setError('材料或权限已更新，请刷新案件后重新核对。')}).finally(()=>{if(active)setLoading(false)})
  return()=>{active=false}
 },[caseView.version_id])
 async function analyze(){
  if(!report||busy)return
  setBusy(true);setError('')
  try{useReport(await api(path+'/analyze',{review_basis_id:report.review_basis_id}))}
  catch{setError('本次分析未完成，或材料已更新。请刷新案件后重试。');setReport(null)}
  finally{setBusy(false)}
 }
 async function adopt(){
  if(!report||!action||busy)return
  setBusy(true);setError('')
  try{
   const current=await api(path)
   if(current.review_basis_id!==report.review_basis_id)throw new Error('STALE')
   onNext({...action,prefill:{submission_id:report.submission_id,decision,review_basis_id:report.review_basis_id},draft_reason:reason.trim()})
  }catch{setError('审核依据已变化，请刷新案件后重新核对。');setReport(null)}
  finally{setBusy(false)}
 }
 const labels:R={PASS:'已对照',BLOCK:'需补充',ATTENTION:'有差异',PENDING:'待核实'}
 const unavailable=!!modelAvailability(status?.service_state)
 return <section className="finance-evidence-review" aria-label="补证辅助审核">
  <div className="review-section-heading"><h3>补证辅助审核</h3>{report&&<span>{report.mode==='MODEL_REVIEW'?(report.model_mode==='MOCK'?'测试分析':'LedgerGuard AI'):'材料核查'}</span>}</div>
  {loading&&<p role="status">正在读取本次材料与历史退回意见…</p>}
  {error&&<p role="alert" className="error">{error}</p>}
  {report&&<>
   <h4 className="review-verdict">{report.summary}</h4>
   <dl><div><dt>本次凭证</dt><dd>{report.material.fields.document_ref}</dd></div><div><dt>报告完成</dt><dd>{report.material.fields.completed_qty==null?'未提供':report.material.fields.completed_qty+' 件'}</dd></div><div><dt>费用数量</dt><dd>{report.fee_qty} 件</dd></div></dl>
   <details><summary>材料对照（{report.checks.length}项）</summary><table className="review-comparison"><thead><tr><th>字段</th><th>当前依据</th><th>本次补证</th></tr></thead><tbody>{report.comparison.map((row:R)=><tr key={row.field}><th>{row.label}</th><td>{row.current??'未提供'}</td><td>{row.submitted??'未提供'}</td></tr>)}</tbody></table><ul className="review-checks">{report.checks.map((check:R)=><li key={check.id}><div><strong>{check.label}</strong><span data-status={check.status}>{labels[check.status]}</span></div><p>{check.detail}</p><small>{check.source.sheet} · 第 {check.source.row} 行 · {check.source.field}</small></li>)}</ul><small>提交版本 {report.submission_id} · 输入 {report.input_id}</small></details>
   {report.history.length>0&&<details open><summary>历史审核（{report.history.length}次）</summary>{report.history.map((item:R)=><article className="review-history-item" key={item.id}><strong>{item.decision==='RETURN'?'退回补充':'已接纳'}</strong><p>{item.reason}</p><small>{new Date(item.at).toLocaleString()}</small></article>)}</details>}
   <details><summary>审核依据（{report.knowledge.length}条）</summary>{report.knowledge.map((item:R)=><article className="review-history-item" key={item.chunk_id}><strong>{item.title}</strong><small>{item.document_title} · {item.version}</small><p>{item.content}</p></article>)}</details>
   <div className="review-section-heading"><h4>审核意见草稿</h4><button type="button" className="link" disabled={busy||unavailable} onClick={()=>void analyze()}>{busy?'正在核查…':'AI 分析退回要求'}</button></div>
   {report.model_status&&report.model_status!=='SUCCESS'&&<p role="status">智能分析暂不可用，当前显示材料核查草稿。</p>}
   <label>审核意见<textarea aria-label="补证审核意见" rows={5} maxLength={600} value={reason} onChange={e=>setReason(e.target.value)}/></label>
   <label>材料处理<select aria-label="补证处理决定" value={decision} onChange={e=>setDecision(e.target.value)}><option value="">请选择处理决定</option>{report.allowed_decisions.map((value:string)=><option key={value} value={value}>{value==='RETURN'?'退回补充':'接纳材料并准备重新稽核'}</option>)}</select></label>
   {decision==='ACCEPT'&&<label className="review-verification"><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)}/>已核验原始凭证及历史退回要求</label>}
   <button type="button" disabled={busy||!action||!!blocked(action)||!decision||reason.trim().length<4||(decision==='ACCEPT'&&!verified)} onClick={()=>void adopt()}>带入审核表单</button>
   {action&&blocked(action)&&<small role="status">{blocked(action)}</small>}
  </>}
 </section>
}
