type Guide = {heading:string; steps:string[]; destination:string; action:string}

const guides:Record<string,Guide>={
 FINANCE:{
  heading:'导入与费用复核',destination:'imports',action:'前往数据导入',steps:[
   '选择客户、仓库、账期和适用报价，上传费用与履约文件。校验未通过时，按表名和行号修正后重传。',
   '确认导入后，在本批费用中运行稽核。打开费用记录，核对规则发现与原始来源。',
   '缺少完工凭证时指派仓库。审核提交的凭证，接纳后重新稽核，再保存复核意见。',
   '可更正差异经主管同意后，登记外部更正来源并核验。结果交接在核验后单独办理。'
  ]
 },
 WAREHOUSE:{
  heading:'补交完工凭证',destination:'workbench',action:'打开我的补证任务',steps:[
   '按作业编号打开分派给你的任务，核对服务申请和 SKU。',
   '填写实际完成件数及凭证编号。材料被退回时，按退回原因补齐后重新提交。'
  ]
 },
 SUPERVISOR:{
  heading:'审批与结案',destination:'workbench',action:'打开审批队列',steps:[
   '在审批队列核对财务判断、采用的证据及处理依据。材料不足时填写原因退回。',
   '更正核验通过后再结案。核验仍有差异时退回财务，等待重新处理。'
  ]
 },
 ADMIN:{
  heading:'账户与授权范围',destination:'admin',action:'打开账号与运维',steps:[
   '为账号设置岗位及客户、仓库授权。停用账户前检查尚未移交的待办。'
  ]
 }
}

export default function BusinessGuide({role,onNavigate}:{role:string; onNavigate:(key:string)=>void}){
 const guide=guides[role]
 if(!guide)return null
 return <section>
  <h2>{guide.heading}</h2>
  <ol>{guide.steps.map(step=><li key={step}>{step}</li>)}</ol>
  <button onClick={()=>onNavigate(guide.destination)}>{guide.action}</button>
  {role==='FINANCE'&&<details><summary>为什么费用无法生成？</summary><p>核对报价版本和生效日期、申请状态、完工件数和凭证。明细有缺口时，费用生成会显示缺少的条件。</p></details>}
  {['FINANCE','SUPERVISOR'].includes(role)&&<details><summary>如何交接稽核结果？</summary><p>检查通过后下载交接包，按业务渠道交付给接收方。导出与回执各自记录。用于预演接收的回执请从模拟回执区生成。</p></details>}
 </section>
}
