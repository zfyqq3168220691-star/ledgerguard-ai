"""Versioned synthetic file handoff. Receipts never execute financial commands."""
import base64,csv,hashlib,io,json,re,sqlite3
from calendar import monthrange
from collections import defaultdict
from datetime import date,datetime,timezone,timedelta
from typing import Literal
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
from pydantic import Field,model_validator,ValidationError
from fastapi import Request,Query,HTTPException
from fastapi.responses import Response
from . import core as c,schemas as m,upstream as u,audit,coverage,disposition,operations

POLICY='synthetic-file-handoff-v1';SCHEMA='handoff-1.0'
RECIPIENTS={'SIM-WMS':'模拟仓库业务岗位','SIM-FINANCE':'模拟财务系统岗位'}
Purpose=Literal['VERIFIED_RESULT','REQUEST_EVIDENCE','REQUEST_INVESTIGATION','NO_FURTHER_ACTION']
Status=Literal['REPORTED_RECEIVED','REJECTED','RESUBMIT_REQUESTED','PENDING']
FIELDS=['handoff_item_id','package_id','package_version','source_record_type','source_record_id','customer_id','warehouse_id','service_request_id','work_event_id','charge_id','audit_case_id','coverage_finding_id','finding_type','business_status','handoff_action_type','current_decision','required_next_action','responsible_role','current_input_version','current_run_id','amount_original','amount_corrected_if_reported','currency','evidence_status','limitations','source_hash']
class Selection(m.Strict):
 source_id:str=Field(max_length=120)
 expected_version:int=Field(ge=1)
 purpose:Purpose
class Prepare(m.Strict):
 customer_id:str=Field(max_length=120)
 warehouse_id:str=Field(max_length=100)
 period_start:date
 period_end:date
 recipient_identifier:Literal['SIM-WMS','SIM-FINANCE']
 items:list[Selection]=Field(min_length=1,max_length=20)
 @model_validator(mode='after')
 def valid(self):
  if self.period_end<self.period_start or len({i.source_id for i in self.items})!=len(self.items):raise ValueError('invalid window or duplicate sources')
  return self
class Create(m.Strict):
 preparation_id:str=Field(max_length=120)
 parent_package_id:str|None=Field(default=None,max_length=120)
 expected_parent_version:int=Field(default=0,ge=0)
class ImportReceipt(m.Strict):
 filename:str=Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.json$')
 content_base64:str=Field(max_length=90000)
class ReceiptItem(m.Strict):
 handoff_item_id:str=Field(max_length=120)
 receipt_status:Status
 reason_code:str=Field(pattern=r'^[A-Z0-9_]{1,60}$')
 reason_text:str=Field(min_length=4,max_length=600)
 declared_execution_status:Literal['NOT_REPORTED','REPORTED_NOT_EXECUTED','REPORTED_EXECUTED']='NOT_REPORTED'
 execution_reference_ids:list[str]=Field(default_factory=list,max_length=5)
 previous_receipt_id:str|None=Field(default=None,max_length=120)
class Receipt(m.Strict):
 receipt_id:str=Field(pattern=r'^[A-Za-z0-9_-]{3,100}$')
 receipt_type:Literal['SIMULATED_EXTERNAL_RECEIPT']
 package_id:str=Field(max_length=120)
 package_version:int=Field(ge=1)
 recipient_identifier:Literal['SIM-WMS','SIM-FINANCE']
 package_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
 external_reference:str=Field(min_length=3,max_length=120)
 receipt_time:datetime
 items:list[ReceiptItem]=Field(min_length=1,max_length=20)
 @model_validator(mode='after')
 def valid(self):
  if self.receipt_time.tzinfo is None or self.receipt_time>datetime.now(timezone.utc)+timedelta(minutes=5):raise ValueError('invalid receipt time')
  if len({x.handoff_item_id for x in self.items})!=len(self.items):raise ValueError('duplicate item')
  return self

def same(a,b):u.same(a,b)
def sha_bytes(b):return hashlib.sha256(b).hexdigest()
def safe_cell(value):
 text='' if value is None else str(value)
 return "'"+text if text.lstrip(' \t\r\n\ufeff').startswith(('=','+','-','@')) else text
def csv_bytes(fields,rows):
 out=io.StringIO(newline='');writer=csv.DictWriter(out,fieldnames=fields,lineterminator='\r\n');writer.writeheader()
 for row in rows:writer.writerow({key:safe_cell(row.get(key)) for key in fields})
 return ('\ufeff'+out.getvalue()).encode('utf-8')
def record_ok(r):return c.sha({k:v for k,v in r.items() if k!='sha256'})==r['sha256']

