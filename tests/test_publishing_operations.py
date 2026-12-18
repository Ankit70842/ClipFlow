"""Publishing contracts only: isolated DB + existing media + mocked official APIs.
No rendering, generated media, live uploads or production approvals.
"""
import json,sqlite3,time
from pathlib import Path
from datetime import datetime,timezone
from types import SimpleNamespace
import pytest
from backend.database import Database
from backend.workers.queue import Queue
from backend.business.service import Business
from backend.studio.service import Studio
from backend.studio.social import Social,Connect,OfficialError
from backend.studio.transports import publication_tick
from backend.studio.publishing import Profile,Window,save_profile,choose_time
from backend.youtube.service import YouTube

ROOT=Path(__file__).resolve().parents[1]

class Store:
    def __init__(self):self.data={'test-token':'local-unit-token'}
    def read(self,k):return self.data[k]
    def write(self,v):k='ref'+str(len(self.data));self.data[k]=v;return k
    def replace(self,k,v):self.data[k]=v

@pytest.fixture
def env(tmp_path,monkeypatch):
    db=Database(tmp_path/'publishing.db')
    with sqlite3.connect(ROOT/'data/clipflow.db') as source,sqlite3.connect(db.path) as target:source.backup(target)
    db.migrate();q=Queue(db);studio=Studio(db,q,Business(db,q))
    with db.connect() as c:
        c.execute("DELETE FROM social_outbox");c.execute('DELETE FROM social_connections');c.execute("DELETE FROM publishing_profiles WHERE key LIKE 'social:%'")
        c.execute('DELETE FROM publishing_metrics');c.execute("DELETE FROM studio_slots WHERE kind LIKE 'publish_%'")
        c.execute("UPDATE automation_settings SET state='running'")
        c.execute('UPDATE studio_policy SET config_json=?',(json.dumps({'public_enabled':True,'dry_run':False}),))
        r=dict(c.execute('SELECT v.*,a.channel_id,a.manifest_json,a.metadata_json FROM generated_videos v JOIN original_artifacts a ON a.video_id=v.id ORDER BY v.created_at DESC LIMIT 1').fetchone())
    path=ROOT/r['media_path'];assert path.is_file()
    monkeypatch.setattr(studio,'verify',lambda *a,**k:(r,path,json.loads(r['metadata_json'])))
    return studio,r,path

def social_fixture(env,http,platform='instagram',phase='new'):
    studio,video,path=env;cfg={'identity':{'id':'123','username':'curiosityrendered_'},'expected_username':'curiosityrendered_','login_mode':'instagram','graph_version':'v27.0','public_approved':True,'expires_at':time.time()+30*86400,'issued_at':time.time()-2*86400}
    if platform=='facebook':cfg['identity']={'id':'123','name':'Owned Page'}
    with studio.db.connect() as c:
        c.execute("INSERT INTO social_connections VALUES('social-test','curiosity-rendered',?,'123','test-token',?,'identity_verified',0,NULL)",(platform,json.dumps(cfg)))
        data={'file_hash':video['content_hash'],'phase':phase}
        c.execute("INSERT INTO social_outbox VALUES('out','social-test',?,'reel',0,'queued',?,NULL,NULL,0)",(video['id'],json.dumps(data)))
    social=Social(studio,http);social.store=Store();return social

class InstagramHTTP:
    def __init__(self):self.calls=[];self.uploaded=0
    def request(self,method,url,**kw):
        self.calls.append((method,url,kw))
        if url.endswith('/me'):return {'user_id':'123','username':'curiosityrendered_'}
        if url.endswith('/content_publishing_limit'):return {'data':[{'quota_usage':0,'config':{'quota_total':100}}]}
        if method=='POST' and url.endswith('/media'):return {'id':'container','uri':'https://rupload.facebook.com/ig-api-upload/v27.0/container'}
        if 'rupload.facebook.com' in url:self.uploaded=sum(len(c) for c in kw['content']);return {'success':True}
        if method=='GET' and url.endswith('/container'):return {'status_code':'FINISHED'}
        if url.endswith('/media_publish'):return {'id':'posted-test'}
        raise AssertionError((method,url))

def test_instagram_local_file_contract_and_duplicate_protection(env):
    http=InstagramHTTP();social=social_fixture(env,http)
    for _ in range(3):
        with social.db.connect() as c:c.execute("UPDATE social_outbox SET due_at=0 WHERE id='out'")
        publication_tick(social)
    publication_tick(social)
    with social.db.connect() as c:assert c.execute("SELECT status FROM social_outbox WHERE id='out'").fetchone()[0]=='published'
    assert http.uploaded==env[2].stat().st_size
    assert sum(url.endswith('/media_publish') for method,url,kw in http.calls)==1
    assert any(kw.get('data',{}).get('upload_type')=='resumable' for _,_,kw in http.calls)

def test_pinned_instagram_cannot_be_overridden_by_import(env):
    class HTTP:
        def request(self,*a,**k):return {'user_id':'123','username':'wrong_account'}
    social=Social(env[0],HTTP())
    body=Connect(platform='instagram',channel_id='curiosity-rendered',target_id='me',login_mode='instagram',expected_username='wrong_account',token='unit-test-token')
    with pytest.raises(ValueError,match='pinned'):social.verify_identity(body)

