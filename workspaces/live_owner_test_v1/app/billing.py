"""One read-only billing readiness contract shared by the UI and charge command."""
from datetime import datetime,date
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from . import core as c,upstream as u

class BillingBlocked(HTTPException):
 def __init__(self,report):
  super().__init__(409,report['code']);self.billing=report

def inspect(db,user,request_id):
 req=u.reference(db,user,request_id,'request');q=c.get(db,user,req['data']['quote_id'],'quote')
 work=[c.unpack(x) for x in db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind='work' AND json_extract(r.payload,'$.data.request_object_id')=?",(req['object_id'],)) if c.permitted(db,user,c.unpack(x))]
 w=work[0] if len(work)==1 else None;d=w['data'] if w else {}
 checks=[]
 from .rate_history import assess
 rate_status=assess(db,q,req['data']['service_day'],True)
 def check(key,label,ok,code,message):checks.append(dict(id=key,label=label,ok=bool(ok),code=None if ok else code,message='满足条件' if ok else message))
 check('import_context','非外部未确认申请上下文',req['data'].get('provenance')!='EXTERNAL_IMPORTED_CONTEXT','IMPORTED_CONTEXT_NOT_CONFIRMED','导入上下文只用于核查原费用，不构成本原型确认申请，不允许据此另生成候选费用。')
 check('request_version','申请为当前版本',c.head(db,req['object_id'])['id']==req['id'],'STALE_SOURCE_VERSION','申请版本已变化，请刷新后核对。')
 check('request_status','已确认申请并登记完工',req['data']['status']=='COMPLETED','ILLEGAL_STATE','需主管确认执行，再由仓库登记DONE作业；申请状态本身不证明完成数量。')
 rate_message='报价已修订或停用，当前申请绑定旧版；不能自动替换报价。' if rate_status['code'] in ('STALE_SOURCE_VERSION','RATE_DISABLED') else '报价版本被撤销、不在适用日期或缺少历史适用政策；不能自动替换报价。'
 check('quote_version','报价版本按明确政策适用',rate_status['valid'],rate_status['code'] or 'STALE_SOURCE_VERSION',rate_message)
 check('quote_status','报价已启用',q['data']['status']=='ACTIVE','ILLEGAL_STATE','需主管核对后启用模拟报价；草稿不构成正式收费授权。')
 check('quote_policy','支持的PC/USD合成按件策略',q['data']['policy']=='SIMULATED_FIXED_PC' and q['data']['unit']=='PC' and q['data']['currency']=='USD' and q['data'].get('demo_policy_ack'),'UNSUPPORTED_POLICY','仅支持已确认的合成固定按件PC/USD策略。')
 check('quote_date','计费日在报价有效期内',q['data']['valid_from']<=req['data']['service_day']<=q['data']['valid_to'],'RATE_NOT_EFFECTIVE','计费日期不在报价有效期，不能默认使用该费率。')
 check('single_work','明确的一次作业来源',len(work)==1,'SINGLE_EVENT_EVIDENCE_REQUIRED','当前仅支持一个申请对应一次作业；缺少作业或多事件需人工核验。')
 check('sku','申请与作业SKU一致',w is not None and d['sku']==req['data']['sku'],'EVENT_REQUEST_MISMATCH','请核对申请和作业的SKU，不能凭相似编号自动关联。')
 check('work_done','作业登记为DONE',d.get('status')=='DONE','INSUFFICIENT_BILLING_EVIDENCE','作业尚未登记完成，不能生成可信候选金额。')
 trusted=d.get('quantity_validation') in ('SIMULATED_ATTESTED','SIMULATED_ACCEPTED')
 check('quantity_evidence','存在核对过的模拟完工数量',d.get('completed_qty') is not None and trusted,'INSUFFICIENT_BILLING_EVIDENCE','需仓库根据合成凭证填写并核对实际完成数，不能用申请数量代替。')
 check('time','存在明确完工时间',bool(d.get('completed_at')),'INSUFFICIENT_BILLING_EVIDENCE','缺少带时区的完工时间，请查看作业凭证。')
 equal=w is not None and d.get('completed_qty')==req['data']['requested_qty']
 check('quantity_policy','数量符合完整履约策略',equal,'UNSUPPORTED_PARTIAL_FULFILLMENT',f"当前申请{req['data']['requested_qty']}件，已记录完成{d.get('completed_qty') if d.get('completed_qty') is not None else '未提供'}件。本原型不支持数量不一致时自动计费，需人工核验。")
 temporal=bool(d.get('completed_at')) and datetime.fromisoformat(d['completed_at']).astimezone(ZoneInfo('America/Los_Angeles')).date()<=date.fromisoformat(req['data']['service_day'])
 check('billing_day','仓库时区内完成日期不晚于计费日',temporal,'COMPLETION_AFTER_BILLING_DAY','完工日期晚于计费日，不能按该日生成候选费用。')
 drafts=[c.unpack(x) for x in db.execute("SELECT r.payload FROM heads h JOIN records r ON r.id=h.current_id WHERE r.kind='draft' AND json_extract(r.payload,'$.data.request_object_id')=?",(req['object_id'],)) if c.permitted(db,user,c.unpack(x))]
 consistent=not drafts or (w is not None and all(x['data']['work_id']==w['id'] and x['data']['request_id']==req['id'] and x['data']['quote_id']==q['id'] for x in drafts))
 check('existing_charge_source','已有候选费用来源没有变化',consistent,'BILLING_INPUT_CHANGED_NEEDS_REVIEW','已有候选费用绑定原来源；补证改变的是调查输入，不自动生成第二笔费用或调整原金额。请查看原费用和当前案件。')
 failed=[x for x in checks if not x['ok']];first=failed[0] if failed else None
 if first:
  status='UNSUPPORTED' if first['code']=='UNSUPPORTED_PARTIAL_FULFILLMENT' else 'MISSING_EVIDENCE' if first['code']=='INSUFFICIENT_BILLING_EVIDENCE' else 'NEEDS_ACTION'
  summary=first['message']
  if first['code']=='UNSUPPORTED_PARTIAL_FULFILLMENT':summary=f"当前申请{req['data']['requested_qty']}件，可信模拟完成记录{d['completed_qty']}件。本原型尚不支持数量不一致的自动计费，因此暂不能生成候选费用。"
 else:status='ALREADY_GENERATED' if drafts else 'READY';summary='已有候选费用，请查看原费用及其来源；同一来源重复提交不会新增费用。' if drafts else '当前完整履约模拟计费条件满足，可生成候选费用；不代表正式收费批准。'
 report={'request_id':req['object_id'],'request_version_id':req['id'],'request_status':req['data']['status'],'requested_qty':req['data']['requested_qty'],'recorded_completed_qty':d.get('completed_qty'),'trusted_completed_qty':d.get('completed_qty') if trusted else None,'work_count':len(work),'work_id':w['object_id'] if w else None,'work_version_id':w['id'] if w else None,'work_version':w['version'] if w else None,'quote_id':q['id'],'quote_status':q['data']['status'],'unit_price':q['data']['unit_price'],'service_day':req['data']['service_day'],'status':status,'allowed':not failed,'code':first['code'] if first else None,'summary':summary,'checks':checks,'existing_draft_id':drafts[0]['object_id'] if drafts else None,'next_steps':['查看履约记录和凭证，核对实际数量。','只有发现录入与真实合成凭证不符时，仓库才能追加有原因的修订；不得为生成费用改数。','实际仅完成部分数量时，保持阻断并人工核验，当前不提供部分履约自动计费。'] if first else ['生成或查看已有候选费用，再运行确定性稽核。'],'financial_approval':'NOT_GRANTED'}
 report['quote_applicability']=rate_status['quote_applicability']
 return report,req,q,w

def readiness(db,user,request_id):return inspect(db,user,request_id)[0]
