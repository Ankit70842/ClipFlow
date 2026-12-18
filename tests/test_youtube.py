import hashlib
import json
from urllib.parse import parse_qs,urlsplit
import pytest
from fastapi.testclient import TestClient
from backend.database import Database
from backend.workers.queue import Queue
from backend.business.service import Business
from backend.business.models import Account
from backend.youtube.service import YouTube,SCOPES,ACK,SCHEDULE_SCOPE
from backend.youtube.http import APIError,GoogleHTTP
from backend.app import create_app

CLIENT={'installed':{'client_id':'test-client.apps.googleusercontent.com','client_secret':'dummy-client-secret','project_id':'clipflow-test',
    'auth_uri':'https://accounts.google.com/o/oauth2/auth','token_uri':'https://oauth2.googleapis.com/token'}}

class FakeHTTP:
    def __init__(self): self.responses=[];self.calls=[]
    def request(self,*args,**kwargs):
        self.calls.append((args,kwargs))
        if not self.responses: raise AssertionError('Unexpected request in isolated transport test')
        item=self.responses.pop(0)
        if isinstance(item,Exception): raise item
        return item

def setup(tmp_path):
    db=Database(tmp_path/'youtube.db');db.migrate();q=Queue(db);b=Business(db,q);http=FakeHTTP();clock=[2000000000.0]
    y=YouTube(db,q,b,http=http,clock=lambda:clock[0]);y.import_client(CLIENT)
    b.clock=lambda:clock[0]
    return y,http,clock

def connect(y,http):
    begin=y.start_oauth();state=parse_qs(urlsplit(begin['authorization_url']).query)['state'][0]
    http.responses.extend([(200,{}, {'access_token':'dummy-access','refresh_token':'dummy-refresh','expires_in':3600,'scope':' '.join(SCOPES)}),
        (200,{}, {'items':[{'id':'UCowned','snippet':{'title':'Owned channel'},'status':{}}]})])
    result=y.callback(state,'dummy-code');return result

def upload_fixture(y,http,tmp_path,monkeypatch):
    connect(y,http);y.queue.control('start')
    # Ownership pinning is covered separately; these fixtures isolate resumable
    # upload/visibility contracts from the new preflight identity reads.
    monkeypatch.setattr(y,'verify_destination',lambda cid:{'authorized':True})
    with y.db.connect() as conn:
        cid=conn.execute('SELECT id FROM youtube_connections').fetchone()[0]
        conn.execute("INSERT INTO streamers VALUES('s','local','s','Original','now','now')")
        conn.execute("INSERT INTO source_clips VALUES('c','s',NULL,'local','c','Original',NULL,'hash',0,'now','now')")
    job=y.queue.enqueue('demo_success','fixture')['id']
    path=tmp_path/'unit-payload.mp4';path.write_bytes(b'unit-test-payload'*64);digest=hashlib.sha256(path.read_bytes()).hexdigest()
    with y.db.connect() as conn: conn.execute("INSERT INTO generated_videos VALUES('video','c',?,?,'fixture.mp4','','draft','now','now')",(job,digest))
    metadata={'title':'Owned original video','description':'Original source','hashtags':['#Original']}
    # Unit-test only: mock already-tested render/QC/file validation; exercise durable network boundaries.
    monkeypatch.setattr(y,'video',lambda conn,vid,oid=None:({'content_hash':digest,'source_clip_id':'c'},path,metadata))
    uid=y.enqueue(cid,'video','Reviewed authorized source, captions and disclosures',False,False,False)['id']
    return cid,uid,path

def test_desktop_oauth_pkce_callback_encryption_and_replay(tmp_path):
    y,http,clock=setup(tmp_path);begin=y.start_oauth();params=parse_qs(urlsplit(begin['authorization_url']).query)
    assert params['code_challenge_method']==['S256'] and params['redirect_uri']==['http://127.0.0.1:8765/oauth/callback']
    assert SCHEDULE_SCOPE not in params['scope'][0]
    result=connect(y,http);assert result['connected'] and not result['public_enabled']
    with pytest.raises(ValueError): y.callback('incorrect-state','code')
    state=params['state'][0];clock[0]+=601
    with pytest.raises(ValueError): y.callback(state,'code')
    serialized=json.dumps(y.status())
    assert 'dummy-access' not in serialized and 'dummy-refresh' not in serialized and 'dummy-client-secret' not in serialized
    for encrypted in y.store.folder.glob('*.dpapi'): assert b'dummy-access' not in encrypted.read_bytes()
    with y.db.connect() as conn: consumed=conn.execute("SELECT state_hash FROM oauth_sessions WHERE consumed=1").fetchone()
    assert consumed

