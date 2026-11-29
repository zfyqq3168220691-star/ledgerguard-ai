"""History ACL metadata only. Never returns business payloads to planner/report."""
import sqlite3,time
from fastapi import HTTPException
from business_ai.tools import REGISTRY

def history_access(tools,user,record):
 ids={e['source_version'] for e in record['evidence']};started=time.monotonic()
 try:
  with sqlite3.connect(tools.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2) as db:
   db.execute('PRAGMA query_only=ON');db.set_progress_handler(lambda:int(time.monotonic()-started>2),200)
   # Metadata predicate before lookup; no quantities, notes or amounts are selected.
   if ids:
    count=db.execute('SELECT count(*) FROM records r WHERE r.id IN ('+','.join('?' for _ in ids)+') AND r.tenant_id=? AND r.organization_id=? AND EXISTS(SELECT 1 FROM grants g WHERE g.user_id=? AND g.customer_id=r.customer_id AND g.warehouse_id=r.warehouse_id)',[*sorted(ids),user['tenant_id'],user['organization_id'],user['id']]).fetchone()[0]
    if count!=len(ids):raise HTTPException(404,'INVESTIGATION_SOURCE_NO_LONGER_ACCESSIBLE')
  for step in record['steps']:
   if step['type']!='TOOL' or not step['data'].get('returned_fields'):continue
   q=step['data'];name=q['tool']
   if name not in REGISTRY or user['role'] not in REGISTRY[name]['roles']:raise HTTPException(404,'INVESTIGATION_TOOL_NO_LONGER_ALLOWED')
   if user['role']=='WAREHOUSE':
    check=tools.warehouse_case_authorized if name=='get_case_overview' else tools.warehouse_target_authorized
    if not check(user,q['arguments']['identifier']):raise HTTPException(404,'INVESTIGATION_ASSIGNMENT_CHANGED')
 except sqlite3.Error:raise HTTPException(404,'INVESTIGATION_PERMISSION_CHECK_UNAVAILABLE') from None
