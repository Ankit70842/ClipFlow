import json
import pytest
from backend.generation.campaigns import Campaign
from backend.generation.media import choose_highlight,MediaError
from backend.generation.captions import write_captions
from backend.generation.pipeline import Pipeline
from backend.database import Database
from backend.workers.queue import Queue


def test_campaign_no_commentary_and_authorized_assets(tmp_path):
    with pytest.raises(ValueError):
        Campaign(name='Invalid',commentary=False,narration=True)
    with pytest.raises(ValueError):
        Campaign(name='Invalid',music='outside.mp3')
    with pytest.raises(ValueError):
        Campaign(name='Invalid',facecam=(.9,.9,.5,.5))
    assert Campaign(name='Sponsored clean clip',commentary=False).commentary is False


def test_highlights_skip_short_clips_and_favor_reactions():
    campaign=Campaign(name='test',max_duration=25)
    assert choose_highlight(23,campaign,[],[],[])[0:2]==(0,23)
    start,duration,reason=choose_highlight(100,campaign,[(70,3),(71,3),(72,3)], [71,72],[{'start':70,'text':'Wow, unbelievable!'}])
    assert start<=70<start+duration and duration==25 and reason['score']>0
    with pytest.raises(MediaError):
        choose_highlight(10,campaign,[],[],[])


def test_caption_timing_and_injection_safe_text(tmp_path):
    path,cues=write_captions([{'start':0,'end':2,'text':'Hi','words':[{'start':0,'end':1,'word':r'{\pos(0,0)}Hello'}]}],Campaign(name='test',commentary=False),25,tmp_path)
    text=path.read_text()
    assert r'\pos(' not in text and r'\t(0,100' in text
    assert cues[0]['start']==0 and cues[0]['end']==1


def test_migration_allows_commentary_free_outputs_and_no_auto_campaign(tmp_path):
    db=Database(tmp_path/'generation.db');db.migrate()
    queue=Queue(db);queue.control('start')
    assert Pipeline(db,queue).schedule()==0
    with db.connect() as conn:
        assert conn.execute('PRAGMA foreign_key_check').fetchall()==[]
        schema=conn.execute("SELECT sql FROM sqlite_master WHERE name='generated_videos'").fetchone()[0]
        assert 'length(trim(commentary_text))' not in schema


def test_commercial_permission_without_commentary_for_clean_campaign(tmp_path):
    from backend.pipeline.rights import RightsGate
    from backend.discovery.permissions import rights_eligible
    import time
    db=Database(tmp_path/'clean.db');db.migrate()
    with db.connect() as conn:
        conn.execute("INSERT INTO streamers VALUES('s','local','s','Original','now','now')")
        conn.execute("INSERT INTO content_permissions VALUES('p','s','Written commercial permission; commentary prohibited',1,0,NULL,NULL,'now','now')")
        conn.execute("INSERT INTO source_clips VALUES('c','s','p','local','c','Original',NULL,NULL,0,'now','now')")
        conn.execute("INSERT INTO creator_rights VALUES('s','p','authorized','[\"youtube\"]','','','now')")
        conn.execute('INSERT INTO campaigns VALUES(?,?,?,?,?,?)',('clean','Clean',Campaign(name='Clean',commentary=False).model_dump_json(),1,'now','now'))
        assert rights_eligible(conn,'s',time.time())
    RightsGate(db).require_commercial_permission('c',commentary_required=False)
    with pytest.raises(PermissionError):
        RightsGate(db).require_commercial_permission('c',commentary_required=True)
