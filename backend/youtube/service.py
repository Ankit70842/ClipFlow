import base64
from datetime import datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import urlencode,urlsplit
from uuid import uuid4
from backend.business.credentials import CredentialStore
from backend.business.intelligence import terms_hash
from backend.business.models import Account
from backend.generation.campaigns import ROOT,Campaign
from backend.pipeline.rights import RightsGate
from backend.studio.policy import configured_owner_email,require_owner_email
from backend.workers.queue import timestamp
from backend.youtube.http import GoogleHTTP,APIError

SCOPES=['https://www.googleapis.com/auth/youtube.upload','https://www.googleapis.com/auth/youtube.readonly','https://www.googleapis.com/auth/yt-analytics.readonly']
SCHEDULE_SCOPE='https://www.googleapis.com/auth/youtube.force-ssl'
MONEY_SCOPE='https://www.googleapis.com/auth/yt-analytics-monetary.readonly'
ACK='I approve unattended public YouTube publishing for this channel and reviewed campaign configuration'


class YouTube:
    def __init__(self,db,queue,business,port=8765,http=None,clock=time.time):
        self.db,self.queue,self.business,self.port=db,queue,business,port
        self.http,self.clock=http or GoogleHTTP(),clock
        self.store=CredentialStore(db.path.parent/'credentials')
        self.lock=threading.RLock()
        self.maintenance=None

    def notice(self,key,title,details):
        with self.db.connect() as conn:
            conn.execute('''INSERT INTO intervention_notices VALUES(?,?,?,?,?,?,?) ON CONFLICT(dedupe_key) DO UPDATE SET
                details=excluded.details,status='open',updated_at=excluded.updated_at''',(str(uuid4()),key,title,details,'open',self.clock(),self.clock()))

    def resolve(self,key):
        with self.db.connect() as conn: conn.execute("UPDATE intervention_notices SET status='resolved',updated_at=? WHERE dedupe_key=?",(self.clock(),key))

    def import_client(self,data):
        if not isinstance(data,dict) or set(data)!={'installed'}: raise ValueError('Import the downloaded Google Desktop app JSON, not a Web app or service account')
        app=data['installed']
        if not isinstance(app,dict) or any(not isinstance(app.get(k),str) or not app[k].strip() for k in ('client_id','client_secret','project_id')): raise ValueError('Desktop OAuth client fields must be nonempty strings')
        if not isinstance(app,dict) or not re.fullmatch(r'[\w.-]+\.apps\.googleusercontent\.com',app.get('client_id','')) or not app.get('client_secret') or not app.get('project_id'):
            raise ValueError('Desktop OAuth JSON is missing client_id, client_secret or project_id')
        if app.get('token_uri')!='https://oauth2.googleapis.com/token' or app.get('auth_uri')!='https://accounts.google.com/o/oauth2/auth':
            raise ValueError('Unexpected OAuth endpoints in imported file')
        if len(json.dumps(data))>32768: raise ValueError('OAuth file too large')
        with self.lock,self.db.connect() as conn:
            old=conn.execute('SELECT * FROM youtube_app').fetchone()
            if old:
                previous=json.loads(self.store.read(old['credential_ref']))
                if previous['client_id']!=app['client_id'] and conn.execute("SELECT 1 FROM youtube_connections WHERE status!='disconnected'").fetchone():
                    ref=self.store.write(json.dumps(app))
                    conn.execute('INSERT INTO youtube_pending_app VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET credential_ref=excluded.credential_ref,project_id=excluded.project_id,imported_at=excluded.imported_at',(ref,app['project_id'],self.clock()))
                    return {'imported':True,'staged':True,'project_id':app['project_id'],'current_connection_preserved':True,'next':'Authorize the staged owner-only client with your personal account; activation happens only after a successful callback'}
                self.store.replace(old['credential_ref'],json.dumps(app));ref=old['credential_ref']
            else: ref=self.store.write(json.dumps(app))
            conn.execute('INSERT INTO youtube_app VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET credential_ref=excluded.credential_ref,project_id=excluded.project_id,imported_at=excluded.imported_at',(ref,app['project_id'],self.clock()))
        return {'imported':True,'project_id':app['project_id'],'secrets_returned':False}

    def app(self):
        with self.db.connect() as conn: row=conn.execute('SELECT * FROM youtube_app').fetchone()
        if not row: raise ValueError('Import your Google Desktop OAuth client JSON locally first')
        return row,json.loads(self.store.read(row['credential_ref']))

    def start_oauth(self,scheduling=False,channel_id='scene-decoded',monetary=False):
        app_row,app=self.app()
        with self.db.connect() as conn:
            pending=conn.execute('SELECT * FROM youtube_pending_app').fetchone()
            production=conn.execute('SELECT enabled FROM production_settings').fetchone()[0]
        if pending: app_row,app=pending,json.loads(self.store.read(pending['credential_ref']))
        with self.lock,self.db.connect() as conn:
            if not conn.execute('SELECT 1 FROM niche_channels WHERE id=?',(channel_id,)).fetchone():raise ValueError('Select an existing niche channel')
            if scheduling and not conn.execute('SELECT 1 FROM youtube_uploads WHERE verified_private_at IS NOT NULL').fetchone():
                raise ValueError('Complete a verified private test before requesting public scheduling permission')
            for r in conn.execute('SELECT verifier_ref FROM oauth_sessions WHERE expires_at<? OR consumed=1',(self.clock(),)).fetchall(): self.store.delete(r[0])
            conn.execute('DELETE FROM oauth_sessions WHERE expires_at<? OR consumed=1',(self.clock(),))
            if conn.execute('SELECT count(*) FROM oauth_sessions').fetchone()[0]>=10: raise ValueError('Too many pending authorizations')
            state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(48)
            redirect=f'http://127.0.0.1:{self.port}/oauth/callback'
            scopes=SCOPES+([SCHEDULE_SCOPE] if scheduling else [])+([MONEY_SCOPE] if monetary else [])
            if production: scopes+=['openid','email']
            ref=self.store.write(json.dumps({'verifier':verifier,'app_ref':app_row['credential_ref'],'scopes':scopes,'channel_id':channel_id}))
            conn.execute('INSERT INTO oauth_sessions VALUES(?,?,?,?,?,0)',(hashlib.sha256(state.encode()).hexdigest(),'youtube_live',ref,redirect,self.clock()+600))
        params={'client_id':app['client_id'],'redirect_uri':redirect,'response_type':'code','scope':' '.join(scopes),'state':state,'access_type':'offline','prompt':'consent','include_granted_scopes':'true',
            'code_challenge':base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('='),'code_challenge_method':'S256'}
        if configured_owner_email():
            params['login_hint']=configured_owner_email()
        return {'authorization_url':'https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(params),'expires_in':600}

    def callback(self,state,code=None,error=None):
        key=hashlib.sha256(state.encode()).hexdigest()
        with self.lock:
            with self.db.connect() as conn:
                conn.execute('BEGIN IMMEDIATE')
                s=conn.execute("SELECT * FROM oauth_sessions WHERE state_hash=? AND platform='youtube_live'",(key,)).fetchone()
                if not s or s['consumed'] or s['expires_at']<self.clock(): raise ValueError('OAuth state expired, mismatched or replayed; reconnect from the wizard')
                material=json.loads(self.store.read(s['verifier_ref']))
                conn.execute('UPDATE oauth_sessions SET consumed=1 WHERE state_hash=?',(key,));conn.commit()
            self.store.delete(s['verifier_ref'])
            if error or not code: raise ValueError('Google authorization was declined or incomplete; reconnect when ready')
            app=json.loads(self.store.read(material['app_ref']))
            _,_,token=self.http.request('POST','https://oauth2.googleapis.com/token',form={'client_id':app['client_id'],'client_secret':app['client_secret'],'code':code,'code_verifier':material['verifier'],'redirect_uri':s['redirect_uri'],'grant_type':'authorization_code'})
            granted=token.get('scope','').split()
            if not all(scope in granted for scope in SCOPES): raise ValueError('Required upload/read/analytics scopes were not granted; reconnect and approve all requested permissions')
            if not token.get('access_token'): raise ValueError('Google did not return an access token')
            email=None
            with self.db.connect() as conn: production=conn.execute('SELECT enabled FROM production_settings').fetchone()[0]
            if production:
                if not any(v in granted for v in ('email','https://www.googleapis.com/auth/userinfo.email')):
                    raise ValueError('Personal account identity scope missing; reconnect using the updated wizard')
                _,_,identity=self.http.request('GET','https://openidconnect.googleapis.com/v1/userinfo',token=token['access_token'])
                email=identity.get('email','').lower()
                if email!=require_owner_email() or not identity.get('email_verified'):
                    raise ValueError('Only the verified CLIPFLOW_OWNER_EMAIL account is allowed; existing credentials retained')
            _,_,channels=self.http.request('GET','https://www.googleapis.com/youtube/v3/channels',token=token['access_token'],params={'part':'snippet,status,contentDetails','mine':'true'})
            if len(channels.get('items',[]))!=1: raise ValueError('Select exactly one YouTube channel in Google authorization; create a channel in YouTube first if none exists')
            channel=channels['items'][0];channel_id=channel['id'];title=channel['snippet']['title']
            with self.db.connect() as conn:
                old=conn.execute('SELECT * FROM youtube_connections WHERE channel_id=?',(channel_id,)).fetchone()
                if not token.get('refresh_token') and old and old['app_ref']==material['app_ref']:
                    token['refresh_token']=json.loads(self.store.read(old['token_ref'])).get('refresh_token')
                if not token.get('refresh_token'): raise ValueError('No offline refresh token returned; reconnect with consent')
                token['expires_at']=self.clock()+min(int(token.get('expires_in',3600)),86400)
                token['granted_at']=self.clock()
                if token.get('refresh_token_expires_in'):token['refresh_expires_at']=self.clock()+int(token['refresh_token_expires_in'])
                ref=self.store.write(json.dumps(token))
                aid=self.business.save_account(Account(platform='youtube',label='YouTube '+channel_id,status='eligible',mode='manual',evidence='Google channels.list verified ownership; individual campaign eligibility must still be confirmed'))['id']
                cid=old['id'] if old else str(uuid4())
                conn.execute('BEGIN IMMEDIATE')
                conn.execute('''INSERT INTO youtube_connections(id,channel_id,title,token_ref,scopes_json,status,channel_json,checked_at,analytics_at,last_error,account_id) VALUES(?,?,?,?,?,'connected',?,?,0,NULL,?) ON CONFLICT(channel_id) DO UPDATE SET
                    title=excluded.title,token_ref=excluded.token_ref,scopes_json=excluded.scopes_json,status='connected',channel_json=excluded.channel_json,checked_at=excluded.checked_at,last_error=NULL''',
                    (cid,channel_id,title,ref,json.dumps(granted),json.dumps(channel),self.clock(),aid))
                conn.execute('UPDATE youtube_connections SET app_ref=?,account_email=? WHERE id=?',(material['app_ref'],email,cid))
                conn.execute('INSERT OR IGNORE INTO publishing_profiles(key,channel_id) VALUES(?,?)',('youtube:'+cid,material.get('channel_id','scene-decoded')))
                conn.execute('UPDATE publishing_profiles SET public_approved=0 WHERE key=?',('youtube:'+cid,))
                conn.execute('INSERT INTO youtube_app VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET credential_ref=excluded.credential_ref,project_id=excluded.project_id,imported_at=excluded.imported_at',(material['app_ref'],app['project_id'],self.clock()))
                conn.execute('DELETE FROM youtube_pending_app WHERE credential_ref=?',(material['app_ref'],))
                conn.execute('UPDATE youtube_policy SET public_enabled=0')
                declared=conn.execute('SELECT mode FROM oauth_audience WHERE app_ref=?',(material['app_ref'],)).fetchone()
                if declared and declared['mode'] in ('personal','production') and email==configured_owner_email() and (not token.get('refresh_expires_at') or token['refresh_expires_at']>self.clock()+7*86400):
                    conn.execute("UPDATE intervention_notices SET status='resolved',updated_at=? WHERE dedupe_key='oauth-longevity'",(self.clock(),))
                conn.commit()
            self.resolve('youtube-auth:'+cid)
        return {'connected':True,'channel_id':channel_id,'title':title,'public_enabled':False}

    def connection(self,cid):
        with self.db.connect() as conn: row=conn.execute('SELECT * FROM youtube_connections WHERE id=?',(cid,)).fetchone()
        if not row: raise KeyError(cid)
        if row['status']!='connected': raise ValueError('Reconnect this YouTube channel')
        return row

    def token(self,cid):
        with self.lock:
            row=self.connection(cid);token=json.loads(self.store.read(row['token_ref']))
            if token.get('refresh_expires_at') and token['refresh_expires_at']<=self.clock():
                self.invalidate(cid,'Offline grant expired; complete supported owner-only OAuth migration and reconnect')
                raise ValueError('Refresh authorization expired; reconnect locally')
            if token.get('expires_at',0)<=self.clock()+90:
                app=json.loads(self.store.read(row['app_ref'])) if row['app_ref'] else self.app()[1]
                try:
                    _,_,fresh=self.http.request('POST','https://oauth2.googleapis.com/token',form={'client_id':app['client_id'],'client_secret':app['client_secret'],'refresh_token':token['refresh_token'],'grant_type':'refresh_token'})
                except APIError as error:
                    if error.code in (400,401): self.invalidate(cid,'OAuth refresh rejected; reconnect your Google account')
                    raise
                if not fresh.get('access_token'): raise ValueError('Refresh did not return an access token')
                token.update(fresh);token['expires_at']=self.clock()+int(fresh.get('expires_in',3600));self.store.replace(row['token_ref'],json.dumps(token))
            return token['access_token']

    def invalidate(self,cid,reason):
        with self.db.connect() as conn:
            conn.execute("UPDATE youtube_connections SET status='reauth_required',last_error=? WHERE id=?",(reason,cid))
            conn.execute('UPDATE youtube_policy SET public_enabled=0 WHERE connection_id=?',(cid,))
        self.notice('youtube-auth:'+cid,'Reconnect YouTube',reason)

    def api(self,cid,method,url,operation,**kwargs):
        try:
            result=self.http.request(method,url,token=self.token(cid),**kwargs)
            code=result[0];reason=None
        except APIError as error:
            code,reason=error.code,error.reason
            if code==401: self.invalidate(cid,'YouTube authorization expired or revoked; reconnect')
            if reason in ('quotaExceeded','dailyLimitExceeded','uploadLimitExceeded'):
                self.notice('youtube-quota','YouTube quota needs attention','Google rejected a request: '+reason+'. Check the actual project Quotas page; no remaining allowance can be inferred locally.')
            raise
        finally:
            if 'code' in locals():
                with self.db.connect() as conn:
                    conn.execute('INSERT INTO youtube_calls VALUES(?,?,?,?,?)',(str(uuid4()),operation,code,reason,self.clock()))
                    conn.execute('DELETE FROM youtube_calls WHERE called_at<?',(self.clock()-30*86400,))
        return result

    def disconnect(self,cid):
        with self.lock,self.db.connect() as conn:
            row=conn.execute('SELECT * FROM youtube_connections WHERE id=?',(cid,)).fetchone()
            if not row: raise KeyError(cid)
            # Delete local credentials even offline. Google-side grant revocation is available through the linked account-security page.
            self.store.delete(row['token_ref'])
            conn.execute("UPDATE youtube_connections SET status='disconnected' WHERE id=?",(cid,))
            conn.execute("UPDATE business_accounts SET status='revoked' WHERE id=?",(row['account_id'],))
            conn.execute('UPDATE youtube_policy SET public_enabled=0')
            conn.execute("UPDATE youtube_uploads SET status='blocked',last_error='Channel disconnected' WHERE connection_id=? AND status NOT IN('private','public','cancelled')",(cid,))
        return {'disconnected':True,'google_grant_revocation':'https://myaccount.google.com/permissions'}

    def status(self):
        with self.db.connect() as conn:
            app=conn.execute('SELECT project_id,imported_at FROM youtube_app').fetchone()
            accounts=[dict(r) for r in conn.execute('SELECT id,channel_id,title,status,scopes_json,checked_at,last_error,account_id,account_email FROM youtube_connections')]
            pending=conn.execute('SELECT project_id,imported_at FROM youtube_pending_app').fetchone()
            uploads=[dict(r) for r in conn.execute('''SELECT id,connection_id,video_id,opportunity_id,delivery_id,status,youtube_id,offset_bytes,publish_at,publish_requested,
                attempts,verified_private_at,last_error,created_at,updated_at FROM youtube_uploads ORDER BY created_at DESC LIMIT 100''')]
            policy=dict(conn.execute('SELECT * FROM youtube_policy').fetchone())
            calls=[dict(r) for r in conn.execute('SELECT operation,code,reason,called_at FROM youtube_calls ORDER BY called_at DESC LIMIT 20')]
            niches=[dict(r) for r in conn.execute('SELECT id,name FROM niche_channels')]
            for account in accounts:
                extra=conn.execute('SELECT a.mode,a.evidence FROM oauth_audience a JOIN youtube_connections y ON y.app_ref=a.app_ref WHERE y.id=?',(account['id'],)).fetchone()
                account['audience_mode']=extra['mode'] if extra else 'unconfirmed'
                account['audience_setting_verified_by_api']=False
                from backend.studio.publishing import profile
                account['publishing_profile']=profile(self.db,'youtube:'+account['id']).model_dump()
        return {'app':dict(app) if app else None,'pending_app':dict(pending) if pending else None,'connections':accounts,'uploads':uploads,'policy':policy,'recent_calls':calls,'niches':niches,
            'oauth_longevity':'Testing authorizations expire after seven days. Create a new owner-only Personal-mode Desktop client, import it locally, then reconnect. Existing credentials are retained until the new authorization succeeds.',
            'personal_mode_url':'https://console.cloud.google.com/auth/overview/personal',
            'actual_project_quota':'Unknown until checked in Google Cloud; local calls do not include other applications or project users',
            'documented_default':'Official docs checked 2026-11-25: 100 videos.insert calls/day in the Video Uploads bucket; actual project allocation may differ',
            'quota_url':f'https://console.cloud.google.com/apis/api/youtube.googleapis.com/quotas?project={app["project_id"]}' if app else 'https://console.cloud.google.com/apis/dashboard',
            'public_restriction':'Current videos.insert docs say unverified projects are not universally private-only. Actual upload/channel restrictions remain untested until a private request succeeds. Public permission is separately locked here.'}

    def video(self,conn,vid,oid=None):
        if conn.execute('SELECT 1 FROM original_artifacts WHERE video_id=?',(vid,)).fetchone():
            if oid: raise ValueError('Owned original videos must not be relabelled as campaign footage')
            from backend.studio.service import Studio
            return Studio(self.db,self.queue,self.business).verify(vid,reviewed=True)
        row=conn.execute('''SELECT v.*,a.qc_json,a.metadata_json,r.template_json,c.synthetic,m.provenance FROM generated_videos v
            JOIN video_artifacts a ON a.video_id=v.id JOIN render_jobs r ON r.job_id=v.job_id JOIN source_clips c ON c.id=v.source_clip_id
            LEFT JOIN discovered_metadata m ON m.clip_id=c.id WHERE v.id=?''',(vid,)).fetchone()
        if not row: raise ValueError('Select a completed generated video')
        production=conn.execute('SELECT enabled FROM production_settings').fetchone()[0]
        if production and (row['synthetic'] or row['provenance'] in ('synthetic','validation')): raise ValueError('Synthetic/validation sources cannot enter production publishing')
        template=Campaign.model_validate_json(row['template_json'])
        if not oid and (conn.execute('SELECT 1 FROM business_assignments WHERE clip_id=?',(row['source_clip_id'],)).fetchone() or conn.execute('SELECT 1 FROM render_jobs r JOIN business_opportunities o ON o.generation_campaign_id=r.campaign_id WHERE r.job_id=?',(row['job_id'],)).fetchone()):
            raise ValueError('Campaign footage cannot be relabelled as an owned-content test; select its actual campaign')
        RightsGate(self.db).require_commercial_permission(row['source_clip_id'],template.commentary,'youtube')
        qc=json.loads(row['qc_json'])
        if not qc.get('passed'): raise ValueError('Video QC did not pass')
        if oid:
            _,o,_,metadata=self.business.verify_video(conn,oid,vid)
            if o.simulation: raise ValueError('Simulation campaigns cannot use live uploading')
        else: metadata=json.loads(row['metadata_json'])
        path=(ROOT/row['media_path']).resolve()
        if not path.is_relative_to((ROOT/'media/generated').resolve()) or not path.is_file(): raise ValueError('Generated file missing or unsafe')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=row['content_hash']: raise ValueError('Video changed since QC/review')
        return row,path,metadata

    def enqueue(self,cid,vid,evidence,made_for_kids,altered_media,paid_promotion,oid=None):
        connection=self.connection(cid)
        from backend.production import enabled
        with self.db.connect() as c:
            if enabled(c) and connection['account_email']!=configured_owner_email():
                raise ValueError('Confirm the existing channel matches CLIPFLOW_OWNER_EMAIL, or reconnect through the owner-only wizard before uploading')
        if not evidence.strip(): raise ValueError('Review the video, source rights, captions, editorial accuracy and disclosures before approving a private upload')
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row,path,metadata=self.video(conn,vid,oid)
            from backend.studio.publishing import profile
            original=conn.execute('SELECT channel_id FROM original_artifacts WHERE video_id=?',(vid,)).fetchone()
            if original and original[0]!=profile(self.db,'youtube:'+cid).channel_id:raise ValueError('Independent YouTube channel/niche mismatch')
            old=conn.execute('SELECT id FROM youtube_uploads WHERE connection_id=? AND video_id=?',(cid,vid)).fetchone()
            if old: return {'id':old[0],'duplicate':True}
            if conn.execute('SELECT count(*) FROM youtube_uploads').fetchone()[0]>=10000: raise ValueError('Upload record limit reached')
            if not metadata.get('title') or len(metadata['title'])>100 or len(metadata.get('description',''))>5000: raise ValueError('YouTube title/description length is invalid')
            if oid:
                _,o=self.business._op(conn,oid);fingerprint=terms_hash(o)
                if not paid_promotion: raise ValueError('Sponsored campaign upload must declare paid promotion')
                limit=1 if o.marketplace=='musubi' else o.max_submissions
                if limit and conn.execute("SELECT count(DISTINCT video_id) FROM youtube_uploads WHERE opportunity_id=? AND status!='cancelled'",(oid,)).fetchone()[0]>=limit:
                    raise ValueError('Campaign clip limit reached')
                conn.execute('INSERT OR IGNORE INTO business_assignments VALUES(?,?,?,?)',(row['source_clip_id'],oid,o.sponsor or oid,timestamp()))
            else: fingerprint=None
            uid=str(uuid4());now=self.clock()
            conn.execute('''INSERT INTO youtube_uploads(id,connection_id,video_id,opportunity_id,file_hash,metadata_json,terms_hash,review_evidence,made_for_kids,altered_media,paid_promotion,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',(uid,cid,vid,oid,row['content_hash'],json.dumps(metadata),fingerprint,evidence,int(made_for_kids),int(altered_media),int(paid_promotion),now,now))
            conn.commit()
        return {'id':uid,'privacy':'private','duplicate':False}

    def guard(self,u,public=False):
        if self.queue.state()['state']!='running': raise InterruptedError('Automation is paused or emergency-stopped')
        connection=self.connection(u['connection_id'])
        with self.db.connect() as conn:
            current=conn.execute('SELECT status FROM youtube_uploads WHERE id=?',(u['id'],)).fetchone()
            if not current or current[0] in ('cancelled','blocked'): raise InterruptedError('Upload cancelled or blocked')
            row,path,metadata=self.video(conn,u['video_id'],u['opportunity_id'])
            from backend.studio.publishing import profile
            configured=profile(self.db,'youtube:'+u['connection_id'])
            artifact=conn.execute('SELECT channel_id FROM original_artifacts WHERE video_id=?',(u['video_id'],)).fetchone()
            if artifact and artifact[0]!=configured.channel_id:raise ValueError('Scheduled YouTube channel/niche mismatch')
            if row['content_hash']!=u['file_hash']: raise ValueError('Upload approval no longer matches this video')
            if u['opportunity_id']:
                _,o=self.business._op(conn,u['opportunity_id'])
                reasons=self.business.gate(o)
                if reasons: raise ValueError('; '.join(reasons))
                if terms_hash(o)!=u['terms_hash']: raise ValueError('Campaign terms changed; review and prepare a new upload approval')
                account=conn.execute('SELECT * FROM business_accounts WHERE id=?',(connection['account_id'],)).fetchone()
                if account['status']!='eligible' or account['country'] not in o.countries and 'ALL' not in o.countries or 'youtube' not in o.platforms: raise ValueError('YouTube account is not eligible for this campaign')
            if public:
                policy=conn.execute('SELECT * FROM youtube_policy').fetchone()
                original=conn.execute('SELECT 1 FROM original_artifacts WHERE video_id=?',(u['video_id'],)).fetchone()
                per_account=conn.execute('SELECT public_approved FROM publishing_profiles WHERE key=?',('youtube:'+u['connection_id'],)).fetchone()
                approved=bool(per_account[0]) if per_account else policy['connection_id']==u['connection_id']
                if not policy['public_enabled'] or not approved or not (u['opportunity_id'] or original) or not u['verified_private_at']:
                    raise ValueError('Public publishing requires explicit initial approval, a verified private test and a reviewed real campaign')
                from backend.production import enabled
                if enabled(conn):
                    from backend.studio.policy import Governor
                    p=Governor(self.db).policy()
                    if p.dry_run or not p.public_enabled: raise ValueError('Global public operation remains locked')
                if SCHEDULE_SCOPE not in json.loads(connection['scopes_json']): raise ValueError('Reconnect with the optional scheduling permission before public publishing')
                if u['opportunity_id'] and u['publish_at'] and u['publish_at']>=o.deadline.timestamp(): raise ValueError('Publication would occur after the campaign deadline')
        delivery=json.loads(u['metadata_json']).get('_platform_audio')
        if delivery:
            from backend.studio.platform_audio import cached
            result=cached(self.db,u['video_id'],'youtube')
            if not result['ready'] or result['delivery_hash']!=delivery['delivery_hash']:raise ValueError('Pinned YouTube delivery derivative changed or is missing')
            path=Path(result['path'])
        return path,metadata

    def patch(self,uid,**fields):
        fields['updated_at']=self.clock()
        with self.db.connect() as conn: conn.execute('UPDATE youtube_uploads SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',(*fields.values(),uid))

    def approve_public(self,cid,test_id,evidence,quota_evidence,ack,daily_limit=1):
        if ack!=ACK or not evidence.strip() or not quota_evidence.strip(): raise ValueError('Explicit initial configuration approval and actual quota evidence are required')
        connection=self.connection(cid)
        if SCHEDULE_SCOPE not in json.loads(connection['scopes_json']): raise ValueError('Reconnect with optional scheduling permission first')
        with self.db.connect() as conn:
            test=conn.execute('SELECT * FROM youtube_uploads WHERE id=? AND connection_id=?',(test_id,cid)).fetchone()
            if not test or not test['verified_private_at']: raise ValueError('A successfully processed, verified private upload on this channel is required')
            conn.execute('UPDATE youtube_policy SET public_enabled=1,connection_id=?,private_test_id=?,evidence=?,quota_evidence=?,daily_upload_limit=?,approved_at=?',(cid,test_id,evidence,quota_evidence,min(20,max(1,daily_limit)),self.clock()))
            conn.execute('UPDATE publishing_profiles SET public_approved=1,approval_json=? WHERE key=?',(json.dumps({'private_test_id':test_id,'evidence':evidence,'quota_evidence':quota_evidence,'approved_at':self.clock()}),'youtube:'+cid))
            p=json.loads(conn.execute('SELECT config_json FROM studio_policy').fetchone()[0]);p.update(public_enabled=True,dry_run=False)
            conn.execute('UPDATE studio_policy SET config_json=?',(json.dumps(p),))
        return {'public_enabled':True,'channel_id':connection['channel_id']}

    def request_public(self,uid,publish_at):
        with self.db.connect() as conn:
            u=conn.execute('SELECT * FROM youtube_uploads WHERE id=?',(uid,)).fetchone()
            if not u: raise KeyError(uid)
        if u['status']!='private' or not u['youtube_id']: raise ValueError('Only a verified private video can be scheduled')
        candidate=dict(u)|{'publish_at':publish_at}
        self.guard(candidate,True)
        if publish_at is not None and publish_at<=self.clock()+600: raise ValueError('Schedule at least ten minutes ahead')
        self.patch(uid,publish_at=publish_at,publish_requested=1,status='publish_pending',available_at=publish_at or 0,last_error=None)
        return {'queued':True,'scheduler':'persistent local schedule; application must be running at the due time'}

    def cancel(self,uid):
        with self.db.connect() as conn:
            u=conn.execute('SELECT * FROM youtube_uploads WHERE id=?',(uid,)).fetchone()
            if not u: raise KeyError(uid)
            if u['status'] in ('scheduled','public'): raise ValueError('Use YouTube Studio to cancel an already accepted server-side schedule or change visibility; stopping ClipFlow cannot recall a YouTube schedule')
        self.patch(uid,status='cancelled',publish_requested=0)
        return {'cancelled':True,'note':'An in-flight request may finish; check the channel before attempting another upload'}

    def retry(self,uid):
        with self.db.connect() as conn: u=conn.execute('SELECT * FROM youtube_uploads WHERE id=?',(uid,)).fetchone()
        if not u: raise KeyError(uid)
        if u['status'] not in ('blocked','failed'): raise ValueError('Only blocked/failed uploads can be retried')
        if u['initiated_at'] and not u['session_ref'] and not u['youtube_id']: raise ValueError('Upload initiation outcome is uncertain; inspect YouTube Studio before resolving to avoid duplicates')
        self.patch(uid,status='processing' if u['youtube_id'] else 'resuming' if u['session_ref'] else 'queued',attempts=0,available_at=0,last_error=None)
        self.resolve('youtube-upload:'+uid)
        return {'retry_queued':True}

    def resolve_uncertain(self,uid,youtube_id,confirmed_absent,evidence):
        if len(evidence.strip())<10: raise ValueError('Record your YouTube Studio verification evidence')
        with self.db.connect() as conn: u=conn.execute('SELECT * FROM youtube_uploads WHERE id=?',(uid,)).fetchone()
        if not u or u['status'] not in ('blocked','failed') or u['youtube_id']: raise ValueError('Only an unresolved interrupted upload can be reconciled')
        if youtube_id:
            if not re.fullmatch(r'[\w-]{11}',youtube_id): raise ValueError('Enter the eleven-character YouTube video ID, not a URL or token')
            _,_,result=self.api(u['connection_id'],'GET','https://www.googleapis.com/youtube/v3/videos','videos.list',params={'part':'snippet,status,processingDetails','id':youtube_id})
            items=result.get('items',[])
            if len(items)!=1 or items[0].get('snippet',{}).get('channelId')!=self.connection(u['connection_id'])['channel_id'] or items[0]['status'].get('privacyStatus')!='private':
                raise ValueError('The selected video must belong to the connected channel and still be private')
            self.patch(uid,youtube_id=youtube_id,status='processing',available_at=0,last_error=None,review_evidence=u['review_evidence']+'\nUpload reconciliation: '+evidence)
        elif confirmed_absent:
            if u['session_ref']: self.store.delete(u['session_ref'])
            self.patch(uid,session_ref=None,initiated_at=None,offset_bytes=0,status='queued',attempts=0,available_at=0,last_error=None,review_evidence=u['review_evidence']+'\nConfirmed no uploaded copy in Studio: '+evidence)
        else: raise ValueError('Either identify the existing private video or explicitly confirm its absence after checking Studio')
        self.resolve('youtube-upload:'+uid)
        return {'reconciled':True,'new_upload_started':False}

    def reapprove(self,uid,evidence):
        if len(evidence.strip())<10: raise ValueError('Record a fresh editorial/campaign approval')
        with self.db.connect() as conn:
            u=conn.execute('SELECT * FROM youtube_uploads WHERE id=?',(uid,)).fetchone()
            if not u or not u['verified_private_at'] or not u['youtube_id'] or u['status'] not in ('private','blocked'): raise ValueError('Reapproval requires an existing verified private upload')
            row,path,metadata=self.video(conn,u['video_id'],u['opportunity_id'])
            if metadata!=json.loads(u['metadata_json']) or row['content_hash']!=u['file_hash']: raise ValueError('Video or metadata changed; existing upload approval cannot be reused')
        _,_,result=self.api(u['connection_id'],'GET','https://www.googleapis.com/youtube/v3/videos','videos.list',params={'part':'snippet,status','id':u['youtube_id']})
        items=result.get('items',[])
        if len(items)!=1 or items[0]['snippet'].get('channelId')!=self.connection(u['connection_id'])['channel_id'] or items[0]['status'].get('privacyStatus')!='private': raise ValueError('Existing YouTube video must still belong to this channel and remain private')
        if any(items[0]['snippet'].get(k)!=metadata.get(k) for k in ('title','description')): raise ValueError('YouTube metadata differs from the reviewed artifact; reconcile it in Studio first')
        with self.db.connect() as conn:
            if u['opportunity_id']:
                self.video(conn,u['video_id'],u['opportunity_id'])
                _,o=self.business._op(conn,u['opportunity_id']);fingerprint=terms_hash(o)
            else: fingerprint=None
            conn.execute("UPDATE youtube_uploads SET status='private',terms_hash=?,review_evidence=?,publish_requested=0,publish_at=NULL,available_at=0,last_error=NULL,updated_at=? WHERE id=?",
                (fingerprint,u['review_evidence']+'\nFresh approval: '+evidence,self.clock(),uid))
        self.resolve('youtube-upload:'+uid)
        return {'reapproved':True,'reuploaded':False,'public_queued':False}

    def recover(self):
        with self.db.connect() as conn:
            conn.execute("UPDATE youtube_uploads SET status='resuming' WHERE status='uploading' AND session_ref IS NOT NULL")
            conn.execute("UPDATE youtube_uploads SET status='blocked',last_error='Initiation interrupted before session was persisted; inspect YouTube Studio before retrying' WHERE status='initiating' AND session_ref IS NULL")
            conn.execute("UPDATE youtube_uploads SET status='processing' WHERE youtube_id IS NOT NULL AND status IN('uploading','resuming','initiating')")
            conn.execute('UPDATE youtube_policy SET public_enabled=0 WHERE connection_id IN(SELECT id FROM youtube_connections WHERE status!=\'connected\')')

    def _completed(self,u,body):
        yt_id=body.get('id')
        if not re.fullmatch(r'[\w-]{11}',yt_id or ''): raise ValueError('Upload response lacked a valid YouTube video ID; do not initiate another upload')
        self.patch(u['id'],youtube_id=yt_id,status='processing',available_at=self.clock()+15,attempts=0)

    def _transfer(self,u):
        path,metadata=self.guard(u)
        if self.maintenance and not u['session_ref']:
            delivery=self.maintenance.audio(u['video_id'],'youtube')
            if not delivery['ready']:
                self.patch(u['id'],available_at=self.clock()+30);return
            stored=json.loads(u['metadata_json']);stored['_platform_audio']={'delivery_hash':delivery['delivery_hash']}
            self.patch(u['id'],metadata_json=json.dumps(stored));u=dict(u)|{'metadata_json':json.dumps(stored)}
            path=Path(delivery['path'])
        self.verify_destination(u['connection_id'])
        total=path.stat().st_size;session=None
        if not u['session_ref']:
            with self.db.connect() as conn:
                from backend.studio.publishing import profile
                policy=profile(self.db,'youtube:'+u['connection_id']).daily_limit
                used=conn.execute('SELECT count(*) FROM youtube_uploads WHERE connection_id=? AND initiated_at>?',(u['connection_id'],self.clock()-86400)).fetchone()[0]
                global_used=max(conn.execute('SELECT count(*) FROM youtube_uploads WHERE initiated_at>?',(self.clock()-86400,)).fetchone()[0],conn.execute("SELECT count(*) FROM youtube_calls WHERE operation='videos.insert' AND called_at>?",(self.clock()-86400,)).fetchone()[0])
            if used>=policy or global_used>=min(2,self.business.settings().daily_publish_limit): self.patch(u['id'],available_at=self.clock()+3600);return
            self.patch(u['id'],status='initiating',initiated_at=self.clock())
            data={'snippet':{'title':metadata['title'],'description':metadata['description'],'tags':[s.lstrip('#') for s in metadata.get('hashtags',[])]},
                'status':{'privacyStatus':'private','selfDeclaredMadeForKids':bool(u['made_for_kids']),'containsSyntheticMedia':bool(u['altered_media'])},
                'paidProductPlacementDetails':{'hasPaidProductPlacement':bool(u['paid_promotion'])}}
            # Initiation is never automatically repeated after an ambiguous network outcome.
            code,headers,body=self.api(u['connection_id'],'POST','https://www.googleapis.com/upload/youtube/v3/videos','videos.insert',params={'uploadType':'resumable','part':'snippet,status,paidProductPlacementDetails'},data=data,
                headers={'X-Upload-Content-Type':'video/mp4','X-Upload-Content-Length':str(total)})
            session=next((v for k,v in headers.items() if k.lower()=='location'),None)
            parsed=urlsplit(session or '')
            if parsed.scheme!='https' or parsed.hostname!='www.googleapis.com' or not parsed.path.startswith('/upload/youtube/v3/videos') or parsed.username or parsed.port not in (None,443):
                raise ValueError('Unexpected resumable session destination; inspect YouTube Studio')
            ref=self.store.write(session);self.patch(u['id'],session_ref=ref,status='uploading',offset_bytes=0)
            return
        session=self.store.read(u['session_ref'])
        offset=u['offset_bytes']
        if u['status']=='resuming':
            self.guard(u)
            code,headers,body=self.api(u['connection_id'],'PUT',session,'upload.status',data=b'',headers={'Content-Length':'0','Content-Range':f'bytes */{total}'})
            if code in (200,201): self._completed(u,body);return
            if code!=308: raise ValueError('Unexpected upload status response')
            offset=self._offset(headers,total)
            self.patch(u['id'],offset_bytes=offset,status='uploading')
            return
        if offset>=total: self.patch(u['id'],status='resuming');return
        self.guard(u)
        with path.open('rb') as stream: stream.seek(offset);chunk=stream.read(8*1024*1024)
        code,headers,body=self.api(u['connection_id'],'PUT',session,'upload.chunk',data=chunk,headers={'Content-Type':'video/mp4','Content-Length':str(len(chunk)),'Content-Range':f'bytes {offset}-{offset+len(chunk)-1}/{total}'})
        if code in (200,201): self._completed(u,body)
        elif code==308: self.patch(u['id'],offset_bytes=self._offset(headers,total),status='uploading',attempts=0)
        else: raise ValueError('Unexpected upload response')

    @staticmethod
    def _offset(headers,total):
        value=next((v for k,v in headers.items() if k.lower()=='range'),None)
        if value is None: return 0
        match=re.fullmatch(r'bytes=0-(\d+)',value)
        if not match or not 0<int(match[1])+1<=total: raise ValueError('Invalid upload byte range')
        return int(match[1])+1

    def _poll(self,u):
        _,_,response=self.api(u['connection_id'],'GET','https://www.googleapis.com/youtube/v3/videos','videos.list',params={'part':'snippet,status,processingDetails,statistics','id':u['youtube_id']})
        items=response.get('items',[])
        if not items: raise ValueError('Uploaded video is inaccessible; verify the connected channel')
        video=items[0];status=video['status'];processing=video.get('processingDetails',{}).get('processingStatus')
        if video.get('snippet',{}).get('channelId')!=self.connection(u['connection_id'])['channel_id']: raise ValueError('Uploaded video belongs to a different channel')
        if status.get('uploadStatus') in ('failed','rejected','deleted') or processing in ('failed','terminated'): raise ValueError('YouTube processing/review failed; check Studio')
        if u['status']=='scheduled':
            if status.get('privacyStatus')=='public':
                self.patch(u['id'],status='public',available_at=0);self._submission(u)
            elif not status.get('publishAt'): raise ValueError('YouTube schedule disappeared or did not become public; review Studio')
            else: self.patch(u['id'],available_at=self.clock()+300)
        elif processing=='succeeded' or status.get('uploadStatus')=='processed':
            if status.get('privacyStatus')!='private': raise ValueError('Initial upload was not private; inspect YouTube Studio immediately')
            self.patch(u['id'],status='private',verified_private_at=self.clock(),available_at=0,attempts=0)
            self.notice('youtube-private:'+u['id'],'Private upload verified','Watch the processed private video in YouTube Studio. Public publishing remains locked until you approve the initial channel configuration.')
        else: self.patch(u['id'],available_at=self.clock()+60)

    def _publish(self,u):
        self.guard(u,True)
        self.verify_destination(u['connection_id'])
        if u['publish_at'] and u['publish_at']>self.clock():
            self.patch(u['id'],available_at=u['publish_at']);return
        if u['publish_at'] and self.clock()-u['publish_at']>900: raise ValueError('Application missed the schedule by more than fifteen minutes; review and choose a new time')
        from backend.studio.policy import Governor
        with self.db.connect() as c: original=c.execute('SELECT manifest_json FROM original_artifacts WHERE video_id=?',(u['video_id'],)).fetchone()
        kind=json.loads(original[0])['format'] if original else 'short'
        Governor(self.db).reserve('publish-video:'+u['video_id'],'publish_'+kind)
        # Keep scheduling local so emergency stop/pause and current campaign gates apply immediately before visibility changes.
        status={'privacyStatus':'public','selfDeclaredMadeForKids':bool(u['made_for_kids']),'containsSyntheticMedia':bool(u['altered_media'])}
        _,_,result=self.api(u['connection_id'],'PUT','https://www.googleapis.com/youtube/v3/videos','videos.update',params={'part':'status'},data={'id':u['youtube_id'],'status':status})
        if result.get('status',{}).get('privacyStatus')!='public': raise ValueError('YouTube did not confirm public visibility; inspect Studio')
        self.patch(u['id'],status='public',publish_requested=0,available_at=0)
        self.reconcile_submission(u)

    def reconcile_submission(self,u):
        try:
            self._submission(u)
            self.resolve('youtube-submission:'+u['id'])
        except Exception as error:
            self.patch(u['id'],available_at=self.clock()+300)
            self.notice('youtube-submission:'+u['id'],'Published video needs campaign handling','The video is already public. Local submission preparation could not finish: '+(str(error) if isinstance(error,(ValueError,PermissionError)) else type(error).__name__)+'. Review YouTube Studio and the campaign before proceeding.')

    def _submission(self,u):
        if not u['opportunity_id']: return
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            _,o,_,_=self.business.verify_video(conn,u['opportunity_id'],u['video_id'])
            account=self.connection(u['connection_id'])['account_id'];url='https://www.youtube.com/watch?v='+u['youtube_id']
            delivery=conn.execute('SELECT id FROM business_deliveries WHERE video_id=? AND account_id=?',(u['video_id'],account)).fetchone()
            did=delivery[0] if delivery else str(uuid4());now=timestamp()
            if not delivery:
                conn.execute('''INSERT INTO business_deliveries(id,opportunity_id,video_id,account_id,status,due_at,issued_at,published_url,terms_hash,created_at,updated_at)
                    VALUES(?,?,?,?,'published',?,?,?,?,?,?)''',(did,u['opportunity_id'],u['video_id'],account,self.clock(),self.clock(),url,terms_hash(o),now,now))
            else: conn.execute("UPDATE business_deliveries SET status='published',published_url=?,updated_at=? WHERE id=?",(url,now,did))
            conn.execute('UPDATE youtube_uploads SET delivery_id=? WHERE id=?',(did,u['id']))
            conn.execute("UPDATE business_actions SET status='completed' WHERE delivery_id=? AND kind='upload'",(did,))
            self.business.action(conn,'submission','Submit the published YouTube URL manually through the campaign portal. '+o.submission_requirements,'submit:'+did,u['opportunity_id'],did,o.submission_url or o.source_url)
            conn.commit()

    def tick(self):
        if self.queue.state()['state']!='running': return
        with self.db.connect() as conn:
            outbox=conn.execute("SELECT * FROM youtube_uploads WHERE status='public' AND opportunity_id IS NOT NULL AND delivery_id IS NULL AND available_at<=? ORDER BY created_at LIMIT 1",(self.clock(),)).fetchone()
            u=conn.execute("SELECT * FROM youtube_uploads WHERE status IN('queued','uploading','resuming','processing','publish_pending','scheduled') AND available_at<=? ORDER BY created_at LIMIT 1",(self.clock(),)).fetchone()
        if outbox: self.reconcile_submission(outbox)
        if not u:
            self.refresh_analytics_due();return
        try:
            if u['status'] in ('processing','scheduled'): self._poll(u)
            elif u['status']=='publish_pending': self._publish(u)
            else: self._transfer(u)
            self.resolve('youtube-upload:'+u['id'])
        except InterruptedError: return
        except Exception as error:
            reason=str(error) if isinstance(error,(APIError,ValueError,PermissionError)) else type(error).__name__
            attempts=u['attempts']+1
            with self.db.connect() as conn: current=conn.execute('SELECT * FROM youtube_uploads WHERE id=?',(u['id'],)).fetchone()
            retry=isinstance(error,APIError) and (error.code==0 or error.code in (429,500,502,503,504)) and attempts<5
            if current['initiated_at'] and not current['session_ref']: retry=False
            if retry:
                status='resuming' if current['session_ref'] and not current['youtube_id'] else u['status']
                self.patch(u['id'],status=status,attempts=attempts,available_at=self.clock()+min(3600,30*2**attempts),last_error=reason)
            else:
                self.patch(u['id'],status='blocked',attempts=attempts,last_error=reason)
                self.notice('youtube-upload:'+u['id'],'YouTube upload needs attention',reason+'. Resume only after resolving the cause; never duplicate an uncertain upload.')

    def refresh_analytics_due(self):
        with self.db.connect() as conn:
            row=conn.execute("SELECT id FROM youtube_connections WHERE status='connected' AND analytics_at<? ORDER BY analytics_at LIMIT 1",(self.clock()-6*3600,)).fetchone()
            if not row: return
            # Persist attempt before network: avoid hot retry loops if an API is disabled or offline.
            conn.execute('UPDATE youtube_connections SET analytics_at=? WHERE id=?',(self.clock(),row[0]))
        try: self.analytics(row[0])
        except (APIError,ValueError) as error: self.notice('youtube-analytics:'+row[0],'YouTube analytics needs attention',str(error))

    def analytics(self,cid):
        from backend.youtube.insights import collect
        return collect(self,cid)

    def verify_destination(self,cid):
        own=self.connection(cid)
        with self.db.connect() as c:
            from backend.production import enabled
            production=enabled(c)
        if production:
            _,_,identity=self.api(cid,'GET','https://openidconnect.googleapis.com/v1/userinfo','userinfo')
            if identity.get('email','').lower()!=require_owner_email() or identity.get('email_verified') is not True:raise PermissionError('Only the verified CLIPFLOW_OWNER_EMAIL account is permitted')
        _,_,result=self.api(cid,'GET','https://www.googleapis.com/youtube/v3/channels','channels.list',params={'part':'snippet,status','mine':'true'})
        items=result.get('items',[])
        if len(items)!=1 or items[0].get('id')!=own['channel_id']:raise PermissionError('Live authorization points to another YouTube channel; upload blocked')
        with self.db.connect() as c:c.execute('UPDATE youtube_connections SET channel_json=?,checked_at=? WHERE id=?',(json.dumps(items[0]),self.clock(),cid))
        return {'authorized':True,'channel':items[0],'actual_quota_remaining':None,'public_upload_tested':False}

    def declare_audience(self,mode,evidence,staged=False):
        if mode not in ('testing','personal','production') or len(evidence.strip())<30:raise ValueError('Record the actual Google Cloud audience setting and project as evidence')
        with self.db.connect() as c:
            row=c.execute('SELECT credential_ref FROM '+('youtube_pending_app' if staged else 'youtube_app')+' WHERE id=1').fetchone()
            if not row:raise ValueError('Import the relevant Desktop OAuth JSON first')
            c.execute('INSERT INTO oauth_audience VALUES(?,?,?,?) ON CONFLICT(app_ref) DO UPDATE SET mode=excluded.mode,evidence=excluded.evidence,declared_at=excluded.declared_at',(row[0],mode,evidence,self.clock()))
        return {'saved':True,'verification':'user-declared Cloud setting; Google token APIs do not expose the audience mode','reauthorization_required':True,'public_enabled':False}
