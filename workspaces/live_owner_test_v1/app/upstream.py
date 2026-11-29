from decimal import Decimal,ROUND_HALF_UP
from datetime import datetime,date
from zoneinfo import ZoneInfo
from . import core as c,schemas as m

def reference(db,user,ident,kind):
 return c.get(db,user,ident,kind,current=True) if c.head(db,ident) else c.get(db,user,ident,kind)
def fresh(db,record):
 if c.head(db,record['object_id'])['id']!=record['id']:c.fail('STALE_SOURCE_VERSION')
def state(record,allowed):
 if not record or record['data'].get('status') not in allowed:c.fail('ILLEGAL_STATE')
def key(db,namespace,value,record):
 if db.execute('SELECT 1 FROM business_keys WHERE namespace=? AND key=?',(namespace,value)).fetchone():c.fail('DUPLICATE_BUSINESS_KEY')
 db.execute('INSERT INTO business_keys VALUES(?,?,?)',(namespace,value,record['object_id']))
def policy(q,day):
 state(q,['ACTIVE'])
 if q['data']['policy']!='SIMULATED_FIXED_PC':c.fail('UNSUPPORTED_POLICY',422)
 if q['data']['unit']!='PC' or q['data']['currency']!='USD':c.fail('UNSUPPORTED_UNIT_CURRENCY',422)
 if not q['data'].get('demo_policy_ack'):c.fail('PROTOTYPE_POLICY_NOT_CONFIRMED')
 if not q['data']['valid_from']<=str(day)<=q['data']['valid_to']:c.fail('RATE_NOT_EFFECTIVE')
