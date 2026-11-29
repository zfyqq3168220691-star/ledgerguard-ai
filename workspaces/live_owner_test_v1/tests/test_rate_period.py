import pytest,sqlite3,copy,csv,io
from concurrent.futures import ThreadPoolExecutor
from test_ab import env,call,ok,quote
from test_cd import work
from test_f import caseview,imported_case,flow
from test_disposition import fingerprint
from app import core as c,audit

def read(env,ident):return env[1]['finance'].get('/api/v2/records/'+ident).json()['record']
def generated(env):
 q,req,w=work(env);ch=ok(call(env,'generate_draft',request_id=req['object_id']));case=ok(call(env,'audit_charge',ch));return q,req,w,ch,case
def revise(env,q,price='0.30',start='2026-10-01',end='2026-10-31'):
 return ok(call(env,'revise_quote',q,customer_id=q['customer_id'],unit_price=price,valid_from=start,valid_to=end))
def policy(env,target,old,mode,version=0,key=None,who='supervisor'):
 return call(env,'change_rate_policy',target,who=who,key=key,source_quote_id=old['id'],policy=mode,expected_policy_version=version,support_ref='SYNTHETIC-RATE-POLICY-REVIEW',prototype_ack=True)
def revalidate(env,case,q):
 current=read(env,case['object_id'])
 return call(env,'revalidate_case_rate',current,quote_id=q['id'],base_input_id=current['data']['input_id'],base_run_id=current['data']['run_id'],acknowledge_superseded_work=True)
def period(env):return ok(call(env,'create_period',customer_id='DEMO-C1',period_start='2026-09-01',period_end='2026-09-30'))
def report(env,p):return env[1]['finance'].get('/api/v2/periods/'+p['object_id']).json()['report']
def review(env,case):
 v=caseview(env,case);return ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))

def test_future_only_preserves_old_quote_charge_and_run(env):
 q,req,w,ch,case=generated(env);before=caseview(env,case);draft=revise(env,q);p=ok(policy(env,draft,q,'FUTURE_ONLY'));latest=read(env,q['object_id'])
 assert latest['data']['unit_price']=='0.30' and p['data']['cutover_day']=='2026-10-01'
 v=caseview(env,case);assert not v['stale_sources'] and v['current_run']==before['current_run'] and read(env,ch['id'])==ch and ch['data']['amount_ex_tax']=='20.00'
 assert read(env,q['id'])==q
 history=env[1]['finance'].get('/api/v2/rate-history/'+q['object_id']).json();assert history['charges'][0]['applicability']['effective_to']=='2026-09-30'
 assert call(env,'create_request',quote_id=latest['id'],sku='NEXT',requested_qty='100',service_day='2026-10-01').status_code==200

def test_explicit_retain_allows_existing_but_not_new_old_version(env):
 q,req,w=work(env);draft=revise(env,q);assert call(env,'generate_draft',request_id=req['object_id']).status_code==409
 ok(policy(env,draft,q,'RETAIN_HISTORICAL'));ch=ok(call(env,'generate_draft',request_id=req['object_id']));assert ch['data']['amount_ex_tax']=='20.00' and ch['data']['quote_id']==q['id']
 assert call(env,'create_request',quote_id=q['id'],sku='NEW',requested_qty='100',service_day='2026-09-11').status_code==409

def test_history_correction_new_input_rate_error_never_edits_amount(env):
 q,req,w,ch,case=generated(env);before=caseview(env,case);review(env,case);draft=revise(env,q,'0.25','2026-09-01','2026-09-30');p=ok(policy(env,draft,q,'HISTORICAL_CORRECTION'));newq=read(env,q['object_id'])
 assert caseview(env,case)['stale_sources'];assert call(env,'review_case',read(env,case['object_id']),run_id=case['data']['run_id'],decision='EVIDENCE_GAP_RESOLVED').status_code==409
 new=ok(revalidate(env,case,newq));v=caseview(env,new)
 assert v['current_run']['data']['result']['audit_result']=='MISMATCH' and {x['code'] for x in v['current_run']['data']['result']['findings']}=={'R_RATE'}
 assert len(v['runs'])==2 and v['current_run']['data']['parent_run_id']==before['current_run']['id']
 assert read(env,before['current_run']['id'])==before['current_run'] and read(env,ch['id'])==ch and v['case']['data']['review_status']=='PENDING'
 snap=v['input']['data']['snapshot'];assert snap['bindings']['quote']==newq['id'] and snap['data']['fee_charges'][0]['amount_ex_tax']=='20.00'
 assert all(audit.verify_ref(snap,x) for x in v['current_run']['data']['result']['evidence'])

