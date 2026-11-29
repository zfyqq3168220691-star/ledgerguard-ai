"""Append-only request identity and durable conservative budget reservations."""
import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from .contracts import AIError

def now(): return datetime.now(timezone.utc).isoformat()

class Ledger:
    def __init__(self, path):
        self.path = Path(path).resolve()
        # A ledger can never be opened over any existing business / history DB.
        root = Path(__file__).resolve().parents[3]
        allowed = (root/'outputs/live_owner_test_v1/model_calls').resolve()
        if not self.path.is_relative_to(allowed) or self.path.suffix != '.db': raise AIError('LEDGER_PATH_REJECTED')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            existing = {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if existing - {'ai_requests'}: raise AIError('LEDGER_SCHEMA_REJECTED')
            db.execute('''CREATE TABLE IF NOT EXISTS ai_requests (
              request_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, model_id TEXT NOT NULL, mode TEXT NOT NULL,
              status TEXT NOT NULL, latency_ms INTEGER, input_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER,
              cached_input_tokens INTEGER, usage_source TEXT, estimated_usd TEXT, reserved_usd TEXT NOT NULL,
              charged_budget_usd TEXT NOT NULL, error_code TEXT, retry_count INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
              price_version TEXT NOT NULL, ended_at TEXT)''')

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5); db.row_factory = sqlite3.Row
        return db

    def begin(self, request_id, mode, reserve, config, price_version):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute("SELECT status, charged_budget_usd, reserved_usd FROM ai_requests WHERE mode=? AND status!='BLOCKED'", (mode,)).fetchall()
            if sum(x['status']=='RUNNING' for x in rows) >= config.max_concurrent: raise AIError('CONCURRENCY_LIMIT')
            if len(rows) >= config.max_calls: raise AIError('CALL_LIMIT')
            used = sum((Decimal(x['reserved_usd'] if x['status']=='RUNNING' else x['charged_budget_usd']) for x in rows), Decimal('0'))
            if used+reserve > config.max_total_usd: raise AIError('BUDGET_EXCEEDED')
            db.execute('INSERT INTO ai_requests (request_id,created_at,model_id,mode,status,reserved_usd,charged_budget_usd,price_version) VALUES (?,?,?,?,?,?,?,?)',
                       (request_id, now(), config.model_id, mode, 'RUNNING', str(reserve), '0', price_version))

    def blocked(self, request_id, mode, error, latency, price_version, model_id):
        with self.connect() as db:
            db.execute('''INSERT INTO ai_requests (request_id,created_at,model_id,mode,status,latency_ms,reserved_usd,charged_budget_usd,error_code,price_version,ended_at)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                       (request_id,now(),model_id,mode,'BLOCKED',latency,'0','0',error,price_version,now()))

    def finish(self, request_id, *, status, latency, usage, estimated, spent, error, retries, attempts):
        with self.connect() as db:
            count = db.execute('''UPDATE ai_requests SET status=?,latency_ms=?,input_tokens=?,output_tokens=?,total_tokens=?,
                cached_input_tokens=?,usage_source=?,estimated_usd=?,charged_budget_usd=?,error_code=?,retry_count=?,attempts=?,ended_at=?
                WHERE request_id=? AND status='RUNNING' ''',
                (status, latency, usage.input_tokens if usage else None, usage.output_tokens if usage else None, usage.total_tokens if usage else None,
                 usage.cached_input_tokens if usage else None, usage.source if usage else None, str(estimated) if estimated is not None else None,
                 str(spent), error, retries, attempts, now(), request_id)).rowcount
            if count != 1: raise AIError('LEDGER_FINALIZATION_REJECTED')

    def rows(self, mode=None):
        with self.connect() as db:
            return [dict(x) for x in db.execute('SELECT * FROM ai_requests'+(' WHERE mode=?' if mode else '')+' ORDER BY created_at', (mode,) if mode else ())]

    def stats(self, mode='LIVE'):
        rows=self.rows(mode); done=[x for x in rows if x['status']!='RUNNING']; known=[x for x in done if x['total_tokens'] is not None]
        submitted=[x for x in rows if x['status']!='BLOCKED']; timed=[x for x in done if x['status']!='BLOCKED']
        return {'mode':mode, 'calls':len(submitted),'blocked_requests':len(rows)-len(submitted),'attempts':sum(x['attempts'] for x in rows), 'success':sum(x['status']=='SUCCESS' for x in rows),
                'failure':sum(x['status']=='FAILED' for x in rows), 'in_flight':len(rows)-len(done),
                'average_latency_ms':sum(x['latency_ms'] for x in timed)/len(timed) if timed else None,
                'known_total_tokens':sum(x['total_tokens'] for x in known) if known else None,
                'unknown_usage_requests':sum(x['attempts']>0 and x['total_tokens'] is None for x in rows),
                'unknown_usage_attempts':sum(max(0,x['attempts']-(1 if x['total_tokens'] is not None else 0)) for x in rows),
                'estimated_peak_ceiling_usd':str(sum((Decimal(x['estimated_usd']) for x in done if x['estimated_usd'] is not None),Decimal('0'))) if any(x['estimated_usd'] is not None for x in done) else None,
                'budget_committed_usd':str(sum((Decimal(x['reserved_usd'] if x['status']=='RUNNING' else x['charged_budget_usd']) for x in rows),Decimal('0'))),
                'errors':{k:sum(x['error_code']==k for x in rows) for k in sorted({x['error_code'] for x in rows if x['error_code']})},
                'invoice':'NOT_VERIFIED', 'usage_scope':'MOCK_SYNTHETIC' if mode=='MOCK' else 'PROVIDER_REPORTED_WHEN_AVAILABLE'}
