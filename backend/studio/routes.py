import json
from pathlib import Path
import time
from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import Field
from backend.studio.models import Strict, OriginalSpec, Niche, Idea
from backend.studio.policy import Policy
from backend.studio.social import Connect
from backend.studio.service import fingerprint
from backend.studio.publishing import Profile,save_profile,choose_time,overview


class Review(Strict):
    evidence: str=Field(min_length=30,max_length=3000)


class Discover(Strict):
    channel_id: str='scene-decoded'
    feed: str='India trends'


class Prepare(Strict):
    connection_id: str
    video_id: str
    format: str
    due_at: float | None=None

class AudioPrepare(Strict):
    video_id:str=Field(max_length=80)
    platform:str=Field(pattern=r'^(instagram|facebook|pinterest|youtube)$')

class CreativeRefresh(Strict):
    mode:str=Field(default='popular',pattern=r'^(popular|recent)$')

class LaunchMaintenance(AudioPrepare):
    include_research:bool=True

class LearningFeedback(Strict):
    channel_id:str=Field(max_length=80)
    subject:str=Field(max_length=180)
    note:str=Field(min_length=10,max_length=2000)
    rating:int | None=Field(default=None,ge=1,le=5)
    block:bool=False
    category:str=Field(default='general',pattern='^(general|hook|storytelling|pacing|visuals|narration|captions|originality)$')

class LearningExperiment(Strict):
    channel_id:str=Field(max_length=80)
    changes:dict=Field(max_length=1)

class LearningRollback(Strict):
    channel_id:str=Field(max_length=80)
    reason:str=Field(min_length=10,max_length=1000)


class SocialApproval(Review):
    acknowledgement: str
    activate_global:bool=False
    reviewed_video_id:str | None=Field(default=None,max_length=80)


class Arm(Review):
    public_media_url: str | None=None
    image_urls: list[str]=Field(default_factory=list,max_length=10)


