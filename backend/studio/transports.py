"""Official public publishing contracts. Never called in dry-run or before per-account approval.

Provider writes use durable sending markers. Ambiguous results require manual reconciliation;
the worker never repeats a possibly completed post. These adapters need real account tests.
"""
import base64
from datetime import datetime,timedelta
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from backend.pipeline.rights import RightsGate

ACK='I approve public publishing for this platform account and reviewed format'


def approve(social,cid,evidence,ack,activate_global=False,reviewed_video_id=None):
    if ack!=ACK or len(evidence.strip())<30: raise ValueError('Explicit account/format approval evidence required')
    reviewed_hash=None
    if activate_global:
        if not reviewed_video_id:raise ValueError('Initial public configuration requires the exact reviewed first video')
        artifact,_,_=social.studio.verify(reviewed_video_id,reviewed=True)
        reviewed_hash=artifact['content_hash']
    with social.db.connect() as c:
        row=c.execute('SELECT * FROM social_connections WHERE id=?',(cid,)).fetchone()
        if not row or row['status']!='identity_verified': raise ValueError('Verify account identity first')
        if activate_global:
            if artifact['channel_id']!=row['channel_id']:raise ValueError('Initial file belongs to another niche')
            if any(json.loads(r[0]).get('public_approved') for r in c.execute('SELECT config_json FROM social_connections WHERE id!=?',(cid,))):raise ValueError('Other approved accounts exist; review the global configuration separately')
            social.ensure_destination(row)
        config=json.loads(row['config_json']);config.update(public_approved=True,approval_evidence=evidence,approved_at=time.time())
        if activate_global:
            config['initial_reviewed_hash']=reviewed_hash
            policy=social.studio.governor.policy().model_dump();policy.update(public_enabled=True,dry_run=False)
            c.execute('UPDATE studio_policy SET config_json=?',(json.dumps(policy),))
        c.execute('UPDATE social_connections SET config_json=? WHERE id=?',(json.dumps(config),cid))
    return {'account_configuration_approved':True,'global_public_lock':not social.studio.governor.policy().public_enabled,
        'live_publishing_tested':False,'queued_posts':0}


def guard(social,outbox,connection):
    p=social.studio.governor.policy()
    if p.dry_run or not p.public_enabled: raise PermissionError('Global public configuration is locked')
    if social.studio.queue.state()['state']!='running': raise InterruptedError('Publishing paused or emergency-stopped')
    config=json.loads(connection['config_json'])
    if connection['status']!='identity_verified' or not config.get('public_approved'): raise PermissionError('This platform account has no explicit public approval')
    if config.get('expires_at') and config['expires_at']<=time.time(): raise PermissionError('Platform authorization expired; reconnect')
    row,path,metadata=social.studio.verify(outbox['video_id'],reviewed=True)
    if row['channel_id']!=connection['channel_id']: raise PermissionError('Niche/account mismatch')
    RightsGate(social.db).require_commercial_permission(row['source_clip_id'],platform=connection['platform'])
    data=json.loads(outbox['data_json'])
    if row['content_hash']!=data['file_hash']: raise PermissionError('Scheduled file changed since approval')
    if data.get('platform_audio'):
        from backend.studio.platform_audio import cached
        delivery=cached(social.db,outbox['video_id'],connection['platform'])
        if not delivery['ready']:raise ValueError('Audio compatibility job has not completed; original review and public locks remain active')
        if data.get('delivery_hash') and data['delivery_hash']!=delivery['delivery_hash']:raise PermissionError('Platform delivery derivative changed')
        data['delivery_hash']=delivery['delivery_hash'];path=Path(delivery['path'])
    return path,metadata,json.loads(row['manifest_json']),data


