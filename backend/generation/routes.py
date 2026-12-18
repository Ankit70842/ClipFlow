import json
from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,ConfigDict
from backend.generation.campaigns import Campaign,ROOT,MEDIA
from backend.pipeline.rights import RightsGate
from backend.workers.queue import timestamp


class CampaignSave(BaseModel):
    model_config=ConfigDict(extra='forbid')
    template: Campaign
    active: bool=True


def generation_router(pipeline):
    router=APIRouter(prefix='/api/generation')
    db=pipeline.db

    @router.get('/campaigns')
    def campaigns():
        with db.connect() as conn:
            return [dict(r)|{'template':json.loads(r['config_json'])} for r in conn.execute('SELECT * FROM campaigns ORDER BY name')]

    @router.post('/campaigns')
    def save(body:CampaignSave):
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            prior=conn.execute('SELECT id FROM campaigns WHERE name=?',(body.template.name,)).fetchone()
            cid=prior[0] if prior else str(uuid4())
            if not prior and conn.execute('SELECT count(*) FROM campaigns').fetchone()[0]>=100:
                raise HTTPException(409,'Campaign limit reached')
            if body.active:
                conn.execute('UPDATE campaigns SET active=0')
            now=timestamp()
            conn.execute('''INSERT INTO campaigns VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                config_json=excluded.config_json,active=excluded.active,updated_at=excluded.updated_at''',
                (cid,body.template.name,body.template.model_dump_json(),int(body.active),now,now))
            conn.commit()
        return {'id':cid,'active':body.active}

    @router.get('/status')
    def status():
        with db.connect() as conn:
            rows=conn.execute('''SELECT r.*,j.status,j.attempts,j.last_error FROM render_jobs r JOIN processing_jobs j ON j.id=r.job_id ORDER BY j.created_at DESC LIMIT 50''').fetchall()
        from backend.generation.ai import MODELS
        return {'jobs':[dict(r) for r in rows],'models':{'whisper_tiny':(MODELS/'whisper-tiny/model.bin').is_file(),'local_llm':(MODELS/'qwen-0.5b-q4.gguf').is_file()},'publishing_enabled':False}

    @router.post('/schedule')
    def schedule():
        if pipeline.queue.state()['state']!='running':
            raise HTTPException(409,'Start automation first')
        return {'scheduled':pipeline.schedule()}

    @router.post('/retry/{job_id}')
    def retry(job_id:str):
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT r.*,j.status FROM render_jobs r JOIN processing_jobs j ON j.id=r.job_id WHERE r.job_id=?',(job_id,)).fetchone()
            if not row:
                raise HTTPException(404,'Render not found')
            if row['status'] not in ('failed','cancelled'):
                raise HTTPException(409,'Only failed or cancelled renders can be retried')
            current=conn.execute('SELECT config_json FROM campaigns WHERE id=?',(row['campaign_id'],)).fetchone()
            task=conn.execute('SELECT clip_id FROM candidate_tasks WHERE id=?',(row['candidate_id'],)).fetchone()
            RightsGate(db).require_campaign_permission(task['clip_id'],row['campaign_id'],commentary_required=json.loads(current[0])['commentary'])
            conn.execute("UPDATE processing_jobs SET status='pending',attempts=0,last_error=NULL,available_at=0 WHERE id=?",(job_id,))
            conn.execute("UPDATE candidate_tasks SET status='queued' WHERE id=?",(row['candidate_id'],))
            conn.execute("UPDATE render_jobs SET stage='queued',template_json=? WHERE job_id=?",(current[0],job_id))
            conn.commit()
        return {'status':'pending'}

    @router.get('/videos')
    def videos():
        with db.connect() as conn:
            rows=conn.execute('''SELECT v.*,a.campaign_id,a.metadata_json,a.qc_json,a.encoder,a.processing_seconds,r.template_json
                FROM generated_videos v JOIN video_artifacts a ON a.video_id=v.id JOIN render_jobs r ON r.job_id=v.job_id ORDER BY v.created_at DESC LIMIT 100''').fetchall()
        results=[]
        for row in rows:
            item=dict(row)
            try:
                RightsGate(db).require_campaign_permission(row['source_clip_id'],row['campaign_id'],commentary_required=json.loads(row['template_json'])['commentary'])
                playable=True
            except PermissionError:
                playable=False
            results.append(item|{'metadata':json.loads(row['metadata_json']),'qc':json.loads(row['qc_json']),'playable':playable,'video_url':'/api/generation/videos/'+row['id']+'/video'})
        with db.connect() as conn:
            originals=conn.execute('SELECT v.*,a.metadata_json,a.qc_json FROM generated_videos v JOIN original_artifacts a ON a.video_id=v.id ORDER BY v.created_at DESC LIMIT 100').fetchall()
        for row in originals:
            allowed=True
            try: RightsGate(db).require_commercial_permission(row['source_clip_id'])
            except PermissionError: allowed=False
            path=(ROOT/row['media_path']).resolve()
            qc=json.loads(row['qc_json'])
            results.append(dict(row)|{'metadata':json.loads(row['metadata_json']),'qc':json.loads(row['qc_json']),
                'playable':allowed and path.is_relative_to((MEDIA/'generated').resolve()) and path.is_file(),
                'encoder':qc.get('encoder'),'processing_seconds':qc.get('processing_seconds'),
                'video_url':'/api/studio/files/'+row['id']+'/video.mp4','origin':'owned_original'})
        return results

    @router.get('/videos/{video_id}/{kind}')
    def file(video_id:str,kind:str):
        files={'video':('video.mp4','video/mp4'),'metadata':('metadata.json','application/json'),'subtitles':('captions.ass','text/plain'),'quality':('quality.json','application/json')}
        if kind not in files:
            raise HTTPException(404,'Unknown artifact')
        with db.connect() as conn: original=conn.execute('SELECT 1 FROM original_artifacts WHERE video_id=?',(video_id,)).fetchone()
        if original:
            from backend.studio.service import Studio
            from backend.business.service import Business
            _,source,_=Studio(db,pipeline.queue,Business(db,pipeline.queue)).verify(video_id)
            target=source.parent/files[kind][0]
            if not target.is_file(): raise HTTPException(404,'Artifact missing')
            return FileResponse(target,media_type=files[kind][1],filename=files[kind][0],content_disposition_type='inline' if kind=='video' else 'attachment')
        with db.connect() as conn:
            row=conn.execute('''SELECT v.*,r.template_json,r.campaign_id FROM generated_videos v JOIN render_jobs r ON r.job_id=v.job_id
                JOIN video_artifacts a ON a.video_id=v.id WHERE v.id=?''',(video_id,)).fetchone()
        if not row:
            raise HTTPException(404,'Video not found')
        RightsGate(db).require_campaign_permission(row['source_clip_id'],row['campaign_id'],commentary_required=json.loads(row['template_json'])['commentary'])
        path=(ROOT/row['media_path']).parent/files[kind][0]
        if not path.resolve().is_relative_to((MEDIA/'generated').resolve()) or not path.is_file():
            raise HTTPException(404,'Artifact missing')
        return FileResponse(path,media_type=files[kind][1],filename=files[kind][0],content_disposition_type='inline' if kind=='video' else 'attachment')
    return router
