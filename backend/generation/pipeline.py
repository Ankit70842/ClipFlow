import json
from pathlib import Path
import shutil
import time
from uuid import uuid4
from backend.generation.campaigns import Campaign,ROOT,MEDIA,asset_path
from backend.generation import ai
from backend.generation.media import MediaError,Interrupted,probe,digest,extract_audio,choose_highlight,audio_events,scene_events,run
from backend.generation.captions import write_captions
from backend.generation.render import render,quality_check
from backend.pipeline.rights import RightsGate
from backend.workers.queue import timestamp


class Pipeline:
    def __init__(self,db,queue):
        self.db,self.queue=db,queue
        from backend.studio.policy import Governor
        self.governor=Governor(db)

    def schedule(self):
        scheduled=0
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT state FROM automation_settings').fetchone()[0]!='running':
                return 0
            campaign=conn.execute('SELECT * FROM campaigns WHERE active=1').fetchone()
            if not campaign:
                return 0
            from backend.production import enabled
            if enabled(conn) and not conn.execute('SELECT 1 FROM business_opportunities WHERE generation_campaign_id=?',(campaign['id'],)).fetchone(): return 0
            template=Campaign.model_validate_json(campaign['config_json'])
            # Synthetic discovery records have no footage and must never be fabricated into source videos.
            candidates=conn.execute('''SELECT t.* FROM candidate_tasks t JOIN discovered_metadata m ON m.clip_id=t.clip_id
                WHERE t.status='queued' AND m.local_path IS NOT NULL AND m.available=1
                AND NOT EXISTS(SELECT 1 FROM render_jobs r WHERE r.candidate_id=t.id)
                AND NOT EXISTS(SELECT 1 FROM generated_videos v WHERE v.source_clip_id=t.clip_id)
                ORDER BY t.created_at LIMIT 20''').fetchall()
            for task in candidates:
                from backend.production import enabled
                if enabled(conn):
                    source=conn.execute('SELECT c.synthetic,m.provenance FROM source_clips c JOIN discovered_metadata m ON m.clip_id=c.id WHERE c.id=?',(task['clip_id'],)).fetchone()
                    if not source or source['synthetic'] or source['provenance'] in ('synthetic','validation'): continue
                from backend.business.service import Business
                try: Business(self.db,self.queue).guard_generation(conn,campaign['id'],task['clip_id'],scheduling=True)
                except PermissionError: continue
                if conn.execute("SELECT count(*) FROM processing_jobs WHERE status IN('pending','running','retry_scheduled')").fetchone()[0]>=1000:
                    break
                job_id=str(uuid4());now=timestamp()
                from backend.studio.policy import Governor
                try: Governor(self.db).reserve('campaign:'+task['id'],'short',conn)
                except ValueError: break
                conn.execute('''INSERT INTO processing_jobs(id,idempotency_key,kind,status,max_retries,retry_delay,duration,available_at,created_at,updated_at)
                    VALUES(?,?,'demo_success','pending',1,10,0,?,?,?)''',
                    (job_id,'render:'+task['id'],time.time(),now,now))
                conn.execute('INSERT INTO render_jobs(job_id,candidate_id,campaign_id,template_json,updated_at) VALUES(?,?,?,?,?)',
                    (job_id,task['id'],campaign['id'],template.model_dump_json(),now))
                conn.execute("UPDATE candidate_tasks SET reason='Campaign video render queued' WHERE id=?",(task['id'],))
                self.queue.log(conn,'Campaign render queued',job_id)
                scheduled+=1
            conn.commit()
        return scheduled

    def is_render(self,job_id):
        with self.db.connect() as conn:
            return bool(conn.execute('SELECT 1 FROM render_jobs WHERE job_id=?',(job_id,)).fetchone())

    def stage(self,job_id,stage,report=None):
        with self.db.connect() as conn:
            if report is None:
                conn.execute('UPDATE render_jobs SET stage=?,updated_at=? WHERE job_id=?',(stage,timestamp(),job_id))
            else:
                conn.execute('UPDATE render_jobs SET stage=?,report_json=?,updated_at=? WHERE job_id=?',(stage,json.dumps(report),timestamp(),job_id))

    def run(self,job,stop=lambda:False):
        started=time.monotonic()
        job_id=job['id']
        with self.db.connect() as conn:
            existing=conn.execute('SELECT id,source_clip_id,media_path FROM generated_videos WHERE job_id=?',(job_id,)).fetchone()
            if existing and (ROOT/existing['media_path']).is_file():
                return {'video_id':existing['id'],'recovered_completed_output':True}
            row=conn.execute('''SELECT r.*,t.clip_id,t.status AS candidate_status,m.local_path,c.content_hash,c.streamer_id
                FROM render_jobs r JOIN candidate_tasks t ON t.id=r.candidate_id
                JOIN discovered_metadata m ON m.clip_id=t.clip_id JOIN source_clips c ON c.id=t.clip_id WHERE r.job_id=?''',(job_id,)).fetchone()
        if not row:
            raise MediaError('Render task not found')
        campaign=Campaign.model_validate_json(row['template_json'])
        def guard():
            try: self.governor.heavy()
            except InterruptedError as error: raise Interrupted(str(error)) from None
            if stop() or self.queue.state()['state']!='running' or self.queue.get(job_id)['status']!='running':
                raise Interrupted('Generation paused or stopped')
            with self.db.connect() as conn:
                candidate=conn.execute('SELECT status FROM candidate_tasks WHERE id=?',(row['candidate_id'],)).fetchone()
                from backend.business.service import Business
                Business(self.db,self.queue).guard_generation(conn,row['campaign_id'],row['clip_id'],runtime_seconds=time.monotonic()-started,job_id=job_id)
            if not candidate or candidate['status']!='queued':
                raise PermissionError('Candidate is blocked or no longer queued')
            RightsGate(self.db).require_campaign_permission(row['clip_id'],row['campaign_id'],commentary_required=campaign.commentary)
        guard()
        source=asset_path(str(Path(row['local_path']).resolve().relative_to(MEDIA.resolve())))
        folder=MEDIA/'temp'/job_id
        if folder.exists():
            if not folder.resolve().is_relative_to((MEDIA/'temp').resolve()):
                raise MediaError('Unsafe temporary path')
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        final=None;completed=False
        try:
            self.stage(job_id,'validating source')
            source_hash=digest(source,guard)
            if not row['content_hash'] or source_hash!=row['content_hash']:
                raise MediaError('Source changed since discovery; rediscover the file')
            info=probe(source)
            if not info['width'] or not info['audio']:
                raise MediaError('Source must contain readable video and audio')
            if info['duration']>campaign.max_source_minutes*60:
                raise MediaError('Source exceeds campaign analysis resource limit')
            with self.db.connect() as conn:
                rights=conn.execute('SELECT attribution FROM creator_rights WHERE streamer_id=?',(row['streamer_id'],)).fetchone()
            if rights and rights['attribution'] and rights['attribution'] not in campaign.attribution:
                campaign=campaign.model_copy(update={'attribution':' · '.join(filter(None,[campaign.attribution,rights['attribution']]))})
            self.stage(job_id,'transcribing')
            extract_audio(source,folder/'source.wav',0,info['duration'],guard)
            segments=ai.transcribe(folder/'source.wav',campaign.language,guard)
            if campaign.require_speech and not segments:
                raise MediaError('No intelligible speech detected')
            if info['duration']<=60 and info['duration']<=campaign.max_duration:
                energies=[];scenes=[]
            else:
                self.stage(job_id,'finding highlight')
                energies=audio_events(folder/'source.wav')
                scenes=scene_events(source,info['duration'],folder,guard)
            start,duration,selection=choose_highlight(info['duration'],campaign,energies,scenes,segments)
            selected=[]
            for segment in segments:
                if segment['end']<=start or segment['start']>=start+duration:
                    continue
                selected.append({'start':max(0,segment['start']-start),'end':min(duration,segment['end']-start),'text':segment['text'],
                    'avg_logprob':segment.get('avg_logprob',-10),'no_speech_prob':segment.get('no_speech_prob',1),
                    'words':[dict(w,start=max(0,w['start']-start),end=min(duration,w['end']-start)) for w in segment['words'] if w['end']>start and w['start']<start+duration]})
            self.stage(job_id,'generating original copy')
            if selected:
                metadata=ai.generate(selected,campaign,guard)
            elif not campaign.require_speech and not campaign.commentary:
                metadata={'hook':'','commentary':'','title':campaign.name,'description':'\n'.join(filter(None,[campaign.brief,campaign.attribution,campaign.disclosure,' '.join('#'+t.lstrip('#') for t in campaign.hashtags)])),
                    'hashtags':campaign.hashtags,'model':'none; campaign permits speechless original assets','editorial_review_required':True}
            else:
                raise MediaError('Insufficient transcript context for original commentary')
            extract_audio(source,folder/'clip.wav',start,duration,guard)
            audio=folder/'clip.wav'
            if campaign.narration:
                self.stage(job_id,'local narration')
                ai.speak(metadata['commentary'],folder/'narration.wav',guard)
                if probe(folder/'narration.wav')['duration']>duration-1:
                    raise MediaError('Narration is longer than the selected segment')
                run(['-i',audio,'-i',folder/'narration.wav','-filter_complex','[0:a]volume=0.25[a];[a][1:a]amix=inputs=2:duration=first:normalize=0','-ar',16000,'-ac',1,folder/'narrated.wav'],folder,guard)
                audio=folder/'narrated.wav'
                selected=ai.transcribe(audio,campaign.language,guard)
            if campaign.music:
                music=asset_path(campaign.music)
                run(['-i',audio,'-stream_loop','-1','-i',music,'-filter_complex',f'[1:a]volume={campaign.music_volume}[m];[0:a][m]amix=inputs=2:duration=first:normalize=0','-t',duration,'-ar',16000,'-ac',1,folder/'mixed.wav'],folder,guard)
                audio=folder/'mixed.wav'
            confidence=ai.caption_confidence(selected) if campaign.captions and selected else {'review_required':True,'reason':'No spoken captions'}
            _,cues=write_captions(selected,campaign,duration,folder,metadata['hook'],metadata['commentary'])
            self.stage(job_id,'rendering')
            output,encoder,layout=render(source,audio,campaign,start,duration,info,folder,guard)
            self.stage(job_id,'quality control')
            qc=quality_check(output,campaign,duration,cues,metadata,folder,guard)
            qc.update({'highlight':selection,'trim_start':start,'layout':layout,'source_hash_verified':True})
            qc['caption_confidence']=confidence
            qc['asset_permissions']={'logo':bool(campaign.logo_evidence) if campaign.logo else None,'music':bool(campaign.music_evidence) if campaign.music else None}
            self.stage(job_id,'quality control',qc)
            if not qc['passed']:
                raise MediaError('Quality control rejected output: '+', '.join(qc['errors']))
            guard()
            if digest(source,guard)!=source_hash:
                raise MediaError('Source changed during processing')
            content_hash=digest(output,guard)
            video_id=str(uuid4())
            dest=MEDIA/'generated'/video_id
            dest.mkdir(parents=True)
            final=dest
            shutil.copyfile(output,dest/'video.mp4')
            shutil.copyfile(folder/'captions.ass',dest/'captions.ass')
            (dest/'metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
            (dest/'quality.json').write_text(json.dumps(qc,indent=2),encoding='utf-8')
            (dest/'transcript.json').write_text(json.dumps(selected,ensure_ascii=False),encoding='utf-8')
            elapsed=round(time.monotonic()-started,2)
            with self.db.connect() as conn:
                conn.execute('BEGIN IMMEDIATE')
                guard() # Rights and automation are rechecked at the publication-to-dashboard boundary.
                if conn.execute('SELECT 1 FROM generated_videos WHERE content_hash=? OR source_clip_id=?',(content_hash,row['clip_id'])).fetchone():
                    raise MediaError('Duplicate generated output or previously processed source')
                now=timestamp()
                conn.execute('INSERT INTO generated_videos VALUES(?,?,?,?,?,?,?,?,?)',
                    (video_id,row['clip_id'],job_id,content_hash,str((dest/'video.mp4').relative_to(ROOT)),metadata['commentary'],'draft',now,now))
                conn.execute('INSERT INTO video_artifacts VALUES(?,?,?,?,?,?,?,?)',
                    (video_id,row['campaign_id'],json.dumps(metadata),json.dumps(qc),json.dumps(selected),encoder,elapsed,now))
                conn.execute("UPDATE candidate_tasks SET status='processed',reason='Generated draft; publishing disabled',updated_at=? WHERE id=?",(now,row['candidate_id']))
                conn.execute("UPDATE render_jobs SET stage='completed',metadata_json=?,report_json=?,updated_at=? WHERE job_id=?",(json.dumps(metadata),json.dumps(qc),now,job_id))
                conn.commit()
            completed=True
            return {'video_id':video_id,'path':str(dest/'video.mp4'),'processing_seconds':elapsed,'encoder':encoder,'qc':qc,'metadata':metadata}
        except Exception as error:
            self.stage(job_id,'interrupted' if isinstance(error,Interrupted) else 'rejected',{'error':str(error)[:2000],'type':type(error).__name__})
            raise
        finally:
            with self.db.connect() as conn:
                conn.execute('UPDATE render_jobs SET resource_seconds=resource_seconds+? WHERE job_id=?',(time.monotonic()-started,job_id))
            if folder.resolve().is_relative_to((MEDIA/'temp').resolve()):
                shutil.rmtree(folder,ignore_errors=True)
            if final and not completed and final.resolve().is_relative_to((MEDIA/'generated').resolve()):
                shutil.rmtree(final,ignore_errors=True)
