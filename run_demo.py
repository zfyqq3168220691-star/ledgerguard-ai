"""Run a local LedgerGuard instance backed by a fresh synthetic dataset."""

import argparse
import os
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT / 'workspaces' / 'live_owner_test_v1'
sys.path.insert(0, str(WORKSPACE))


def demo_app(database, origin, live_config=None):
    from app.main import create_app
    from rag.index import Index, ROLES, approved, chunks

    class LocalKnowledgeIndex(Index):
        def rows(self, role, version=None):
            if role not in ROLES:
                raise ValueError('ROLE_REJECTED')
            documents = approved(self.source_root)[1]
            return [(chunk, b'') for document, source in documents
                    if role in document['applicable_role'] and (version is None or version == document['version'])
                    for chunk in chunks(document, source)]

    app = create_app(database, origin)
    app.state.demo_role_login_enabled = True
    from app.demo_role_tasks import ensure
    from business_ai.orchestrator import Orchestrator, BusinessMock
    from ledgerguard_ai.service import AIService
    from ledgerguard_ai.ledger import Ledger
    from dataclasses import replace
    from decimal import Decimal

    ensure(database)
    assistant = Orchestrator(database, database.with_name('chat.db'), testing=True)
    if live_config is not None:
        assistant.provider = AIService(live_config, Ledger(ROOT / 'outputs/live_owner_test_v1/model_calls/runtime/public-live.db'), mode='LIVE', authorized=True)
        assistant.testing = False
        assistant.budget_guard = lambda: None  # AIService enforces the explicit provider budgets.
    else:
        # Stable local fixture: no external transport and no inherited owner credentials.
        assistant.provider = AIService(replace(assistant.provider.config,max_calls=100,max_total_usd=Decimal('1')), Ledger(ROOT / 'outputs/live_owner_test_v1/model_calls/qa/public-mock.db'),mode='MOCK',transport=BusinessMock())
    assistant.offline_business_reads = False
    assistant.static.provider = assistant.provider
    app.state.business_ai = assistant
    app.state.rag_engine = assistant.static
    app.state.rag_engine.index = LocalKnowledgeIndex()
    return app


def ensure_sample_database(database):
    if database.is_file():
        return

    from seed_demo import seed

    database.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='seed-', dir=database.parent) as temporary:
        seeded = Path(temporary) / 'business.db'
        seed(seeded, date(2026, 11, 19))
        try:
            os.link(seeded, database)
        except FileExistsError:
            # Another launcher finished generating the same demo while we were seeding.
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=50916)
    parser.add_argument('--agent-provider', choices=('mock','deepseek'), default='mock',help='Use local Mock responses, or explicitly connect with your own DEEPSEEK_API_KEY.')
    options = parser.parse_args()
    if not 1024 <= options.port <= 65535:
        parser.error('Choose a port between 1024 and 65535.')
    if not (WORKSPACE / 'frontend/dist/index.html').is_file():
        parser.error('Build the frontend with npm ci and npm run build first. See README.md.')

    live_config = None
    if options.agent_provider == 'deepseek':
        if not os.environ.get('DEEPSEEK_API_KEY'):
            parser.error('Set your own DEEPSEEK_API_KEY in the environment before selecting deepseek.')
        from ledgerguard_ai.config import Config
        live_config = Config.from_env({**os.environ,'DEEPSEEK_ENABLED':'true','AGENT_ENABLED':'false','AI_MAX_INPUT_TOKENS':'16384','AI_MAX_OUTPUT_TOKENS':'1024','AI_TIMEOUT_SECONDS':os.environ.get('AI_TIMEOUT_SECONDS','30'),'AI_MAX_CALLS':os.environ.get('AI_MAX_CALLS','100'),'AI_MAX_TOTAL_USD':os.environ.get('AI_MAX_TOTAL_USD','1')})
    import uvicorn

    database = ROOT / 'outputs/live_owner_test_v1/runtime/ledgerguard.db'
    ensure_sample_database(database)
    origin = f'http://127.0.0.1:{options.port}'
    print(f'LedgerGuard demo: {origin}/product-v6/', flush=True)
    print(f'Agent provider: {options.agent_provider}', flush=True)
    uvicorn.run(demo_app(database, origin, live_config), host='127.0.0.1', port=options.port, proxy_headers=False)


if __name__ == '__main__':
    main()
