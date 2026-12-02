import {useEffect,useRef,useState} from 'react'
import {RecordPager} from './RecordPages'
import './agent-batches.css'

type R=Record<string,any>
type Api=(path:string,body?:R,key?:string)=>Promise<any>

const sourceLabels:R={task_requirements:'补证要求',fulfillment:'履约记录',prior_returns:'历史退回',current_item:'当前审批事项',version_comparison:'版本与财务意见',business_basis:'业务依据',account_inventory:'账户清单',resource_grants:'资源授权',access_findings:'授权检查',operation_id:'作业编号',sho_id:'申请编号',sku:'SKU',completed_qty:'完成数量',completed_at:'完工时间',evidence_ref:'凭证编号',status:'状态',assignee:'责任人',required_fields:'必要字段',finance_review:'财务意见',decision:'处理意见',reason:'依据',checks:'核查项目',detail:'核查内容',ok:'结果',version:'版本',fields:'业务字段',current:'当前版本',unit_price:'单价',valid_from:'生效日期',valid_to:'截止日期',currency:'币种',unit:'单位',requested_qty:'申请数量',service_day:'服务日期',kind:'业务类型',stage:'当前步骤',audit_result:'规则结果',findings:'规则发现',role:'岗位',active:'启用状态',user_id:'账户',customer_id:'客户编号',warehouse_id:'仓库编号'}
export function SourceValue({value}:{value:any}){
 if(value==null)return <span>未提供</span>
 if(Array.isArray(value))return value.length?<ol>{value.map((entry,i)=><li key={i}><SourceValue value={entry}/></li>)}</ol>:<span>无记录</span>
 if(typeof value==='object')return <dl>{Object.entries(value).filter(([key])=>!['source_ref','tenant_id','organization_id','demo_policy_ack','approval_scope','financial_approval'].includes(key)).map(([key,entry])=><div key={key}><dt>{sourceLabels[key]||key}</dt><dd><SourceValue value={entry}/></dd></div>)}</dl>
 if(typeof value==='boolean')return <span>{value?'通过':'未通过'}</span>
 return <span>{String(value)}</span>
}
function RoleSources({sources}: {sources:R}){return <details><summary>来源对照</summary>{Object.entries(sources).map(([name,value])=><details key={name}><summary>{sourceLabels[name]||name}</summary><SourceValue value={value}/></details>)}</details>}

function WarehouseFacts({api,batchId,item,onSaved}:{api:Api,batchId:string,item:R,onSaved:()=>Promise<void>}){
 const [qty,setQty]=useState(''),[document,setDocument]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('')
 return <form className="agent-warehouse-facts" aria-label="补充现场事实" onSubmit={async e=>{e.preventDefault();setBusy(true);setError('');try{await api(`/agent-batches/${batchId}/items/${item.id}/facts`,{basis_id:item.basis_id,completed_qty:qty,document_ref:document});await onSaved()}catch{setError('提交未完成，请核对数量、凭证及当前版本后重试。')}finally{setBusy(false)}}}>
  <label>实际完成数量<input aria-label="补充实际完成数量" required inputMode="numeric" pattern="[0-9]+" value={qty} onChange={e=>setQty(e.target.value)}/></label>
  <label>凭证编号<input aria-label="补充凭证编号" required minLength={3} maxLength={120} value={document} onChange={e=>setDocument(e.target.value)}/></label>
  <button type="submit" disabled={busy}>{busy?'正在提交…':'校验并提交补证'}</button>{error&&<p role="alert">{error}</p>}
 </form>
}
const labels:R={QUEUED:'排队中',RUNNING:'处理中',WAITING_HUMAN:'待人工复核',READY_TO_CONTINUE:'可继续执行',WAITING_OTHER:'等待其他责任人',CONTINUED:'已转入后续批次',COMPLETED:'本阶段已完成',FAILED:'执行失败',CANCELLED:'已停止',INTERRUPTED:'运行已中断',READY_FOR_APPROVAL:'待主管签批',BUSINESS_EXCEPTION:'需人工判断',NEEDS_INFORMATION:'待补充事实',INVESTIGATION_FAILED:'调查未完成',RESULTS_AVAILABLE:'处理结果'}
const errorLabels:R={BATCH_ALREADY_REVIEWED:'当前版本已有调查结果，请先处理人工复核事项。',BATCH_SELECTION_CHANGED:'任务或来源已更新，请重新筛选并确认。',BATCH_SOURCE_CHANGED:'调查期间来源已更新，请先核对当前事项。',BATCH_AUTHORIZATION_CHANGED:'授权范围已变化，本次委托已停止。',BATCH_AUTHORIZATION_EXPIRED:'本次委托已到期，请重新检查任务。',BATCH_NO_RESUMABLE_ITEMS:'当前没有可继续的任务。请先处理人工复核事项；已完成的任务不会重复执行。',BATCH_ITEM_BUSY:'所选案件已有任务正在处理，请刷新后重选。',BATCH_ALREADY_RUNNING:'已有一个批次正在运行，请等待完成或停止该批次。',BATCH_MODEL_UNAVAILABLE:'模型连接暂时不可用，请在服务管理中检查连接后重试。',BATCH_PLAN_EXPIRED:'确认清单已过期，请重新检查。',PROCESS_INTERRUPTED:'服务重启中断了任务，可检查后继续。',TASK_RATE_LIMIT:'查询暂时限流，请稍后检查并继续。',BATCH_CANCELLED:'批次已停止。'}
function friendly(error:any){const code=error?.info?.code;return typeof code==='string'&&errorLabels[code]||'操作未完成，请刷新任务状态后重试。'}

