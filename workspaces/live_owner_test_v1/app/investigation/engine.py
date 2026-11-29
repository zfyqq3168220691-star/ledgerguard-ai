from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor,TimeoutError as FutureTimeout
from time import perf_counter
from pydantic import ValidationError
from .contracts import Step,Limits,InvestigationError,VERSION
from .policy import b2,route,remaining,report_from_tools
from .providers import provider as select_provider
from .validation import validate

def execute(bundle,limits=None,provider=None):
    started=perf_counter();limits=limits or Limits();t,baseline=b2(bundle,limits);routing=route(bundle,t,baseline)
    base=deepcopy(report_from_tools(t));before=t.bundle['bundle_hash'];model_steps=0;local_tokens=0;error=None;final=None;checks=[];state='SKIPPED'
    if routing['eligible']:
        state='INVESTIGATION_INCOMPLETE'
        p=provider or select_provider('mock')
        if getattr(p,'name',None)!='mock':raise InvestigationError('REAL_PROVIDER_NOT_AUTHORIZED')
        pool=ThreadPoolExecutor(max_workers=1)
        agent_started_calls=len(t.trace)
        try:
            for _ in range(limits.max_rounds):
                t.check_time()
                # No background callable receives a writable DB or model key.
                context={'case_id':bundle['case_id'],'input_version_id':bundle['input_version_id'],
                    'candidates':[{'id':i,'kind':bundle['nodes'][i]['kind']} for i in baseline['additional_sources']],
                    'visited':list(t.visited),'remaining_queries':limits.max_queries-len(t.trace),
                    'remaining_records':limits.max_records-len(t.visited),
                    'observations':[{'id':n['id'],'kind':n['kind'],'fields':deepcopy(n['data'])} for n in t.returned.values()],
                    'evidence':[{k:e[k] for k in ('source_type','source_version_id','field','value','evidence_id')} for e in t.evidence.values() if e['field'] in ('status','completed_qty','signed','decision')]}
                prompt_estimate=(len(str(context))+3)//4
                if local_tokens+prompt_estimate+limits.max_output_tokens>limits.max_tokens:raise InvestigationError('TOKEN_BUDGET_EXCEEDED')
                local_tokens+=prompt_estimate
                model_steps+=1
                future=pool.submit(p.step,context)
                try:raw=future.result(timeout=max(.001,limits.timeout_seconds-(perf_counter()-started)))
                except FutureTimeout:future.cancel();raise InvestigationError('PROVIDER_TIMEOUT')
                if len(str(raw))>limits.max_output_tokens*8:raise InvestigationError('OUTPUT_BUDGET_EXCEEDED')
                local_tokens+=(len(str(raw))+3)//4
                if local_tokens>limits.max_tokens:raise InvestigationError('TOKEN_BUDGET_EXCEEDED')
                if len(str(raw))+sum(len(str(x)) for x in t.returned.values())>limits.max_tokens*4:raise InvestigationError('TOKEN_BUDGET_EXCEEDED')
                step=Step.model_validate(raw)
                if bool(step.calls)==bool(step.final):raise InvestigationError('INVALID_STEP_PROTOCOL')
                if step.final:
                    final,checks=validate(step.final,t);state=final.status;break
                for call in step.calls:
                    if len(t.trace)-agent_started_calls>=limits.max_agent_calls:raise InvestigationError('AGENT_CALL_BUDGET_EXCEEDED')
                    if any(q['tool']==call.name and q['arguments']==call.arguments.model_dump() for q in t.trace):raise InvestigationError('REPEATED_MODEL_CALL')
                    t.call(call.name,call.arguments.model_dump())
            if final is None:raise InvestigationError('ROUND_BUDGET_EXCEEDED')
        except (ValidationError,InvestigationError) as ex:
            error=str(ex) if isinstance(ex,InvestigationError) else 'INVALID_MODEL_JSON_OR_SCHEMA';final=None;checks=[]
        except Exception:error='PROVIDER_OR_TOOL_FAILED';final=None;checks=[]
        finally:pool.shutdown(wait=False,cancel_futures=True)
    if t.bundle['bundle_hash']!=before:raise InvestigationError('BUNDLE_MUTATED')
    out=report_from_tools(t)
    return {'schema_version':VERSION,'audit_case_id':bundle['case_id'],'case_version_id':bundle['case_version_id'],
        'input_version_id':bundle['input_version_id'],'input_hash':bundle['input_hash'],'bundle_hash':bundle['bundle_hash'],
        'run_id':bundle['run_id'],'router':routing,'b2':baseline,'b2_result':base,'status':state,'error_code':error,
        'known_facts':out['evidence_references'],'candidate_relationships':[],
        'conflicting_evidence':[x for x in baseline['gaps'] if 'CONFLICT' in x],
        'missing_evidence':baseline['gaps'],'recommended_next_actions':final.next_actions if final else ['HUMAN_REVIEW'],
        'claims':final.model_dump(mode='json')['claims'] if final else [],'claim_checks':checks,
        **out,'limits':limits.model_dump(mode='json'),'model_metadata':{'provider':'mock','model':'bounded-planner-4.2-v1','mock_steps':model_steps,'real_model_status':'REAL_MODEL_NOT_RUN'},
        'cost':{'real_model_calls':0,'actual_input_tokens':None,'actual_output_tokens':None,'actual_api_cost_usd':'0',
            'mock_steps':model_steps,'local_heuristic_tokens':local_tokens,'local_estimate_basis':'characters/4, offline control only; not provider usage',
            'estimated_real_cost_usd':None,'real_cost_status':'NOT_RUN','vendor_invoice':'NOT_VERIFIED'},
        'elapsed_ms':round((perf_counter()-started)*1000,3),'requires_human_review':True,'financial_approval':'NOT_GRANTED',
        'limitations':['合成离线Mock协议，不证明真实模型取证效果','来源真实可核验不等于业务解释、授权或审批成立','候选及历史材料不自动接纳','B2额外 bounded-scan 同条件比较必须单列']}
