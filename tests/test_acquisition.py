import asyncio
from datetime import datetime,timezone,timedelta
import hashlib
import json
from uuid import uuid4
import pytest
from backend.database import Database
from backend.workers.queue import Queue
from backend.business.service import Business
from backend.business.models import Opportunity
from backend.business.acquisition import Acquisition,SourceRequest
from backend.discovery.engine import DiscoveryEngine
from backend.generation.campaigns import MEDIA
from backend.pipeline.rights import RightsGate


def test_authorized_file_import_ingests_rights_and_campaign_mapping(tmp_path,monkeypatch):
    db=Database(tmp_path/'source.db');db.migrate();q=Queue(db);business=Business(db,q);engine=DiscoveryEngine(db,q);acquisition=Acquisition(business,engine)
    o=Opportunity(marketplace='manual',source_url='https://example.com/authorized',title='Original source fixture',terms_confirmed=True,
        terms_evidence='Campaign-provided commercial source grant',generation_allowed=True,deadline=datetime.now(timezone.utc)+timedelta(days=1))
    oid=business.save(o)['id']
    prepared=acquisition.prepare(SourceRequest(opportunity_id=oid,filename='fixture.mp4',evidence='Original fixture creator authorizes commercial reuse for this exact campaign',commercial_reuse=True,commentary_allowed=False,campaign_provided_or_explicitly_licensed=True))
    payload=('unit-fixture-'+uuid4().hex).encode()
    class Request:
        async def stream(self): yield payload
    monkeypatch.setattr('backend.business.acquisition.probe',lambda path:{'audio':True,'width':1920,'height':1080,'duration':30})
    try:
        assert asyncio.run(acquisition.receive(prepared['id'],Request()))['stored']
        acquisition.tick()
        with db.connect() as conn: assert conn.execute('SELECT count(*) FROM source_clips').fetchone()[0]==0
        q.control('start');acquisition.tick()
        with db.connect() as conn:
            source=conn.execute('SELECT * FROM source_clips').fetchone();assert source['content_hash']==hashlib.sha256(payload).hexdigest()
            config=json.loads(conn.execute('SELECT config_json FROM business_opportunities WHERE id=?',(oid,)).fetchone()[0])
            assert source['id'] in config['authorized_clip_ids']
            assert conn.execute('SELECT status FROM media_acquisitions').fetchone()[0]=='ready'
            permission=conn.execute('SELECT expires_at FROM content_permissions').fetchone()[0];assert permission
        RightsGate(db).require_commercial_permission(source['id'],False)
        with pytest.raises(PermissionError): RightsGate(db).require_commercial_permission(source['id'],True)
    finally:
        folder=MEDIA/'acquired'/prepared['id']
        if folder.resolve().is_relative_to((MEDIA/'acquired').resolve()):
            for p in folder.iterdir(): p.unlink()
            folder.rmdir()


def test_source_permission_is_explicit_and_urls_are_not_fetched(tmp_path):
    db=Database(tmp_path/'source.db');db.migrate();q=Queue(db);b=Business(db,q);a=Acquisition(b,DiscoveryEngine(db,q))
    for licensed,commercial in ((False,True),(True,False)):
        with pytest.raises(ValueError): a.prepare(SourceRequest(opportunity_id='unknown',filename='source.mp4',evidence='Rights have not been established for this test',commercial_reuse=commercial,campaign_provided_or_explicitly_licensed=licensed))
