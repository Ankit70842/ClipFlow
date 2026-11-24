import pytest
from backend.database import Database
from backend.workers.queue import Queue
from backend.discovery.engine import DiscoveryEngine
from backend.discovery.permissions import PermissionChange
from backend.pipeline.rights import RightsGate
from backend.providers.models import DiscoveryInterrupted,RateLimited,ProviderError,Page
from backend.providers.synthetic import SyntheticProvider
from backend.discovery.selection import select_candidates
import json


def run(engine,provider='synthetic'):
    engine.discover_now(provider)
    job=engine.queue.claim()
    result=engine.run(job)
    engine.queue.finish(job)
    return result


@pytest.fixture
def engine(tmp_path):
    db=Database(tmp_path/'discovery.db')
    db.migrate()
    queue=Queue(db,clock=lambda:1795564800)
    queue.control('start')
    return DiscoveryEngine(db,queue,media_root=tmp_path/'media',clock=lambda:1795564800)


def test_discovery_is_persistent_idempotent_and_selects_diverse_fixtures(engine):
    result=engine.discover_now('synthetic')
    job=engine.queue.claim()
    assert job['operation']=='discovery'
    engine.run(job)
    engine.queue.finish(job)
    clips=engine.clips(limit=100)
    assert clips['total']==72
    assert all(0<=c['score']<=100 for c in clips['items'])
    selected=engine.candidates()
    assert 1<=len(selected)<=5
    assert len({c['streamer_id'] for c in selected})==len(selected)
    assert all(c['lane']=='synthetic' for c in selected)
    engine.discover_now('synthetic')
    job=engine.queue.claim()
    engine.run(job)
    engine.queue.finish(job)
    assert engine.clips()['total']==72
    assert len(engine.candidates())==len(selected)
    assert engine.status()['providers'][0:1] is not None
    assert DiscoveryEngine(engine.db,engine.queue,media_root=engine.media_root).clips()['total']==72


def test_permission_revocation_immediately_blocks_candidates(engine):
    run(engine)
    task=engine.candidates()[0]
    RightsGate(engine.db).require_commercial_permission(task['clip_id'])
    engine.permissions.update(task['streamer_id'],PermissionChange(status='revoked'))
    assert next(t for t in engine.candidates() if t['id']==task['id'])['status']=='blocked'
    with pytest.raises(PermissionError):
        RightsGate(engine.db).require_commercial_permission(task['clip_id'])
    run(engine)
    assert engine.creators(rights='revoked')['total']==1


def test_pause_stop_and_scheduler_dedupe(engine):
    due=engine.schedule_due()
    assert len(due)==2
    assert len(engine.schedule_due())==0
    assert engine.discover_now('synthetic')[0]['id']==next(j for j in due if j['provider_id']=='synthetic')['id']
    engine.queue.control('pause')
    assert engine.schedule_due()==[]
    assert engine.queue.claim() is None
    engine.queue.control('resume')
    active=engine.queue.claim()
    engine.queue.control('emergency_stop')
    with pytest.raises(DiscoveryInterrupted):
        engine.run(active)
    assert engine.clips()['total']==0


def test_pagination_cursor_recovery_and_rate_limit(engine):
    class FailingPage(SyntheticProvider):
        def clips(self,cursor=None,limit=100):
            if cursor:
                raise RateLimited(120)
            return super().clips(cursor,limit)
    config=engine.config().model_copy(update={'page_size':10})
    engine.configure(config)
    engine.providers['synthetic']=FailingPage(count=25,clock=engine.clock)
    engine.discover_now('synthetic')
    job=engine.queue.claim()
    with pytest.raises(RateLimited):
        engine.run(job)
    engine.queue.finish(job,error='rate limited',retry_after=120)
    assert engine.clips()['total']==10
    assert engine.queue.get(job['id'])['status']=='retry_scheduled'
    assert engine.queue.get(job['id'])['available_at']==engine.queue.clock()+120
    with pytest.raises(ValueError,match='backoff'):
        # A failed attempt still owns its retry; Discover Now cannot create a duplicate.
        engine.configure_provider('synthetic',False)
        engine.configure_provider('synthetic',True)
        engine.discover_now('synthetic')