def test_actual_destination_mismatch_stops_every_write(env):
    class Wrong(InstagramHTTP):
        def request(self,method,url,**kw):
            self.calls.append((method,url,kw));return {'user_id':'999','username':'wrong_account'}
    http=Wrong();social=social_fixture(env,http);publication_tick(social)
    assert all(method=='GET' for method,_,_ in http.calls)
    with social.db.connect() as c:assert c.execute("SELECT status FROM social_outbox WHERE id='out'").fetchone()[0]=='blocked'

def test_facebook_real_copyright_match_field_blocks_finish(env):
    class HTTP:
        def __init__(self):self.posts=0
        def request(self,method,url,**kw):
            if method=='POST':self.posts+=1;raise AssertionError('No public finish permitted')
            if url.endswith('/me'):return {'id':'123','name':'Owned Page'}
            return {'status':{'video_status':'ready'},'copyright_check_information':{'status':{'status':'complete','matches_found':True},'copyright_matches':[{'content_title':'matched'}]}}
    http=HTTP();social=social_fixture(env,http,'facebook','processing')
    with social.db.connect() as c:
        data=json.loads(c.execute("SELECT data_json FROM social_outbox WHERE id='out'").fetchone()[0]);data['provider_video_id']='remote-video';c.execute("UPDATE social_outbox SET data_json=? WHERE id='out'",(json.dumps(data),))
    publication_tick(social);assert http.posts==0
    with social.db.connect() as c:assert c.execute("SELECT status FROM social_outbox WHERE id='out'").fetchone()[0]=='blocked'

def test_safe_provider_read_retries_stop_after_three(env):
    class HTTP:
        def __init__(self):self.calls=0
        def request(self,*a,**k):self.calls+=1;raise OfficialError(503)
    http=HTTP();social=social_fixture(env,http)
    for _ in range(4):
        with social.db.connect() as c:c.execute("UPDATE social_outbox SET due_at=0 WHERE id='out'")
        publication_tick(social)
    with social.db.connect() as c:assert c.execute("SELECT status FROM social_outbox WHERE id='out'").fetchone()[0]=='blocked'
    assert http.calls==4

def test_valid_instagram_refresh_verifies_owner_before_replacing_token(env):
    class HTTP(InstagramHTTP):
        def request(self,method,url,**kw):
            if url.endswith('/refresh_access_token'):return {'access_token':'renewed-unit-token','expires_in':60*86400}
            return super().request(method,url,**kw)
    social=social_fixture(env,HTTP())
    with social.db.connect() as c:
        cfg=json.loads(c.execute("SELECT config_json FROM social_connections WHERE id='social-test'").fetchone()[0]);cfg.update(expires_at=time.time()+86400,issued_at=time.time()-2*86400);c.execute("UPDATE social_connections SET config_json=? WHERE id='social-test'",(json.dumps(cfg),))
    row,token=social.credentials('social-test');assert token=='renewed-unit-token'
    assert json.loads(row['config_json'])['expires_at']>time.time()+59*86400

def test_audience_schedule_and_remapping_invalidate_only_account_approval(env):
    social=social_fixture(env,InstagramHTTP(),'facebook');now=datetime(2026,11,26,0,0,tzinfo=timezone.utc).timestamp()
    p=Profile(channel_id='curiosity-rendered',audience_windows=[Window(weekday=3,hour=19,score=10)],audience_evidence='Actual owned-account audience report 2026-11-25; timezone India UTC+05:30')
    save_profile(social.db,'social:social-test',p)
    window=choose_time(social.db,'social:social-test',now=now,deadline=now+86400)
    assert 'heatmap' in window['basis'] and now<window['due_at']<now+86400
    with pytest.raises(ValueError):choose_time(social.db,'social:social-test',now=now,deadline=now+1)
    save_profile(social.db,'social:social-test',Profile(channel_id='scene-decoded'))
    with social.db.connect() as c:assert json.loads(c.execute("SELECT config_json FROM social_connections WHERE id='social-test'").fetchone()[0])['public_approved'] is False

def test_youtube_checks_channel_before_any_upload(env,monkeypatch):
    monkeypatch.setenv('CLIPFLOW_OWNER_EMAIL','owner@example.com')
    studio,video,path=env
    with studio.db.connect() as c:
        cid=c.execute('SELECT id FROM youtube_connections LIMIT 1').fetchone()[0]
        c.execute("UPDATE youtube_connections SET status='connected' WHERE id=?",(cid,))  # Isolated fixture; real authorization state is not a test prerequisite.
    class HTTP:
        def request(self,method,url,**kw):
            assert method=='GET'
            if 'userinfo' in url:return 200,{}, {'email':'owner@example.com','email_verified':True}
            return 200,{}, {'items':[{'id':'different-channel'}]}
    y=YouTube(studio.db,studio.queue,studio.business,http=HTTP());monkeypatch.setattr(y,'token',lambda cid:'unit-token');monkeypatch.setattr(y,'guard',lambda u:(path,{}))
    with pytest.raises(PermissionError,match='another YouTube channel'):y._transfer({'connection_id':cid})

