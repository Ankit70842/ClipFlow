from fastapi.testclient import TestClient
from backend.app import create_app


def test_discovery_api_validates_settings_and_respects_stop(tmp_path):
    with TestClient(create_app(tmp_path/'api.db',worker_enabled=False,media_root=tmp_path/'media'),base_url='http://127.0.0.1:8765') as client:
        headers={'X-ClipFlow-Request':'1'}
        assert client.get('/api/discovery/status').json()['config']['daily_limit']==5
        assert client.post('/api/discovery/now',headers=headers).status_code==409
        assert client.post('/api/automation/start',headers=headers).status_code==200
        first=client.post('/api/discovery/now?provider=synthetic',headers=headers).json()['jobs'][0]
        again=client.post('/api/discovery/now?provider=synthetic',headers=headers).json()['jobs'][0]
        assert first['id']==again['id']
        config=client.get('/api/discovery/settings').json()
        config['daily_limit']=-1
        assert client.post('/api/discovery/settings',json=config,headers=headers).status_code==422
        assert client.post('/api/discovery/providers/twitch',json={'enabled':True},headers=headers).status_code==409
        assert client.post('/api/discovery/providers/local',json={'enabled':True,'local_folder':'../../'},headers=headers).status_code==409
        assert client.get('/api/discovery/clips?limit=999').status_code==422
        assert client.post('/api/automation/emergency_stop',headers=headers).status_code==200
        assert client.post('/api/discovery/select',headers=headers).status_code==409
