"""Append-only, reproducible role workflow examples built through business handlers."""
import json
import random
from decimal import Decimal
from . import core as c, accounts, operations, workbench

KEY='role-workflows-20261202-v1'
NAMES=['锦禾日用','远川户外','栖木家居','云帆服饰','澄溪文创','南屿百货','山棠运动','青川个护']


def ensure(path):
 from .main import ACTIONS
 db=c.connect(path)
 try:
  db.execute('BEGIN IMMEDIATE')
  if db.execute("SELECT 1 FROM agent_batches WHERE status IN ('QUEUED','RUNNING') LIMIT 1").fetchone():c.fail('DEMO_SEED_BATCH_RUNNING')
  db.execute('CREATE TABLE IF NOT EXISTS role_demo_runs(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
  old=db.execute('SELECT payload FROM role_demo_runs WHERE id=?',(KEY,)).fetchone()
  if old:return {**json.loads(old[0]),'already_seeded':True}
  actors={who:{**{k:row[k] for k in ('id','role','tenant_id','organization_id')},'reason':'初始化岗位演示业务链及待办'} for who in ('finance','warehouse','supervisor') if (row:=db.execute('SELECT * FROM users WHERE id=?',(who,)).fetchone())}
  assert len(actors)==3
  def run(action,target=None,who='finance',**fields):
   role,kind,schema,fn=ACTIONS[action];actor=actors[who]
   if actor['role'] not in (role if isinstance(role,tuple) else (role,)):c.fail('ROLE_FORBIDDEN',403)
   if target:target=c.get(db,actor,target['object_id'],kind,current=True)
   result=fn(db,actor,schema.model_validate(fields),target)
   c.event(db,actor,action,actor['reason'],result,{'demo_scenario_set':KEY})
   operations.sync_index(db,actor,result);return result
  customers=[]
  for customer in c.all_heads(db,actors['finance'],'customer'):
   if not all(c.permitted(db,actors[who],customer) for who in ('warehouse','supervisor')):continue
   if any(q['customer_id']==customer['object_id'] and q['data']['status']=='ACTIVE' and q['data']['valid_from']<='2027-01-31' and q['data']['valid_to']>='2026-12-01' for q in c.all_heads(db,actors['finance'],'quote')):continue
   customers.append(customer)
  while len(customers)<8:customers.append(run('create_customer',name=NAMES[len(customers)]))
  customers=sorted(customers,key=lambda r:r['object_id'])[:8]
  expected=[];quotes=[];rng=random.Random(20261202)
  for index,customer in enumerate(customers):
   draft=run('create_quote',customer_id=customer['object_id'],unit_price=['0.20','0.25','0.15','0.30'][index%4],valid_from='2027-01-01',valid_to='2027-01-31')
   expected.append({'id':draft['object_id'],'kind':'quote','stage':'QUOTE_APPROVAL'})
   if index<4:
    quote=run('create_quote',customer_id=customer['object_id'],unit_price='0.20',valid_from='2026-12-01',valid_to='2026-12-31')
    quotes.append(run('activate_quote',quote,who='supervisor',demo_policy_ack=True))
  def request(quote,code,qty='100',confirm=True):
   req=run('create_request',quote_id=quote['id'],sku='SKU-'+code,requested_qty=qty,service_day='2026-12-02')
   req=run('submit_request',req)
   return run('confirm_request',req,who='supervisor') if confirm else req
  for index,quote in enumerate(quotes):
   req=request(quote,'APV-'+str(index+1),str(rng.choice([60,80,100,120])),False)
   expected.append({'id':req['object_id'],'kind':'request','stage':'REQUEST_APPROVAL'})
  def audit_case(index,code,qty='100',missing=False,difference=False):
   req=request(quotes[index%4],code,qty)
   work=run('create_work',who='warehouse',request_id=req['object_id'],operation_id='OP-'+code,sku=req['data']['sku'],status='DONE',completed_qty=None if missing else qty,completed_at='2026-12-02T08:00:00Z',evidence_ref='REC-'+code,attested=not missing)
   amount=Decimal(qty)*Decimal('0.20')+(Decimal('1.00') if difference else Decimal('0'))
   charge=run('import_charge',request_id=req['object_id'],work_id=work['object_id'],charge_id='FEE-'+code,fee_qty=qty,unit_price='0.20',amount_ex_tax=str(amount.quantize(Decimal('.01'))),charge_date='2026-12-02',source_document='warehouse-charges-202612.xlsx:charges:row'+str(index+2),note='贴标服务费用')
   return run('audit_charge',charge),work,req
  for index in range(4):
   qty=str([60,80,100,120][index]);case,work,req=audit_case(index,'CLOSE-202612-'+str(index+1),qty,missing=True)
   ticket=run('open_ticket',case,assignee='warehouse')
   ticket=run('submit_evidence',ticket,who='warehouse',work_id=work['id'],operation_id=work['data']['operation_id'],sho_id=req['data']['sho_id'],sku=req['data']['sku'],completed_qty=qty,document_ref='REC-CLOSE-202612-'+str(index+1))
   ticket=run('decide_evidence',ticket,submission_id=ticket['data']['latest_submission_id'],decision='ACCEPT')
   ticket=run('reaudit',ticket);root=c.head(db,case['object_id'])
   run('review_case',root,run_id=root['data']['run_id'],decision='EVIDENCE_GAP_RESOLVED')
   expected.append({'id':case['object_id'],'kind':'case','stage':'AWAITING_SUPERVISOR'})
  for index in range(4):
   case,work,req=audit_case(index,'ADJUST-202612-'+str(index+1),difference=True)
   case=run('review_case',case,run_id=case['data']['run_id'],decision='CONFIRMED_EXCEPTION')
   case=run('propose_disposition',case,treatment='EXTERNAL_CORRECTION',basis=f"完工凭证{work['data']['evidence_ref']}记录100件，适用单价0.20 USD/件，导入费用多计1.00 USD，申请外部更正。",next_owner='finance')
   expected.append({'id':case['object_id'],'kind':'case','stage':'DISPOSITION_PROPOSED'})
  for index,missing in enumerate((False,True)):
   case,work,req=audit_case(index,'WH-202612-'+str(index+1),missing=missing,difference=not missing)
   run('open_ticket',case,assignee='warehouse')
  projection=workbench.Projection(db,actors['supervisor']);mine=[projection.build(r) for r in projection.roots() if projection.build(r)['mine']]
  assert len(expected)==20 and len(mine)>15
  assert {e['id'] for e in expected}<={r['id'] for r in mine}
  report={'scenario_set':KEY,'created_supervisor_tasks':expected,'supervisor_pending_total':len(mine),'warehouse_examples':['FEE-WH-202612-1','FEE-WH-202612-2'],'financial_approval':'NOT_GRANTED'}
  db.execute('INSERT INTO role_demo_runs VALUES(?,?)',(KEY,c.canonical(report)));db.commit();return report
 except BaseException:db.rollback();raise
 finally:db.close()
