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


def demo_app(database, origin):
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
    app.state.business_ai.offline_business_reads = True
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
    options = parser.parse_args()
    if not 1024 <= options.port <= 65535:
        parser.error('Choose a port between 1024 and 65535.')
    if not (WORKSPACE / 'frontend/dist/index.html').is_file():
        parser.error('Build the frontend with npm ci and npm run build first. See README.md.')

    import uvicorn

    database = ROOT / 'outputs/live_owner_test_v1/runtime/ledgerguard.db'
    ensure_sample_database(database)
    origin = f'http://127.0.0.1:{options.port}'
    print(f'LedgerGuard demo: {origin}/product-v6/', flush=True)
    uvicorn.run(demo_app(database, origin), host='127.0.0.1', port=options.port, proxy_headers=False)


if __name__ == '__main__':
    main()
