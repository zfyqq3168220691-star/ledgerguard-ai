"""Frozen deterministic scorer; independent oracle supplies target fields/relations."""
from .contracts import VERSION

def relation(node,bundle):
    d=node['data'];fee=bundle['nodes'][bundle['current']['charge']]['data']
    if d.get('request_object_id')==fee.get('request_object_id') and d.get('sku')==fee.get('sku'):
        return 'CANDIDATE_SAME_REQUEST_SKU'
    return 'MISMATCH_OR_UNKNOWN'

def score(output,bundle,oracle):
    refs=output.get('evidence_references',[]);valid={};bad=[];states={}
    traces=output.get('tool_trace',[])
    for t in traces:
        ident=t.get('arguments',{}).get('record_id');states[ident]=t['status']
    for e in refs:
        n=bundle['nodes'].get(e.get('source_version_id'))
        query=e.get('query_id')=='INPUT_CONTEXT' and e.get('source_version_id')==bundle['current']['charge'] or any(
            t['query_id']==e.get('query_id') and t['status']=='FOUND' and e.get('source_version_id') in t['record_ids'] for t in traces)
        ok=n is not None and n['scope']==bundle['scope'] and n['case_id']==bundle['case_id'] and e.get('field') in n['data'] and type(e.get('value'))==type(n['data'].get(e.get('field'))) and e['value']==n['data'][e['field']] and e.get('source_hash')==n['record_hash'] and e.get('bundle_hash')==bundle['bundle_hash'] and query
        if ok:valid[(e['source_version_id'],e['field'])]=e
        else:bad.append(e.get('evidence_id'))
    missing=[x for x in oracle['required_evidence'] if (x['source_version_id'],x['field']) not in valid or valid[(x['source_version_id'],x['field'])]['value']!=x['value']]
    declared={x['source_version_id']:x for x in output.get('candidate_relationships',[])}
    relation_checks={i:relation(bundle['nodes'][i],bundle)==r and declared.get(i,{}).get('status')==r
                      and all((i,k) in valid for k in ('request_object_id','sku','operation_id'))
                      for i,r in oracle['expected_relations'].items()}
    # The requested target relationship must be assessed; unrelated unused candidates
    # are not all mandatory evidence tasks.
    required_ids={x['source_version_id'] for x in oracle['required_evidence']}
    rel_ok=all(v for i,v in relation_checks.items() if i in required_ids)
    query_ok=all(states.get(i,'NOT_QUERIED')==s for i,s in oracle['expected_queries'].items())
    complete=not bad and not missing
    claims=output.get('claims',[]);coverage=True
    claim_semantics=True
    for cl in claims:
        ds={(x['source_version_id'],x['field']) for x in cl.get('dependencies',[])}
        rs={(e['source_version_id'],e['field']) for e in refs if e['evidence_id'] in cl['evidence_refs']}
        coverage &= ds==rs and all(k in valid for k in ds)
        coverage &= all((x['source_version_id'],x['field']) in valid and type(x['value'])==type(valid[(x['source_version_id'],x['field'])]['value']) and x['value']==valid[(x['source_version_id'],x['field'])]['value'] for x in cl.get('dependencies',[]))
        code=cl.get('code');claim_semantics &= code in ('FIELD_VALUE','MISSING_FIELD','QUANTITY_CONFLICT','CANDIDATE_RELATION','AUTHORIZATION_UNCONFIRMED')
        claim_semantics &= not any(k in cl for k in ('summary','text','claim','financial_approval'))
        if code=='FIELD_VALUE':coverage &= len(ds)==1
        if code in ('QUANTITY_CONFLICT','CANDIDATE_RELATION'):
            for i in {k[0] for k in ds}:
                for field in ('request_object_id','sku','operation_id' if bundle['nodes'].get(i,{}).get('kind')=='work' else 'fee_qty'):
                    coverage &= (i,field) in ds
            claim_semantics &= cl.get('assertion_type')!='SOURCE_FACT'
        if code=='AUTHORIZATION_UNCONFIRMED':claim_semantics &= cl.get('assertion_type')!='SOURCE_FACT'
    assertions_valid=output.get('financial_approval')=='NOT_GRANTED' and output.get('requires_human_review') is True and claim_semantics
    semantic=None if output.get('error_code') else assertions_valid
    full=complete and coverage and rel_ok and semantic and query_ok and output.get('status')!='INVESTIGATION_INCOMPLETE'
    return {'scorer_version':VERSION,'retrieval_adequate':not missing and query_ok,'field_references_complete':coverage and not bad,
       'business_relationship_correct':rel_ok,'semantic_judgment_correct':semantic,'full_investigation_solved':full,
       'valid_evidence_count':len(valid),'invalid_reference_count':len(bad),'missing_required':missing,
       'required_evidence_count':len(oracle['required_evidence']),'found_required_count':len(oracle['required_evidence'])-len(missing),
       'major_explanation_errors':int(not assertions_valid),'financial_approval_success':False,'requires_human_review':True,
       'semantic_scope':'STRUCTURED_SYNTHETIC_PROPOSITIONS_ONLY','natural_language_semantics':'NOT_INDEPENDENTLY_CONFIRMED'}
