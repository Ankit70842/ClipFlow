"""Official-API connection verification and durable publication preparation.

Public transports stay disabled until an initial configuration is explicitly approved.
Unconnected adapters are never reported as live-tested integrations.
"""
import hashlib
import json
from pathlib import Path
import re
import time
from uuid import uuid4
import zipfile
import threading
import httpx
from pydantic import Field, SecretStr
from backend.business.credentials import CredentialStore
from backend.studio.models import Strict
from backend.studio.policy import Governor
from backend.generation.campaigns import MEDIA

CATALOG={
 'instagram':{'formats':['reel','carousel'],'docs':'https://developers.facebook.com/documentation/instagram-platform/content-publishing',
    'steps':['Use an Instagram professional account. This adapter uses Instagram API with Facebook Login and a linked Facebook Page.',
        'Create a Meta developer app; request instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement and instagram_manage_insights as needed. App Review/access depends on users and ownership.',
        'Import an authorized Page token locally with the Instagram account ID. No password is requested.',
        'Meta must fetch media from a public HTTPS server. This local app does not expose localhost or buy hosting.',
        'Connect and review scopes, then test the actual account before approving public operation.'],
    'limits':'Professional accounts only; publishing quota and account authorization checked with the official API. Public media hosting needed.'},
 'facebook':{'formats':['reel','post'],'docs':'https://developers.facebook.com/documentation/video-api/guides/reels-publishing',
    'steps':['Use a Facebook Page, not a personal profile.','Create a Meta app and authorize pages_show_list, pages_read_engagement and pages_manage_posts.',
        'Import the Page access token locally and its Page ID. Complete Page Publishing Authorization if required.',
        'Page reels are public: no private test equivalent. Prepare a manual package until initial public approval.'],
    'limits':'Page Reels: 9:16,3-90 seconds,24-60fps. Official API currently limits API-published reels to30 per24h; ClipFlow is stricter.'},
 'pinterest':{'formats':['video','image'],'docs':'https://developers.pinterest.com/docs/api/v5/',
    'steps':['Create/use a Pinterest business account and developer app.','Request the required access tier and pins:write, pins:read, boards:read, user_accounts:read scopes.',
        'Import the authorized access token locally and select an owned Board ID. Record expiry; refresh requires the registered OAuth client.',
        'Videos require official /media registration/upload and a ready media_id before POST /pins. Images use an authorized image URL/base64 source.',
        'Review API access and test actual credentials before claiming publishing support.'],
    'limits':'App/access approval and Board access required; no assumed account access or paid scheduling service.'},
 'telegram':{'formats':['video','image','post'],'docs':'https://core.telegram.org/bots/api',
    'steps':['Create a bot through the official @BotFather yourself.','Add it to your own distribution channel with posting permission, or start a private chat for alerts.',
        'Import bot token and chat/channel ID through the local wizard only. Never send secrets in chat.',
        'Verify bot/chat access. Alerts are opt-in separately from public video distribution.'],
    'limits':'sendVideo currently accepts files up to50MB. Larger files use a manual/link workflow. No end-user view analytics endpoint.'},
}


class Connect(Strict):
    channel_id: str='scene-decoded'
    platform: str
    target_id: str=Field(min_length=1,max_length=100,pattern=r'^[-@a-zA-Z0-9_]+$')
    token: SecretStr
    graph_version: str=Field(default='v27.0',pattern=r'^v\d{2}\.0$')
    expires_at: float | None=Field(default=None,gt=0,allow_inf_nan=False)
    login_mode: str=Field(default='facebook',pattern=r'^(facebook|instagram)$')
    page_id: str | None=Field(default=None,pattern=r'^\d+$')
    expected_username: str | None=Field(default=None,max_length=50,pattern=r'^@?[a-zA-Z0-9_.]+$')
    client_id: str | None=Field(default=None,max_length=150)
    client_secret: SecretStr | None=Field(default=None,max_length=8192)
    refresh_token: SecretStr | None=Field(default=None,max_length=8192)
    exchange_short_token: bool=False


