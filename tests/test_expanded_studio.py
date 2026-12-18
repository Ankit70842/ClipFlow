import json
from pathlib import Path
import pytest
from backend.database import Database
from backend.workers.queue import Queue
from backend.business.service import Business
from backend.studio.service import Studio
from backend.studio.policy import Governor,Policy
from backend.studio.models import OriginalSpec
from backend.studio.research import research_source,feed_leads,check_script
from backend.studio.social import Social,Connect
from backend.youtube.service import YouTube


@pytest.fixture
def studio(tmp_path):
    db=Database(tmp_path/'expanded.db');db.migrate();q=Queue(db)
    return Studio(db,q,Business(db,q))


def test_global_slots_and_budget_are_persistent_and_fail_closed(studio):
    g=studio.governor
    g.reserve('one');g.reserve('one');g.reserve('two')
    with pytest.raises(ValueError,match='two-Short'): Governor(studio.db).reserve('third')
    with pytest.raises(ValueError,match='approval'): g.spend('paid',1)
    g.spend('approved',49900,'User explicitly approved this software purchase')
    g.spend('approved',49900,'Same purchase retry')
    with pytest.raises(ValueError,match='cap'): g.spend('overflow',101,'User explicitly approved this software purchase')
    with pytest.raises(ValueError): g.save(Policy(public_enabled=True))
    with pytest.raises(ValueError): g.save(Policy(personal_email='wrong@example.com'))


def test_owner_account_configuration_is_read_from_environment(studio,monkeypatch):
    monkeypatch.setenv('CLIPFLOW_OWNER_EMAIL','Owner@Example.com')
    policy=Policy()
    assert policy.personal_email=='owner@example.com'
    assert studio.governor.save(policy)['personal_email']=='owner@example.com'


def test_owner_only_google_workflows_require_account_configuration(monkeypatch):
    from backend.studio.policy import require_owner_email
    monkeypatch.delenv('CLIPFLOW_OWNER_EMAIL',raising=False)
    with pytest.raises(ValueError,match='CLIPFLOW_OWNER_EMAIL'):
        require_owner_email()


def test_research_does_not_confuse_leads_or_excerpts_with_proof():
    data=b'<html><script>fake verified evidence here</script><p>Frame rate counts pictures shown each second.</p></html>'
    fetch=lambda *a,**k:data
    assert research_source('https://ffmpeg.org/','Frame rate counts pictures shown each second.',fetch)['source_hash']
    with pytest.raises(ValueError): research_source('https://ffmpeg.org/','fake verified evidence here',fetch)
    with pytest.raises(ValueError): check_script('There are 999 frames.',[{'claim':'24 frames','sources':[0,1]}])
    xml=b'<rss><channel><item><title>New movie release</title><link>https://example.com/movie</link></item></channel></rss>'
    leads=feed_leads('India trends',['movie'],lambda *a,**k:xml)
    assert leads[0]['state']=='research_required'
    with pytest.raises(ValueError): feed_leads('India trends',fetch=lambda *a,**k:b'<!DOCTYPE rss><rss/>')


def test_campaign_assets_cannot_be_relabelled_as_original():
    spec=json.loads(Path('backend/studio/frame-rate-example.json').read_text())
    spec.update(footage='campaigns/cnpl/unbelievable-defense-source.mp4',footage_evidence='Campaign asset may be used only in its campaign')
    with pytest.raises(ValueError,match='cannot be relabelled'): OriginalSpec.model_validate(spec)


def test_original_queue_deduplicates_and_is_recovered_in_production(studio,monkeypatch):
    spec=OriginalSpec.model_validate_json(Path('backend/studio/frame-rate-example.json').read_text())
    monkeypatch.setattr(studio,'research',lambda s:[{'url':'official','source_hash':'verified'}])
    result=studio.queue_original(spec);assert studio.queue_original(spec)['duplicate']
    from backend.production import initialize
    initialize(studio.db);assert studio.queue.get(result['job_id'])['status']=='pending'
    studio.queue.control('start');job=studio.queue.claim();assert job['id']==result['job_id']
    studio.queue.control('emergency_stop')
    with pytest.raises(Exception,match='stopped'): studio.run(job)
    assert studio.queue.claim() is None


