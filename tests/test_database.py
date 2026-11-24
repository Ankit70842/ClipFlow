from backend.database import Database
from pathlib import Path
import sqlite3
import pytest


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


def test_duplicate_and_foreign_key_constraints_are_enforced(tmp_path):
    db=Database(tmp_path/'constraints.db')
    db.migrate()
    with db.connect() as conn:
        conn.execute("INSERT INTO streamers VALUES('s','test','creator','Creator','now','now')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO streamers VALUES('s2','test','creator','Duplicate','now','now')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE automation_settings SET publishing_enabled=1")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO content_permissions VALUES('p','missing','Evidence',1,1,NULL,NULL,'now','now')")


def test_failed_migration_rolls_back_all_ddl_and_version(tmp_path,monkeypatch):
    db=Database(tmp_path/'migration.db')
    db.migrate()
    broken=tmp_path/'002_broken.sql'
    broken.write_text('CREATE TABLE partial_change(id TEXT); THIS IS NOT SQL;')
    original=Path.glob
    def migrations(path,pattern,*args,**kwargs):
        if path.name=='migrations' and pattern=='*.sql':
            return iter([*original(path,pattern),broken])
        return original(path,pattern,*args,**kwargs)
    monkeypatch.setattr(Path,'glob',migrations)
    with pytest.raises(sqlite3.OperationalError):
        db.migrate()
    with db.connect() as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='partial_change'").fetchall()==[]
        assert conn.execute('SELECT version FROM schema_migrations').fetchall()[0][0]==1
