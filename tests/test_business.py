from datetime import datetime,timezone,timedelta
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from backend.database import Database
from backend.workers.queue import Queue
from backend.business.models import Opportunity,Settings,public_url
from backend.business.service import Business
from backend.business.intelligence import reward,extract_brief,rank,rank_group
from backend.business.credentials import CredentialStore,OAuthPreparation
from backend.business.publishing import YouTubeContract,InstagramContract,MarketplaceSubmission,LivePublishingDisabled
from backend.generation.ai import caption_confidence
from backend.generation.media import MediaError
from backend.app import create_app


def opportunity(**changes):
    return Opportunity(**({'marketplace':'manual','source_url':'https://example.com/campaign','title':'Verified fixture',
        'reward_model':'cpm','rate_per_1000':'50','minimum_views':1000,'rate_basis':'creator_net',
        'remaining_budget':'500','budget_verified':True,'deadline':datetime.now(timezone.utc)+timedelta(days=1),
        'countries':['IN'],'audience_countries':['IN'],'platforms':['youtube'],'account_eligible':True,'payout_eligible':True,
        'terms_confirmed':True,'terms_evidence':'Fixture terms','reviewed_at':datetime.now(timezone.utc),
        'generation_allowed':True,'authorized_clip_ids':['c'],'rights_evidence':'Original fixture'}|changes))

def business(tmp_path):
    db=Database(tmp_path/'business.db');db.migrate();return Business(db,Queue(db))

def test_reward_threshold_caps_pool_and_creator_net():
    o=opportunity()
    assert reward(o)['net'] is None
    assert reward(o,999)['net']=='0.00'
    assert reward(o,100000)['net']=='500.00'
    assert reward(opportunity(fee_percent=30),1000)['net']=='50.00' # displayed net: never double deduct
    assert reward(opportunity(rate_basis='gross',fee_percent=30),1000)['net']=='35.00'
    pool=opportunity(reward_model='pool',reward_pool=1000,remaining_budget=2000)
    assert reward(pool,1000)['net'] is None
    assert reward(pool,1000,10000)['net']=='100.00'
    assert reward(opportunity(rate_basis='unknown'),1000)['net'] is None

def test_eligibility_fail_closed_and_freshness(tmp_path):
    b=business(tmp_path);assert b.gate(opportunity())==[]
    for changes in ({'remaining_budget':None},{'payout_eligible':None},{'generation_allowed':None},{'countries':[]},
        {'audience_countries':['US']},{'deadline':datetime.now(timezone.utc)-timedelta(seconds=1)},
        {'reviewed_at':datetime.now(timezone.utc)-timedelta(days=2)},{'authorized_clip_ids':[]},
        {'marketplace':'clipster'},{'marketplace':'clipconnect'}):
        assert b.gate(opportunity(**changes))

def test_save_reopen_review_and_simulation_boundary(tmp_path):
    b=business(tmp_path)
    saved=b.save(opportunity());assert saved['state']=='eligible'
    b.save(opportunity(remaining_budget=0));assert b.actions()['actions'][0]['kind']=='campaign_review'
    b.save(opportunity());assert b.actions()['actions']==[]
    b.save(opportunity(payout_eligible=None));assert b.actions()['actions']
    with pytest.raises(ValueError,match='Simulation'): b.save(opportunity(simulation=True))

def test_business_source_and_resource_guard(tmp_path):
    b=business(tmp_path)
    from backend.generation.campaigns import Campaign
    o=opportunity(generation_template=Campaign(name='Fixture',commentary=False))
    oid=b.save(o)['id']
    with b.db.connect() as conn:
        cid=conn.execute('SELECT generation_campaign_id FROM business_opportunities WHERE id=?',(oid,)).fetchone()[0]
        with pytest.raises(PermissionError): b.guard_generation(conn,cid,'unauthorized-source',True)
        b.guard_generation(conn,'non-business-campaign','c',True)

