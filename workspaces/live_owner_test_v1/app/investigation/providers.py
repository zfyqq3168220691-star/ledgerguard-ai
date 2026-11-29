"""Only deterministic offline protocol providers are executable in this release."""
from .contracts import InvestigationError
from .tools import tool_for
from .validation import safe_claims

class MockPlanner:
    name='mock';model='bounded-planner-4.2-v1';real_calls=0
    def step(self,context):
        pending=[n for n in context['candidates'] if n['id'] not in context['visited']]
        if pending and context['remaining_queries']>0 and context['remaining_records']>0:
            n=pending[0]
            return {'calls':[{'name':tool_for(n['kind']),'arguments':{'record_id':n['id']}}]}
        return {'final':{'case_id':context['case_id'],'input_version_id':context['input_version_id'],
            'status':'NEEDS_HUMAN','claims':safe_claims(context['evidence']),'next_actions':['HUMAN_REVIEW'],'financial_approval':'NOT_GRANTED'}}

def provider(name):
    if name!='mock':raise InvestigationError('REAL_PROVIDER_NOT_AUTHORIZED')
    return MockPlanner()
