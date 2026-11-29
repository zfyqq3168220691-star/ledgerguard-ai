"""Validate structured propositions; never certify arbitrary free-text semantics."""
from .contracts import Final,InvestigationError

REQUIRED_LINK_FIELDS={
    'draft':('request_object_id','sku','fee_qty'), 'imported':('request_object_id','sku','fee_qty'),
    'work':('request_object_id','operation_id','sku','completed_qty'),
    'submission':('case_object_id','work_id','operation_id','sho_id','sku','completed_qty'),
    'late_submission':('case_object_id','work_id','operation_id','sho_id','sku','completed_qty'),
    'material':('case_object_id','request_object_id','sku','operation_id','completed_qty'),
}

def validate(final,tools):
    f=Final.model_validate(final);b=tools.bundle
    if f.case_id!=b['case_id'] or f.input_version_id!=b['input_version_id']:raise InvestigationError('WRONG_CASE_OR_INPUT')
    checks=[]
    for claim in f.claims:
        deps={(d.source_version_id,d.field):d.value for d in claim.dependencies}
        if len(deps)!=len(claim.dependencies):raise InvestigationError('DUPLICATE_CLAIM_DEPENDENCY')
        refs={}
        for eid in claim.evidence_refs:
            e=tools.evidence.get(eid)
            if not e:raise InvestigationError('UNQUERIED_OR_INVALID_REFERENCE')
            n=tools.returned.get(e['source_version_id']);original=b['nodes'].get(e['source_version_id'])
            if not n or original!=n or e['field'] not in n['data'] or type(e['value'])!=type(n['data'][e['field']]) or e['value']!=n['data'][e['field']]:raise InvestigationError('FIELD_VALUE_MISMATCH')
            if e['source_hash']!=n['record_hash'] or e['bundle_hash']!=b['bundle_hash'] or e['input_version_id']!=b['input_version_id']:raise InvestigationError('REFERENCE_VERSION_MISMATCH')
            if e['query_id']!='INPUT_CONTEXT' and not any(q['query_id']==e['query_id'] and q['status']=='FOUND' and n['id'] in q['record_ids'] for q in tools.trace):raise InvestigationError('REFERENCE_QUERY_NOT_FOUND')
            refs[(e['source_version_id'],e['field'])]=e
        if set(deps)!=set(refs):raise InvestigationError('INCOMPLETE_CLAIM_REFERENCES')
        if any(type(v)!=type(refs[k]['value']) or v!=refs[k]['value'] for k,v in deps.items()):raise InvestigationError('CLAIM_VALUE_MISMATCH')
        nodes={i:tools.returned[i] for i,_ in deps}
        if claim.code in ('QUANTITY_CONFLICT','CANDIDATE_RELATION'):
            if len(nodes)!=2:raise InvestigationError('INCOMPLETE_RELATION_CLAIM')
            for i,n in nodes.items():
                need=REQUIRED_LINK_FIELDS.get(n['kind'])
                if not need or any((i,k) not in deps for k in need):raise InvestigationError('INCOMPLETE_BUSINESS_FIELDS')
            vals=list(nodes.values())
            if vals[0]['scope']!=vals[1]['scope']:raise InvestigationError('RELATION_SCOPE_MISMATCH')
            reqs={n['data'].get('request_object_id') for n in vals if n['data'].get('request_object_id')}
            skus={n['data'].get('sku') for n in vals}
            if len(reqs)>1 or len(skus)>1:raise InvestigationError('UNSUPPORTED_BUSINESS_RELATION')
            if claim.code=='QUANTITY_CONFLICT':
                qty=[n['data'].get('completed_qty',n['data'].get('fee_qty')) for n in vals]
                if None in qty or str(qty[0])==str(qty[1]):raise InvestigationError('UNSUPPORTED_QUANTITY_CONFLICT')
            if claim.assertion_type=='SOURCE_FACT':raise InvestigationError('RELATION_NOT_INDEPENDENTLY_CONFIRMED')
        elif claim.code=='AUTHORIZATION_UNCONFIRMED':
            if claim.assertion_type=='SOURCE_FACT':raise InvestigationError('AUTHORIZATION_NOT_INDEPENDENTLY_CONFIRMED')
            if not any(e['field'] in ('status','signed','demo_policy_ack') for e in refs.values()):raise InvestigationError('AUTHORIZATION_EVIDENCE_MISSING')
        elif claim.code=='FIELD_VALUE':
            if len(deps)!=1:raise InvestigationError('FIELD_VALUE_MUST_BE_ATOMIC')
        elif claim.code=='MISSING_FIELD':
            if not any(v is None for v in deps.values()):raise InvestigationError('MISSING_FIELD_NOT_PROVEN')
        checks.append({'code':claim.code,'field_references_complete':True,'source_validation':'VERIFIED_RETURNED_FIELDS',
                       'relationship_status':'CANDIDATE_ONLY' if claim.code=='CANDIDATE_RELATION' else 'CASE_BOUND_SOURCE',
                       'semantic_validation':'STRUCTURED_PROPOSITION_ONLY_NOT_INDEPENDENT_BUSINESS_CONFIRMATION',
                       'financial_approval':'NOT_GRANTED'})
    return f,checks

def safe_claims(evidence):
    # Mock emits only atomic source fields; does not have access to the answer key.
    claims=[]
    for e in evidence:
        if e['field'] in ('completed_qty','status','signed','decision'):
            claims.append({'code':'MISSING_FIELD' if e['value'] is None else 'FIELD_VALUE',
                'dependencies':[{'source_version_id':e['source_version_id'],'field':e['field'],'value':e['value']}],
                'evidence_refs':[e['evidence_id']],'assertion_type':'SOURCE_FACT'})
    return claims[:12]
