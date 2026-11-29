import {useEffect,useState} from 'react'
type R=Record<string,any>
const errors:Record<string,string>={DEMO_ACCOUNT_UNAVAILABLE:'此合成账户已停用、职责变化或演示凭据已更换，请使用负责人登录。',DEMO_LOGIN_DISABLED:'当前环境未开启角色演示，请使用账户密码登录。',LOGIN_RATE_LIMIT:'登录操作较频繁，请稍后再试。',INVALID_CREDENTIALS:'账号或密码不正确，请重新核对。',ACCOUNT_INACTIVE:'账号已停用。'}
export default function LoginPanel({api,onAuthenticated,business=false}:{api:(path:string,body?:R)=>Promise<R>;onAuthenticated:(s:R)=>Promise<void>;business?:boolean}){
 const [options,setOptions]=useState<R|null>(null),[busy,setBusy]=useState(''),[error,setError]=useState(''),[username,setUsername]=useState(business?'':'finance'),[password,setPassword]=useState('')
 useEffect(()=>{let live=true;api('/demo-login/options').then(r=>{if(live)setOptions(r)}).catch(()=>{if(live)setOptions({enabled:false,roles:[]})});return()=>{live=false}},[])
 async function login(role?:string){if(busy)return;setBusy(role||'manual');setError('');try{const s=await api(role?'/demo-login':'/login',role?{role}:{username,password});setPassword('');await onAuthenticated(s)}catch(e){const x=e as {info?:{code?:string};message?:string};setError(errors[x.info?.code||'']||x.message||'登录未完成，请重试。')}finally{setBusy('')}}
 const roleCards=options?.enabled&&<div className="demo-role-grid">{options.roles.map((r:R)=><button type="button" className="demo-role-card" key={r.role} aria-label={'以'+r.title+'身份登录'} aria-busy={busy===r.role} disabled={!!busy||!r.available} onClick={()=>login(r.role)}><span className="demo-role-symbol" aria-hidden="true">{r.role==='FINANCE'?'财':r.role==='WAREHOUSE'?'仓':'审'}</span><strong>{r.title}</strong><span>{r.description}</span><small>{busy===r.role?'正在登录…':r.available?'进入演示 →':'账户暂不可用'}</small></button>)}</div>
 const businessForm=<form onSubmit={e=>{e.preventDefault();void login()}}>
   <label>账户<input required value={username} onChange={e=>setUsername(e.target.value)} autoComplete="username"/></label>
   <label>密码<input required type="password" value={password} onChange={e=>setPassword(e.target.value)} autoComplete="current-password"/></label>
   <button disabled={!!busy}>{busy?'正在登录…':'登录'}</button>
  </form>
 if(business)return <main className="business-login"><section aria-labelledby="sign-in-heading"><span className="login-brand">LedgerGuard</span><h1 id="sign-in-heading">登录仓储费用稽核</h1>
  {!options&&<p role="status">正在检查演示账户…</p>}
  {options?.enabled?<>{roleCards}<details><summary>账户密码登录</summary>{businessForm}</details></>:options&&businessForm}
  {error&&<p className="error" role="alert">{error}</p>}
 </section></main>
 const form=<form className="owner-login-form" onSubmit={e=>{e.preventDefault();login()}}><label>账户<input value={username} onChange={e=>setUsername(e.target.value)} autoComplete="username"/></label><label>密码<input type="password" value={password} onChange={e=>setPassword(e.target.value)} autoComplete="current-password"/></label><button disabled={!!busy}>{busy==='manual'?'正在登录…':'登录'}</button><p><a href="?module=overview&view=full">打开完整功能入口</a>，原角色与数据权限仍由服务端校验。</p></form>
 return <section className="login-panel" aria-label="选择演示身份"><div className="login-intro"><h2>选择一个角色，开始体验</h2><p>同一笔费用，从不同岗位查看与处理。选择角色会登录对应的合成演示账户。</p></div>
  {!options&&<p role="status">正在检查演示账户…</p>}
  {roleCards}
  <p className="login-boundary">仅供本地合成演示。角色选择不授予新的业务权限，登录后也不会自动调用模型。</p>
  {error&&<p className="error" role="alert">{error}</p>}
  {options?.enabled?<details className="owner-login"><summary>负责人登录</summary>{form}</details>:options&&<><h3>账户密码登录</h3>{form}</>}
 </section>
}
