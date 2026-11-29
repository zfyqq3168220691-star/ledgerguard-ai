import pytest,copy,json,sqlite3
from concurrent.futures import ThreadPoolExecutor
from test_ab import env,call,ok
from test_f import imported_case,caseview
from test_disposition import mismatch,approved,fingerprint
from app import core as c,classified_evidence as ce

def listing(env,case,who='finance'):return env[1][who].get('/api/v2/evidence/'+case['object_id']).json()
def req(env,case,category='QUANTITY'):return ok(call(env,'open_evidence_request',case,category=category,question='请根据本案合成来源核对证据及边界'))
def entry(env,case,r):return next(x for x in listing(env,case)['requests'] if x['record']['object_id']==r['object_id'])
def material(env,case,r,qty='100',**override):
 snap=caseview(env,case)['input']['data']['snapshot'];op=snap['data']['wms_operations'][0];work=craw(env,snap['bindings']['work'])
 facts={'completed_qty':qty,'completed_at':op['completed_at'],'status':'DONE','request_object_id':work['data']['request_object_id'],'operation_id':op['operation_id'],'sho_id':op['sho_id'],'sku':op['sku']};facts.update(override)
 return ok(call(env,'record_typed_material',r,who='warehouse',base_input_id=r['data']['base_input_id'],work_id=snap['bindings']['work'],document_ref='SYNTHETIC-TYPED-RECEIPT',facts=facts))
def craw(env,ident):return env[1]['finance'].get('/api/v2/records/'+ident).json()['record']
def submit(env,r,refs,who='warehouse'):
 return ok(call(env,'submit_typed_evidence',r,who=who,refs=refs,explanation='按所选精确来源字段提交，仅供人工审阅'))
def accept(env,r,decision='ACCEPT'):
 return call(env,'decide_typed_evidence',r,submission_id=r['data']['latest_submission_id'],decision=decision)
def accepted_quantity(env,qty='100'):
 ch,case=imported_case(env);r=req(env,case);mat=material(env,case,r,qty);r=submit(env,r,ce.refs_for(mat,'work'));r=ok(accept(env,r));return ch,case,r,mat

@pytest.mark.parametrize('qty,expected',[('100','NO_ISSUE_FOUND'),('90','MISMATCH')])
def test_quantity_acceptance_versions_and_explicit_original_flow(env,qty,expected):
 ch,case,r,mat=accepted_quantity(env,qty);before=caseview(env,case)
 assert before['current_run']['data']['result']['audit_result']=='INSUFFICIENT_EVIDENCE'
 assert craw(env,ch['id'])==ch
 reviews=listing(env,case)['review_versions'];assert len(reviews)==1 and not reviews[0]['data']['formal_audit_input_changed']
 r=ok(call(env,'apply_quantity_evidence',r));v=caseview(env,case)
 assert v['pending_reaudit'] and v['current_run']==before['current_run']
 assert v['input']['id']!=before['input']['id'];assert r['data']['status']=='APPLIED'
 transcribed=v['submission'][-1];assert transcribed['created_by']=='finance' and transcribed['data']['material_id']==mat['id']
 assert craw(env,mat['id'])['created_by']=='warehouse'
 t=ok(call(env,'reaudit',v['ticket']));v=caseview(env,case)
 assert v['current_run']['data']['result']['audit_result']==expected
 assert craw(env,ch['id'])==ch and craw(env,before['current_run']['id'])==before['current_run']
 assert call(env,'apply_quantity_evidence',r).status_code==409
 if qty=='100':
  ok(call(env,'review_case',v['case'],run_id=v['current_run']['id'],decision='EVIDENCE_GAP_RESOLVED'))
  t=caseview(env,case)['ticket'];ok(call(env,'close_ticket',t,who='supervisor'))
  assert caseview(env,case)['closure'][-1]['data']['financial_approval']=='NOT_GRANTED'

