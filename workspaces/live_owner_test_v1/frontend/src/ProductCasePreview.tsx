import { useRef } from 'react'
import CaseWorkbench from './CaseWorkbench'
import { QuoteApplicability } from './QuoteApplicability'
import snapshot from './product-case-snapshot.json'
import usePreviewFrame from './usePreviewFrame'
import './product-case-preview.css'

const exampleCase = snapshot.case
const casePath = '/workbench/' + encodeURIComponent(exampleCase.id)
const sources: Record<string, unknown> = snapshot.sources
const user = { id: exampleCase.owner_id, role: 'SUPERVISOR' }

async function readExample(path: string, body?: Record<string, unknown>) {
  if (body !== undefined) throw new Error('试用预览仅供查看。')
  if (path === casePath) return exampleCase
  if (path === '/rag/status') return { offline_business_queries: true }

  const prefix = casePath + '/sources/'
  if (path.startsWith(prefix)) {
    const id = decodeURIComponent(path.slice(prefix.length))
    if (Object.hasOwn(sources, id)) return sources[id]
  }
  throw new Error('该记录未包含在预览中。')
}

export default function ProductCasePreview() {
  const content = usePreviewFrame()
  const quote = useRef<HTMLDialogElement>(null)

  return <main ref={content} className="business-shell product-case-preview">
    <div className="content">
      <header><h1>稽核案件</h1></header>
      <CaseWorkbench
        business
        previewSubject={exampleCase.id}
        api={readExample}
        user={user}
        revision={0}
        configuration="READY"
        configurationMessage=""
        actionBusy={false}
        canCommand={() => false}
        onAction={async () => { throw new Error('试用预览仅供查看。') }}
        onSource={() => {}}
        onHandoff={() => {}}
        onGo={module => { if (module === 'contracts') quote.current?.showModal() }}
      />
    </div>
    <dialog ref={quote} className="case-assist" aria-labelledby="preview-quote-title">
      <header>
        <h2 id="preview-quote-title">报价历史与适用政策</h2>
        <button className="link" onClick={() => quote.current?.close()}>关闭</button>
      </header>
      <div className="case-assist-body"><QuoteApplicability data={snapshot.quote}/></div>
    </dialog>
  </main>
}
