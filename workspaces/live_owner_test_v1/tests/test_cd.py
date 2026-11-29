from test_ab import env,call,ok,request,quote
import pytest
def work(env,qty='100',**changes):
 q,req=request(env)
 fields=dict(request_id=req['id'],operation_id='OP-NEW-100',sku='SKU-01',status='DONE',completed_qty=qty,completed_at='2026-09-11T10:00:00Z',evidence_ref='SIMULATED-COMPLETION',attested=True);fields.update(changes)
 return q,req,ok(call(env,'create_work',who='warehouse',**fields))
def test_generated_charge_decimal_sources_and_idempotency(env):
 q,req,w=work(env)
 d=ok(call(env,'generate_draft',request_id=req['object_id']))
 assert d['data']['origin']=='GENERATED' and d['data']['amount_ex_tax']=='20.00'
 assert d['data']['work_id']==w['id'] and d['data']['quote_id']==q['id']
 assert ok(call(env,'generate_draft',request_id=req['object_id']))['id']==d['id']
 assert len(env[1]['finance'].get('/api/v2/state').json()['draft'])==1
def test_missing_actual_quantity_never_uses_request_quantity(env):
 q,req,w=work(env,None)
 r=call(env,'generate_draft',request_id=req['object_id'])
 assert r.status_code==409 and r.json()['detail']=='INSUFFICIENT_BILLING_EVIDENCE'
 assert env[1]['finance'].get('/api/v2/state').json()['draft']==[]
@pytest.mark.parametrize('changes',[{'attested':False},{'status':'PROCESSING'},{'completed_at':None}])
def test_untrusted_or_incomplete_work_blocks(env,changes):
 q,r,w=work(env,**changes)
 assert call(env,'generate_draft',request_id=r['object_id']).status_code==409
def test_partial_fulfillment_not_silently_supported(env):
 q,r,w=work(env,'90')
 assert call(env,'generate_draft',request_id=r['object_id']).json()['detail']=='UNSUPPORTED_PARTIAL_FULFILLMENT'
@pytest.mark.parametrize('qty',['-1','1.1','NaN','bad'])
def test_invalid_quantity_rejected(env,qty):
 q,r=request(env)
 assert call(env,'create_work',who='warehouse',request_id=r['id'],operation_id='OP-Q',sku='SKU-01',status='DONE',completed_qty=qty,completed_at='2026-09-11T10:00:00Z',evidence_ref='SIM-RECEIPT',attested=True).status_code==422
def test_duplicate_event_and_multiple_event_block(env):
 q,r,w=work(env)
 fields={k:w['data'][k] for k in ('request_id','operation_id','sku','status','completed_qty','completed_at','evidence_ref','attested')}
 fields['request_id']=r['object_id']
 assert call(env,'create_work',who='warehouse',**fields).status_code==409
def test_wrong_sku_does_not_create_event(env):
 q,r=request(env)
 assert call(env,'create_work',who='warehouse',request_id=r['id'],operation_id='OP-N',sku='WRONG',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SIM-RECEIPT',attested=True).status_code==422
def test_revision_before_billing_retains_history(env):
 q,r,w=work(env,None)
 fields={k:w['data'][k] for k in ('operation_id','sku','status','completed_at','evidence_ref','attested')}
 w2=ok(call(env,'revise_work',w,who='warehouse',request_id=r['object_id'],completed_qty='100',**fields))
 assert w2['parent_id']==w['id']
 assert ok(call(env,'generate_draft',request_id=r['object_id']))['data']['amount_ex_tax']=='20.00'
def test_billed_work_cannot_bypass_evidence_acceptance(env):
 q,r,w=work(env);ok(call(env,'generate_draft',request_id=r['object_id']))
 fields={k:w['data'][k] for k in ('operation_id','sku','status','completed_at','evidence_ref','attested')}
 assert call(env,'revise_work',w,who='warehouse',request_id=r['object_id'],completed_qty='90',**fields).json()['detail']=='USE_TICKET_FOR_BILLED_EVIDENCE'
def test_imported_charge_is_not_generated(env):
 q,r,w=work(env,None)
 imp=ok(call(env,'import_charge',request_id=r['object_id'],work_id=w['id'],charge_id='EXT-001',fee_qty='100',unit_price='0.20',amount_ex_tax='20.00',charge_date='2026-09-11',source_document='external-synthetic.csv'))
 assert imp['kind']=='imported' and imp['data']['origin']=='IMPORTED'
 assert env[1]['finance'].get('/api/v2/state').json()['draft']==[]