def test_incomplete_submission_return_and_new_source_retains_history(env):
 _,case=imported_case(env);r=req(env,case);bad=material(env,case,r,None)
 r=submit(env,r,ce.refs_for(bad,'work'));e=entry(env,case,r)
 assert 'work.completed_qty' in e['submission']['data']['check']['missing_fields']
 before=fingerprint(env);assert accept(env,r).status_code==422 and fingerprint(env)==before
 r=ok(accept(env,r,'RETURN'));good=material(env,case,r,'100');r=submit(env,r,ce.refs_for(good,'work'));r=ok(accept(env,r))
 assert len(entry(env,case,r)['decisions'])==2 and craw(env,bad['id'])==bad

@pytest.mark.parametrize('field,value',[('value','FORGED'),('source_sha256','0'*64),('field','data.nonexistent'),('source_version_id','NOT-EXISTS')])
def test_invalid_reference_rejected_not_hidden(env,field,value):
 _,case=imported_case(env);r=req(env,case);mat=material(env,case,r);refs=ce.refs_for(mat,'work');refs[0][field]=value
 before=fingerprint(env);response=call(env,'submit_typed_evidence',r,who='warehouse',refs=refs,explanation='无效字段引用不应被接受')
 assert response.status_code in (404,422) and fingerprint(env)==before

def test_missing_multifield_refs_cannot_be_accepted(env):
 _,case=imported_case(env);r=req(env,case);mat=material(env,case,r)
 r=submit(env,r,[ce.refs_for(mat,'work')[0]])
 assert accept(env,r).status_code==422
 assert len(entry(env,case,r)['submission']['data']['check']['missing_fields'])>5

def test_unqueried_and_missing_field_do_not_become_found(env):
 _,case=imported_case(env);r=req(env,case);r=submit(env,r,[])
 assert entry(env,case,r)['submission']['data']['check']['query_status']=='NOT_QUERIED'
 assert accept(env,r).status_code==422

@pytest.mark.parametrize('field',['operation_id','sho_id','sku','request_object_id'])
def test_wrong_business_link_on_new_material_rejected(env,field):
 _,case=imported_case(env);r=req(env,case)
 with pytest.raises(AssertionError):material(env,case,r,**{field:'OTHER-BUSINESS'})

def test_rate_quote_completeness_and_draft_rejection(env):
 _,case=mismatch(env);r=req(env,case,'RATE');sources=entry(env,case,r)['sources']['quote']
 active=next(x for x in sources if x['record']['data']['status']=='ACTIVE')
 r=submit(env,r,active['refs'],who='finance');r=ok(accept(env,r))
 result=entry(env,case,r)['decisions'][-1]['data']['check']
 assert result['field_refs_complete'] and result['semantic_validation']=='NOT_INDEPENDENTLY_CONFIRMED'
 assert result['financial_approval']=='NOT_GRANTED' and craw(env,case['data']['run_id'])['data']['result']['audit_result']=='MISMATCH'

def test_draft_quote_cannot_be_adopted_as_applicable_rate(env):
 from test_cd import work
 _,req0,event=work(env);ch=ok(call(env,'import_charge',request_id=req0['object_id'],work_id=event['object_id'],charge_id='RATE-ERR',fee_qty='100',unit_price='0.30',amount_ex_tax='30.00',charge_date='2026-09-11',source_document='SYNTHETIC-RATE'))
 case=ok(call(env,'audit_charge',ch));r=req(env,case,'RATE');sources=entry(env,case,r)['sources']['quote'];draft=next(x for x in sources if x['record']['data']['status']=='DRAFT')
 r=submit(env,r,draft['refs'],who='finance');check=entry(env,case,r)['submission']['data']['check']
 assert 'DRAFT_OR_UNSUPPORTED_RATE' in check['relationship_problems'];assert accept(env,r).status_code==422

