import {useEffect,useRef,useState} from 'react'
import './chat.css'
import {modelAvailability,modelError} from './modelErrors'
type R=Record<string,any>
const readable=(text:string)=>text.replace(/"AUDIT_REVIEW"/g,'等待财务核查').replace(/"FINANCE"/g,'财务').replace(/"WAREHOUSE"/g,'仓库').replace(/"SUPERVISOR"/g,'主管').replace(/"INSUFFICIENT_EVIDENCE"/g,'证据不足').replace(/"NO_ISSUE_FOUND"/g,'规则未发现异常').replace(/"R_MISSING_EVIDENCE"/g,'缺少关键证据（R_MISSING_EVIDENCE）').replace(/：true/g,'：是').replace(/：false/g,'：否')
const resultLabels:R={FOUND:'已取得依据',DATA_INCOMPLETE:'部分字段缺失',ACCESS_DENIED:'当前岗位不可查',ACCESS_DENIED_OR_UNRESOLVED:'授权范围内未取得',NOT_FOUND_IN_AUTHORIZED_SCOPE:'授权范围内未找到',DATA_NOT_CONNECTED:'关联资料未接入',RELATION_NOT_RESOLVED:'关联待核对',AMBIGUOUS_RELATION:'需明确记录编号',QUERY_TIMEOUT:'查询超时'}
const shortcuts:Record<string,{label:string;tool:string;prompt:(id:string)=>string}[]>={
 财务:[{label:'查费用差异',tool:'get_case_overview',prompt:id=>`${id} 当前差异及下一步是什么？`},{label:'核对报价版本',tool:'get_quote_history',prompt:id=>`${id} 适用报价是哪个版本？`},{label:'查看履约依据',tool:'get_fulfillment_records',prompt:id=>`${id} 的履约完成数量是多少？`}],
 仓库:[{label:'查看待补材料',tool:'get_case_overview',prompt:id=>`${id} 需要补交哪些材料？`},{label:'查作业记录',tool:'get_fulfillment_records',prompt:id=>`${id} 的作业完成数量是多少？`},{label:'查看退回原因',tool:'get_case_overview',prompt:id=>`${id} 最近退回原因是什么？`}],
 主管:[{label:'查看复核依据',tool:'get_case_overview',prompt:id=>`${id} 当前复核采用什么依据？`},{label:'核对报价版本',tool:'get_quote_history',prompt:id=>`${id} 适用报价是哪个版本？`},{label:'查看未解决事项',tool:'get_case_overview',prompt:id=>`${id} 还有哪些事项待处理？`}],
}
export default function KnowledgeAssistant({api,profile}:{api:(p:string,b?:R)=>Promise<R>,profile?:R|null}){
 const [status,setStatus]=useState<R|null>(null),[threads,setThreads]=useState<R[]>([]),[thread,setThread]=useState<R|null>(null),[question,setQuestion]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[source,setSource]=useState<R[]|null>(null),[library,setLibrary]=useState<R[]|null>(null),[rename,setRename]=useState(false),[title,setTitle]=useState(''),[deleting,setDeleting]=useState(false)
 const [shortcut,setShortcut]=useState<(typeof shortcuts)[string][number]|null>(null),[recordSearch,setRecordSearch]=useState(''),[results,setResults]=useState<R[]|null>(null),[looking,setLooking]=useState(false),[lookupError,setLookupError]=useState('')
 const generation=useRef(0),pane=useRef<HTMLDivElement>(null),composer=useRef<HTMLTextAreaElement>(null),lookupGeneration=useRef(0)
 const canAsk=status?.service_state==='READY'||status?.offline_business_queries===true
 function activate(t:R){setThread(t);setError('');setSource(null);setLibrary(null);setRename(false);setDeleting(false);closeLookup();const url=new URL(location.href);url.searchParams.set('chat',t.id);history.replaceState(null,'',url)}
 function closeLookup(){lookupGeneration.current++;setShortcut(null);setResults(null);setLookupError('');setLooking(false)}
 async function lookUp(intent:NonNullable<typeof shortcut>,search:string){
  const generationAtStart=++lookupGeneration.current
  setShortcut(intent);setResults(null);setLookupError('');setLooking(true)
  try{
   const records=await api('/workbench?'+new URLSearchParams({view:'all',kind:'case',limit:'10',q:search.trim()}))
   if(lookupGeneration.current===generationAtStart)setResults(records.items)
  }catch{if(lookupGeneration.current===generationAtStart)setLookupError('无法加载案件，请重试。')}
  finally{if(lookupGeneration.current===generationAtStart)setLooking(false)}
 }
 async function refresh(){const r=await api('/rag/threads');setThreads(r.threads);return r.threads as R[]}
 useEffect(()=>{let alive=true;const check=()=>api('/rag/status').then(s=>{if(alive)setStatus(s)}).catch(()=>{if(alive)setStatus({service_state:'STATUS_UNAVAILABLE'})});void check();addEventListener('ledgerguard-ai-status-changed',check);api('/rag/threads').then(async list=>{if(!alive)return;setThreads(list.threads);const id=new URL(location.href).searchParams.get('chat');const chosen=list.threads.find((t:R)=>t.id===id)||list.threads[0];const t=chosen?await api('/rag/threads/'+chosen.id):await api('/rag/threads',{});if(alive){activate(t);if(!chosen)refresh()}}).catch(()=>{if(alive)setError('无法加载对话，请刷新后重试。')});return()=>{alive=false;generation.current++;lookupGeneration.current++;removeEventListener('ledgerguard-ai-status-changed',check)}},[])
 useEffect(()=>{if(pane.current)pane.current.scrollTop=pane.current.scrollHeight},[thread?.messages?.length,busy])
 async function choose(id:string){generation.current++;setBusy(false);try{activate(await api('/rag/threads/'+id))}catch{setError('当前账号无法读取该会话。')}}
 async function newChat(){generation.current++;setBusy(false);try{activate(await api('/rag/threads',{}));await refresh()}catch{setError('无法新建对话，可能已达到50个会话上限；可删除不需要的旧会话。')}}
 async function send(text:string){if(busy||!thread||text.trim().length<2||!canAsk)return;const epoch=generation.current;setBusy(true);setError('');setQuestion('');try{const r=await api('/rag/ask',{question:text,thread_id:thread.id,expected_version:thread.version,turn_id:crypto.randomUUID()});if(epoch===generation.current){setThread(r.thread);await refresh()}}catch(e){if(epoch===generation.current){setQuestion(text);setError(modelError(e,'暂时无法回答，请稍后再试。'))}}finally{if(epoch===generation.current){setBusy(false);api('/rag/status').then(setStatus).catch(()=>{})}}}
 async function renameChat(){if(!thread||!title.trim())return;try{const t=await api('/rag/rename',{thread_id:thread.id,title:title.trim(),expected_version:thread.version});setThread(t);setRename(false);await refresh()}catch{setError('重命名失败，可能是会话已更新；请重新选择会话。')}}
 async function remove(){if(!thread)return;generation.current++;try{await api('/rag/delete',{thread_id:thread.id});const all=await refresh();setDeleting(false);setBusy(false);if(all.length)await choose(all[0].id);else await newChat()}catch{setError('删除失败，未清除当前历史。')}}
 async function openSource(c:R){try{const s=await api(c.source_url.replace('/api/v2',''));setSource(s.chunks);setLibrary(null)}catch{setError('来源当前不可访问或已失效。')}}
 async function browse(){try{const r=await api('/rag/library');setLibrary(r.sections);setSource(null)}catch{setError('知识目录暂不可用。')}}
 const actions=(shortcuts[profile?.access?.role_label]||[]).filter(x=>profile?.tools?.some((tool:R)=>tool.name===x.tool))
 const warehouse=profile?.access?.role_label==='仓库'
 function selectCase(item:R){
  if(!shortcut)return
  const charge=item.ids.charge_id||''
  const operation=item.ids.operation_id||''
  let identifier=item.id
  if(warehouse&&shortcut.tool==='get_fulfillment_records'&&/^OP-[A-Za-z0-9_-]+$/.test(operation))identifier=operation
  if(!warehouse&&/^FEE-[A-Za-z0-9_-]+$/.test(charge))identifier=charge
  setQuestion(shortcut.prompt(identifier));closeLookup();composer.current?.focus()
 }
 return <section className="rag-assistant chat-workspace" aria-label="LedgerGuard AI知识助手">
  <header className="assistant-library"><button type="button" className="link" onClick={browse}>浏览知识库</button></header>
  <div className="chat-layout">
   <aside className="chat-history" aria-label="我的历史对话"><button type="button" onClick={newChat}>＋ 新建对话</button><div className="chat-history-list">{threads.map(t=><button type="button" key={t.id} className={t.id===thread?.id?'selected':''} aria-current={t.id===thread?.id?'true':undefined} onClick={()=>choose(t.id)}><span>{t.title}</span><small>{new Date(t.updated_at).toLocaleDateString('zh-CN')}</small></button>)}</div></aside>
   <div className="chat-main">
    <div className="chat-top"><strong>{thread?.title||'加载对话…'}</strong><details className="assistant-menu"><summary>会话设置</summary><p>此会话仅对当前账号可见，读取历史时会重新检查权限。</p><button type="button" disabled={!thread||busy} onClick={()=>{setTitle(thread?.title||'');setRename(!rename)}}>重命名</button><button type="button" disabled={!thread} onClick={()=>setDeleting(!deleting)}>删除会话</button></details></div>
    {rename&&<form className="chat-inline-form" onSubmit={e=>{e.preventDefault();renameChat()}}><label>对话名称<input aria-label="对话名称" value={title} onChange={e=>setTitle(e.target.value)} maxLength={60}/></label><button>保存名称</button><button type="button" onClick={()=>setRename(false)}>取消</button></form>}
    {deleting&&<div className="chat-delete-confirm" role="alert">删除本账号的这段对话及消息？此操作不修改业务记录。<button type="button" onClick={remove}>确认删除会话</button><button type="button" onClick={()=>setDeleting(false)}>取消</button></div>}
    {actions.length>0&&<div className="assistant-shortcuts" aria-label="岗位快捷操作">{actions.map(a=><button type="button" key={a.label} disabled={busy||!thread||!canAsk} aria-pressed={shortcut?.label===a.label} onClick={()=>{setRecordSearch('');void lookUp(a,'');pane.current?.scrollTo(0,0)}}>{a.label}</button>)}</div>}
    <div className="rag-messages chat-transcript" ref={pane} aria-label="对话消息" aria-live="polite">
     {!(thread?.messages?.length)&&!shortcut&&<div className="chat-empty"><h3>{actions.length?'你想核对什么？':'查询操作知识'}</h3><p>{actions.length?'从案件开始核对，也可以在下方提问。':'输入操作问题，或打开知识库。'}</p></div>}
     {shortcut&&<div className="assistant-picker" aria-label="选择案件"><div><strong>为「{shortcut.label}」选择案件</strong><button type="button" className="link" onClick={closeLookup}>取消</button></div><label>案件编号或关联编号<input value={recordSearch} onChange={e=>setRecordSearch(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();void lookUp(shortcut,recordSearch)}}} maxLength={120}/></label><button type="button" onClick={()=>void lookUp(shortcut,recordSearch)} disabled={looking}>搜索案件</button>{looking&&<p role="status">正在加载案件…</p>}{lookupError&&<p role="alert">{lookupError}</p>}{results?.length===0&&<p>当前可访问范围内没有匹配案件。</p>}{results?.map(item=><button className="assistant-case-option" type="button" key={item.id} onClick={()=>selectCase(item)}><strong>{warehouse?item.ids.operation_id||item.id:item.ids.charge_id||item.id}</strong> <small>{item.customer_name} · {item.status_label}</small></button>)}</div>}
     {(thread?.messages||[]).map((m:R)=><article key={m.id} className={'chat-message rag-'+m.role}><div className="chat-speaker">{m.role==='user'?'你':'LedgerGuard AI'}<time>{new Date(m.saved_at).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})}</time></div>{m.role==='user'?<p>{m.text}</p>:<><p>{readable(m.answer)}</p>{m.steps?.length>0&&<ol>{m.steps.map((x:string,i:number)=><li key={i}>{x}</li>)}</ol>}<small className="chat-query-state">{m.business?'业务查询：'+(resultLabels[m.business.status]||m.business.status)+' · '+new Date(m.business.queried_at).toLocaleString('zh-CN'):'仅知识解释 · 未查询实时业务数据'}</small>{m.history_notice&&<small>{m.history_notice}</small>}<details className="chat-evidence"><summary>来源与说明{m.business?' · '+m.business.facts.length+'项业务字段':''}</summary>{m.business&&<><p>{m.business.facts.length?'业务数据来源（本次查询快照）':'本次查询未返回业务字段'}</p><div className="chat-fact-list">{m.business.facts.map((f:R)=><div key={f.fact_id}><strong>{f.label}</strong><span>{f.value===null?'未提供':typeof f.value==='object'?JSON.stringify(f.value):String(f.value)}</span><small>{f.record_id} · v{f.version} · {f.version_id}</small></div>)}</div></>}{(m.notes||[]).map((x:string,i:number)=><p key={i}>{x}</p>)}<p>{m.uncertainty}</p><div className="rag-sources">{(m.citations||[]).map((c:R)=><button key={c.chunk_id} type="button" onClick={()=>openSource(c)}>{c.document_title} · {c.version} · {c.section_title}</button>)}</div></details><button className="chat-copy" type="button" onClick={()=>navigator.clipboard.writeText([m.answer,...m.steps||[],...m.notes||[],m.uncertainty].join('\n')).catch(()=>setError('复制未完成，请手动选择文字。'))}>复制回答</button></>}</article>)}
     {busy&&<p role="status" className="chat-pending">正在验证权限、查询依据并生成回答…</p>}
    </div>
    <form className="chat-composer" onSubmit={e=>{e.preventDefault();send(question)}}>{error&&<p role="alert" className="error">{error}</p>}<label className="assistant-visually-hidden" htmlFor="assistant-question">向LedgerGuard AI提问</label><textarea id="assistant-question" ref={composer} placeholder="输入问题或业务编号" value={question} onChange={e=>setQuestion(e.target.value)} maxLength={600} rows={2}/><div><small>{!canAsk?modelAvailability(status?.service_state):status?.mode==='LOCAL_REVIEW'?'按业务编号查询':null}</small><button disabled={busy||!thread||question.trim().length<2||!canAsk}>发送问题</button></div></form>
   </div>
  </div>
  {(library||source)&&<aside className="chat-inspector" aria-label={source?'知识来源章节':'知识库目录'}><button type="button" onClick={()=>{setSource(null);setLibrary(null)}}>{source?'关闭来源':'关闭目录'}</button>{library&&<div className="rag-library"><h3>当前账号可访问的知识章节</h3><ul>{library.map(c=><li key={c.document_id+c.section_id}><button type="button" onClick={()=>openSource(c)}>{c.document_title} · {c.title}</button></li>)}</ul></div>}{source?.map(c=><article key={c.chunk_id}><h3>{c.document_title} · {c.title}</h3><p>版本{c.version} · 原文行{c.line_start}–{c.line_end}</p><p className="rag-source-text">{c.content}</p><small>{c.content_hash}</small></article>)}</aside>}
 </section>
}
