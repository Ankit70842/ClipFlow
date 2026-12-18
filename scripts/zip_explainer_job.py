"""One authored Zip short. Offline, checkpointed production; never publishes."""
import sys,os,json,time,math,wave,shutil,re,traceback,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
import numpy as np
import ctypes
from backend.database import Database
from backend.workers.queue import Queue,timestamp
from backend.business.service import Business
from backend.notifications import Notifications
from backend.studio.policy import Governor
from backend.studio.local_process import execute
from backend.generation.media import run,probe,digest,MediaError
from backend.studio.story_pipeline import captions,script_similarity
from backend.generation import ai
from backend.generation.captions import stamp,clean
from backend.process_lock import ProcessLock
from zip_explainer_art import frame

JOB='zip-phone-20261126';VIDEO='91ace916-c31f-43aa-8560-e366abc0a610'
FOLDER=ROOT/'media/cinematic/zip-phone';DEST=ROOT/'media/generated'/VIDEO
TEXT=["Your phone just sabotaged your game. It's not being petty.",
"Zip maxed the graphics, plugged in the charger... and became a pocket radiator.",
"Hard work makes heat. Get too hot, and the phone starts protecting itself.",
"It may slow processing, dim the screen, or slow charging. Cooler phone. Fewer glorious frames.",
"Zip deploys his emergency cooling system. One tiny paper fan. Outstanding confidence.",
"Try this instead: pause the game, disconnect charging if it's too hot, and move somewhere cooler.",
"Let it cool before you play again. The slowdown is a safety move.",
"Zip's phone recovered. His dignity? Still buffering."]
SOURCES=[{'url':'https://support.apple.com/en-ie/118431','finding':'Thermal protections may dim display, slow charging and reduce frame rates.'},
 {'url':'https://support.google.com/pixelphone/answer/3333708','finding':'Heavy activities and charging can heat phones. Pause, disconnect power if too hot, move somewhere cooler and allow cooling.'}]
db=Database(ROOT/'data/clipflow.db');queue=Queue(db);business=Business(db,queue);governor=Governor(db)
started=time.monotonic();cpu=time.process_time();lastguard=0;peak_rss=0

class MemoryStatus(ctypes.Structure):
    _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(name,ctypes.c_ulonglong) for name in ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]

def available_ram():
    value=MemoryStatus();value.length=ctypes.sizeof(value)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):raise OSError('Cannot read memory safety information')
    return value.available

def save(name,data):
    path=FOLDER/name;temp=path.with_suffix('.part.json');temp.write_text(json.dumps(data,indent=2),encoding='utf8');temp.replace(path)

def status(stage,**extra):
    data={'job_id':JOB,'purpose':'development_preview','production_quota_reserved':False,'stage':stage,'pid':os.getpid(),'updated_at':time.time(),'output':str(DEST/'video.mp4'),**extra}
    save('job-status.json',data)
    with db.connect() as c:c.execute('INSERT INTO studio_runs VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run,state_json=excluded.state_json',('authored:'+JOB,time.time(),json.dumps(data)))

def guard():
    global lastguard,peak_rss,started
    if time.monotonic()-lastguard<2:return
    lastguard=time.monotonic()
    deadline=time.monotonic()+6*3600;hold_start=None;previous_stage=None
    while True:
        state=queue.state()['state']
        if state=='emergency_stopped':raise InterruptedError('Emergency stop: checkpoints retained')
        reasons=[]
        if state=='paused':reasons.append('ClipFlow queue paused')
        if available_ram()<2*1024**3:reasons.append('Available RAM below 2 GiB safety reserve')
        try:governor.heavy()
        except InterruptedError as error:reasons.append(str(error))
        if shutil.disk_usage(FOLDER).free<governor.policy().minimum_free_mb*1024**2:raise MediaError('Storage safety reserve reached')
        if not reasons:break
        if hold_start is None:
            hold_start=time.monotonic()
            previous_stage=json.loads((FOLDER/'job-status.json').read_text()).get('stage','starting')
            status('waiting_for_safe_resources',reason='; '.join(reasons),resume_stage=previous_stage)
            Notifications(business,8765).local('ClipFlow job waiting','Zip preview paused safely: '+'; '.join(reasons)+'. It resumes automatically when clear.')
        if time.monotonic()>deadline:raise InterruptedError('Resource hold expired; checkpoints retained')
        time.sleep(15)
    if hold_start is not None:
        started+=time.monotonic()-hold_start
        status(previous_stage)
    # Working-set measurement through the native Windows API, no new package.
    class Counters(ctypes.Structure):
        _fields_=[('cb',ctypes.c_ulong),('faults',ctypes.c_ulong)]+[(name,ctypes.c_size_t) for name in ('peak','working','qpp','pp','qpn','pn','page','peakpage')]
    counters=Counters();counters.cb=ctypes.sizeof(counters)
    handle=ctypes.windll.kernel32.GetCurrentProcess
    handle.restype=ctypes.c_void_p
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(handle()),ctypes.byref(counters),ctypes.sizeof(counters)):peak_rss=max(peak_rss,counters.peak)
    if time.monotonic()-started>governor.policy().max_job_seconds:raise InterruptedError('Configured job time limit reached; frames retained')

