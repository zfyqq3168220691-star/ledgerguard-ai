type R=Record<string,any>
export type Step={title:string,role:string,module:string,action?:string,text:string,expect:string,proof?:string}
export const NORMAL_STEPS:Step[]=[
 {title:'财务登录',role:'FINANCE',module:'overview',text:'登录页使用财务账户finance。密码见登录页“三种合成账户说明”。这里仅演示合成资料，不上传企业数据。',expect:'页首显示finance · 财务。',proof:'role'},
 {title:'进入客户与合同',role:'FINANCE',module:'customers',text:'从主导航进入“客户与合同”。客户、报价、申请应属于同一授权仓库。',expect:'可以看到客户与合同报价列表。'},
 {title:'创建合成客户',role:'FINANCE',module:'customers',action:'创建合成客户',text:'填客户名称，例如“练习客户”。仓库保持WH-LA01。填写真实操作原因后按“确认执行”。',expect:'新客户及业务ID由后端保存。可在详情点“用于当前教程”。',proof:'customer'},
 {title:'创建报价草稿',role:'FINANCE',module:'customers',action:'创建报价草稿',text:'选择刚创建的客户；示范单价0.20、单位PC、币种USD、生效2026-09-01、失效2026-09-30。策略保持合成固定按件。不要将单价误填为数量。',expect:'报价为草稿，暂不能用于创建计费申请。',proof:'quote'},
 {title:'切换主管账户',role:'SUPERVISOR',module:'customers',text:'先退出财务，再使用supervisor登录；同一浏览器标签共享身份。教程不会替你获得主管权限。',expect:'页首显示supervisor · 主管。',proof:'role'},
 {title:'主管启用模拟报价',role:'SUPERVISOR',module:'customers',action:'启用原型报价',text:'找到刚建报价，核对单价、有效期、客户。勾选“确认仅启用合成按件原型策略，不代表真实合同批准”，写原因并确认执行。',expect:'报价显示有效（原型），不是正式签约授权。',proof:'active_quote'},
 {title:'切回财务',role:'FINANCE',module:'requests',text:'退出主管，使用finance登录。主管不能替财务创建申请。',expect:'回到财务身份，再继续创建申请。',proof:'role'},
 {title:'创建增值服务申请',role:'FINANCE',module:'requests',action:'创建服务申请',text:'选择刚启用的报价。示范SKU为SKU-TRAIN、申请件数100、计费日期2026-09-11。日期必须处于报价有效期。写原因并确认执行；在详情将申请用于当前教程。',expect:'新申请为草稿，关联正确客户/报价/SKU/数量。',proof:'request'},
 {title:'财务提交申请',role:'FINANCE',module:'requests',action:'提交申请',text:'在该申请行提交，检查申请100件并填写原因。保存不等于提交。',expect:'状态已提交，下一步需要主管。',proof:'submitted'},
 {title:'主管确认模拟执行',role:'SUPERVISOR',module:'requests',action:'确认原型执行',text:'退出财务，登录supervisor，在这条申请行核对并确认执行。该确认只用于模拟仓库流程，不代表允许收费。',expect:'状态原型执行已确认。',proof:'confirmed'},
 {title:'切换仓库账户',role:'WAREHOUSE',module:'work',text:'退出主管，登录warehouse。仓库负责记录合成完工事实，不能执行财务接纳或主管结案。',expect:'页首显示warehouse · 仓库。',proof:'role'},
 {title:'登记真实的模拟作业字段',role:'WAREHOUSE',module:'work',action:'登记作业事件',text:'选择该申请，SKU保持SKU-TRAIN；填写唯一作业编号、状态DONE、实际完成100件、UTC时间2026-09-11 10:00、合成凭证编号；核对后勾选已核对合成完工凭证。没有数量就留空，不能猜。',expect:'一次作业保存；申请显示已完成，但仍需计费条件检查。',proof:'work'},
 {title:'切回财务进行计费',role:'FINANCE',module:'billing',text:'退出仓库，登录finance。仓库不能生成费用。',expect:'当前身份财务。',proof:'role'},
 {title:'检查计费准备',role:'FINANCE',module:'requests',text:'选择本教程申请，打开详情查看“服务端计费准备状态”。应是申请100/可信模拟完成100，当前报价有效、SKU匹配、日期适用。未满足时先看来源，不要为通过检查改数。',expect:'准备状态就绪；已有草稿时显示已有费用。',proof:'billing'},
 {title:'生成候选费用',role:'FINANCE',module:'billing',action:'生成候选费用',text:'选择这条申请，核对服务端条件，再填写原因并确认执行。示范100×0.20应为20.00 USD，来源为系统生成。重复相同来源会返回已有草稿。',expect:'有真实候选费用和计算来源；不代表正式批准收费。',proof:'charge'},
 {title:'运行确定性稽核',role:'FINANCE',module:'billing',action:'运行确定性稽核',text:'在这条系统生成草稿行运行稽核，填原因。不要误选外部导入费用。',expect:'生成输入快照、规则运行和关联案件。',proof:'case'},
 {title:'查看结果与字段来源',role:'FINANCE',module:'audit',text:'点击该费用编号，查看异常原因/规则结果、字段证据、当前责任和业务来源链。规则无异常不等于收费批准；证据仍可能有现实真伪或授权缺口。',expect:'可点击原报价、申请、作业、输入和运行版本。',proof:'case'},
 {title:'保存结果或导出报告',role:'FINANCE',module:'audit',action:'导出授权范围稽核报告 CSV',text:'使用报告入口下载CSV。需要人工意见时，在当前案件保存复核。系统不把下载记作正式财务批准。',expect:'核对保存的报告；下载完成需你本人确认，系统没有下载完成业务状态。'}
]
export const EVIDENCE_STEPS:Step[]=[
 {title:'财务准备缺证案例',role:'FINANCE',module:'billing',action:'载入 FEE-0005 合成导入链',text:'在空白研究会话中可载入FEE-0005；它是已有导入费用，原金额20.00、完工数量缺失。已有已结案案例不会被重置，想重做请使用新独立会话。',expect:'导入费用保存，尚未自动稽核。',proof:'charge'},
 {title:'第一次稽核',role:'FINANCE',module:'billing',action:'运行确定性稽核',text:'在FEE-0005行运行稽核；随后在本页选择该案件进行追踪。',expect:'证据不足，具体缺少完成数量。',proof:'case'},
 {title:'查看缺少的证据',role:'FINANCE',module:'audit',text:'打开案件，核对收费100件、原完工数量未提供及字段来源。不能把申请100件当作完工证明。',expect:'知道缺哪个字段、对应申请和作业。',proof:'case'},
 {title:'发起补证工单',role:'FINANCE',module:'audit',action:'发起补证工单',text:'在该异常案件发起工单，指派warehouse，填写为什么需要补证。',expect:'工单待仓库补证，关联当前案件、输入和运行。',proof:'ticket'},
 {title:'切换仓库并查分派',role:'WAREHOUSE',module:'tickets',text:'退出财务，登录warehouse。在异常协同查看分配给我的工单；核对申请、事件、SKU和需要的字段。',expect:'角色符合；不能接纳或结案。',proof:'role'},
 {title:'仓库提交结构化补证',role:'WAREHOUSE',module:'tickets',action:'提交结构化补证',text:'核对系统展示的申请/事件/SKU，依据合成凭证填写实际完成数与凭证编号。示范可先留空以检查退回；有效示范凭证为100件，不能仅为让案例通过而填100。',expect:'生成提交凭证，等待财务核验。',proof:'submitted_evidence'},
 {title:'财务接纳或退回',role:'FINANCE',module:'tickets',action:'接纳或退回证据',text:'退出仓库，登录finance。空数量不能接纳，可选退回并写明原因；仓库根据退回原因再提交。接纳仅采用这版模拟字段，不构成收费授权。',expect:'退回后待仓库；接纳后待重新稽核。',proof:'accepted'},
 {title:'核对新输入待重跑',role:'FINANCE',module:'tickets',text:'接纳后有新证据和新输入，但旧规则结果仍属于旧输入。请查看待重新稽核提示和输入编号。',expect:'接纳不是重新稽核，不可拿旧结论结案。',proof:'accepted'},
 {title:'重新稽核',role:'FINANCE',module:'tickets',action:'重新稽核',text:'在待重跑工单执行；新运行引用新输入，保留旧输入与旧运行。',expect:'工单待财务复核。',proof:'reaudited'},
 {title:'比较新旧字段与结论',role:'FINANCE',module:'tickets',text:'看字段变化表、来源和历史：缺少完成数量→已接纳100；金额仍20.00。若实际补90件，原规则仍数量异常，不能强行按100件结案。',expect:'确认哪个凭证版本改变了哪个字段，不能只看“无异常”。',proof:'reaudited'},
 {title:'财务复核当前运行',role:'FINANCE',module:'tickets',action:'复核当前稽核',text:'点击工单编号打开详情，再点“复核当前稽核”，会打开“保存人工复核意见”对话框。若当前规则无异常且该缺证问题确已处理，选择“缺证已处理（不批准收费）”。仍有差异选“仍需补证”，不要用驳回异常绕过结案条件。',expect:'符合条件后交主管核查。',proof:'reviewed'},
 {title:'主管核查并人工结案',role:'SUPERVISOR',module:'tickets',action:'人工结案（不批准收费）',text:'退出财务，登录supervisor。核对财务意见、最新输入/运行及尚未解决限制，填写结案原因。仅关闭数量缺证/冲突子问题；不代表收费批准或开票。',expect:'真实结案记录与审计事件追加，旧历史全部保留。',proof:'closed'}
]
export const ERROR_GUIDES=[
 ['后续冲突证据流程','系统生成费用后来收到不同数量材料','原费用已根据原证据生成，后来出现不同材料，不能静默改原记录。','仓库在智能稽核案件“报告后续数量冲突材料”；财务“核验后续材料”，接纳后“按新冲突证据重新稽核”。产生异常后发起工单，再按教程B补证、重跑、复核与结案。','后续材料先是候选；接纳用于调查不代表收费授权。仍为90等未解决差异时保留待处理，不自动改金额。'],
 ['BILLING_INPUT_CHANGED_NEEDS_REVIEW','已有费用的调查证据发生变化','补证改变当前调查输入，原费用仍绑定最初生成来源。','查看已有候选费用和最新案件，不重复生成第二笔费用；按异常协同流程核实差异。','本阶段未授权按新数量重新定价或自动生成修订账单。'],
 ['UNSUPPORTED_PARTIAL_FULFILLMENT','申请数与可信完成数不同','当前原型只支持完整履约自动计费，不支持擅自按部分完成收费。','进入申请详情查看服务端准备状态，再查看履约凭证；真实仅部分完成则继续阻断并人工核验。','不得把申请数当完成数，也不能为出金额改成100。'],
 ['ILLEGAL_STATE','报价未启用或申请未确认','保存报价/申请草稿不等于主管确认。','客户与合同由主管启用原型报价；增值服务申请由财务提交后，主管确认执行。','不能仅在前端换角色或把未签认草稿当授权。'],
 ['RATE_NOT_EFFECTIVE','报价日期不适用','按照计费日期检查有效期，不是简单用今天日期判断。','在客户与合同查看当前版本有效期，再核对申请计费日；不能自动替换旧绑定报价。','不得默认套任意单价或静默改旧合同。'],
 ['INSUFFICIENT_BILLING_EVIDENCE','作业未完成或数量/时间缺失','DONE状态、申请数量都不能单独证明可信完工。','在仓库履约查看实际字段和凭证；未计费录入错误可有原因追加修订，已计费必须走证据流程。','不得虚构完成数、时间或凭证。'],
 ['EVIDENCE_BUSINESS_LINK_MISMATCH','SKU、作业或申请关联不符','凭证必须属于同一授权业务对象及输入版本。','在异常协同打开申请/作业来源，明确修正未提交表单中的误填字段；取消后草稿会保留。','不能只凭相似费用、金额或operation_id推断业务关系。'],
 ['ALREADY_GENERATED','相同来源已有费用','同一来源重复生成会返回已有草稿，不会重复增加金额。','查看已有候选费用及对应稽核；不要反复创建新申请掩盖重复。','不能把重复操作当新的一笔合法收费。'],
 ['STALE_VERSION / STALE_SOURCE_VERSION','操作版本过期409','其他角色已修改该对象或上游，旧页面不能覆盖新版本。','取消保留草稿，刷新数据，再核对当前报价/申请/证据。','不得关闭版本检查或把旧运行复核用于新输入。'],
 ['ROLE_FORBIDDEN','权限不足403','此动作由另一职责完成，或请求不满足来源/CSRF边界。','检查页首角色；财务接纳，仓库提交，主管结案；退出后登录正确账户。','不能伪造角色字段、复用别人的会话或访问未授权客户。'],
 ['INCOMPLETE_EVIDENCE','补证不完整，不能接纳','完工数量缺失等字段不能作为已验证补证。','财务在异常协同选择退回，写清需要补齐的字段；仓库依据凭证重新提交。','不要把空数当零、申请数或自动猜测。'],
 ['STALE_RUN_FOR_INPUT / REAUDIT_PENDING','补证后尚未重新稽核','接纳只产生新证据/输入；旧结论仍属旧输入。','财务在异常协同执行重新稽核，再核对新旧字段和规则。','不能跳过重跑直接复核或结案。'],
 ['UNRESOLVED_FINDINGS','仍有异常不能结案','最新规则还有数量等差异，或财务尚未完成有效复核。','在智能稽核查看具体字段；财务记录仍需补证并交仓库核实。','不能强制恢复正常、自动将90改100或自动改20美元为18美元。'],
 ['UPSTREAM_CHANGED_REAUDIT_REQUIRED','上游版本已变，旧结论过期','原报价/作业版本不再是当前来源，历史结论仍保留但不能代表当前已核验。','先查看变化的来源和历史。当前无安全自动修正路径时，保留人工核验，不提供虚假成功按钮。','不得静默覆写原快照、金额或收费授权。'],
 ['SESSION_REQUIRED_OR_EXPIRED','会话过期','会话空闲超过30分钟或服务重启后需重新登录。','退出或重新打开登录页；合成数据已保存的部分仍在，未提交草稿仅当前页面内存保留。','不要把合成账户服务开放公网。']
]
export default function HelpCenter({state,user,guide,setGuide,onGo,onRecord,onSwitch}:{state:R,user:R,guide:R,setGuide:(g:R)=>void,onGo:(m:string)=>void,onRecord:(m:string,id:string)=>void,onSwitch:()=>void}){
 const tutorial=guide.tutorial||'A',steps=tutorial==='A'?NORMAL_STEPS:EVIDENCE_STEPS,index=Math.min(guide.step||0,steps.length-1),step=steps[index]
 const req=(state.request||[]).find((r:R)=>r.object_id===guide.request_id)
 const selectedCase=(state.case||[]).find((r:R)=>r.object_id===guide.case_id)||(state.case||[]).find((r:R)=>req&&(state.draft||[]).concat(state.imported||[]).some((ch:R)=>ch.data.request_object_id===req.object_id&&r.data.charge_object_id===ch.object_id))
 const q=(state.quote||[]).find((r:R)=>r.id===(req?.data.quote_id||guide.quote_id)),customer=(state.customer||[]).find((r:R)=>r.object_id===(req?.customer_id||guide.customer_id))
 const work=(state.work||[]).find((r:R)=>r.data.request_object_id===req?.object_id),charge=(state.draft||[]).concat(state.imported||[]).find((r:R)=>r.data.request_object_id===req?.object_id)
 const ticket=(state.ticket||[]).find((r:R)=>r.data.case_object_id===selectedCase?.object_id)
 const roles:R={FINANCE:'财务 finance',WAREHOUSE:'仓库 warehouse',SUPERVISOR:'主管 supervisor'}
 function proof(key?:string):boolean|null{
  if(!key)return null
  const values:R={role:user.role===step.role,customer:!!customer,quote:!!q,active_quote:q?.data.status==='ACTIVE',request:!!req,submitted:req&&req.data.status!=='DRAFT',confirmed:req&&['CONFIRMED','IN_PROGRESS','COMPLETED'].includes(req.data.status),work:!!work,billing:req?.billing?.allowed,charge:!!charge||!!selectedCase,case:!!selectedCase,ticket:!!ticket,submitted_evidence:!!ticket?.data.latest_submission_id,accepted:ticket&&['REAUDIT_PENDING','REVIEW_PENDING','AWAITING_SUPERVISOR','CLOSED'].includes(ticket.data.status),reaudited:ticket&&['REVIEW_PENDING','AWAITING_SUPERVISOR','CLOSED'].includes(ticket.data.status),reviewed:ticket&&['AWAITING_SUPERVISOR','CLOSED'].includes(ticket.data.status),closed:ticket?.data.status==='CLOSED'}
  return Boolean(values[key])
 }
 const satisfied=proof(step.proof)
 return <section className="help-center"><h2>统一操作指南</h2><p>先选教程，再查看任意步骤。本页只导航和核对实际业务状态，不会自动创建、启用、接纳或结案。标记表示当前所选记录的条件，不代表真人研究已完成。</p><div className="tutorial-tabs">{[['A','教程A：从零生成正常候选费用'],['B','教程B：缺证补证与主管结案'],['C','教程C：常见错误与处理']].map(([id,title])=><button key={id} aria-pressed={tutorial===id} onClick={()=>setGuide({...guide,tutorial:id,step:0})}>{title}</button>)}</div>
 {tutorial==='C'?<div>{ERROR_GUIDES.map(([code,title,why,next,limit])=><details key={code}><summary>{title}</summary><p>{why}</p><p><b>现在能做：</b>{next}</p><p><b>不能绕过：</b>{limit}</p><code>{code}</code></details>)}</div>:<>
 <div className="guide-tracking"><h3>选择本次练习的真实记录</h3><p>未选择时不会把库内其他客户或已结案演示误标为你已完成。</p>{tutorial==='A'?<><label>教程客户<select aria-label="教程客户" value={guide.customer_id||''} onChange={e=>setGuide({...guide,customer_id:e.target.value})}><option value="">未选择</option>{(state.customer||[]).map((r:R)=><option key={r.id} value={r.object_id}>{r.data.name} · {r.object_id}</option>)}</select></label><label>教程报价<select aria-label="教程报价" value={guide.quote_id||''} onChange={e=>setGuide({...guide,quote_id:e.target.value})}><option value="">未选择</option>{(state.quote||[]).map((r:R)=><option key={r.id} value={r.id}>{r.object_id} · {r.data.unit_price} · {r.data.status}</option>)}</select></label><label>教程申请<select aria-label="教程申请" value={guide.request_id||''} onChange={e=>setGuide({...guide,request_id:e.target.value,case_id:''})}><option value="">未选择</option>{(state.request||[]).map((r:R)=><option key={r.id} value={r.object_id}>{r.object_id} · {r.data.sku} · 申请{r.data.requested_qty}</option>)}</select></label></>:<label>教程补证案件<select aria-label="教程补证案件" value={guide.case_id||''} onChange={e=>setGuide({...guide,case_id:e.target.value})}><option value="">未选择</option>{(state.case||[]).map((r:R)=><option key={r.id} value={r.object_id}>{r.data.charge_id} · {r.data.origin} · {r.object_id}</option>)}</select></label>}</div>
 <div className="guide-layout"><nav aria-label="教程步骤">{steps.map((x,i)=><button key={i} aria-current={index===i?'step':undefined} onClick={()=>setGuide({...guide,step:i})}>第{i+1}步 · {x.title}</button>)}</nav><article aria-label="当前教程步骤" data-testid="guide-current-step"><p>第{index+1}/{steps.length}步 · 当前条件：{satisfied===null?'需本人操作/查看说明':satisfied?'✓ 已满足':'○ 尚未满足'}</p><h3>{step.title}</h3><p><b>需要：{roles[step.role]}；当前：{roles[user.role]}</b></p>{user.role!==step.role&&<p className="warn">当前步骤需要{roles[step.role]}账户，{roles[user.role]}不能代为完成。请退出后登录所需账户，教程进度在当前页面内存保留。</p>}<p>{step.text}</p>{step.action&&<p>对应真实操作：<code data-testid="guide-action-name">{step.action}</code></p>}<p><b>预期看到：</b>{step.expect}</p>{step.proof==='billing'&&req?.billing&&<p className={req.billing.allowed?'success':'warn'}>{req.billing.summary}</p>}<div className="section-actions"><button onClick={()=>onGo(step.module)}>前往{({overview:'总览工作台',customers:'客户与合同',requests:'增值服务申请',work:'仓库履约',billing:'智能计费',audit:'智能稽核',tickets:'异常协同'} as R)[step.module]}</button>{user.role!==step.role&&<button onClick={onSwitch}>退出并切换账户</button>}{req&&<button onClick={()=>onRecord('requests',req.object_id)}>打开本教程申请</button>}{selectedCase&&<button onClick={()=>onRecord('audit',selectedCase.object_id)}>打开本教程案件</button>}</div><div className="section-actions"><button disabled={index===0} onClick={()=>setGuide({...guide,step:index-1})}>上一步</button><button disabled={index===steps.length-1} onClick={()=>setGuide({...guide,step:index+1})}>下一步说明</button></div></article></div></>}
 <p>边界：只支持本地合成单事件按件原型。来源存在、证据接纳、规则无异常、子问题结案均不代表正式收费批准。R03/R04仍待业务审查。E模块另有B2与Mock影子调查，真实模型关闭；旧版在线Agent/RAG没有合并为正式调查能力。</p></section>
}