def capture(db,user,source,purpose):
 """Only authorized existing sources. No invented charge IDs for coverage."""
 dependencies={};errors=[];status='READY_FOR_HANDOFF';refs=[]
 def add(ident):
  if not ident:return None
  r=c.get(db,user,ident)
  if not record_ok(r):c.fail('HANDOFF_SOURCE_HASH_INVALID',422)
  dependencies[r['id']]=r;return r
 add(source['id']);d=source['data']
 row={k:None for k in FIELDS};row.update({'source_record_type':source['kind'],'source_record_id':source['object_id'],'customer_id':source['customer_id'],'warehouse_id':source['warehouse_id'],'handoff_action_type':purpose,'responsible_role':'WAREHOUSE' if purpose=='REQUEST_EVIDENCE' else 'FINANCE','currency':None,'limitations':'仅合成声明；不批准收费、不直接验证外部系统执行；不得合计原额与更正额。'})
 if source['kind']=='case':
  view=audit.view(db,user,source);inp=add(d['input_id']);run=add(d['run_id']);charge=add(d['charge_version_id']);snap=inp['data']['snapshot'];fee=snap['data']['fee_charges'][0]
  for ident in snap['bindings'].values():add(ident)
  if view['stale_sources']:status='STALE';errors.append('来源或报价政策已经变化')
  if view['pending_reaudit']:status='BLOCKED';errors.append('最新输入尚未重新稽核')
  if not all(audit.verify_ref(snap,x) for x in run['data']['result']['evidence']):status='BLOCKED';errors.append('规则字段引用无法验证')
  for ref in run['data']['result']['evidence']:
   dep=add(ref.get('object_version_id'))
   refs.append({**ref,'record_sha256':dep['sha256'] if dep else None})
  review=add(d.get('latest_review_id'));p=disposition.current(db,user,source);correction=None;verification=None
  if p:
   add(p['id'])
   for key in ('decision_id','verification_id','correction_id','closure_id'):add(p['data'].get(key))
   correction=c.raw(db,p['data'].get('correction_id')) if p['data'].get('correction_id') else None
   verification=c.raw(db,p['data'].get('verification_id')) if p['data'].get('verification_id') else None
   if verification:
    vr=add(verification['data'].get('run_id'));vi=add(verification['data'].get('input_id'))
    if vr and not all(audit.verify_ref(vi['data']['snapshot'],x) for x in vr['data']['result']['evidence']):status='BLOCKED';errors.append('更正核验引用失效')
  good_review=bool(review and review['data']['run_id']==run['id'] and review['data']['input_id']==inp['id'] and view['review_summary']['review_status']!='PENDING')
  good_correction=bool(p and p['data']['status'] in ('VERIFIED','CLOSED') and verification and verification['data']['result'] in ('VERIFIED_NO_RULE_ISSUE','HUMAN_DISMISSAL_REVIEWED') and p['data']['input_id']==inp['id'] and p['data']['run_id']==run['id'])
  missing=any(f['code']=='R_MISSING_EVIDENCE' for f in run['data']['result']['findings']) or (good_review and review['data']['decision']=='NEED_MORE_EVIDENCE')
  clean_review=bool(run['data']['result']['audit_result']=='NO_ISSUE_FOUND' and good_review and review['data']['decision'] in ('EVIDENCE_GAP_RESOLVED','REVIEWED_NO_DIFFERENCE'))
  if purpose=='VERIFIED_RESULT' and not (clean_review or good_correction):errors.append('需要当前人工复核或B1已核验处理');status='NEEDS_REVIEW' if status=='READY_FOR_HANDOFF' else status
  if purpose=='REQUEST_EVIDENCE' and not missing:errors.append('当前没有预定义缺证目标，不能伪造补证请求');status='BLOCKED'
  if purpose=='REQUEST_INVESTIGATION':errors.append('费用案件请使用补证请求或已核验结果；本调查类型用于覆盖发现');status='BLOCKED'
  if purpose=='NO_FURTHER_ACTION' and not (d['status'] in ('DISPOSITION_CLOSED','EVIDENCE_GAP_CLOSED') and (good_correction or good_review)):errors.append('没有当前范围的有效结案');status='NEEDS_REVIEW'
  row.update({'service_request_id':fee.get('sho_id'),'work_event_id':fee.get('operation_id'),'charge_id':fee['charge_id'],'audit_case_id':source['object_id'],'finding_type':'|'.join(x['code'] for x in run['data']['result']['findings']) or 'NO_RULE_ISSUE','business_status':d['status'],'current_decision':review['data']['decision'] if review else None,'required_next_action':'请补充完成数量、凭证与准确来源编号；不批准金额。' if purpose=='REQUEST_EVIDENCE' else '请核对本范围处理摘要与引用；接收不代表已执行账务变更。','current_input_version':inp['id'],'current_run_id':run['id'],'amount_original':charge['data']['amount_ex_tax'],'amount_corrected_if_reported':correction['data']['amount_ex_tax'] if correction and good_correction else None,'currency':charge['data']['currency'],'evidence_status':run['data']['result']['audit_result']})
  extra={'correction_id':correction['id'] if correction and good_correction else None,'verification_run_id':verification['data'].get('run_id') if verification and good_correction else None,'source_business_day':fee['charge_date'],'work_object_id':c.raw(db,snap['bindings']['work'])['object_id']}
 else:
  if source['kind']!='coverage_finding':c.fail('HANDOFF_SOURCE_KIND_UNSUPPORTED',422)
  run=add(d['coverage_run_id']);scope=add(run['data']['scope_id']);add(d['work_version_id'])
  if d.get('request_object_id'):add(c.head(db,d['request_object_id'])['id'])
  review=add(d.get('latest_review_id'))
  if not coverage.run_current(db,user,run):status='STALE';errors.append('覆盖来源快照已经变化')
  if not all(coverage.verify_ref(run['data']['snapshot'],x) for x in d['evidence_refs']):status='BLOCKED';errors.append('覆盖字段引用失效')
  for ref in d['evidence_refs']:add(ref['object_version_id']);refs.append(ref)
  if purpose!='REQUEST_INVESTIGATION':status='BLOCKED';errors.append('覆盖发现只允许待核实请求，不生成应收')
  if d['result_category']=='COVERED':status='BLOCKED';errors.append('已覆盖事项请在费用案件完成复核后交接摘要')
  if not review:status='NEEDS_REVIEW' if status=='READY_FOR_HANDOFF' else status;errors.append('需财务先保存当前覆盖核查意见')
  row.update({'service_request_id':d['request_object_id'],'work_event_id':d['operation_id'],'coverage_finding_id':source['object_id'],'finding_type':d['result_category'],'business_status':d['review_status'],'current_decision':review['data']['decision'] if review else None,'required_next_action':'请核实是否有未同步/合并费用、正确归属及尚缺字段；不确认漏收或重复。','current_input_version':run['data']['snapshot_hash'],'current_run_id':run['id'],'evidence_status':d['query_status']})
  extra={'correction_id':None,'verification_run_id':None,'source_business_day':scope['data']['period_start'],'coverage_window_end':scope['data']['period_end'],'candidate_charges':d['candidate_charges'],'query_status':d['query_status'],'source_state':d['source_state'],'work_object_id':d['work_object_id']}
 for r in list(dependencies.values()):
  batch=r['data'].get('import_batch_id')
  if batch:add(c.head(db,batch)['id'])
 # Include original field/value/source coordinates, not just object existence.
 for r in dependencies.values():
  for field,value in r['data'].items():
   if isinstance(value,(dict,list)):continue
   refs.extend(coverage.evidence(r,[field]))
 refs=list({c.canonical(x):x for x in refs}.values())
 frozen={'source_id':source['id'],'purpose':purpose,'records':sorted(dependencies.values(),key=lambda r:r['id']),'row':dict(row),'extra':extra,'refs':refs,'status':status,'errors':errors,'policy':POLICY}
 if len(c.canonical(frozen).encode())>512*1024:c.fail('HANDOFF_SOURCE_SIZE_LIMIT',422)
 row['source_hash']=c.sha(frozen)
 return {'source_object_id':source['object_id'],'source_version_id':source['id'],'purpose':purpose,'status':status,'errors':errors,'row':row,'extra':extra,'references':refs,'snapshot':frozen,'source_hash':row['source_hash']}

