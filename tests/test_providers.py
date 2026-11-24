from backend.providers.synthetic import SyntheticProvider
from backend.providers.local import LocalMediaProvider
from backend.providers.models import ProviderError
import pytest
from backend.providers.external import TwitchAdapter, YouTubeAdapter, KickAdapter, MockResponse
from backend.providers.models import RateLimited


def test_local_hashing_rename_and_missing_metrics(tmp_path):
    root=tmp_path/'inbox'
    root.mkdir()
    (root/'original.mp4').write_bytes(b'original synthetic test file; metadata only')
    provider=LocalMediaProvider(root,allowed_root=tmp_path)
    clip=provider.clips().items[0]
    assert clip.views is None and clip.likes is None and clip.duration is None
    (root/'original.mp4').rename(root/'renamed.mp4')
    renamed=provider.clips().items[0]
    assert renamed.external_id==clip.external_id
    assert renamed.content_hash==clip.content_hash
    assert provider.authorization()['commercial_reuse']=='unknown'


def test_local_root_boundary(tmp_path):
    with pytest.raises(ProviderError):
        LocalMediaProvider(tmp_path.parent,allowed_root=tmp_path)


def test_official_mock_contracts_and_rate_limits():
    twitch={'data':[{'id':'clip1','broadcaster_id':'creator1','broadcaster_name':'Fixture Creator','title':'Original moment','url':'https://clips.twitch.tv/clip1','created_at':'2026-11-25T00:00:00Z','duration':30,'view_count':1200}],'pagination':{'cursor':'next'}}
    adapter=TwitchAdapter(lambda path,params:MockResponse(200,twitch))
    page=adapter.clips()
    assert page.next_cursor=='next' and page.items[0].views==1200
    assert page.items[0].likes is None
    youtube={'items':[{'id':'v1','snippet':{'channelId':'c1','channelTitle':'Test','title':'Original','publishedAt':'2026-11-25T00:00:00Z'},'statistics':{'viewCount':'100'},'contentDetails':{'duration':'PT45S'}}]}
    clip=YouTubeAdapter(lambda *_:MockResponse(200,youtube)).clips().items[0]
    assert clip.duration==45 and clip.views==100 and clip.likes is None
    with pytest.raises(RateLimited) as caught:
        TwitchAdapter(lambda *_:MockResponse(429,{}, {'Ratelimit-Reset':'110'}),clock=lambda:100).clips()
    assert caught.value.retry_after==10
    for adapter in (TwitchAdapter(),YouTubeAdapter(),KickAdapter()):
        assert adapter.authorization()['live_tested'] is False
        with pytest.raises(ProviderError):
            adapter.clips()


def test_kick_official_channel_fixture_and_local_cache(tmp_path):
    kick=KickAdapter(lambda path,params:MockResponse(200,{'data':[{'broadcaster_user_id':42,'slug':'fixture-creator','stream':{'language':'en'}}]}))
    assert kick.creator('42').name=='fixture-creator'
    with pytest.raises(ProviderError):
        kick.creators('unverified-cursor')
    from backend.database import Database
    db=Database(tmp_path/'cache.db')
    db.migrate()
    inbox=tmp_path/'inbox';inbox.mkdir()
    (inbox/'test.mp4').write_bytes(b'original synthetic file cache test')
    first=LocalMediaProvider(inbox,allowed_root=tmp_path,db=db)
    first.clips()
    assert first.bytes_hashed>0
    second=LocalMediaProvider(inbox,allowed_root=tmp_path,db=db)
    second.clips()
    assert second.bytes_hashed==0


def test_invalid_sidecar_is_rejected_and_does_not_grant_rights(tmp_path):
    (tmp_path/'test.mp4').write_bytes(b'original test content')
    (tmp_path/'test.mp4.clipflow.json').write_text('{bad json')
    with pytest.raises(ProviderError,match='sidecar'):
        LocalMediaProvider(tmp_path).clips()


def test_synthetic_pagination_is_deterministic_and_metrics_are_labelled():
    a=SyntheticProvider(seed=7, count=135, clock=lambda: 1795564800)
    b=SyntheticProvider(seed=7, count=135, clock=lambda: 1795564800)
    first=a.clips(None,50)
    assert first==b.clips(None,50)
    assert first.next_cursor=='50'
    pages=[first,a.clips('50',50),a.clips('100',50)]
    assert sum(len(p.items) for p in pages)==135
    assert len({c.external_id for p in pages for c in p.items})==135
    assert all(c.provenance=='synthetic' for p in pages for c in p.items)