def test_revoke_blocks_new_requests_billing_review_and_period(env):
 q,req,w,ch,case=generated(env);p=period(env);review(env,case);assert report(env,p)['status']=='READY_FOR_INTERNAL_REVIEW_PACK'
 ok(policy(env,q,q,'REVOKED'));assert report(env,p)['status']=='BLOCKED'
 assert 'RATE_POLICY_BLOCKED' in {x['code'] for x in report(env,p)['blockers']}
 assert call(env,'generate_draft',request_id=req['object_id']).status_code==409
 assert call(env,'create_request',quote_id=q['id'],sku='NEXT',requested_qty='100',service_day='2026-09-11').status_code==409
 assert revalidate(env,case,q).status_code==409

def test_prepare_requires_current_review_and_exact_assessment(env):
 q,req,w,ch,case=generated(env);p=period(env);assert 'CURRENT_HUMAN_REVIEW_REQUIRED' in {x['code'] for x in report(env,p)['blockers']}
 a0=ok(call(env,'assess_period',p));assert call(env,'prepare_period',p,who='supervisor',assessment_id=a0['id']).status_code==409
 review(env,case);a=ok(call(env,'assess_period',p));assert a['data']['report']['status']=='READY_FOR_INTERNAL_REVIEW_PACK'
 p2=ok(call(env,'prepare_period',p,who='supervisor',assessment_id=a['id']));r=report(env,p2);assert r['prepared_effective'] and r['financial_approval']=='NOT_GRANTED'
 ok(policy(env,q,q,'REVOKED'));assert not report(env,p2)['prepared_effective'];assert read(env,p['id'])==p
 assert call(env,'prepare_period',p2,who='supervisor',assessment_id=a['id']).status_code==409

def test_unresolved_quantity_ticket_and_candidate_authorization_block_period(env):
 ch,case=imported_case(env);p=period(env);assert report(env,p)['status']=='BLOCKED'
 t=ok(call(env,'open_ticket',case));r=report(env,p);assert 'OPEN_TICKET' in {x['code'] for x in r['blockers']}
 req=ok(call(env,'open_evidence_request',read(env,case['object_id']),category='AUTHORIZATION',question='请核对正式收费授权材料是否充分'))
 assert 'UNRESOLVED_EVIDENCE_REQUEST' in {x['code'] for x in report(env,p)['blockers']}
 assert env[1]['warehouse'].get('/api/v2/periods/'+p['object_id']).status_code==403

def test_empty_period_and_unaudited_charges_never_ready(env):
 p=period(env);assert report(env,p)['blockers'][0]['code']=='NO_CHARGES'
 q,req,w=work(env);ok(call(env,'generate_draft',request_id=req['object_id']));assert report(env,p)['blockers'][0]['code']=='AUDIT_REQUIRED'

@pytest.mark.parametrize('mode',['RETAIN_HISTORICAL','FUTURE_ONLY','REVOKED','HISTORICAL_CORRECTION'])
def test_wrong_role_cannot_set_policy(env,mode):
 q=quote(env);before=fingerprint(env);assert policy(env,q,q,mode,who='finance').status_code==403 and fingerprint(env)==before

def test_scope_period_and_quote_guards(env):
 q,req,w,ch,case=generated(env);customer=ok(call(env,'create_customer',name='另一合成客户'));other=ok(call(env,'create_quote',customer_id=customer['object_id'],unit_price='.20',valid_from='2026-09-01',valid_to='2026-09-30'));other=ok(call(env,'activate_quote',other,who='supervisor',demo_policy_ack=True))
 assert policy(env,other,q,'RETAIN_HISTORICAL').status_code==422
 assert revalidate(env,case,other).status_code==422
 assert env[1]['finance'].get('/api/v2/rate-history/DENIED-C2').status_code in (404,422)
 p=period(env);otherp=ok(call(env,'create_period',customer_id=customer['object_id'],period_start='2026-09-01',period_end='2026-09-30'));a=ok(call(env,'assess_period',otherp))
 assert call(env,'prepare_period',p,who='supervisor',assessment_id=a['id']).status_code==422

