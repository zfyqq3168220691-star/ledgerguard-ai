import {useState,useEffect,useRef} from 'react'
import ImportFileMapping,{importStructure,type FileInspection,type Selections} from './ImportFileMapping'
type R=Record<string,any>
type Api=(path:string,body?:R,key?:string)=>Promise<any>
export function ServerList({kind,query,status,sort,revision,api,render,onRecord,role,initialCustomer,pageSize=20,archive=false,compact=false,businessList=false}:{kind:string,query:string,status:string,sort:string,revision:number,api:Api,render:(items:R[],total:number)=>any,onRecord:(id:string)=>void,role:string,initialCustomer?:string,pageSize?:number,archive?:boolean,compact?:boolean,businessList?:boolean}){
 const [result,setResult]=useState<{kind:string;value:R}|null>(null),[offset,setOffset]=useState(0),[snapshot,setSnapshot]=useState<number|null>(null),[customer,setCustomer]=useState(initialCustomer||''),[warehouse,setWarehouse]=useState(''),[start,setStart]=useState(''),[end,setEnd]=useState(''),[assignee,setAssignee]=useState(''),[error,setError]=useState(''),[selected,setSelected]=useState<R[]>([]),[refresh,setRefresh]=useState(0)
 const [assigning,setAssigning]=useState(false),[who,setWho]=useState(''),[people,setPeople]=useState<R[]>([]),[due,setDue]=useState(''),[reason,setReason]=useState(''),[saving,setSaving]=useState(false),[msg,setMsg]=useState('');const epoch=useRef(0),intent=useRef({body:'',key:''})
 const data=result?.kind===kind?result.value:null
 const filterKey=JSON.stringify([kind,query,status,sort,revision,customer,warehouse,start,end,assignee,refresh,pageSize,archive]),previousFilter=useRef('')
 useEffect(()=>{const changed=previousFilter.current!==filterKey;previousFilter.current=filterKey;const generation=++epoch.current;setError('');if(changed){setOffset(0);setSnapshot(null);setSelected([])}const p=new URLSearchParams({limit:String(pageSize),offset:String(changed?0:offset),q:query,status:status==='ALL'?'':status,sort,customer,warehouse,start,end,assignee});if(archive)p.set('archive','true');if(!changed&&snapshot!==null)p.set('snapshot',String(snapshot));api('/lists/'+kind+'?'+p).then(x=>{if(epoch.current===generation){setResult({kind,value:x});setSnapshot(x.snapshot)}}).catch(e=>{if(epoch.current===generation)setError(String(e.message))});return()=>{epoch.current++}},[kind,filterKey,offset])
 async function openAssign(){setError('');try{const x=await api('/assignees/'+selected[0].object_id);setPeople(x.people);setWho(x.people[0]?.id||'');setAssigning(true)}catch(e){setError(String(e))}}
 async function submit(){setSaving(true);setError('');setMsg('');try{if(!due||reason.trim().length<4)throw new Error('请填写截止时间和至少4字原因');const fields={items:selected.map(x=>({object_id:x.object_id,expected_version:x.version})),assignee:who,due_at:new Date(due).toISOString()};const b={expected_version:0,reason,fields};const body=JSON.stringify(b);if(intent.current.body!==body)intent.current={body,key:crypto.randomUUID()};const r=await api('/commands/assign_work/_',b,intent.current.key);intent.current={body:'',key:''};setAssigning(false);setSelected([]);setRefresh(x=>x+1);setMsg('已分派 '+r.record.data.count+' 项。实际提交权限与通知已同步。')}catch(e){setError(String((e as any).message))}finally{setSaving(false)}}
 async function exportSelected(){setError('');try{const me=await api('/me');const r=await fetch('/api/v2/operations/export',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-LedgerGuard-Client':'41A','X-CSRF-Token':me.csrf},body:JSON.stringify({expected_version:0,reason:'用户导出当前授权选定业务记录',fields:{items:selected.map(x=>({object_id:x.object_id,expected_version:x.version}))}})});if(!r.ok)throw new Error('导出未完成，请刷新并检查版本或权限');const url=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=url;a.download='ledgerguard-selected.csv';a.click();URL.revokeObjectURL(url);setMsg('已导出 '+selected.length+' 项授权记录。')}catch(e){setError(String(e))}}
 return <div className="paged-list" aria-label={kind+'服务端列表'}>{!compact&&<details><summary>{businessList?'更多筛选':'客户、仓库、账期与负责人筛选'}</summary><div className="toolbar">{[['客户ID',customer,setCustomer],['仓库ID',warehouse,setWarehouse],['负责人ID',assignee,setAssignee]].map(([name,val,fn])=><label key={String(name)}>{String(name)}<input aria-label={kind+name} value={String(val)} onChange={e=>(fn as any)(e.target.value)}/></label>)}<label>{businessList&&kind==='billing_period'?'创建日期起':'账期起'}<input aria-label={kind+'账期起'} type="date" value={start} onChange={e=>setStart(e.target.value)}/></label><label>{businessList&&kind==='billing_period'?'创建日期止':'账期止'}<input aria-label={kind+'账期止'} type="date" value={end} onChange={e=>setEnd(e.target.value)}/></label></div>{!businessList&&<p>费用按费用日期；申请按计费日；其余对象按创建日期。筛选在服务端和授权范围内执行。</p>}</details>}
 {error&&<p role="alert" className="error">{error}{businessList&&<button className="link" onClick={()=>setRefresh(x=>x+1)}>重试查询</button>}</p>}{msg&&<p role="status">{msg}</p>}
 {data?render(data.items,data.total):!error&&<p role="status">正在读取当前页…</p>}
 {(!businessList||(data?.total??0)>0)&&<div className="pagination"><button disabled={offset===0||saving} onClick={()=>{setOffset(Math.max(0,offset-pageSize));setSelected([])}}>上一页</button><span>第 {Math.floor(offset/pageSize)+1} 页 · 共 {data?.total??'—'} 条 · 每页 {pageSize} 条</span><button disabled={!data||offset+pageSize>=data.total||saving} onClick={()=>{setOffset(offset+pageSize);setSelected([])}}>下一页</button>{!businessList&&<button onClick={()=>setRefresh(x=>x+1)}>重新读取列表快照</button>}</div>}
 {!compact&&data&&(!businessList||data.items.length>0)&&['FINANCE','SUPERVISOR'].includes(role)&&<details><summary>{businessList?'批量操作':'选择当前页记录进行批量操作'}</summary>{!businessList&&<p>最多50项，分派任一失败则全部不提交。批量接纳证据和批量结案未开放。</p>}{data.items.map((r:R)=><label className="selection-row" key={r.id}><input type="checkbox" aria-label={'选择 '+r.object_id} checked={selected.some(x=>x.id===r.id)} onChange={e=>setSelected(e.target.checked?[...selected,r]:selected.filter(x=>x.id!==r.id))}/>{r.data.charge_id||r.object_id} V{r.version}</label>)}<button disabled={!selected.length||saving} onClick={exportSelected}>导出选中记录</button>{['case','ticket','evidence_request'].includes(kind)&&<button disabled={!selected.length||saving} onClick={openAssign}>分派选中待办</button>}</details>}
 {assigning&&<section aria-label="分派选中待办"><h3>分派待办（不接纳或结案）</h3><label>新责任人<select aria-label="新责任人" value={who} onChange={e=>setWho(e.target.value)}>{people.map(x=><option key={x.id}>{x.id}</option>)}</select></label><label>截止时间<input aria-label="截止时间" type="datetime-local" value={due} onChange={e=>setDue(e.target.value)}/></label><label>交接原因<textarea aria-label="交接原因" value={reason} onChange={e=>setReason(e.target.value)}/></label><button disabled={saving||!who} onClick={submit}>确认整批分派</button><button disabled={saving} onClick={()=>setAssigning(false)}>取消分派</button><p>接收人必须同职责且在各对象授权范围内。某项版本失效会阻断整批；请刷新后重新核对。</p></section>}
 </div>
}

const importErrors:Record<string,string>={
 INVALID_PERIOD:'结束日期早于开始日期。', ACTIVE_PROTOTYPE_QUOTE_REQUIRED:'请选择有效合同报价。',
 PREVIEW_STALE_OR_SOURCE_CONFLICT:'校验后来源或报价发生变化，请重新校验。', QUOTE_NO_LONGER_ACTIVE:'报价已停用，请更换报价并重新校验。',
 CHARGE_OUTSIDE_PERIOD_OR_QUOTE:'费用日期不在所选账期或报价有效期内。', FILE_RATE_DIFFERS_FROM_SELECTED_QUOTE:'费率或生效日期与所选报价不一致。',
 INVOICED_IMPORT_UNSUPPORTED:'该笔费用已开票，请从本批待稽核费用中移除。', EXACT_REQUEST_EVENT_REQUIRED:'找不到与费用匹配的申请和作业，请核对编号和 SKU。',
 SOURCE_ID_VALUE_CONFLICT:'相同业务编号已有不同内容，请先核对已导入记录。', UNSUPPORTED_FEE_UNIT_CURRENCY:'仅支持按件、美元计价的贴标费用。',
 RATE_POLICY_BLOCKED:'所选报价在该费用日期不可使用。', IMPORT_NOT_COMMITTED:'请先确认导入。',
 CANNOT_PARSE_IMPORT_FILE:'无法读取文件，请检查文件格式。', DUPLICATE_IMPORT_TABLE:'同一业务表出现多次，请保留唯一来源。',
 INVALID_IMPORT_MAPPING:'表头映射已变化或无效，请重新核对。', DUPLICATE_IMPORT_FIELD_MAPPING:'同一个业务字段只能对应一列。',
 IMPORT_SCOPE_QUOTE_MISMATCH:'报价不属于本批客户和仓库，请重新选择。', IMPORT_ROW_OR_COLUMN_LIMIT:'文件超出行数或列数限制。',
 IMPORT_SHEET_LIMIT:'每份 Excel 最多允许 5 张工作表。', IMPORT_WORKBOOK_EXPANDED_LIMIT:'工作簿展开总大小超过限制。',
 DUPLICATE_IMPORT_FILENAME:'已添加同名文件。', IMPORT_ROW_LIMIT:'本批数据超过 6000 行。',
 'Outside task scope':'文件中的组织或仓库编号与本批选择不一致。'
}

function ImportValidationErrors({errors}:{errors:R[]}){
 const [page,setPage]=useState(1)
 const pageSize=10
 const pages=Math.ceil(errors.length/pageSize)
 const start=(page-1)*pageSize
 return <section className="import-validation-errors" aria-label="校验错误明细">
  <p>按表名、行号和字段核对原文件。</p>
  <div className="table-scroll">
   <table aria-label="校验错误列表">
    <thead><tr><th scope="col">文件 / 表</th><th scope="col">行 / 字段</th><th scope="col">原因</th></tr></thead>
    <tbody>{errors.slice(start,start+pageSize).map((error,index)=><tr key={start+index}>
     <td>{[error.file,error.sheet||error.source_type].filter(Boolean).join(' / ')||'本批资料'}</td>
     <td>{error.row||'表结构'} / {error.column}</td>
     <td>{importErrors[error.message]||error.message}</td>
    </tr>)}</tbody>
   </table>
  </div>
  <div className="pagination" role="group" aria-label="校验错误分页">
   <button type="button" disabled={page===1} onClick={()=>setPage(page-1)}>上一页</button>
   <span aria-live="polite">第 {page} / {pages} 页 · 共 {errors.length} 条</span>
   <button type="button" disabled={page===pages} onClick={()=>setPage(page+1)}>下一页</button>
  </div>
 </section>
}

const quoteStatus:Record<string,string>={
 SELECT_SCOPE:'请先选择客户和仓库。', NO_QUOTE:'该客户在此仓库没有报价，请新建并提交主管启用。',
 DRAFT_ONLY:'该客户在此仓库只有草稿报价，待主管确认并启用。',
 NO_ACTIVE_QUOTE:'该客户在此仓库没有已启用的报价，请核对合同状态。',
 NO_APPLICABLE_QUOTE:'当前账期没有适用报价，请核对报价有效期和适用政策。',
 INVALID_PERIOD:'账期结束不能早于开始日期。'
}
const maxUploadBytes=10*1024*1024

async function encodeFiles(files:File[]){
 return Promise.all(files.map(async file=>{
  const bytes=new Uint8Array(await file.arrayBuffer())
  let binary=''
  for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192))
  return {filename:file.name,content_base64:btoa(binary)}
 }))
}

export function BatchImport({api,state,onUpdated,onRecord,onBatch,business=false}:{api:Api,state:R,onUpdated:()=>Promise<void>,onRecord:(id:string)=>void,onBatch?:(id:string)=>void,business?:boolean}){
 const [files,setFiles]=useState<File[]>([]),[mode,setMode]=useState(business?'single':'multi')
 const [quote,setQuote]=useState(''),[from,setFrom]=useState(business?'':'2026-09-01'),[to,setTo]=useState(business?'':'2026-09-30'),[reason,setReason]=useState('')
 const [batch,setBatch]=useState<R|null>(null),[err,setErr]=useState(''),[busy,setBusy]=useState(false)
 const [customer,setCustomer]=useState(''),[warehouse,setWarehouse]=useState('')
 const [options,setOptions]=useState<R|null>(null),[optionsLoading,setOptionsLoading]=useState(business),[optionError,setOptionError]=useState(''),[quoteRefresh,setQuoteRefresh]=useState(0)
 const [inspection,setInspection]=useState<FileInspection|null>(null),[inspecting,setInspecting]=useState(false)
 const [selections,setSelections]=useState<Selections>({}),[uploadError,setUploadError]=useState(''),[inspectionError,setInspectionError]=useState('')
 const encoded=useRef<{filename:string;content_base64:string}[]>([])
 const intent=useRef({body:'',key:''})
 const validationResult=useRef<HTMLDivElement>(null)
 const structure=inspection?importStructure(inspection,selections):null
 const choices:R[]=business?(optionsLoading?[]:options?.quotes||[]):(state.quote||[]).filter((q:R)=>q.data.status==='ACTIVE')

 useEffect(()=>{
  if(business&&!busy&&batch?.data.status==='REJECTED')validationResult.current?.scrollIntoView({block:'start'})
 },[business,busy,batch])

 useEffect(()=>{
  if(!business)return
  let current=true
  setOptionsLoading(true);setOptionError('')
  const p=new URLSearchParams({customer_id:customer,warehouse_id:warehouse})
  if(from)p.set('start',from)
  if(to)p.set('end',to)
  api('/import-intake/options?'+p).then(data=>{
   if(!current)return
   setOptions(data)
   setQuote(value=>data.quotes.some((q:R)=>q.id===value)?value:'')
  }).catch(()=>{if(current){setOptionError('报价选项读取失败，请重试。');setQuote('')}}).finally(()=>{if(current)setOptionsLoading(false)})
  return()=>{current=false}
 },[business,customer,warehouse,from,to,quoteRefresh])

 useEffect(()=>{
  let current=true
  encoded.current=[];setInspection(null);setInspectionError('');setInspecting(!!files.length)
  if(files.length)encodeFiles(files).then(async values=>{
   if(!current)return
   const report=await api('/import-intake/inspect',{files:values})
   if(current){encoded.current=values;setInspection(report)}
  }).catch(e=>{
   if(current)setInspectionError(importErrors[e.info?.code]||e.message||'文件读取失败，请替换文件。')
  }).finally(()=>{if(current)setInspecting(false)})
  return()=>{current=false}
 },[files])

 function resetScope(){setBatch(null);setErr('');setQuote('')}
 function addFiles(values:File[]){
  if(!values.length)return
  setUploadError('')
  if(mode==='single'&&(!values[0].name.toLowerCase().endsWith('.xlsx')||values.length!==1)){
   setUploadError('单文件导入请选择一个包含 5 张业务表的 XLSX 文件。');return
  }
  if(values.some(f=>!/[.](xlsx|csv)$/i.test(f.name))){setUploadError('请选择 XLSX 或 UTF-8 CSV 文件。');return}
  const added=mode==='single'?values:[...files,...values]
  if(added.length>5){setUploadError('同一批最多添加 5 个文件。');return}
  if(new Set(added.map(f=>f.name.toLowerCase())).size!==added.length){setUploadError('同名文件已添加。要替换，请先移除旧文件。');return}
  if(added.reduce((n,f)=>n+f.size,0)>maxUploadBytes){setUploadError('总文件大小超过 10 MiB。');return}
  if(mode==='single')setSelections({})
  setInspection(null);setFiles(added);setBatch(null);setErr('')
 }
 function removeFile(name:string){
  setSelections(old=>Object.fromEntries(Object.entries(old).filter(([key])=>JSON.parse(key)[0]!==name)))
  setInspection(null);setFiles(files.filter(f=>f.name!==name));setBatch(null);setUploadError('');setErr('')
 }
 function switchMode(next:string){
  if(mode===next)return
  if(next==='single'&&files.length&&(files.length!==1||!files[0].name.toLowerCase().endsWith('.xlsx'))){
   setUploadError('当前有多个文件或 CSV。请先移除这些文件，再切换为单文件模式。');return
  }
  setMode(next);setUploadError('')
 }
 async function command(action:string,fields:R,target?:R){
  const b={expected_version:target?.version||0,reason,fields},body=JSON.stringify([action,target?.object_id,b])
  if(intent.current.body!==body)intent.current={body,key:crypto.randomUUID()}
  const result=await api('/commands/'+action+'/'+(target?.object_id||'_'),b,intent.current.key)
  intent.current={body:'',key:''};return result.record
 }
 async function preview(){
  setErr('');setBatch(null);setBusy(true)
  try{
   if(reason.trim().length<4)throw new Error('请填写至少 4 字的操作原因。')
   if(!from||!to||to<from)throw new Error('请核对账期开始及结束日期。')
   if(!structure?.ready||!encoded.current.length)throw new Error('请先检查文件清单和表头映射。')
   const scope=business?{customer_id:customer,warehouse_id:warehouse}:{}
   setBatch(await command('preview_import',{...scope,quote_id:quote,period_start:from,period_end:to,files:encoded.current,mappings:structure.mappings}))
   await onUpdated()
  }catch(e){const error=e as {info?:{code:string};message:string};setErr(importErrors[error.info?.code||'']||error.message)}finally{setBusy(false)}
 }
 async function commit(){
  if(!batch)return
  setErr('');setBusy(true)
  try{setBatch(await command('commit_import',{},batch));await onUpdated()}
  catch(e){const error=e as {info?:{code:string};message:string};setErr(importErrors[error.info?.code||'']||error.message)}
  finally{setBusy(false)}
 }
 const counts=batch?.data.counts
 const warehouses=options?.customers.find((c:R)=>c.id===customer)?.warehouses||[]
 const reasonToWait=!files.length?'请添加导入文件。':inspecting?'正在读取文件结构…':!structure?.ready?'请先补齐业务表并确认表头映射。':!from||!to?'请选择账期。':!quote?'请确认本批适用报价。':''
 return <section className={business?'import-intake':''} aria-label="五表批量导入">
  <h2>{business?'新建导入批次':'五表批量导入 · 先预校验，再整批提交'}</h2>
  {business&&<div className="section-actions" role="group" aria-label="导入方式">
   <button type="button" aria-pressed={mode==='single'} disabled={busy} onClick={()=>switchMode('single')}>单文件导入</button>
   <button type="button" aria-pressed={mode==='multi'} disabled={busy} onClick={()=>switchMode('multi')}>多文件导入</button>
  </div>}
  <p>{mode==='single'?'上传一个包含 5 张业务表的 XLSX 文件。':'可以分次添加 XLSX 或 UTF-8 CSV。同一批最多 5 个文件、每种业务表仅保留一份。'}总大小不超过 10 MiB。</p>
  <label>{mode==='multi'?'添加文件':'选择 Excel 文件'}<input aria-label="选择五表资料" type="file" disabled={busy} multiple={mode==='multi'} accept={mode==='single'?'.xlsx':'.csv,.xlsx'} onChange={e=>{addFiles(Array.from(e.target.files||[]));e.currentTarget.value=''}}/></label>
  {files.length>0&&<ul className="import-file-list" aria-label="已添加文件">{files.map(file=><li key={file.name}><span>{file.name}</span> <button type="button" className="link" aria-label={'移除 '+file.name} disabled={busy} onClick={()=>removeFile(file.name)}>移除</button></li>)}</ul>}
  {uploadError&&<p role="alert" className="error">{uploadError}</p>}
  {inspecting&&<p role="status">正在识别文件和表头…</p>}
  {inspectionError&&<p role="alert" className="error">{inspectionError}</p>}
  {inspection&&<ImportFileMapping report={inspection} selections={selections} disabled={busy} onChange={next=>{setSelections(next);setBatch(null);setErr('')}}/>}
  <fieldset disabled={busy} className="import-fields">
   {business&&<><label>客户<select aria-label="导入客户" value={customer} onChange={e=>{setCustomer(e.target.value);setWarehouse('');resetScope()}}><option value="">请选择客户</option>{options?.customers.map((c:R)=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
   <label>仓库<select aria-label="导入仓库" value={warehouse} disabled={!customer} onChange={e=>{setWarehouse(e.target.value);resetScope()}}><option value="">请选择仓库</option>{warehouses.map((w:string)=><option key={w}>{w}</option>)}</select></label></>}
   <label>账期开始<input type="date" aria-label="账期开始" value={from} onChange={e=>{setFrom(e.target.value);resetScope()}}/></label>
   <label>账期结束<input type="date" aria-label="账期结束" value={to} onChange={e=>{setTo(e.target.value);resetScope()}}/></label>
   <label>本批适用报价<select aria-label="本批适用报价" aria-describedby="import-quote-feedback" value={quote} disabled={!choices.length} onChange={e=>{setQuote(e.target.value);setBatch(null)}}><option value="">请选择适用报价</option>{choices.map(q=><option key={q.id} value={q.id}>V{q.version} · {q.data.unit_price} USD/件 · {q.data.valid_from} 至 {q.data.valid_to}</option>)}</select></label>
   <label>批次操作原因<textarea aria-label="批次操作原因" value={reason} onChange={e=>setReason(e.target.value)}/></label>
  </fieldset>
  {business&&<div id="import-quote-feedback" aria-live="polite">
   {optionsLoading?<p>正在读取适用报价…</p>:optionError?<p className="error" role="alert">{optionError}</p>:quoteStatus[options?.status]&&<p>{quoteStatus[options?.status]}</p>}
   {!optionsLoading&&options?.status==='NO_APPLICABLE_QUOTE'&&<ul>{options.scoped_quotes.filter((item:R)=>item.status==='ACTIVE').map((r:R)=><li key={r.id}>V{r.version} · 有效期 {r.valid_from} 至 {r.valid_to}</li>)}</ul>}
   {(optionError||!optionsLoading&&customer&&warehouse&&options?.status!=='READY')&&<div className="section-actions">
    {customer&&<a href={'?module=contracts&customer='+encodeURIComponent(customer)} target="_blank" rel="noopener noreferrer">查看合同报价（新标签页）</a>}
    <button type="button" className="link" disabled={busy} onClick={()=>{setBatch(null);setQuoteRefresh(n=>n+1)}}>刷新报价选项</button>
   </div>}
  </div>}
  <button disabled={busy||optionsLoading||!!reasonToWait} aria-describedby="import-next-step" onClick={preview}>{business?'校验文件':'预校验批次（不写入业务）'}</button>
  <small id="import-next-step">{reasonToWait}</small>
  {err&&<p role="alert" className="error">{err}</p>}
  {batch&&<div className="import-validation-result" aria-label="批次校验结果" ref={validationResult}>
   <h3>{batch.data.status==='COMMITTED'?'导入完成':batch.data.status==='REJECTED'?'校验未通过':'校验通过，待确认导入'}</h3>
   <p>总行数 {counts.total} · 有效 {counts.valid} · 错误 {counts.failed} · 重复 {counts.duplicate} · 已新增 {counts.accepted}</p>
   {batch.data.errors.length>0&&<ImportValidationErrors key={batch.id} errors={batch.data.errors}/>}
   <details><summary>原始文件、映射与校验明细</summary><pre>{JSON.stringify({warnings:batch.data.warnings,files:batch.data.files,mappings:batch.data.column_mappings},null,2)}</pre></details>
   {batch.data.status==='PREVIEW_READY'&&<button disabled={busy} onClick={commit}>确认整批导入</button>}
   {batch.data.status==='COMMITTED'&&onBatch&&<button disabled={busy} onClick={()=>onBatch(batch.object_id)}>查看本批费用</button>}
   <button disabled={busy} onClick={()=>onRecord(batch.object_id)}>查看批次记录</button>
  </div>}
 </section>
}

export function BatchAuditItems({api,batchId,canAudit,onCase,onBack,onUpdated}:{api:Api,batchId:string,canAudit:boolean,onCase:(id:string)=>void,onBack:()=>void,onUpdated:()=>Promise<void>}){
 const [data,setData]=useState<R|null>(null),[error,setError]=useState(''),[pending,setPending]=useState(''),[revision,setRevision]=useState(0)
 const keys=useRef(new Map<string,string>())
 const lock=useRef(false)
 useEffect(()=>{
  let active=true
  api('/imports/'+encodeURIComponent(batchId)+'/audit-items').then(r=>{if(active)setData(r)}).catch(e=>{if(active)setError(e.message)})
  return()=>{active=false}
 },[batchId,revision])
 async function auditFee(item:R){
  if(lock.current)return
  lock.current=true
  setPending(item.object_id);setError('')
  const versionKey=item.object_id+':'+item.version
  const key=keys.current.get(versionKey)||crypto.randomUUID();keys.current.set(versionKey,key)
  try{
   const r=await api('/commands/audit_charge/'+encodeURIComponent(item.object_id),{expected_version:item.version,reason:'发起本批费用稽核',fields:{}},key)
   await onUpdated()
   onCase(r.record.object_id)
  }catch(e){setError((e as Error).message);setRevision(n=>n+1)}
  finally{lock.current=false;setPending('')}
 }
 return <section aria-label="批次费用">
  <button type="button" className="link" onClick={onBack}>返回导入批次</button>
  <h2>批次费用</h2>
  {error&&<p role="alert" className="error">{error}</p>}
  {!data&&!error&&<p role="status">正在读取费用…</p>}
  {data&&<><p>{data.customer} · {data.warehouse_id} · {data.period_start} 至 {data.period_end}</p>
   <p>{data.items.length} 笔费用 · {data.items.filter((item:R)=>!item.case_id).length} 笔待稽核</p>
   {data.items.length?<div className="table-scroll"><table><thead><tr><th>费用编号</th><th>费用日期</th><th>原金额</th><th>稽核</th></tr></thead><tbody>{data.items.map((item:R)=><tr key={item.object_id}><td>{item.charge_id}</td><td>{item.charge_date}</td><td>{item.amount} {item.currency}</td><td>{item.case_id?<button className="link" onClick={()=>onCase(item.case_id)}>查看稽核记录</button>:canAudit?<button disabled={!!pending} onClick={()=>auditFee(item)}>{pending===item.object_id?'稽核中…':'运行稽核'}</button>:'待财务稽核'}</td></tr>)}</tbody></table></div>:<p>本批次没有费用记录。</p>}
  </>}
 </section>
}

export function WorkInbox({api,onRecord,revision}:{api:Api,onRecord:(id:string)=>void,revision:number}){
 const [data,setData]=useState<R|null>(null),[offset,setOffset]=useState(0),[mine,setMine]=useState(true),[err,setErr]=useState(''),[refresh,setRefresh]=useState(0);const generation=useRef(0)
 useEffect(()=>{const g=++generation.current;api(`/my-work?offset=${offset}&limit=20&mine=${mine}`).then(x=>{if(g===generation.current){setData(x);setErr('')}}).catch(e=>{if(g===generation.current)setErr(String(e))});return()=>{generation.current++}},[revision,offset,mine,refresh])
 async function mark(n:R){try{await api('/commands/mark_notice_read/'+n.object_id,{expected_version:n.version,reason:'当前本人已查看站内交接提醒',fields:{}});setRefresh(x=>x+1)}catch(e){setErr(String(e))}}
 return <section aria-label="个人待办与提醒"><h2>个人待办与站内提醒</h2><label><input type="checkbox" checked={mine} onChange={e=>{setMine(e.target.checked);setOffset(0)}}/>只看分派给我的当前工作</label><button onClick={()=>setRefresh(x=>x+1)}>刷新待办</button>{err&&<p role="alert">{err}</p>}{data&&<><p>当前待办 {data.total} 项 · 未读提醒 {data.unread} 条。到期提醒不代表收费批准；办理下一阶段后责任归属会重新计算。</p><div className="table-scroll"><table><thead><tr><th>对象</th><th>当前阶段</th><th>责任人</th><th>截止/提醒</th></tr></thead><tbody>{data.items.map((x:R)=><tr key={x.record.id}><td><button onClick={()=>onRecord(x.record.object_id)}>{x.record.data.charge_id||x.record.object_id}</button></td><td>{x.stage}</td><td>{x.assignee}</td><td>{x.due_at||'尚未设置'} {x.overdue?'已逾期，请跟进':''}</td></tr>)}</tbody></table></div><button disabled={!offset} onClick={()=>setOffset(offset-20)}>待办上一页</button><button disabled={offset+20>=data.total} onClick={()=>setOffset(offset+20)}>待办下一页</button><details><summary>交接通知历史（最近50条）</summary>{data.notifications.map((n:R)=><div key={n.id}><p>{n.created_at} · {n.data.text} · 截止{n.data.due_at}</p><button onClick={()=>onRecord(n.data.target_id)}>打开通知对应对象</button>{!n.data.read_at&&<button onClick={()=>mark(n)}>标为已读</button>}</div>)}{data.notifications_truncated&&<p>历史通知超过50条，只展示最近记录。</p>}</details></>}
 </section>
}