def test_token_refresh_and_revocation_pause(tmp_path):
    y,http,clock=setup(tmp_path);connect(y,http);cid=y.status()['connections'][0]['id']
    clock[0]+=3700;http.responses.append((200,{}, {'access_token':'dummy-refreshed','expires_in':3600}))
    assert y.token(cid)=='dummy-refreshed'
    assert http.calls[-1][1]['form']['grant_type']=='refresh_token'
    clock[0]+=3700;http.responses.append(APIError(400,'invalid_grant'))
    with pytest.raises(APIError): y.token(cid)
    assert y.status()['connections'][0]['status']=='reauth_required' and not y.status()['policy']['public_enabled']

def test_private_upload_processed_idempotent_and_stop(tmp_path,monkeypatch):
    y,http,clock=setup(tmp_path);cid,uid,path=upload_fixture(y,http,tmp_path,monkeypatch)
    initial_calls=len(http.calls)
    y.queue.control('emergency_stop');y.tick();assert len(http.calls)==initial_calls
    y.queue.control('start')
    http.responses.append((200,{'Location':'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=dummy'},{}));y.tick()
    request=http.calls[-1][1]
    assert request['data']['status']['privacyStatus']=='private' and 'publishAt' not in request['data']['status']
    http.responses.append((201,{}, {'id':'abcdefghijk'}));y.tick()
    clock[0]+=16;http.responses.append((200,{}, {'items':[{'id':'abcdefghijk','snippet':{'channelId':'UCowned'},'status':{'privacyStatus':'private','uploadStatus':'processed'},'processingDetails':{'processingStatus':'succeeded'}}]}));y.tick()
    row=y.status()['uploads'][0];assert row['status']=='private' and row['verified_private_at']
    assert y.enqueue(cid,'video','Same approved original',False,False,False)['duplicate']
    assert sum(args[0]=='POST' and 'upload/youtube' in args[1] for args,kwargs in http.calls)==1
    with pytest.raises(ValueError): y.request_public(uid,None)
    assert not y.status()['policy']['public_enabled']

def test_interrupted_chunks_resume_acknowledged_bytes(tmp_path,monkeypatch):
    y,http,clock=setup(tmp_path);cid,uid,path=upload_fixture(y,http,tmp_path,monkeypatch)
    http.responses.append((200,{'Location':'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=dummy'},{}));y.tick()
    y.recover();assert y.status()['uploads'][0]['status']=='resuming'
    http.responses.append((308,{'Range':'bytes=0-255'},{}));y.tick()
    assert y.status()['uploads'][0]['offset_bytes']==256
    http.responses.append((201,{}, {'id':'abcdefghijk'}));y.tick()
    assert http.calls[-1][1]['headers']['Content-Range'].startswith('bytes 256-')
    assert len(http.calls[-1][1]['data'])==path.stat().st_size-256

def test_ambiguous_initiation_never_automatically_duplicates(tmp_path,monkeypatch):
    y,http,clock=setup(tmp_path);cid,uid,path=upload_fixture(y,http,tmp_path,monkeypatch)
    http.responses.append(APIError(0,'networkInterrupted'));y.tick()
    assert y.status()['uploads'][0]['status']=='blocked'
    with pytest.raises(ValueError,match='uncertain'): y.retry(uid)
    count=len(http.calls);y.tick();assert len(http.calls)==count
    y.resolve_uncertain(uid,None,True,'Checked exact connected channel Studio: no uploaded copy exists')
    assert y.status()['uploads'][0]['status']=='queued'

def test_public_lock_and_missing_scopes_cannot_be_bypassed(tmp_path):
    y,http,clock=setup(tmp_path);connect(y,http);cid=y.status()['connections'][0]['id']
    with pytest.raises(ValueError): y.approve_public(cid,'no-test','Reviewed configuration','Verified project quota','yes',1)
    with pytest.raises(ValueError): y.approve_public(cid,'no-test','Reviewed configuration','Verified project quota',ACK,1)
    with pytest.raises(ValueError): y.start_oauth(scheduling=True)
    assert not y.status()['policy']['public_enabled']

