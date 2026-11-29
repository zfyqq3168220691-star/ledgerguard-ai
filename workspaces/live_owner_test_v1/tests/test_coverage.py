"""Predetermined synthetic coverage contracts; no model and no old-data writes."""
import copy,json,sqlite3
import pytest
from test_ab import env,call,ok,quote
from test_cd import work
from app import core as c,coverage

def read(env,ident):return env[1]['finance'].get('/api/v2/records/'+ident).json()['record']
def scope(env,complete=True,**changes):
 fields=dict(customer_id='DEMO-C1',warehouse_id='WH-LA01',period_start='2026-09-01',period_end='2026-09-30',native_complete=complete,imported_complete=complete,source_notes='合成全部原生及导入来源，范围由测试契约预先声明',synthetic_ack=True);fields.update(changes)
 return ok(call(env,'declare_coverage_scope',**fields))
def run(env,s=None,**budget):return ok(call(env,'run_coverage',s or scope(env),**budget))
def view(env,r):
 response=env[1]['finance'].get('/api/v2/coverage/runs/'+r['object_id']);assert response.status_code==200,response.text
 return response.json()
def first(env,r):return view(env,r)['findings'][0]
def import_fee(env,req,w,charge_id='COV-EXT',amount='20.00'):
 return ok(call(env,'import_charge',request_id=req['object_id'],work_id=w['id'],charge_id=charge_id,fee_qty='100',unit_price='0.20',amount_ex_tax=amount,charge_date='2026-09-11',source_document='synthetic.csv:row2'))
def count(env,kind):
 with c.connect(env[0].state.db_path) as db:return db.execute('SELECT COUNT(*) FROM records WHERE kind=?',(kind,)).fetchone()[0]
def stored(env):
 with c.connect(env[0].state.db_path) as db:return db.execute('SELECT id,payload FROM records ORDER BY id').fetchall()

def test_covered_generated_retains_amount_and_complete_refs(env):
 q,req,w=work(env);ch=ok(call(env,'generate_draft',request_id=req['object_id']));r=run(env);f=first(env,r)
 assert f['data']['result_category']=='COVERED' and f['data']['query_status']=='FOUND'
 assert f['data']['candidate_charges'][0]['origin']=='GENERATED'
 assert read(env,ch['id'])==ch and ch['data']['amount_ex_tax']=='20.00'
 assert len(f['data']['evidence_refs'])>=20
 assert all(coverage.verify_ref(r['data']['snapshot'],x) for x in f['data']['evidence_refs'])
 assert not coverage.verify_ref(r['data']['snapshot'],{**f['data']['evidence_refs'][0],'value':'wrong'})

def test_no_match_is_scoped_and_does_not_generate_charge(env):
 work(env);r=run(env);f=first(env,r)['data']
 assert f['result_category']=='NO_MATCH_IN_SNAPSHOT' and f['potential_unbilled'] and f['query_status']=='NOT_FOUND'
 assert count(env,'draft')==count(env,'imported')==count(env,'case')==0
 assert '漏收' not in f['explanation'] and f['financial_approval']=='NOT_GRANTED'

def test_incomplete_scope_is_not_unbilled(env):
 work(env);r=run(env,scope(env,False));f=first(env,r)['data']
 assert f['result_category']=='DATA_SCOPE_INCOMPLETE' and f['query_status']=='NOT_FOUND' and not f['potential_unbilled']

def test_two_independent_origins_are_candidates_not_duplicate_conclusion(env):
 q,req,w=work(env);ok(call(env,'generate_draft',request_id=req['object_id']));import_fee(env,req,w)
 f=first(env,run(env))['data'];assert f['result_category']=='MULTIPLE_CANDIDATES'
 assert {x['origin'] for x in f['candidate_charges']}=={'GENERATED','IMPORTED'} and 'total_amount' not in f

def test_same_request_wrong_source_is_ambiguous_not_exact(env):
 q,req,w=work(env);ch=import_fee(env,req,w)
 with c.connect(env[0].state.db_path) as db:
  actor={**dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone()),'reason':'隔离错误关联故障注入'}
  c.add(db,actor,'imported',{**ch['data'],'raw_import_row':{'operation_id':'OTHER-EVENT'}},ch,parent=ch)
 f=first(env,run(env))['data'];assert f['result_category']=='AMBIGUOUS_RELATION' and f['candidate_charges'][0]['relation']=='CANDIDATE_ONLY'

