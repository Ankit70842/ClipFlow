import threading
import time
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.providers.synthetic import SyntheticProvider
from backend.providers.models import RateLimited


def eventually(predicate,timeout=10):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if predicate():
            return
        time.sleep(.05)
    raise AssertionError('Discovery worker did not reach the expected state')


def test_automatic_worker_isolates_failed_provider_and_persists_schedule(tmp_path):
    class Failing(SyntheticProvider):
        def clips(self,*_):
            raise RateLimited(20)
    media=tmp_path/'media'
    (media/'inbox').mkdir(parents=True)
    (media/'inbox/test.mp4').write_bytes(b'original synthetic metadata-only test')
    path=tmp_path/'worker.db'
    app=create_app(path,media_root=media,discovery_providers={'synthetic':Failing()})
    headers={'X-ClipFlow-Request':'1'}
    with TestClient(app,base_url='http://127.0.0.1:8765') as client:
        client.post('/api/automation/start',headers=headers).raise_for_status()
        eventually(lambda:client.get('/api/discovery/clips').json()['total']==1)
        jobs=client.get('/api/jobs').json()
        assert any(j['provider_id']=='synthetic' and j['status']=='retry_scheduled' for j in jobs)
        status=client.get('/api/discovery/status').json()
        assert next(p for p in status['providers'] if p['id']=='synthetic')['health']=='rate limited'
        due=next(p for p in status['providers'] if p['id']=='local')['next_run']
        assert client.get('/api/health').json()['worker']=='enabled'
        client.post('/api/automation/pause',headers=headers).raise_for_status()
    with TestClient(create_app(path,media_root=media),base_url='http://127.0.0.1:8765') as client:
        status=client.get('/api/discovery/status').json()
        assert status['automation']=='paused'
        assert next(p for p in status['providers'] if p['id']=='local')['next_run']==due
        assert client.get('/api/discovery/clips').json()['total']==1


def test_emergency_stop_during_provider_response_prevents_ingestion(tmp_path):
    entered,release=threading.Event(),threading.Event()
    class Blocking(SyntheticProvider):
        def clips(self,*args):
            entered.set()
            release.wait(timeout=10)
            return super().clips(*args)
    app=create_app(tmp_path/'stop.db',media_root=tmp_path/'media',discovery_providers={'synthetic':Blocking()})
    headers={'X-ClipFlow-Request':'1'}
    with TestClient(app,base_url='http://127.0.0.1:8765') as client:
        try:
            client.post('/api/automation/start',headers=headers).raise_for_status()
            assert entered.wait(timeout=5)
            client.post('/api/automation/emergency_stop',headers=headers).raise_for_status()
            release.set()
            eventually(lambda:not any(j['status']=='running' for j in client.get('/api/jobs').json()))
            assert client.get('/api/discovery/clips').json()['total']==0
            assert client.get('/api/discovery/candidates').json()==[]
        finally:
            release.set()