def prepare(db,user,f,target):
 customer=u.reference(db,user,f.customer_id,'customer');u.fresh(db,customer)
 if customer['warehouse_id']!=f.warehouse_id:c.fail('HANDOFF_SCOPE_MISMATCH',422)
 items=[]
 for selection in f.items:
  source=c.get(db,user,selection.source_id,('case','coverage_finding'),current=True);same(customer,source)
  if source['version']!=selection.expected_version:c.fail('STALE_HANDOFF_SOURCE')
  item=capture(db,user,source,selection.purpose)
  if not str(f.period_start)<=item['extra']['source_business_day']<=str(f.period_end) or item['extra'].get('coverage_window_end',str(f.period_end))>str(f.period_end):item['status']='BLOCKED';item['errors'].append('来源不在选定交接窗口')
  items.append(item)
 state='READY_FOR_HANDOFF' if all(x['status']=='READY_FOR_HANDOFF' for x in items) else 'STALE' if any(x['status']=='STALE' for x in items) else 'BLOCKED' if any(x['status']=='BLOCKED' for x in items) else 'NEEDS_REVIEW'
 digest=c.sha([POLICY,f.model_dump(mode='json'),items])
 return c.add(db,user,'handoff_preparation',{'selection':f.model_dump(mode='json'),'items':items,'status':state,'snapshot_hash':digest,'policy':POLICY,'financial_approval':'NOT_GRANTED'},customer,{'customer':customer['id'],**{f'source_{i}':x['source_version_id'] for i,x in enumerate(items)}})

def preparation_current(db,user,prep):
 for item in prep['data']['items']:
  source=c.head(db,item['source_object_id'])
  if not source or source['id']!=item['source_version_id']:return False
  try:now=capture(db,user,source,item['purpose'])
  except HTTPException:return False
  if now['source_hash']!=item['source_hash']:return False
 return True

def pack_current(db,user,pack):
 if c.head(db,pack['object_id'])['id']!=pack['id']:return False
 return preparation_current(db,user,c.raw(db,pack['data']['preparation_id']))

