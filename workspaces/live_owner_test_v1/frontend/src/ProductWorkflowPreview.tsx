import { useState } from 'react'
import { ArchiveList, archiveTitles, type ArchiveKind } from './BusinessArchive'
import CaseWorkbench from './CaseWorkbench'
import { FinanceList } from './FinanceViews'
import snapshot from './product-workflow-snapshot.json'
import usePreviewFrame from './usePreviewFrame'
import './product-workflow-preview.css'

type Stage = 'archive' | 'audit' | 'collaboration' | 'handoff'
type Role = keyof typeof snapshot.views
type SourceKind = ArchiveKind | 'batch'

const stages: { id: Stage; name: string; description: string }[] = [
  { id: 'archive', name: '准备业务资料', description: '报价、申请、履约及导入' },
  { id: 'audit', name: '稽核账单', description: '核对费用及其计费依据' },
  { id: 'collaboration', name: '处理异常', description: '按责任人补证与复核' },
  { id: 'handoff', name: '准备结果交接', description: '检查账期及交接条件' },
]

const roles: { id: Role; label: string; first: number }[] = [
  { id: 'finance', label: '财务', first: 0 },
  { id: 'warehouse', label: '仓库', first: 3 },
  { id: 'supervisor', label: '主管', first: 7 },
]

const steps: { role: Role; title: string; status: string; next: string }[] = [
  { role: 'finance', title: '指派仓库补证', status: '待仓库补证', next: '仓库核对作业并提交完工凭证' },
  { role: 'warehouse', title: '提交凭证', status: '待财务审核', next: '财务核对完工数量与凭证' },
  { role: 'finance', title: '退回凭证', status: '待仓库补交', next: '仓库按退回原因补齐实际完成件数' },
  { role: 'warehouse', title: '补交凭证', status: '待财务审核', next: '财务审核补交的凭证和完工数量' },
  { role: 'finance', title: '接纳证据', status: '待重新稽核', next: '财务按新证据版本重跑规则' },
  { role: 'finance', title: '重新稽核', status: '待财务复核', next: '财务核对新一轮稽核结果' },
  { role: 'finance', title: '保存复核意见', status: '待主管结案', next: '主管核对采用的证据和复核意见' },
  { role: 'supervisor', title: '主管结案', status: '已结案', next: '处理记录归档' },
]

const archive = snapshot.archive
const charge = snapshot.charge
const name = archive.customer.data.name
const formatTime = (value: string) => new Date(value).toLocaleString('zh-CN', {
  month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
})
const displayStatus = (value: unknown) => value === 'IMPORTED_UNVERIFIED'
  ? '待稽核'
  : value === 'DRAFT' ? '待检查' : String(value ?? '未登记')

