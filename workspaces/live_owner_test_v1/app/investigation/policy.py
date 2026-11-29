"""Versioned deterministic baseline. Candidate overflow is explicitly reported."""
from copy import deepcopy
from .contracts import InvestigationError,Limits
from .tools import Tools,tool_for

def remaining(t):return min(t.limits.max_queries-len(t.trace),t.limits.max_records-len(t.visited))

def b1(bundle,limits=None,tools=None):
    t=tools or Tools(bundle,limits)
    for key in ('request','work','quote'):
        ident=bundle['current'].get(key)
        if ident:
            try:t.call(tool_for(bundle['nodes'][ident]['kind']),{'record_id':ident})
            except InvestigationError:break
    return t

def b2(bundle,limits=None,scan=False):
    t=b1(bundle,limits);gaps=[]
    # All explicit source edges and exact note IDs are eligible, including history.
    def follow_explicit():
        for _ in range(t.limits.max_depth+1):
            t.discover_explicit()
            explicit=sorted(i for i in t.explicit if i not in t.visited and i!=bundle['current']['charge'] and t.depths[i]<=t.limits.max_depth)
            if not explicit or remaining(t)<=0:break
            for ident in explicit:
                if remaining(t)<=0:break
                n=bundle['nodes'].get(ident)
                try:t.call(tool_for(n['kind']) if n else 'lookup_case_history',{'record_id':ident})
                except InvestigationError as ex:gaps.append(str(ex))
    follow_explicit()
    candidates=sorted(i for i in bundle['current']['history'] if i not in t.visited)
    # Do not silently assert that an arbitrarily truncated candidate list is complete.
    # A bounded-scan sensitivity baseline is ALWAYS evaluated on the same dataset.
    if candidates and len(candidates)>remaining(t) and not scan:
        gaps.append('AMBIGUOUS_CANDIDATE_OVERFLOW')
    else:
        for ident in candidates:
            if remaining(t)<=0:break
            try:t.call(tool_for(bundle['nodes'][ident]['kind']),{'record_id':ident})
            except InvestigationError as ex:gaps.append(str(ex))
            follow_explicit()
    unqueried=[i for i in candidates if i not in t.visited]
    if unqueried and remaining(t)<=0:gaps.append('DETERMINISTIC_RESOURCE_LIMIT')
    fee=bundle['nodes'][bundle['current']['charge']]['data'];work=bundle['nodes'][bundle['current']['work']]['data']
    if work.get('completed_qty') is None:gaps.append('COMPLETION_EVIDENCE_MISSING')
    elif str(work['completed_qty'])!=str(fee.get('fee_qty')):gaps.append('QUANTITY_CONFLICT_REQUIRES_HUMAN')
    for ident in t.visited:
        n=bundle['nodes'][ident]
        if n['kind']=='quote' and (n['data'].get('status')!='ACTIVE' or not n['data'].get('demo_policy_ack')):gaps.append('FORMAL_AUTHORIZATION_NOT_ESTABLISHED')
    return t,{'version':'native-b2-4.2-v1','scan_sensitivity':scan,'gaps':list(dict.fromkeys(gaps)),
              'additional_sources':unqueried,'remaining_queries':t.limits.max_queries-len(t.trace),
              'remaining_records':t.limits.max_records-len(t.visited),'query_count':len(t.trace),
              'reference_limits':t.limits.model_dump(mode='json'),
              'unresolved_references':[{'record_id':i,'status':'NOT_QUERIED','reason':'DEPTH_LIMIT'} for i in t.explicit if t.depths[i]>t.limits.max_depth and i not in t.visited]}

def route(bundle,t,b2result):
    reason=None
    if bundle['closed']:reason='CASE_CLOSED'
    elif bundle['pending_reaudit'] or bundle['stale_sources']:reason='INPUT_NOT_CURRENT_REAUDIT_REQUIRED'
    elif not b2result['gaps']:reason='B2_GOAL_SATISFIED'
    elif not b2result['additional_sources']:reason='NO_ADDITIONAL_AUTHORIZED_SOURCE'
    elif remaining(t)<=0:reason='SHARED_QUERY_BUDGET_EXHAUSTED'
    elif not any(x=='AMBIGUOUS_CANDIDATE_OVERFLOW' for x in b2result['gaps']):reason='DETERMINISTIC_OR_HUMAN_ONLY'
    if reason:return {'decision':'SKIP','eligible':False,'skip_reason':reason,'trigger_reason':None}
    return {'decision':'SHADOW_ELIGIBLE','eligible':True,'skip_reason':None,
            'trigger_reason':'B2_UNRESOLVED_CANDIDATE_SELECTION','limitations':'B2 bounded-scan comparator required; no proven LLM advantage'}

def report_from_tools(t):
    fee=t.bundle['nodes'][t.bundle['current']['charge']]['data'];relationships=[]
    for n in t.returned.values():
        if n['kind'] not in ('work','submission','late_submission','material'):continue
        same=n['data'].get('request_object_id')==fee.get('request_object_id') and n['data'].get('sku')==fee.get('sku')
        relationships.append({'source_version_id':n['id'],'status':'CANDIDATE_SAME_REQUEST_SKU' if same else 'MISMATCH_OR_UNKNOWN',
            'binding':'NOT_BOUND_BY_AGENT','semantic_validation':'NOT_INDEPENDENTLY_CONFIRMED',
            'evidence_refs':[e['evidence_id'] for e in t.refs(n['id']) if e['field'] in ('request_object_id','sku','operation_id','case_object_id')]})
    return {'evidence_references':deepcopy(list(t.evidence.values())),'tool_trace':deepcopy(t.trace),
            'candidate_relationships':relationships,'returned_record_ids':list(t.returned),'tool_calls':len(t.trace),'unique_queries':len(t.visited)}