def build_files(pack_id,version,user,prep,items,generated_at):
 records=[];refs=[]
 for item in items:
  row={**item['row'],'handoff_item_id':item['object_id'],'package_id':pack_id,'package_version':version};records.append(row)
  for ref in item['references']:
   refs.append({'handoff_item_id':item['object_id'],'object_version_id':ref.get('object_version_id'),'source_record_id':ref.get('source_record_id',ref.get('object_id')),'source_file':ref.get('file'),'sheet':ref.get('sheet'),'row':ref.get('row'),'field':ref.get('field'),'value_json':c.canonical(ref.get('value')),'source_sha256':ref.get('sha256'),'input_or_run_id':row['current_run_id'],'relation_reason':'AUTHORIZED_FROZEN_SOURCE_FOR_'+item['purpose'],'validity':'SNAPSHOT_REFERENCE_VALID_NOT_REAL_AUTHENTICATION'})
 mappings=[{'ledgerguard_field':key,'synthetic_external_field':{'service_request_id':'external_request_ref','work_event_id':'external_operation_ref','charge_id':'external_charge_ref','handoff_action_type':'requested_action','business_status':'review_status'}.get(key,'lg_'+key),'meaning':key,'contract':'SYNTHETIC_ONLY_NOT_VENDOR_API'} for key in FIELDS]
 content={'handoff_records.csv':csv_bytes(FIELDS,records),'source_references.csv':csv_bytes(['handoff_item_id','object_version_id','source_record_id','source_file','sheet','row','field','value_json','source_sha256','input_or_run_id','relation_reason','validity'],refs),'field_mapping.csv':csv_bytes(['ledgerguard_field','synthetic_external_field','meaning','contract'],mappings),'README.txt':('合成交接，不连接真实WMS/ERP。已生成、已导出、报告接收、报告执行与独立业务核验分别记录。\nCSV UTF-8 BOM；危险首字符按单引号安全表示，原值保留在受控来源与value_json。\n原金额与更正金额不得相加；无费用的覆盖发现金额留空。\nmanifest的files仅列其他成员，避免自引用；ZIP字节SHA由服务端元数据提供。\n').encode()}
 manifest={'package_id':pack_id,'package_version':version,'schema_version':SCHEMA,'generated_at':generated_at,'generated_by_role':user['role'],'recipient_system_type':'SIMULATED_EXTERNAL_SYSTEM','recipient_identifier':prep['data']['selection']['recipient_identifier'],'source_scope':{k:prep['data']['selection'][k] for k in ('customer_id','warehouse_id','period_start','period_end')},'business_snapshot_hash':prep['data']['snapshot_hash'],'policy_version':POLICY,'total_records':len(items),'category_counts':{p:sum(x['purpose']==p for x in items) for p in sorted({x['purpose'] for x in items})},'files':{name:sha_bytes(value) for name,value in content.items()},'package_status':'GENERATED_ONLY','simulation':'SYNTHETIC_PACKAGE_NOT_FINANCIAL_AUTHORIZATION','csv_representation':'DANGEROUS_PREFIX_APOSTROPHE_WITH_CANONICAL_JSON_REFERENCE_VALUES'}
 content['manifest.json']=json.dumps(manifest,ensure_ascii=False,indent=2).encode()
 out=io.BytesIO()
 with ZipFile(out,'w',ZIP_DEFLATED) as z:
  for name in sorted(content):
   info=ZipInfo(name,date_time=(1980,1,1,0,0,0));info.compress_type=ZIP_DEFLATED;z.writestr(info,content[name])
 result=out.getvalue()
 if len(result)>2*1024*1024:c.fail('HANDOFF_PACKAGE_SIZE_LIMIT',422)
 return result,manifest

