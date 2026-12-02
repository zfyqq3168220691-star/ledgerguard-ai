export type DisplayMode='business'|'showcase'|'full'
export const DISPLAY_MODE_KEY='ledgerguard-display-mode-v1'
export const navItems:[string,string][]=[['study','自助测试中心'],['evidence','联合证据核查'],['knowledge','LedgerGuard AI'],['workbench','案件工作台'],['overview','总览工作台'],['admin','账号与运维'],['readiness','试用准入'],['periods','账期准备'],['mywork','我的待办'],['imports','批量导入'],['customers','客户与合同'],['requests','增值服务申请'],['work','仓库履约'],['billing','智能计费'],['audit','智能稽核'],['handoff','外部交接与回执'],['tickets','异常协同'],['history','证据与历史'],['help','帮助与说明']]
export const primaryKeys=['overview','workbench','evidence','tickets','handoff','knowledge']
export const foundationKeys=['customers','requests','work','billing','imports']
export const secondaryKeys=['mywork','audit','history','periods']
export const internalKeys=['study','readiness','admin']
const showcaseLabels:Record<string,string>={overview:'项目概览',evidence:'证据核查',handoff:'外部交接'}
const businessLabels:Record<string,string>={workbench:'稽核案件',imports:'数据导入',customers:'客户档案',contracts:'合同报价',requests:'服务申请',billing:'费用台账',audit:'稽核记录',history:'业务记录查询',handoff:'结果交接',help:'操作手册'}
export const labelFor=(key:string,mode:DisplayMode,role?:string)=>mode==='business'&&key==='workbench'&&({SUPERVISOR:'审批中心',WAREHOUSE:'补证任务'} as Record<string,string>)[role||'']||mode==='business'&&businessLabels[key]||mode==='showcase'&&showcaseLabels[key]||navItems.find(n=>n[0]===key)?.[1]||'业务工作台'
export const businessHome=(role?:string)=>role==='ADMIN'?'admin':'workbench'
const commonBusinessKeys=['workbench','requests','work','knowledge','help']
export const businessKeys=(role?:string)=>{
 if(role==='ADMIN')return ['admin','knowledge','help']
 if(role==='WAREHOUSE')return commonBusinessKeys
 if(role==='SUPERVISOR')return ['workbench','contracts','requests','periods','knowledge','help']
 if(role==='FINANCE')return ['workbench','imports','billing','audit','periods','handoff','customers','contracts','requests','work','knowledge','help']
 return []
}
export function initialDisplayMode(search=location.search):DisplayMode{
 const p=new URLSearchParams(search)
 return p.get('view')==='full'?'full':p.get('view')==='showcase'?'showcase':'business'
}
export function initialModule(search:string,mode:DisplayMode){
 const key=new URLSearchParams(search).get('module')
 if(mode==='showcase'&&internalKeys.includes(key||''))return 'overview'
 return key&&(navItems.some(n=>n[0]===key)||mode==='business'&&key==='contracts')?key:mode==='showcase'?'overview':'workbench'
}