@pytest.mark.parametrize('qty,status,time,attested',[('90','DONE','2026-09-11T10:00:00Z',True),(None,'DONE','2026-09-11T10:00:00Z',True),('100','PROCESSING',None,False),('100','DONE',None,True),('100','DONE','2026-09-11T10:00:00Z',False)])
def test_eligibility_missing_partial_and_untrusted(env,qty,status,time,attested):
 work(env,qty,status=status,completed_at=time,attested=attested)
 f=first(env,run(env))['data'];assert f['result_category']=='UNSUPPORTED_OR_INELIGIBLE' and not f['potential_unbilled'] and f['missing_conditions'] and f['query_status']=='NOT_QUERIED'

def test_multi_event_fixture_is_explicitly_unsupported(env):
 q,req,w=work(env)
 with c.connect(env[0].state.db_path) as db:
  actor=dict(db.execute("SELECT * FROM users WHERE id='warehouse'").fetchone())
  c.add(db,actor,'work',{**w['data'],'operation_id':'SECOND-INJECTED'},w)
 r=run(env);assert r['data']['counts']['UNSUPPORTED_OR_INELIGIBLE']==2

def test_correction_is_grouped_not_added_as_second_charge(env):
 from test_disposition import approved,fields as correction_fields
 q,req,w=work(env);ch=import_fee(env,req,w,amount='21.00');case=ok(call(env,'audit_charge',ch))
 case=ok(call(env,'review_case',case,run_id=case['data']['run_id'],decision='CONFIRMED_EXCEPTION'))
 # Use real B1 commands, not fabricated final resolution.
 case=approved(env,case);fields={**correction_fields(env,case),'fee_qty':'100','amount_ex_tax':'20.00'}
 ok(call(env,'report_correction',case,**fields))
 f=first(env,run(env))['data']
 assert f['result_category']=='AMBIGUOUS_RELATION' and f['independent_charge_count']==1 and len(f['related_corrections'])==1
 assert f['related_corrections'][0]['relation']=='CORRECTION_NOT_ADDITIONAL_CHARGE' and 'total_amount' not in f

def test_revoked_quote_not_eligible(env):
 q,req,w=work(env);ok(call(env,'change_rate_policy',q,who='supervisor',source_quote_id=q['id'],policy='REVOKED',expected_policy_version=0,support_ref='SYNTHETIC-REVOKE',prototype_ack=True))
 assert first(env,run(env))['data']['result_category']=='UNSUPPORTED_OR_INELIGIBLE'

def test_new_snapshot_changes_result_but_retains_old_run_and_review(env):
 q,req,w=work(env);s=scope(env);old=run(env,s);f=first(env,old)
 note=ok(call(env,'review_coverage',f,run_id=old['id'],decision='NEEDS_VERIFICATION',conclusion='核对当前限定来源，等待外部说明'))
 assert run(env,s)['id']==old['id']
 import_fee(env,req,w);new=run(env,s)
 assert new['id']!=old['id'] and first(env,new)['data']['result_category']=='COVERED'
 assert read(env,old['id'])==old and not view(env,old)['current']
 assert call(env,'review_coverage',note,run_id=old['id'],decision='SCOPED_NOTE_RECORDED',conclusion='不能使用过期运行作现时判断').json()['detail']=='COVERAGE_REVIEW_STALE'

