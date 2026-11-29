# 八条确定性稽核规则

## rule-amount | R_AMOUNT 金额检查

R_AMOUNT检查收费数量×账单单价按USD两位四舍五入是否等于账单净额。查看fee_qty、unit_price、amount_ex_tax原字段。它不是按报价批准应收，也不计算退款。

## rule-rate | R_RATE 单价检查

R_RATE表示账单单价与唯一有效报价不一致。核对报价与费用的客户、仓库、费项、单位、币种及生效失效日期，再看双方unit_price。多个适用报价或日期缺失应保留证据不足；备注不能单独证明例外授权。

## rule-qty | R_QTY 数量检查

R_QTY表示收费数量与能精确归属的已完成作业数量不一致。查看fee_qty、completed_qty、operation_id及SHO/SKU/费项关系。DONE不证明完成量；缺失或多个合理候选时保留待核验，不擅自分配或批准数量。

## rule-status | R_STATUS_BLOCKED 状态与截止检查

R_STATUS_BLOCKED可能由申请或作业未完成、已取消，或完成时间晚于账期完整日结截止触发。核对status、completed_at、账期和业务时区。不要为消除提示随意改时区；状态疑点不自动执行退款。

## rule-conflict | R_SOURCE_CONFLICT 来源冲突检查

R_SOURCE_CONFLICT表示费用与关联来源的组织、仓库、SHO、SKU或费项等字段冲突。对照双方来源和精确ID；相似描述不能修复冲突，也不能据此自动绑定候选。

## rule-missing | R_MISSING_EVIDENCE 缺少证据检查

R_MISSING_EVIDENCE表示缺少精确申请或作业、明细、完成数量/时间、唯一适用报价或标准费项等必要依据。查看具体发现和字段来源，按缺口要求补证；未知不能补成0，不能自动认定收费获批。

## rule-duplicate | R_DUPLICATE_EVENT 同事件收费疑点

R_DUPLICATE_EVENT提示同一operation_id、SKU和费项出现多笔未开票费用且没有结构化分摊依据。核对各费用与业务事件，向业务人员确认拆分或分摊。规则只报告疑点，不直接认定重复扣款或欺诈。

## rule-unit | R_UNIT_CURRENCY 单位与币种

R_UNIT_CURRENCY表示当前只支持USD/PC，其它单位或币种保留不纳入原因，不自动换算。先检查原unit和currency，确认是否属于本轮范围。