def score(timing):
    sr=24000;n=round(timing['duration']*sr);mix=np.zeros((n,2),np.float32)
    def note(at,freq,length,level,pan=0):
        a=round(at*sr);count=min(round(length*sr),n-a)
        if count<=0:return
        t=np.arange(count)/sr;y=(np.sin(2*np.pi*freq*t)+.2*np.sin(4*np.pi*freq*t))*np.minimum(t/.008,1)*np.exp(-t*6)*level
        mix[a:a+count,0]+=y*(1-pan*.3);mix[a:a+count,1]+=y*(1+pan*.3)
    notes=[196,246.94,293.66,369.99,220,261.63,329.63,392]
    for i,at in enumerate(np.arange(0,timing['duration'],.42)):note(at,notes[i%8],.55,.023,(-1)**i)
    for i,s in enumerate(timing['shots']):
        note(s['start'],587.33 if i!=4 else 146.83,.4,.09)
        if i==1:
            for j in range(5):note(s['start']+.18*j,392*2**(j/12),.2,.055)
        if i==4:
            for at in np.arange(s['start']+1,s['end'],.18):note(at,85,.07,.035)
        if i==7:
            for j,f in enumerate([523.25,493.88,466.16]):note(s['speech_end']-.5+j*.14,f,.4,.08)
    for s in timing['shots']:mix[round(s['start']*sr):round(s['speech_end']*sr)]*=.55
    mix*=np.minimum(np.arange(n)/sr,.5)[:,None]*2
    mix*=np.minimum((n-np.arange(n))/sr,1)[:,None]
    with wave.open(str(FOLDER/'score.wav'),'wb') as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(sr);w.writeframes((np.clip(mix,-.8,.8)*32767).astype('<i2').tobytes())

def preview_captions(segments,path,duration):
    """Preserve measured ASR timings instead of inventing gaps for script words."""
    words=[w for s in segments for w in s.get('words',[])]
    valid=lambda cues:bool(cues) and all(0<=c['start']<c['end']<=duration+.05 for c in cues) and all(a['end']<=b['start']+.015 for a,b in zip(cues,cues[1:]))
    if valid(words):
        cues=captions(segments,path,duration,script=None,font_size=68)
        if valid(cues):return cues,'whisper_word_timestamps'
    # Sentence-level measured spans: hold each recognized sentence/segment,
    # without distributing artificial word timings inside it.
    cues=[{'start':s['start'],'end':s['end'],'text':s['text']} for s in segments]
    captions([],path,duration,font_size=68)
    header=path.read_text();header='\n'.join(l for l in header.splitlines() if not l.startswith('Dialogue:'))+'\n'
    if valid(cues):
        for c in cues:
            import textwrap
            text='\\N'.join(textwrap.wrap(clean(c['text']),width=33))
            if len(text.split('\\N'))>3:break
            header+=f"Dialogue: 0,{stamp(c['start'])},{stamp(c['end'])},Words,,0,0,0,,{text}\n"
        else:
            path.write_text(header,encoding='utf8');return cues,'whisper_sentence_timestamps'
    # No unreliable captions burned into the creative-review fallback.
    path.write_text('\n'.join(l for l in header.splitlines() if not l.startswith('Dialogue:'))+'\n',encoding='utf8')
    return [],'none_creative_review_only'

