type Column = {index:number;label:string;suggestions:Record<string,string[]>}
type Sheet = {file:string;sheet:string;table:string|null;suggested_table:string|null;columns:Column[]}
type Table = {id:string;label:string;fields:string[];required:string[];field_labels:Record<string,string>}
export type FileInspection = {sheets:Sheet[];tables:Table[];errors:{file:string;message:string}[]}
export type SheetSelection = {table:string;columns:Record<number,string>}
export type Selections = Record<string,SheetSelection>

export const sheetKey=(sheet:Sheet)=>JSON.stringify([sheet.file,sheet.sheet])

export function importStructure(report:FileInspection,selections:Selections){
 const counts=new Map<string,number>()
 let remaining=0
 const mappings=[]
 for(const sheet of report.sheets){
  const selection=selections[sheetKey(sheet)]
  const table=report.tables.find(t=>t.id===(sheet.table||selection?.table))
  if(!table){remaining++;continue}
  counts.set(table.id,(counts.get(table.id)||0)+1)
  const fields=sheet.columns.map(c=>table.fields.includes(c.label)?c.label:selection?.columns[c.index]||'')
  if(fields.some(f=>!f)||new Set(fields).size!==fields.length||table.required.some(f=>!fields.includes(f)))remaining++
  const columns=sheet.columns.filter(c=>!table.fields.includes(c.label)&&selection?.columns[c.index]).map(c=>({index:c.index,field:selection.columns[c.index]}))
  if(!sheet.table||columns.length)mappings.push({file:sheet.file,sheet:sheet.sheet,table:table.id,columns})
 }
 const missing=report.tables.filter(t=>!counts.get(t.id))
 const duplicates=report.tables.filter(t=>(counts.get(t.id)||0)>1)
 return {mappings,missing,duplicates,remaining,ready:!missing.length&&!duplicates.length&&!remaining&&!report.errors.length}
}

export default function ImportFileMapping({report,selections,onChange,disabled}:{report:FileInspection;selections:Selections;onChange:(s:Selections)=>void;disabled:boolean}){
 const structure=importStructure(report,selections)
 return <section className="import-mapping" aria-label="文件识别结果">
  <h3>文件识别结果</h3>
  {report.errors.map((i,n)=><p role="alert" className="error" key={n}>{i.file} 无法读取，请检查文件格式或替换文件。</p>)}
  {structure.missing.length>0&&<p>还缺 {structure.missing.map(t=>t.label).join('、')}</p>}
  {structure.duplicates.length>0&&<p className="error" role="alert">重复业务表 {structure.duplicates.map(t=>t.label).join('、')}。请移除重复来源。</p>}
  {structure.ready?<p role="status">已识别所需业务表，可以校验。</p>:<p>先补齐业务表和必填列，再校验数据。表头建议由本地匹配生成。</p>}
  {report.sheets.length>0&&<details className="import-recognized" open={structure.remaining>0||undefined}>
   <summary>识别明细（{report.sheets.length} 张表）</summary>
   {report.sheets.map(sheet=>{
   const key=sheetKey(sheet), selection=selections[key], table=report.tables.find(t=>t.id===(sheet.table||selection?.table))
   const unknown=table?sheet.columns.filter(c=>!table.fields.includes(c.label)):[]
   const fields=table?sheet.columns.map(c=>table.fields.includes(c.label)?c.label:selection?.columns[c.index]).filter(Boolean):[]
   const missing=table?.required.filter(f=>!fields.includes(f))||[]
   const duplicates=new Set(fields).size!==fields.length
   const needsMapping=!table||unknown.length>0||missing.length>0
   return <details className="import-sheet" key={key} open={needsMapping||undefined}>
    <summary>{table?.label||sheet.sheet}{needsMapping?' · 核对映射':''}</summary>
    <p>来源 {sheet.file} / {sheet.sheet}</p>
    {!sheet.table&&<label>业务表<select aria-label={'业务表 '+sheet.sheet} value={selection?.table||''} disabled={disabled} onChange={e=>onChange({...selections,[key]:{table:e.target.value,columns:{}}})}>
     <option value="">请选择</option>{report.tables.map(t=><option value={t.id} key={t.id}>{t.label}{sheet.suggested_table===t.id?'（建议）':''}</option>)}
    </select></label>}
    {missing.length>0&&<p>必填字段尚未匹配：{missing.map(f=>table?.field_labels[f]||f).join('、')}</p>}
    {duplicates&&<p className="error" role="alert">同一个业务字段只能对应一列，请调整映射。</p>}
    {table&&unknown.map(column=>{
     const candidates=column.suggestions[table.id]||[]
     return <label key={column.index}>第 {column.index} 列 · {column.label||'空表头'}
      <select aria-label={'映射列 '+column.label} value={selection?.columns[column.index]||''} disabled={disabled} onChange={e=>onChange({...selections,[key]:{table:table.id,columns:{...selection?.columns,[column.index]:e.target.value}}})}>
       <option value="">请选择对应字段</option>{table.fields.map(f=><option value={f} key={f}>{table.field_labels[f]||f}（{f}）{candidates.includes(f)?' · 建议':''}</option>)}
      </select>
     </label>
    })}
   </details>
   })}
  </details>}
 </section>
}