export default function AgentBatchWorkbench({api,user,filters,revision,ready,onOpen,onUpdated}:{api:Api,user:R,filters:R,revision:number,ready:boolean,onOpen:(id:string)=>void,onUpdated:()=>void}){
 const [opened,setOpened]=useState(false),[tab,setTab]=useState<'selection'|'history'|'batch'|'preview'>('selection')
 const [data,setData]=useState<R|null>(null),[offset,setOffset]=useState(0),[selected,setSelected]=useState<R>({})
 const [history,setHistory]=useState<R>({batches:[],unread:0,total:0}),[historyOffset,setHistoryOffset]=useState(0)
 const [plan,setPlan]=useState<R|null>(null),[batch,setBatch]=useState<R|null>(null),[itemOffset,setItemOffset]=useState(0)
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[loading,setLoading]=useState(false)
 const [historyError,setHistoryError]=useState('')
 const [model,setModel]=useState<R|null>(null)
 const dialog=useRef<HTMLDialogElement>(null),confirmKey=useRef(''),announced=useRef(new Set<string>()),generation=useRef(0)
 const filterKey=JSON.stringify(filters)
 const count=Object.keys(selected).length
 const active=batch&&['QUEUED','RUNNING'].includes(batch.status)
 const query=new URLSearchParams({...filters,offset:String(offset)}).toString()
 const modelAvailable=!!model?.available&&!model?.offline_business_queries
 const roleDescription=user.role==='WAREHOUSE'?'查找履约依据，补齐必要现场事实并提交补证。':user.role==='SUPERVISOR'?'核对当前版本和审批条件，整理依据供主管决定。':user.role==='ADMIN'?'核查账号角色与资源授权，权限变更由管理员决定。':'自动调查与复核，例外转人工处理。'

 function clearError(){setError('')}
 async function fetchHistory(){
  try{const value=await api('/agent-batches?offset='+historyOffset);setHistory(value);setHistoryError('')}catch{setHistoryError('暂时无法读取批量任务记录，请重试。')}
 }
 useEffect(()=>{let active=true;api('/rag/status').then(value=>{if(active)setModel(value)}).catch(()=>{});return()=>{active=false}},[user.id])
 useEffect(()=>{void fetchHistory();const timer=setInterval(()=>void fetchHistory(),10000);return()=>clearInterval(timer)},[user.id,historyOffset,revision])
 useEffect(()=>{setSelected({});setOffset(0);setPlan(null);clearError()},[filterKey,user.id])
 useEffect(()=>{
  if(!opened||tab!=='selection')return
  const request=++generation.current;setLoading(true)
  api('/agent-batches/candidates?'+query).then(value=>{if(request===generation.current){setData(value);clearError()}}).catch(e=>{if(request===generation.current){setData(null);setError(friendly(e))}}).finally(()=>{if(request===generation.current)setLoading(false)})
  return()=>{generation.current++}
 },[opened,tab,query,revision])
 useEffect(()=>{
  const element=dialog.current
  if(opened&&!element?.open)element?.showModal()
  if(!opened&&element?.open)element.close()
 },[opened])
 useEffect(()=>{
  if(!opened||!batch||tab!=='batch')return
  let live=true
  const refresh=async()=>{
   try{
    const value=await api('/agent-batches/'+batch.id)
    if(!live)return
    setBatch(value)
    if(!['QUEUED','RUNNING'].includes(value.status)&&!announced.current.has(value.id)){announced.current.add(value.id);onUpdated();void fetchHistory()}
   }catch(e){if(live)setError(friendly(e))}
  }
  void refresh();const timer=setInterval(()=>void refresh(),active?1800:7000)
  return()=>{live=false;clearInterval(timer)}
 },[opened,tab,batch?.id,!!active])

 async function perform(fn:()=>Promise<void>){if(busy)return;setBusy(true);clearError();try{await fn()}catch(e){setError(friendly(e))}finally{setBusy(false)}}
 function toggle(item:R){setSelected(old=>{const copy={...old};if(copy[item.case_id])delete copy[item.case_id];else if(Object.keys(copy).length<(data?.max_items||20))copy[item.case_id]=item;return copy})}
 async function selectEligible(){await perform(async()=>{
  const value=await api('/agent-batches/candidates?'+new URLSearchParams({...filters,select_all:'true'}))
  setSelected(Object.fromEntries(value.items.map((item:R)=>[item.case_id,item])))
  if(value.eligible_total>value.max_items)setError(`当前有 ${value.eligible_total} 项适用任务，本次已选最近 ${value.max_items} 项。`)
 })}
 async function prepare(){await perform(async()=>{
  const value=await api('/agent-batches/preview',{items:Object.values(selected).map((item:any)=>({case_id:item.case_id,basis_id:item.basis_id})),use_model:true,automation:true})
  setPlan(value);setItemOffset(0);confirmKey.current=crypto.randomUUID();setTab('preview')
 })}
 async function confirm(){await perform(async()=>{
  const value=await api('/agent-batches/confirm',{plan_id:plan!.id,plan_hash:plan!.plan_hash},confirmKey.current)
  setBatch(value);setPlan(null);setSelected({});setItemOffset(0);setTab('batch');await fetchHistory()
 })}
 async function inspect(value:R){await perform(async()=>{const fresh=await api('/agent-batches/'+value.id);setBatch(fresh);setItemOffset(0);setTab('batch');await api('/agent-batches/'+value.id+'/read',{});await fetchHistory()})}
 async function resume(){await perform(async()=>{const value=await api('/agent-batches/'+batch!.id+'/resume-preview',{});setPlan(value);setItemOffset(0);confirmKey.current=crypto.randomUUID();setTab('preview')})}
 async function retry(item:R){await perform(async()=>{const value=await api(`/agent-batches/${batch!.id}/items/${item.id}/retry-preview`,{});setPlan(value);setItemOffset(0);confirmKey.current=crypto.randomUUID();setTab('preview')})}
 function resultCounts(){const c=batch?.counts||{};return user.role==='FINANCE'?`共 ${items.length} 项 · 已处理 ${items.filter((i:R)=>['WAITING_HUMAN','COMPLETED'].includes(i.state)).length} 项 · 待人工 ${c.WAITING_HUMAN||0} 项 · 失败 ${c.FAILED||0} 项`:`共 ${items.length} 项 · 已完成 ${c.COMPLETED||0} 项${user.role==='SUPERVISOR'?` · 待签批 ${c.READY_FOR_APPROVAL||0} 项`:''} · 需人工判断 ${(c.BUSINESS_EXCEPTION||0)+(c.NEEDS_INFORMATION||0)} 项 · 调查未完成 ${(c.INVESTIGATION_FAILED||0)+(c.FAILED||0)} 项`}
 function go(item:R){setOpened(false);onOpen(item.case_id)}
 const items=tab==='preview'?plan?.items_preview||[]:batch?.items||[]
 return <>
  <div className="agent-batch-entry">{modelAvailable&&<button type="button" disabled={!ready} onClick={()=>{setOpened(true);setTab('selection');clearError()}}>Agent 批量处理</button>}<button type="button" className="link" onClick={()=>{setOpened(true);setTab('history');clearError();void fetchHistory()}}>{history.unread?`${history.unread} 个批次有新结果`:'查看批量任务'}</button></div>
  <dialog ref={dialog} className="agent-batch-dialog" aria-labelledby="agent-batch-title" onCancel={e=>{e.preventDefault();setOpened(false)}}>
   <header><div><h2 id="agent-batch-title">Agent 批量处理</h2><p>{roleDescription}</p></div><button type="button" className="link" onClick={()=>setOpened(false)}>关闭批量处理</button></header>
   <nav aria-label="批量任务视图"><button type="button" aria-current={tab==='selection'} onClick={()=>{setTab('selection');setPlan(null);clearError()}}>选择任务</button><button type="button" aria-current={tab==='history'} onClick={()=>{setTab('history');setPlan(null);clearError();void fetchHistory()}}>任务与通知{history.unread?`（${history.unread}）`:''}</button>{batch&&<button type="button" aria-current={tab==='batch'} onClick={()=>{setTab('batch');setPlan(null);clearError()}}>当前批次</button>}</nav>
   <main>
    {error&&<p role="alert" className="error">{error}</p>}
    {tab==='history'&&historyError&&<div role="alert" className="error">{historyError}<button type="button" className="link" onClick={()=>void fetchHistory()}>重新读取任务</button></div>}
    {tab==='selection'&&<>
     <div className="agent-batch-actions"><strong>当前筛选范围 · {data?.eligible_total??'—'} 项适用任务</strong><div><button type="button" disabled={busy||loading||!data?.eligible_total} onClick={()=>void selectEligible()}>勾选适用任务</button><button type="button" className="link" disabled={!count} onClick={()=>setSelected({})}>清空选择</button></div></div>
     {loading&&<p role="status">正在检查任务条件…</p>}
     {data&&<><div className="agent-batch-table"><table><thead><tr><th>选用</th><th>业务事项</th><th>本次可完成的工作</th><th>执行条件</th></tr></thead><tbody>{data.items.map((item:R)=><tr key={item.case_id}><td><input type="checkbox" aria-label={'选择 '+item.charge_id} checked={!!selected[item.case_id]} disabled={!item.eligible||busy||(!selected[item.case_id]&&count>=data.max_items)} onChange={()=>toggle(item)}/></td><td><strong>{item.charge_id}</strong><small>{item.customer_name} · {item.warehouse_id}</small></td><td>{item.task_label}</td><td>{item.eligible?<span className="agent-batch-badge">可执行</span>:<small>{item.blocked_reason}</small>}</td></tr>)}</tbody></table></div>{!data.items.length&&<p className="empty">当前筛选范围没有案件。可关闭窗口调整列表筛选条件。</p>}<RecordPager offset={offset} total={data.total} label="批量任务候选" onChange={setOffset} disabled={busy||loading}/></>}

     <div className="agent-batch-actions"><p aria-live="polite">已选择 {count} 项 · 单批最多 {data?.max_items||20} 项</p><button type="button" disabled={busy||!count} onClick={()=>void prepare()}>{busy?'正在检查…':'检查并确认任务'}</button></div>
    </>}
    {tab==='preview'&&plan&&<>
     <h3>确认本次委托</h3><p>{plan.items_preview.length} 项任务 · {plan.use_model?'包含 AI 分析':'材料核查模式'}{plan.parent_id?' · 仅继续符合条件的未完成事项':''}</p>
     <div className="agent-batch-boundary"><strong>{user.role==='FINANCE'?'常规事项自动完成，例外由人工接管':user.role==='WAREHOUSE'?'已有来源自动办理，缺少现场事实时请本人补充':'准备办理依据，岗位决定由本人确认'}</strong><p>{user.role==='FINANCE'?'依据齐全且无异常时自动复核；明确缺少完成数量时发起标准补证。凭证真实性、未批准变更和证据冲突转人工。审批、结案及资金操作保留原有权限。':roleDescription}</p></div>
     <table><thead><tr><th>案件</th><th>获准操作</th></tr></thead><tbody>{items.slice(itemOffset,itemOffset+10).map((item:R)=><tr key={item.case_id}><td>{item.charge_id}</td><td>{item.task_label}</td></tr>)}</tbody></table>
     <RecordPager offset={itemOffset} total={items.length} label="委托确认清单" onChange={setItemOffset}/>
     <div className="agent-batch-actions"><small>离开页面后任务继续运行，可在“任务与通知”查看结果。</small><button type="button" disabled={busy} onClick={()=>void confirm()}>{busy?'正在提交…':'确认并开始执行'}</button></div>
    </>}
    {tab==='history'&&<>
     <h3>批量任务与通知</h3><table><thead><tr><th>创建时间</th><th>任务数</th><th>状态</th><th>操作</th></tr></thead><tbody>{history.batches.map((value:R)=><tr key={value.id}><td>{new Date(value.created_at).toLocaleString()}</td><td>{value.items.length}</td><td>{labels[value.display_status||value.status]||value.status}{value.unread&&<span className="agent-batch-badge">新结果</span>}</td><td><button type="button" className="link" onClick={()=>void inspect(value)}>查看批次</button></td></tr>)}</tbody></table>{!history.batches.length&&<p className="empty">暂无批量任务。</p>}<RecordPager offset={historyOffset} total={history.total} label="批量任务历史" onChange={setHistoryOffset}/>
    </>}
    {tab==='batch'&&batch&&<>
     <div className="agent-batch-actions"><div><h3>{labels[batch.display_status||batch.status]||batch.status}</h3><p aria-live="polite">{resultCounts()}</p></div>{active?<button type="button" disabled={busy} onClick={()=>void perform(async()=>{await api('/agent-batches/'+batch.id+'/cancel',{});setBatch(await api('/agent-batches/'+batch.id));onUpdated()})}>停止未完成任务</button>:items.some((item:R)=>item.can_continue)&&<button type="button" disabled={busy} onClick={()=>void resume()}>检查并继续</button>}</div>
     <div className="agent-batch-table"><table><thead><tr><th>案件与任务</th><th>执行结果</th><th>下一步</th></tr></thead><tbody>{items.slice(itemOffset,itemOffset+10).map((item:R)=><tr key={item.id}><td><strong>{item.charge_id}</strong><small>{item.task_label}</small>{item.reaudit_done&&<span className="agent-batch-badge">已重新稽核</span>}</td><td><strong>{item.outcome&&item.display_state===item.outcome.category?item.outcome.title:labels[item.display_state||item.state]}</strong>{item.report&&<><p className="agent-outcome-reason">{item.outcome?.reason||item.report.summary}</p>{!item.outcome&&item.report.human_reasons?.length>0&&<ul>{item.report.human_reasons.map((text:string,i:number)=><li key={i}>{text}</li>)}</ul>}{item.source_changed&&<small>业务已更新，请以当前案件为准。</small>}{user.role==='WAREHOUSE'&&item.report.human_input_required&&<WarehouseFacts api={api} batchId={batch.id} item={item} onSaved={async()=>{setBatch(await api('/agent-batches/'+batch.id));onUpdated();await fetchHistory()}}/>}<details><summary>调查依据与意见</summary><p>{item.report.draft_reason}</p>{item.report.investigation_trace&&<details><summary>调查过程（{item.report.investigation_trace.length}步）</summary>{item.report.investigation_trace.map((step:R,index:number)=><p key={index}>{step.summary||({get_fee_detail:'读取费用',get_quote_history:'核对报价版本',knowledge_search:'查找适用条款'} as R)[step.tool]||step.tool}<small>{step.status||step.action}</small></p>)}</details>}{item.report.human_reasons?.map((text:string,index:number)=><p key={index}>{text}</p>)}{item.report.model_status&&item.report.model_status!=='SUCCESS'&&<p>AI 分析未完成，已保留材料核查结果。</p>}{item.report.assessment?.checks?.length>0&&<details><summary>审批条件（{item.report.assessment.checks.filter((x:R)=>x.ok).length}/{item.report.assessment.checks.length} 通过）</summary>{item.report.assessment.checks.map((check:R)=><p key={check.id}>{check.ok?'✓':'待核实'} {check.detail}</p>)}</details>}{item.report.sources&&<RoleSources sources={item.report.sources}/>}<details hidden={!item.report.evidence?.evidence?.length}><summary>证据明细（{item.report.evidence?.evidence?.length||0}）</summary>{item.report.evidence?.evidence?.map((fact:R,index:number)=><p key={fact.fact_id||index}>{fact.label||fact.field}：{fact.value==null?'未提供':typeof fact.value==='object'?JSON.stringify(fact.value):String(fact.value)}<small>{fact.version_id}</small></p>)}</details></details></>}{item.error&&<p>{errorLabels[item.error]||'本次任务未完成，请核对当前案件后检查并继续。'}</p>}</td><td>{item.can_continue&&item.outcome?.category==='INVESTIGATION_FAILED'&&<button type="button" disabled={busy} onClick={()=>void retry(item)}>重新调查</button>}{['WAITING_HUMAN','FAILED','COMPLETED'].includes(item.state)&&<button type="button" className="link" onClick={()=>go(item)}>{item.outcome&&item.display_state===item.outcome.category?(item.outcome.category==='INVESTIGATION_FAILED'?'人工处理':item.outcome.next_step):(item.display_state||item.state)==='WAITING_HUMAN'?'立即处理':'查看案件'}</button>}</td></tr>)}</tbody></table></div><RecordPager offset={itemOffset} total={items.length} label="批量执行结果" onChange={setItemOffset}/>
    </>}
   </main>
  </dialog>
 </>
}