def register(metadata,qc,manifest):
    now=timestamp();key=hashlib.sha256(' '.join(TEXT).encode()).hexdigest();sid='original:curiosity-rendered';permission='original-rights:curiosity-rendered';clip='original-source:'+key
    h=digest(DEST/'video.mp4',guard)
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM generated_videos WHERE id=?',(VIDEO,)).fetchone():c.rollback();return
        if c.execute('SELECT 1 FROM generated_videos WHERE content_hash=?',(h,)).fetchone():raise ValueError('Duplicate output')
        c.execute("INSERT INTO processing_jobs(id,idempotency_key,kind,status,max_retries,retry_delay,duration,available_at,created_at,updated_at) VALUES(?,?,'demo_success','completed',0,30,0,?,?,?)",(JOB,'authored:'+JOB,time.time(),now,now))
        c.execute('INSERT OR IGNORE INTO streamers VALUES(?,?,?,?,?,?)',(sid,'original','curiosity-rendered','Curiosity Rendered original content',now,now))
        c.execute('INSERT OR IGNORE INTO content_permissions VALUES(?,?,?,1,1,NULL,NULL,?,?)',(permission,sid,'Original authored artwork, animation, local synthetic built-in narration and original synthesized score. Per-video manifest requires editorial review.',now,now))
        c.execute("INSERT INTO creator_rights VALUES(?,?,'authorized',?,'','',?) ON CONFLICT(streamer_id) DO NOTHING",(sid,permission,json.dumps(['youtube','instagram','facebook','pinterest']),now))
        c.execute("INSERT INTO source_clips VALUES(?,?,?,'original',?,?,NULL,?,0,?,?)",(clip,sid,permission,key,metadata['title'],key,now,now))
        c.execute("INSERT INTO generated_videos VALUES(?,?,?,?,?,?,'draft',?,?)",(VIDEO,clip,JOB,h,str((DEST/'video.mp4').relative_to(ROOT)),metadata['script'],now,now))
        c.execute("INSERT INTO original_jobs(job_id,channel_id,fingerprint,spec_json,stage,video_id,resource_seconds,created_at) VALUES(?,'curiosity-rendered',?,?,'completed',?,?,?)",(JOB,key,json.dumps({'topic':metadata['title'],'script':metadata['script'],'content_type':'factual','format':'short','visual':'motion_graphics','verified_sources':SOURCES}),VIDEO,time.monotonic()-started,time.time()))
        c.execute("INSERT INTO original_artifacts VALUES(?,'curiosity-rendered',?,?,?,NULL,'',NULL)",(VIDEO,json.dumps(manifest),json.dumps(metadata),json.dumps(qc)))
        business.action(c,'original_review','Review Zip mascot video, narration, captions and factual support before any private upload. Public publishing remains locked.','original-review:'+VIDEO)
        c.commit()
    from backend.studio.service import Studio
    studio=Studio(db,queue,business)
    studio.learning.memory('curiosity-rendered','success','job:'+JOB,{'video_id':VIDEO,'technical_passed':True,'creative_performance':'Unmeasured; user artistic review required','method':'Original reusable 2D fox puppet, no AI video model'})
    studio.learning.resources(JOB,time.monotonic()-started,time.process_time()-cpu,peak_rss)

