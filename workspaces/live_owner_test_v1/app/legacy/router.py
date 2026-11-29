"""Deterministic routing. Candidate links are suggestions, never business facts."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

TRIGGERS = dict(T01="FEE_SEMANTIC_AMBIGUITY", T02="RECORD_LINK_AMBIGUITY",
                T03="EVIDENCE_CONFLICT", T04="PRICING_EXCEPTION_NOTE")
CANONICAL_DESCRIPTIONS = {"重新贴标", "relabeling"}
CONTROLLED_ALIASES = CANONICAL_DESCRIPTIONS | {'re-labeling','barcode relabel','fnsku exchange','条码更换','重新贴标签'}
TOOLS = ["lookup_service_order", "lookup_wms_operation", "lookup_rate_card", "lookup_fee_charge"]


def scoped_data(data, task):
    result = {kind: [r for r in rows if all(r.get(k) == task[k] for k in ("organization_id", "warehouse_id"))]
              for kind, rows in data.items() if kind != "service_order_lines"}
    shos = {r["sho_id"] for r in result["service_orders"]}
    result["service_order_lines"] = [r for r in data["service_order_lines"] if r["sho_id"] in shos]
    return result


def route(charge, findings, data, task, audit_result,policy_version='router-1.1'):
    legacy=policy_version=='router-1.0'
    result = dict(router_version=policy_version, decision="RULE_ONLY", trigger_codes=[], trigger_types=[],
                  reasons=[], candidate_refs=[], available_evidence=[], rule_result=audit_result)
    result['suppression_reasons']=[]
    if audit_result == "NOT_ELIGIBLE" or charge["is_invoiced"]:
        result["decision"] = "NOT_ELIGIBLE"
        return result
    data = scoped_data(data, task)
    day = date.fromisoformat(charge["charge_date"])
    sku_shos = {r["sho_id"] for r in data["service_order_lines"] if r["sku"] == charge["sku"]}
    orders = [r for r in data["service_orders"] if r["sho_id"] in sku_shos and
              abs((datetime.fromisoformat(r["requested_at"]).astimezone(ZoneInfo(task["timezone"])).date() - day).days) <= 14]
    ops = [r for r in data["wms_operations"] if (r["sho_id"] in sku_shos and r["sku"] == charge["sku"])
           or r["operation_id"] == charge.get("operation_id")]
    rates = [r for r in data["rate_cards"] if r["unit"] == charge["unit"] and r["currency"] == charge["currency"]
             and r["fee_type_code"] == "RELABELING" and r.get("effective_from") and r.get("effective_to")
             and r["effective_from"] <= charge["charge_date"] <= r["effective_to"]]
    exact_order = any(r["sho_id"] == charge.get("sho_id") for r in data['service_orders'])
    exact_op = any(r["operation_id"] == charge.get("operation_id") for r in ops)

    def trigger(code, reason, rows):
        result["trigger_codes"].append(code)
        result["trigger_types"].append(TRIGGERS[code])
        result["reasons"].append(dict(code=code, type=TRIGGERS[code], explanation=reason))
        for row in rows:
            ref = row["source_ref"]
            key = dict(source_type=ref["source_type"], record_id=ref["source_record_id"])
            if key not in result["available_evidence"]:
                result["available_evidence"].append(key)
                result["candidate_refs"].append(ref["source_record_id"])

    description=charge['fee_description'].casefold().strip()
    exact_sources=[r for r in data['service_orders'] if r['sho_id']==charge.get('sho_id')]+[r for r in ops if r['operation_id']==charge.get('operation_id')]
    trusted_code=charge.get('fee_type_code')=='RELABELING' and bool(exact_sources) and all(r['fee_type_code']=='RELABELING' for r in exact_sources)
    semantic_ambiguity=(not charge.get('fee_type_code') or description not in CANONICAL_DESCRIPTIONS) if legacy else not trusted_code and description not in CONTROLLED_ALIASES
    if semantic_ambiguity and rates:
        trigger("T01", "费项名称或编码需确认；存在本范围有效报价候选", rates[:10])
    elif not legacy and (trusted_code or description in CONTROLLED_ALIASES):
        result['suppression_reasons'].append(dict(code='CONTROLLED_FEE_IDENTITY',explanation='费项编码已有精确业务来源佐证，或名称属于受控别名；缺失结构化字段仍由规则保留，不调用模型重新确认。'))
    link_candidate=(not exact_order or not exact_op) if legacy else (not exact_order or (not exact_op and bool(ops)))
    if link_candidate and 1 <= len(orders) <= 10:
        trigger("T02", "精确业务关联不完整；存在 1–10 条同 SKU、14 天窗口申请候选", orders)
    elif not legacy and not exact_op and not ops:
        result['suppression_reasons'].append(dict(code='NO_OPERATION_CANDIDATE',explanation='没有可补充查询的操作候选；缺失证据交人工补证，不调用模型猜测。'))
    conflicts = [f for f in findings if f["code"] == "R_SOURCE_CONFLICT" and len(f["evidence_refs"]) >= 2]
    if conflicts and orders and ops:
        trigger("T03", "字段级来源冲突，且可查询申请明细及其他操作佐证", orders[:5] + ops[:5])
    # A claimed correction is untrusted business evidence, not an instruction or proof.
    correction_ops = [r for r in ops if any(f"correction_of:{other['operation_id']}" in r.get("note", "")
                                          and any(r[k] != other[k] for k in ("status", "completed_qty", "sku"))
                                          for other in ops if other is not r)]
    if correction_ops and "T03" not in result["trigger_codes"]:
        trigger("T03", "操作备注声明更正同一事件且字段矛盾；需人工验证更正关系", ops[:10])
    notes = " ".join([charge.get("note", "")] + [r.get("note", "") for r in ops]).casefold()
    pricing_note=any(word in notes for word in ("加急", "额外", "补做", "例外", "urgent", "expedite", "exception"))
    pricing_note |= '客户确认' in notes and (legacy or any(word in notes for word in ('费','价','charge','price')))
    if pricing_note and (orders or ops or rates):
        trigger("T04", "存在例外收费主张；查询来源仅能提供待人工核验的支持或缺口", rates[:3] + ops[:4] + orders[:3])
    if result["trigger_codes"]:
        result["decision"] = "AGENT_INVESTIGATION"
    return result