def test_unconnected_socials_never_claim_live_publication(studio):
    social=Social(studio)
    status=social.status();assert not status['connections'] and not status['public_enabled']
    assert all(not p['live_publishing_tested'] for p in status['catalog'])
    with pytest.raises(ValueError): social.prepare('missing','not-a-video','video')


def test_wrong_meta_target_is_rejected_before_saving_secret(studio):
    class HTTP:
        def request(self,*a,**k): return {'id':'different','name':'Not yours'}
    social=Social(studio,HTTP())
    with pytest.raises(ValueError,match='different account'):
        social.connect(Connect(platform='facebook',target_id='123',token='test-fake-token-only'))
    assert not social.status()['connections']


def test_staged_oauth_does_not_disconnect_or_overwrite_current_credentials(studio):
    from tests.test_youtube import FakeHTTP,CLIENT,connect
    y=YouTube(studio.db,studio.queue,studio.business,http=FakeHTTP());y.import_client(CLIENT);connect(y,y.http)
    before=y.status()['connections'][0]
    replacement={'installed':dict(CLIENT['installed'],client_id='replacement.apps.googleusercontent.com',project_id='personal-project')}
    result=y.import_client(replacement)
    assert result['staged'] and y.status()['connections'][0]['status']=='connected'
    with studio.db.connect() as c:
        old=c.execute('SELECT token_ref,app_ref FROM youtube_connections').fetchone()
        active=c.execute('SELECT project_id FROM youtube_app').fetchone()[0]
    assert y.store.read(old['token_ref']) and active==CLIENT['installed']['project_id']
    assert y.status()['pending_app']['project_id']=='personal-project'


def test_game_deferrals_do_not_exhaust_retry_attempts(studio):
    studio.queue.control('start');job=studio.queue.enqueue('demo_success','gaming-deferral')
    active=studio.queue.claim();assert active['attempts']==1
    studio.queue.defer_heavy(active['id'],'Gaming detected; heavy processing deferred')
    saved=studio.queue.get(job['id'])
    assert saved['status']=='retry_scheduled' and saved['attempts']==0 and studio.queue.claim() is None


def test_official_problem_signals_have_no_invented_income_and_are_cached(studio):
    from backend.studio.opportunities import discover
    calls=[]
    def fetch(*a,**k):
        calls.append(a[0]);return json.dumps({'quota_remaining':100,'backoff':60,'items':[{'title':'Windows utility for converting files','tags':['windows'],'score':4,'answer_count':0,'link':'https://superuser.com/questions/123/test'}]}).encode()
    assert discover(studio,fetch)['observed_proposals']==1
    assert discover(studio,fetch)['cached'] and len(calls)==1
    idea=studio.status()['ideas'][0]
    assert idea['actual_earnings_paise'] is None and not idea['ranking']['earnings_known']


def test_college_or_other_oauth_identity_cannot_replace_configured_owner(studio,monkeypatch):
    from tests.test_youtube import FakeHTTP,CLIENT,connect
    from urllib.parse import parse_qs,urlsplit
    from backend.youtube.service import SCOPES
    monkeypatch.setenv('CLIPFLOW_OWNER_EMAIL','owner@example.com')
    y=YouTube(studio.db,studio.queue,studio.business,http=FakeHTTP());y.import_client(CLIENT);connect(y,y.http)
    with studio.db.connect() as c:
        before=c.execute('SELECT token_ref FROM youtube_connections').fetchone()[0]
        c.execute('UPDATE production_settings SET enabled=1')
    url=y.start_oauth()['authorization_url'];state=parse_qs(urlsplit(url).query)['state'][0]
    y.http.responses.extend([(200,{}, {'access_token':'new-dummy','refresh_token':'new-dummy-refresh','expires_in':3600,'scope':' '.join(SCOPES+['openid','email'])}),
        (200,{}, {'email':'college@example.edu','email_verified':True})])
    with pytest.raises(ValueError,match='Only the verified CLIPFLOW_OWNER_EMAIL'):y.callback(state,'dummy-code')
    with studio.db.connect() as c:assert c.execute('SELECT token_ref FROM youtube_connections').fetchone()[0]==before


