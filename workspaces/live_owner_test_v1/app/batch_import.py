"""Five-table import adapter. Preview is durable; business commit is all-or-nothing."""
import hashlib
from datetime import date
from decimal import Decimal
from fastapi import Request, Query
from pydantic import Field
from . import core as c, schemas as m,upstream as u,batch_files,rate_history
from .legacy.imports import validate_files
from .legacy.contracts import TABLES,TaskInput

class Preview(batch_files.Inspection):
 quote_id:str
 period_start:date
 period_end:date
 timezone:str='America/Los_Angeles'
 mappings:list[batch_files.SheetMap]=Field(default_factory=list,max_length=5)
 customer_id:str|None=None
 warehouse_id:str|None=None

def init(path):
 db=c.connect(path)
 db.executescript('''CREATE TABLE IF NOT EXISTS import_files(batch_id TEXT NOT NULL REFERENCES heads(object_id),ordinal INTEGER NOT NULL,name TEXT NOT NULL,sha256 TEXT NOT NULL,content BLOB NOT NULL,PRIMARY KEY(batch_id,ordinal));
 CREATE TABLE IF NOT EXISTS import_sources(scope_key TEXT NOT NULL,kind TEXT NOT NULL,source_key TEXT NOT NULL,value_hash TEXT NOT NULL,native_id TEXT NOT NULL REFERENCES records(id),batch_id TEXT NOT NULL REFERENCES heads(object_id),PRIMARY KEY(scope_key,kind,source_key));''')
 for table in ('import_files','import_sources'):
  for verb in ('UPDATE','DELETE'):db.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{verb} BEFORE {verb} ON {table} BEGIN SELECT RAISE(ABORT,'IMMUTABLE_RECORD'); END")
 db.close()
