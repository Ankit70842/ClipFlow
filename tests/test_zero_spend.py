import pytest
from backend.database import Database
from backend.studio.policy import Governor,Policy

def test_zero_cap_blocks_even_documented_paid_requests_and_accepts_free_local_work(tmp_path):
    db=Database(tmp_path/'zero.db');db.migrate();g=Governor(db)
    assert Policy().monthly_cap_paise==0
    with db.connect() as c:c.execute('UPDATE studio_policy SET config_json=?',(Policy().model_dump_json(),))
    g.spend('free-local',0,'Existing local models')
    with pytest.raises(ValueError,match='cap would be exceeded'):
        g.spend('paid',1,'Previously approved purchase evidence is not permission under the new zero cap.')
    with db.connect() as c:assert c.execute('SELECT sum(paise) FROM studio_spend').fetchone()[0]==0
    assert g.policy().dry_run and not g.policy().public_enabled
