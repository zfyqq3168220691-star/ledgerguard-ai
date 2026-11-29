"""The engine receives this capability, never a writable DB connection."""
from copy import deepcopy
from time import monotonic
from pydantic import ValidationError
from .. import core as c
from .contracts import TOOL_KINDS,Query,Limits,InvestigationError

def tool_for(kind):return next((t for t,kinds in TOOL_KINDS.items() if kind in kinds),None)

class Tools:
    def __init__(self,bundle,limits=None,clock=monotonic):
        self.bundle=deepcopy(bundle);self.limits=limits or Limits();self.trace=[];self.returned={};self.evidence={}
        self.clock=clock;self.started=clock();self.depths={v:0 for k,v in bundle['current'].items() if k!='history'}
        self.explicit=set(self.depths)
        self.depths.update({v:1 for v in bundle['current']['history']})
        self.visited=set();self._context()
    def check_time(self):
        if self.clock()-self.started>=self.limits.timeout_seconds:raise InvestigationError('INVESTIGATION_TIMEOUT')
    def _context(self):
        # The current fee is explicitly supplied input context, not a model lookup.
        key=self.bundle['current']['charge'];self._accept(self.bundle['nodes'][key],'INPUT_CONTEXT',c.now())
    def _accept(self,n,query_id,at):
        original=self.bundle['nodes'].get(n['id'])
        if original!=n or n['scope']!=self.bundle['scope'] or n['case_id']!=self.bundle['case_id']:
            raise InvestigationError('INVALID_TOOL_RETURN')
        self.returned[n['id']]=deepcopy(n)
        for f,v in n['data'].items():
            e={'source_type':n['kind'],'record_id':n['object_id'],'source_version_id':n['id'],'field':f,'value':v,
               'source_hash':n['record_hash'],'input_version_id':self.bundle['input_version_id'],
               'bundle_hash':self.bundle['bundle_hash'],'query_id':query_id,'queried_at':at,'source_path':n['source_path'],
               'source_validation':'VERIFIED_RETURNED_FIELD','relationship_status':'CASE_BOUND_SOURCE_NOT_BUSINESS_APPROVAL',
               'semantic_validation':'NOT_INDEPENDENTLY_CONFIRMED'}
            e['evidence_id']=c.sha([self.bundle['bundle_hash'],n['id'],f]);self.evidence[e['evidence_id']]=e
    def call(self,name,args):
        self.check_time()
        if len(self.trace)>=self.limits.max_queries:raise InvestigationError('QUERY_BUDGET_EXCEEDED')
        entry={'query_id':c.uid('QUERY'),'tool':name,'arguments':deepcopy(args),'at':c.now(),
               'status':'QUERY_FAILED','record_ids':[],'query_attempted':False,'input_version_id':self.bundle['input_version_id'],'bundle_hash':self.bundle['bundle_hash']}
        self.trace.append(entry)
        try:
            if name not in TOOL_KINDS:raise InvestigationError('WRITE_OR_UNKNOWN_TOOL_FORBIDDEN')
            try:q=Query.model_validate(args)
            except ValidationError:raise InvestigationError('INVALID_TOOL_ARGUMENTS')
            ident=q.record_id
            if ident not in self.bundle['nodes']:
                # Do not reveal whether an inaccessible record exists elsewhere.
                entry.update(status='NOT_FOUND',query_attempted=True,scope='CURRENT_CASE_ENVELOPE_ONLY')
                return {'status':'NOT_FOUND','records':[],'query_id':entry['query_id']}
            n=self.bundle['nodes'][ident]
            if n['scope']!=self.bundle['scope'] or n['case_id']!=self.bundle['case_id']:raise InvestigationError('OUT_OF_SCOPE')
            if n['kind'] not in TOOL_KINDS[name]:raise InvestigationError('WRONG_TOOL_RESOURCE_KIND')
            if ident in self.visited:
                entry.update(status='DUPLICATE_REUSED',query_attempted=False,record_ids=[ident]);return {'status':'DUPLICATE_REUSED','records':[deepcopy(n)]}
            depth=self.depths.get(ident)
            if depth is None or depth>self.limits.max_depth:
                entry.update(status='NOT_QUERIED',reason='DEPTH_LIMIT');return {'status':'NOT_QUERIED','records':[]}
            if len(self.visited)>=self.limits.max_records:
                entry.update(status='NOT_QUERIED',reason='RECORD_LIMIT');return {'status':'NOT_QUERIED','records':[]}
            entry['query_attempted']=True;self.visited.add(ident);self._accept(n,entry['query_id'],entry['at'])
            entry.update(status='FOUND',record_ids=[ident],depth=depth)
            for e in self.bundle['edges']:
                if e['source_id']==ident:
                    self.depths[e['target_id']]=min(self.depths.get(e['target_id'],999),depth+1);self.explicit.add(e['target_id'])
            return {'status':'FOUND','records':[deepcopy(n)],'query_id':entry['query_id']}
        except InvestigationError as ex:
            entry['reason']=str(ex)
            if str(ex)=='OUT_OF_SCOPE':entry['status']='OUT_OF_SCOPE'
            raise
    def discover_explicit(self):
        # Exact IDs in allowlisted text fields only. No natural-language binding.
        for ident,n in list(self.returned.items()):
            depth=self.depths.get(ident,0)
            text=' '.join(str(n['data'].get(k,'')) for k in ('note','document_ref','evidence_ref'))
            import re
            tokens=set(re.findall(r'[A-Za-z][A-Za-z0-9_-]{2,119}',text))
            for target in sorted(tokens):
                if target in self.bundle['nodes']:
                    self.depths[target]=min(self.depths.get(target,999),depth+1);self.explicit.add(target)
    def refs(self,ident,fields=None):
        return [e for e in self.evidence.values() if e['source_version_id']==ident and (fields is None or e['field'] in fields)]