def transport_fixture(studio,tmp_path,monkeypatch,responses):
    from tests.test_youtube import FakeHTTP,upload_fixture
    y=YouTube(studio.db,studio.queue,studio.business,http=FakeHTTP())
    from tests.test_youtube import CLIENT
    y.import_client(CLIENT);_,_,path=upload_fixture(y,y.http,tmp_path,monkeypatch)
    data={'file_hash':'test-fixture','phase':'new','public_media_url':'https://example.com/owned.mp4'}
    with studio.db.connect() as c:
        c.execute('UPDATE studio_policy SET config_json=?',(json.dumps({'public_enabled':True,'dry_run':False}),))
        c.execute("INSERT INTO social_connections VALUES('sc','scene-decoded','instagram','123','opaque-test-ref',?,'identity_verified',0,NULL)",(json.dumps({'public_approved':True,'graph_version':'v27.0'}),))
        c.execute("INSERT INTO social_outbox VALUES('out','sc','video','reel',0,'queued',?,NULL,NULL,0)",(json.dumps(data),))
    class HTTP:
        def __init__(self):self.calls=[]
        def request(self,*a,**k):
            if a[0]=='GET' and a[1].endswith('/content_publishing_limit'):
                return {'data':[{'quota_usage':0,'config':{'quota_total':100}}]}
            self.calls.append((a,k));v=responses.pop(0)
            if isinstance(v,Exception):raise v
            return v
    http=HTTP();social=Social(studio,http);monkeypatch.setattr(social.store,'read',lambda ref:'unit-test-token-only')
    def credentials(cid):
        with studio.db.connect() as c:return c.execute('SELECT * FROM social_connections WHERE id=?',(cid,)).fetchone(),'unit-test-token-only'
    monkeypatch.setattr(social,'credentials',credentials)
    monkeypatch.setattr(social,'ensure_destination',lambda *a,**k:{'id':'123'})
    import backend.studio.transports as transports
    monkeypatch.setattr(transports,'guard',lambda social,row,conn:(path,{'title':'Original','description':'Original AI-assisted animation disclosure'},{'format':'short'},json.loads(row['data_json'])))
    return social,http


def test_instagram_contract_persists_container_before_publish(studio,tmp_path,monkeypatch):
    from backend.studio.transports import publication_tick
    social,http=transport_fixture(studio,tmp_path,monkeypatch,[{'id':'container'},{'status_code':'FINISHED'},{'id':'published-media'}])
    publication_tick(social)
    with studio.db.connect() as c:
        r=c.execute("SELECT * FROM social_outbox WHERE id='out'").fetchone()
        assert r['status']=='processing' and json.loads(r['data_json'])['container_id']=='container'
        c.execute("UPDATE social_outbox SET due_at=0 WHERE id='out'")
    publication_tick(social)
    with studio.db.connect() as c:
        r=c.execute("SELECT * FROM social_outbox WHERE id='out'").fetchone()
        assert r['status']=='published' and r['external_id']=='published-media'
    assert http.calls[0][1]['data']['media_type']=='REELS' and http.calls[-1][0][1].endswith('/media_publish')


def test_ambiguous_social_post_is_not_repeated(studio,tmp_path,monkeypatch):
    from backend.studio.transports import publication_tick
    social,http=transport_fixture(studio,tmp_path,monkeypatch,[TimeoutError('ambiguous test response')])
    publication_tick(social);publication_tick(social)
    assert len(http.calls)==1
    with studio.db.connect() as c:assert c.execute("SELECT status FROM social_outbox WHERE id='out'").fetchone()[0]=='uncertain'


def test_global_dry_run_prevents_any_social_write(studio):
    from backend.studio.transports import publication_tick
    class HTTP:
        def request(self,*a,**k):raise AssertionError('No public request allowed')
    publication_tick(Social(studio,HTTP()))