def same(a,b):
 if any(a[k]!=b[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')):c.fail('CROSS_SCOPE_REFERENCE',422)
def work_for(db,user,request):
 rows=[r for r in c.all_heads(db,user,'work') if r['data']['request_object_id']==request['object_id']]
 if len(rows)!=1:c.fail('SINGLE_EVENT_EVIDENCE_REQUIRED')
 return rows[0]
def create_customer(db,user,f,target):
 scope=c.scoped(user,c.uid('C'),f.warehouse_id)
 r=c.add(db,user,'customer',{'name':f.name,'status':'ACTIVE'},scope,object_id=scope['customer_id'])
 # Explicit local demo team policy, not a client-supplied user/grant field.
 for row in db.execute('SELECT u.id FROM users u JOIN account_security s ON s.user_id=u.id JOIN user_status a ON a.user_id=u.id WHERE u.tenant_id=? AND u.organization_id=? AND (s.bootstrap=1 OR u.id=?) AND a.active=1',(user['tenant_id'],user['organization_id'],user['id'])):
  db.execute('INSERT INTO grants VALUES(?,?,?)',(row[0],r['customer_id'],r['warehouse_id']))
 return r
def create_quote(db,user,f,target):
 customer=reference(db,user,f.customer_id,'customer');state(customer,['ACTIVE'])
 data={**f.model_dump(mode='json'),'unit_price':str(m.price(f.unit_price)),'status':'DRAFT','demo_policy_ack':False,'approval_scope':'PROTOTYPE_CALCULATION_ONLY','business_authorization':'NOT_VERIFIED'}
 return c.add(db,user,'quote',data,customer,{'customer':customer['id']})
def revise_quote(db,user,f,target):
 customer=reference(db,user,f.customer_id,'customer');same(customer,target)
 return c.add(db,user,'quote',{**f.model_dump(mode='json'),'status':'DRAFT','demo_policy_ack':False,'approval_scope':'PROTOTYPE_CALCULATION_ONLY','business_authorization':'NOT_VERIFIED'},target,{'customer':customer['id']},parent=target)
def activate_quote(db,user,f,target):
 state(target,['DRAFT'])
 data={**target['data'],'status':'ACTIVE','demo_policy_ack':True};trial={**target,'data':data}
 policy(trial,data['valid_from'])
 from .rate_history import overlaps
 overlaps(db,user,trial,(target['object_id'],))
 return c.add(db,user,'quote',data,target,{'customer':c.head(db,target['customer_id'])['id']},parent=target)
def disable_quote(db,user,f,target):
 state(target,['ACTIVE']);return c.add(db,user,'quote',{**target['data'],'status':'DISABLED'},target,parent=target)
def create_request(db,user,f,target):
 q=reference(db,user,f.quote_id,'quote');fresh(db,q);policy(q,f.service_day)
 from .rate_history import require
 require(db,q,f.service_day,False)
 if Decimal(f.requested_qty)<=0:c.fail('REQUEST_QUANTITY_REQUIRED',422)
 obj=c.uid('REQ');line=c.add(db,user,'line',{'request_object_id':obj,'sku':f.sku,'requested_qty':f.requested_qty},q)
 req=c.add(db,user,'request',{'status':'DRAFT','sho_id':obj,'line_id':line['id'],'quote_id':q['id'],'sku':f.sku,'requested_qty':f.requested_qty,'service_day':str(f.service_day),'requested_at':str(f.service_day)+'T00:00:00+00:00','business_authorization':'NOT_VERIFIED'},q,{'line':line['id'],'quote':q['id'],'customer':c.head(db,q['customer_id'])['id']},object_id=obj)
 db.execute('INSERT INTO edges VALUES(?,?,?)',(line['id'],req['id'],'request'))
 return req
def transition_request(db,user,f,target,new_status,allowed):
 state(target,allowed);q=c.get(db,user,target['data']['quote_id'],'quote')
 from .rate_history import require
 require(db,q,target['data']['service_day'],True);policy(q,target['data']['service_day'])
 return c.add(db,user,'request',{**target['data'],'status':new_status},target,{'quote':q['id'],'line':target['data']['line_id']},parent=target)
def create_work(db,user,f,target):
 request=reference(db,user,f.request_id,'request');fresh(db,request);state(request,['CONFIRMED','IN_PROGRESS'])
 if f.sku!=request['data']['sku']:c.fail('EVENT_REQUEST_MISMATCH',422)
 if any(r['data']['request_object_id']==request['object_id'] for r in c.all_heads(db,user,'work')):c.fail('MULTI_EVENT_UNSUPPORTED',422)
 namespace=request['tenant_id']+':'+request['warehouse_id']
 if db.execute('SELECT 1 FROM business_keys WHERE namespace=? AND key=?',('event:'+namespace,f.operation_id)).fetchone():c.fail('DUPLICATE_EVENT_ID')
 work=c.add(db,user,'work',{**f.model_dump(mode='json'),'request_object_id':request['object_id'],'request_id':request['id'],'sho_id':request['data']['sho_id'],'quantity_validation':'SIMULATED_ATTESTED' if f.attested and f.completed_qty is not None and f.status=='DONE' else 'UNVERIFIED'},request,{'request':request['id'],'line':request['data']['line_id']})
 key(db,'event:'+namespace,f.operation_id,work)
 c.add(db,user,'request',{**request['data'],'status':'COMPLETED' if f.status=='DONE' else 'IN_PROGRESS'},request,{'quote':request['data']['quote_id'],'line':request['data']['line_id'],'work':work['id']},parent=request)
 return work
def revise_work(db,user,f,target):
 request=reference(db,user,f.request_id,'request');same(request,target)
 if request['object_id']!=target['data']['request_object_id'] or f.operation_id!=target['data']['operation_id'] or f.sku!=request['data']['sku']:c.fail('EVENT_REQUEST_MISMATCH',422)
 for k in ('draft','imported'):
  if any(r['data']['request_object_id']==request['object_id'] for r in c.all_heads(db,user,k)):c.fail('USE_TICKET_FOR_BILLED_EVIDENCE')
 work=c.add(db,user,'work',{**target['data'],**f.model_dump(mode='json'),'quantity_validation':'SIMULATED_ATTESTED' if f.attested and f.completed_qty is not None and f.status=='DONE' else 'UNVERIFIED'},target,{'request':request['id'],'line':request['data']['line_id']},parent=target)
 c.add(db,user,'request',{**request['data'],'status':'COMPLETED' if f.status=='DONE' else 'IN_PROGRESS'},request,{'quote':request['data']['quote_id'],'line':request['data']['line_id'],'work':work['id']},parent=request)
 return work
def generate(db,user,f,target):
 from .billing import inspect,BillingBlocked
 report,req,q,work=inspect(db,user,f.request_id)
 if not report['allowed']:raise BillingBlocked(report)
 d=work['data']
 fingerprint=c.sha([req['id'],q['id'],work['id'],'fixed-pc-1'])
 prior=db.execute('SELECT object_id FROM business_keys WHERE namespace=? AND key=?',('billing',fingerprint)).fetchone()
 if prior:return c.head(db,prior[0])
 amount=(Decimal(d['completed_qty'])*Decimal(q['data']['unit_price'])).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
 draft=c.add(db,user,'draft',{'status':'CALCULATED','origin':'GENERATED','request_object_id':req['object_id'],'request_id':req['id'],'quote_id':q['id'],'work_id':work['id'],'sku':req['data']['sku'],'fee_qty':d['completed_qty'],'unit_price':q['data']['unit_price'],'amount_ex_tax':str(amount),'currency':'USD','unit':'PC','fee_type_code':'RELABELING','charge_date':req['data']['service_day'],'calculation':f"{d['completed_qty']} × {q['data']['unit_price']} = {amount}",'formula_version':'fixed-pc-1','financial_approval':'NOT_GRANTED'},req,{'request':req['id'],'quote':q['id'],'work':work['id']})
 key(db,'billing',fingerprint,draft);return draft
def imported(db,user,f,target):
 req=reference(db,user,f.request_id,'request');fresh(db,req);w=reference(db,user,f.work_id,'work');fresh(db,w);same(req,w)
 if w['data']['request_object_id']!=req['object_id']:c.fail('EVENT_REQUEST_MISMATCH',422)
 obj=c.add(db,user,'imported',{**f.model_dump(mode='json'),'status':'IMPORTED_UNVERIFIED','origin':'IMPORTED','request_object_id':req['object_id'],'request_id':req['id'],'quote_id':req['data']['quote_id'],'work_id':w['id'],'sku':req['data']['sku'],'unit':'PC','currency':'USD','fee_type_code':'RELABELING','financial_approval':'NOT_GRANTED'},req,{'request':req['id'],'quote':req['data']['quote_id'],'work':w['id']})
 key(db,'import:'+req['tenant_id']+':'+req['warehouse_id'],f.charge_id,obj);return obj
