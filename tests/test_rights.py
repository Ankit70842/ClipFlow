import pytest
from backend.database import Database
from backend.pipeline.rights import RightsGate
from backend.workers.queue import timestamp


def test_rights_gate_requires_documented_matching_permission(tmp_path):
    db=Database(tmp_path/'rights.db')
    db.migrate()
    gate=RightsGate(db)
    with pytest.raises(PermissionError):
        gate.require_commercial_permission('missing')
    now=timestamp()
    with db.connect() as conn:
        conn.execute('INSERT INTO streamers VALUES(?,?,?,?,?,?)',('s','synthetic','s','Original test',now,now))
        conn.execute('INSERT INTO content_permissions VALUES(?,?,?,?,?,?,?,?,?)',('p','s','Original synthetic test authorization',0,1,None,None,now,now))
        conn.execute('INSERT INTO source_clips VALUES(?,?,?,?,?,?,?,?,?,?,?)',('c','s','p','synthetic','c','Test',None,None,1,now,now))
    with pytest.raises(PermissionError):
        gate.require_commercial_permission('c')
    with db.connect() as conn:
        conn.execute('UPDATE content_permissions SET commercial_reuse=1')
    gate.require_commercial_permission('c')
    with pytest.raises(PermissionError,match='disabled'):
        gate.require_publishable('any')
    with db.connect() as conn:
        conn.execute("UPDATE content_permissions SET expires_at='2000-01-01T00:00:00+00:00'")
    with pytest.raises(PermissionError,match='expired'):
        gate.require_commercial_permission('c')


def test_mismatched_streamer_permission_and_revocation_are_rejected(tmp_path):
    db=Database(tmp_path/'rights.db')
    db.migrate()
    now=timestamp()
    with db.connect() as conn:
        for sid in ('a','b'):
            conn.execute('INSERT INTO streamers VALUES(?,?,?,?,?,?)',(sid,'test',sid,sid,now,now))
        conn.execute('INSERT INTO content_permissions VALUES(?,?,?,?,?,?,?,?,?)',('p','a','Documented test evidence',1,1,None,None,now,now))
        conn.execute('INSERT INTO source_clips VALUES(?,?,?,?,?,?,?,?,?,?,?)',('c','b','p','test','c','Test',None,None,0,now,now))
    with pytest.raises(PermissionError):
        RightsGate(db).require_commercial_permission('c')
    with db.connect() as conn:
        conn.execute("UPDATE source_clips SET streamer_id='a'")
        conn.execute('UPDATE content_permissions SET revoked_at=?',(now,))
    with pytest.raises(PermissionError):
        RightsGate(db).require_commercial_permission('c')