def test_public_lock_stops_all_provider_requests(env):
    class HTTP:
        def request(self,*a,**k):raise AssertionError('No provider request is allowed under the lock')
    social=social_fixture(env,HTTP())
    with social.db.connect() as c:c.execute('UPDATE studio_policy SET config_json=?',(json.dumps({'public_enabled':False,'dry_run':True}),))
    publication_tick(social)

def test_pinterest_continuous_refresh_rotates_only_for_the_owned_board(env):
    class HTTP:
        def request(self,method,url,**kw):
            if url.endswith('/oauth/token'):
                assert kw['data']['grant_type']=='refresh_token'
                assert kw['headers']['Authorization'].startswith('Basic ')
                return {'access_token':'new-pin-token','refresh_token':'rotated-pin-refresh','expires_in':30*86400}
            if url.endswith('/user_account'):return {'username':'owner'}
            return {'id':'123','owner':{'username':'owner'}}
    social=social_fixture(env,HTTP(),'pinterest');ref=social.store.write(json.dumps({'client_id':'app','client_secret':'secret','refresh_token':'previous-refresh'}))
    with social.db.connect() as c:
        cfg=json.loads(c.execute("SELECT config_json FROM social_connections WHERE id='social-test'").fetchone()[0]);cfg.update(identity={'username':'owner','board_id':'123'},oauth_ref=ref,expires_at=time.time()+86400);c.execute("UPDATE social_connections SET config_json=? WHERE id='social-test'",(json.dumps(cfg),))
    _,token=social.credentials('social-test')
    assert token=='new-pin-token' and json.loads(social.store.read(ref))['refresh_token']=='rotated-pin-refresh'

def test_youtube_observed_metrics_do_not_invent_revenue(env,monkeypatch):
    from backend.youtube.insights import collect
    studio,_,_=env
    with studio.db.connect() as c:conn=dict(c.execute('SELECT * FROM youtube_connections LIMIT 1').fetchone())
    class Y:
        db=studio.db
        def clock(self):return time.time()
        def connection(self,cid):return conn|{'scopes_json':'[]'}
        def resolve(self,*a):pass
        def api(self,cid,method,url,operation,**kw):
            if operation=='analytics.reports':return 200,{}, {'columnHeaders':[{'name':'video'},{'name':'views'},{'name':'averageViewPercentage'}],'rows':[['observed-id',12,74.5]]}
            if operation=='videos.list':return 200,{}, {'items':[{'id':'observed-id','snippet':{'channelId':conn['channel_id'],'publishedAt':'2026-11-25T12:00:00Z','title':'Existing video'},'statistics':{'viewCount':'12','likeCount':'2'}}]}
            return 200,{}, {'columnHeaders':[],'rows':[]}
    collect(Y(),conn['id'])
    with studio.db.connect() as c:m=json.loads(c.execute("SELECT data_json FROM publishing_metrics WHERE external_id='observed-id'").fetchone()[0])
    assert m['views']==12 and m['average_percentage_viewed']==74.5
    assert m['estimated_revenue'] is None and m['campaign_qualifying_views'] is None

def test_pausing_does_not_discard_prepared_publication(env):
    class HTTP:
        def request(self,*a,**k):raise AssertionError('Paused worker must not call a provider')
    social=social_fixture(env,HTTP())
    with social.db.connect() as c:c.execute("UPDATE automation_settings SET state='paused'")
    publication_tick(social)
    with social.db.connect() as c:assert c.execute("SELECT status FROM social_outbox WHERE id='out'").fetchone()[0]=='queued'

def test_publishing_lane_keeps_running_during_slow_processing():
    import asyncio
    from backend.workers.runner import periodic_service
    async def check():
        stop=asyncio.Event();seen=[]
        async def processing():await asyncio.to_thread(time.sleep,.12)
        async def finish():await processing();stop.set()
        await asyncio.gather(periodic_service(stop,lambda:seen.append(1),.01),finish())
        assert len(seen)>=3
    asyncio.run(check())

def test_initial_social_activation_requires_explicit_owner_ack(env):
    from backend.studio.transports import approve
    social=social_fixture(env,InstagramHTTP())
    with social.db.connect() as c:c.execute('UPDATE studio_policy SET config_json=?',(json.dumps({'public_enabled':False,'dry_run':True}),))
    with pytest.raises(ValueError,match='Explicit'):approve(social,'social-test','Substantive local configuration review evidence','not-approved',True,env[1]['id'])
    assert social.studio.governor.policy().public_enabled is False

def test_existing_facebook_audio_blocker_is_reported_without_changing_media(env):
    from backend.studio.publishing import facebook_reel_audio
    path=env[2];before=path.stat()
    with pytest.raises(ValueError,match='48 kHz stereo'):facebook_reel_audio(path)
    after=path.stat();assert (before.st_size,before.st_mtime_ns)==(after.st_size,after.st_mtime_ns)