def arm(social,oid,evidence,media_url=None,image_urls=None):
    if len(evidence.strip())<30: raise ValueError('Record final publishing/source/disclosure review')
    from backend.business.models import public_url
    for u in [media_url,*list(image_urls or [])]:
        if u: public_url(u)
    with social.db.connect() as c:
        outbox=c.execute('SELECT * FROM social_outbox WHERE id=?',(oid,)).fetchone()
        if not outbox: raise KeyError(oid)
        if outbox['status']!='dry_run': raise ValueError('Only a dry-run package can be armed once')
        connection=c.execute('SELECT * FROM social_connections WHERE id=?',(outbox['connection_id'],)).fetchone()
    _,_,_,data=guard(social,outbox,connection)
    data.update(public_media_url=media_url,image_urls=image_urls or [],review_evidence=evidence,phase='new')
    data['scheduled_for']=outbox['due_at']
    with social.db.connect() as c:
        changed=c.execute("UPDATE social_outbox SET status='queued',data_json=?,due_at=? WHERE id=? AND status='dry_run'",(json.dumps(data),max(time.time(),outbox['due_at']-900),oid)).rowcount
    if not changed:raise ValueError('Publication was already armed')
    return {'queued':True,'due_at':outbox['due_at']}


def publication_tick(social):
    if social.studio.queue.state()['state']!='running':return
    policy=social.studio.governor.policy()
    if policy.dry_run or not policy.public_enabled: return
    with social.db.connect() as c:
        row=c.execute("SELECT * FROM social_outbox WHERE status IN('queued','processing') AND due_at<=? ORDER BY due_at LIMIT 1",(time.time(),)).fetchone()
        if not row:return
        connection=c.execute('SELECT * FROM social_connections WHERE id=?',(row['connection_id'],)).fetchone()
    try: advance(social,row,connection)
    except Exception as error:
        with social.db.connect() as c:
            state=c.execute('SELECT status FROM social_outbox WHERE id=?',(row['id'],)).fetchone()[0]
            current=c.execute('SELECT data_json FROM social_outbox WHERE id=?',(row['id'],)).fetchone()
            data=json.loads(current[0]);attempts=data.get('retries',0)+1
            from backend.studio.social import OfficialError
            # Read/status failures are safe to retry; ambiguous POSTs never are.
            if state!='sending' and (isinstance(error,(TimeoutError,ConnectionError)) or isinstance(error,OfficialError) and error.status in (0,429,500,502,503,504)) and attempts<=3:
                data['retries']=attempts
                c.execute("UPDATE social_outbox SET status='processing',due_at=?,data_json=?,last_error=? WHERE id=?",(time.time()+max(getattr(error,'retry_after',0),30*2**(attempts-1)),json.dumps(data),'Transient provider read error; bounded retry',row['id']))
                return
            c.execute('UPDATE social_outbox SET status=?,last_error=? WHERE id=?',
                ('uncertain' if state=='sending' else 'blocked',type(error).__name__+': inspect account/authorization and reconcile before retry',row['id']))
        social.studio.action('outbox:'+row['id'],'Platform post failed or has an uncertain outcome. Inspect the actual account before any retry; no automatic duplicate post will be sent.')


