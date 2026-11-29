type R=Record<string,any>
const object=(value:any):value is R=>value!==null&&typeof value==='object'&&!Array.isArray(value)
const required:R={FINANCE:['open_ticket','review_case','create_request'],WAREHOUSE:['submit_evidence','create_work'],SUPERVISOR:['close_ticket','activate_quote'],ADMIN:['create_account','create_business_backup']}
export function validConfiguration(catalog:any,capabilities:any,role:string){
 if(!object(catalog)||!object(capabilities)||!required[role]||!Object.keys(capabilities).length)return false
 if(!['customer','quote','request','work','draft','imported','case','ticket'].every(k=>Array.isArray(catalog[k])))return false
 return required[role].every((k:string)=>object(capabilities[k]))&&Object.values(capabilities).every((cap:any)=>object(cap)&&object(cap.fields)&&object(cap.fields.properties)&&Object.values(cap.fields.properties).every(object)&&Array.isArray(cap.fields.required||[])&&(cap.fields.required||[]).every((key:string)=>object(cap.fields.properties[key])))&&(role!=='FINANCE'||object(capabilities.open_ticket.fields.properties.assignee))
}