def plain(row):return {k:v for k,v in row.items() if k!='source_ref'}
def scope_key(q):return c.sha([q[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')])
def prior(db,q,kind,row):return db.execute('SELECT * FROM import_sources WHERE scope_key=? AND kind=? AND source_key=?',(scope_key(q),kind,row[TABLES[kind][1]])).fetchone()

def install(app,path):
 def finance(request,write=False):
  user=app.state.authenticate(request,write)['user']
  if user['role']!='FINANCE':c.fail('ROLE_FORBIDDEN',403)
  return user

 @app.post('/api/v2/import-intake/inspect')
 def inspect(body:batch_files.Inspection,request:Request):
  finance(request,True)
  return batch_files.inspect(batch_files.decode(body.files))

 @app.get('/api/v2/import-intake/options')
 def options(request:Request,customer_id:str=Query('',max_length=120),warehouse_id:str=Query('',max_length=120),
             start:date|None=None,end:date|None=None):
  user=finance(request);db=c.connect(path)
  try:
   db.execute('BEGIN')
   customers=c.all_heads(db,user,'customer')
   by_customer={r['object_id']:{'id':r['object_id'],'name':r['data']['name'],'warehouses':[]} for r in customers}
   for grant in db.execute('SELECT customer_id,warehouse_id FROM grants WHERE user_id=? ORDER BY warehouse_id',(user['id'],)):
    if grant['customer_id'] in by_customer:by_customer[grant['customer_id']]['warehouses'].append(grant['warehouse_id'])
   result={'customers':list(by_customer.values()),'status':'SELECT_SCOPE','quotes':[],'scoped_quotes':[]}
   if customer_id and customer_id not in by_customer:c.fail('RESOURCE_NOT_ACCESSIBLE',404)
   if not customer_id or not warehouse_id:return result
   if warehouse_id not in by_customer[customer_id]['warehouses']:c.fail('RESOURCE_NOT_ACCESSIBLE',404)
   quotes=[r for r in c.all_heads(db,user,'quote') if r['customer_id']==customer_id and r['warehouse_id']==warehouse_id]
   usable=[]
   for q in quotes:
    d=q['data']
    candidate_day=max(str(start or d['valid_from']),d['valid_from'])
    if d['status']=='ACTIVE' and (not end or candidate_day<=str(end)) and rate_history.assess(db,q,candidate_day,False)['valid']:
     usable.append(q)
   if start and end and end<start:status='INVALID_PERIOD'
   elif not quotes:status='NO_QUOTE'
   elif all(r['data']['status']=='DRAFT' for r in quotes):status='DRAFT_ONLY'
   elif not any(r['data']['status']=='ACTIVE' for r in quotes):status='NO_ACTIVE_QUOTE'
   elif not usable:status='NO_APPLICABLE_QUOTE'
   else:status='READY'
   return {**result,'status':status,'quotes':usable if status=='READY' else [],'scoped_quotes':[
    {'id':r['id'],'version':r['version'],'status':r['data']['status'],
     'valid_from':r['data']['valid_from'],'valid_to':r['data']['valid_to']} for r in quotes
   ]}
  finally:db.close()

def check(db,q,data,task):
 errors=[]
 def bad(kind,row,msg):errors.append({**row['source_ref'],'column':'adapter','message':msg})
 orders={x['sho_id']:x for x in data['service_orders']}
 lines={};works={}
 for kind,key,group in [('service_order_lines','sho_id',lines),('wms_operations','sho_id',works)]:
  for r in data[kind]:group.setdefault(r[key],[]).append(r)
 if len(data['rate_cards'])!=1:errors.append(dict(file='',sheet='rate_cards',row=0,column='table',message='Adapter requires exactly one explicit applicable rate'))
 for kind,rr in data.items():
  for r in rr:
   old=prior(db,q,kind,r)
   if old and old['value_hash']!=c.sha(plain(r)):bad(kind,r,'SOURCE_ID_VALUE_CONFLICT')
   if old and kind=='service_orders' and c.raw(db,old['native_id'])['data']['quote_id']!=q['id']:bad(kind,r,'SOURCE_ALREADY_BOUND_TO_OTHER_QUOTE')
   if r.get('fee_type_code','RELABELING')!='RELABELING' or r.get('unit','PC')!='PC' or r.get('currency','USD')!='USD':bad(kind,r,'UNSUPPORTED_FEE_UNIT_CURRENCY')
   for f in ('sku_qty','fee_qty','completed_qty'):
    if r.get(f) is not None and (Decimal(r[f])!=Decimal(r[f]).to_integral_value() or Decimal(r[f])>100000000):bad(kind,r,'INTEGER_QUANTITY_REQUIRED')
 for r in data['rate_cards']:
  d=q['data']
  if Decimal(r['unit_price'])!=Decimal(d['unit_price']) or r['effective_from']!=d['valid_from'] or r['effective_to']!=d['valid_to']:bad('rate_cards',r,'FILE_RATE_DIFFERS_FROM_SELECTED_QUOTE')
 for sho,r in orders.items():
  if len(lines.get(sho,[]))!=1 or len(works.get(sho,[]))!=1:bad('service_orders',r,'SINGLE_LINE_SINGLE_EVENT_REQUIRED')
  if r['status'] not in ('DONE','PROCESSING'):bad('service_orders',r,'UNSUPPORTED_IMPORTED_REQUEST_STATUS')
 for r in data['service_order_lines']:
  if Decimal(r['sku_qty'])!=Decimal(r['fee_qty']):bad('service_order_lines',r,'ALLOCATION_SEMANTICS_UNSUPPORTED')
 for r in data['wms_operations']:
  if r['sho_id'] not in orders or not lines.get(r['sho_id']) or lines[r['sho_id']][0]['sku']!=r['sku']:bad('wms_operations',r,'EXACT_REQUEST_SKU_REQUIRED')
 for r in data['fee_charges']:
  if not rate_history.assess(db,q,r['charge_date'],False)['valid']:bad('fee_charges',r,'RATE_POLICY_BLOCKED')
  matches=[x for x in data['wms_operations'] if x['operation_id']==r['operation_id'] and x['sho_id']==r['sho_id'] and x['sku']==r['sku']]
  if len(matches)!=1 or r['sho_id'] not in orders:bad('fee_charges',r,'EXACT_REQUEST_EVENT_REQUIRED')
  if r['is_invoiced']:bad('fee_charges',r,'INVOICED_IMPORT_UNSUPPORTED')
  if not task['period_start']<=r['charge_date']<=task['period_end'] or not q['data']['valid_from']<=r['charge_date']<=q['data']['valid_to']:bad('fee_charges',r,'CHARGE_OUTSIDE_PERIOD_OR_QUOTE')
 return errors
def preview(db,user,f,target):
 q=c.get(db,user,f.quote_id,'quote');u.fresh(db,q)
 if any(value is not None and q[field]!=value for field,value in (('customer_id',f.customer_id),('warehouse_id',f.warehouse_id))):
  c.fail('IMPORT_SCOPE_QUOTE_MISMATCH',422)
 if q['data']['status']!='ACTIVE' or q['data']['policy']!='SIMULATED_FIXED_PC':c.fail('ACTIVE_PROTOTYPE_QUOTE_REQUIRED',422)
 if f.period_end<f.period_start:c.fail('INVALID_PERIOD',422)
 try:task=TaskInput(name='B3 synthetic batch',organization_id=q['organization_id'],warehouse_id=q['warehouse_id'],period_start=f.period_start,period_end=f.period_end,timezone=f.timezone).model_dump(mode='json')
 except ValueError:c.fail('INVALID_TASK_PERIOD_OR_TIMEZONE',422)
 files=batch_files.decode(f.files)
 parsed,parse_errors=batch_files.parse(files)
 prepared,mapping_errors,provenance=batch_files.prepare(files,parsed,f.mappings)
 locations=[(file,sheet,index) for file,sheets in parsed.items() for sheet,sheet_rows in sheets.items()
            for index,values in enumerate(sheet_rows[1:],2) if any(x is not None and x!='' for x in values)]
 if len(locations)>6000:c.fail('IMPORT_ROW_LIMIT',413)
 report=validate_files(files,task,prepared=prepared);data={k:[] for k in TABLES};duplicates=set();errors=[*parse_errors,*mapping_errors];seen={}
 for k,rr in report['data'].items():
  for r in rr:
   key=(k,r[TABLES[k][1]]);p=r['source_ref'];loc=(p['file'],p['sheet'],p['row'])
   if key in seen:
    if plain(seen[key])==plain(r):duplicates.add(loc)
    else:errors.append({**p,'column':TABLES[k][1],'message':'CONFLICTING_DUPLICATE_ID'})
   else:data[k].append(r);seen[key]=r
 for e in report['errors']:
  if not e['message'].startswith('Duplicate ID:'):errors.append(e)
 if len(data['fee_charges'])>1000:c.fail('IMPORT_FEE_LIMIT',413)
 errors+=check(db,q,data,task)
 for k,rr in data.items():
  for r in rr:
   old=prior(db,q,k,r)
   if old and old['value_hash']==c.sha(plain(r)):
    p=r['source_ref'];duplicates.add((p['file'],p['sheet'],p['row']))
 failed={(e['file'],e.get('sheet',e.get('source_type','')),e['row']) for e in errors if e['row']>=2}
 # A header/table error is not a data row; all unread rows of that table fail.
 valid_locations={(r['source_ref']['file'],r['source_ref']['sheet'],r['source_ref']['row']) for rr in report['data'].values() for r in rr}
 failed|=set(locations)-valid_locations
 failed&=set(locations);duplicates-=failed
 counts={'total':len(locations),'failed':len(failed),'valid':len(locations)-len(failed),'duplicate':len(duplicates),'new_candidates':len(locations)-len(failed)-len(duplicates),'accepted':0,'error_messages':len(errors)}
 fingerprint=[user['tenant_id'],user['id'],q['id'],task,report['files']]
 if provenance:fingerprint.append(provenance)
 digest=c.sha(fingerprint)
 old=db.execute('SELECT object_id FROM business_keys WHERE namespace=? AND key=?',('import_preview',digest)).fetchone()
 if old:return c.head(db,old[0])
 batch=c.add(db,user,'import_batch',{'status':'REJECTED' if errors else 'PREVIEW_READY','adapter':'five-table-native-b3-v1','task':task,'quote_id':q['id'],'data':data,'errors':errors,'warnings':report['warnings'],'files':report['files'],'column_mappings':provenance,'counts':counts,'transaction_policy':'ALL_OR_NOTHING','financial_approval':'NOT_GRANTED'},q,{'quote':q['id']})
 for i,(name,content) in enumerate(files):db.execute('INSERT INTO import_files VALUES(?,?,?,?,?)',(batch['object_id'],i,name,hashlib.sha256(content).hexdigest(),content))
 db.execute('INSERT INTO business_keys VALUES(?,?,?)',('import_preview',digest,batch['object_id']))
 return batch
def commit(db,user,f,batch):
 if batch['data']['status']=='COMMITTED':return batch
 if batch['data']['status']!='PREVIEW_READY':c.fail('IMPORT_PREVIEW_BLOCKED')
 d=batch['data'];q=c.get(db,user,d['quote_id'],'quote');u.fresh(db,q)
 if q['data']['status']!='ACTIVE':c.fail('QUOTE_NO_LONGER_ACTIVE')
 if check(db,q,d['data'],d['task']):c.fail('PREVIEW_STALE_OR_SOURCE_CONFLICT')
 # Read back original bytes and compare to immutable preview before any writes.
 blobs=db.execute('SELECT * FROM import_files WHERE batch_id=? ORDER BY ordinal',(batch['object_id'],)).fetchall()
 if len(blobs)!=len(d['files']) or any(hashlib.sha256(b['content']).hexdigest()!=d['files'][i]['sha256'] or b['sha256']!=d['files'][i]['sha256'] or b['name']!=d['files'][i]['filename'] for i,b in enumerate(blobs)):c.fail('IMPORT_FILE_INTEGRITY',500)
 mapped={};accepted=0;reused=0
 def put(kind,row,native_kind,payload,refs=None,object_id=None):
  nonlocal accepted,reused
  old=prior(db,q,kind,row)
  if old:obj=c.get(db,user,old['native_id']);reused+=1
  else:
   obj=c.add(db,user,native_kind,{**payload,'legacy_source_ref':row['source_ref'],'raw_import_row':plain(row),'import_batch_id':batch['object_id'],'business_authorization':'NOT_VERIFIED','provenance':'EXTERNAL_IMPORTED_CONTEXT'},q,{**(refs or {}),'batch':batch['id']},object_id=object_id)
   db.execute('INSERT INTO import_sources VALUES(?,?,?,?,?,?)',(scope_key(q),kind,row[TABLES[kind][1]],c.sha(plain(row)),obj['id'],batch['object_id']));accepted+=1
   c.event(db,user,'IMPORT_SOURCE_RECORD',user['reason'],obj,{'batch_id':batch['object_id'],'source':row['source_ref']})
  mapped[(kind,row[TABLES[kind][1]])]=obj;return obj
 for r in d['data']['rate_cards']:put('rate_cards',r,'import_rate',{'quote_id':q['id']},{'quote':q['id']})
 for r in d['data']['service_orders']:
  existing=prior(db,q,'service_orders',r)
  obj_id=c.raw(db,existing['native_id'])['object_id'] if existing else c.uid('REQ')
  lr=next(x for x in d['data']['service_order_lines'] if x['sho_id']==r['sho_id'])
  line=put('service_order_lines',lr,'line',{'request_object_id':obj_id,'sku':lr['sku'],'requested_qty':lr['fee_qty'],'legacy_line_id':lr['line_id']})
  req=put('service_orders',r,'request',{'status':'COMPLETED' if r['status']=='DONE' else 'IN_PROGRESS','sho_id':r['sho_id'],'line_id':line['id'],'quote_id':q['id'],'sku':lr['sku'],'requested_qty':lr['fee_qty'],'service_day':r['requested_at'][:10],'requested_at':r['requested_at']},{'line':line['id'],'quote':q['id']},obj_id)
  if not existing:db.execute('INSERT INTO edges VALUES(?,?,?)',(line['id'],req['id'],'request'))
 for r in d['data']['wms_operations']:
  req=mapped[('service_orders',r['sho_id'])]
  # Native event identity protection also applies outside batch imports.
  namespace='event:'+req['tenant_id']+':'+req['warehouse_id'];old=prior(db,q,'wms_operations',r)
  if not old and db.execute('SELECT 1 FROM business_keys WHERE namespace=? AND key=?',(namespace,r['operation_id'])).fetchone():c.fail('DUPLICATE_EVENT_ID')
  work=put('wms_operations',r,'work',{**plain(r),'request_object_id':req['object_id'],'request_id':req['id'],'quantity_validation':'UNVERIFIED','attested':False,'evidence_ref':'IMPORTED_FILE_NOT_ATTESTED'},{'request':req['id'],'line':req['data']['line_id']})
  if not old:u.key(db,namespace,r['operation_id'],work)
 for r in d['data']['fee_charges']:
  req=mapped[('service_orders',r['sho_id'])];work=mapped[('wms_operations',r['operation_id'])]
  namespace='import:'+req['tenant_id']+':'+req['warehouse_id'];old=prior(db,q,'fee_charges',r)
  if not old and db.execute('SELECT 1 FROM business_keys WHERE namespace=? AND key=?',(namespace,r['charge_id'])).fetchone():c.fail('DUPLICATE_CHARGE_ID')
  fee=put('fee_charges',r,'imported',{**plain(r),'status':'IMPORTED_UNVERIFIED','origin':'IMPORTED','request_object_id':req['object_id'],'request_id':req['id'],'quote_id':q['id'],'work_id':work['id'],'source_document':r['source_ref']['file'],'import_task':d['task'],'financial_approval':'NOT_GRANTED'},{'request':req['id'],'quote':q['id'],'work':work['id']})
  if not old:u.key(db,namespace,r['charge_id'],fee)
 counts={**d['counts'],'accepted':accepted,'reused_source_records':reused,'duplicate':d['counts']['valid']-accepted,'new_candidates':accepted}
 return c.add(db,user,'import_batch',{**d,'status':'COMMITTED','counts':counts,'native_ids':[r['id'] for r in mapped.values()]},batch,{'preview':batch['id']},parent=batch)