def advance(social,row,connection):
    path,metadata,manifest,data=guard(social,row,connection)
    connection,token=social.credentials(connection['id']);platform=connection['platform'];target=connection['target_id']
    if platform!='telegram':social.ensure_destination(connection,token)
    auth={'Authorization':'Bearer '+token};version=json.loads(connection['config_json']).get('graph_version','v27.0')
    from backend.studio.social_auth import graph as graph_url
    graph=graph_url(connection)
    phase=data.get('phase','new')
    if platform=='facebook' and row['format']=='reel' and phase=='new':
        from backend.studio.publishing import facebook_reel_audio
        facebook_reel_audio(path)
    def save(status='processing',next_due=None,**values):
        data.update(values)
        with social.db.connect() as c: c.execute('UPDATE social_outbox SET status=?,data_json=?,due_at=? WHERE id=?',
            (status,json.dumps(data),next_due or time.time()+60,row['id']))
    def write(url,**kwargs):
        guard(social,row,connection)
        if platform!='telegram':social.ensure_destination(connection,token)
        social.studio.governor.spend('social:'+row['id'],0,'Official API; no paid service or automatic purchase')
        save('sending')
        return social.http.request('POST',url,**kwargs)
    def complete(external_id):
        if not external_id: raise ValueError('Provider returned no published object ID; reconcile manually')
        data['published_at']=time.time()
        with social.db.connect() as c:
            c.execute("UPDATE social_outbox SET status='published',external_id=?,data_json=?,last_error=NULL WHERE id=?",(str(external_id),json.dumps(data),row['id']))
            cfg=json.loads(connection['config_json']);cfg['live_publishing_tested']=True;cfg['publish_permissions_verified']=True
            c.execute('UPDATE social_connections SET config_json=? WHERE id=?',(json.dumps(cfg),connection['id']))
    def reserve():
        if time.time()<data.get('scheduled_for',0):
            save(next_due=data['scheduled_for']);return False
        social.studio.governor.reserve('publish-video:'+row['video_id'],'publish_'+manifest['format'])
        return True
    if platform=='instagram':
        if phase=='new':
            limit=social.http.request('GET',graph+'/'+target+'/content_publishing_limit',headers=auth,params={'fields':'quota_usage,config'})
            quota=next(iter(limit.get('data',[])),{})
            if 'quota_usage' not in quota or quota['quota_usage']>=quota.get('config',{}).get('quota_total',100):raise ValueError('Instagram publishing quota unavailable or exhausted')
            if row['format']=='carousel':
                urls=data.get('image_urls',[])
                if not 2<=len(urls)<=20: raise ValueError('Instagram carousel requires2–20 publicly hosted authorized images')
                children=[]
                for url in urls:
                    child=write(graph+'/'+target+'/media',headers=auth,data={'image_url':url,'is_carousel_item':'true'})
                    children.append(child['id']);save(children=children)
                result=write(graph+'/'+target+'/media',headers=auth,data={'media_type':'CAROUSEL','children':','.join(children),'caption':metadata['description'][:2200]})
            else:
                body={'media_type':'REELS','caption':metadata['description'][:2200],'share_to_feed':'true'}
                if data.get('public_media_url'):body['video_url']=data['public_media_url']
                else:body['upload_type']='resumable'
                result=write(graph+'/'+target+'/media',headers=auth,data=body)
                if not data.get('public_media_url'):
                    uri=result.get('uri') or f'https://rupload.facebook.com/ig-api-upload/{version}/{result["id"]}'
                    u=urlsplit(uri)
                    if u.scheme!='https' or u.hostname!='rupload.facebook.com' or u.username or u.port not in (None,443):raise ValueError('Unexpected Instagram upload destination')
                    ref=social.store.write(uri);save(container_id=result['id'],upload_ref=ref,phase='upload');return
            save(container_id=result['id'],phase='container',polls=0);return
        if phase=='upload':
            with path.open('rb') as f:
                result=write(social.store.read(data['upload_ref']),headers={'Authorization':'OAuth '+token,'offset':'0','file_size':str(path.stat().st_size),'Content-Length':str(path.stat().st_size)},content=iter(lambda:f.read(1024*1024),b''))
            if result.get('success') is not True:raise ValueError('Instagram did not confirm file transfer')
            save(phase='container',polls=0);return
        result=social.http.request('GET',graph+'/'+data['container_id'],headers=auth,params={'fields':'status_code'})
        state=result.get('status_code')
        if state in ('ERROR','EXPIRED','PUBLISHED'): raise ValueError('Container failed, expired or already published; reconcile instead of repeating')
        if state!='FINISHED':
            polls=data.get('polls',0)+1
            if polls>5: raise ValueError('Container exceeded documented processing poll window')
            save(polls=polls);return
        if not reserve():return
        result=write(graph+'/'+target+'/media_publish',headers=auth,data={'creation_id':data['container_id']});complete(result.get('id'));return
    if platform=='facebook':
        if row['format']=='post':
            if not reserve():return
            body={'message':metadata['title']+'\n'+metadata['description']}
            if data.get('public_media_url'):body['link']=data['public_media_url']
            complete(write(graph+'/'+target+'/feed',headers=auth,data=body).get('id'));return
        if phase=='new':
            result=write(graph+'/'+target+'/video_reels',headers=auth,data={'upload_phase':'start'})
            url=result['upload_url'];u=urlsplit(url)
            if u.scheme!='https' or u.hostname!='rupload.facebook.com' or u.username: raise ValueError('Unexpected Meta upload host')
            ref=social.store.write(url);save(phase='upload',provider_video_id=result['video_id'],upload_ref=ref);return
        if phase=='upload':
            with path.open('rb') as f:
                write(social.store.read(data['upload_ref']),headers={'Authorization':'OAuth '+token,'offset':'0','file_size':str(path.stat().st_size),'Content-Length':str(path.stat().st_size)},content=iter(lambda:f.read(1024*1024),b''))
            save(phase='processing');return
        status=social.http.request('GET',graph+'/'+data['provider_video_id'],headers=auth,params={'fields':'status,copyright_check_information'})
        video_status=status.get('status',{}).get('video_status')
        copyright=status.get('copyright_check_information',{})
        if video_status not in ('ready','processing'): raise ValueError('Meta video status unknown; inspect before publishing')
        # Copyright results may require manual confirmation; unknown results never authorize publication.
        if video_status!='ready' or copyright.get('status',{}).get('status') not in ('completed','complete'):
            polls=data.get('polls',0)+1
            if polls>20: raise ValueError('Meta processing/copyright status needs manual review')
            save(polls=polls);return
        if copyright.get('status',{}).get('matches_found') is not False or copyright.get('copyright_matches'): raise PermissionError('Meta reported possible or unknown copyright matches')
        if not reserve():return
        result=write(graph+'/'+target+'/video_reels',headers=auth,data={'upload_phase':'finish','video_id':data['provider_video_id'],'video_state':'PUBLISHED','description':metadata['description']})
        if not result.get('success'): raise ValueError('Meta did not confirm the publish request')
        complete(data['provider_video_id']);return
    if platform=='pinterest':
        api='https://api.pinterest.com/v5'
        if row['format']=='image':
            if not reserve():return
            image=base64.b64encode((path.parent/'thumbnail.jpg').read_bytes()).decode()
            complete(write(api+'/pins',headers=auth,json={'board_id':target,'title':metadata['title'][:100],'description':metadata['description'][:800],
                'media_source':{'source_type':'image_base64','content_type':'image/jpeg','data':image}}).get('id'));return
        if phase=='new':
            result=write(api+'/media',headers=auth,json={'media_type':'video'})
            url=result['upload_url'];u=urlsplit(url)
            if u.scheme!='https' or not u.hostname or not u.hostname.endswith('.amazonaws.com') or u.username: raise ValueError('Unexpected Pinterest media upload host')
            ref=social.store.write(json.dumps({'url':url,'parameters':result['upload_parameters']}))
            save(media_id=result['media_id'],upload_ref=ref,phase='upload');return
        if phase=='upload':
            upload=json.loads(social.store.read(data['upload_ref']))
            with path.open('rb') as f: write(upload['url'],data=upload['parameters'],files={'file':('video.mp4',f,'video/mp4')},allow_empty=True)
            save(phase='processing',polls=0);return
        result=social.http.request('GET',api+'/media/'+data['media_id'],headers=auth)
        if result.get('status')=='failed': raise ValueError('Pinterest media processing failed')
        if result.get('status')!='succeeded':
            polls=data.get('polls',0)+1
            if polls>20: raise ValueError('Pinterest processing needs review')
            save(polls=polls);return
        if not reserve():return
        complete(write(api+'/pins',headers=auth,json={'board_id':target,'title':metadata['title'][:100],'description':metadata['description'][:800],
            'media_source':{'source_type':'video_id','media_id':data['media_id'],'cover_image_key_frame_time':2}}).get('id'));return
    if platform=='telegram':
        if not reserve():return
        base='https://api.telegram.org/bot'+token;caption=metadata['title']+'\n'+metadata['description']
        if row['format']=='post': result=write(base+'/sendMessage',json={'chat_id':target,'text':caption[:4000]})
        else:
            name='video' if row['format']=='video' else 'photo';asset=path if name=='video' else path.parent/'thumbnail.jpg'
            with asset.open('rb') as f:
                result=write(base+('/sendVideo' if name=='video' else '/sendPhoto'),data={'chat_id':target,'caption':caption[:1024]},files={name:(asset.name,f,'video/mp4' if name=='video' else 'image/jpeg')})
        complete(result.get('result',{}).get('message_id'));return
    raise ValueError('Unsupported official platform')
