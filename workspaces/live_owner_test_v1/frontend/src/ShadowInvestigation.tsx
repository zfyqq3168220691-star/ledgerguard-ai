import {useEffect,useRef,useState} from 'react'
type R=Record<string,any>
const reason: R={CASE_CLOSED:'案件已结案，不重复调查',INPUT_NOT_CURRENT_REAUDIT_REQUIRED:'输入待重新稽核或上游版本已变化，请先走正式核验流程',B2_GOAL_SATISFIED:'确定性查询已取得当前目标所需资料',NO_ADDITIONAL_AUTHORIZED_SOURCE:'没有本案范围内可继续查询的来源，交人工补证',SHARED_QUERY_BUDGET_EXHAUSTED:'B2已用完本次共享查询额度',DETERMINISTIC_OR_HUMAN_ONLY:'属于确定性异常或必须人工认定的事项',B2_UNRESOLVED_CANDIDATE_SELECTION:'候选来源超过剩余额度，需要选择后续调查方向'}
const status: R={FOUND:'已实际查到',NOT_FOUND:'本案允许范围内查询无结果',NOT_QUERIED:'未查询',QUERY_FAILED:'查询失败',OUT_OF_SCOPE:'范围拒绝',DUPLICATE_REUSED:'复用已查记录',NEEDS_HUMAN:'调查资料待人工核验',SKIPPED:'未调用Agent',INVESTIGATION_INCOMPLETE:'调查未完成'}
const actions: R={REQUEST_COMPLETION_PROOF:'请仓库提供可核验的完工凭证与数量',VERIFY_RELATION:'请财务与仓库核实申请、SKU及作业关联',REVIEW_AUTHORIZATION:'请有权限人员核验正式授权材料',COMPARE_VERSIONS:'人工比较来源与采用版本',HUMAN_REVIEW:'回到异常协同，由人工决定补证、接纳与复核'}
const gaps: R={AMBIGUOUS_CANDIDATE_OVERFLOW:'候选资料多于剩余查询额度，尚未完成选择',COMPLETION_EVIDENCE_MISSING:'当前采用版本缺少完工数量',QUANTITY_CONFLICT_REQUIRES_HUMAN:'收费数量与当前采用数量不一致，仍需人工核实',FORMAL_AUTHORIZATION_NOT_ESTABLISHED:'草案或原型确认不能证明正式收费授权',DETERMINISTIC_RESOURCE_LIMIT:'已到确定性查询资源上限'}
const value=(v:any)=>v===null?'未提供':typeof v==='boolean'?(v?'是':'否'):String(v)
export default function ShadowInvestigation({view,user,api,onRecord}:{view:R,user:R,api:(path:string,body?:R)=>Promise<R>,onRecord:(id:string)=>void}){
 const [opened,setOpened]=useState(false),[preview,setPreview]=useState<R|null>(null),[result,setResult]=useState<R|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[why,setWhy]=useState('人工检查本案候选证据缺口，不改变正式业务结果')
 const generation=useRef(0)
 useEffect(()=>{generation.current++;setOpened(false);setPreview(null);setResult(null);setError('');setBusy(false);return()=>{generation.current++}},[view.case.object_id,view.input.id,user.id])
 async function task(fn:()=>Promise<void>){const g=++generation.current;setBusy(true);setError('');try{await fn()}catch(e){if(g===generation.current){const code=(e as any).info?.code;setError(({STALE_INVESTIGATION_INPUT:'输入或来源版本已变化，请刷新调查后重新核对',INVESTIGATION_BUSY:'另一条调查仍在执行，请稍后手动操作',INVESTIGATION_RATE_LIMIT:'已到每分钟10次离线调查上限，请稍后再试',ROLE_FORBIDDEN:'当前职责不能执行影子调查'} as R)[code]||(e as Error).message)}}finally{if(g===generation.current)setBusy(false)}}
 async function load(){setOpened(true);await task(async()=>{const g=generation.current;const p=await api('/investigations/'+view.case.object_id);if(g===generation.current){setPreview(p);setResult(p.history[0]||null)}})}
 async function start(){if(!preview)return;await task(async()=>{const g=generation.current;const r=await api('/investigations/'+view.case.object_id,{expected_input_id:preview.input_version_id,expected_bundle_hash:preview.bundle_hash,provider:'mock',reason:why});const p=await api('/investigations/'+view.case.object_id);if(g===generation.current){setResult(r);setPreview(p)}})}
 async function history(id:string){await task(async()=>{const g=generation.current;const r=await api('/investigation-records/'+id);if(g===generation.current)setResult(r)})}
 if(!['FINANCE','SUPERVISOR'].includes(user.role))return <p>影子调查仅供财务与主管查看。仓库仍通过异常协同提交凭证。</p>
 const shown=result||preview,refs=shown?.evidence_references||[],trace=shown?.tool_trace||[]
 return <section className="shadow-panel" aria-label="AI辅助调查（试验）"><div className="section-actions"><button type="button" onClick={load} disabled={busy}>AI辅助调查（试验）</button>{opened&&<button type="button" onClick={()=>{generation.current++;setOpened(false);setBusy(false)}}>关闭影子调查</button>}</div>
 {opened&&<><h3>受控影子调查 · 离线 Mock</h3><p className="warn">此功能处于影子测试阶段。调查结果不改变正式稽核、证据接纳、费用金额或工单状态。AI建议仅供人工参考，不代表收费批准。</p>
 {error&&<p role="alert" className="error">{error}。仍可关闭此面板并通过原异常协同处理。</p>}{busy&&<p role="status">正在读取本案来源与查询记录…</p>}
 {preview&&<><p>当前正式规则：<strong>{preview.rules.audit_result}</strong>；输入版本 <code>{preview.input_version_id}</code></p><p>调查判断：{reason[preview.router.skip_reason||preview.router.trigger_reason]||preview.router.decision}</p>
 <p>共享预算：最多 {preview.limits.max_queries} 次查询 / {preview.limits.max_records} 个不同记录 / 深度 {preview.limits.max_depth}；B2已查 {preview.b2.query_count} 次，剩余 {preview.b2.remaining_queries} 次。Agent最多使用剩余额度。</p>
 <p>正式状态独立；原型中没有真实模型入口，不读取旧密钥。候选超额时另有B2有界扫描实验对照，不能把Mock选择当成智能优势。</p>
 {user.role==='FINANCE'&&<form onSubmit={e=>{e.preventDefault();start()}}><label>影子调查原因<input aria-label="影子调查原因" value={why} onChange={e=>setWhy(e.target.value)} minLength={4} maxLength={500} required/></label><button disabled={busy}>{preview.router.eligible?'运行离线模拟影子调查':'保存B2与跳过记录（不运行Agent）'}</button></form>}
 <div className="section-actions"><button type="button" disabled={busy} onClick={load}>刷新调查与历史（不调用模型）</button></div>
 <h4>影子结果历史</h4>{preview.history.length===0?<p>尚无保存的调查。浏览与刷新不会自动启动调查。</p>:<ul>{preview.history.map((r:R)=><li key={r.investigation_id}><button className="link" type="button" disabled={busy} onClick={()=>history(r.investigation_id)}>{r.investigation_id} · {status[r.status]||r.status} · {r.stale?'已过期':'对应当前资料包'}</button> · {r.actor_id} · {r.at}</li>)}</ul>}
 </>}
 {shown&&<><h4>{result?'已保存调查结果':'本次B2预查结果（尚未保存）'}</h4>{result&&<p>调查 <code>{result.investigation_id}</code> · {status[result.status]} · {result.model_metadata.real_model_status}</p>}
 {result?.stale&&<p className="error">历史调查已过期：案件输入或允许的来源版本已变化，不能当作当前有效结论。</p>}
 {result?.error_code&&<p role="alert" className="error">调查未完成：{result.error_code}。未生成成功业务结论，正式规则与工单保留。</p>}
 <h4>仍待核验</h4><ul>{(result?.missing_evidence||preview?.b2.gaps||[]).map((g:string)=><li key={g}>{gaps[g]||g}</li>)}</ul>
 <h4>冲突证据</h4><ul>{(result?.conflicting_evidence||preview?.b2.gaps.filter((g:string)=>g.includes('CONFLICT'))||[]).map((g:string)=><li key={g}>{gaps[g]||g}</li>)}</ul><p>没有列出冲突不代表收费已获批准；仍以当前规则和人工核验为准。</p>
 <h4>候选关联（未绑定）</h4><ul>{(shown.candidate_relationships||[]).map((r:R)=><li key={r.source_version_id}><button type="button" className="link" onClick={()=>onRecord(r.source_version_id)}>{r.source_version_id}</button>：{r.status==='CANDIDATE_SAME_REQUEST_SKU'?'申请与SKU字段相同的候选；操作关系及收费归属仍待核验':'关联不匹配或未知，不能自动采用'}。不代表正式授权。</li>)}</ul>
 <h4>固定流程补证提示（非模型结论）</h4><ul>{(result?.missing_evidence||preview?.b2.gaps||[]).map((g:string)=><li key={g}>{g==='COMPLETION_EVIDENCE_MISSING'?'仓库：提供本申请/SKU/作业对应的实际完成数量、完成时间和可核验凭证；财务决定是否接纳。':g==='QUANTITY_CONFLICT_REQUIRES_HUMAN'?'仓库：核实哪一版作业数量正确；财务：对照收费数量、原始与修订版本，保留冲突，不自动修改金额。':g==='FORMAL_AUTHORIZATION_NOT_ESTABLISHED'?'财务与有权限的业务负责人：核验已签认的适用授权；草案或原型确认不能替代。':'财务：先核实候选与当前费用的申请、SKU及操作关系；查询额度不足时保留未查项，必要时发起人工补证。'}</li>)}</ul>
 <h4>只读工具轨迹（{trace.length}次）</h4><div className="table-wrap"><table><thead><tr><th>工具 / 精确版本</th><th>查询状态</th><th>时间 / 限制</th></tr></thead><tbody>{trace.map((t:R)=><tr key={t.query_id}><td>{t.tool}<small>{t.arguments.record_id}</small></td><td>{status[t.status]||t.status}<small>{t.query_attempted?'已执行范围内查询':'未执行新查询'}</small></td><td>{t.at}<small>{t.reason}</small></td></tr>)}</tbody></table></div>
 <details><summary>字段级来源引用（{refs.length}项；来源核验不等于业务批准）</summary><div className="table-wrap"><table><thead><tr><th>来源 / 版本 / 字段</th><th>实际值</th><th>核验边界</th></tr></thead><tbody>{refs.map((e:R)=><tr key={e.evidence_id}><td><button className="link" type="button" onClick={()=>onRecord(e.source_version_id)}>{e.source_type} · {e.source_version_id}</button><small>{e.field}</small></td><td>{value(e.value)}</td><td>源字段已核验；关系与授权待人工确认<small>{e.evidence_id.slice(0,12)} · {e.query_id}</small></td></tr>)}</tbody></table></div></details>
 {result&&<><h4>候选下一步</h4><ul>{result.recommended_next_actions.map((a:string)=><li key={a}>{actions[a]||a}</li>)}</ul><p>Mock协议步骤 {result.model_metadata.mock_steps}；真实模型调用 {result.cost.real_model_calls}；本轮实际API费用 $0；真实Token、模型估算费用和供应商账单均未验证，不能据此推算真实运行成本。</p><ul>{result.limitations.map((s:string)=><li key={s}>{s}</li>)}</ul></>}
 </>}
 </>}
 </section>
}