def main():
    FOLDER.mkdir(parents=True,exist_ok=True);lock=ProcessLock(FOLDER/'worker.lock')
    try:
        if (FOLDER/'completed.json').exists():return
        status('starting');guard();policy=governor.policy()
        if policy.public_enabled or not policy.dry_run or policy.monthly_cap_paise!=0:raise ValueError('Required zero-spend/dry-run/public lock differs from configured policy')
        # Owner-authorized single development preview, not scheduled production.
        # Do not consume a production slot or alter Governor's automated limits.
        save('preview-authorization.json',{'job_id':JOB,'purpose':'development_preview','scope':'This existing Zip job only','production_quota_reserved':False,'public_enabled':False,'software_api_cost_paise':0})
        governor.spend('authored:'+JOB,0,'Offline owned graphics and cached narration; no software/API expense')
        save('story-plan.json',{'seed':836,'shots':[{'text':t,'pause':.18 if i<7 else .7} for i,t in enumerate(TEXT)]})
        if not (FOLDER/'story-timing.json').exists():
            status('narration');env=os.environ.copy();env.update(HF_HOME=str(ROOT/'.cache/huggingface-turbo'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS='4')
            execute([ROOT/'.tools/chatterbox/Scripts/python.exe','-u',ROOT/'scripts/story_voice.py',FOLDER],FOLDER,guard,'voice.log',1200,env)
        timing=json.loads((FOLDER/'story-timing.json').read_text());duration=timing['duration']
        if not 30<=duration<=60:raise MediaError(f'Narration length {duration:.1f}s outside 30–60s; retained for review')
        script=' '.join(TEXT);status('caption_alignment')
        if (FOLDER/'raw-transcript.json').exists():segments=json.loads((FOLDER/'raw-transcript.json').read_text())
        else:
            run(['-i',FOLDER/'narration.wav','-ac',1,'-ar',16000,FOLDER/'asr.wav'],FOLDER,guard)
            segments=ai.transcribe(FOLDER/'asr.wav','en',guard);save('raw-transcript.json',segments)
        match=script_similarity(script,' '.join(s['text'] for s in segments))
        try:
            confidence=ai.caption_confidence(segments)
            if match<.92:raise MediaError('Narration requires editorial review')
            cues,caption_method=preview_captions(segments,FOLDER/'captions.ass',duration)
        except MediaError as error:
            confidence={'review_required':True,'reason':str(error)}
            cues,caption_method=preview_captions([],FOLDER/'captions.ass',duration)
        save('caption-alignment.json',{'method':caption_method,'basis':'Existing measured Whisper timestamps; no forced insertion into zero-length gaps','human_review_required':True,'publish_ready':False})
        ass=(FOLDER/'captions.ass').read_text();ass=ass.replace('90,90,390,1','90,90,240,1');ass='\n'.join(l for l in ass.splitlines() if not l.startswith('Dialogue: 1,'));(FOLDER/'captions.ass').write_text(ass,encoding='utf8');save('captions.json',cues)
        with wave.open(str(FOLDER/'narration.wav'),'rb') as w:rate=w.getframerate();audio=np.frombuffer(w.readframes(w.getnframes()),'<i2').astype(np.float32)/32768
        frames=FOLDER/'frames';frames.mkdir(exist_ok=True);count=math.ceil(duration*24);status('animation',total_frames=count)
        for index in range(count):
            guard();output=frames/f'frame-{index:05d}.jpg'
            if output.exists():continue
            t=index/24;i=next((j for j,s in enumerate(timing['shots']) if t<s['end']),7);shot=timing['shots'][i]
            chunk=audio[max(0,round(t*rate)):round((t+.04)*rate)];mouth=min(1,float(np.sqrt(np.mean(chunk**2)))*12) if len(chunk) else 0
            image=frame(i,t,max(0,t-shot['start']),shot['end']-shot['start'],mouth)
            temporary=output.with_suffix('.part.jpg');image.save(temporary,quality=94,subsampling=0);temporary.replace(output)
            if index%48==0:status('animation',completed_frames=index+1,total_frames=count)
        frame(0,1,1,timing['shots'][0]['end'],.3).save(FOLDER/'thumbnail.jpg',quality=95)
        score(timing);status('assembly')
        if not (FOLDER/'video.mp4').exists():
            args=['-framerate',24,'-i',frames/'frame-%05d.jpg','-i',FOLDER/'narration.wav','-i',FOLDER/'score.wav','-filter_complex_threads',2,'-filter_complex','[0:v]ass=filename=captions.ass,format=yuv420p[v];[1:a]volume=1.1[n];[n][2:a]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=8,aresample=48000[a]','-map','[v]','-map','[a]','-t',duration,'-c:a','aac','-b:a','192k','-ac',2,'-map_metadata','-1','-movflags','+faststart']
            try:run([*args,'-c:v','h264_nvenc','-preset','p5','-cq',19,FOLDER/'video.part.mp4'],FOLDER,guard,600)
            except MediaError:
                shutil.copyfile(FOLDER/'command.log',FOLDER/'nvenc-failure.log');run([*args,'-c:v','libx264','-preset','fast','-crf',18,'-threads',4,FOLDER/'video.part.mp4'],FOLDER,guard,900)
            (FOLDER/'video.part.mp4').replace(FOLDER/'video.mp4')
        status('quality_checks');media=probe(FOLDER/'video.mp4')
        log=run(['-v','info','-xerror','-i',FOLDER/'video.mp4','-vf','blackdetect=d=0.1:pix_th=0.08','-af','volumedetect','-f','null','-'],FOLDER,guard,120)
        black=sum(float(x) for x in re.findall(r'black_duration:([\d.]+)',log));peak=re.search(r'max_volume: ([-\d.]+) dB',log)
        if not (media['width']==1080 and media['height']==1920 and media['audio'] and 30<=media['duration']<=60 and black<.5 and peak and float(peak[1])>-35):raise MediaError('Final media failed dimension/audio/black-frame/duration QC')
        if any(c['end']<=c['start'] for c in cues) or any(a['end']>b['start']+.015 for a,b in zip(cues,cues[1:])):raise MediaError('Subtitle timing QC failed')
        qc={'passed':True,'errors':[],'decoded_full_output':True,'media':media,'black_seconds':black,'subtitle_cues':len(cues),'narration_match':match,'caption_confidence':confidence,'human_editorial_review_required':True,'creative_quality':'Unmeasured; no claim of professional approval','seconds':time.monotonic()-started,'peak_worker_rss_bytes':peak_rss,'resource_scope':'Worker RSS only, excludes narrator child; no model inference on GPU','software_api_cost_paise':0}
        qc.update(publish_ready=False,creative_review_only=True,caption_method=caption_method,captions_absent=not bool(cues))
        disclosure='Creative-review preview, NOT PUBLISH-READY. Original animated mascot explainer with local AI-generated narration. Thermal protections vary by device.'
        metadata={'title':"Your Phone Isn't Lazy. It's Overheating.",'script':script,'description':"Zip brings a paper fan to a thermal emergency. Why hot phones slow down, and what to do.\n\n"+disclosure+'\n\nSources:\n'+'\n'.join(s['url'] for s in SOURCES),'hashtags':['CuriosityRendered','TechExplained','Animation','PhoneTips'],'voice':timing['model'],'disclosure':disclosure,'public_enabled':False}
        manifest={'type':'owned_original','format':'short','visual':'authored_2d_mascot','research':SOURCES,'disclosure':disclosure,'script_hash':hashlib.sha256(script.encode()).hexdigest(),'narration_hash':digest(FOLDER/'narration.wav'),'rights':{'visuals':'Original Zip fox character and authored Pillow artwork/animation. No borrowed character, rig or footage.','voice':timing['model'],'music':'Original programmatically composed tones and effects; no external recordings'},'copyright_review_required':True,'creative_reference_scope':'Broad mascot explanation and visual cause/effect techniques only; no copied script, character or footage'}
        metadata.update(publish_ready=False,creative_review_only=True,caption_method=caption_method)
        manifest.update(publish_ready=False,creative_review_only=True)
        save('quality.json',qc);save('metadata.json',metadata);save('manifest.json',manifest)
        DEST.mkdir(parents=True,exist_ok=True)
        for name in ['video.mp4','thumbnail.jpg','metadata.json','manifest.json','quality.json','captions.ass','captions.json','narration.wav']:shutil.copy2(FOLDER/name,DEST/name)
        register(metadata,qc,manifest);save('completed.json',{'job_id':JOB,'output':str(DEST/'video.mp4'),'seconds':time.monotonic()-started});status('completed',video_id=VIDEO)
        Notifications(business,8765).local('ClipFlow video ready','Zip mascot Short completed. Review in ClipFlow. '+str(DEST/'video.mp4'))
    except Exception as error:
        save('failure.json',{'error':str(error),'traceback':traceback.format_exc(),'checkpoints_preserved':True});status('failed',error=str(error))
        try:
            from backend.studio.service import Studio
            Studio(db,queue,business).learning.memory('curiosity-rendered','failure','job:'+JOB,{'error':str(error),'block':True,'remedy':'Inspect retained diagnostic/checkpoint; no automatic repeated generation'})
            with db.connect() as c:business.action(c,'blocked','Zip production stopped: '+str(error)[:700]+'; assets and checkpoints retained.','authored-failure:'+JOB)
        finally:Notifications(business,8765).local('ClipFlow job failed','Zip production needs attention: '+str(error)[:170])
        raise
    finally:lock.close()

if __name__=='__main__':main()
