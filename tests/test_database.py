from backend.database import Database


def test_initialization_is_repeatable_and_persistent(tmp_path):
    path = tmp_path / 'test.db'
    db = Database(path)
    db.migrate()
    db.migrate()
    with db.connect() as conn:
        assert conn.execute('SELECT version FROM schema_migrations').fetchall()[0][0] == 1
        assert conn.execute('SELECT state FROM automation_settings').fetchone()[0] == 'idle'
    reopened = Database(path)
    reopened.migrate()
    with reopened.connect() as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