def create(db,user,f,target):
 prep=u.reference(db,user,f.preparation_id,'handoff_preparation')
 if prep['data']['status']!='READY_FOR_HANDOFF':c.fail('HANDOFF_PREPARATION_NOT_READY')
 if not preparation_current(db,user,prep):c.fail('HANDOFF_PREPARATION_STALE')
 parent=u.reference(db,user,f.parent_package_id,'handoff_package') if f.parent_package_id else None
 if parent:
  u.fresh(db,parent);same(prep,parent)
  if parent['version']!=f.expected_parent_version:c.fail('STALE_PACKAGE_VERSION')
  if parent['data']['recipient_identifier']!=prep['data']['selection']['recipient_identifier']:c.fail('HANDOFF_RECIPIENT_CHANGE_REQUIRES_NEW_INTENT',422)
  old_items=items_for(db,user,parent);prior={x['data']['source_object_id'] for x in old_items};work_ids={x['data']['extra']['work_object_id'] for x in old_items}
  if any(x['source_object_id'] not in prior and x['extra']['work_object_id'] not in work_ids for x in prep['data']['items']):c.fail('RESUBMIT_SOURCE_NOT_IN_PARENT',422)
  if pack_current(db,user,parent) and any(x['source_object_id']==old['data']['source_object_id'] and old['data']['receipt_status']=='REPORTED_RECEIVED' for x in prep['data']['items'] for old in old_items):c.fail('RESUBMIT_ACCEPTED_ITEM_NOT_ALLOWED')
  if pack_current(db,user,parent) and all(x['data']['receipt_status']=='REPORTED_RECEIVED' for x in items_for(db,user,parent)):c.fail('HANDOFF_ALREADY_RECEIVED_NO_RESUBMIT_REASON')
 key=c.sha([prep['data']['snapshot_hash'],parent['id'] if parent else None])
 prior=db.execute("SELECT payload FROM records WHERE kind='handoff_package' AND json_extract(payload,'$.data.content_key')=?",(key,)).fetchone()
 if prior:return c.unpack(prior)
 pack_id=parent['object_id'] if parent else c.uid('PACK');version=parent['version']+1 if parent else 1;when=c.now();items=[]
 for prepared in prep['data']['items']:items.append({**prepared,'object_id':c.uid('HANDOFF_ITEM-OBJ')})
 blob,manifest=build_files(pack_id,version,user,prep,items,when)
 pack=c.add(db,user,'handoff_package',{'status':'GENERATED','recipient_identifier':manifest['recipient_identifier'],'preparation_id':prep['id'],'business_snapshot_hash':prep['data']['snapshot_hash'],'schema_version':SCHEMA,'policy':POLICY,'generated_at':when,'content_key':key,'manifest':manifest,'zip_sha256':sha_bytes(blob),'item_ids':[x['object_id'] for x in items],'financial_approval':'NOT_GRANTED'},prep,{'preparation':prep['id'],**({'previous_package':parent['id']} if parent else {})},parent=parent,object_id=pack_id)
 c.add(db,user,'handoff_artifact',{'package_version_id':pack['id'],'zip_base64':base64.b64encode(blob).decode(),'zip_sha256':sha_bytes(blob)},prep,{'package':pack['id']})
 for item in items:
  c.add(db,user,'handoff_item',{**{k:v for k,v in item.items() if k not in ('snapshot','object_id')},'package_version_id':pack['id'],'package_id':pack_id,'package_version':version,'receipt_status':'NOT_REPORTED','declared_execution_status':'NOT_REPORTED','latest_receipt_id':None,'financial_approval':'NOT_GRANTED'},prep,{'package':pack['id'],'source':item['source_version_id']},object_id=item['object_id'])
 return pack

def items_for(db,user,pack):
 return [r for ident in pack['data']['item_ids'] if (r:=c.head(db,ident)) and c.permitted(db,user,r)]

def import_receipt(db,user,f,target):
 payload=None
 try:
  payload=base64.b64decode(f.content_base64,validate=True)
  if not payload or len(payload)>65536:raise ValueError('size')
  if re.search(r'(?i)(<script|javascript:)',payload.decode('utf-8-sig')):raise ValueError('active content')
  # Reject duplicate JSON keys instead of silently choosing the last claim.
  def pairs(values):
   d={}
   for key,val in values:
    if key in d:raise ValueError('duplicate JSON key')
    d[key]=val
   return d
  document=Receipt.model_validate(json.loads(payload.decode('utf-8-sig'),object_pairs_hook=pairs))
 except (ValueError,UnicodeError,ValidationError):return validation(db,user,target,'INVALID_RECEIPT_FILE',sha_bytes(payload) if payload is not None else None,sha_bytes(f.content_base64.encode()) if payload is None else None)
 digest=sha_bytes(payload);doc=document.model_dump(mode='json')
 def reject(code):return validation(db,user,target,code,digest)
 if document.package_id!=target['object_id']:return reject('PACKAGE_ID_MISMATCH')
 rows=db.execute("SELECT payload FROM records WHERE object_id=? AND version=? AND kind='handoff_package'",(document.package_id,document.package_version)).fetchone()
 pack=c.unpack(rows)
 if not pack:return reject('PACKAGE_VERSION_NOT_FOUND')
 if document.recipient_identifier!=pack['data']['recipient_identifier']:return reject('RECIPIENT_MISMATCH')
 if document.package_sha256!=pack['data']['zip_sha256']:return reject('PACKAGE_CONTENT_HASH_MISMATCH')
 if document.receipt_time<datetime.fromisoformat(pack['data']['generated_at']):return reject('RECEIPT_TIME_PRECEDES_PACKAGE')
 scope_keys=('tenant_id','organization_id','customer_id','warehouse_id')
 if any(pack[k]!=target[k] for k in scope_keys):return reject('CROSS_SCOPE_RECEIPT')
 previous=db.execute("SELECT r.payload FROM records r WHERE r.kind='handoff_receipt' AND json_extract(r.payload,'$.data.document.receipt_id')=? AND r.tenant_id=? AND r.organization_id=?",(document.receipt_id,user['tenant_id'],user['organization_id'])).fetchone()
 if previous:
  old=c.unpack(previous)
  if old['data']['document']==doc and c.permitted(db,user,old):return old
  return reject('CONFLICTING_RECEIPT_ID')
 items={r['object_id']:r for r in items_for(db,user,pack)}
 if any(x.handoff_item_id not in items for x in document.items):return reject('ITEM_ID_NOT_IN_PACKAGE')
 stale=not pack_current(db,user,pack)
 for entry in document.items:
  item=items[entry.handoff_item_id];d=item['data']
  if not stale and entry.previous_receipt_id!=d['latest_receipt_id']:return reject('CONFLICTING_ITEM_RECEIPT_REQUIRES_PREVIOUS')
  if entry.declared_execution_status=='REPORTED_EXECUTED':
   needed=[d['extra'].get('correction_id'),d['extra'].get('verification_run_id')]
   if entry.receipt_status!='REPORTED_RECEIVED' or not all(needed) or set(needed)!=set(entry.execution_reference_ids):return reject('EXECUTION_REFERENCE_NOT_VERIFIABLE')
   if any(not c.raw(db,x) or not c.permitted(db,user,c.raw(db,x)) for x in needed):return reject('EXECUTION_REFERENCE_NOT_AUTHORIZED')
 receipt=c.add(db,user,'handoff_receipt',{'document':doc,'source_file_hash':digest,'verification_result':'OLD_VERSION_RECORDED_NOT_APPLIED' if stale else 'VALIDATED_SIMULATED_DECLARATION','receipt_type':'SIMULATED_EXTERNAL_RECEIPT','received_by':user['id'],'financial_approval':'NOT_GRANTED','package_version_id':pack['id']},pack,{'package':pack['id']})
 if not stale:
  for entry in document.items:
   item=items[entry.handoff_item_id]
   c.add(db,user,'handoff_item',{**item['data'],**entry.model_dump(mode='json'),'latest_receipt_id':receipt['id'],'reported_external_reference':document.external_reference,'financial_approval':'NOT_GRANTED'},item,{'receipt':receipt['id'],'source':item['data']['source_version_id'],'package':pack['id']},parent=item)
 return receipt

