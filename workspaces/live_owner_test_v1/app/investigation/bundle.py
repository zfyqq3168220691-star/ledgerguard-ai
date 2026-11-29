"""Server-owned case envelope. No caller-supplied scope or SQL."""
import json,sqlite3
from pathlib import Path
from copy import deepcopy
from .. import core as c,audit

SCOPE=('tenant_id','organization_id','customer_id','warehouse_id')
FIELDS={
 'draft':('origin','request_object_id','quote_id','work_id','sku','fee_qty','unit_price','amount_ex_tax','unit','currency','fee_type_code','charge_date','note'),
 'imported':('origin','charge_id','request_object_id','quote_id','work_id','sku','fee_qty','unit_price','amount_ex_tax','unit','currency','fee_type_code','charge_date','note'),
 'request':('sho_id','sku','requested_qty','status','quote_id','line_id','requested_at','service_day'),
 'line':('sku','requested_qty','request_object_id'),
 'work':('request_object_id','operation_id','sku','status','completed_qty','completed_at','attested','evidence_ref','note'),
 'quote':('status','policy','unit_price','unit','currency','valid_from','valid_to','demo_policy_ack','note'),
 'submission':('case_object_id','work_id','operation_id','sho_id','sku','completed_qty','document_ref','status'),
 'late_submission':('case_object_id','base_input_id','work_id','operation_id','sho_id','sku','completed_qty','document_ref','status'),
 'evidence_decision':('case_object_id','submission_id','decision','status'),
 'ticket':('case_object_id','status','assignee','base_input_id','latest_submission_id'),
 'review':('case_object_id','run_id','input_id','decision','financial_approval'),
 'closure':('case_object_id','run_id','closure_scope','financial_approval'),
 'reaudit_link':('case_object_id','old_input_id','new_input_id','old_run_id','new_run_id'),
 # Only immutable synthetic investigation fixtures, never a billing input.
 'material':('case_object_id','status','note','request_object_id','sku','operation_id','completed_qty','signed','document_ref'),
}

def readonly(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=10,isolation_level=None)
    db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON');db.execute('BEGIN');return db

def node(record,case_id):
    data={f:deepcopy(record['data'][f]) for f in FIELDS.get(record['kind'],()) if f in record['data'] and not isinstance(record['data'][f],(dict,list))}
    return {'id':record['id'],'object_id':record['object_id'],'kind':record['kind'],'version':record['version'],
            'parent_id':record['parent_id'],'scope':{k:record[k] for k in SCOPE},'case_id':case_id,
            'data':data,'record_hash':record['sha256'],'created_at':record['created_at'],
            'source_path':'/api/v2/records/'+record['id']}

def load(path,user,case_id):
    db=readonly(path)
    try:
        case=c.get(db,user,case_id,'case',current=True)
        inp=c.get(db,user,case['data']['input_id'],'input');run=c.get(db,user,case['data']['run_id'],'run')
        scope={k:case[k] for k in SCOPE}
        rows=[c.unpack(x) for x in db.execute('SELECT payload FROM records WHERE tenant_id=? AND organization_id=? AND customer_id=? AND warehouse_id=? ORDER BY rowid',tuple(case[k] for k in SCOPE))]
        same=[r for r in rows if all(r[k]==case[k] for k in SCOPE) and c.permitted(db,user,r)]
        case_versions=[r for r in same if r['object_id']==case['object_id']]
        input_ids={r['data']['input_id'] for r in case_versions}
        inputs=[r for r in same if r['id'] in input_ids and r['kind']=='input']
        bindings=set(v for r in inputs for v in r['data']['snapshot']['bindings'].values())
        by_id={r['id']:r for r in same}
        # Follow only ancestry of already case-bound sources, not arbitrary siblings.
        queue=list(bindings)
        while queue:
            r=by_id.get(queue.pop())
            if r and r['parent_id'] and r['parent_id'] not in bindings:
                bindings.add(r['parent_id']);queue.append(r['parent_id'])
        associated=[r for r in same if r['data'].get('case_object_id')==case['object_id'] and r['kind'] in FIELDS]
        allowed=[r for r in same if r['id'] in bindings and r['kind'] in FIELDS]+associated
        nodes={r['id']:node(r,case['object_id']) for r in allowed}
        if len(nodes)>128:c.fail('CASE_ENVELOPE_LIMIT_REQUIRES_HUMAN',409)
        edges=[]
        for r in allowed:
            for e in db.execute('SELECT * FROM edges WHERE source_id=?',(r['id'],)):
                if e['target_id'] in nodes:edges.append({'source_id':r['id'],'target_id':e['target_id'],'relation':e['relation']})
            if r['parent_id'] in nodes:edges.append({'source_id':r['id'],'target_id':r['parent_id'],'relation':'previous_revision'})
        snapshot=inp['data']['snapshot']
        current={k:v for k,v in snapshot['bindings'].items() if v in nodes}
        current['history']=[r['id'] for r in associated]
        result={'version':'case-envelope-4.2-v1','case_id':case['object_id'],'case_version_id':case['id'],
            'input_version_id':inp['id'],'input_hash':inp['data']['input_hash'],'run_id':run['id'],
            'scope':scope,'current':current,'nodes':nodes,'edges':edges,
            'rules':deepcopy(run['data']['result']),'b1':deepcopy(run['data']['fixed_query']),
            'closed':case['data']['status']!='OPEN','pending_reaudit':run['data']['input_id']!=inp['id'],
            'stale_sources':audit.stale(db,case),'financial_approval':'NOT_GRANTED'}
        result['bundle_hash']=c.sha(result)
        return result
    finally:db.close()
