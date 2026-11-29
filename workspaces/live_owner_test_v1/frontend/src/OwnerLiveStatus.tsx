import {useEffect,useState} from 'react'
import {modelAvailability} from './modelErrors'

type R=Record<string,any>

export default function OwnerLiveStatus({api}:{api:(path:string,body?:R)=>Promise<R>}){
 const [status,setStatus]=useState<R|null>(null)
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)

 useEffect(()=>{
  let mounted=true
  const refresh=()=>api('/owner-live/status').then(value=>{if(mounted)setStatus(value)}).catch(()=>{if(mounted)setStatus(null)})
  void refresh()
  const timer=setInterval(refresh,5000)
  return()=>{mounted=false;clearInterval(timer)}
 },[])

 async function stop(){
  setError('');setBusy(true)
  try{
   const updated=await api('/owner-live/disable',{})
   setStatus(current=>current?{...current,...updated}:current)
   dispatchEvent(new Event('ledgerguard-ai-status-changed'))
  }catch{setError('停止失败，请刷新状态后重试。')}
  finally{setBusy(false)}
 }

 if(!status?.can_manage)return null
 return <details className="assistant-service" aria-label="模型服务管理">
  <summary>服务管理</summary>
  <dl>
   <div><dt>服务状态</dt><dd>{modelAvailability(status.state)||'可用'}</dd></div>
   <div><dt>剩余请求</dt><dd>{status.batch.remaining_requests} / {status.batch.limits.requests}</dd></div>
   <div><dt>估算费用占用</dt><dd>{status.batch.committed_usd} / {status.batch.limits.batch_usd} USD</dd></div>
   <div><dt>授权截止</dt><dd>{new Date(status.expires_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}（北京时间）</dd></div>
  </dl>
  {status.state!=='OWNER_LIVE_DISABLED'&&<button type="button" disabled={busy} onClick={stop}>停止模型调用</button>}
  {error&&<p role="alert">{error}</p>}
 </details>
}
