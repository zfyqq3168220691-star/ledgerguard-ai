from fastapi import Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .engine import RAGError,question_policy
from business_ai.orchestrator import Orchestrator

class Strict(BaseModel):model_config=ConfigDict(extra='forbid',strict=True)
class Ask(Strict):
 question:str=Field(min_length=2,max_length=600)
 thread_id:str=Field(pattern=r'^CHAT-[a-f0-9]{32}$')
 expected_version:int=Field(ge=1)
 turn_id:str=Field(pattern=r'^[A-Za-z0-9-]{8,80}$')
class Thread(Strict):thread_id:str=Field(pattern=r'^CHAT-[a-f0-9]{32}$')
class Rename(Thread):
 title:str=Field(min_length=1,max_length=60)
 expected_version:int=Field(ge=1)
def install(app,testing=False):
 app.state.business_ai=Orchestrator(app.state.db_path,testing=False)
 app.state.rag_engine=app.state.business_ai.static
 from evidence_agent.api import install as install_agent
 install_agent(app)
 def identity(request,write=False):
  info=app.state.authenticate(request,write);user=info['user'];engine=app.state.business_ai;return engine,user,engine.scope_hash(user)
 @app.get('/api/v2/rag/status')
 def status(request:Request):
  e,u,s=identity(request);p=e.provider.status()
  try:e.budget_guard()
  except RAGError as ex:p={**p,'state':str(ex) if str(ex).startswith('OWNER_') else 'BUDGET_EXCEEDED'}
  owner=getattr(app.state,'owner_live',None)
  if owner is not None and not owner.can_invoke(u):p={**p,'state':'ROLE_RESTRICTED'}
  if e.offline_business_reads:p={**p,'state':'LOCAL_REVIEW'}
  return {'version':'7.1c-v1','service_state':p['state'],'mode':'LOCAL_REVIEW' if e.offline_business_reads else 'MOCK_AUTOMATION_ONLY' if e.testing else 'LIVE','available':p['state']=='READY','offline_business_queries':e.offline_business_reads and bool(e.tools.registry(u)),'agent_enabled':False,'history':'ACCOUNT_SCOPED_LOCAL_DATABASE','notice':'问题、允许的合成业务字段与知识片段会发送到配置的外部AI服务；聊天本地保存，可删除。真实企业数据未获准。'}
 @app.get('/api/v2/rag/threads')
 def threads(request:Request):
  e,u,s=identity(request);return {'threads':e.history.list(u,s)}
 @app.post('/api/v2/rag/threads')
 def new_thread(request:Request):
  e,u,s=identity(request,True);return e.history.create(u,s)
 @app.get('/api/v2/rag/threads/{ident}')
 def get_thread(ident:str,request:Request):
  e,u,s=identity(request);t=e.history_view(u,e.history.get(u,s,ident))
  for m in t['messages']:
   if m.get('business'):m['history_notice']='历史查询快照，非本次重新读取；再次提问才能获得新状态。'
  return t
 @app.post('/api/v2/rag/rename')
 def rename(body:Rename,request:Request):
  e,u,s=identity(request,True)
  try:question_policy(body.title,u['role'])
  except RAGError:raise HTTPException(422,'SENSITIVE_TITLE_REJECTED') from None
  return e.history.rename(u,s,body.thread_id,body.title,body.expected_version)
 @app.post('/api/v2/rag/delete')
 def delete(body:Thread,request:Request):
  e,u,s=identity(request,True);return e.history.delete(u,s,body.thread_id)
 @app.post('/api/v2/rag/ask')
 def ask(body:Ask,request:Request):
  e,u,s=identity(request,True)
  try:return e.ask(u,body.thread_id,body.question,body.expected_version,body.turn_id)
  except RAGError as ex:raise HTTPException(503,detail={'code':str(ex),'message':'本次未生成有效回答；不会切换为模拟回答。已保存的对话和知识目录仍可查看。'}) from None
 @app.get('/api/v2/rag/library')
 def library(request:Request):
  e,u,s=identity(request);return {'sections':[{k:c[k] for k in ('document_id','document_title','section_id','title','version','source_url','category')} for c,v in e.static.index.rows(u['role'])]}
 @app.get('/api/v2/rag/source/{document_id}/{section_id}')
 def source(document_id:str,section_id:str,request:Request):
  e,u,s=identity(request)
  try:return {'chunks':e.static.index.source(u['role'],document_id,section_id)}
  except ValueError:raise HTTPException(404,'SOURCE_NOT_ACCESSIBLE') from None
 @app.get('/api/v2/ai/tools')
 def tools(request:Request):
  e,u,s=identity(request);return {'tools':e.tools.registry(u),'access':e.tools.access_profile(u),'max_tools_per_question':1,'agent_enabled':False}