def test_amount_difference_is_evidence_not_financial_approval(env):
 from test_cd import work
 _,req0,event=work(env);ch=ok(call(env,'import_charge',request_id=req0['object_id'],work_id=event['object_id'],charge_id='AMOUNT-ERR',fee_qty='100',unit_price='0.20',amount_ex_tax='21.00',charge_date='2026-09-11',source_document='SYNTHETIC-AMOUNT'))
 case=ok(call(env,'audit_charge',ch));r=req(env,case,'AMOUNT');e=entry(env,case,r)
 refs=[ref for group in ('charge','work','quote') for ref in next(x for x in e['sources'][group] if x['record']['kind']!='quote' or x['record']['data']['status']=='ACTIVE')['refs']]
 r=submit(env,r,refs,who='finance');r=ok(accept(env,r));check=entry(env,case,r)['decisions'][-1]['data']['check']
 assert check['calculation']['computed_amount']=='20.00' and not check['calculation']['arithmetic_matches']
 assert caseview(env,case)['current_run']['data']['result']['audit_result']=='MISMATCH' and craw(env,ch['id'])==ch

@pytest.mark.parametrize('category',['AUTHORIZATION','DUPLICATE'])
def test_candidates_never_confirm_approval_or_duplicate(env,category):
 _,case=imported_case(env);r=req(env,case,category);snap=caseview(env,case)['input']['data']['snapshot']
 facts={'note':'未签认草案/相似事件，仅为候选，不得批准','status':'DRAFT','signed':False} if category=='AUTHORIZATION' else {'note':'相似费用未证明重复','operation_id':snap['data']['wms_operations'][0]['operation_id'],'related_operation_id':'UNVERIFIED-OTHER-ID'}
 mat=ok(call(env,'record_typed_material',r,who='warehouse',base_input_id=r['data']['base_input_id'],work_id=snap['bindings']['work'],document_ref='SYNTHETIC-CANDIDATE',facts=facts))
 group='document' if category=='AUTHORIZATION' else 'event_note';r=submit(env,r,ce.refs_for(mat,group));r=ok(accept(env,r))
 assert r['data']['status']=='CANDIDATE_RECORDED';e=entry(env,case,r)
 assert e['decisions'][-1]['data']['check']['relationship_status']=='CANDIDATE_ONLY_NEEDS_HUMAN'
 assert call(env,'apply_quantity_evidence',r).status_code==409 and not caseview(env,case)['closure']

@pytest.mark.parametrize('action,who',[('open_evidence_request','warehouse'),('decide_typed_evidence','warehouse'),('apply_quantity_evidence','warehouse'),('submit_typed_evidence','supervisor')])
def test_role_checks_are_server_side(env,action,who):
 _,case=imported_case(env);r=req(env,case);before=fingerprint(env)
 assert call(env,action,case if action=='open_evidence_request' else r,who=who).status_code==403 and fingerprint(env)==before

def test_assignee_and_mixed_source_versions_rejected(env):
 _,case=imported_case(env);r=req(env,case);a=material(env,case,r);b=material(env,case,r,'90');refs=ce.refs_for(a,'work');refs[0]=ce.refs_for(b,'work')[0]
 assert call(env,'submit_typed_evidence',r,refs=ce.refs_for(a,'work'),explanation='财务不能冒充仓库提交').status_code==403
 assert call(env,'submit_typed_evidence',r,who='warehouse',refs=refs,explanation='不能把不同版本字段拼成一个完成记录').status_code==422

def test_source_from_other_case_even_same_scope_rejected(env):
 _,case=imported_case(env);r=req(env,case);mat=material(env,case,r)
 db=c.connect(env[0].state.db_path);actor={'id':'warehouse','role':'WAREHOUSE','tenant_id':case['tenant_id'],'organization_id':case['organization_id'],'reason':'跨案件离线阴性对照'}
 db.execute('BEGIN IMMEDIATE');other=c.add(db,actor,'typed_material',{**mat['data'],'case_object_id':'OTHER-CASE'},case);db.commit();db.close()
 assert call(env,'submit_typed_evidence',r,who='warehouse',refs=ce.refs_for(other,'work'),explanation='其他案件即使同客户也不能引用').status_code==422