def test_local_public_schedule_revalidates_terms_and_stop(tmp_path,monkeypatch):
    from datetime import datetime,timezone,timedelta
    from backend.business.models import Opportunity
    from backend.business.intelligence import terms_hash
    y,http,clock=setup(tmp_path);cid,uid,path=upload_fixture(y,http,tmp_path,monkeypatch)
    now=datetime.fromtimestamp(clock[0],timezone.utc)
    o=Opportunity(marketplace='manual',source_url='https://example.com/campaign',title='Owned fixture',remaining_budget=100,budget_verified=True,
        deadline=now+timedelta(days=1),reviewed_at=now,terms_confirmed=True,terms_evidence='Fixture approved terms',countries=['IN'],audience_countries=['IN'],
        platforms=['youtube'],account_eligible=True,payout_eligible=True,generation_allowed=True,authorized_clip_ids=['c'],rights_evidence='Original test source')
    oid=y.business.save(o)['id']
    with y.db.connect() as conn:
        conn.execute('UPDATE youtube_connections SET scopes_json=?,analytics_at=?',(json.dumps(SCOPES+[SCHEDULE_SCOPE]),clock[0]))
        conn.execute("UPDATE youtube_uploads SET status='private',youtube_id='abcdefghijk',verified_private_at=?,opportunity_id=?,terms_hash=? WHERE id=?",(clock[0],oid,terms_hash(o),uid))
    assert y.approve_public(cid,uid,'Reviewed initial test configuration','Project quota reviewed in console',ACK)['public_enabled']
    y.request_public(uid,clock[0]+3600)
    n=len(http.calls);y.tick();assert len(http.calls)==n # future schedule stays entirely local
    y.queue.control('emergency_stop');clock[0]+=3601;y.tick();assert len(http.calls)==n
    y.queue.control('start')
    from decimal import Decimal
    y.business.save(o.model_copy(update={'remaining_budget':Decimal(0)}))
    y.tick();assert len(http.calls)==n and y.status()['uploads'][0]['status']=='blocked'

def test_public_put_requires_approval_and_does_not_reupload(tmp_path,monkeypatch):
    y,http,clock=setup(tmp_path);cid,uid,path=upload_fixture(y,http,tmp_path,monkeypatch)
    # Isolate the post-approval visibility request contract; campaign gates are tested above and in rights tests.
    with y.db.connect() as conn:
        conn.execute("UPDATE youtube_uploads SET status='publish_pending',youtube_id='abcdefghijk',verified_private_at=? WHERE id=?",(clock[0],uid))
        u=conn.execute('SELECT * FROM youtube_uploads WHERE id=?',(uid,)).fetchone()
    checked=[];monkeypatch.setattr(y,'guard',lambda row,public=False:checked.append(public))
    http.responses.append((200,{}, {'id':'abcdefghijk','status':{'privacyStatus':'public'}}))
    y._publish(u)
    assert checked==[True]
    args,kwargs=http.calls[-1];assert args[0]=='PUT' and kwargs['data']['status']['privacyStatus']=='public'
    assert not any('uploadType' in kwargs.get('params',{}) for args,kwargs in http.calls)

def test_transport_rejects_redirect_and_non_google_destinations():
    http=GoogleHTTP()
    for url in ('http://www.googleapis.com/','https://www.googleapis.com.evil.test/','https://user:secret@www.googleapis.com/','https://127.0.0.1/'):
        with pytest.raises(ValueError): http.request('GET',url)
    with pytest.raises(ValueError): YouTube._offset({'Range':'bytes=4-8'},10)
    with pytest.raises(ValueError): YouTube._offset({'Range':'bytes=0-99999'},10)

def test_existing_private_upload_can_be_reapproved_without_duplication(tmp_path,monkeypatch):
    y,http,clock=setup(tmp_path);cid,uid,path=upload_fixture(y,http,tmp_path,monkeypatch)
    with y.db.connect() as conn: conn.execute("UPDATE youtube_uploads SET status='blocked',youtube_id='abcdefghijk',verified_private_at=? WHERE id=?",(clock[0],uid))
    http.responses.append((200,{}, {'items':[{'id':'abcdefghijk','snippet':{'channelId':'UCowned','title':'Owned original video','description':'Original source'},'status':{'privacyStatus':'private'}}]}))
    result=y.reapprove(uid,'Fresh editorial and rights approval after checking the source')
    assert result['reapproved'] and not result['reuploaded'] and not result['public_queued']
    assert y.status()['uploads'][0]['status']=='private'
    assert not any('upload/youtube' in args[1] for args,kwargs in http.calls)

def test_production_boundary_and_normal_database_identity(tmp_path):
    with TestClient(create_app(tmp_path/'production.db',worker_enabled=False,production=True),base_url='http://127.0.0.1:8765') as client:
        h={'X-ClipFlow-Request':'1'}
        assert client.get('/api/health').json()['production'] is True
        assert client.post('/api/jobs',headers=h,json={}).status_code==409
        assert client.post('/api/discovery/providers/synthetic',headers=h,json={'enabled':True}).status_code==409
        assert client.post('/api/discovery/now?provider=synthetic',headers=h).status_code==409
        assert client.post('/api/business/accounts',headers=h,json={'platform':'youtube','label':'mock','mode':'mock'}).status_code==409
        assert client.get('/api/youtube/status').json()['connections']==[]
        assert client.post('/api/youtube/client',json=CLIENT).status_code==403
        assert client.post('/api/youtube/client',headers=h,json={'web':{}}).status_code==409
        assert client.post('/api/youtube/client',headers=h,json=CLIENT).json()['secrets_returned'] is False
        assert client.get('/api/business/submission-batch').status_code==200
        assert client.get('/api/youtube/analytics').json()==[]
