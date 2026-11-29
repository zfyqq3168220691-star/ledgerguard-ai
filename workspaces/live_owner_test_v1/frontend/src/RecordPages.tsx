import {useState,type ReactNode} from 'react'

export const recordPageSize=10

export function RecordPager({offset,total,onChange,label,disabled=false,pageSize=recordPageSize,previous='上一页',next='下一页'}:{
 offset:number
 total:number
 onChange:(offset:number)=>void
 label:string
 disabled?:boolean
 pageSize?:number
 previous?:string
 next?:string
}){
 return <div className="pagination" role="group" aria-label={label+'分页'}>
  <button type="button" disabled={disabled||offset===0} onClick={()=>onChange(Math.max(0,offset-pageSize))}>{previous}</button>
  <span aria-live="polite">第 {Math.floor(offset/pageSize)+1} 页 · 共 {total} 条 · 每页 {pageSize} 条</span>
  <button type="button" disabled={disabled||offset+pageSize>=total} onClick={()=>onChange(offset+pageSize)}>{next}</button>
 </div>
}

export default function RecordPages<T>({items,pageSize,label,render}:{
 items:T[]
 pageSize?:number
 label:string
 render:(items:T[])=>ReactNode
}){
 const [offset,setOffset]=useState(0)
 if(!pageSize||items.length<=pageSize)return render(items)

 const pages=Math.ceil(items.length/pageSize)
 const page=Math.min(Math.floor(offset/pageSize),pages-1)
 const start=page*pageSize
 return <>
  {render(items.slice(start,start+pageSize))}
  <RecordPager offset={start} total={items.length} label={label} pageSize={pageSize} onChange={setOffset}/>
 </>
}
