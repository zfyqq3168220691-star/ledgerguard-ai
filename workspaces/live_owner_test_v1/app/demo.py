"""Load original imported facts into NEW domain records; never generate its amount."""
import json
from . import core as c,upstream as u
def load_imported(db,user,f,target):
 c.get(db,user,'DEMO-C1','customer',current=True)
 old=db.execute('SELECT object_id FROM business_keys WHERE namespace=? AND key=?',('demo','FEE-0005')).fetchone()
 if old:return c.head(db,old[0])
 fixture=json.loads((c.ROOT/'fixtures/imported_fee_0005.json').read_bytes())['data']
 scope=c.scoped(user);customer=c.head(db,'DEMO-C1')
 if any(q['customer_id']=='DEMO-C1' and q['data']['status']=='ACTIVE' for q in c.all_heads(db,user,'quote')):c.fail('DEMO_RATE_CONFLICT_USE_FRESH_CUSTOMER_OR_DB')
 rate=fixture['rate_cards'][0];so=fixture['service_orders'][0];ln=fixture['service_order_lines'][0];op=fixture['wms_operations'][0];fee=fixture['fee_charges'][0]
 quote=c.add(db,user,'quote',{'status':'ACTIVE','customer_id':'DEMO-C1','unit_price':rate['unit_price'],'unit':'PC','currency':'USD','policy':'SIMULATED_FIXED_PC','demo_policy_ack':True,'approval_scope':'PROTOTYPE_CALCULATION_ONLY','business_authorization':'NOT_VERIFIED','valid_from':rate['effective_from'],'valid_to':rate['effective_to'],'legacy_rate_id':rate['rate_id'],'legacy_source_ref':rate['source_ref']},scope,{'customer':customer['id']})
 reqobj=c.uid('IMP-REQ');line=c.add(db,user,'line',{'request_object_id':reqobj,'sku':ln['sku'],'requested_qty':ln['fee_qty'],'legacy_line_id':ln['line_id'],'legacy_source_ref':ln['source_ref']},scope)
 req=c.add(db,user,'request',{'status':'COMPLETED','sho_id':so['sho_id'],'line_id':line['id'],'quote_id':quote['id'],'sku':ln['sku'],'requested_qty':ln['fee_qty'],'service_day':fee['charge_date'],'requested_at':so['requested_at'],'legacy_source_ref':so['source_ref'],'origin':'IMPORTED_BUSINESS_CONTEXT','business_authorization':'NOT_VERIFIED'},scope,{'quote':quote['id'],'line':line['id']},object_id=reqobj)
 w=c.add(db,user,'work',{'request_object_id':reqobj,'request_id':req['id'],'sho_id':so['sho_id'],'operation_id':op['operation_id'],'sku':op['sku'],'status':op['status'],'completed_qty':op['completed_qty'],'completed_at':op['completed_at'],'attested':False,'quantity_validation':'UNVERIFIED','evidence_ref':'sample.xlsx:wms_operations:7','legacy_source_ref':op['source_ref'],'origin':'IMPORTED_BUSINESS_CONTEXT'},scope,{'request':req['id'],'line':line['id']})
 u.key(db,'event:'+scope['tenant_id']+':'+scope['warehouse_id'],op['operation_id'],w)
 ch=c.add(db,user,'imported',{'status':'IMPORTED_UNVERIFIED','origin':'IMPORTED','request_object_id':reqobj,'request_id':req['id'],'quote_id':quote['id'],'work_id':w['id'],**{k:fee[k] for k in ('charge_id','sku','fee_qty','unit_price','amount_ex_tax','unit','currency','fee_type_code','charge_date','note')},'source_document':'sample.xlsx:fee_charges:7','legacy_source_ref':fee['source_ref'],'financial_approval':'NOT_GRANTED'},scope,{'request':req['id'],'work':w['id'],'quote':quote['id']})
 u.key(db,'demo','FEE-0005',ch);return ch