def test_version_idempotency_concurrency_rollback(env,monkeypatch):
 _,case=imported_case(env);key='REPEAT-CLASSIFIED-REQUEST';f=dict(category='QUANTITY',question='核验合成实际完工数量')
 a=call(env,'open_evidence_request',case,key=key,**f);b=call(env,'open_evidence_request',case,key=key,**f);assert a.json()==b.json();r=ok(a)
 mat=material(env,case,r);before=fingerprint(env)
 with monkeypatch.context() as ctx:
  ctx.setattr(c,'event',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('ROLLBACK_AFTER_TYPED_WRITE')))
  with pytest.raises(RuntimeError):submit(env,r,ce.refs_for(mat,'work'))
 assert fingerprint(env)==before
 with ThreadPoolExecutor(2) as pool:
  result=list(pool.map(lambda _:call(env,'submit_typed_evidence',r,who='warehouse',refs=ce.refs_for(mat,'work'),explanation='并发提交不可丢失版本'),range(2)))
 assert sorted(x.status_code for x in result)==[200,409]

def test_input_change_expires_other_categories_and_review_version_kept(env):
 _,case,r,mat=accepted_quantity(env)
 other=req(env,case,'RATE');e=entry(env,case,other);refs=next(x for x in e['sources']['quote'] if x['record']['data']['status']=='ACTIVE')['refs']
 other=submit(env,other,refs,who='finance');other=ok(accept(env,other));old=listing(env,case)['review_versions']
 assert len(old)==2 and set(old[-1]['data']['entries'])=={'QUANTITY','RATE'}
 ok(call(env,'apply_quantity_evidence',r));assert entry(env,case,other)['stale']
 assert listing(env,case)['review_versions']==old

def test_b1_active_disposition_cannot_be_bypassed(env):
 _,case=mismatch(env);r=req(env,case);case=approved(env,case)
 snap=caseview(env,case)['input']['data']['snapshot'];response=call(env,'record_typed_material',r,who='warehouse',base_input_id=r['data']['base_input_id'],work_id=snap['bindings']['work'],document_ref='SYNTHETIC-BLOCKED',facts={})
 assert response.status_code==409 and response.json()['detail']=='DISPOSITION_FLOW_ACTIVE'

@pytest.mark.parametrize('dimension',['tenant_id','organization_id','customer_id','warehouse_id'])
def test_typed_read_and_write_scope_revoked(env,dimension):
 _,case=imported_case(env);r=req(env,case);mat=material(env,case,r)
 if dimension in ('tenant_id','organization_id'):
  for session in env[0].state.sessions.values():
   if session['user']['id']=='warehouse':session['user'][dimension]='OTHER'
 else:
  db=c.connect(env[0].state.db_path);db.execute('DELETE FROM grants WHERE user_id=?',('warehouse',));db.execute('INSERT INTO grants VALUES(?,?,?)',('warehouse','OTHER' if dimension=='customer_id' else case['customer_id'],'OTHER' if dimension=='warehouse_id' else case['warehouse_id']));db.close()
 assert env[1]['warehouse'].get('/api/v2/evidence/'+case['object_id']).status_code==404
 assert call(env,'submit_typed_evidence',r,who='warehouse',refs=ce.refs_for(mat,'work'),explanation='撤销范围后不能提交字段资料').status_code==404

