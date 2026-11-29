import hashlib,hmac,secrets,threading,time
from fastapi import Request,HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from . import core as c
from .schemas import Login
from pydantic import BaseModel,ConfigDict
from typing import Literal

class DemoLogin(BaseModel):
 model_config=ConfigDict(extra='forbid',strict=True)
 role:Literal['FINANCE','WAREHOUSE','SUPERVISOR']

# Existing synthetic seed credentials stay on the server; never sent to the browser.
DEMO_ACCOUNTS={
 'FINANCE':('finance','Finance-ledgerguard-local!','财务审核','检查费用差异、核对证据，发起补证与交接。'),
 'WAREHOUSE':('warehouse','Warehouse-ledgerguard-local!','仓库人员','查看获分派的任务，登记履约并提交补证。'),
 'SUPERVISOR':('supervisor','Supervisor-ledgerguard-local!','财务主管','核对报价和处理建议，按权限人工结案。'),
}

def install(app,db_path,origin,testing=False,ttl=1800):
 sessions={};attempts=[];lock=threading.RLock();cookie='lg_coverage_s1_'+hashlib.sha256((str(db_path)+origin).encode()).hexdigest()[:12];app.state.sessions=sessions
 app.state.request_counters={'requests':0,'server_errors':0}
 def revoke_sessions(ident):
  with lock:
   for key in [k for k,v in sessions.items() if v['user']['id']==ident]:sessions.pop(key,None)
 def session_count(ident):
  with lock:return sum(v['user']['id']==ident and time.monotonic()-v['last']<=ttl and time.monotonic()-v['created']<=7200 for v in sessions.values())
 app.state.revoke_sessions=revoke_sessions;app.state.session_count=session_count
 # Explicitly opt in only from a controlled synthetic launcher; ordinary apps remain disabled.
 app.state.demo_role_login_enabled=False
 @app.exception_handler(RequestValidationError)
 async def invalid(request,exc):return JSONResponse({'detail':'INVALID_FIELDS','fields':[list(e['loc']) for e in exc.errors()]},status_code=422)
 @app.middleware('http')
 async def boundary(request,call_next):
  if request.url.path.startswith('/api/v2'):
   if request.headers.get('host')!=origin.split('//')[1] or (request.client.host not in ('127.0.0.1','::1') and not(testing and request.client.host=='testclient')) or any(h in request.headers for h in ('forwarded','x-forwarded-for','x-forwarded-host')):
    return JSONResponse({'detail':'LOCAL_ONLY'},status_code=403)
   if request.method not in ('GET','HEAD'):
    if request.headers.get('origin')!=origin or request.headers.get('x-ledgerguard-client')!='41A' or request.headers.get('content-type','').split(';')[0]!='application/json':return JSONResponse({'detail':'ORIGIN_REJECTED'},status_code=403)
    maximum=15*1024*1024 if request.url.path=='/api/v2/commands/preview_import/_' else 2*1024*1024 if request.url.path.startswith('/api/v2/commands/upload_attachment/') else 100000 if request.url.path.startswith('/api/v2/commands/import_handoff_receipt/') else 65536
    try:declared=int(request.headers.get('content-length','0'))
    except ValueError:return JSONResponse({'detail':'INVALID_CONTENT_LENGTH'},status_code=400)
    if declared<0:return JSONResponse({'detail':'INVALID_CONTENT_LENGTH'},status_code=400)
    if declared>maximum:return JSONResponse({'detail':'BODY_TOO_LARGE'},status_code=413)
    size=0;chunks=[]
    async for chunk in request.stream():
     size+=len(chunk)
     if size>maximum:return JSONResponse({'detail':'BODY_TOO_LARGE'},status_code=413)
     chunks.append(chunk)
    request._body=b''.join(chunks)
  with lock:app.state.request_counters['requests']+=1
  try:result=await call_next(request)
  except Exception:
   with lock:app.state.request_counters['server_errors']+=1
   raise
  if result.status_code>=500:
   with lock:app.state.request_counters['server_errors']+=1
  result.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"})
  if request.method in ('GET','HEAD') and request.url.path=='/case-preview/' and result.status_code in (200,304):
   # A separate static document renders one bundled example and has no application session or network access.
   result.headers['X-Frame-Options']='SAMEORIGIN'
   result.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'none'; frame-ancestors 'self'; form-action 'none'; base-uri 'none'"
  return result
 def user(request,write=False):
  key=hashlib.sha256(request.cookies.get(cookie,'').encode()).hexdigest();stamp=time.monotonic()
  with lock:
   info=sessions.get(key)
   if not info or stamp-info['last']>ttl or stamp-info['created']>7200:
    sessions.pop(key,None);c.fail('SESSION_REQUIRED_OR_EXPIRED',401)
   if write and not hmac.compare_digest(info['csrf'],request.headers.get('x-csrf-token','')):c.fail('CSRF_REJECTED',403)
   db=c.connect(db_path)
   try:
    from .accounts import epoch
    enabled=db.execute('SELECT active FROM user_status WHERE user_id=?',(info['user']['id'],)).fetchone();version=epoch(db,info['user']['id'])
   finally:db.close()
   if not enabled or not enabled[0]:sessions.pop(key,None);c.fail('ACCOUNT_INACTIVE',401)
   if info.get('epoch')!=version:sessions.pop(key,None);c.fail('SESSION_REVOKED',401)
   info['last']=stamp
   return info.copy()
 app.state.authenticate=user
 def throttle_login():
  stamp=time.monotonic()
  with lock:
   attempts[:]=[t for t in attempts if stamp-t<60]
   if len(attempts)>=15:c.fail('LOGIN_RATE_LIMIT',429)
   attempts.append(stamp)
 def establish_session(r,request):
  stamp=time.monotonic()
  from .accounts import epoch
  from .operations import active
  db=c.connect(db_path)
  try:
   db.execute('BEGIN')
   fresh=db.execute('SELECT * FROM users WHERE id=?',(r['id'],)).fetchone()
   if not fresh or any(fresh[k]!=r[k] for k in ('role','tenant_id','organization_id','password_hash')):c.fail('SESSION_IDENTITY_CHANGED',401)
   if not active(db,r['id']):c.fail('ACCOUNT_INACTIVE',401)
   security_epoch=epoch(db,r['id'])
  finally:db.close()
  u={k:r[k] for k in ('id','role','tenant_id','organization_id')};token=secrets.token_urlsafe(32)
  info={'user':u,'csrf':secrets.token_urlsafe(32),'last':stamp,'created':stamp,'epoch':security_epoch}
  with lock:
   sessions.pop(hashlib.sha256(request.cookies.get(cookie,'').encode()).hexdigest(),None);sessions[hashlib.sha256(token.encode()).hexdigest()]=info
  response=JSONResponse({'user':u,'csrf':info['csrf'],'agent_enabled':False})
  response.set_cookie(cookie,token,httponly=True,samesite='strict',path='/api/v2',max_age=7200)
  return response
 @app.post('/api/v2/login')
 def login(body:Login,request:Request):
  throttle_login()
  db=c.connect(db_path)
  try:r=db.execute('SELECT * FROM users WHERE id=?',(body.username,)).fetchone()
  finally:db.close()
  actual=hashlib.pbkdf2_hmac('sha256',body.password.encode(),bytes.fromhex(r['salt'] if r else '00'*16),310000).hex()
  from .operations import active
  db=c.connect(db_path)
  try:
   from .accounts import epoch
   enabled=r and active(db,r['id']);security_epoch=epoch(db,r['id']) if r else -1
  finally:db.close()
  if not r or not enabled or not hmac.compare_digest(actual,r['password_hash']):c.fail('INVALID_CREDENTIALS',401)
  return establish_session(r,request)
 def demo_account(role):
  name,password,title,description=DEMO_ACCOUNTS[role];db=c.connect(db_path)
  try:
   from .operations import active
   r=db.execute('SELECT * FROM users WHERE id=?',(name,)).fetchone()
   if not r or not active(db,name) or r['role']!=role or r['tenant_id']!='DEMO-TENANT' or r['organization_id']!='ORG-01':return None
   expected=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(r['salt']),310000).hex()
   return r if hmac.compare_digest(expected,r['password_hash']) else None
  finally:db.close()
 @app.get('/api/v2/demo-login/options')
 def demo_options():
  enabled=app.state.demo_role_login_enabled
  return {'enabled':enabled,'synthetic_only':True,'roles':[{'role':role,'title':v[2],'description':v[3],'available':demo_account(role) is not None} for role,v in DEMO_ACCOUNTS.items()] if enabled else []}
 @app.post('/api/v2/demo-login')
 def demo_login(body:DemoLogin,request:Request):
  if not app.state.demo_role_login_enabled:c.fail('DEMO_LOGIN_DISABLED',403)
  throttle_login();r=demo_account(body.role)
  if r is None:c.fail('DEMO_ACCOUNT_UNAVAILABLE',403)
  return establish_session(r,request)
 @app.get('/api/v2/me')
 def me(request:Request):
  info=user(request);return {'user':info['user'],'csrf':info['csrf'],'agent_enabled':False}
 @app.post('/api/v2/logout')
 def logout(request:Request):
  user(request,True)
  with lock:sessions.pop(hashlib.sha256(request.cookies[cookie].encode()).hexdigest(),None)
  response=JSONResponse({'disconnected':True});response.delete_cookie(cookie,path='/api/v2');return response