def validation(db,user,pack,code,digest,encoded_digest=None):
 return c.add(db,user,'handoff_validation',{'verification_result':'REJECTED','reason_code':code,'source_file_hash':digest,'encoded_content_sha256':encoded_digest,'package_version_id':pack['id'],'formal_business_unchanged':True},pack,{'package':pack['id']})

def simulated_document(db,user,pack,mode):
 modes=('ACCEPT_ALL','PARTIAL','REJECT_ALL','RESUBMIT','EXECUTE_CORRECTION','BAD_HASH','WRONG_RECIPIENT')
 if mode not in modes:c.fail('SIMULATOR_MODE_UNSUPPORTED',422)
 data=[]
 for i,item in enumerate(items_for(db,user,pack)):
  status='REPORTED_RECEIVED' if mode in ('ACCEPT_ALL','BAD_HASH','WRONG_RECIPIENT','EXECUTE_CORRECTION') or mode=='PARTIAL' and i==0 else 'REJECTED' if mode=='REJECT_ALL' or mode=='PARTIAL' and i==1 else 'RESUBMIT_REQUESTED' if mode=='RESUBMIT' else 'PENDING'
  refs=[item['data']['extra'].get('correction_id'),item['data']['extra'].get('verification_run_id')]
  execution='REPORTED_EXECUTED' if mode=='EXECUTE_CORRECTION' and all(refs) else 'NOT_REPORTED'
  data.append({'handoff_item_id':item['object_id'],'receipt_status':status,'reason_code':'SYNTHETIC_'+mode,'reason_text':'模拟接收方报告：请核对来源编号与证据版本，不证明真实业务执行。','declared_execution_status':execution,'execution_reference_ids':refs if execution=='REPORTED_EXECUTED' else [],'previous_receipt_id':item['data']['latest_receipt_id']})
 return {'receipt_id':c.uid('SIM-RECEIPT'),'receipt_type':'SIMULATED_EXTERNAL_RECEIPT','package_id':pack['object_id'],'package_version':pack['version'],'recipient_identifier':('SIM-WMS' if pack['data']['recipient_identifier']=='SIM-FINANCE' else 'SIM-FINANCE') if mode=='WRONG_RECIPIENT' else pack['data']['recipient_identifier'],'package_sha256':'0'*64 if mode=='BAD_HASH' else pack['data']['zip_sha256'],'external_reference':c.uid('SIM-EXTERNAL'),'receipt_time':c.now(),'items':data}

def package_statuses(items,exported):
 statuses=[r['data']['receipt_status'] for r in items];received=statuses.count('REPORTED_RECEIVED')
 receipt_status='NOT_REPORTED'
 if received:receipt_status='ALL_REPORTED_RECEIVED' if received==len(statuses) else 'PARTIALLY_REPORTED_RECEIVED'
 elif any(status in ('REJECTED','RESUBMIT_REQUESTED') for status in statuses):receipt_status='REPORTED_REJECTED_OR_RESUBMIT'
 return {'export_status':'SERVER_EXPORT_RECORDED' if exported else 'NOT_EXPORTED','receipt_status':receipt_status}

def view(db,user,pack):
 items=items_for(db,user,pack);exports=[r for r in c.all_heads(db,user,'handoff_export') if r['data']['package_version_id']==pack['id']];receipts=[r for r in c.all_heads(db,user,'handoff_receipt') if r['data']['package_version_id']==pack['id']];validations=[r for r in c.all_heads(db,user,'handoff_validation') if r['data']['package_version_id']==pack['id']]
 return {'record':pack,'items':items,'current':pack_current(db,user,pack),'generation_status':'GENERATED',**package_statuses(items,bool(exports)),'execution_reported_count':sum(r['data']['declared_execution_status']=='REPORTED_EXECUTED' for r in items),'exports':exports,'receipts':receipts,'validations':validations,'meaning':'仅合成下游声明；服务器导出不证明用户已保存或外部成功导入；接收/执行报告不批准收费。'}