def test_not_queried_and_query_failure_are_not_not_found(env,monkeypatch):
 q,req,w=work(env)
 # The API disallows multiple events per request; a separate request is valid.
 r=ok(call(env,'create_request',quote_id=q['id'],sku='SECOND',requested_qty='100',service_day='2026-09-11'));r=ok(call(env,'submit_request',r));r=ok(call(env,'confirm_request',r,who='supervisor'))
 ok(call(env,'create_work',who='warehouse',request_id=r['id'],operation_id='SECOND',sku='SECOND',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SYNTHETIC-WORK',attested=True))
 limited=run(env,max_work_queries=1);rows=view(env,limited)['findings'];assert sorted(x['data']['query_status'] for x in rows)==['NOT_FOUND','NOT_QUERIED']
 assert limited['data']['status']=='PARTIAL'
 def broken(*args):raise RuntimeError('offline injected query failure')
 monkeypatch.setattr(coverage,'exact_lookup',broken)
 r2=run(env,max_work_queries=2);assert all(x['data']['query_status']=='QUERY_FAILED' and x['data']['result_category']=='DATA_SCOPE_INCOMPLETE' for x in view(env,r2)['findings'])

def test_budget_failure_and_atomic_rollback(env,monkeypatch):
 work(env);s=scope(env);before=stored(env)
 assert call(env,'run_coverage',s,max_source_records=1).status_code==422 and stored(env)==before
 original=c.add
 def broken(db,user,kind,*args,**kwargs):
  if kind=='coverage_finding':raise RuntimeError('injected write error')
  return original(db,user,kind,*args,**kwargs)
 monkeypatch.setattr(c,'add',broken)
 with pytest.raises(RuntimeError):call(env,'run_coverage',s)
 assert stored(env)==before

def test_roles_scope_and_csv(env):
 q,req,w=work(env);s=scope(env);r=run(env,s)
 assert call(env,'run_coverage',s,who='warehouse').status_code==403
 assert env[1]['warehouse'].get('/api/v2/coverage').status_code==403
 assert env[1]['warehouse'].get('/api/v2/records/'+r['id']).status_code==404
 assert call(env,'declare_coverage_scope',customer_id='DENIED-C2',warehouse_id='WH-LA01',period_start='2026-09-01',period_end='2026-09-30',source_notes='不能访问的真实存在阴性来源',synthetic_ack=True).status_code==404
 assert call(env,'declare_coverage_scope',customer_id='DEMO-C1',warehouse_id='OTHER',period_start='2026-09-01',period_end='2026-09-30',source_notes='仓库不匹配的范围说明',synthetic_ack=True).status_code==422
 response=env[1]['finance'].get('/api/v2/coverage/runs/'+r['id']+'/export.csv');assert response.status_code==200 and 'NOT_GRANTED' in response.text and r['data']['snapshot_hash'] in response.text

def test_period_dimension_opt_in_and_invalidation(env):
 from test_rate_period import period,report
 from test_rate_period import review,generated
 q,req,w,ch,case=generated(env);review(env,case);p=period(env)
 assert report(env,p)['work_coverage']['status']=='NOT_CHECKED' and report(env,p)['status']=='READY_FOR_INTERNAL_REVIEW_PACK'
 s=scope(env);p=ok(call(env,'enable_period_coverage',p,scope_id=s['id']))
 assert report(env,p)['status']=='BLOCKED' and report(env,p)['fee_dimension']=='FEE_MATERIAL_CHECK_CLEAR'
 r=run(env,s);assert report(env,p)['work_coverage']['status']=='SCOPED_COVERAGE_CLEAR'
 a=ok(call(env,'assess_period',p));p=ok(call(env,'prepare_period',p,who='supervisor',assessment_id=a['id']));assert report(env,p)['prepared_effective']
 import_fee(env,req,w,'SECOND');assert report(env,p)['work_coverage']['status']=='STALE' and not report(env,p)['prepared_effective']
 assert read(env,r['id'])==r

def test_empty_scope_not_clear_and_period_unknown_blocked(env):
 from test_rate_period import period,report
 s=scope(env);r=run(env,s);assert r['data']['total_work']==0
 p=period(env);p=ok(call(env,'enable_period_coverage',p,scope_id=s['id']));assert report(env,p)['work_coverage']['status']=='NEEDS_VERIFICATION' and report(env,p)['status']=='BLOCKED'

def test_coverage_pending_uses_existing_handoff_queue(env):
 work(env);r=run(env);f=first(env,r)
 queue=env[1]['finance'].get('/api/v2/my-work').json();assert any(x['record']['object_id']==f['object_id'] for x in queue['items'])
 assert call(env,'assign_work',items=[{'object_id':f['object_id'],'expected_version':f['version']}],assignee='warehouse',due_at='2026-11-02T10:00:00Z').status_code==409

def test_warehouse_inbox_does_not_leak_finance_coverage_payload(env):
 work(env);r=run(env);f=first(env,r)
 inbox=env[1]['warehouse'].get('/api/v2/my-work?mine=false').json()
 assert f['object_id'] not in json.dumps(inbox)

def test_cross_scope_sources_are_present_but_not_matched(env):
 q,req,w=work(env)
 with c.connect(env[0].state.db_path) as db:
  actor=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone())
  for i,change in enumerate([{'customer_id':'DENIED-C2'},{'warehouse_id':'WH-DENIED'},{'tenant_id':'OTHER-TENANT'}]):
   foreign={**w,**change};c.add(db,actor,'imported',{'request_object_id':req['object_id'],'work_id':w['id'],'sku':'SKU-01','fee_type_code':'RELABELING','unit':'PC','currency':'USD','charge_date':'2026-09-11','origin':'IMPORTED','amount_ex_tax':'20.00','charge_id':'FORBIDDEN-'+str(i)},foreign)
  assert db.execute("SELECT COUNT(*) FROM records WHERE kind='imported'").fetchone()[0]==3
 r=run(env);assert first(env,r)['data']['result_category']=='NO_MATCH_IN_SNAPSHOT'
 assert 'FORBIDDEN-' not in json.dumps(r)

def test_similar_sku_amount_on_other_request_is_not_an_exact_match(env):
 q,req,w=work(env)
 r=ok(call(env,'create_request',quote_id=q['id'],sku='SKU-01',requested_qty='100',service_day='2026-09-11'));r=ok(call(env,'submit_request',r));r=ok(call(env,'confirm_request',r,who='supervisor'))
 w2=ok(call(env,'create_work',who='warehouse',request_id=r['id'],operation_id='OTHER-OP',sku='SKU-01',status='DONE',completed_qty='100',completed_at='2026-09-11T10:00:00Z',evidence_ref='SYNTHETIC-OTHER',attested=True));import_fee(env,r,w2)
 report=view(env,run(env));by={x['data']['work_object_id']:x['data'] for x in report['findings']}
 assert by[w['object_id']]['result_category']=='NO_MATCH_IN_SNAPSHOT' and by[w2['object_id']]['result_category']=='COVERED'

def test_old_charge_source_version_is_not_silently_current(env):
 q,req,w=work(env);ch=import_fee(env,req,w)
 with c.connect(env[0].state.db_path) as db:
  actor=dict(db.execute("SELECT * FROM users WHERE id='warehouse'").fetchone());c.add(db,actor,'work',{**w['data'],'evidence_ref':'SYNTHETIC-NEW'},w,parent=w)
 assert first(env,run(env))['data']['result_category']=='AMBIGUOUS_RELATION'

def test_pending_import_prevents_false_complete_declaration(env):
 q,req,w=work(env)
 with c.connect(env[0].state.db_path) as db:
  actor=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone());c.add(db,actor,'import_batch',{'status':'PREVIEW_READY','task':{'period_start':'2026-09-01','period_end':'2026-09-30'}},w)
 f=first(env,run(env))['data'];assert f['result_category']=='DATA_SCOPE_INCOMPLETE' and f['source_state']['pending_imports']

