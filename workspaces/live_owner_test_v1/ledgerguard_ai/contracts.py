from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

ERROR_CODES = frozenset('''CONFIGURATION_REJECTED PRICE_REVIEW_REQUIRED DNS_BUSY TIMEOUT DESTINATION_BLOCKED
RESPONSE_TOO_LARGE AUTHENTICATION_FAILED CREDIT_EXHAUSTED ACCESS_DENIED MODEL_UNAVAILABLE RATE_LIMITED
PROVIDER_UNAVAILABLE PROVIDER_REJECTED INVALID_RESPONSE NETWORK_ERROR LEDGER_PATH_REJECTED LEDGER_SCHEMA_REJECTED
CONCURRENCY_LIMIT CALL_LIMIT BUDGET_EXCEEDED LEDGER_FINALIZATION_REJECTED MODE_REJECTED MOCK_TRANSPORT_REQUIRED
PROVIDER_DISABLED LIVE_AUTHORIZATION_REQUIRED NOT_CONFIGURED INVALID_INPUT INPUT_LIMIT USAGE_UNKNOWN
PROVIDER_TOKEN_LIMIT_EXCEEDED FIRST_LIVE_ALREADY_CLAIMED_MANUAL_REVIEW_REQUIRED INTERNAL_PROVIDER_ERROR'''.split())

class AIError(Exception):
    def __init__(self, code, *, sent=False):
        self.code, self.sent = code if code in ERROR_CODES else 'INTERNAL_PROVIDER_ERROR', sent
        super().__init__(self.code)

@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_input_tokens: int | None = None
    source: str = 'PROVIDER_REPORTED'

@dataclass(frozen=True)
class GenerationResult:
    request_id: str
    status: str
    text: str = field(default='', repr=False)
    usage: Usage | None = None
    estimated_usd: Decimal | None = None
    latency_ms: int = 0
    error_code: str | None = None
    retry_count: int = 0
    model_id: str = 'ledgerguard-text-v1'
    mode: str = 'MOCK'

class Provider(Protocol):
    def generate(self, system: str, user: str) -> GenerationResult: ...
