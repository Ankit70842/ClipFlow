from fastapi.testclient import TestClient
from backend.app import create_app
from pathlib import Path


def test_api_controls_and_boundaries(tmp_path):
    app = create_app(tmp_path / 'api.db', worker_enabled=False)
    with TestClient(app, base_url='http://127.0.0.1:8765') as client:
        assert client.get('/api/overview').json()['automation']['state'] == 'idle'
        assert client.post('/api/automation/start').status_code == 403
        headers = {'X-ClipFlow-Request': '1'}
        assert client.post('/api/automation/start',headers=headers).json()['state'] == 'running'
        assert client.post('/api/automation/start',headers=headers).status_code == 409
        job = client.post('/api/jobs',json={'kind':'demo_success','idempotency_key':'api-test'},headers=headers)
        assert job.status_code == 201
        assert client.get('/api/jobs').json()[0]['id'] == job.json()['id']
        assert client.post('/api/jobs',json={'kind':'publish','idempotency_key':'bad'},headers=headers).status_code == 422
        assert client.post('/api/automation/pause',headers={**headers,'Origin':'https://evil.example'}).status_code == 403
        assert client.get('/api/overview',headers={'Host':'evil.example'}).status_code == 400
        assert client.get('/api/records/publishing_accounts').json() == []
        assert client.get('/api/records/unknown').status_code == 404
        assert client.get('/api/health').json()['database'] == 'ok'
        assert client.get('/api/jobs?limit=999').status_code == 422
        assert client.get('/api/jobs/missing').status_code == 404
        assert client.post('/api/jobs/missing/cancel',headers=headers).status_code == 404
        assert client.get('/api/records/streamers%27').status_code == 404
        assert client.get('/.git/config').status_code == 404
        assert client.get('/data/clipflow.db').status_code == 404
        assert client.get('/docs').status_code == 404
        assert client.get('/api/overview').headers['X-Frame-Options'] == 'DENY'


def test_storage_usage_tolerates_disappearing_wal_file(tmp_path, monkeypatch):
    original_glob=Path.glob
    original_stat=Path.stat
    vanished=tmp_path/'api.db-wal'
    def stale_glob(path, pattern, *args, **kwargs):
        if path==tmp_path and pattern=='api.db*':
            return iter([vanished])
        return original_glob(path,pattern,*args,**kwargs)
    # Simulate removal between is_file() and stat(), as SQLite checkpoints WAL.
    calls=[0]
    def disappearing_stat(path,*args,**kwargs):
        if path==vanished:
            calls[0]+=1
            if calls[0]==1:
                return original_stat(tmp_path/'api.db')
            raise FileNotFoundError('WAL checkpoint removed file')
        return original_stat(path,*args,**kwargs)
    with TestClient(create_app(tmp_path/'api.db',worker_enabled=False),base_url='http://127.0.0.1:8765') as client:
        monkeypatch.setattr(Path,'glob',stale_glob)
        monkeypatch.setattr(Path,'stat',disappearing_stat)
        assert client.get('/api/overview').status_code==200