function ArchivePreview() {
  const [kind, setKind] = useState<SourceKind>('quote')
  const [expanded, setExpanded] = useState(false)
  const select = (key: SourceKind) => { setKind(key); setExpanded(false) }
  const records = {
    customer: archive.customer,
    quote: { ...archive.quote, archive: { customer_name: name, quotation: { state: 'APPLICABLE' } } },
    request: { ...archive.request, archive: { customer_name: name }, billing: { work_id: archive.work.object_id } },
    work: { ...archive.work, archive: { customer_name: name, request_id: archive.request.object_id, requested_qty: archive.request.data.requested_qty } },
  }
  const details = {
    customer: [['客户', name], ['关联仓库', charge.warehouse_id]],
    quote: [['报价版本', 'V' + archive.quote.version], ['贴标单价', archive.quote.data.unit_price + ' USD/件'],
      ['生效范围', archive.quote.data.valid_from + ' 至 ' + archive.quote.data.valid_to]],
    request: [['服务申请', archive.request.data.sho_id], ['申请数量', archive.request.data.requested_qty + ' 件'], ['SKU', archive.request.data.sku]],
    work: [['作业编号', archive.work.data.operation_id], ['初次导入时的完工数量', archive.work.data.completed_qty ?? '未提供']],
  }

  return <>
    <div className="replay-controls" role="group" aria-label="业务来源">
      {(Object.keys(archiveTitles) as ArchiveKind[]).map(key => <button type="button" key={key}
        aria-pressed={kind === key} onClick={() => select(key)}>{archiveTitles[key]}</button>)}
      <button type="button" aria-pressed={kind === 'batch'} onClick={() => select('batch')}>数据导入</button>
    </div>
    {kind === 'batch' ? <article className="replay-record">
      <h3>已提交导入批次</h3>
      <p>{archive.batch.files.length} 个文件 · {archive.batch.counts.accepted} 行已导入</p>
      <details><summary>查看导入文件</summary><ul>{archive.batch.files.map(file => <li key={file}>{file}</li>)}</ul></details>
    </article> : <>
      <ArchiveList kind={kind} items={[records[kind]]} total={1}
        onRecord={() => setExpanded(open => !open)}
        onGo={module => select(module === 'work' ? 'work' : 'request')}
        onCustomerQuotes={() => select('quote')}
        actions={() => null} />
      {expanded && <article className="replay-record" aria-label={archiveTitles[kind] + '详情'}>
        <dl>{details[kind].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      </article>}
    </>}
  </>
}

function AuditPreview() {
  const [expanded, setExpanded] = useState(true)
  return <>
    <FinanceList kind="imported" records={[charge]} total={1} customers={[archive.customer]}
      pretty={displayStatus} onOpen={() => setExpanded(open => !open)}
      actions={() => <button className="link" aria-expanded={expanded} onClick={() => setExpanded(open => !open)}>查看首次稽核</button>} />
    {expanded && <article className="replay-record" aria-label="首次稽核结果">
      <h3>完工凭证待补充</h3>
      <dl><div><dt>绑定报价</dt><dd>{archive.quote.data.unit_price} USD/件 · V{archive.quote.version}</dd></div>
        <div><dt>导入金额</dt><dd>{charge.data.amount_ex_tax} {charge.data.currency}</dd></div>
        <div><dt>收费数量</dt><dd>{charge.data.fee_qty} 件</dd></div>
        <div><dt>首次稽核完工数量</dt><dd>未提供</dd></div></dl>
      <details><summary>规则明细（{snapshot.initialAudit.findings.length}）</summary>
        {snapshot.initialAudit.findings.map(finding => <p key={finding.code}>{finding.explanation}</p>)}</details>
    </article>}
  </>
}

function HandoffPreview() {
  const [expanded, setExpanded] = useState(false)
  const handoff = snapshot.handoff
  return <>
    <FinanceList kind="billing_period" records={[snapshot.period]} total={1}
      customers={[{ object_id: snapshot.period.customer_id, display_name: handoff.customer }]}
      pretty={displayStatus} onOpen={() => setExpanded(open => !open)} actions={() => null} />
    {expanded && <p className="period-preview-summary">费用 {snapshot.period.preparation.charge_count} 笔 · 阻断 {snapshot.period.preparation.blocker_count} 项 · 已确认内部资料准备完成</p>}
    <article className="replay-record">
      <h3>已交接记录</h3>
      <p>{handoff.customer} · {handoff.source} · {handoff.scope.period_start} 至 {handoff.scope.period_end}</p>
      <dl className="replay-handoff"><div><dt>生成交接包</dt><dd>{formatTime(handoff.generated)}</dd></div>
        <div><dt>文件已导出</dt><dd>{formatTime(handoff.exported)}</dd></div>
        <div><dt>回执已登记</dt><dd>{formatTime(handoff.received)}</dd></div></dl>
      <details><summary>查看交接包 V{handoff.version}</summary>
        <p>{handoff.id}</p><ul>{handoff.files.map(file => <li key={file}>{file}</li>)}</ul>
      </details>
    </article>
  </>
}

function CaseArchive({ role }: { role: Role }) {
  const view = snapshot.views[role]
  const path = '/workbench/' + encodeURIComponent(view.id)
  const sources: Record<string, unknown> = view.sources
  async function read(pathname: string) {
    if (pathname === path) return { ...view, business_actions: [] }
    if (pathname === '/rag/status') return { offline_business_queries: true }
    if (pathname.startsWith(path + '/sources/')) {
      const source = decodeURIComponent(pathname.slice(path.length + '/sources/'.length))
      if (Object.hasOwn(sources, source)) return sources[source]
    }
    throw new Error('该记录未包含在预览中。')
  }

  return <CaseWorkbench key={role} business previewSubject={view.id} api={read}
    user={{ id: role, role: role.toUpperCase() }} revision={0}
    configuration="READY" configurationMessage="" canCommand={() => false} actionBusy={false}
    onAction={async () => { throw new Error('案件归档仅供查看。') }}
    onSource={() => {}} onHandoff={() => {}} onGo={() => {}} />
}

function CollaborationPreview() {
  const [selected, setSelected] = useState(0)
  const [archiveOpened, setArchiveOpened] = useState(false)
  const step = steps[selected]
  const history = snapshot.steps[selected]
  const role = roles.find(option => option.id === step.role)!
  const view = snapshot.views[step.role]
  const materials = view.candidate_materials
  const material = selected >= 1 && selected <= 4 ? materials[selected >= 3 ? 1 : 0] : undefined
  const returnReason = snapshot.steps[2].reason
  const adopted = view.input_versions.at(-1)!

  return <>
    <div className="replay-controls" role="group" aria-label="岗位视角">
      {roles.map(option => <button type="button" key={option.id} aria-pressed={step.role === option.id}
        onClick={() => setSelected(option.first)}>{option.label}</button>)}
    </div>
    <div className="case-replay">
      <ol aria-label="案件处理时间线">
        {steps.map((event, index) => <li key={event.title}>
          <button type="button" aria-current={selected === index ? 'step' : undefined} onClick={() => setSelected(index)}>
            <span className="replay-timeline-dot" aria-hidden="true" />
            <span>{event.title}<small>{roles.find(option => option.id === event.role)?.label}</small></span>
          </button>
        </li>)}
      </ol>
      <article key={selected} className="replay-record replay-event" aria-label="当前处理记录">
        <header><span>{role.label} · {formatTime(history.at)}</span><strong data-state={selected === 7 ? 'closed' : selected === 2 ? 'returned' : 'current'}>{step.status}</strong></header>
        <h3>{step.title}</h3>
        <p>{history.reason}</p>
        {selected === 3 && <p className="replay-hint">退回原因　{returnReason}</p>}
        {material && <dl aria-label="本次提交的完工凭证">
          <div><dt>凭证编号</dt><dd>{material.document}</dd></div>
          <div><dt>实际完成件数</dt><dd>{material.qty == null ? '未提供' : material.qty + ' 件'}</dd></div>
          <div><dt>处理状态</dt><dd>{selected === 2 ? '已退回' : selected === 4 ? '已接纳' : '待审核'}</dd></div>
        </dl>}
        {selected >= 4 && <details>
          <summary>{selected === 4 ? '查看采用的凭证版本' : '查看稽核版本依据'}</summary>
          <dl>
            <div><dt>采用凭证</dt><dd>{materials[1].document} · {adopted.completed_qty} 件</dd></div>
            <div><dt>当前输入</dt><dd>{history.input}</dd></div>
            {selected >= 5 && <div><dt>重新稽核记录</dt><dd>{history.run[1]}</dd></div>}
          </dl>
        </details>}
        <footer>
          <p>{selected < steps.length - 1 ? '下一步　' : ''}{step.next}</p>
          {selected < steps.length - 1 && <button type="button" className="link"
            onClick={() => setSelected(selected + 1)}>查看下一步 →</button>}
        </footer>
      </article>
    </div>
    <details className="replay-case-archive" onToggle={event => setArchiveOpened(event.currentTarget.open)}>
      <summary>打开归档案件 · {role.label}视角</summary>
      {archiveOpened && <CaseArchive role={step.role} />}
    </details>
  </>
}

function ExceptionOverview() {
  return <article className="replay-record workflow-exception" aria-labelledby="exception-overview-title">
    <h3 id="exception-overview-title">首次稽核缺少完工数量</h3>
    <ol aria-label="异常处理路径" className="workflow-role-path">
      <li><small>财务</small><strong>指派补证</strong></li>
      <li><small>仓库</small><strong>提交完工凭证</strong></li>
      <li><small>财务</small><strong>审核凭证并重新稽核</strong></li>
      <li><small>主管</small><strong>复查并结案</strong></li>
    </ol>
    <footer>
      <span className="workflow-return"><span aria-hidden="true">↶</span> 凭证不齐时退回仓库补交</span>
      <a href="/product-v6/#collaboration" target="_parent">查看岗位协同回放 →</a>
    </footer>
  </article>
}

export default function ProductWorkflowPreview({ collaboration }: { collaboration: boolean }) {
  const content = usePreviewFrame()
  const [stage, setStage] = useState<Stage>('collaboration')

  return <main ref={content} className="business-shell product-case-preview workflow-preview">
    <div className="workflow-header">
      <h1>{collaboration ? '异常协同回放' : '业务总览'}</h1>
      <span>LedgerGuard</span>
    </div>
    {collaboration ? <div className="workflow-body">
      <div className="workflow-heading"><h2>贴标费补证与结案</h2><p>{name} · {charge.warehouse_id} · 计费日 {charge.data.charge_date}</p></div>
      <CollaborationPreview />
    </div> : <div className="workflow-body workflow-overview">
      <div className="workflow-heading"><h2>一笔仓储费用怎么处理完</h2>
        <p>{name} · {charge.warehouse_id} · 贴标费</p></div>
      <nav aria-label="仓储费用处理流程" className="workflow-navigation">
        <ol className="workflow-stages">
          {stages.map((item, index) => <li key={item.id}>
            <button type="button" aria-current={stage === item.id ? 'step' : undefined}
              aria-controls="workflow-stage-content" onClick={() => setStage(item.id)}>
              <span aria-hidden="true" className="workflow-step-number">{index + 1}</span>
              <span><strong>{item.name}</strong><small>{item.description}</small></span>
            </button>
          </li>)}
        </ol>
      </nav>
      <section key={stage} id="workflow-stage-content" className="workflow-view"
        aria-label={stages.find(item => item.id === stage)?.name}>
        {stage === 'archive' && <ArchivePreview />}
        {stage === 'audit' && <AuditPreview />}
        {stage === 'handoff' && <HandoffPreview />}
        {stage === 'collaboration' && <ExceptionOverview />}
      </section>
    </div>}
  </main>
}
