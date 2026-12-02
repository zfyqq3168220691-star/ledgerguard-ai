import json,os,sqlite3,csv,io
from pathlib import Path
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse,Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from . import core as c,schemas as m,upstream as u,auth,audit,collaboration as f,demo,billing,conflict,disposition as disp,classified_evidence as ce,batch_import,operations
from . import rate_history,periods
from . import accounts,attachments,maintenance,coverage,handoff,workbench,batch_audit
from . import evidence_review

ACTIONS={
 'prepare_handoff':('FINANCE',None,handoff.Prepare,handoff.prepare),
 'create_handoff_package':('FINANCE',None,handoff.Create,handoff.create),
 'import_handoff_receipt':('FINANCE','handoff_package',handoff.ImportReceipt,handoff.import_receipt),
 'declare_coverage_scope':('FINANCE',None,coverage.Scope,coverage.declare),
 'run_coverage':('FINANCE','coverage_scope',coverage.Execute,coverage.execute),
 'review_coverage':('FINANCE','coverage_finding',coverage.Review,coverage.review),
 'enable_period_coverage':('FINANCE','billing_period',coverage.Enable,coverage.enable),
 'create_account':('ADMIN',None,accounts.Create,accounts.create),
 'change_account':('ADMIN','account',accounts.Change,accounts.change),
 'revoke_account_sessions':('ADMIN','account',m.Empty,accounts.revoke),
 'reset_account_password':('ADMIN','account',accounts.Password,accounts.reset_password),
 'upload_attachment':(('FINANCE','WAREHOUSE'),'case',attachments.Upload,attachments.upload),
 'review_attachment':('FINANCE','attachment',attachments.Review,attachments.review),
 'purge_attachment':('ADMIN','attachment',m.Empty,attachments.purge),
 'create_business_backup':('ADMIN',None,m.Empty,maintenance.backup),
 'change_rate_policy':('SUPERVISOR','quote',rate_history.Policy,rate_history.change),
 'revalidate_case_rate':('FINANCE','case',rate_history.Revalidate,rate_history.revalidate),
 'create_period':('FINANCE',None,periods.Create,periods.create),
 'assess_period':('FINANCE','billing_period',m.Empty,periods.assess),
 'prepare_period':('SUPERVISOR','billing_period',periods.Prepare,periods.prepare),
 'preview_import':('FINANCE',None,batch_import.Preview,batch_import.preview),
 'commit_import':('FINANCE','import_batch',m.Empty,batch_import.commit),
 'assign_work':(('FINANCE','SUPERVISOR'),None,operations.Assign,operations.assign),
 'mark_notice_read':(('FINANCE','SUPERVISOR','WAREHOUSE'),'notification',m.Empty,operations.mark_read),
 'open_evidence_request':('FINANCE','case',ce.Open,ce.open_request),
 'record_typed_material':(('FINANCE','WAREHOUSE'),'evidence_request',ce.Material,ce.record_material),
 'submit_typed_evidence':(('FINANCE','WAREHOUSE'),'evidence_request',ce.Submit,ce.submit),
 'decide_typed_evidence':('FINANCE','evidence_request',ce.Decide,ce.decide),
 'apply_quantity_evidence':('FINANCE','evidence_request',m.Empty,ce.apply_quantity),
 'propose_disposition':('FINANCE','case',disp.Proposal,disp.propose),
 'decide_disposition':('SUPERVISOR','case',disp.Decision,disp.decide),
 'report_correction':('FINANCE','case',disp.Correction,disp.report),
 'verify_disposition':('FINANCE','case',m.Empty,disp.verify),
 'close_disposition':('SUPERVISOR','case',m.Empty,disp.close),
 'return_disposition':('SUPERVISOR','case',m.Empty,disp.return_failed),
 'create_customer':('FINANCE',None,m.Customer,u.create_customer),
 'create_quote':('FINANCE',None,m.Quote,u.create_quote),
 'revise_quote':('FINANCE','quote',m.Quote,u.revise_quote),
 'activate_quote':('SUPERVISOR','quote',m.Activate,u.activate_quote),
 'disable_quote':('SUPERVISOR','quote',m.Empty,u.disable_quote),
 'create_request':('FINANCE',None,m.RequestFields,u.create_request),
 'submit_request':('FINANCE','request',m.Empty,lambda d,a,f,t:u.transition_request(d,a,f,t,'SUBMITTED',['DRAFT'])),
 'confirm_request':('SUPERVISOR','request',m.Empty,lambda d,a,f,t:u.transition_request(d,a,f,t,'CONFIRMED',['SUBMITTED'])),
 'create_work':('WAREHOUSE',None,m.Work,u.create_work),
 'revise_work':('WAREHOUSE','work',m.Work,u.revise_work),
 'generate_draft':('FINANCE',None,m.Generate,u.generate),
 'import_charge':('FINANCE',None,m.Import,u.imported),
 'audit_charge':('FINANCE',('draft','imported'),m.Empty,audit.open_case),
 'review_case':('FINANCE','case',m.Review,audit.review),
 'open_ticket':('FINANCE','case',m.Ticket,f.open_ticket),
 'submit_evidence':('WAREHOUSE','ticket',m.Evidence,f.submit),
 'decide_evidence':('FINANCE','ticket',evidence_review.Decision,f.decide),
 'reaudit':('FINANCE','ticket',m.Empty,f.reaudit),
 'close_ticket':('SUPERVISOR','ticket',m.Empty,f.close),
 'load_import_demo':('FINANCE',None,m.Empty,demo.load_imported),
 'report_later_evidence':('WAREHOUSE','case',m.LaterEvidence,conflict.report),
 'decide_later_evidence':('FINANCE','case',m.Decision,conflict.decide),
 'reaudit_case':('FINANCE','case',m.Empty,conflict.reaudit),
}
KINDS=('customer','quote','request','line','work','draft','imported','case','ticket','input','run','submission','evidence_decision','review','closure','reaudit_link')
def create_app(db_path,origin='http://127.0.0.1:18210',testing=False):
 if not testing:
  allowed=(c.ROOT.parents[1]/'outputs/live_owner_test_v1').resolve();resolved=Path(db_path).resolve()
  if not resolved.is_relative_to(allowed) or resolved.suffix!='.db':raise ValueError('RUNTIME_DATABASE_MUST_BE_ISOLATED_PHASE4_1A_PATH')
 c.init(db_path);batch_import.init(db_path);operations.init(db_path);accounts.init(db_path);attachments.init(db_path)
 app=FastAPI(title='LedgerGuard 2.0 Stage 3 case workbench',docs_url=None,redoc_url=None,openapi_url=None)
 app.state.db_path=str(db_path);auth.install(app,db_path,origin,testing);operations.install(app,db_path);periods.install(app,db_path);accounts.install(app,db_path);attachments.install(app,db_path);maintenance.install(app,db_path);coverage.install(app,db_path);handoff.install(app,db_path);workbench.install(app,db_path)
 batch_audit.install(app,db_path);batch_import.install(app,db_path)
 from .investigation.api import install as install_investigation
 install_investigation(app,db_path,testing)
 from evidence_tasks.api import install as install_evidence_tasks
 install_evidence_tasks(app,db_path)
 from .evidence_review import install as install_evidence_review
 install_evidence_review(app,db_path)
 from .agent_batches import install as install_agent_batches
 install_agent_batches(app,db_path)
 @app.exception_handler(billing.BillingBlocked)
 async def billing_blocked(request,exc):return JSONResponse({'detail':exc.detail,'billing':exc.billing},status_code=exc.status_code)
 @app.get('/api/v2/billing/{ident}')
 def readiness(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(db_path)
  try:return billing.readiness(db,user,ident)
  finally:db.close()
 @app.get('/api/v2/health')
 def health():return {'version':'case-workbench-stage3-v1','agent_enabled':hasattr(app.state,'owner_live') and app.state.owner_live.public_status()['state']=='READY','production_agent_enabled':False,'model_calls':app.state.rag_engine.provider.ledger.stats('LIVE')['attempts'],'mode':'OWNER_AUTHORIZED_LIVE_READ_ONLY' if hasattr(app.state,'owner_live') else 'LOCAL_SYNTHETIC_PROTOTYPE','rag_version':'7.1d.2-v1','investigation_version':'7.1d.2-v1','live_authorized':app.state.agent_engine.status()['state']=='READY','evidence_contract_version':__import__('evidence_tasks.contracts',fromlist=['VERSION']).VERSION}
 @app.get('/api/v2/capabilities')
 def capabilities(request:Request):
  user=app.state.authenticate(request)['user']
  return {key:{'role':role,'target_kind':kind,'fields':schema.model_json_schema()} for key,(role,kind,schema,fn) in ACTIONS.items() if user['role'] in (role if isinstance(role,tuple) else (role,))}
 @app.post('/api/v2/commands/{action}/{target_id}')
 def command(action:str,target_id:str,body:m.Command,request:Request):
  info=app.state.authenticate(request,True);user={**info['user'],'reason':body.reason}
  if action not in ACTIONS:c.fail('UNKNOWN_ACTION',404)
  role,kind,schema,fn=ACTIONS[action]
  if user['role'] not in (role if isinstance(role,tuple) else (role,)):c.fail('ROLE_FORBIDDEN',403)
  try:fields=schema.model_validate(body.fields)
  except (ValidationError,ValueError):c.fail('INVALID_FIELDS',422)
  idem=request.headers.get('idempotency-key','')
  if not 8<=len(idem)<=100:c.fail('IDEMPOTENCY_KEY_REQUIRED',422)
  key=c.sha([user['id'],idem]);fingerprint=c.sha([action,target_id,body.model_dump()]);db=c.connect(db_path)
  try:
   db.execute('BEGIN IMMEDIATE');accounts.validate_session(db,info);target=c.get(db,user,target_id,kind,current=True) if kind else None
   if not kind and target_id!='_':c.fail('CREATION_TARGET_MUST_BE_EMPTY',422)
   old=db.execute('SELECT * FROM receipts WHERE id=?',(key,)).fetchone()
   if old:
    if old['fingerprint']!=fingerprint:c.fail('IDEMPOTENCY_CONFLICT')
    db.rollback();return json.loads(old['payload'])
   if body.expected_version!=(target['version'] if target else 0):c.fail('STALE_VERSION')
   if target and action not in ('upload_attachment','propose_disposition','decide_disposition','report_correction','verify_disposition','close_disposition','return_disposition'):disp.legacy_guard(db,user,target)
   audit_reused=action=='audit_charge' and db.execute("SELECT 1 FROM business_keys WHERE namespace='case' AND key=?",(target['object_id'],)).fetchone() is not None
   obj=fn(db,user,fields,target)
   if not audit_reused:
    c.event(db,user,action,body.reason,obj);operations.sync_index(db,user,obj)
   response={'record':obj,'financial_approval':'NOT_GRANTED'}
   if action=='audit_charge':
    response['audit_reused']=audit_reused
    response['audit_stale_sources']=audit.stale(db,obj)
   db.execute('INSERT INTO receipts VALUES(?,?,?)',(key,fingerprint,c.canonical(response)))
   db.commit()
   if action in ('change_account','revoke_account_sessions','reset_account_password'):app.state.revoke_sessions(obj['data']['user_id'])
   return response
  except sqlite3.IntegrityError:
   db.rollback();c.fail('INTEGRITY_CONFLICT')
  except BaseException:db.rollback();raise
  finally:db.close()
 @app.get('/api/v2/state')
 def state(request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(db_path)
  try:
   data={k:c.all_heads(db,user,k) for k in KINDS[:9]}
   for req in data['request']:req['billing']=billing.readiness(db,user,req['id'])
   for case in data['case']:
    run=c.raw(db,case['data']['run_id'])
    case['effective']={'stale':bool(audit.stale(db,case)),'audit_result':run['data']['result']['audit_result'],'pending_reaudit':run['data']['input_id']!=case['data']['input_id']}
    case['workflow']=audit.view(db,user,case)['workflow']
   for ticket in data['ticket']:
    ticket['workflow']=next(x['workflow'] for x in data['case'] if x['object_id']==ticket['data']['case_object_id'])
   data['kpi']={'requests':len(data['request']),'work_done':sum(x['data']['status']=='DONE' for x in data['work']),'drafts':len(data['draft']),'imported':len(data['imported']),'audit_cases':len(data['case']),'audit_exceptions':sum(x['effective']['audit_result']!='NO_ISSUE_FOUND' for x in data['case']),'open_tickets':sum(x['data']['status']!='CLOSED' for x in data['ticket']),'closed_tickets':sum(x['data']['status']=='CLOSED' and not audit.stale(db,c.head(db,x['data']['case_object_id'])) for x in data['ticket'])}
   # Separate mutually exclusive rule results and overlapping human/workflow dimensions.
   cases=data['case'];data['kpi'].update({
    'audit_exceptions':sum(x['effective']['audit_result']=='MISMATCH' for x in cases),
    'insufficient_evidence':sum(x['effective']['audit_result']=='INSUFFICIENT_EVIDENCE' for x in cases),
    'not_eligible':sum(x['effective']['audit_result']=='NOT_ELIGIBLE' for x in cases),
    'pending_reaudit':sum(x['effective']['pending_reaudit'] for x in cases),
    'human_confirmed':sum('CONFIRMED_EXCEPTION' in disp.findings_states(db,user,x)[1].values() for x in cases),
    'disposition_closed':sum(x['data'].get('disposition_status')=='CLOSED' and not x['effective']['stale'] for x in cases)})
   return data
  finally:db.close()
 @app.get('/api/v2/evidence/{ident}')
 def evidence_view(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(db_path)
  try:return ce.view(db,user,c.get(db,user,ident,'case',current=True))
  finally:db.close()
 @app.get('/api/v2/records/{ident}')
 def record(ident:str,request:Request,archive:bool=False):
  user=app.state.authenticate(request)['user'];db=c.connect(db_path)
  try:
   r=c.get(db,user,ident,current=True) if c.head(db,ident) else c.get(db,user,ident)
   history=[c.unpack(x) for x in db.execute('SELECT payload FROM records WHERE object_id=? ORDER BY version',(r['object_id'],))]
   refs=[{'relation':x['relation'],'record':c.get(db,user,x['target_id'])} for x in db.execute('SELECT * FROM edges WHERE source_id=?',(r['id'],)) if r['kind']!='handoff_item' or c.permitted(db,user,c.raw(db,x['target_id']))]
   events=[json.loads(x[0]) for x in db.execute('SELECT payload FROM events') if json.loads(x[0])['object_id']==r['object_id']]
   result={'record':r,'history':history,'references':refs,'events':events}
   if r['kind']=='customer':
    from .customer_names import display_name
    r['display_name']=display_name(r)
   if archive:
    from . import archive as directory
    if r['kind'] in directory.KINDS:result['archive']=directory.context(db,user,r,directory.business_today(),detail=True)
   return result
  finally:db.close()
 @app.get('/api/v2/cases/{ident}')
 def case_view(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(db_path)
  try:return audit.view(db,user,c.get(db,user,ident,'case',current=True))
  finally:db.close()
 @app.get('/api/v2/trace/{ident}')
 def trace(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(db_path)
  try:
   root=c.get(db,user,ident,current=True) if c.head(db,ident) else c.get(db,user,ident)
   nodes={};edges=[];queue=[root['id']]
   while queue and len(nodes)<100:
    key=queue.pop()
    if key in nodes:continue
    nodes[key]=c.get(db,user,key)
    for edge in db.execute('SELECT * FROM edges WHERE source_id=?',(key,)):
     target=c.get(db,user,edge['target_id']);edges.append(dict(edge));queue.append(target['id'])
   return {'root_id':root['id'],'nodes':list(nodes.values()),'edges':edges,'truncated':bool(queue)}
  finally:db.close()
 @app.get('/api/v2/export.csv')
 def export(request:Request):
  user=app.state.authenticate(request)['user']
  if user['role'] not in ('FINANCE','SUPERVISOR'):c.fail('ROLE_FORBIDDEN',403)
  db=c.connect(db_path)
  try:
   output=io.StringIO();writer=csv.writer(output);writer.writerow(['charge_id','origin','amount_ex_tax','audit_result','review_status','run_input_id','run_id','current_input_id','pending_reaudit','stale','financial_approval','disposition_status','correction_id','reported_correction_amount','verification_run_id','closure_type'])
   def safe(v):
    v=str(v);return "'"+v if v[:1] in ('=','+','-','@') else v
   for case in c.all_heads(db,user,'case'):
    charge=c.get(db,user,case['data']['charge_version_id']);r=c.get(db,user,case['data']['run_id'])
    summary=audit.view(db,user,case)['review_summary']['review_status']
    p=disp.current(db,user,case);pd=p['data'] if p else {};corr=c.get(db,user,pd['correction_id'],'correction') if pd.get('correction_id') else None;v=c.get(db,user,pd['verification_id'],'resolution_verification') if pd.get('verification_id') else None
    closure=c.get(db,user,pd['closure_id'],'closure') if pd.get('closure_id') else None
    writer.writerow([safe(x) for x in [case['data']['charge_id'],case['data']['origin'],charge['data']['amount_ex_tax'],r['data']['result']['audit_result'],summary,r['data']['input_id'],r['id'],case['data']['input_id'],r['data']['input_id']!=case['data']['input_id'],bool(audit.stale(db,case)),'NOT_GRANTED',pd.get('status',''),corr['id'] if corr else '',corr['data']['amount_ex_tax'] if corr else '',v['data']['run_id'] if v else '',closure['data']['closure_type'] if closure else '']])
   return Response('\ufeff'+output.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="ledgerguard-2-audit.csv"'})
  finally:db.close()
 from rag.api import install as install_rag
 install_rag(app,testing)
 dist=c.ROOT/'frontend/dist'
 if dist.exists():app.mount('/',StaticFiles(directory=dist,html=True),name='unified-ui')
 return app
def main():
 import uvicorn
 port=int(os.environ.get('LEDGERGUARD_2_PORT','18210'))
 path=os.environ.get('LEDGERGUARD_2_DB',str(c.ROOT.parents[1]/'outputs/live_owner_test_v1/runtime/ledgerguard_2.db'))
 uvicorn.run(create_app(path,f'http://127.0.0.1:{port}'),host='127.0.0.1',port=port,access_log=False,proxy_headers=False)
if __name__=='__main__':main()
