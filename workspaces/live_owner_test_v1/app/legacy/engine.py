"""Deterministic, side-effect free rule engine; no model, network or database calls."""
from datetime import date, datetime, timedelta, time
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

D = Decimal
VERSION = "rules-1.0"


def evaluate(charge, data, task):
    findings, evidence = [], []
    scope = {k: task[k] for k in ("organization_id", "warehouse_id")}

    def scoped(row):
        return all(row.get(k) == v for k, v in scope.items())

    def ref(row, field):
        item = {**row["source_ref"], "field": field, "value": row.get(field)}
        if item not in evidence:
            evidence.append(item)
        return item

    def add(code, explanation, refs, expected=None, actual=None, result="MISMATCH", delta=None):
        findings.append(dict(code=code, severity="MEDIUM" if code == "R_DUPLICATE_EVENT" else "HIGH",
                             explanation=explanation, expected=expected, actual=actual,
                             amount_delta=delta, evidence_refs=refs, origin="RULE", result=result))

    def missing(message, refs):
        add("R_MISSING_EVIDENCE", message, refs, result="INSUFFICIENT_EVIDENCE")

    ref(charge, "charge_id")

    # Local function below is used by all early exits too.
    def finish():
        categories = {f["result"] for f in findings}
        audit_result = next((r for r in ("NOT_ELIGIBLE", "MISMATCH", "INSUFFICIENT_EVIDENCE") if r in categories), "NO_ISSUE_FOUND")
        return dict(audit_result=audit_result, findings=findings, evidence=evidence,
                    source_business_status={"service_order": order.get("status") if order else None,
                                            "wms": [x["status"] for x in ops]},
                    routing_reason="PHASE_1_RULES_ONLY", agent_status="NOT_ENABLED")

    order, ops = None, []
    if not scoped(charge):
        add("R_SOURCE_CONFLICT", "费用超出任务组织或仓库范围", [ref(charge, "organization_id")], result="NOT_ELIGIBLE")
        return finish()
    if charge["is_invoiced"]:
        add("EXCLUDED_ALREADY_INVOICED", "已开票，保留排除原因", [ref(charge, "is_invoiced")], result="NOT_ELIGIBLE")
        return finish()
    charge_day = date.fromisoformat(charge["charge_date"])
    if not date.fromisoformat(task["period_start"]) <= charge_day <= date.fromisoformat(task["period_end"]):
        add("EXCLUDED_OUTSIDE_PERIOD", "费用日期不在任务账期", [ref(charge, "charge_date")], result="NOT_ELIGIBLE")
        return finish()
    if charge["unit"] != "PC" or charge["currency"] != "USD":
        add("R_UNIT_CURRENCY", "MVP 仅核验 USD / PC", [ref(charge, "unit"), ref(charge, "currency")], result="NOT_ELIGIBLE")
        return finish()

    orders = [r for r in data["service_orders"] if scoped(r) and r["sho_id"] == charge.get("sho_id")]
    order = orders[0] if len(orders) == 1 else None
    if not order:
        missing("缺少精确关联的申请单，不自动绑定候选", [ref(charge, "sho_id")])
    else:
        ref(order, "sho_id")
        if order["status"] != "DONE":
            add("R_STATUS_BLOCKED", "申请单未完成或已取消", [ref(order, "status")], "DONE", order["status"])
        if charge.get("fee_type_code") and order["fee_type_code"] != charge["fee_type_code"]:
            add("R_SOURCE_CONFLICT", "申请单与费用费项不一致", [ref(order, "fee_type_code"), ref(charge, "fee_type_code")])
        lines = [r for r in data["service_order_lines"] if r["sho_id"] == order["sho_id"]]
        matching_lines = [r for r in lines if r["sku"] == charge["sku"]]
        if not matching_lines:
            if lines:
                add("R_SOURCE_CONFLICT", "费用 SKU 不在申请单明细中", [ref(charge, "sku")] + [ref(x, "sku") for x in lines])
            else:
                missing("申请单缺少 SKU 明细", [ref(order, "sho_id")])
        for line in matching_lines:
            ref(line, "fee_qty")

    if charge.get("operation_id"):
        ops = [r for r in data["wms_operations"] if scoped(r) and r["operation_id"] == charge["operation_id"]]
    elif order:
        # Aggregate only this exact SHO + SKU + fee code; never mix different SKUs.
        ops = [r for r in data["wms_operations"] if scoped(r) and r["sho_id"] == order["sho_id"]
               and r["sku"] == charge["sku"] and r["fee_type_code"] == charge.get("fee_type_code")]
        peers = [r for r in data["fee_charges"] if scoped(r) and not r["is_invoiced"] and r["sho_id"] == order["sho_id"]
                 and r["sku"] == charge["sku"] and r.get("fee_type_code") == charge.get("fee_type_code")]
        if len(peers) > 1:
            missing("多费用共享无事件编号关联，无法确定数量分配", [ref(charge, "operation_id")])
            ops = []
    if not ops:
        missing("缺少可精确归属的仓库操作", [ref(charge, "operation_id")])
    trusted_ops = []
    cutoff = datetime.combine(date.fromisoformat(task["period_end"]) + timedelta(days=1), time.min,
                              ZoneInfo(task["timezone"]))
    for op in ops:
        conflict_fields = [k for k in ("sho_id", "sku", "fee_type_code") if charge.get(k) is not None and op[k] != charge[k]]
        if conflict_fields:
            add("R_SOURCE_CONFLICT", "事件与费用关联字段冲突", [ref(op, k) for k in conflict_fields] + [ref(charge, k) for k in conflict_fields])
        if op["status"] != "DONE":
            add("R_STATUS_BLOCKED", "仓库操作未完成或已取消", [ref(op, "status")], "DONE", op["status"])
            continue
        if op["completed_at"] is None:
            missing("缺少完成时间，无法确定日结资格", [ref(op, "completed_at")])
            continue
        if datetime.fromisoformat(op["completed_at"]) >= cutoff:
            add("R_STATUS_BLOCKED", "操作完成时间晚于账期完整日结截止", [ref(op, "completed_at")], cutoff.isoformat(), op["completed_at"])
            continue
        if op["completed_qty"] is None:
            missing("DONE 不等于数量证明；实际完成数量缺失", [ref(op, "completed_qty")])
        if not conflict_fields:
            trusted_ops.append(op)
    if ops and len(trusted_ops) == len(ops) and all(x["completed_qty"] is not None for x in trusted_ops):
        total = sum((D(x["completed_qty"]) for x in trusted_ops), D(0))
        refs = [ref(x, "completed_qty") for x in trusted_ops] + [ref(charge, "fee_qty")]
        if total != D(charge["fee_qty"]):
            add("R_QTY", "收费数量与已完成事件数量不一致", refs, str(total), charge["fee_qty"])

    expected_amount = (D(charge["fee_qty"]) * D(charge["unit_price"])).quantize(D("0.01"), rounding=ROUND_HALF_UP)
    refs = [ref(charge, k) for k in ("fee_qty", "unit_price", "amount_ex_tax")]
    if expected_amount != D(charge["amount_ex_tax"]):
        add("R_AMOUNT", "数量 × 单价与账单净额不一致（USD 两位四舍五入）", refs,
            str(expected_amount), charge["amount_ex_tax"], delta=str(D(charge["amount_ex_tax"]) - expected_amount))

    candidate_rates = [r for r in data["rate_cards"] if scoped(r) and all(r[k] == charge.get(k) for k in ("fee_type_code", "unit", "currency"))]
    rates = [r for r in candidate_rates if r["effective_from"] and r["effective_to"]
             and date.fromisoformat(r["effective_from"]) <= charge_day <= date.fromisoformat(r["effective_to"])]
    unknown_validity = any(not r["effective_from"] or not r["effective_to"] for r in candidate_rates)
    if len(rates) != 1 or unknown_validity:
        missing("报价缺失、有效期未知或存在多个有效版本，不能擅自选价", [ref(charge, "fee_type_code")] + [ref(r, "unit_price") for r in candidate_rates])
    else:
        rate = rates[0]
        refs = [ref(rate, "unit_price"), ref(charge, "unit_price")]
        if D(rate["unit_price"]) != D(charge["unit_price"]):
            add("R_RATE", "账单单价与唯一有效报价不一致", refs, rate["unit_price"], charge["unit_price"])

    if charge.get("operation_id"):
        peers = [r for r in data["fee_charges"] if scoped(r) and not r["is_invoiced"] and
                 all(r.get(k) == charge.get(k) for k in ("operation_id", "sku", "fee_type_code"))]
        if len(peers) > 1:
            add("R_DUPLICATE_EVENT", "同一事件多次收费且无结构化分摊依据，需人工核实", [ref(r, "operation_id") for r in peers])
    if charge.get("fee_type_code") != "RELABELING":
        missing("未确定标准费项，Phase 1 不自动解释别名", [ref(charge, "fee_type_code")])
    if any(word in charge.get("note", "") for word in ("预扣", "退款", "refund", "prepayment")):
        missing("资金流程未覆盖，需人工核对；不计算净应收", [ref(charge, "note")])
    return finish()
