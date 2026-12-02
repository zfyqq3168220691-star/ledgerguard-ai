"""Supervisor archive approvals projected into the existing workbench."""
from . import core as c, operations
from .customer_names import display_name

KINDS={'quote':('QUOTE_APPROVAL','报价启用','contracts','启用报价'), 'request':('REQUEST_APPROVAL','申请确认','requests','确认申请'), 'billing_period':('PERIOD_APPROVAL','账期资料确认','periods','核对账期资料')}


def pending(record):
 return record['kind'] in KINDS and record['data'].get('status') in {'quote':{'DRAFT'},'request':{'SUBMITTED'},'billing_period':{'DRAFT'}}[record['kind']]


def listed(db,user,record):
 if not pending(record):return False
 if record['kind']!='billing_period':return True
 from .periods import evaluate
 assessment=evaluate(db,user,record)
 return assessment['status']=='READY_FOR_INTERNAL_REVIEW_PACK' and bool(db.execute("SELECT 1 FROM records WHERE kind='period_assessment' AND json_extract(payload,'$.data.period_object_id')=? AND json_extract(payload,'$.data.fingerprint')=? LIMIT 1",(record['object_id'],assessment['fingerprint'])).fetchone())


def row(db,user,record):
 if user['role']!='SUPERVISOR' or not c.permitted(db,user,record):c.fail('RESOURCE_NOT_ACCESSIBLE',404)
 kind=record['kind'];stage,title,module,action=KINDS[kind]
 customer=c.head(db,record['customer_id'])
 name=display_name(customer) if customer else record['customer_id']
 who=operations.eligible_owner(db,record,'SUPERVISOR','supervisor')
 is_pending=listed(db,user,record)
 caption=title+' · '+name
 data=record['data']
 text={'quote':f"报价适用期 {data.get('valid_from','')} 至 {data.get('valid_to','')}", 'request':f"服务申请 {data.get('sho_id',record['object_id'])}，待核对申请范围和适用报价",'billing_period':f"账期 {data.get('period_start','')} 至 {data.get('period_end','')}，待核对资料完整性"}[kind]
 result={'id':record['object_id'],'version_id':record['id'],'version':record['version'],'type':title,'kind':kind,'title':caption,'customer_id':record['customer_id'],'customer_name':name,'warehouse_id':record['warehouse_id'],'ids':{kind+'_id':record['object_id']},'status':stage if is_pending else 'APPROVAL_FINISHED','status_label':'待主管'+title if is_pending else '本事项已处理','owner_role':'SUPERVISOR' if is_pending else 'NONE','owner_label':'主管' if is_pending else '当前无需处理','owner_id':who if is_pending else None,'created_at':record['created_at'],'updated_at':record['created_at'],'issue':text,'business_issue':text,'missing':'需要主管确认本事项','amount':None,'dimensions':{},'flags':[],'mine':is_pending and who==user['id'],'waiting_others':is_pending and who!=user['id'],'recent':not is_pending,'done':not is_pending,'stale':False,'next_step':action,'business_next_step':action,'business_branch':'APPROVAL','destination':{'module':module,'record_id':record['object_id']},'projection_version':'role-approval-v1','financial_approval':'NOT_GRANTED'}
 result['business_actions']=[{'kind':'module','enabled':True,'label':action,'module':module,'record_id':record['object_id']}]
 return result
