import threading,time,json,hashlib
from pathlib import Path
from fastapi import Request
from .. import core as c
from . import bundle,storage
from .contracts import Start,Limits,VERSION
from .engine import execute
from .policy import b2,route,report_from_tools

def install(app,db_path,testing=False):
    shadow_path=Path(db_path).with_name('investigations.db')
    if Path(db_path).resolve()==shadow_path.resolve():raise ValueError('SHADOW_DATABASE_MUST_BE_SEPARATE')
    storage.init(shadow_path);app.state.shadow_db_path=str(shadow_path)
    config=c.ROOT/'config/investigation_limits.json'
    limits=Limits.model_validate(json.loads(config.read_bytes())) if config.exists() else Limits()
    code={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.glob('*.py')}
    policy_hash=c.sha([VERSION,limits.model_dump(mode='json'),code])
    app.state.shadow_limits=limits
    app.state.investigation_provider=None;lock=threading.Lock();calls=[]
    def user_for(request,write=False):
        user=app.state.authenticate(request,write)['user']
        if user['role'] not in (('FINANCE',) if write else ('FINANCE','SUPERVISOR')):c.fail('ROLE_FORBIDDEN',403)
        return user
    def annotate(record,current):
        return {**record,'stale':record['bundle_hash']!=current['bundle_hash'],
                'stale_reason':'CASE_INPUT_OR_ALLOWED_SOURCE_VERSION_CHANGED' if record['bundle_hash']!=current['bundle_hash'] else None}
    @app.get('/api/v2/investigations/{case_id}')
    def preview(case_id:str,request:Request):
        user=user_for(request);b=bundle.load(db_path,user,case_id);t,p=b2(b,limits);routing=route(b,t,p)
        hist=[annotate(r,b) for r in storage.history(shadow_path,b['case_id'])]
        return {'case_id':b['case_id'],'input_version_id':b['input_version_id'],'bundle_hash':b['bundle_hash'],
                'rules':b['rules'],'router':routing,'b2':p,**report_from_tools(t),'history':hist,
                'limits':limits.model_dump(mode='json'),'execution_policy_hash':policy_hash,'real_model_status':'REAL_MODEL_NOT_RUN','financial_approval':'NOT_GRANTED'}
    @app.post('/api/v2/investigations/{case_id}')
    def start(case_id:str,body:Start,request:Request):
        user=user_for(request,True)
        if len(request.headers.get('idempotency-key',''))<8:c.fail('IDEMPOTENCY_KEY_REQUIRED',422)
        if not lock.acquire(blocking=False):c.fail('INVESTIGATION_BUSY',409)
        try:
            b=bundle.load(db_path,user,case_id)
            if body.expected_input_id!=b['input_version_id'] or body.expected_bundle_hash!=b['bundle_hash']:c.fail('STALE_INVESTIGATION_INPUT',409)
            existing=storage.cached(shadow_path,b['case_id'],b['bundle_hash'],policy_hash)
            if existing:return {**annotate(existing,b),'deduplicated':True}
            now=time.monotonic();calls[:]=[s for s in calls if now-s<60]
            if len(calls)>=10:c.fail('INVESTIGATION_RATE_LIMIT',429)
            calls.append(now)
            result=execute(b,limits,provider=app.state.investigation_provider if testing else None)
            after=bundle.load(db_path,user,case_id)
            result.update(investigation_id=c.uid('INV'),execution_policy_hash=policy_hash,actor_id=user['id'],actor_role=user['role'],at=c.now(),reason=body.reason,
                result_version=1,formal_state_isolation='READ_ONLY_BUSINESS_CONNECTION',
                formal_bundle_unchanged=b['bundle_hash']==after['bundle_hash'])
            if not result['formal_bundle_unchanged']:result['status']='INVESTIGATION_INCOMPLETE';result['error_code']='INPUT_CHANGED_DURING_INVESTIGATION'
            storage.append(shadow_path,result)
            return {**annotate(result,after),'deduplicated':False}
        finally:lock.release()
    @app.get('/api/v2/investigation-records/{ident}')
    def record(ident:str,request:Request):
        user=user_for(request);r=storage.get(shadow_path,ident)
        if not r:c.fail('INVESTIGATION_NOT_ACCESSIBLE',404)
        current=bundle.load(db_path,user,r['audit_case_id'])
        return annotate(r,current)