def test_local_extraction_never_confirms_or_invents():
    r=extract_brief('INR 50 per 1,000 qualifying views\nMinimum views: 1000\nRemaining budget: INR 5000\nCreator countries: IN, US\nAttribution: Original artist\nYouTube #Sponsored')
    assert r['extracted']['rate_per_1000']=='50' and r['extracted']['remaining_budget']=='5000'
    assert r['extracted']['countries']==['IN','US'] and r['extracted']['required_attribution']=='Original artist'
    assert 'account_eligible' not in r['extracted'] and 'deadline' not in r['extracted'] and r['review_required']
    assert extract_brief('A great opportunity')['extracted']=={}

def test_actual_results_influence_priority_without_view_forecasts():
    o=opportunity()
    assert rank(o,{'reviewed':10,'approved':9})['score']>rank(o,{'reviewed':10,'approved':1})['score']
    assert rank(o)['scenario'] is None
    ranks=rank_group([('low',opportunity(rate_per_1000=10),None),('high',opportunity(rate_per_1000=100),None)])
    assert ranks['high']['score']>ranks['low']['score']

def test_instagram_only_permissions_are_respected(tmp_path):
    from backend.generation.campaigns import Campaign
    from backend.pipeline.rights import RightsGate
    from backend.discovery.permissions import rights_eligible
    import time
    b=business(tmp_path)
    oid=b.save(opportunity(platforms=['instagram'],generation_template=Campaign(name='IG',commentary=False)))['id']
    with b.db.connect() as conn:
        cid=conn.execute('SELECT generation_campaign_id FROM business_opportunities WHERE id=?',(oid,)).fetchone()[0]
        conn.execute('UPDATE campaigns SET active=1 WHERE id=?',(cid,))
        conn.execute("INSERT INTO streamers VALUES('s','local','s','Original','now','now')")
        conn.execute("INSERT INTO content_permissions VALUES('p','s','Commercial Instagram fixture permission',1,0,NULL,NULL,'now','now')")
        conn.execute("INSERT INTO source_clips VALUES('c','s','p','local','c','Original',NULL,NULL,0,'now','now')")
        conn.execute("INSERT INTO creator_rights VALUES('s','p','authorized','[\"instagram\"]','','','now')")
        assert rights_eligible(conn,'s',time.time())
        b.guard_generation(conn,cid,'c',True)
        with pytest.raises(PermissionError): b.guard_generation(conn,cid,'outside',True)
    RightsGate(b.db).require_campaign_permission('c',cid,False)
    with pytest.raises(PermissionError): RightsGate(b.db).require_commercial_permission('c',False,'youtube')

def test_financial_and_measurement_idempotency_and_separate_totals(tmp_path):
    b=business(tmp_path);oid=b.save(opportunity())['id']
    from backend.business.models import Account
    aid=b.save_account(Account(platform='youtube',label='fixture',status='eligible',evidence='Local fixture'))['id']
    job=b.queue.enqueue('demo_success','fixture')['id']
    with b.db.connect() as conn:
        conn.execute("INSERT INTO streamers VALUES('s','local','s','Original','now','now')")
        conn.execute("INSERT INTO source_clips VALUES('c','s',NULL,'local','c','Original',NULL,NULL,0,'now','now')")
        conn.execute("INSERT INTO generated_videos VALUES('v','c',?,'hash','fixture.mp4','','draft','now','now')",(job,))
        conn.execute("INSERT INTO business_deliveries(id,opportunity_id,video_id,account_id,status,due_at,terms_hash,created_at,updated_at) VALUES('d',?,'v',?,'pending_approval',0,'fixture','now','now')",(oid,aid))
    b.metrics('d',1000,None,'Measured fixture','measurement-1')
    b.metrics('d',1000,None,'Measured fixture','measurement-1')
    with pytest.raises(ValueError): b.metrics('d',2000,None,'Changed fixture','measurement-1')
    assert b.ledger('d','approved','50','INR','Approval fixture','approval-1')['recorded']
    assert not b.ledger('d','approved','50','INR','Approval fixture','approval-1')['recorded']
    with pytest.raises(ValueError): b.ledger('d','approved','70','INR','Altered fixture','approval-1')
    with pytest.raises(ValueError): b.ledger('d','approved','50','INR','Duplicate approval','approval-2')
    with pytest.raises(ValueError): b.ledger('d','received','50','USD','Wrong currency','payment-1')
    b.ledger('d','received','20','INR','Partial receipt fixture','payment-1')
    assert b.earnings()['deliveries'][0]['status']=='approved'
    b.ledger('d','received','30','INR','Remaining receipt fixture','payment-2')
    assert b.earnings()['deliveries'][0]['status']=='paid'
    b.ledger('d','fee','2','INR','Fee fixture','fee-1')
    totals=b.earnings()['totals']['recorded:INR']
    assert totals['approved']=='50' and totals['received']=='50' and totals['fee']=='2'
    with b.db.connect() as conn: assert conn.execute('SELECT count(*) FROM business_metrics').fetchone()[0]==1

