import json
from pathlib import Path
from fastapi import Request,HTTPException
from fastapi.responses import Response,JSONResponse
from pydantic import ValidationError
from .engine import Engine
from .contracts import TaskInput,VERSION,SPECS,LABELS,STATUSES,GAPS,SCOPE_STATUSES
def install(app,path):
 app.state.evidence_tasks=Engine(path,Path(path).with_name('evidence-tasks.db'))
 def identity(request,write=False):return app.state.authenticate(request,write)['user']
 @app.get('/api/v2/evidence-tasks/config')
 def config(request:Request):
  user=identity(request);e=app.state.evidence_tasks
  return {'contract_version':VERSION,'goals':[{'id':k,'label':LABELS[k],'facts':v} for k,v in SPECS.items()],'policy':e.policy.model_dump(),'statuses':STATUSES,'scope_statuses':SCOPE_STATUSES,'scope_read_enabled':user['role'] in ('FINANCE','SUPERVISOR'),'scope_meaning':'Only declared synthetic scope, not verified real-world completeness','gap_categories':GAPS,'role':user['role'],'mode':'DETERMINISTIC_NO_LLM','financial_approval':'NOT_GRANTED','responsibility_read_enabled':user['role'] in ('FINANCE','SUPERVISOR'),'business_scope_confirmation':'NOT_AVAILABLE'}
 @app.get('/api/v2/evidence-tasks/scope-options')
 def options(request:Request,include_declarations:bool=False):
  user=identity(request)
  if user['role'] not in ('FINANCE','SUPERVISOR'):return {'options':[],'available':False,'notice':'当前角色没有财务范围元数据读取权限。'}
  import sqlite3
  with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
   rows=db.execute("SELECT r.id,r.object_id,r.customer_id,r.warehouse_id,json_extract(s.payload,'$.data.period_start'),json_extract(s.payload,'$.data.period_end') FROM records r JOIN heads h ON h.current_id=r.id JOIN records s ON s.id=json_extract(r.payload,'$.data.scope_id') WHERE r.kind='coverage_run' AND r.tenant_id=? AND r.organization_id=? AND s.tenant_id=r.tenant_id AND s.organization_id=r.organization_id AND s.customer_id=r.customer_id AND s.warehouse_id=r.warehouse_id AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) ORDER BY r.rowid DESC LIMIT 50",(user['tenant_id'],user['organization_id'],user['id'])).fetchall()
   declarations=db.execute("SELECT r.id,r.object_id,r.customer_id,r.warehouse_id,json_extract(r.payload,'$.data.period_start'),json_extract(r.payload,'$.data.period_end') FROM records r JOIN heads h ON h.current_id=r.id WHERE r.kind='coverage_scope' AND r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id) ORDER BY r.rowid DESC LIMIT 25",(user['tenant_id'],user['organization_id'],user['id'])).fetchall() if include_declarations else []
  return {'available':True,'options':[{'reference_id':r[0],'object_id':r[1],'label':f'{"仅声明" if r in declarations else "运行"} / {r[2]} / {r[3]} / {r[4]} 至 {r[5]} / {r[0]}','period_start':r[4],'period_end':r[5]} for r in [*rows,*declarations]],'notice':'授权范围内最多50个运行与25份声明；列表不等于核验通过。'}
 @app.post('/api/v2/evidence-tasks')
 def create(body:dict,request:Request):
  user=identity(request,True);key=request.headers.get('idempotency-key','')
  if not 8<=len(key)<=100:raise HTTPException(422,'TASK_IDEMPOTENCY_KEY_REQUIRED')
  try:inp=TaskInput.model_validate(body)
  except ValidationError:return JSONResponse({'detail':{'code':'INVALID_TASK','message':'请提供明确业务编号、有效且不重复的目标；不能指定角色、SQL、权限或执行预算。'}},status_code=422)
  return app.state.evidence_tasks.execute(user,inp,key)
 @app.get('/api/v2/evidence-tasks')
 def history(request:Request):return {'tasks':app.state.evidence_tasks.history(identity(request))}
 @app.get('/api/v2/evidence-tasks/{ident}')
 def read(ident:str,request:Request):return app.state.evidence_tasks.read(identity(request),ident)
 @app.get('/api/v2/evidence-tasks/{ident}/export')
 def export(ident:str,request:Request):
  r=app.state.evidence_tasks.read(identity(request),ident)
  return Response(json.dumps(r,ensure_ascii=False,indent=2).encode(),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="{r["task_id"]}.json"'})
