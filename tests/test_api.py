from fastapi.testclient import TestClient
from backend.app import create_app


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
