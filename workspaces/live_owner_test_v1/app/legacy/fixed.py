"""Formal B workflow: deterministic retrieval, applicability and evidence gaps."""
import re
from datetime import date
from app.legacy.tools import ReadOnlyTools
from app.legacy.router import scoped_data

VERSION='fixed-2.8'


def rate_applicability(row,charge,task):
    missing=[];mismatch=[]
    for key in ('organization_id','warehouse_id','fee_type_code','unit','currency'):
        expected=task.get(key) if key in ('organization_id','warehouse_id') else charge.get(key)
        if row.get(key) is None or expected is None:missing.append(key)
        elif row[key]!=expected:mismatch.append(key)
    try:
        start,end,day=(date.fromisoformat(str(x)) for x in (row.get('effective_from'),row.get('effective_to'),charge.get('charge_date')))
        if end<start or not start<=day<=end:mismatch.append('effective_period')
    except (ValueError,TypeError):missing.append('effective_period')
    return dict(status='NOT_APPLICABLE' if mismatch else 'UNRESOLVED' if missing else 'APPLICABLE',missing_fields=missing,mismatch_fields=mismatch,
                contract_authenticity='UNRESOLVED',sho_condition='NOT_IN_SCHEMA')


def note_references(charge,data):
    return [r for r in data['fee_charges'] if r['charge_id']!=charge['charge_id'] and re.search(
        r'(?<![A-Za-z0-9_.:-])'+re.escape(r['charge_id'])+r'(?![A-Za-z0-9_.:-])',charge.get('note') or '')]


def fixed_query(charge,data,task,snapshot_id,rules):
    data=scoped_data(data,task);tools=ReadOnlyTools(data,task,snapshot_id,charge=charge)
    if rules['audit_result']=='NOT_ELIGIBLE':
        return dict(version=VERSION,status='COMPLETE',official_audit_result=rules['audit_result'],facts=[],rate_applicability=[],rate_status='NOT_EVALUATED',
                    evidence_gaps=[],additional_sources=[],tool_call_logs=[],unresolved_questions=[],recommended_human_action='保留排除原因，不自动进行财务处理。')
    replies=[]
    for name,args in [('lookup_service_order',{'sku':charge['sku']}),('lookup_wms_operation',{'sku':charge['sku']}),
                      ('lookup_rate_card',{'fee_code':charge.get('fee_type_code') or 'RELABELING'})]:
        replies.append(tools.call(name,args))
    rates=[dict(record_id=r['rate_id'],**rate_applicability(r,charge,task)) for r in data['rate_cards']]
    applicable=[r for r in rates if r['status']=='APPLICABLE']
    rate_status='APPLICABLE' if len(applicable)==1 and not any(r['status']=='UNRESOLVED' for r in rates) else 'UNRESOLVED'
    gaps=[];extra=[]
    for r in note_references(charge,data):
        gaps.append(dict(code='DYNAMIC_FEE_REFERENCE',record_id=r['charge_id']))
        extra.append(dict(source_type='fee_charges',record_id=r['charge_id'],relationship='CANDIDATE'))
    if not charge.get('operation_id') and rules['audit_result']=='INSUFFICIENT_EVIDENCE':
        for peer in data['fee_charges']:
            if peer['charge_id']!=charge['charge_id'] and peer.get('operation_id') and peer.get('sho_id')==charge.get('sho_id') and peer['sku']==charge['sku']:
                gaps.append(dict(code='UNRESOLVED_OPERATION_ALLOCATION',record_id=peer['charge_id']))
                extra.append(dict(source_type='fee_charges',record_id=peer['charge_id'],relationship='CANDIDATE'))
    if rate_status=='UNRESOLVED':gaps.append(dict(code='RATE_APPLICABILITY_UNRESOLVED'))
    if rules['audit_result']=='INSUFFICIENT_EVIDENCE':gaps.append(dict(code='RULE_EVIDENCE_GAP'))
    if any(r['truncated'] for r in replies):gaps.append(dict(code='FIXED_QUERY_TRUNCATED'))
    facts=[]
    for (kind,record_id),row in tools.returned.items():
        for field,value in row.items():
            if field=='source_ref':continue
            valid=kind!='rate_cards' or rate_status=='APPLICABLE' and any(r['record_id']==record_id and r['status']=='APPLICABLE' for r in rates)
            facts.append(dict(source_type=kind,record_id=record_id,field=field,value=value,snapshot_id=snapshot_id,
                              source=row['source_ref'],classification='VERIFIED_FACT' if valid else 'CANDIDATE_EVIDENCE'))
    return dict(version=VERSION,status='UNRESOLVED' if gaps else 'COMPLETE',official_audit_result=rules['audit_result'],
                facts=facts,rate_applicability=rates,rate_status=rate_status,evidence_gaps=gaps,additional_sources=extra,
                tool_call_logs=tools.trace,unresolved_questions=[g['code'] for g in gaps],
                recommended_human_action='逐项复核规则发现及未解证据；不自动批准收费。')


def shadow_route(charge,rules,fixed):
    if rules['audit_result']=='NOT_ELIGIBLE':reason='RULE_SUFFICIENT'
    elif not fixed['evidence_gaps']:reason='RULE_SUFFICIENT' if rules['findings'] else 'NO_EVIDENCE_GAP'
    elif not fixed['additional_sources']:reason='NO_ADDITIONAL_SOURCE'
    else:return dict(eligible=True,decision='SHADOW_ELIGIBLE',trigger_reason='UNRESOLVED_DYNAMIC_REFERENCE',skip_reason=None,additional_sources=fixed['additional_sources'])
    return dict(eligible=False,decision='SKIP',trigger_reason=None,skip_reason=reason,additional_sources=[])
