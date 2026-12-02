import {useEffect,useRef} from 'react'
import {SourceValue} from './AgentBatchWorkbench'
type R=Record<string,any>
export default function RelatedRecordDialog({view,onClose}:{view:R,onClose:()=>void}){
 const dialog=useRef<HTMLDialogElement>(null)
 useEffect(()=>{dialog.current?.showModal()},[])
 const r=view.record
 const names:R={customer:'客户档案',work:'履约记录',quote:'合同报价',request:'服务申请',draft:'费用草稿',imported:'费用记录',billing_period:'账期资料'}
 return <dialog ref={dialog} className="related-record-dialog" aria-label="关联业务依据" onCancel={event=>{event.preventDefault();onClose()}}>
  <header><div><h2>{names[r.kind]||'业务记录'}</h2><p>{r.display_name||r.data.name||r.data.operation_id||r.object_id} · V{r.version}</p></div><button type="button" className="link" onClick={onClose}>关闭关联依据</button></header>
  <SourceValue value={r.data}/>
 </dialog>
}