def test_local_files_need_explicit_rights_and_expiry_blocks(engine):
    root=engine.media_root/'inbox'
    root.mkdir(parents=True)
    file=root/'original.mp4'
    file.write_bytes(b'original synthetic test content')
    file.with_suffix('.mp4.clipflow.json').write_text(json.dumps({'creator':'Original Test Creator','category':'reactions','language':'en','duration':30,'published_at':engine.clock()-3600}))
    engine.configure(engine.config().model_copy(update={'min_score':0}))
    run(engine,'local')
    clip=engine.clips(provider='local')['items'][0]
    assert clip['rights_status']=='unknown' and clip['selection_status']=='rights_blocked'
    assert clip['views'] is None
    engine.permissions.update(clip['streamer_id'],PermissionChange(status='authorized',evidence='Original test asset owned by operator',platforms=['youtube'],commercial_reuse=True,commentary_allowed=True))
    assert select_candidates(engine.db,engine.config(),engine.clock)==1
    assert engine.candidates()[0]['lane']=='real'
    engine.permissions.update(clip['streamer_id'],PermissionChange(status='revoked'))
    assert engine.candidates()[0]['status']=='blocked'
    file.rename(root/'renamed.mp4')
    run(engine,'local')
    assert engine.clips()['total']==1
    (root/'renamed.mp4').unlink()
    run(engine,'local')
    assert engine.clips()['items'][0]['available']==0


def test_canonical_and_metadata_duplicate_aliases_survive_restart(engine):
    from backend.discovery.identity import canonical_url
    from backend.providers.models import Page
    source=SyntheticProvider(count=1,clock=engine.clock).clips().items[0]
    class Aliases(SyntheticProvider):
        def clips(self,cursor=None,limit=100):
            return Page((source,source.model_copy(update={'external_id':'alias','url':source.url+'?utm_source=test'})))
    engine.providers['synthetic']=Aliases()
    result=run(engine)
    assert engine.clips()['total']==1
    assert result['duplicates']==1
    assert canonical_url('https://youtu.be/abc?feature=share')==canonical_url('https://www.youtube.com/shorts/abc?utm_source=x')
    reopened=DiscoveryEngine(engine.db,engine.queue,media_root=engine.media_root,clock=engine.clock,providers=engine.providers)
    assert run(reopened)['discovered']==0


def test_large_dataset_is_bounded_and_selection_obeys_budgets(engine):
    engine.providers['synthetic']=SyntheticProvider(count=3000,clock=engine.clock)
    engine.configure(engine.config().model_copy(update={'storage_budget_mb':0}))
    result=run(engine)
    assert result['pages']==30
    assert engine.clips()['total']==3000
    assert engine.candidates()==[]
    engine.configure(engine.config().model_copy(update={'storage_budget_mb':1024,'daily_limit':4,'per_category':1}))
    assert select_candidates(engine.db,engine.config(),engine.clock)<=4
    candidates=engine.candidates()
    assert len({c['category'] for c in candidates})==len(candidates)


def test_future_platform_restrictions_and_outreach_drafts(engine):
    run(engine)
    unknown=engine.creators(rights='unknown')['items'][0]
    change=PermissionChange(status='authorized',evidence='Explicit test permission',platforms=['instagram'],commercial_reuse=True,commentary_allowed=True)
    engine.permissions.update(unknown['streamer_id'],change)
    select_candidates(engine.db,engine.config(),engine.clock)
    assert not any(c['streamer_id']==unknown['streamer_id'] for c in engine.candidates())
    drafts=engine.permissions.outreach()
    assert drafts and all(not d['sent'] and 'written authorization' in d['draft'] for d in drafts)


def test_expiration_and_processing_history_block_selection(engine):
    from datetime import datetime,timezone
    engine.configure(engine.config().model_copy(update={'daily_limit':0}))
    run(engine)
    creator=engine.creators(rights='authorized')['items'][0]
    engine.permissions.update(creator['streamer_id'],PermissionChange(status='authorized',evidence='Time limited synthetic test permission',platforms=['youtube'],commercial_reuse=True,commentary_allowed=True,expires_at=datetime.fromtimestamp(engine.clock()+60,timezone.utc)))
    clock=engine.clock()
    engine.permissions.clock=lambda:clock+120
    engine.permissions.reconcile()
    assert engine.creators(rights='expired')['total']==1
    # Previously produced clips remain excluded even if daily limits change.
    clip=next(c for c in engine.clips(limit=100)['items'] if c['rights_status']=='authorized')
    job=engine.queue.enqueue('demo_success','previous-production')
    with engine.db.connect() as conn:
        conn.execute('INSERT INTO generated_videos VALUES(?,?,?,?,?,?,?,?,?)',('v',clip['clip_id'],job['id'],'original-hash','media/original-test.mp4','Original test commentary','draft','now','now'))
    engine.configure(engine.config().model_copy(update={'daily_limit':100,'per_creator':10,'per_category':100}))
    select_candidates(engine.db,engine.config(),engine.clock)
    assert not any(t['clip_id']==clip['clip_id'] for t in engine.candidates())