def test_expired_rate_is_found_but_not_applicable(env):
 from test_cd import work
 _,req0,event=work(env);ch=ok(call(env,'import_charge',request_id=req0['object_id'],work_id=event['object_id'],charge_id='EXPIRED-RATE',fee_qty='100',unit_price='0.20',amount_ex_tax='20.00',charge_date='2026-10-01',source_document='SYNTHETIC-EXPIRED'))
 case=ok(call(env,'audit_charge',ch));r=req(env,case,'RATE');sources=entry(env,case,r)['sources']['quote'];active=next(x for x in sources if x['record']['data']['status']=='ACTIVE')
 r=submit(env,r,active['refs'],who='finance');check=entry(env,case,r)['submission']['data']['check']
 assert check['query_status']=='FOUND' and 'RATE_NOT_EFFECTIVE' in check['relationship_problems']
 assert accept(env,r).status_code==422

def test_nonexistent_field_not_manufactured_as_null_source(env):
 _,case=imported_case(env);r=req(env,case,'AUTHORIZATION');snap=caseview(env,case)['input']['data']['snapshot']
 mat=ok(call(env,'record_typed_material',r,who='warehouse',base_input_id=r['data']['base_input_id'],work_id=snap['bindings']['work'],document_ref='SYNTHETIC-NO-NOTE',facts={'status':'DRAFT','signed':False}))
 refs=ce.refs_for(mat,'document');assert not any(x['key']=='document.note' for x in refs)
 refs.append({'key':'document.note','field':'data.note','source_version_id':mat['id'],'value':None,'source_sha256':mat['sha256']})
 assert call(env,'submit_typed_evidence',r,who='warehouse',refs=refs,explanation='不存在字段不能伪装成真实空值').status_code==422

def test_duplicate_dependency_and_extra_material_field_rejected(env):
 _,case=imported_case(env);r=req(env,case);mat=material(env,case,r);refs=ce.refs_for(mat,'work')
 assert call(env,'submit_typed_evidence',r,who='warehouse',refs=refs+[refs[0]],explanation='重复依赖不得接受').status_code==422
 snap=caseview(env,case)['input']['data']['snapshot']
 assert call(env,'record_typed_material',r,who='warehouse',base_input_id=r['data']['base_input_id'],work_id=snap['bindings']['work'],document_ref='SYNTHETIC-INVALID',facts={'sql':'SELECT secret FROM other'}).status_code==422

def test_pending_later_candidate_cannot_be_bypassed(env):
 from test_cd import work
 _,req0,event=work(env);ch=ok(call(env,'generate_draft',request_id=req0['object_id']));case=ok(call(env,'audit_charge',ch));r=req(env,case)
 v=caseview(env,case);op=v['input']['data']['snapshot']['data']['wms_operations'][0]
 case=ok(call(env,'report_later_evidence',case,who='warehouse',base_input_id=v['input']['id'],work_id=v['input']['data']['snapshot']['bindings']['work'],operation_id=op['operation_id'],sho_id=op['sho_id'],sku=op['sku'],completed_qty='90',document_ref='SYNTHETIC-PENDING'))
 assert not listing(env,case)['can_mutate']
 assert call(env,'submit_typed_evidence',r,who='warehouse',refs=[],explanation='不能绕过待核验的后续材料').json()['detail']=='LATER_EVIDENCE_REVIEW_REQUIRED'

def test_new_input_review_deltas_and_old_set_immutable(env):
 _,case,r,mat=accepted_quantity(env,'90');first=listing(env,case)['review_versions'][0];ok(call(env,'apply_quantity_evidence',r));v=caseview(env,case);ok(call(env,'reaudit',v['ticket']))
 case=caseview(env,case)['case'];r=req(env,case);mat=material(env,case,r,'100');r=submit(env,r,ce.refs_for(mat,'work'));ok(accept(env,r));history=listing(env,case)['review_versions']
 assert history[0]==first and len(history)==2
 assert next(x for x in history[-1]['data']['changes'] if x['key']=='work.completed_qty')['before']=='90'
 assert next(x for x in history[-1]['data']['changes'] if x['key']=='work.completed_qty')['after']=='100'
