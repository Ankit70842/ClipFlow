"""Official request contracts; live transport is deliberately unavailable in this milestone."""
from urllib.parse import urlsplit
from backend.business.models import public_url


class LivePublishingDisabled(Exception):
    pass


class MockPublisher:
    def __init__(self,platform):
        if platform not in ('youtube','instagram'):
            raise ValueError('Unsupported platform')
        self.platform=platform

    def publish(self,video_id,metadata,idempotency_key):
        return {'external_id':'mock-'+idempotency_key,'url':f'https://simulation.invalid/{self.platform}/{idempotency_key}',
                'simulation':True,'platform':self.platform,'video_id':video_id}


class YouTubeContract:
    scope='https://www.googleapis.com/auth/youtube.upload'
    docs='https://developers.google.com/youtube/data/reference/rest/v3/videos/insert'

    def plan(self,metadata,publish_at=None):
        status={'privacyStatus':'private','selfDeclaredMadeForKids':False,'containsSyntheticMedia':True}
        if publish_at:
            status['publishAt']=publish_at
        return {'method':'POST','url':'https://www.googleapis.com/upload/youtube/v3/videos',
            'query':{'uploadType':'resumable','part':'snippet,status,paidProductPlacementDetails'},
            'headers':{'X-Upload-Content-Type':'video/mp4'},
            'json':{'snippet':{'title':metadata['title'],'description':metadata['description'],'tags':[t.lstrip('#') for t in metadata.get('hashtags',[])]},
                    'status':status,'paidProductPlacementDetails':{'hasPaidProductPlacement':True}},
            'authorization':'OAuth bearer from encrypted credential reference; never logged',
            'next':'Use Location for resumable binary upload; confirm processing before marking published',
            'notes':'Shorts classification is server-side. Current insert docs no longer impose a universal private-only rule on unverified projects; actual quota, channel authorization and private-test results must be checked.'}

    def publish(self,*args,**kwargs):
        raise LivePublishingDisabled('Live YouTube publishing is disabled')


class InstagramContract:
    scopes=['instagram_business_basic','instagram_business_content_publish']
    docs='https://developers.facebook.com/documentation/instagram-platform/content-publishing'

    def plan(self,ig_id,metadata,public_video_url,api_version):
        public_url(public_video_url)
        if not ig_id.isdigit() or not __import__('re').fullmatch(r'v\d+\.\d+',api_version):
            raise ValueError('Use an IG professional account ID and explicit supported API version')
        host=urlsplit(public_video_url).hostname
        if host in ('localhost','127.0.0.1'):
            raise ValueError('Instagram must fetch media from a public HTTPS host')
        base=f'https://graph.instagram.com/{api_version}'
        return {'create':{'method':'POST','url':base+'/'+ig_id+'/media','json':{'media_type':'REELS','video_url':public_video_url,'caption':metadata['description'],'share_to_feed':True}},
            'poll':{'method':'GET','url':base+'/{container_id}','query':{'fields':'status_code'},'require':'FINISHED'},
            'publish':{'method':'POST','url':base+'/'+ig_id+'/media_publish','json':{'creation_id':'{container_id}'}},
            'limits':{'method':'GET','url':base+'/'+ig_id+'/content_publishing_limit','query':{'fields':'config,quota_usage'}},
            'authorization':'Instagram User token from encrypted credential reference',
            'notes':'Instagram Login route needs a professional account; no Facebook Page is universally required. Public media hosting and approved app permissions are prerequisites.'}

    def publish(self,*args,**kwargs):
        raise LivePublishingDisabled('Live Instagram publishing is disabled')


class MarketplaceSubmission:
    def submit(self,*args,**kwargs):
        raise LivePublishingDisabled('No verified creator-submission API permission; use the manual campaign portal')
