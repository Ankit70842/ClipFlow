"""SQLite connections and atomic, forward-only SQL migrations."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            yield conn
        finally:
            conn.close()

    def migrate(self):
        with self.connect() as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
            for file in sorted((Path(__file__).parent / 'migrations').glob('*.sql')):
                version = int(file.stem.split('_')[0])
                # executescript commits before execution, so the entire migration owns its transaction.
                if not conn.execute('SELECT 1 FROM schema_migrations WHERE version=?', (version,)).fetchone():
                    try:
                        conn.executescript('BEGIN IMMEDIATE;\n' + file.read_text() + f'\nINSERT INTO schema_migrations(version) VALUES ({version});\nCOMMIT;')
                    except Exception:
                        if conn.in_transaction:
                            conn.rollback()
                        raise