def studio_router(studio,social):
    r=APIRouter(prefix='/api/studio')
    @r.get('/status')
    def status(): return studio.status()
    @r.post('/policy')
    def policy(body:Policy): return studio.governor.save(body)
    @r.post('/channels')
    def channels(body:Niche): return studio.save_channel(body)
    @r.post('/discover')
    def discover(body:Discover): return studio.discover(body.channel_id,body.feed)
    @r.post('/research')
    def research(body:OriginalSpec): return {'sources':studio.research(body),'human_review_required':True}
    @r.post('/topics/approve')
    def approve(body:OriginalSpec):
        studio.research(body)
        from uuid import uuid4
        key=fingerprint(body.model_dump())
        with studio.db.connect() as c:
            c.execute("INSERT INTO research_topics VALUES(?,?,?,?,?,'approved',?) ON CONFLICT(fingerprint) DO UPDATE SET data_json=excluded.data_json,state='approved'",
                (str(uuid4()),body.channel_id,key,body.topic,body.model_dump_json(),time.time()))
        return {'approved_for_generation':True,'approved_for_publication':False}
    @r.post('/originals')
    def originals(body:OriginalSpec): return studio.queue_original(body)
    @r.get('/cinematic/example')
    def cinematic_example():
        from backend.studio.cinematic import example
        return example()
    from backend.studio.story_engine import StoryRequest
    @r.post('/story/plan')
    def story_plan(body:StoryRequest):
        from backend.studio.story_engine import plan_story,as_spec
        with studio.db.connect() as c:row=c.execute('SELECT manifest_json FROM original_artifacts ORDER BY rowid DESC LIMIT 1').fetchone()
        prior=json.loads(row[0]).get('story_plan',{}).get('motif') if row else None
        learning=studio.learning.context('curiosity-rendered',str(body.seed))
        data=body.model_dump()
        if data['motif']=='auto' and learning['settings']['story_format'] in ('comic_misunderstanding','unexpected_helper'):data['motif']='unexpected_guest'
        plan=plan_story(StoryRequest.model_validate(data),[prior] if prior else [])
        for shot in plan.shots:shot.pause=learning['settings']['beat_pause']
        result=as_spec(plan);result['strategy_ref']=learning['strategy_id'];result['strategy_applied']=['story_format','beat_pause'];return result
    from backend.studio.story_director import DirectorRequest
    @r.post('/story/direct')
    def direct_story(body:DirectorRequest):
        from backend.studio.story_director import direct
        def guard():
            from backend.generation.media import Interrupted
            if studio.queue.state()['state']!='running':raise Interrupted('Start automation before running the local director')
            studio.governor.heavy()
        learning=studio.learning.context('curiosity-rendered',str(body.seed),body.idea)
        result=direct(body,guard,preferences=learning);result['strategy_ref']=learning['strategy_id']
        if result['research_evidence'].startswith('Original fiction planned by'):result['strategy_applied']=['story_format','target_seconds','writer_temperature','beat_pause']
        return result
    @r.post('/review/{video_id}')
    def review(video_id:str,body:Review): return studio.review(video_id,body.evidence)
    @r.post('/ideas')
    def ideas(body:Idea): return studio.save_idea(body)
    @r.post('/ideas/discover')
    def discover_ideas():
        from backend.studio.opportunities import discover
        return discover(studio)
    @r.get('/social')
    def social_status(): return social.status()
    @r.get('/publishing')
    def publishing_status():return overview(studio)
    @r.post('/platform-audio')
    def platform_audio(body:AudioPrepare):return social.maintenance.audio(body.video_id,body.platform)
    @r.post('/maintenance/launch')
    def launch_maintenance(body:LaunchMaintenance):
        audio=social.maintenance.audio(body.video_id,body.platform)
        research=social.maintenance.research() if body.include_research else None
        return {'audio':audio,'research':research,'notification':'Windows completion/failure alert; Telegram remains deferred','public_enabled':False}
    @r.get('/maintenance/{job_id}')
    def maintenance_job(job_id:str):return social.maintenance.status(job_id)
    @r.get('/platform-audio/{job_id}/file')
    def delivery_file(job_id:str):
        state=social.maintenance.status(job_id)
        if state['task']!='platform_audio' or state['status']!='completed':raise ValueError('Audio delivery is not ready')
        with studio.db.connect() as c:payload=json.loads(c.execute('SELECT payload_json FROM maintenance_jobs WHERE job_id=?',(job_id,)).fetchone()[0])
        from backend.studio.platform_audio import cached
        delivery=cached(studio.db,payload['video_id'],payload['platform'])
        if not delivery['ready']:raise ValueError('Delivery validation failed')
        return FileResponse(delivery['path'],media_type='video/mp4',filename='Curiosity-Rendered-'+payload['platform']+'.mp4')
    @r.get('/creative')
    def creative_intelligence():
        from backend.studio.creative import snapshot
        return snapshot(studio.db)
    @r.get('/learning')
    def learning_status():return studio.learning.snapshot()
    @r.post('/learning/feedback')
    def learning_feedback(body:LearningFeedback):return studio.learning.feedback(body.channel_id,body.subject,body.note,body.rating,body.block,body.category)
    @r.post('/learning/experiment')
    def learning_experiment(body:LearningExperiment):return studio.learning.experiment(body.channel_id,body.changes)
    @r.post('/learning/rollback')
    def learning_rollback(body:LearningRollback):return studio.learning.rollback(body.channel_id,body.reason)
    @r.post('/creative/research')
    def queue_creative(body:CreativeRefresh):return social.maintenance.research(body.mode)
    @r.post('/publishing/{platform}/{cid}')
    def publishing_profile(platform:str,cid:str,body:Profile):return save_profile(studio.db,platform+':'+cid,body)
    @r.post('/publishing/{platform}/{cid}/suggest')
    def suggest_time(platform:str,cid:str):
        if platform not in ('youtube','social'):raise ValueError('Unknown platform account')
        with studio.db.connect() as c:
            table='youtube_connections' if platform=='youtube' else 'social_connections'
            row=c.execute('SELECT * FROM '+table+' WHERE id=?',(cid,)).fetchone()
        if not row:raise KeyError(cid)
        return choose_time(studio.db,platform+':'+cid,row['channel_id'] if platform=='social' else 'scene-decoded')
    @r.get('/publishing-setup')
    def publishing_setup():return FileResponse(Path(__file__).resolve().parents[2]/'PUBLISHING-SETUP.md',media_type='text/plain')
    @r.post('/social/{cid}/check')
    def check_destination(cid:str):
        connection,token=social.credentials(cid)
        return {'identity':social.ensure_destination(connection,token),'public_enabled':False,'live_publishing_tested':False}
    @r.post('/social/connect')
    def connect(body:Connect): return social.connect(body)
    @r.post('/social/prepare')
    def prepare(body:Prepare): return social.prepare(body.connection_id,body.video_id,body.format,body.due_at)
    @r.post('/social/{connection_id}/approve')
    def approve_social(connection_id:str,body:SocialApproval):
        from backend.studio.transports import approve
        return approve(social,connection_id,body.evidence,body.acknowledgement,body.activate_global,body.reviewed_video_id)
    @r.post('/social/{connection_id}/analytics')
    def social_analytics(connection_id:str):return social.analytics(connection_id)
    @r.post('/social/outbox/{outbox_id}/arm')
    def arm_social(outbox_id:str,body:Arm):
        from backend.studio.transports import arm
        return arm(social,outbox_id,body.evidence,body.public_media_url,body.image_urls)
    @r.get('/files/{video_id}/{name}')
    def file(video_id:str,name:str):
        if name not in ('video.mp4','thumbnail.jpg','carousel-1.jpg','carousel-2.jpg','carousel-3.jpg','captions.ass','manifest.json','quality.json','metadata.json','transcript.json','story-plan.json','visual-assets.json','caption-alignment.json','raw-transcript.json'):
            raise ValueError('Unknown original-content artifact')
        _,path,_=studio.verify(video_id)
        target=path.parent/name
        if not target.is_file(): raise ValueError('Artifact is missing')
        return FileResponse(target)
    @r.get('/export/{video_id}')
    def export(video_id:str,platform:str | None=None): return FileResponse(social.export(video_id,platform),filename='ClipFlow-'+video_id+'.zip',media_type='application/zip')
    @r.get('/reports')
    def reports():
        with studio.db.connect() as c: return [json.loads(r[0]) for r in c.execute('SELECT data_json FROM studio_reports ORDER BY created_at DESC LIMIT 12')]
    @r.get('/actions')
    def actions():
        out=studio.business.actions()['actions']
        return {'actions':out}
    @r.get('/optimization')
    def optimization():
        with studio.db.connect() as c:
            rows=c.execute('SELECT a.data_json,u.video_id FROM youtube_analytics a JOIN youtube_uploads u ON u.id=a.upload_id').fetchall()
        return {'measured_reports':[{'video_id':r['video_id'],'data':json.loads(r['data_json'])} for r in rows],
            'recommendation':'Keep the initial two-Short cap. Compare retention and verified earnings before changing formats.' if len(rows)<5 else 'Review retention, audience geography and recorded earnings by niche; test one editorial change at a time.',
            'auto_increase_limit':False,'minimum_sample':5,'performance_claim':'No forecast or guaranteed earnings'}
    @r.get('/example')
    def example():
        return json.loads((Path(__file__).parent/'frame-rate-example.json').read_text(encoding='utf8'))
    @r.post('/benchmark')
    def benchmark():
        if studio.queue.state()['state']!='running': raise ValueError('Start automation before a visual benchmark; emergency stop is respected')
        from backend.studio.benchmark import benchmark
        return benchmark(studio.governor)
    return r
