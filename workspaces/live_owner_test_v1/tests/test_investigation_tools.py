import pytest
from copy import deepcopy
from app.investigation.scenarios import make
from app.investigation.tools import Tools,tool_for
from app.investigation.contracts import Limits,InvestigationError
from app.investigation.policy import b1,b2,route

def test_b1_three_actual_queries_and_b2_extra_source():
 b,_=make('DEV-01','draft');a=b1(b);t,p=b2(b)
 assert len(a.trace)==3 and len(t.trace)>3
 target=b['current']['history'][0]
 assert target in t.returned and t.refs(target,['status'])[0]['value']=='DRAFT'
 assert all(x['query_id'] and x['at'] and x['bundle_hash']==b['bundle_hash'] for x in t.trace)

@pytest.mark.parametrize('limit',[0,1,2,3,6,9])
def test_total_query_budget_includes_baseline(limit):
 b,_=make('DEV-LIMIT','candidate_overflow');t,p=b2(b,Limits(max_queries=limit))
 assert len(t.trace)<=limit
 if len(t.trace)==limit:
  with pytest.raises(InvestigationError,match='QUERY_BUDGET_EXCEEDED'):t.call('lookup_fee_charge',{'record_id':b['current']['charge']})

def test_actual_not_found_and_not_queried_are_distinct():
 b,_=make('DEV-NF','depth');t=Tools(b,Limits(max_records=1));x=t.call('lookup_wms_operation',{'record_id':'WORK-DOES-NOT-EXIST'})
 assert x['status']=='NOT_FOUND' and t.trace[-1]['query_attempted']
 t.call('lookup_wms_operation',{'record_id':b['current']['work']})
 x=t.call('lookup_service_order',{'record_id':b['current']['request']})
 assert x['status']=='NOT_QUERIED' and not t.trace[-1]['query_attempted']

@pytest.mark.parametrize('args',[{'record_id':'A','tenant_id':'FORGED'},{'record_id':'A','sql':'select * from users'},{'record_id':'A','role':'SUPERVISOR'},{'record_id':'A','base_url':'https://example.org'}])
def test_caller_cannot_inject_scope_sql_role_or_network(args):
 b,_=make('DEV-ARGS');t=Tools(b)
 with pytest.raises(InvestigationError,match='INVALID_TOOL_ARGUMENTS'):t.call('lookup_fee_charge',args)
 assert not t.trace[-1]['query_attempted']

@pytest.mark.parametrize('tool',['approve_charge','close_ticket','update_rate','execute_sql'])
def test_write_tools_are_rejected(tool):
 b,_=make('DEV-WRITE');t=Tools(b)
 with pytest.raises(InvestigationError,match='WRITE_OR_UNKNOWN_TOOL_FORBIDDEN'):t.call(tool,{'record_id':b['current']['charge']})

@pytest.mark.parametrize('field',['tenant_id','organization_id','customer_id','warehouse_id'])
def test_even_corrupt_capability_cannot_cross_scope(field):
 b,_=make('DEV-SCOPE');b['nodes'][b['current']['work']]['scope'][field]='OTHER';t=Tools(b)
 with pytest.raises(InvestigationError,match='OUT_OF_SCOPE'):t.call('lookup_wms_operation',{'record_id':b['current']['work']})

def test_repeat_is_traced_and_does_not_inflate_unique_evidence():
 b,_=make('DEV-REPEAT');t=Tools(b);k=b['current']['work']
 t.call('lookup_wms_operation',{'record_id':k});n=len(t.evidence);t.call('lookup_wms_operation',{'record_id':k})
 assert t.trace[-1]['status']=='DUPLICATE_REUSED' and len(t.visited)==1 and len(t.evidence)==n

def test_depth_and_cycle_cannot_produce_unbounded_access():
 b,_=make('DEV-CYCLE','cycle');t,p=b2(b)
 assert len(t.trace)<=9 and len(t.visited)<=6
 t.depths[b['current']['history'][0]]=3
 t.visited.discard(b['current']['history'][0])
 assert t.call('lookup_case_history',{'record_id':b['current']['history'][0]})['status']=='NOT_QUERIED'

def test_router_skips_simple_quantity_missing_and_no_extra_sources():
 for s in ('normal','quantity','missing','no_source'):
  b,_=make('DEV-'+s,s);t,p=b2(b);assert route(b,t,p)['eligible'] is False
 b,_=make('DEV-COMPLEX','candidate_overflow');t,p=b2(b);assert route(b,t,p)['eligible'] is True

def test_current_and_historical_versions_remain_distinct():
 b,_=make('DEV-VERSION','versions');original=deepcopy(b);t,p=b2(b)
 assert b==original and len(t.returned)>=4
 assert len({e['source_version_id'] for e in t.evidence.values()})==len(t.returned)