def test_date_window_excludes_other_month_work(env):
 work(env);r=run(env,scope(env,period_start='2026-10-01',period_end='2026-10-31'))
 assert r['data']['total_work']==0 and r['data']['excluded_outside_window']==1

def test_review_reference_validation_cas_and_failure_rollback(env):
 work(env);r=run(env);f=first(env,r);before=stored(env)
 assert call(env,'review_coverage',f,run_id=r['id'],decision='NEEDS_VERIFICATION',conclusion='不能引用未查询来源记录',evidence_version_ids=['MISSING']).status_code==422
 assert stored(env)==before
 f2=ok(call(env,'review_coverage',f,run_id=r['id'],decision='SCOPED_NOTE_RECORDED',conclusion='仅登记限定范围说明，不确认费用损失',evidence_version_ids=[f['data']['work_version_id']]))
 assert f2['data']['result_category']=='NO_MATCH_IN_SNAPSHOT'
 assert call(env,'review_coverage',f,run_id=r['id'],decision='NEEDS_VERIFICATION',conclusion='旧版本不能覆盖新的意见').status_code==409

def test_source_range_declaration_invalid_input_denied(env):
 assert call(env,'declare_coverage_scope',customer_id='DEMO-C1',warehouse_id='WH-LA01',period_start='2026-10-01',period_end='2026-09-01',source_notes='无效日期窗口的输入',synthetic_ack=True).status_code==422
 assert call(env,'declare_coverage_scope',customer_id='DEMO-C1',warehouse_id='WH-LA01',period_start='2026-09-01',period_end='2026-09-30',source_notes='未经合成数据条件确认',synthetic_ack=False).status_code==422

def test_multiple_request_lines_cannot_be_treated_as_single_supported_work(env):
 q,req,w=work(env)
 with c.connect(env[0].state.db_path) as db:
  actor=dict(db.execute("SELECT * FROM users WHERE id='finance'").fetchone());c.add(db,actor,'line',{'request_object_id':req['object_id'],'sku':'SECOND','requested_qty':'100'},w)
 f=first(env,run(env))['data'];assert f['result_category']=='UNSUPPORTED_OR_INELIGIBLE' and 'SINGLE_CONSISTENT_REQUEST_LINE_REQUIRED' in f['missing_conditions']

def test_run_dedup_and_different_intent_budget_are_traceable(env):
 work(env);s=scope(env);r=run(env,s);again=run(env,s);assert again==r and count(env,'coverage_run')==1
 r2=run(env,s,max_work_queries=2);assert r2['id']!=r['id'] and r2['data']['snapshot_hash']==r['data']['snapshot_hash']

def test_unknown_current_source_never_prepares_even_after_note(env):
 from test_rate_period import generated,review,period,report
 q,req,w,ch,case=generated(env);review(env,case);s=scope(env,False);r=run(env,s);f=first(env,r)
 ok(call(env,'review_coverage',f,run_id=r['id'],decision='SCOPED_NOTE_RECORDED',conclusion='来源不全，仅作为备注保留'))
 p=ok(call(env,'enable_period_coverage',period(env),scope_id=s['id']))
 assert report(env,p)['status']=='BLOCKED' and report(env,p)['work_coverage']['status']=='NEEDS_VERIFICATION'
