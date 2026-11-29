import json
from fastapi import Request,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,Field,ConfigDict
from .engine import Engine
from .contracts import AgentError
from rag.engine import RAGError

class Start(BaseModel):
 model_config=ConfigDict(extra='forbid',strict=True)
 question:str=Field(min_length=2,max_length=600)
 request_id:str=Field(pattern=r'^[A-Za-z0-9-]{8,80}$')

def install(app):
 app.state.agent_engine=Engine(app.state.business_ai)
 def identity(request,write=False):
  u=app.state.authenticate(request,write)['user']
  return app.state.agent_engine,u,lambda:app.state.authenticate(request,write)['user']
 @app.get('/api/v2/agent/status')
 def status(request:Request):
  e,u,check=identity(request);s=e.status();owner=getattr(app.state,'owner_live',None)
  return {**s,'state':'OWNER_LIVE_ACCOUNT_NOT_ALLOWED'} if owner is not None and not owner.can_invoke(u) else s
 @app.post('/api/v2/agent/investigations')
 def start(body:Start,request:Request):
  e,u,check=identity(request,True)
  try:return e.start(u,body.question,body.request_id,check)
  except (AgentError,RAGError) as ex:raise HTTPException(409,detail={'code':str(ex),'message':'调查未启动：需要明确目标、有效权限和另行批准的模型额度。不会转成模拟在线回答。'}) from None
 @app.get('/api/v2/agent/investigations')
 def history(request:Request):
  e,u,check=identity(request);return {'investigations':e.list(u)}
 @app.get('/api/v2/agent/investigations/{ident}')
 def get(ident:str,request:Request):
  e,u,check=identity(request);return e.get(u,ident,check)
 @app.get('/api/v2/agent/investigations/{ident}/export')
 def export(ident:str,request:Request):
  e,u,check=identity(request);record=e.get(u,ident,check)
  if record['report'] is None:raise HTTPException(409,'INVESTIGATION_NOT_FINISHED')
  # Filename is server-owned; JSON preserves exact values, never CSV formulas or HTML.
  return Response(json.dumps(record,ensure_ascii=False,indent=2).encode(),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="{record["id"]}.json"'})
