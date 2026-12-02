# 字段字典与来源关系

## amount | 金额和费项字段

当前费用净额字段是amount_ex_tax，不是fee_amount；按USD两位金额处理，计算使用Decimal。fee_type_code用于费项，当前支持RELABELING；fee_code只是提问中的泛称，不是统一表单的真实字段。unit_price为账单或报价单价，fee_qty为原费用收费数量，不能与完成数量混为一谈。

## quantity | 申请数量与完成数量

requested_qty是申请件数；completed_qty是作业或补证所记录的完成件数，可为null表示未提供，不能填0冒充已收集。completed_quantity不是当前真实字段名。fee_qty是收费件数。DONE仅为状态，不单独证明数量已核验；quantity_validation区分已核对或接纳的合成数量来源。数量以非负整数PC表示，schema字符串进入Decimal校验。

## request | 申请标识和申请关系

request_id是精确服务申请版本引用，request_object_id是申请跨版本业务对象标识，sho_id是适配原始申请单的业务标识。application_id是外部说法，不能不经映射直接认作当前字段。申请行记录SKU与requested_qty；不得只凭编号相似推断业务关系。

## operation | 作业编号与SKU

operation_id为作业事件业务编号，work_id引用具体作业对象或版本，request_id关联申请，sku用于核验同一业务行。作业编号不同不必然证明独立收费事件，编号相同也不能代替业务关系核实。order_id不是本原型统一计费表单的必填字段；未导入来源就不能虚构订单关系。

## evidence | 证据引用与来源位置

业务表单使用evidence_ref或document_ref、source_document等来源字段；evidence_reference是泛称，不能假造为所有对象统一列。字段证据需要保留文件、sheet、行号、字段、记录ID与输入或来源版本。候选材料和已接纳证据必须区分，引用存在不能证明内容真实或收费授权。

## input | 输入版本与运行关系

当前input_id引用不可变稽核输入，run_id引用使用该输入的规则运行。input_version是概念称呼，不应伪造为当前表单列。旧输入与旧运行始终保留；新输入待重新稽核时，旧audit_result不是新输入的结论。

## result | 稽核结果与人工状态

audit_result来自确定性规则，主要是NO_ISSUE_FOUND、MISMATCH和INSUFFICIENT_EVIDENCE；它不是review_status或run_status。人工复核和主管结案是独立操作并记录责任人、时间与原因，不能将无异常显示成收费批准。

## dates | 日期、单位和币种

service_day或charge_date用于确定计费日期与适用报价；valid_from/valid_to是报价有效期。completed_at必须带时区，系统按仓库业务时区核对是否晚于计费日，不能为了消除提示随意改时区。unit当前PC，currency当前USD，净额不含税，不进行税额判断。


## verification_states | 来源核验状态与报价历史

quantity_validation 的 SIMULATED_ATTESTED 表示当前数据集中的仓库责任人已核对完工来源；SIMULATED_ACCEPTED 表示该数量凭证已由财务人工接纳。两者均可作为本项目常规复核的已有核验记录；UNVERIFIED 不可。该状态不等于现实企业凭证真实性证明。费用状态 IMPORTED_UNVERIFIED 表示导入费用尚未完成本次稽核复核，不应据此否定关联履约已有的核验记录。报价历史保留草稿等旧版本；同一报价对象的历史 DRAFT 与当前 ACTIVE 并存是版本轨迹，不单独构成冲突。应按同一个 record_ref 关联字段，并核对 is_current_version、业务日期和后端适用性结果；当前重叠报价、未批准变更及适用性未确认仍须人工处理。
