import json
import time
import uuid
from decimal import Decimal
from . import pricing
from .config import Config
from .contracts import AIError, GenerationResult, Usage
from .transport import OfficialTransport

RETRYABLE = {'RATE_LIMITED'}  # Never retry ambiguous timeout / 5xx / malformed output.

class MockTransport:
    def __init__(self, responses=None): self.responses = list(responses or []); self.calls = 0
    def send(self, key, payload, timeout):
        self.calls += 1
        if self.responses:
            value = self.responses.pop(0)
            if isinstance(value, Exception): raise value
            return value
        return {'model':payload['model'], 'choices':[{'finish_reason':'stop','message':{'content':'LedgerGuard synthetic connectivity check OK.'}}],
                'usage':{'prompt_tokens':40,'completion_tokens':12,'total_tokens':52}}

class AIService:
    def __init__(self, config: Config, ledger, *, mode='MOCK', transport=None, authorized=False):
        if mode not in ('MOCK','LIVE'): raise AIError('MODE_REJECTED')
        # Live adapters can only be constructed by trusted backend code with explicit authorization.
        self.config, self.ledger, self.mode, self.authorized = config, ledger, mode, authorized
        if mode=='MOCK' and transport is not None and not isinstance(transport,MockTransport): raise AIError('MOCK_TRANSPORT_REQUIRED')
        self.transport = transport if transport is not None else (MockTransport() if mode=='MOCK' else OfficialTransport())

    def status(self):
        state=self.config.state(); stats=self.ledger.stats(self.mode)
        if state=='READY':
            if not pricing.fresh(): state='ERROR'
            elif (stats['calls']>=self.config.max_calls
                  or pricing.cost(self.config.model,self.config.max_input_tokens,self.config.max_output_tokens)*(self.config.max_retries+1)>self.config.max_request_usd
                  or Decimal(stats['budget_committed_usd'])+pricing.cost(self.config.model,self.config.max_input_tokens,self.config.max_output_tokens)*(self.config.max_retries+1)>self.config.max_total_usd): state='BUDGET_EXCEEDED'
            else:
                rows=self.ledger.rows(self.mode)
                if rows and rows[-1]['status']=='FAILED':
                    state='RATE_LIMITED' if rows[-1]['error_code']=='RATE_LIMITED' else 'BUDGET_EXCEEDED' if rows[-1]['error_code'] in ('BUDGET_EXCEEDED','CALL_LIMIT') else 'ERROR'
        return {'state':state,'agent_enabled':False,'key_configured':bool(self.config.key),'mode':self.mode,
                'model_id':self.config.model_id,'connection_verified':bool(self.mode=='LIVE' and stats['success']),
                'execution_enabled':self.config.enabled,'automatic_requests':False,
                'readiness_means':'LOCAL_CONFIGURATION_ONLY','price_version':pricing.VERSION,'price_current':pricing.fresh(),
                'limits':{'input_tokens':self.config.max_input_tokens,'output_tokens':self.config.max_output_tokens,'calls':self.config.max_calls,
                          'concurrent':self.config.max_concurrent,'request_usd':str(self.config.max_request_usd),'total_usd':str(self.config.max_total_usd)},'stats':stats}

    def generate(self, system, user, *, json_mode=False):
        rid='AI-'+uuid.uuid4().hex; started=time.monotonic(); attempts=0; retries=0; usage=None; estimated=None; spent=Decimal('0'); reserve=Decimal('0'); begun=False
        try:
            if not self.config.enabled: raise AIError('PROVIDER_DISABLED')
            if self.mode=='LIVE' and not self.authorized: raise AIError('LIVE_AUTHORIZATION_REQUIRED')
            if self.mode=='LIVE' and not self.config.key: raise AIError('NOT_CONFIGURED')
            if not isinstance(system,str) or not isinstance(user,str) or not user.strip() or not system.strip(): raise AIError('INVALID_INPUT')
            if len(system.encode())+len(user.encode())>self.config.max_input_tokens-2048: raise AIError('INPUT_LIMIT')
            pricing.check_fresh()
            payload={'model':self.config.model,'messages':[{'role':'system','content':system},{'role':'user','content':user}],
                     'stream':False,'thinking':{'type':'disabled'},'max_tokens':self.config.max_output_tokens}
            if json_mode: payload['response_format']={'type':'json_object'}
            upper=len(json.dumps(payload,ensure_ascii=False).encode())+2048
            if upper>self.config.max_input_tokens: raise AIError('INPUT_LIMIT')
            per_attempt=pricing.cost(self.config.model, self.config.max_input_tokens,self.config.max_output_tokens)
            reserve=per_attempt*(self.config.max_retries+1)
            if reserve>self.config.max_request_usd: raise AIError('BUDGET_EXCEEDED')
            self.ledger.begin(rid,self.mode,reserve,self.config,pricing.VERSION); begun=True
            deadline=started+self.config.timeout
            while True:
                attempts+=1
                accounted=False
                try:
                    remaining=deadline-time.monotonic()
                    if remaining<=0: raise AIError('TIMEOUT')
                    body=self.transport.send(self.config.key,payload,remaining)
                    # Each attempted response without validated usage retains its full reservation.
                    spent+=per_attempt
                    accounted=True
                    if not isinstance(body,dict): raise AIError('INVALID_RESPONSE')
                    u=body.get('usage') or {}; inp=u.get('prompt_tokens'); out=u.get('completion_tokens'); total=u.get('total_tokens'); cached=u.get('prompt_cache_hit_tokens')
                    if any(type(x) is not int or x<0 for x in (inp,out,total)) or total!=inp+out or (cached is not None and (type(cached) is not int or not 0<=cached<=inp)):
                        raise AIError('USAGE_UNKNOWN')
                    usage=Usage(inp,out,total,cached,'MOCK_SYNTHETIC' if self.mode=='MOCK' else 'PROVIDER_REPORTED')
                    estimated=pricing.cost(self.config.model,inp,out,cached)
                    spent=spent-per_attempt+estimated
                    if inp>self.config.max_input_tokens or out>self.config.max_output_tokens: raise AIError('PROVIDER_TOKEN_LIMIT_EXCEEDED')
                    choices=body.get('choices'); model=body.get('model','')
                    allowed={self.config.model, 'DeepSeek-V4.1-Flash-1017' if self.config.model=='deepseek-flash' else 'DeepSeek-V4-Pro-0813'}
                    if model not in allowed or not isinstance(choices,list) or len(choices)!=1: raise AIError('INVALID_RESPONSE')
                    ch=choices[0]; message=ch.get('message',{}); content=message.get('content')
                    if ch.get('finish_reason')!='stop' or message.get('tool_calls') or not isinstance(content,str) or not content.strip() or len(content.encode())>24000: raise AIError('INVALID_RESPONSE')
                    if self.config.key and self.config.key in content: raise AIError('INVALID_RESPONSE')
                    if time.monotonic()>deadline: raise AIError('TIMEOUT')
                    break
                except AIError as ex:
                    if ex.sent and not accounted: spent+=per_attempt
                    if ex.code in RETRYABLE and retries<self.config.max_retries and time.monotonic()+.25<deadline:
                        retries+=1; time.sleep(.25); continue
                    raise
                except Exception:
                    if not accounted: spent+=per_attempt
                    raise AIError('INVALID_RESPONSE') from None
            latency=int((time.monotonic()-started)*1000)
            self.ledger.finish(rid,status='SUCCESS',latency=latency,usage=usage,estimated=estimated,spent=spent,error=None,retries=retries,attempts=attempts)
            return GenerationResult(rid,'SUCCESS',content,usage,estimated,latency,retry_count=retries,mode=self.mode,model_id=self.config.model_id)
        except AIError as ex:
            latency=int((time.monotonic()-started)*1000)
            if begun: self.ledger.finish(rid,status='FAILED',latency=latency,usage=usage,estimated=estimated,spent=spent,error=ex.code,retries=retries,attempts=attempts)
            else: self.ledger.blocked(rid,self.mode,ex.code,latency,pricing.VERSION,self.config.model_id)
            return GenerationResult(rid,'FAILED',usage=usage,estimated_usd=estimated,latency_ms=latency,error_code=ex.code,retry_count=retries,mode=self.mode,model_id=self.config.model_id)