def test_official_contracts_and_hard_live_boundary():
    metadata={'title':'Original','description':'Disclosure','hashtags':['#Demo']}
    plan=YouTubeContract().plan(metadata,'2027-01-01T12:00:00Z')
    assert plan['json']['status']['privacyStatus']=='private' and plan['json']['status']['publishAt']
    ig=InstagramContract().plan('123',metadata,'https://example.com/video.mp4','v99.0')
    assert ig['poll']['require']=='FINISHED' and ig['create']['json']['media_type']=='REELS'
    for adapter in (YouTubeContract(),InstagramContract()):
        with pytest.raises(LivePublishingDisabled): adapter.publish()
    with pytest.raises(LivePublishingDisabled): MarketplaceSubmission().submit()
    for url in ('http://example.com','https://127.0.0.1/a','https://user:password@example.com','https://192.168.1.1/a'):
        with pytest.raises(ValueError): public_url(url)
    with pytest.raises(ValueError): Settings(live_publishing_enabled=True)

def test_caption_confidence_rejects_uncertain_asr():
    good=[{'avg_logprob':-.2,'no_speech_prob':.01,'words':[{'probability':.95}]}]
    assert caption_confidence(good)['mean_word_probability']==.95
    for segments in ([],[{'words':[{'probability':.2}]}],[{'avg_logprob':-2,'no_speech_prob':.01,'words':[{'probability':.99}]}]):
        with pytest.raises(MediaError): caption_confidence(segments)

def test_dpapi_and_oauth_state_replay(tmp_path):
    b=business(tmp_path);store=CredentialStore(tmp_path/'credentials')
    ref=store.write('dummy-test-token');assert store.read(ref)=='dummy-test-token'
    assert b'dummy-test-token' not in store._path(ref).read_bytes()
    oauth=OAuthPreparation(b.db);prepared=oauth.prepare('youtube','fixture-client','http://127.0.0.1:8765/oauth/callback')
    assert 'code_challenge_method=S256' in prepared['authorization_url']
    args=(prepared['state'],'youtube','http://127.0.0.1:8765/oauth/callback')
    with pytest.raises(ValueError): oauth.consume(prepared['state'],'instagram',args[2])
    assert oauth.consume(*args)['connected'] is False
    with pytest.raises(ValueError): oauth.consume(*args)
    store.delete(ref)

def test_business_api_validation_and_no_credentials_required(tmp_path):
    with TestClient(create_app(tmp_path/'api.db',worker_enabled=False),base_url='http://127.0.0.1:8765') as c:
        h={'X-ClipFlow-Request':'1'}
        assert len(c.get('/api/business/catalog').json())==11
        assert c.get('/api/business/setup').json()['credentials_required_now'] is False
        assert c.post('/api/business/opportunities',json=opportunity().model_dump(mode='json')).status_code==403
        assert c.post('/api/business/opportunities',headers=h,json=opportunity().model_dump(mode='json')).json()['state']=='eligible'
        assert c.post('/api/business/accounts',headers=h,json={'platform':'youtube','label':'fixture','status':'eligible'}).status_code==422
        assert c.post('/api/business/settings',headers=h,json={'live_publishing_enabled':True}).status_code==422
        assert c.get('/api/business/actions').json()['actions']==[]
