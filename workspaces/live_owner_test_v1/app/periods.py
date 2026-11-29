"""Version-bound internal review-pack preparation. No billing approval or financial total."""
import csv,io
from datetime import date
from pydantic import Field,model_validator
from fastapi import Request,Query
from fastapi.responses import Response
from . import core as c,schemas as m,audit,disposition,rate_history

class Create(m.Strict):
 customer_id:str=Field(max_length=100)
 period_start:date
 period_end:date
 @model_validator(mode='after')
 def valid(self):
  if self.period_end<self.period_start:raise ValueError('invalid period')
  return self
class Prepare(m.Strict):assessment_id:str=Field(max_length=100)
def create(db,user,f,target):
 from .upstream import reference,fresh
 customer=reference(db,user,f.customer_id,'customer');fresh(db,customer)
 key=c.sha([customer[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')]+[str(f.period_start),str(f.period_end)])
 if db.execute("SELECT 1 FROM business_keys WHERE namespace='billing_period' AND key=?",(key,)).fetchone():c.fail('PERIOD_ALREADY_EXISTS')
 p=c.add(db,user,'billing_period',{'period_start':str(f.period_start),'period_end':str(f.period_end),'status':'DRAFT','prepared_fingerprint':None,'prepared_assessment_id':None,'scope':'INTERNAL_REVIEW_PACK_ONLY','financial_approval':'NOT_GRANTED'},customer,{'customer':customer['id']})
 db.execute('INSERT INTO business_keys VALUES(?,?,?)',('billing_period',key,p['object_id']));return p
def evaluate(db,user,period):
 d=period['data'];items=[];blockers=[]
 charges=[r for kind in ('draft','imported') for r in c.all_heads(db,user,kind) if all(r[k]==period[k] for k in ('tenant_id','organization_id','customer_id','warehouse_id')) and d['period_start']<=r['data']['charge_date']<=d['period_end']]
 def block(charge,code,detail):blockers.append({'charge_id':charge['data'].get('charge_id',charge['object_id']) if charge else None,'charge_object_id':charge['object_id'] if charge else None,'code':code,'detail':detail})
 if not charges:block(None,'NO_CHARGES','账期没有费用，不能以空集合证明准备完成。')
 for charge in sorted(charges,key=lambda x:x['object_id']):
  start=len(blockers);row={'charge_object_id':charge['object_id'],'charge_version_id':charge['id'],'charge_id':charge['data'].get('charge_id',charge['object_id']),'origin':charge['data']['origin'],'charge_date':charge['data']['charge_date'],'original_amount_ex_tax':charge['data']['amount_ex_tax'],'financial_approval':'NOT_GRANTED','case_id':None,'audit_result':None,'run_id':None,'input_id':None,'review_id':None,'quote_applicability':None,'disposition':None,'evidence_requests':[],'ticket':None}
  key=db.execute("SELECT object_id FROM business_keys WHERE namespace='case' AND key=?",(charge['object_id'],)).fetchone()
  if not key:
   block(charge,'AUDIT_REQUIRED','费用尚未运行规则稽核。');q=c.get(db,user,charge['data']['quote_id'],'quote');row['quote_applicability']=rate_history.assess(db,q,charge['data']['charge_date'],True)
  else:
   case=c.get(db,user,key[0],'case',current=True);inp=c.get(db,user,case['data']['input_id'],'input');run=c.get(db,user,case['data']['run_id'],'run');snap=inp['data']['snapshot'];q=c.get(db,user,snap['bindings']['quote'],'quote')
   row.update({'case_id':case['object_id'],'case_version_id':case['id'],'input_id':inp['id'],'run_id':run['id'],'audit_result':run['data']['result']['audit_result'],'review_id':case['data'].get('latest_review_id'),'quote_applicability':rate_history.assess(db,q,charge['data']['charge_date'],True)})
   stale=audit.stale(db,case)
   if stale:block(charge,'STALE_AUDIT','来源或报价政策已经不适用，必须重新核验。')
   if run['data']['input_id']!=inp['id']:block(charge,'REAUDIT_REQUIRED','当前输入尚未执行规则，不能沿用旧结果。')
   p=disposition.current(db,user,case);handled=False
   if p:
    row['disposition']={'id':p['id'],'status':p['data']['status'],'treatment':p['data']['treatment'],'input_id':p['data']['input_id'],'run_id':p['data']['run_id'],'closure_id':p['data'].get('closure_id')}
    handled=p['data']['status']=='CLOSED' and p['data']['input_id']==inp['id'] and p['data']['run_id']==run['id'] and bool(p['data'].get('closure_id')) and not stale
    if not handled:block(charge,'DISPOSITION_UNRESOLVED','暂缓、转交、待核验或失效处理均不能算已解决。')
   if not handled:
    if run['data']['result']['audit_result']!='NO_ISSUE_FOUND':block(charge,'UNRESOLVED_RULE_RESULT','仍有规则差异、证据不足或不适用。')
    review=c.raw(db,row['review_id']) if row['review_id'] else None
    if not review or review['data']['run_id']!=run['id'] or review['data']['input_id']!=inp['id'] or review['data']['decision']!='EVIDENCE_GAP_RESOLVED':block(charge,'CURRENT_HUMAN_REVIEW_REQUIRED','尚无绑定当前输入和运行的完整人工复核。')
   if case['data'].get('ticket_object_id'):
    t=c.get(db,user,case['data']['ticket_object_id'],'ticket',current=True);row['ticket']={'id':t['id'],'status':t['data']['status']}
    if t['data']['status']!='CLOSED' and not handled:block(charge,'OPEN_TICKET','补证工单尚未关闭。')
   for req in c.all_heads(db,user,'evidence_request'):
    if req['data']['case_object_id']!=case['object_id']:continue
    row['evidence_requests'].append({'id':req['id'],'status':req['data']['status'],'category':req['data']['category']})
    if req['data']['status'] in ('WAITING_MATERIAL','SUBMITTED','ACCEPTED_FOR_REVIEW','CANDIDATE_RECORDED'):block(charge,'UNRESOLVED_EVIDENCE_REQUEST','资料待办或候选授权/重复关系仍未解决；找到来源不等于结论成立。')
   row['attachments']=[]
   for a in c.all_heads(db,user,'attachment'):
    if a['data']['case_object_id']!=case['object_id']:continue
    row['attachments'].append({'id':a['id'],'status':a['data']['status'],'base_input_id':a['data']['base_input_id'],'content_sha256':a['data']['content_sha256']})
    if a['data']['base_input_id']==inp['id'] and a['data']['status'] in ('SUBMITTED','RETURNED_FOR_RESUBMISSION'):block(charge,'B5_ATTACHMENT_REVIEW_REQUIRED','候选附件尚待财务整理审阅；字节校验不证明业务内容。')
  if row['quote_applicability'] and not row['quote_applicability']['valid']:block(charge,'RATE_POLICY_BLOCKED',row['quote_applicability']['code'])
  row['blockers']=blockers[start:];items.append(row)
 # Exclude the period's prepared marker and the assessment itself from the input fingerprint.
 basis={'period_object_id':period['object_id'],'customer_id':period['customer_id'],'warehouse_id':period['warehouse_id'],'period_start':d['period_start'],'period_end':d['period_end'],'items':items,'blockers':blockers,'policy':'internal-review-pack-b4-v1'}
 from .coverage import period_status
 coverage=period_status(db,user,period)
 if coverage['required']:
  basis['work_coverage']=coverage
  if coverage['status']!='SCOPED_COVERAGE_CLEAR':block(None,'COVERAGE_REVIEW_REQUIRED','作业覆盖检查仍未执行、过期或有未决事项；不等同真实漏计。')
 fingerprint=c.sha(basis);ready=not blockers
 return {**basis,'work_coverage':coverage,'fee_dimension':'BLOCKED' if any(x['code']!='COVERAGE_REVIEW_REQUIRED' for x in blockers) else 'FEE_MATERIAL_CHECK_CLEAR','fingerprint':fingerprint,'status':'READY_FOR_INTERNAL_REVIEW_PACK' if ready else 'BLOCKED','prepared_effective':ready and d.get('prepared_fingerprint')==fingerprint,'recorded_prepared_assessment_id':d.get('prepared_assessment_id'),'charge_count':len(charges),'financial_approval':'NOT_GRANTED','business_authorization':'NOT_VERIFIED','meaning':'仅内部复核资料包完整性，不批准收费、开票或付款；未启用覆盖要求时不证明作业全量已计费。'}
def assess(db,user,f,period):
 report=evaluate(db,user,period)
 return c.add(db,user,'period_assessment',{'period_object_id':period['object_id'],'report':report,'fingerprint':report['fingerprint'],'financial_approval':'NOT_GRANTED'},period,{'period':period['id']})
def prepare(db,user,f,period):
 assessment=c.get(db,user,f.assessment_id,'period_assessment')
 if assessment['data']['period_object_id']!=period['object_id']:c.fail('CROSS_PERIOD_ASSESSMENT',422)
 report=evaluate(db,user,period)
 if assessment['data']['fingerprint']!=report['fingerprint']:c.fail('PERIOD_ASSESSMENT_STALE')
 if report['status']!='READY_FOR_INTERNAL_REVIEW_PACK':c.fail('PERIOD_BLOCKERS_REMAIN')
 return c.add(db,user,'billing_period',{**period['data'],'status':'PREPARED_INTERNAL_ONLY','prepared_fingerprint':report['fingerprint'],'prepared_assessment_id':assessment['id'],'financial_approval':'NOT_GRANTED'},period,{'assessment':assessment['id']},parent=period)
def install(app,path):
 @app.get('/api/v2/rate-history/{ident}')
 def history(ident:str,request:Request):
  user=app.state.authenticate(request)['user'];db=c.connect(path)
  try:return rate_history.impact(db,user,ident)
  finally:db.close()
 @app.get('/api/v2/periods/{ident}')
 def period(ident:str,request:Request,offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=50)):
  user=app.state.authenticate(request)['user']
  if user['role'] not in ('FINANCE','SUPERVISOR'):c.fail('ROLE_FORBIDDEN',403)
  db=c.connect(path)
  try:
   db.execute('BEGIN');p=c.get(db,user,ident,'billing_period',current=True);report=evaluate(db,user,p)
   cases={row['charge_object_id']:row['case_id'] for row in report['items']}
   blockers=[{**blocker,'case_id':cases.get(blocker['charge_object_id'])} for blocker in report['blockers'][:50]]
   report={**report,'item_total':len(report['items']),'items':report['items'][offset:offset+limit],'blockers_total':len(report['blockers']),'blockers':blockers}
   assessments=[{**r,'data':{**r['data'],'report':{'status':r['data']['report']['status']}}} for r in c.all_heads(db,user,'period_assessment') if r['data']['period_object_id']==p['object_id']]
   return {'record':p,'report':report,'assessments':assessments}
  finally:db.close()
 @app.get('/api/v2/periods/{ident}/export.csv')
 def export(ident:str,request:Request):
  user=app.state.authenticate(request)['user']
  if user['role'] not in ('FINANCE','SUPERVISOR'):c.fail('ROLE_FORBIDDEN',403)
  db=c.connect(path)
  try:
   db.execute('BEGIN');p=c.get(db,user,ident,'billing_period',current=True);report=evaluate(db,user,p);out=io.StringIO();writer=csv.writer(out);writer.writerow(['period','status','prepared_effective','charge_id','origin','original_amount_ex_tax','audit_result','run_id','blockers','financial_approval'])
   for row in report['items'] or [{}]:
    values=[p['object_id'],report['status'],report['prepared_effective'],row.get('charge_id',''),row.get('origin',''),row.get('original_amount_ex_tax',''),row.get('audit_result',''),row.get('run_id',''),' | '.join(x['code'] for x in row.get('blockers',report['blockers'])),'NOT_GRANTED'];writer.writerow(["'"+str(x) if str(x).startswith(('=','+','-','@')) else x for x in values])
   return Response('\ufeff'+out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="internal-review-pack.csv"'})
  finally:db.close()
