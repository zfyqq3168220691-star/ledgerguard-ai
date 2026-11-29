"""Phase 2 extension point only. No provider is invoked in Phase 1."""
from typing import Literal, Protocol
from decimal import Decimal
from pydantic import Field
from app.legacy.contracts import StrictModel, FeeCharge


class Scope(StrictModel):
    organization_id: str
    warehouse_id: str


class Budget(StrictModel):
    max_iterations: int = Field(default=4, ge=1, le=4)
    max_tool_calls: int = Field(default=6, ge=1, le=6)
    timeout_seconds: int = Field(default=45, ge=1, le=45)
    max_tokens: int = Field(default=32000, ge=1, le=100000)
    max_output_tokens: int = Field(default=2400, ge=64, le=16000)
    max_cost_usd: Decimal = Field(default=Decimal('0.05'), gt=0)


def budget_limits():
    """Publish integer bounds from the same schema that validates requests."""
    return {name: {key: schema[key] for key in ('minimum', 'maximum')}
            for name, schema in Budget.model_json_schema()['properties'].items()
            if schema.get('type') == 'integer'}


class AgentInput(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    run_id: str
    case_id: str
    snapshot_id: str
    task_id: str | None = None
    scope: Scope
    trigger_codes: list[Literal["T01", "T02", "T03", "T04"]]
    charge: FeeCharge
    rule_findings: list[dict]
    candidate_refs: list[str]
    tools_allowed: list[Literal["lookup_service_order", "lookup_wms_operation", "lookup_rate_card", "lookup_fee_charge"]]
    available_evidence: list[dict] = Field(default_factory=list)
    budget: Budget = Field(default_factory=Budget)


class InvestigationAgent(Protocol):
    def investigate(self, request: AgentInput) -> "AgentOutput": ...


class EvidenceRef(StrictModel):
    source_type: Literal["service_orders", "service_order_lines", "rate_cards", "wms_operations", "fee_charges"]
    record_id: str
    field: str


CANDIDATE_SOURCE_TYPES = dict(SERVICE_ORDER='service_orders', WMS_OPERATION='wms_operations',
                             RATE_CARD='rate_cards', FEE_CHARGE='fee_charges')


class ProposedLink(StrictModel):
    record_type: Literal["SERVICE_ORDER", "WMS_OPERATION", "RATE_CARD", "FEE_CHARGE"] = Field(
        description='Copy record_type and record_id from candidate_link_catalog. service_order_lines can be cited as evidence but are not candidate links. Never invent record types.')
    record_id: str
    reason: str
    relationship: Literal['CANDIDATE','SAME_SHO','EXACT_OPERATION','SAME_SNAPSHOT','DIFFERENT_SHO'] = 'CANDIDATE'


class AgentFinding(StrictModel):
    code: str
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    claim: str
    category: Literal['CANDIDATE','EVIDENCE_CONFLICT','PRICING_EXCEPTION','MISSING_EVIDENCE','OTHER'] = 'OTHER'
    evidence_refs: list[EvidenceRef] = Field(min_length=1)
    assertion_type: Literal['VERIFIED_FACT','HYPOTHESIS','UNRESOLVED'] = 'HYPOTHESIS'


class AgentOutput(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    investigation_status: Literal["SUPPORTED", "NEEDS_HUMAN", "INSUFFICIENT_EVIDENCE", "FAILED"]
    summary: str
    proposed_links: list[ProposedLink]
    findings: list[AgentFinding]
    missing_evidence: list[str]
    suggested_next_action: str
    requires_human_review: Literal[True] = True


class ToolCall(StrictModel):
    name: str
    arguments: dict


class AgentStep(StrictModel):
    calls: list[ToolCall] = Field(default_factory=list, max_length=6)
    final: AgentOutput | None = None
