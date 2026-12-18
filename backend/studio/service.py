from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import time
from uuid import uuid4
from backend.generation.campaigns import ROOT, MEDIA
from backend.generation.media import digest, Interrupted, MediaError
from backend.pipeline.rights import RightsGate
from backend.workers.queue import timestamp
from backend.studio.models import OriginalSpec, Niche, Idea
from backend.studio.policy import Governor, IST
from backend.studio.research import research_source, feed_leads, FEEDS


def fingerprint(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def remove_owned_tree(path,area):
    path=Path(path);resolved=path.resolve();base=(MEDIA/area).resolve()
    if resolved==base or not resolved.is_relative_to(base) or not resolved.is_relative_to(ROOT.resolve()):
        raise ValueError('Refusing cleanup outside the intended workspace media directory')
    shutil.rmtree(path)


class Studio:
    def __init__(self,db,queue,business):
        self.db,self.queue,self.business=db,queue,business
        self.governor=Governor(db)
        from backend.studio.learning import Learning
        self.learning=Learning(self)

    def action(self,key,instruction):
        with self.db.connect() as c:
            self.business.action(c,'blocked',instruction,'studio:'+key)

    def channels(self):
        with self.db.connect() as c: return [dict(r) for r in c.execute('SELECT * FROM niche_channels ORDER BY name')]

    def save_channel(self,body:Niche):
        with self.db.connect() as c:
            if not c.execute('SELECT 1 FROM niche_channels WHERE id=?',(body.id,)).fetchone() and c.execute('SELECT count(*) FROM niche_channels').fetchone()[0]>=20:
                raise ValueError('Niche channel limit reached')
            c.execute('INSERT INTO niche_channels VALUES(?,?,?,?,0,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,niche=excluded.niche,config_json=excluded.config_json',
                (body.id,body.name,body.niche,body.model_dump_json(),time.time()))
        return {'id':body.id}

    def discover(self,channel_id,feed):
        with self.db.connect() as c: row=c.execute('SELECT * FROM niche_channels WHERE id=?',(channel_id,)).fetchone()
        if not row: raise KeyError(channel_id)
        config=json.loads(row['config_json']); leads=feed_leads(feed,config.get('keywords',[]))
        with self.db.connect() as c:
            for lead in leads:
                key=fingerprint([channel_id,lead['url']])
                c.execute('INSERT OR IGNORE INTO research_topics VALUES(?,?,?,?,?,?,?)',
                    (str(uuid4()),channel_id,key,lead['title'],json.dumps(lead),'research_required',time.time()))
            c.execute('DELETE FROM research_topics WHERE id IN(SELECT id FROM research_topics WHERE state!=? ORDER BY created_at DESC LIMIT -1 OFFSET 500)',('approved',))
        return {'leads':len(leads),'verification':'Leads only; no trending headline is treated as a verified fact'}

    def research(self,spec:OriginalSpec):
        if spec.content_type=='fiction':
            return [{'type':'authored_fiction','evidence':spec.research_evidence,'factual_claims':False}]
        evidence=[research_source(s.url,s.excerpt) for s in spec.sources]
        if len({s['url'] for s in evidence})<2: raise ValueError('Use two distinct research source URLs')
        return evidence

    def queue_original(self,spec:OriginalSpec):
        creative={'topic':spec.topic,'facts':[f.model_dump() for f in spec.facts],
            'script':spec.script,'format':spec.format,'visual':spec.visual}
        if spec.story_plan:creative['story_plan']=spec.story_plan
        if spec.music or spec.generated_music or spec.footage:
            creative['assets']={'music':spec.music,'generated_music':spec.generated_music,'footage':spec.footage}
        key=fingerprint(creative)
        self.learning.allowed(spec,key)
        with self.db.connect() as c:
            previous=c.execute('SELECT job_id,video_id FROM original_jobs WHERE fingerprint=?',(key,)).fetchone()
            if previous: return dict(previous)|{'duplicate':True}
            if not c.execute('SELECT 1 FROM niche_channels WHERE id=?',(spec.channel_id,)).fetchone(): raise KeyError(spec.channel_id)
            if c.execute("SELECT count(*) FROM processing_jobs WHERE status IN('pending','running','retry_scheduled')").fetchone()[0]>=1000: raise ValueError('Queue limit reached')
        evidence=self.research(spec)
        learning=self.learning.context(spec.channel_id,key,spec.topic,spec.strategy_ref)
        learning['applied_parameters']=list(set(spec.strategy_applied+(['caption_size'] if spec.visual!='cinematic_keeper' else [])+(['story_format','target_seconds','writer_temperature'] if spec.use_local_ai else [])))
        job_id=str(uuid4());self.governor.reserve('original:'+key,spec.format)
        self.governor.spend('original:'+key,0,'Free local models, Windows voice and FFmpeg; hardware/electricity not an API charge')
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE');now=timestamp()
            c.execute("INSERT INTO processing_jobs(id,idempotency_key,kind,status,max_retries,retry_delay,duration,available_at,created_at,updated_at) VALUES(?,?,'demo_success','pending',2,30,0,?,?,?)",
                (job_id,'original:'+key,time.time(),now,now))
            payload=spec.model_dump();payload['verified_sources']=evidence
            c.execute('INSERT INTO original_jobs(job_id,channel_id,fingerprint,spec_json,created_at) VALUES(?,?,?,?,?)',
                (job_id,spec.channel_id,key,json.dumps(payload),time.time()))
            c.execute('INSERT INTO learning_decisions VALUES(?,?,?,?,?,?,?)',(job_id,spec.channel_id,learning['strategy_id'],learning['experiment_id'],learning['arm'],json.dumps(learning),time.time()))
            self.queue.log(c,'Original content queued; public publishing locked',job_id);c.commit()
        return {'job_id':job_id,'duplicate':False,'public_enabled':False}

    def is_job(self,job_id):
        with self.db.connect() as c: return bool(c.execute('SELECT 1 FROM original_jobs WHERE job_id=?',(job_id,)).fetchone())

    def run(self,job,stop=lambda:False):
        from backend.studio.render import generate
        with self.db.connect() as c: row=c.execute('SELECT * FROM original_jobs WHERE job_id=?',(job['id'],)).fetchone()
        if row['video_id']:
            self.verify(row['video_id']);return {'video_id':row['video_id'],'recovered':True}
        payload=json.loads(row['spec_json']);verified_sources=payload.pop('verified_sources')
        spec=OriginalSpec.model_validate(payload);started=time.monotonic();cpu_started=time.process_time()
        with self.db.connect() as c:decision=c.execute('SELECT context_json FROM learning_decisions WHERE job_id=?',(job['id'],)).fetchone()
        learning=json.loads(decision[0]) if decision else None
        folder=MEDIA/'temp'/('original-'+job['id']);dest=None;committed=False
        def guard():
            if stop() or self.queue.state()['state']!='running' or self.queue.get(job['id'])['status']!='running':
                raise Interrupted('Original generation paused or emergency-stopped')
            try: self.governor.heavy()
            except InterruptedError as error: raise Interrupted(str(error)) from None
            policy=self.governor.policy()
            if time.monotonic()-started>policy.max_job_seconds: raise Interrupted('Original job resource budget reached')
            if shutil.disk_usage(MEDIA).free<policy.minimum_free_mb*1024**2: raise Interrupted('Free storage reserve reached')
            with self.db.connect() as c:
                midnight=datetime.now(IST).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
                original=c.execute('SELECT coalesce(sum(resource_seconds),0) FROM original_jobs WHERE created_at>=?',(midnight,)).fetchone()[0]
                renders=c.execute('SELECT coalesce(sum(resource_seconds),0) FROM render_jobs WHERE updated_at>=?',(datetime.fromtimestamp(midnight,timezone.utc).isoformat(),)).fetchone()[0]
            if original+renders+time.monotonic()-started>policy.max_daily_seconds: raise Interrupted('Shared daily processing-time budget reached')
        try:
            guard()
            with self.db.connect() as c: c.execute("UPDATE original_jobs SET stage='rendering',error=NULL WHERE job_id=?",(job['id'],))
            if folder.exists(): remove_owned_tree(folder,'temp')
            folder.mkdir(parents=True)
            metadata,qc=generate(spec,folder,guard,preferences=learning)
            video_hash=digest(folder/'video.mp4',guard);video_id=str(uuid4());dest=MEDIA/'generated'/video_id
            manifest={'type':'owned_original','format':spec.format,'visual':spec.visual,'research':verified_sources,
                'facts':[f.model_dump() for f in spec.facts],'research_evidence':spec.research_evidence,
                'script_hash':fingerprint(metadata['script']),'narration_hash':digest(folder/'narration.wav'),
                'rights':{'visuals':'Declared licensed local footage plus authored graphics; license evidence requires review' if spec.footage else 'Generated procedural animation owned by channel; no borrowed stills or film clips',
                    'voice':metadata.get('voice','Kokoro-82M Apache-2.0 local synthetic voice, no voice cloning' if spec.visual=='cinematic_keeper' else 'Local Windows SAPI synthetic voice, no voice cloning'),
                    'music':{'path':spec.music,'evidence':spec.music_evidence,'generated_original_tones':spec.generated_music},
                    'footage':{'path':spec.footage,'evidence':spec.footage_evidence}},'copyright_review_required':True,
                'generation_fingerprint':row['fingerprint'],'disclosure':spec.disclosure,'learning':learning}
            if spec.story_plan:
                manifest['story_plan']=spec.story_plan
                manifest['rights']['visuals']='Licensed Snow rig, attributed Blender Foundation; DreamShaper generated environments under recorded publisher image-use permissions; authored supporting geometry and animation'
                manifest['visual_asset_provenance']=json.loads((folder/'visual-assets.json').read_text())
            (folder/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
            guard();shutil.copytree(folder,dest)
            with self.db.connect() as c:
                c.execute('BEGIN IMMEDIATE');guard()
                if c.execute('SELECT 1 FROM generated_videos WHERE content_hash=?',(video_hash,)).fetchone(): raise ValueError('Duplicate generated output')
                sid='original:'+spec.channel_id;now=timestamp();permission='original-rights:'+spec.channel_id
                c.execute('INSERT OR IGNORE INTO streamers VALUES(?,?,?,?,?,?)',(sid,'original',spec.channel_id,spec.channel_id+' original content',now,now))
                rights='Owned procedural visuals and local synthetic narration; per-video manifest records sources and any licensed external assets. Campaign footage must never enter this workflow.'
                c.execute('INSERT OR IGNORE INTO content_permissions VALUES(?,?,?,1,1,NULL,NULL,?,?)',(permission,sid,rights,now,now))
                c.execute("INSERT INTO creator_rights VALUES(?,?,'authorized',?,'','',?) ON CONFLICT(streamer_id) DO UPDATE SET permission_id=excluded.permission_id,status=excluded.status,platforms_json=excluded.platforms_json",
                    (sid,permission,json.dumps(['youtube','instagram','facebook','pinterest','telegram']),now))
                clip='original-source:'+row['fingerprint']
                c.execute('INSERT INTO source_clips VALUES(?,?,?,\'original\',?,?,NULL,?,0,?,?)',(clip,sid,permission,row['fingerprint'],spec.topic,row['fingerprint'],now,now))
                c.execute('INSERT INTO generated_videos VALUES(?,?,?,?,?,?,\'draft\',?,?)',
                    (video_id,clip,job['id'],video_hash,str((dest/'video.mp4').relative_to(ROOT)),metadata['script'],now,now))
                c.execute('INSERT INTO original_artifacts VALUES(?,?,?,?,?,NULL,\'\',NULL)',
                    (video_id,spec.channel_id,json.dumps(manifest),json.dumps(metadata),json.dumps(qc)))
                c.execute("UPDATE original_jobs SET stage='completed',video_id=? WHERE job_id=?",(video_id,job['id']))
                self.business.action(c,'original_review','Review original script, source support, narration, captions, synthetic-media disclosure and video before private upload.','original-review:'+video_id)
                c.commit();committed=True
            self.learning.memory(spec.channel_id,'success','job:'+job['id'],{'video_id':video_id,'technical_passed':True,'strategy_id':learning.get('strategy_id') if learning else None,'creative_performance':'unmeasured'})
            return {'video_id':video_id,'path':str(dest/'video.mp4'),'qc':qc}
        except Exception as error:
            if not isinstance(error,Interrupted):self.learning.memory(spec.channel_id,'failure','fingerprint:'+row['fingerprint'],{'error':type(error).__name__,'block':isinstance(error,(ValueError,MediaError)),'remedy':'Correct invalid input before repeating; transient system failures retain bounded worker retries'})
            if isinstance(error,(ValueError,MediaError)):
                with self.db.connect() as c:c.execute('UPDATE processing_jobs SET max_retries=0 WHERE id=?',(job['id'],))
            with self.db.connect() as c: c.execute('UPDATE original_jobs SET stage=?,error=? WHERE job_id=?',
                ('interrupted' if isinstance(error,Interrupted) else 'rejected',type(error).__name__+': '+str(error)[:1000],job['id']))
            self.action(job['id'],'Original content needs attention: '+type(error).__name__+'; inspect the persisted render report. No upload was attempted.')
            raise
        finally:
            from backend.studio.learning import process_memory
            self.learning.resources(job['id'],time.monotonic()-started,time.process_time()-cpu_started,process_memory(),'completed' if committed else 'interrupted_or_failed')
            with self.db.connect() as c: c.execute('UPDATE original_jobs SET resource_seconds=resource_seconds+? WHERE job_id=?',(time.monotonic()-started,job['id']))
            if folder.exists(): remove_owned_tree(folder,'temp')
            if dest and not committed and dest.exists(): remove_owned_tree(dest,'generated')

    def verify(self,video_id,reviewed=False):
        with self.db.connect() as c:
            row=c.execute('SELECT v.*,a.channel_id,a.manifest_json,a.metadata_json,a.qc_json,a.reviewed_hash,a.review_evidence FROM generated_videos v JOIN original_artifacts a ON a.video_id=v.id WHERE v.id=?',(video_id,)).fetchone()
        if not row: raise ValueError('Original video not found')
        if not json.loads(row['qc_json']).get('passed'): raise ValueError('Original output failed quality checks')
        path=(ROOT/row['media_path']).resolve()
        if not path.is_relative_to((MEDIA/'generated').resolve()) or not path.is_file() or digest(path)!=row['content_hash']:
            raise ValueError('Original video is missing, unsafe or changed since QC')
        RightsGate(self.db).require_commercial_permission(row['source_clip_id'])
        manifest=json.loads(row['manifest_json'])
        if manifest.get('type')!='owned_original' or not manifest.get('research') or not manifest.get('disclosure'):
            raise ValueError('Original provenance/source/disclosure manifest is incomplete')
        if reviewed and (row['reviewed_hash']!=row['content_hash'] or not row['review_evidence']):
            raise ValueError('Original editorial and rights review required for this exact file')
        self.learning.gate(row,json.loads(row['metadata_json']),json.loads(row['qc_json']),manifest)
        return row,path,json.loads(row['metadata_json'])

    def review(self,video_id,evidence):
        if len(evidence.strip())<30: raise ValueError('Record substantive script, caption, visual and rights review evidence')
        row,_,_=self.verify(video_id)
        with self.db.connect() as c:
            c.execute('UPDATE original_artifacts SET reviewed_hash=?,review_evidence=?,reviewed_at=? WHERE video_id=?',(row['content_hash'],evidence,time.time(),video_id))
            c.execute("UPDATE generated_videos SET status='reviewed' WHERE id=?",(video_id,))
            c.execute("UPDATE business_actions SET status='completed' WHERE dedupe_key=?",('original-review:'+video_id,))
        return {'reviewed':True,'hash':row['content_hash'],'public_enabled':False}

    def save_idea(self,body:Idea):
        from backend.business.models import public_url
        for u in body.source_urls: public_url(u)
        key=fingerprint([body.kind,body.title.lower().strip()]);data=body.model_dump()
        # Actual earnings are never invented; low-cost demand-led work can be explored with no earnings history.
        data['ranking']={'score':round(body.demand_score*50+min(30,(body.actual_earnings_paise or 0)/10000)-min(15,body.production_cost_paise/1000)-min(20,body.manual_minutes/15),2),
            'earnings_known':body.actual_earnings_paise is not None,'mode':'Evidence-based proposal only; no automatic product build/deployment/purchases'}
        with self.db.connect() as c:
            c.execute('INSERT INTO opportunity_ideas VALUES(?,?,?,?,?,?) ON CONFLICT(fingerprint) DO UPDATE SET data_json=excluded.data_json',
                (str(uuid4()),key,body.kind,body.title,json.dumps(data),time.time()))
        return data

    def status(self):
        with self.db.connect() as c:
            jobs=[dict(r) for r in c.execute('SELECT o.*,j.status,j.attempts FROM original_jobs o JOIN processing_jobs j ON j.id=o.job_id ORDER BY o.created_at DESC LIMIT 50')]
            videos=[dict(r) for r in c.execute('SELECT v.id,v.media_path,v.content_hash,a.channel_id,a.metadata_json,a.qc_json,a.reviewed_hash FROM original_artifacts a JOIN generated_videos v ON v.id=a.video_id ORDER BY v.created_at DESC LIMIT 50')]
            topics=[dict(r) for r in c.execute('SELECT * FROM research_topics ORDER BY created_at DESC LIMIT 50')]
            ideas=[json.loads(r[0]) for r in c.execute('SELECT data_json FROM opportunity_ideas ORDER BY created_at DESC LIMIT 100')]
            spent=c.execute('SELECT coalesce(sum(paise),0) FROM studio_spend WHERE month=?',(self.governor.day()[:7],)).fetchone()[0]
        for job in jobs:
            if job['stage']=='rendering' and not job.get('video_id'):
                try:
                    spec=json.loads(job['spec_json'])
                    if spec.get('visual')=='story_animation':
                        from backend.studio.story_engine import StoryPlan
                        from backend.studio.story_pipeline import cache_key
                        path=MEDIA/'cinematic'/('story-'+cache_key(StoryPlan.model_validate(spec['story_plan'])))/'render-progress.json'
                        if path.is_file() and path.stat().st_size<4096:
                            progress=json.loads(path.read_text());job['render_progress']={k:progress[k] for k in ('frame','total','seconds')}
                except (ValueError,KeyError,OSError):pass
        return {'policy':self.governor.policy().model_dump(),'channels':self.channels(),'jobs':jobs,'videos':videos,
            'topics':topics,'feeds':list(FEEDS),'ideas':sorted(ideas,key=lambda x:x['ranking']['score'],reverse=True),'spent_paise':spent,
            'visual_generation':{'working':'Validated story/action graphs, reusable professional human rig and supporting characters, camera grammar, Turbo narration, original score and legacy templates','raster_ai':'DreamShaper 8 local Vulkan generation, measured on RTX 4050; text-to-image environments combined with rig-driven 3D animation, not generative video'},
            'optimization':'Measured YouTube analytics and real earnings are available for prioritization; no performance lift is assumed without a sample'}

    def tick(self):
        if self.queue.state()['state']!='running': return
        now=time.time()
        try:
            from backend.studio.opportunities import discover
            discover(self)
        except Exception as error: self.action('opportunity-feed','Demand discovery deferred: '+type(error).__name__+'. Existing proposals retained.')
        with self.db.connect() as c:
            channels=c.execute('SELECT * FROM niche_channels WHERE next_run<=?',(now,)).fetchall()
        for channel in channels:
            config=json.loads(channel['config_json'])
            with self.db.connect() as c: c.execute('UPDATE niche_channels SET next_run=? WHERE id=?',(now+config.get('interval_hours',12)*3600,channel['id']))
            # Discovery can run unattended; generation only consumes a previously approved complete spec.
            try: self.discover(channel['id'],'India trends')
            except Exception as error: self.action('feed:'+channel['id'],'Permitted trend feed unavailable: '+type(error).__name__+'. Cached leads retained.')
            if config.get('auto_generate'):
                with self.db.connect() as c: topics=[dict(t) for t in c.execute("SELECT * FROM research_topics WHERE channel_id=? AND state='approved' ORDER BY created_at LIMIT 100",(channel['id'],))]
                ranked=self.learning.rank_topics(channel['id'],topics);topic=ranked[0] if ranked else None
                if topic:
                    try:
                        self.queue_original(OriginalSpec.model_validate(json.loads(topic['data_json'])))
                        with self.db.connect() as c: c.execute("UPDATE research_topics SET state='queued' WHERE id=?",(topic['id'],))
                    except Exception as error: self.action('topic:'+topic['id'],'Approved topic deferred: '+type(error).__name__)