def test_retain_cannot_allow_overlap_and_disabled_current_quote_blocks(env):
 q=quote(env);draft=revise(env,q,'.25','2026-09-01','2026-09-30');ok(policy(env,draft,q,'RETAIN_HISTORICAL'))
 assert call(env,'activate_quote',draft,who='supervisor',demo_policy_ack=True).status_code==409
 assert policy(env,draft,q,'FUTURE_ONLY',1).status_code==422

def test_policy_cas_and_idempotent_retry(env):
 q=quote(env);r=ok(policy(env,q,q,'RETAIN_HISTORICAL',key='rate-policy-idem'));assert ok(policy(env,q,q,'RETAIN_HISTORICAL',key='rate-policy-idem'))==r
 assert policy(env,q,q,'REVOKED',0).status_code==409
 p=ok(policy(env,q,q,'REVOKED',1));assert p['version']==2 and read(env,r['id'])==r

def test_concurrent_policy_decisions_reject_lost_update(env):
 q=quote(env)
 with ThreadPoolExecutor(2) as ex:rr=list(ex.map(lambda _:policy(env,q,q,'RETAIN_HISTORICAL'),range(2)))
 assert sorted(r.status_code for r in rr)==[200,409]

def test_policy_midwrite_failure_rolls_back_publication(env,monkeypatch):
 q=quote(env);draft=revise(env,q);before=fingerprint(env);real=c.add
 def broken(db,user,kind,*a,**kw):
  if kind=='rate_policy':raise sqlite3.IntegrityError('injected')
  return real(db,user,kind,*a,**kw)
 monkeypatch.setattr(c,'add',broken);assert policy(env,draft,q,'FUTURE_ONLY').status_code==409;assert fingerprint(env)==before and read(env,q['object_id'])==draft

def test_revalidation_failure_rolls_back_input_run_and_selection(env,monkeypatch):
 q,req,w,ch,case=generated(env);before=fingerprint(env);real=audit.run
 def broken(*a,**kw):raise sqlite3.IntegrityError('injected')
 monkeypatch.setattr(audit,'run',broken);assert revalidate(env,case,q).status_code==409 and fingerprint(env)==before

def test_revalidation_supersedes_old_evidence_and_rebinds_ticket(env):
 ch,case=imported_case(env);v=caseview(env,case);q=read(env,v['input']['data']['snapshot']['bindings']['quote']);t=ok(call(env,'open_ticket',case));case=read(env,case['object_id']);req=ok(call(env,'open_evidence_request',case,category='QUANTITY',question='请核实原始合成完成数量'))
 new=ok(revalidate(env,case,q));v=caseview(env,new);assert v['ticket']['data']['input_id']==v['input']['id'] and v['ticket']['data']['status']=='WAITING_EVIDENCE'
 assert read(env,req['object_id'])['data']['status']=='SUPERSEDED_BY_RATE_REVALIDATION' and read(env,t['id'])==t

def test_export_reports_blockers_without_approval(env):
 p=period(env);r=env[1]['finance'].get('/api/v2/periods/'+p['object_id']+'/export.csv');assert r.status_code==200
 row=next(csv.DictReader(io.StringIO(r.text.lstrip('\ufeff'))));assert row['status']=='BLOCKED' and row['blockers']=='NO_CHARGES' and row['financial_approval']=='NOT_GRANTED'

def test_new_human_review_invalidates_old_period_assessment(env):
 q,req,w,ch,case=generated(env);p=period(env);review(env,case);a=ok(call(env,'assess_period',p));review(env,case)
 assert call(env,'prepare_period',p,who='supervisor',assessment_id=a['id']).status_code==409

def test_disabling_current_version_overrides_historical_retention(env):
 q,req,w,ch,case=generated(env);ok(policy(env,q,q,'RETAIN_HISTORICAL'));disabled=ok(call(env,'disable_quote',q,who='supervisor'))
 assert caseview(env,case)['stale_sources'] and revalidate(env,case,q).status_code==409

def test_future_cutover_day_does_not_keep_old_binding(env):
 q=ok(call(env,'create_quote',customer_id='DEMO-C1',unit_price='.20',valid_from='2026-09-01',valid_to='2026-10-31'));q=ok(call(env,'activate_quote',q,who='supervisor',demo_policy_ack=True))
 req=ok(call(env,'create_request',quote_id=q['id'],sku='FUTURE',requested_qty='100',service_day='2026-10-01'));req=ok(call(env,'submit_request',req));draft=revise(env,q);ok(policy(env,draft,q,'FUTURE_ONLY'))
 assert call(env,'confirm_request',req,who='supervisor').status_code==409
 assert read(env,req['id'])==req