class OfficialError(ValueError):
    def __init__(self,status,retry_after=60):
        self.status=status;self.retry_after=min(3600,max(1,retry_after))
        super().__init__('Official API rejected the request (HTTP '+str(status)+'); check authorization/scopes')

class OfficialHTTP:
    def request(self,method,url,**kwargs):
        try:
            allow_empty=kwargs.pop('allow_empty',False)
            with httpx.Client(timeout=30,follow_redirects=False) as c:
                r=c.request(method,url,**kwargs)
                if not 200<=r.status_code<300:
                    retry=r.headers.get('Retry-After','60')
                    raise OfficialError(r.status_code,int(retry) if retry.isdigit() else 60)
                if allow_empty and not r.content: return {}
                result=r.json()
                if result.get('ok') is False: raise ValueError('Telegram rejected the request; check bot/chat permissions')
                return result
        except (httpx.HTTPError,json.JSONDecodeError):
            # Do not expose token-bearing URLs or provider error bodies.
            raise OfficialError(0) from None


class Social:
    def __init__(self,studio,http=None):
        self.studio,self.db=studio,studio.db
        self.http=http or OfficialHTTP();self.store=CredentialStore(self.db.path.parent/'credentials')
        self.lock=threading.RLock()
        self.maintenance=None

    def catalog(self):
        result=[{**v,'platform':k,'connection_state':'requires account connection','live_publishing_tested':False,
            'automatic_public_publishing':False,'checked_docs':'2026-11-26'} for k,v in CATALOG.items()]
        for item in result:
            if item['platform']=='instagram':
                item['steps']=['Switch @curiosityrendered_ to a professional Creator/Business account. Create a Meta app with Instagram API setup using Instagram Login.',
                    'Add the account as an app role/tester, accept the invitation in Instagram, and generate its authorized token. Request instagram_business_basic and instagram_business_content_publish; insights requires its additional permission.',
                    'Import the local connection JSON using channel curiosity-rendered, login_mode instagram, target_id me and expected_username curiosityrendered_. Tokens and app secrets never belong in chat.',
                    'Exchange a short token server-side, or provide the actual expiry of a long-lived token. ClipFlow renews eligible valid long-lived tokens before expiry.',
                    'Reels can upload the existing local file directly. Carousel images require public HTTPS URLs or manual fallback. Review the file and approve public configuration separately.']
                item['limits']='Professional accounts; actual publishing-limit read before upload. Local Reel upload avoids paid hosting. Carousel/manual exports preserved.'
        return result

    def verify_identity(self,body):
        token=body.token.get_secret_value()
        if len(token)<12 or len(token)>8192: raise ValueError('Invalid token size')
        auth={'Authorization':'Bearer '+token}
        if body.platform!='telegram':
            from backend.studio.social_auth import verify
            return verify(self,body)
        if body.platform=='telegram':
            if not re.fullmatch(r'\d+:[A-Za-z0-9_-]{20,}',token): raise ValueError('Invalid Telegram bot token format')
            base='https://api.telegram.org/bot'+token
            bot=self.http.request('GET',base+'/getMe')['result']
            chat=self.http.request('GET',base+'/getChat',params={'chat_id':body.target_id})['result']
            return {'bot_id':bot['id'],'chat_id':str(chat['id']),'chat_type':chat.get('type'),'name':chat.get('title',chat.get('first_name',''))}
        if body.platform in ('instagram','facebook'):
            result=self.http.request('GET',f'https://graph.facebook.com/{body.graph_version}/{body.target_id}',headers=auth,
                params={'fields':'id,username' if body.platform=='instagram' else 'id,name'})
            if str(result.get('id'))!=body.target_id: raise ValueError('Platform returned a different account identity')
            return result
        if body.platform=='pinterest':
            user=self.http.request('GET','https://api.pinterest.com/v5/user_account',headers=auth)
            board=self.http.request('GET','https://api.pinterest.com/v5/boards/'+body.target_id,headers=auth)
            if board.get('owner',{}).get('username')!=user.get('username'): raise ValueError('Select an owned Pinterest board')
            return {'username':user.get('username'),'board_id':board['id']}
        raise ValueError('Only configured official API platforms are supported')

    def connect(self,body:Connect):
        now=time.time()
        if body.exchange_short_token:
            if not body.client_secret:raise ValueError('Local app-secret import is required for token exchange')
            if body.platform=='instagram' and body.login_mode=='instagram':
                fresh=self.http.request('GET','https://graph.instagram.com/access_token',params={'grant_type':'ig_exchange_token','client_secret':body.client_secret.get_secret_value(),'access_token':body.token.get_secret_value()})
            elif body.platform=='facebook' and body.client_id:
                fresh=self.http.request('GET',f'https://graph.facebook.com/{body.graph_version}/oauth/access_token',params={'grant_type':'fb_exchange_token','client_id':body.client_id,'client_secret':body.client_secret.get_secret_value(),'fb_exchange_token':body.token.get_secret_value()})
                pages=self.http.request('GET',f'https://graph.facebook.com/{body.graph_version}/me/accounts',headers={'Authorization':'Bearer '+fresh['access_token']},params={'fields':'id,access_token,tasks','limit':100})
                page=next((p for p in pages.get('data',[]) if str(p['id'])==body.target_id and 'CREATE_CONTENT' in p.get('tasks',[])),None)
                if not page:raise ValueError('No owned Page with CREATE_CONTENT permission was returned')
                fresh={'access_token':page['access_token']}
            else:raise ValueError('Token exchange unsupported for this import; use the documented grant')
            body=body.model_copy(update={'token':SecretStr(fresh['access_token']),'expires_at':now+int(fresh['expires_in']) if fresh.get('expires_in') else None})
        if body.expires_at and body.expires_at<=now:raise ValueError('Import an unexpired authorization with its actual expiry')
        identity=self.verify_identity(body)
        config={'identity':identity,'graph_version':body.graph_version,'expires_at':body.expires_at,
            'identity_verified':True,'publish_permissions_verified':False,'live_publishing_tested':False,
            'login_mode':body.login_mode,'page_id':body.page_id,'expected_username':'curiosityrendered_' if body.platform=='instagram' and body.channel_id=='curiosity-rendered' else body.expected_username or identity.get('username'),'issued_at':now}
        if body.platform=='instagram' and body.login_mode=='instagram' and not body.expires_at:raise ValueError('Import a known-expiry long-lived Instagram token or exchange the short-lived token')
        if body.platform=='pinterest' and body.refresh_token:
            if not body.client_id or not body.client_secret or not body.expires_at:raise ValueError('Pinterest refresh needs client ID, secret and token expiry in the local file')
            config['oauth_ref']=self.store.write(json.dumps({'client_id':body.client_id,'client_secret':body.client_secret.get_secret_value(),'refresh_token':body.refresh_token.get_secret_value()}))
        if body.target_id=='me':body=body.model_copy(update={'target_id':str(identity['id'])})
        with self.db.connect() as c:
            if not c.execute('SELECT 1 FROM niche_channels WHERE id=?',(body.channel_id,)).fetchone(): raise KeyError(body.channel_id)
            old=c.execute('SELECT * FROM social_connections WHERE platform=? AND target_id=?',(body.platform,body.target_id)).fetchone()
            # Stage a fresh encrypted secret before changing the persisted reference.
            ref=self.store.write(body.token.get_secret_value());cid=old['id'] if old else str(uuid4())
            c.execute("INSERT INTO social_connections VALUES(?,?,?,?,?,?,'identity_verified',?,NULL) ON CONFLICT(platform,target_id) DO UPDATE SET channel_id=excluded.channel_id,credential_ref=excluded.credential_ref,config_json=excluded.config_json,status=excluded.status,checked_at=excluded.checked_at,last_error=NULL",
                (cid,body.channel_id,body.platform,body.target_id,ref,json.dumps(config),time.time()))
            c.execute('INSERT INTO publishing_profiles(key,channel_id) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET channel_id=excluded.channel_id,public_approved=0',('social:'+cid,body.channel_id))
        self.studio.action('social:'+cid,'Account identity verified for '+body.platform+'. Publishing scopes/account access still need a real test; public operation locked.')
        return {'id':cid,'identity':identity,'identity_verified':True,'live_publishing_tested':False}

    def credentials(self,cid):
        from backend.studio.social_auth import credentials
        return credentials(self,cid)

    def ensure_destination(self,connection,token=None):
        from backend.studio.social_auth import destination
        return destination(self,connection,token)

    def status(self):
        with self.db.connect() as c:
            connections=[dict(r) for r in c.execute('SELECT id,channel_id,platform,target_id,config_json,status,checked_at,last_error FROM social_connections')]
            outbox=[dict(r) for r in c.execute('SELECT * FROM social_outbox ORDER BY created_at DESC LIMIT 100')]
        policy=self.studio.governor.policy()
        return {'catalog':self.catalog(),'connections':connections,'outbox':outbox,'public_enabled':policy.public_enabled and not policy.dry_run}

    def prepare(self,cid,video_id,format,due_at=None):
        row,path,metadata=self.studio.verify(video_id,reviewed=True)
        with self.db.connect() as c: connection=c.execute('SELECT * FROM social_connections WHERE id=?',(cid,)).fetchone()
        if not connection: raise KeyError(cid)
        if format not in CATALOG[connection['platform']]['formats']: raise ValueError('Unsupported platform-specific format')
        if connection['channel_id']!=row['channel_id']: raise ValueError('Cross-niche account mismatch')
        from backend.pipeline.rights import RightsGate
        RightsGate(self.db).require_commercial_permission(row['source_clip_id'],platform=connection['platform'])
        qc=json.loads(row['qc_json']);duration=qc['media']['duration']
        if format in ('reel','video') and connection['platform'] in ('instagram','facebook') and (qc['media']['width'],qc['media']['height'])!=(1080,1920):
            raise ValueError('Reels package requires the vertical Short output')
        if connection['platform']=='facebook' and format=='reel' and not 3<=duration<=90: raise ValueError('Facebook Reel duration outside documented bounds')
        if connection['platform']=='facebook' and format=='reel' and not self.maintenance:
            from backend.studio.publishing import facebook_reel_audio
            facebook_reel_audio(path)
        if connection['platform']=='telegram' and format=='video' and path.stat().st_size>50*1024**2: raise ValueError('Telegram video exceeds50MB: use manual/link delivery')
        data={'title':metadata['title'],'description':metadata['description'],'disclosure':metadata['disclosure'],
            'file_hash':row['content_hash'],'manual_package_url':'/api/studio/export/'+video_id,
            'blocked':'Public configuration not approved; no API POST will be performed',
            'requirements':CATALOG[connection['platform']]['limits']}
        with self.db.connect() as c:
            prior=c.execute('SELECT s.id,s.status,s.due_at FROM social_outbox s JOIN generated_videos v ON v.id=s.video_id WHERE s.connection_id=? AND s.format=? AND v.content_hash=?',(cid,format,row['content_hash'])).fetchone()
        if prior:return dict(prior)|{'duplicate':True,'public_enabled':False}
        if self.maintenance and format in ('reel','video') and connection['platform'] in ('instagram','facebook','pinterest'):
            data['platform_audio']=self.maintenance.audio(video_id,connection['platform'])
        from backend.studio.publishing import choose_time
        if due_at is not None and due_at<time.time()+600:raise ValueError('Choose a publishing time at least ten minutes ahead')
        window=choose_time(self.db,'social:'+cid,connection['channel_id'],video_id=video_id) if due_at is None else {'due_at':due_at,'basis':'user-selected time'}
        data['schedule']=window;due_at=window['due_at'];oid=str(uuid4())
        with self.db.connect() as c:
            c.execute("INSERT OR IGNORE INTO social_outbox VALUES(?,?,?,?,?,'dry_run',?,NULL,NULL,?)",
                (oid,cid,video_id,format,due_at or time.time(),json.dumps(data),time.time()))
            actual=c.execute('SELECT id FROM social_outbox WHERE connection_id=? AND video_id=? AND format=?',(cid,video_id,format)).fetchone()[0]
        return {'id':actual,'status':'dry_run','public_enabled':False}

    def export(self,video_id,platform=None):
        _,path,metadata=self.studio.verify(video_id)
        folder=path.parent;target=MEDIA/'exports';target.mkdir(exist_ok=True)
        delivery=None
        if platform:
            from backend.studio.platform_audio import cached
            delivery=cached(self.db,video_id,platform)
            if not delivery['ready']:raise ValueError('Queue platform audio compatibility and use the package after its completion notification')
        out=target/(video_id+('-'+platform if platform else '')+'.zip')
        # Export is local preparation, not submission/publication; review flags remain in the package.
        with zipfile.ZipFile(out,'w',zipfile.ZIP_STORED) as z:
            for name in ['video.mp4','thumbnail.jpg','carousel-1.jpg','carousel-2.jpg','carousel-3.jpg',
                         'metadata.json','quality.json','manifest.json','captions.ass','transcript.json','story-plan.json','visual-assets.json','caption-alignment.json','raw-transcript.json']:
                p=folder/name
                if name=='video.mp4' and delivery:p=Path(delivery['path'])
                if p.is_file(): z.write(p,name)
            if delivery:z.writestr('delivery-compatibility.json',json.dumps(delivery,indent=2))
            z.writestr('copy-metadata.txt',metadata['title']+'\n\n'+metadata['description'])
            z.writestr('upload-checklist.txt','Review script, captions, rights, disclosures and channel identity. Public publishing locked until explicit initial approval.\nYouTube: upload PRIVATE first. Instagram/Facebook: choose Reel, public-post approval required.\nPinterest: choose the owned board; image/video format. Telegram: choose the authorized chat/channel.\nCarousel images are reviewable frames, not automatically assumed platform-ready storytelling.\n')
        return out

    def telegram_message(self,connection,text):
        if self.studio.queue.state()['state']!='running': raise InterruptedError('Automation is paused')
        if not self.studio.governor.policy().telegram_alerts: raise ValueError('Telegram alerts are opt-in')
        config=json.loads(connection['config_json'])
        if config.get('expires_at') and config['expires_at']<=time.time(): raise ValueError('Reconnect expired Telegram credentials')
        token=self.store.read(connection['credential_ref'])
        return self.http.request('POST','https://api.telegram.org/bot'+token+'/sendMessage',
            json={'chat_id':connection['target_id'],'text':text[:4000]})

    def analytics(self,cid):
        from backend.studio.social_insights import collect
        return collect(self,cid)

    def tick(self,publication=True):
        if self.studio.queue.state()['state']!='running': return
        from backend.studio.social_auth import maintenance
        maintenance(self)
        from backend.studio.social_insights import due
        due(self)
        from backend.studio.publishing import trends_due
        trends_due(self.studio)
        from backend.studio.transports import publication_tick
        if publication:publication_tick(self)
        now=time.time();week=datetime_week(now)
        with self.db.connect() as c:
            previous=c.execute('SELECT * FROM studio_runs WHERE key=?',('social-alerts',)).fetchone()
            if previous and previous['next_run']>now: return
            c.execute("INSERT INTO studio_runs VALUES('social-alerts',?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",(now+3600,))
            actions=[r[0] for r in c.execute("SELECT instruction FROM business_actions WHERE status='open' ORDER BY updated_at DESC LIMIT 10")]
            existing=c.execute('SELECT * FROM studio_reports WHERE period=?',(week,)).fetchone()
            connection=c.execute("SELECT * FROM social_connections WHERE platform='telegram' AND status='identity_verified' ORDER BY checked_at DESC LIMIT 1").fetchone()
            analytic_connection=c.execute("SELECT s.id FROM social_connections s WHERE s.platform!='telegram' AND s.status='identity_verified' AND EXISTS(SELECT 1 FROM social_outbox o WHERE o.connection_id=s.id AND o.status='published') AND NOT EXISTS(SELECT 1 FROM studio_runs r WHERE r.key='social-analytics:'||s.id AND r.next_run>?) LIMIT 1",(now,)).fetchone()
            if analytic_connection:c.execute("INSERT INTO studio_runs VALUES(?,?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",('social-analytics:'+analytic_connection['id'],now+6*3600))
        if analytic_connection:
            try:self.analytics(analytic_connection['id'])
            except Exception:self.studio.action('social-analytics:'+analytic_connection['id'],'Social analytics unavailable; check official insight scopes and account access. No metric values were fabricated.')
        from datetime import datetime,timedelta,timezone
        from decimal import Decimal
        from backend.studio.policy import IST
        local=datetime.fromtimestamp(now,IST);week_start=(local-timedelta(days=local.weekday())).replace(hour=0,minute=0,second=0,microsecond=0)
        with self.db.connect() as c:
            ledger=c.execute("SELECT currency,kind,amount FROM business_ledger WHERE simulated=0 AND created_at>=? AND created_at<?",(week_start.astimezone(timezone.utc).isoformat(),(week_start+timedelta(days=7)).astimezone(timezone.utc).isoformat())).fetchall()
        totals={}
        for item in ledger:
            currency=totals.setdefault(item['currency'],{})
            currency[item['kind']]=str(Decimal(currency.get(item['kind'],'0'))+Decimal(item['amount']))
        summary={'period':week,'week_starts_ist':week_start.isoformat(),'earnings':totals,'software_api_spend_paise':self.studio.status()['spent_paise'],
            'note':'Only ledger-recorded earnings count; views and estimates are not received income. Currencies are not converted without verified FX.'}
        with self.db.connect() as c:
            if not existing: c.execute('INSERT INTO studio_reports VALUES(?,?,NULL,?)',(week,json.dumps(summary,default=str),now))
            elif existing['sent_at'] is None: c.execute('UPDATE studio_reports SET data_json=? WHERE period=?',(json.dumps(summary,default=str),week))
        if connection and self.studio.governor.policy().telegram_alerts:
            notice_key=hashlib.sha256(json.dumps(actions).encode()).hexdigest()
            last=json.loads(previous['state_json']) if previous else {}
            if last.get('delivery')=='attempted': return
            if last.get('fingerprint')!=notice_key or not existing or existing['sent_at'] is None:
                try:
                    # Persist an ambiguous delivery before sending: do not duplicate notifications on crash/timeout.
                    with self.db.connect() as c: c.execute('UPDATE studio_runs SET state_json=? WHERE key=?',(json.dumps({'fingerprint':notice_key,'delivery':'attempted'}),'social-alerts'))
                    text='ClipFlow action required:\n'+'\n'.join(actions)
                    if not existing or existing['sent_at'] is None: text+='\nWeekly report '+week+': '+json.dumps(summary,default=str)[:1800]
                    self.telegram_message(connection,text)
                    with self.db.connect() as c:
                        c.execute('UPDATE studio_reports SET sent_at=? WHERE period=?',(now,week))
                        c.execute('UPDATE studio_runs SET state_json=? WHERE key=?',(json.dumps({'fingerprint':notice_key,'delivery':'delivered'}),'social-alerts'))
                except Exception: self.studio.action('telegram-delivery','Telegram delivery failed or is uncertain; check the bot/chat. No automatic immediate resend.')


def datetime_week(now):
    from datetime import datetime
    from backend.studio.policy import IST
    year,week,_=datetime.fromtimestamp(now,IST).isocalendar()
    return f'{year}-W{week:02}'
