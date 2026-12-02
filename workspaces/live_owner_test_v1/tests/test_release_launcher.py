"""Public role workflows run without an external model account."""
import sys
from pathlib import Path
import pytest
from uuid import uuid4
from fastapi.testclient import TestClient
from test_ab import ORIGIN
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from run_demo import ensure_sample_database,demo_app


def test_public_demo_seeds_pending_work_and_uses_mock_transport(tmp_path,monkeypatch):
 from ledgerguard_ai.transport import OfficialTransport
 def forbidden(*args,**kwargs):pytest.fail('Default public demo must not call an external provider')
 monkeypatch.setattr(OfficialTransport,'send',forbidden)
 path=Path(__file__).resolve().parents[3]/'outputs/live_owner_test_v1/qa-public-launcher'/uuid4().hex/'business.db'
 ensure_sample_database(path);app=demo_app(path,ORIGIN)
 app.state.agent_batches.schedule=lambda ident:None
 with TestClient(app,base_url=ORIGIN,client=('127.0.0.1',50000),headers={'Origin':ORIGIN,'X-LedgerGuard-Client':'41A'}) as cl:
  response=cl.post('/api/v2/login',json={'username':'supervisor','password':'Supervisor-ledgerguard-local!'})
  assert response.status_code==200;cl.headers['X-CSRF-Token']=response.json()['csrf']
  result=cl.get('/api/v2/workbench?view=mine&limit=10').json()
  assert result['counts']['mine']>15 and len(result['items'])==10
  candidates=cl.get('/api/v2/agent-batches/candidates?view=mine').json()['items'];candidate=next(i for i in candidates if i['eligible'])
  plan=cl.post('/api/v2/agent-batches/preview',json={'items':[{'case_id':candidate['case_id'],'basis_id':candidate['basis_id']}],'use_model':True,'automation':True})
  assert plan.status_code==200,plan.text
  from app.core import uid
  batch=cl.post('/api/v2/agent-batches/confirm',headers={'Idempotency-Key':uid()},json={'plan_id':plan.json()['id'],'plan_hash':plan.json()['plan_hash']})
  assert batch.status_code==200,batch.text
  app.state.agent_batches.run(batch.json()['id'])
  item=cl.get('/api/v2/agent-batches/'+batch.json()['id']).json()['items'][0]
  assert item['outcome']['category']=='READY_FOR_APPROVAL',item
  assert item['report']['model_status']=='SUCCESS'
  assert {s['mode'] for s in item['report']['investigation_trace'] if 'round' in s}=={'MOCK'}
  assert app.state.business_ai.provider.mode=='MOCK'
 app.state.agent_batches.pool.shutdown(wait=True)