def queue_state(db,user,item):
 pack=c.raw(db,item['data']['package_version_id']);status=item['data']['receipt_status']
 if not pack_current(db,user,pack):return 'HANDOFF_HISTORICAL','NONE',None
 if status=='REPORTED_RECEIVED':return 'HANDOFF_REPORTED_RECEIVED','NONE',None
 role='WAREHOUSE' if item['data']['purpose']=='REQUEST_EVIDENCE' and status in ('REJECTED','RESUBMIT_REQUESTED') else 'FINANCE'
 return 'HANDOFF_'+status,role,role.lower()

def allowed_record(db,user,r):
 if user['role'] in ('FINANCE','SUPERVISOR','ADMIN'):return True
 if r['kind']!='handoff_item' or r['data']['purpose']!='REQUEST_EVIDENCE':return False
 owner=operations.assignment(db,r)
 # Authorization must not call capture/audit.view: those enumerate permitted records.
 pack=c.raw(db,r['data']['package_version_id']);prep=c.raw(db,pack['data']['preparation_id'])
 if c.head(db,pack['object_id'])['id']!=pack['id']:return False
 for item in prep['data']['items']:
  source=c.head(db,item['source_object_id'])
  if not source or source['id']!=item['source_version_id'] or source['kind']=='case' and audit.stale(db,source):return False
 role='WAREHOUSE' if r['data']['receipt_status'] in ('REJECTED','RESUBMIT_REQUESTED') else 'NONE'
 candidates=[x[0] for x in db.execute("SELECT u.id FROM users u JOIN user_status s ON s.user_id=u.id JOIN grants g ON g.user_id=u.id WHERE u.role='WAREHOUSE' AND s.active=1 AND u.tenant_id=? AND u.organization_id=? AND g.customer_id=? AND g.warehouse_id=? ORDER BY u.id",tuple(r[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')))]
 who=owner['data']['assignee'] if owner and owner['data']['required_role']==role else 'warehouse' if 'warehouse' in candidates else candidates[0] if candidates else None
 return role=='WAREHOUSE' and who==user['id']

def sync_queue(db,user,result):
 scope=tuple(result[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id'))
 items=[c.unpack(x) for x in db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind='handoff_item' AND r.tenant_id=? AND r.organization_id=? AND r.customer_id=? AND r.warehouse_id=?",scope)]
 for item in items:
  # Internal projection uses a scoped FINANCE actor only for reading financial dependencies.
  reader=next((dict(x) for x in db.execute("SELECT * FROM users WHERE tenant_id=? AND organization_id=? AND role='FINANCE'",scope[:2]) if db.execute('SELECT 1 FROM grants WHERE user_id=? AND customer_id=? AND warehouse_id=?',(x['id'],scope[2],scope[3])).fetchone()),None)
  if not reader:continue
  state,role,who=queue_state(db,reader,item);a=operations.assignment(db,item)
  if a and a['data']['stage']==state and a['data']['required_role']==role:who=a['data']['assignee']
  who=operations.eligible_owner(db,item,role,who)
  payload=c.canonical({'record':item,'stage':state,'required_role':role,'assignee':who,'due_at':a['data']['due_at'] if a and a['data']['stage']==state else None,'assignment':a})
  db.execute('INSERT INTO work_queue VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(object_id) DO UPDATE SET current_id=excluded.current_id,assignee=excluded.assignee,stage=excluded.stage,due_at=excluded.due_at,pending=excluded.pending,payload=excluded.payload',(item['object_id'],item['id'],*scope,who,state,a['data']['due_at'] if a and a['data']['stage']==state else None,int(role!='NONE'),payload))

def install(app,path):
 def user_for(request,write=False):
  user=app.state.authenticate(request)['user']
  if user['role'] not in (('FINANCE',) if write else ('FINANCE','SUPERVISOR')):c.fail('ROLE_FORBIDDEN',403)
  return user
 @app.get('/api/v2/handoff')
 def catalog(request:Request,customer_id:str=''):
  user=user_for(request);db=c.connect(path)
  try:
   db.execute('BEGIN');sources=[]
   for kind in ('case','coverage_finding'):
    for r in c.all_heads(db,user,kind):
     if customer_id and r['customer_id']!=customer_id:continue
     if kind=='case':
      charge=c.get(db,user,r['data']['charge_version_id'])
      day=date.fromisoformat(charge['data']['charge_date'])
      period_start=day.replace(day=1).isoformat()
      period_end=day.replace(day=monthrange(day.year,day.month)[1]).isoformat()
     else:
      run=c.get(db,user,r['data']['coverage_run_id'],'coverage_run')
      scope=c.get(db,user,run['data']['scope_id'],'coverage_scope')
      period_start,period_end=(scope['data'][field] for field in ('period_start','period_end'))
     sources.append({'object_id':r['object_id'],'id':r['id'],'version':r['version'],'kind':kind,'customer_id':r['customer_id'],'warehouse_id':r['warehouse_id'],'label':r['data'].get('charge_id',r['data'].get('operation_id',r['object_id'])),'business_status':r['data'].get('result_category',r['data'].get('status')),'review_status':r['data'].get('review_status'),'period_start':period_start,'period_end':period_end})
   preps=[r for r in c.all_heads(db,user,'handoff_preparation') if not customer_id or r['customer_id']==customer_id];packs=[r for r in c.all_heads(db,user,'handoff_package') if not customer_id or r['customer_id']==customer_id]
   if packs:
    items_by_pack=defaultdict(list)
    for item in c.all_heads(db,user,'handoff_item'):items_by_pack[item['data']['package_version_id']].append(item)
    exported={row['data']['package_version_id'] for row in c.all_heads(db,user,'handoff_export')}
    packs=[{**pack,'handoff_summary':package_statuses(items_by_pack[pack['id']],pack['id'] in exported)} for pack in packs]
   return {'sources':sources,'preparations':[{**r,'data':{k:v for k,v in r['data'].items() if k!='items'}} for r in preps],'packages':packs,'recipients':RECIPIENTS}
  finally:db.close()
 @app.get('/api/v2/handoff/periods/{ident}')
 def period_handoffs(ident:str,request:Request):
  user=user_for(request);db=c.connect(path)
  try:
   db.execute('BEGIN');period=u.reference(db,user,ident,'billing_period');rows=[]
   for pack in c.all_heads(db,user,'handoff_package'):
    if any(pack[k]!=period[k] for k in ('customer_id','warehouse_id')):continue
    window=pack['data']['manifest']['source_scope']
    if window['period_end']<period['data']['period_start'] or window['period_start']>period['data']['period_end']:continue
    v=view(db,user,pack);rows.append({k:v[k] for k in ('record','current','generation_status','export_status','receipt_status','execution_reported_count')})
   return {'period_id':period['object_id'],'handoffs':rows,'policy':'READ_ONLY_SEPARATE_DIMENSION_NO_NEW_PREPARATION_BLOCK','financial_approval':'NOT_GRANTED'}
  finally:db.close()
 @app.get('/api/v2/handoff/preparations/{ident}')
 def preparation(ident:str,request:Request):
  user=user_for(request);db=c.connect(path)
  try:
   db.execute('BEGIN');r=u.reference(db,user,ident,'handoff_preparation');return {'record':r,'current':preparation_current(db,user,r)}
  finally:db.close()
 @app.get('/api/v2/handoff/packages/{ident}')
 def package(ident:str,request:Request):
  user=user_for(request);db=c.connect(path)
  try:
   db.execute('BEGIN');r=u.reference(db,user,ident,'handoff_package');v=view(db,user,r);v['history']=[c.unpack(x) for x in db.execute('SELECT payload FROM records WHERE object_id=? ORDER BY version',(r['object_id'],))];return v
  finally:db.close()
 @app.get('/api/v2/handoff/packages/{ident}/download.zip')
 def download(ident:str,request:Request):
  user=user_for(request);db=c.connect(path)
  try:
   db.execute('BEGIN IMMEDIATE');r=u.reference(db,user,ident,'handoff_package');row=db.execute("SELECT payload FROM records WHERE kind='handoff_artifact' AND json_extract(payload,'$.data.package_version_id')=?",(r['id'],)).fetchone();artifact=c.unpack(row)
   if not artifact:c.fail('HANDOFF_ARTIFACT_NOT_FOUND',404)
   blob=base64.b64decode(artifact['data']['zip_base64'],validate=True)
   if sha_bytes(blob)!=r['data']['zip_sha256']:c.fail('HANDOFF_ARTIFACT_HASH_INVALID',500)
   log=c.add(db,user,'handoff_export',{'package_version_id':r['id'],'zip_sha256':r['data']['zip_sha256'],'status':'SERVER_RESPONSE_EXPORTED_NOT_DOWNSTREAM_RECEIPT','historical':not pack_current(db,user,r)},r,{'package':r['id']});c.event(db,user,'HANDOFF_PACKAGE_DOWNLOAD','授权下载合成交接材料，不代表外部接收',log);db.commit()
   return Response(blob,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="handoff-{r["object_id"]}-v{r["version"]}.zip"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Handoff-Historical':str(not pack_current(db,user,r)).lower()})
  except BaseException:db.rollback();raise
  finally:db.close()
 @app.get('/api/v2/handoff/packages/{ident}/simulated-receipt.json')
 def simulate(ident:str,request:Request,mode:str='ACCEPT_ALL'):
  user=user_for(request);db=c.connect(path)
  try:
   db.execute('BEGIN');r=u.reference(db,user,ident,'handoff_package');doc=simulated_document(db,user,r,mode)
   return Response(json.dumps(doc,ensure_ascii=False,indent=2).encode(),media_type='application/json',headers={'Content-Disposition':'attachment; filename="simulated-handoff-receipt.json"','Cache-Control':'no-store'})
  finally:db.close()
