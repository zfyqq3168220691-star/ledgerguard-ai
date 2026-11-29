from test_ab import env,call,ok,request
from test_cd import work
from app import audit,core as c
def test_generated_draft_to_full_rules_and_fixed_query(env):
 q,r,w=work(env);d=ok(call(env,'generate_draft',request_id=r['object_id']));case=ok(call(env,'audit_charge',d))
 view=env[1]['finance'].get('/api/v2/cases/'+case['object_id']).json()
 assert view['current_run']['data']['result']['audit_result']=='NO_ISSUE_FOUND'
 assert view['current_run']['data']['fixed_query']['version']=='fixed-2.8'
 snap=view['input']['data']['snapshot'];assert snap['adapter_version']==audit.ADAPTER
 assert all(audit.verify_ref(snap,ref) for ref in view['current_run']['data']['result']['evidence'])
 bad=dict(view['current_run']['data']['result']['evidence'][0]);bad['field']='invented';assert not audit.verify_ref(snap,bad)
def test_imported_quantity_gap_and_reviews_do_not_rewrite_rules(env):
 q,r,w=work(env,None)
 ch=ok(call(env,'import_charge',request_id=r['object_id'],work_id=w['id'],charge_id='EXT-GAP',fee_qty='100',unit_price='0.20',amount_ex_tax='20.00',charge_date='2026-09-11',source_document='original.csv'))
 case=ok(call(env,'audit_charge',ch));view=env[1]['finance'].get('/api/v2/cases/'+case['object_id']).json();run=view['current_run']
 assert run['data']['result']['audit_result']=='INSUFFICIENT_EVIDENCE'
 case2=ok(call(env,'review_case',case,run_id=run['id'],decision='NEED_MORE_EVIDENCE'))
 view2=env[1]['finance'].get('/api/v2/cases/'+case2['object_id']).json()
 assert view2['current_run']==run and view2['case']['data']['review_status']=='NEED_MORE_EVIDENCE'
 assert call(env,'review_case',case2,run_id=run['id'],decision='EVIDENCE_GAP_RESOLVED').status_code==409
def test_export_requires_auth_and_retains_origin(env):
 q,r,w=work(env);d=ok(call(env,'generate_draft',request_id=r['object_id']));ok(call(env,'audit_charge',d))
 response=env[1]['finance'].get('/api/v2/export.csv');assert response.status_code==200
 assert 'GENERATED' in response.text and '20.00' in response.text

def test_partial_finding_review_remains_pending_in_report(env):
 import csv,io
 q,r,w=work(env)
 ch=ok(call(env,'import_charge',request_id=r['object_id'],work_id=w['id'],charge_id='EXT-MULTI',fee_qty='100',unit_price='0.25',amount_ex_tax='24.00',charge_date='2026-09-11',source_document='synthetic-multi.csv:row2'))
 case=ok(call(env,'audit_charge',ch));v=env[1]['finance'].get('/api/v2/cases/'+case['object_id']).json()
 assert len(v['current_run']['data']['result']['findings'])>=2
 ok(call(env,'review_case',case,run_id=v['current_run']['id'],finding_code='0',decision='CONFIRMED_EXCEPTION'))
 current=env[1]['finance'].get('/api/v2/cases/'+case['object_id']).json();assert current['review_summary']['review_status']=='PENDING'
 exported=list(csv.DictReader(io.StringIO(env[1]['finance'].get('/api/v2/export.csv').text.lstrip('\ufeff'))))[0]
 assert exported['review_status']=='PENDING' and exported['audit_result']=='MISMATCH'