def test_corrected_case_quantity_followup_keeps_new_quote_binding(env):
 ch,case=imported_case(env);v=caseview(env,case);q=read(env,v['input']['data']['snapshot']['bindings']['quote']);draft=revise(env,q,'.25','2026-09-01','2026-09-30');ok(policy(env,draft,q,'HISTORICAL_CORRECTION'));newq=read(env,q['object_id']);case=ok(revalidate(env,case,newq));t=ok(call(env,'open_ticket',case));v=caseview(env,case);op=v['input']['data']['snapshot']['data']['wms_operations'][0]
 t=ok(call(env,'submit_evidence',t,who='warehouse',work_id=v['input']['data']['snapshot']['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],completed_qty='100',document_ref='SYNTHETIC-QUANTITY'))
 t=ok(call(env,'decide_evidence',t,submission_id=t['data']['latest_submission_id'],decision='ACCEPT'));t=ok(call(env,'reaudit',t));v=caseview(env,case)
 assert v['input']['data']['snapshot']['bindings']['quote']==newq['id'] and 'R_RATE' in {f['code'] for f in v['current_run']['data']['result']['findings']}

def test_closed_disposition_counts_as_handled_but_revoke_blocks_and_does_not_reopen(env):
 from test_disposition import mismatch,approved,fields
 ch,case=mismatch(env);case=approved(env,case);case=ok(call(env,'report_correction',case,**fields(env,case)));case=ok(call(env,'verify_disposition',case));case=ok(call(env,'close_disposition',case,who='supervisor'))
 p=period(env);assert report(env,p)['status']=='READY_FOR_INTERNAL_REVIEW_PACK'
 q=read(env,caseview(env,case)['input']['data']['snapshot']['bindings']['quote']);ok(policy(env,q,q,'REVOKED'));assert report(env,p)['status']=='BLOCKED' and revalidate(env,case,q).status_code==409

def test_revoked_old_quote_cannot_be_accepted_as_current_rate_evidence(env):
 from app import classified_evidence as ce
 from test_classified_evidence import req,submit,entry,accept
 q,req0,w,ch,case=generated(env);draft=revise(env,q,'.25','2026-09-01','2026-09-30');ok(policy(env,draft,q,'HISTORICAL_CORRECTION'));newq=read(env,q['object_id']);case=ok(revalidate(env,case,newq));r=req(env,case,'RATE');r=submit(env,r,ce.refs_for(q,'quote'),who='finance')
 assert 'RATE_POLICY_NOT_APPLICABLE' in entry(env,case,r)['submission']['data']['check']['relationship_problems'] and accept(env,r).status_code==422

def test_prepared_list_exposes_later_invalidation_and_warehouse_cannot_list(env):
 q,req0,w,ch,case=generated(env);review(env,case);p=period(env);a=ok(call(env,'assess_period',p));p=ok(call(env,'prepare_period',p,who='supervisor',assessment_id=a['id']));ok(policy(env,q,q,'REVOKED'))
 row=env[1]['finance'].get('/api/v2/lists/billing_period').json()['items'][0]
 assert row['data']['status']=='PREPARED_INTERNAL_ONLY' and row['preparation']['status']=='BLOCKED' and not row['preparation']['prepared_effective']
 assert env[1]['warehouse'].get('/api/v2/lists/billing_period').status_code==403

def test_period_creation_accepts_exact_current_customer_version_from_ui(env):
 customer=env[1]['finance'].get('/api/v2/records/DEMO-C1').json()['record']
 p=ok(call(env,'create_period',customer_id=customer['id'],period_start='2026-09-01',period_end='2026-09-30'))
 assert p['customer_id']=='DEMO-C1' and report(env,p)['status']=='BLOCKED'

def test_rate_difference_does_not_hide_quantity_gap_on_existing_ticket(env):
 ch,case=imported_case(env);ticket=ok(call(env,'open_ticket',case));case=read(env,case['object_id']);q=read(env,caseview(env,case)['input']['data']['snapshot']['bindings']['quote']);draft=revise(env,q,'.25','2026-09-01','2026-09-30');ok(policy(env,draft,q,'HISTORICAL_CORRECTION'));case=ok(revalidate(env,case,read(env,q['object_id'])));v=caseview(env,case)
 assert v['ticket']['data']['status']=='WAITING_EVIDENCE' and 'completed_qty' in v['input']['data']['snapshot']['missing_evidence']
 assert read(env,ticket['id'])==ticket
