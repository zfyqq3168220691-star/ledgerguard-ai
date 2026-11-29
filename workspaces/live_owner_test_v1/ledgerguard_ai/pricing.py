from datetime import date
from decimal import Decimal
from .contracts import AIError

VERSION = 'deepseek-official-2026-11-20-peak-ceiling-v1'
VERIFIED = date(2026, 11, 20)
VALID_UNTIL = date(2026, 12, 21)
SOURCE = 'https://api-docs.deepseek.com/quick_start/pricing/'
# USD / million tokens; high-peak ceiling, not a final invoice.
RATES = {'deepseek-flash': ('0.30', '1.20', '0.006'), 'deepseek-v4-pro': ('1.32', '3.96', '0.044')}

def fresh(today=None): return VERIFIED <= (today or date.today()) <= VALID_UNTIL

def cost(model, inp, out, cached=None):
    a, b, c = map(Decimal, RATES[model]); hit = 0 if cached is None else cached
    return (a * (inp-hit) + b * out + c * hit) / Decimal(1000000)

def check_fresh(today=None):
    if not fresh(today): raise AIError('PRICE_REVIEW_REQUIRED')
