import pytest
from pydantic import ValidationError
from backend.studio.cinematic import example
from backend.studio.models import OriginalSpec
from backend.studio.service import Studio
from backend.database import Database
from backend.workers.queue import Queue
from backend.business.service import Business


def test_fiction_does_not_bypass_factual_or_campaign_rights_gates(tmp_path):
    preset=example();spec=OriginalSpec.model_validate(preset)
    for change in [{'content_type':'factual'},{'visual':'motion_graphics'},{'script':'An invented factual claim ' * 10},
                   {'disclosure':'AI animation'},{'footage':'campaigns/cnpl/source.mp4','footage_evidence':'Previously downloaded campaign content'}]:
        with pytest.raises(ValidationError):OriginalSpec.model_validate(preset|change)
    db=Database(tmp_path/'cinematic.db');db.migrate();q=Queue(db);studio=Studio(db,q,Business(db,q))
    result=studio.queue_original(spec)
    assert studio.queue_original(spec)['duplicate']
    assert studio.research(spec)[0]['type']=='authored_fiction'
    assert not result['public_enabled'] and studio.governor.policy().dry_run
    with db.connect() as c:assert c.execute('SELECT sum(paise) FROM studio_spend').fetchone()[0]==0


def test_plain_factual_spec_still_requires_independent_sources():
    with pytest.raises(ValidationError,match='two facts and two sources'):
        OriginalSpec(topic='A factual astronomy video',research_evidence='Reviewed evidence is required before rendering')


def test_captions_never_overlap_at_the_same_position(tmp_path):
    from backend.studio.cinematic import captions
    segments=[{'words':[{'word':word,'start':i*.2,'end':(i+1)*.2} for i,word in enumerate('one two three four five six seven eight'.split())]}]
    cues=captions(segments,tmp_path/'captions.ass',2)
    assert cues[0]['end']<=cues[1]['start']
    assert all(c['start']<c['end']<=2 for c in cues)
