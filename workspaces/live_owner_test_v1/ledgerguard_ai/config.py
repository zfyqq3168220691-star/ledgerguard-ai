import os
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import ClassVar
from .contracts import AIError

MODELS = ('deepseek-flash', 'deepseek-v4-pro')
BASE_URL = 'https://api.deepseek.com'

@dataclass(frozen=True)
class Config:
    max_calls_ceiling: ClassVar[int] = 100
    max_total_ceiling: ClassVar[Decimal] = Decimal('1')
    key: str = field(default='', repr=False, compare=False)
    enabled: bool = False
    model: str = 'deepseek-flash'
    base_url: str = BASE_URL
    agent_enabled: bool = False
    timeout: float = 10
    max_input_tokens: int = 8192
    max_output_tokens: int = 256
    max_request_usd: Decimal = Decimal('0.01')
    max_total_usd: Decimal = Decimal('0.02')
    max_calls: int = 5
    max_concurrent: int = 1
    max_retries: int = 0

    def __post_init__(self):
        if type(self.enabled) is not bool or type(self.agent_enabled) is not bool:
            raise AIError('CONFIGURATION_REJECTED')
        if self.model not in MODELS or self.base_url != BASE_URL or self.agent_enabled:
            raise AIError('CONFIGURATION_REJECTED')
        if any(type(v) is not int for v in (self.max_input_tokens, self.max_output_tokens, self.max_calls, self.max_concurrent, self.max_retries)):
            raise AIError('CONFIGURATION_REJECTED')
        if not (0.1 <= self.timeout <= 30 and 2048 <= self.max_input_tokens <= 16384 and 1 <= self.max_output_tokens <= 1024 and 1 <= self.max_calls <= self.max_calls_ceiling and 1 <= self.max_concurrent <= 2 and 0 <= self.max_retries <= 1):
            raise AIError('CONFIGURATION_REJECTED')
        for val,ceiling in ((self.max_request_usd,Decimal('1')),(self.max_total_usd,self.max_total_ceiling)):
            if not isinstance(val, Decimal) or not val.is_finite() or not Decimal('0') < val <= ceiling:
                raise AIError('CONFIGURATION_REJECTED')
        if not isinstance(self.key, str) or len(self.key) > 1024 or any(ord(x) < 33 or ord(x) > 126 for x in self.key):
            raise AIError('CONFIGURATION_REJECTED')

    @classmethod
    def from_env(cls, env=None):
        e = os.environ if env is None else env
        def boolean(name):
            v = e.get(name, 'false').lower()
            if v not in ('true', 'false'): raise ValueError()
            return v == 'true'
        try:
            return cls(key=e.get('DEEPSEEK_API_KEY', ''), enabled=boolean('DEEPSEEK_ENABLED'), agent_enabled=boolean('AGENT_ENABLED'),
                       model=e.get('DEEPSEEK_MODEL', MODELS[0]), base_url=e.get('DEEPSEEK_BASE_URL', BASE_URL),
                       timeout=float(e.get('AI_TIMEOUT_SECONDS', '10')), max_input_tokens=int(e.get('AI_MAX_INPUT_TOKENS', '8192')),
                       max_output_tokens=int(e.get('AI_MAX_OUTPUT_TOKENS', '256')), max_request_usd=Decimal(e.get('AI_MAX_REQUEST_USD', '.01')),
                       max_total_usd=Decimal(e.get('AI_MAX_TOTAL_USD', '.02')), max_calls=int(e.get('AI_MAX_CALLS', '5')),
                       max_concurrent=int(e.get('AI_MAX_CONCURRENT', '1')), max_retries=int(e.get('AI_MAX_RETRIES', '0')))
        except (ValueError, TypeError, InvalidOperation): raise AIError('CONFIGURATION_REJECTED') from None

    def state(self):
        if not self.enabled: return 'DISABLED'
        return 'READY' if self.key else 'NOT_CONFIGURED'

    @property
    def model_id(self):
        return 'ledgerguard-text-flash-v1' if self.model=='deepseek-flash' else 'ledgerguard-text-pro-v1'
