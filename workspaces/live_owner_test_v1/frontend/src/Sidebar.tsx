import {foundationKeys,secondaryKeys,primaryKeys,navItems,labelFor,businessHome,businessKeys,type DisplayMode} from './navigation'
type Props={mode:DisplayMode;module:string;role?:string;onNavigate:(key:string)=>void}
export default function Sidebar({mode,module,role,onNavigate}:Props){
 const button=(key:string)=> <button type="button" key={key} className={module===key?'active':''} aria-current={module===key?'page':undefined} onClick={()=>onNavigate(key)}>{labelFor(key,mode,role)}</button>
 const group=(name:string,keys:string[])=> <details className="navigation-group" open={keys.includes(module)||undefined}><summary>{name}</summary><div>{keys.map(button)}</div></details>
 const home=mode==='business'?businessHome(role):'overview'
 if(mode==='business'){
  const keys=businessKeys(role)
  const groups=role==='SUPERVISOR'?[
   ['审批办理',['workbench','contracts','requests','periods']],['支持',['knowledge','help']]
  ] as const:[
   ['费用稽核',['workbench','imports','billing','audit','periods','handoff']],
   ['业务档案',['customers','contracts','requests','work']],
   ['支持',['admin','knowledge','help']]
  ] as const
  return <aside className="sidebar business-sidebar"><a className="brand" href={'?module='+home} onClick={e=>{e.preventDefault();onNavigate(home)}}>LedgerGuard<small>仓储费用稽核</small></a>
   <nav aria-label="主导航">{groups.map(([name,items])=>{const visible=items.filter(key=>keys.includes(key));return visible.length>0&&<div className="business-nav-group" key={name}><span>{name}</span>{visible.map(button)}</div>})}</nav>
  </aside>
 }
 return <aside className="sidebar"><a className="brand" href={'?module='+home+'&view='+mode} onClick={e=>{e.preventDefault();onNavigate(home)}}>LedgerGuard <b>2.0</b><small>增值服务计费与收入保障</small></a>
  <nav aria-label="主导航">{mode==='full'?navItems.filter(([key])=>key!=='admin'||role==='ADMIN').map(([key])=>button(key)):<>{primaryKeys.map(button)}{group('业务基础',foundationKeys)}{group('更多功能',secondaryKeys)}{button('help')}</>}</nav>
  <div className="sidebar-foot">{mode==='showcase'?'核心业务展示':'完整功能 · 按账号权限操作'}<br/>合成原型 · 非财务审批</div>
 </aside>
}
