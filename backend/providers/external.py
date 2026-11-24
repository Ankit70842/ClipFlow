"""Offline adapters to documented official response shapes, with injected fixtures only."""
from dataclasses import dataclass
from datetime import datetime
import re
import time
from backend.providers.models import Creator, Clip, Page, ProviderBase, ProviderError, RateLimited


@dataclass(frozen=True)
class MockResponse:
    status: int
    body: dict
    headers: dict | None=None


class OfficialAdapter(ProviderBase):
    def __init__(self,transport=None,clock=time.time):
        self.transport,self.clock=transport,clock

    def request(self,path,params):
        if self.transport is None:
            raise ProviderError('Offline adapter: authenticated live integration is not implemented')
        result=self.transport(path,params)
        if result.status==429:
            headers={k.lower():v for k,v in (result.headers or {}).items()}
            delay=headers.get('retry-after')
            if delay is None:
                delay=max(1,float(headers.get('ratelimit-reset',self.clock()+60))-self.clock())
            raise RateLimited(delay)
        if result.status!=200:
            raise ProviderError(f'Official API fixture returned HTTP {result.status}')
        if not isinstance(result.body,dict):
            raise ProviderError('Invalid official API response shape')
        return result.body

    def authorization(self):
        return {'source_access':'mock transport only' if self.transport else 'not connected',
                'commercial_reuse':'unknown','live_tested':False}


def epoch(value):
    if value is None:
        return None
    try:
        date=datetime.fromisoformat(value.replace('Z','+00:00'))
        if date.tzinfo is None:
            raise ValueError
        return date.timestamp()
    except (ValueError,AttributeError):
        raise ProviderError('Invalid API timestamp') from None


class TwitchAdapter(OfficialAdapter):
    id='twitch'
    def creators(self,cursor=None,limit=100):
        body=self.request('/helix/streams',{'first':limit,**({'after':cursor} if cursor else {})})
        try:
            return Page(tuple(Creator(external_id=r['user_id'],name=r['user_name'],category='gaming',language=r.get('language','und'),
                last_active=epoch(r.get('started_at'))) for r in body['data']),body.get('pagination',{}).get('cursor'))
        except (KeyError,TypeError,ValueError):
            raise ProviderError('Malformed Twitch stream fixture') from None

    def clips(self,cursor=None,limit=100):
        # Selector is deliberately provided by future caller; this contract fixture uses game_id.
        body=self.request('/helix/clips',{'game_id':'fixture-category','first':limit,**({'after':cursor} if cursor else {})})
        try:
            return Page(tuple(Clip(external_id=r['id'],creator=Creator(external_id=r['broadcaster_id'],name=r['broadcaster_name']),
                title=r['title'],url=r['url'],published_at=epoch(r['created_at']),duration=r.get('duration'),
                views=r.get('view_count'),provenance='external') for r in body['data']),body.get('pagination',{}).get('cursor'))
        except (KeyError,TypeError,ValueError):
            raise ProviderError('Malformed Twitch clip fixture') from None

    def recent_streams(self,external_id):
        body=self.request('/helix/videos',{'user_id':external_id,'type':'archive','first':20})
        return tuple(body.get('data',[]))


class YouTubeAdapter(OfficialAdapter):
    id='youtube'
    def creators(self,cursor=None,limit=50):
        body=self.request('/youtube/v3/search',{'part':'snippet','type':'channel','maxResults':min(limit,50),**({'pageToken':cursor} if cursor else {})})
        try:
            return Page(tuple(Creator(external_id=r['id']['channelId'],name=r['snippet']['title']) for r in body['items']),body.get('nextPageToken'))
        except (KeyError,TypeError,ValueError):
            raise ProviderError('Malformed YouTube search fixture') from None

    def clips(self,cursor=None,limit=50):
        body=self.request('/youtube/v3/videos',{'part':'snippet,statistics,contentDetails','chart':'mostPopular','maxResults':min(limit,50),**({'pageToken':cursor} if cursor else {})})
        try:
            items=[]
            for r in body['items']:
                snippet,stats=r['snippet'],r.get('statistics',{})
                duration=r.get('contentDetails',{}).get('duration','')
                match=re.fullmatch(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?',duration)
                seconds=sum(float(n or 0)*m for n,m in zip(match.groups(),(3600,60,1))) if match else None
                items.append(Clip(external_id=r['id'],creator=Creator(external_id=snippet['channelId'],name=snippet['channelTitle'],language=snippet.get('defaultLanguage','und')),
                    title=snippet['title'],url='https://www.youtube.com/watch?v='+r['id'],published_at=epoch(snippet['publishedAt']),
                    duration=seconds or None,views=stats.get('viewCount'),likes=stats.get('likeCount'),comments=stats.get('commentCount')))
            return Page(tuple(items),body.get('nextPageToken'))
        except (KeyError,TypeError,ValueError):
            raise ProviderError('Malformed YouTube video fixture') from None


class KickAdapter(OfficialAdapter):
    id='kick'
    def creators(self,cursor=None,limit=100):
        if cursor:
            raise ProviderError('Kick fixture pagination capability is not verified')
        body=self.request('/public/v1/livestreams',{'limit':min(limit,100)})
        try:
            return Page(tuple(Creator(external_id=str(r['broadcaster_user_id']),name=r.get('slug') or str(r['broadcaster_user_id']),
                language=r.get('language','und'),last_active=epoch(r.get('started_at'))) for r in body['data']))
        except (KeyError,TypeError,ValueError):
            raise ProviderError('Malformed Kick livestream fixture') from None

    def creator(self,external_id):
        body=self.request('/public/v1/channels',{'broadcaster_user_id':[external_id]})
        try:
            row=body['data'][0] if body['data'] else None
            return Creator(external_id=str(row['broadcaster_user_id']),name=row['slug'],language=row.get('stream',{}).get('language','und')) if row else None
        except (KeyError,TypeError,ValueError):
            raise ProviderError('Malformed Kick channel fixture') from None

    def clips(self,cursor=None,limit=100):
        raise ProviderError('Official Kick clip discovery capability is not verified; no private endpoint fallback')
