"""Bounded local learning. No code execution, account changes, training or publishing approval."""
import hashlib,json,math,re,statistics,time
from uuid import uuid4

DEFAULT={'target_seconds':40,'caption_size':64,'writer_temperature':.35,
         'story_format':'mystery_reveal','preferred_hour':20,'beat_pause':.25}
OPTIONS={'target_seconds':[35,40,50], 'caption_size':[60,64,72],
         'writer_temperature':[.25,.35,.45], 'story_format':['mystery_reveal','comic_misunderstanding','unexpected_helper'],
         'preferred_hour':[18,20,21], 'beat_pause':[.15,.25,.4]}
MIN_SAMPLES=8
MIN_VIEWS=1000

def process_memory():
    """Windows process counters through the standard library; no new dependency."""
    try:
        import ctypes
        class Counters(ctypes.Structure):
            _fields_=[('cb',ctypes.c_ulong),('faults',ctypes.c_ulong)]+[(n,ctypes.c_size_t) for n in ('peak','rss','peak_pool','pool','peak_nonpaged','nonpaged','pagefile','peak_pagefile')]
        counters=Counters();counters.cb=ctypes.sizeof(counters)
        ctypes.windll.kernel32.GetCurrentProcess.restype=ctypes.c_void_p
        query=ctypes.windll.psapi.GetProcessMemoryInfo;query.argtypes=[ctypes.c_void_p,ctypes.POINTER(Counters),ctypes.c_ulong]
        return counters.rss if query(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(counters),counters.cb) else None
    except (AttributeError,OSError):return None

def pack(x):return json.dumps(x,sort_keys=True,ensure_ascii=False)
def validate(config):
    if set(config)!=set(DEFAULT) or any(type(config[k]) is not type(DEFAULT[k]) or config[k] not in OPTIONS[k] for k in DEFAULT):
        raise ValueError('Only approved bounded creative parameters may change')
    return config

def writing_lessons(context):
    """Keep cached small-model prompts bounded; never replay raw source texts or logs."""
    lessons=[]
    for row in context.get('lessons',[]):
        data=json.loads(row['data_json'])
        if row['kind']=='feedback':lessons.append({'kind':'subjective user feedback','note':data.get('note','')[:240]})
        elif row['kind']=='external_research' and data.get('abstract_recipes'):
            recipe=data['abstract_recipes'][0];lessons.append({'kind':'unproven abstract inspiration','pattern':str(recipe.get('pattern',''))[:240],'rule':'Invent an original premise, cast and ending; never copy references.'})
        elif row['kind']=='failure':lessons.append({'kind':'technical failure to avoid','error':str(data.get('error',''))[:160]})
        if len(lessons)==3:break
    return lessons

class Learning:
    def __init__(self,studio):self.studio,self.db=studio,studio.db
    def memory(self,channel,kind,subject,data):
        event=hashlib.sha256(pack([channel,kind,subject,data]).encode()).hexdigest()
        with self.db.connect() as c:
            c.execute('INSERT OR IGNORE INTO learning_events VALUES(?,?,?,?,?,?)',(event,channel,kind,subject,pack(data),time.time()))
            c.execute('INSERT INTO learning_memory VALUES(?,?,?,?,?,?) ON CONFLICT(channel_id,kind,subject) DO UPDATE SET data_json=excluded.data_json,created_at=excluded.created_at',
                (str(uuid4()),channel,kind,subject,pack(data),time.time()))
    def feedback(self,channel,subject,note,rating=None,block=False,category='general'):
        if not 10<=len(note.strip())<=2000 or rating is not None and not 1<=rating<=5:raise ValueError('Provide substantive feedback and a rating from 1 to 5')
        if not (subject.startswith('video:') or subject in ('visual:motion_graphics','visual:frame_rate_demo','visual:cinematic_keeper','visual:story_animation')):raise ValueError('Select an existing video or supported visual type')
        with self.db.connect() as c:
            if not c.execute('SELECT 1 FROM niche_channels WHERE id=?',(channel,)).fetchone():raise KeyError(channel)
            if subject.startswith('video:') and not c.execute('SELECT 1 FROM original_artifacts WHERE video_id=? AND channel_id=?',(subject[6:],channel)).fetchone():raise ValueError('Video belongs to another channel or is missing')
        self.memory(channel,'feedback',subject,{'note':note,'rating':rating,'block':block,'category':category,'origin':'user','updated_at':time.time()})
        return {'saved':True,'block':block,'public_enabled':False}
    def active(self,channel):
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            r=c.execute("SELECT * FROM learning_strategies WHERE channel_id=? AND state='active'",(channel,)).fetchone()
            if not r:
                sid=str(uuid4());c.execute('INSERT INTO learning_strategies VALUES(?,?,NULL,?,?,?,?)',(sid,channel,'active',pack(DEFAULT),pack({'basis':'bounded initial configuration','confidence':0}),time.time()))
                r=c.execute('SELECT * FROM learning_strategies WHERE id=?',(sid,)).fetchone()
            c.commit();return dict(r)
    def allowed(self,spec,fingerprint):
        with self.db.connect() as c:
            rows=c.execute("SELECT kind,subject,data_json FROM learning_memory WHERE channel_id=? AND kind IN ('feedback','failure')",(spec.channel_id,)).fetchall()
        for r in rows:
            data=json.loads(r['data_json'])
            if data.get('block') and r['subject'] in ('visual:'+spec.visual,'fingerprint:'+fingerprint):raise ValueError('Known mistake blocked; review Learning feedback before retrying this configuration')
    def context(self,channel,token,topic=None,pinned_id=None):
        active=self.active(channel)
        with self.db.connect() as c:
            experiment=c.execute("SELECT * FROM learning_experiments WHERE channel_id=? AND state='running'",(channel,)).fetchone()
            # Stable prospective assignment; no duplicate uploads or re-renders for A/B testing.
            arm='candidate' if experiment and int(hashlib.sha256(token.encode()).hexdigest()[:8],16)%4==0 else 'control'
            selected=c.execute('SELECT * FROM learning_strategies WHERE id=?',(experiment['candidate_id'],)).fetchone() if arm=='candidate' else active
            if pinned_id:
                selected=c.execute("SELECT * FROM learning_strategies WHERE id=? AND channel_id=? AND state IN ('active','candidate')",(pinned_id,channel)).fetchone()
                if not selected:raise ValueError('Planned strategy is retired or belongs to another channel; re-plan before generation')
                arm='candidate' if experiment and pinned_id==experiment['candidate_id'] else 'control'
            lessons=[dict(r) for r in c.execute("SELECT kind,subject,data_json FROM learning_memory WHERE channel_id IN (?,'*') ORDER BY created_at DESC LIMIT 20",(channel,))]
        return {'strategy_id':selected['id'],'experiment_id':experiment['id'] if experiment else None,'arm':arm,
                'settings':validate(json.loads(selected['config_json'])),'lessons':lessons,'evidence':'Estimates and research are hypotheses; measured outcomes are separate.','topic':(topic or token)[:160]}
    def record(self,job,channel,context):
        with self.db.connect() as c:c.execute('INSERT OR IGNORE INTO learning_decisions VALUES(?,?,?,?,?,?,?)',
            (job,channel,context['strategy_id'],context['experiment_id'],context['arm'],pack(context),time.time()))
    def evaluate(self,row,metadata,qc,manifest,persist=True):
        errors=[];warnings=[];media=qc.get('media',{});duration=media.get('duration',0)
        if qc.get('passed') is not True or qc.get('errors'):errors.append('existing_technical_qc')
        if qc.get('decoded_full_output') is not True:errors.append('full_decode_evidence_missing')
        expected=(1920,1080) if manifest.get('format')=='long' else (1080,1920)
        if (media.get('width'),media.get('height'))!=expected:errors.append('dimensions')
        if not isinstance(duration,(int,float)) or not 20<=duration<=600:errors.append('duration')
        if not media.get('audio'):errors.append('missing_audio')
        if qc.get('black_seconds',0)>.5:errors.append('black_frames')
        if not qc.get('subtitle_cues'):errors.append('subtitles_missing')
        if qc.get('narration_match',0)<(.92 if manifest.get('visual')=='story_animation' else .78):errors.append('narration_mismatch_or_missing_evidence')
        if qc.get('caption_confidence',{}).get('mean_word_probability',1)<.6:errors.append('uncertain_captions')
        script=metadata.get('script','');shots=manifest.get('story_plan',{}).get('shots',[])
        words=len(script.split());wpm=words/max(duration,1)*60
        estimates={
          'hook':{'score':.65 if re.search(r'[?!]|suddenly|but |until |never',script[:160],re.I) else .35,'basis':'opening-text heuristic; viewer response unmeasured'},
          'storytelling':{'score':min(1,len(shots)/10) if shots else None,'basis':'validated scene graph coverage; emotional impact unmeasured'},
          'pacing':{'score':.75 if 110<=wpm<=190 else .35,'words_per_minute':round(wpm,1),'basis':'script words / measured duration; retention unmeasured'},
          'visuals':{'score':min(1,len({s.get('camera') for s in shots})/4) if shots else None,'basis':'camera diversity proxy; perceived visual quality unmeasured'},
          'narration':{'score':None,'basis':'voice expressiveness requires listening; transcript match is technical evidence only'},
          'captions':{'score':None,'basis':'cue existence/alignment measured by existing QC; readability requires visual review'}}
        warnings.extend(['Creative estimates cannot approve publication','Originality beyond local fingerprints and rights evidence requires review'])
        result={'technical_passed':not errors,'errors':errors,'warnings':warnings,'creative_estimates':estimates,
                'measured':{'duration':duration,'transcript_match':qc.get('narration_match'),'subtitle_cues':qc.get('subtitle_cues')},
                'originality':{'external_similarity':'unknown','human_review_required':True},'content_hash':row['content_hash']}
        if persist:
            with self.db.connect() as c:c.execute('INSERT INTO learning_evaluations VALUES(?,?,?,?) ON CONFLICT(video_id) DO UPDATE SET content_hash=excluded.content_hash,data_json=excluded.data_json,created_at=excluded.created_at',(row['id'],row['content_hash'],pack(result),time.time()))
        return result
    def gate(self,row,metadata,qc,manifest):
        result=self.evaluate(row,metadata,qc,manifest,persist=False)
        if not result['technical_passed']:raise ValueError('Learning technical gate: '+','.join(result['errors']))
        with self.db.connect() as c:r=c.execute("SELECT data_json FROM learning_memory WHERE channel_id=? AND kind='feedback' AND subject=?",(row['channel_id'],'video:'+row['id'])).fetchone()
        if r and json.loads(r[0]).get('block'):raise ValueError('User feedback blocks this video pending review')
        return result
    def resources(self,job,seconds,cpu_seconds=None,peak_rss_bytes=None,status='completed'):
        with self.db.connect() as c:
            old=c.execute('SELECT data_json FROM learning_resources WHERE job_id=?',(job,)).fetchone();data=json.loads(old[0]) if old else {'wall_seconds':0,'process_cpu_seconds':0,'attempts':0}
            data.update(wall_seconds=data['wall_seconds']+seconds,process_cpu_seconds=data['process_cpu_seconds']+(cpu_seconds or 0),attempts=data['attempts']+1,status=status,
                        process_rss_at_finish_bytes=peak_rss_bytes,resource_scope='process CPU/RSS includes concurrent tasks; RSS is an end-of-attempt sample, GPU energy and electricity cost unknown',software_api_cost_paise=0,electricity_cost_paise=None)
            c.execute('INSERT INTO learning_resources VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET data_json=excluded.data_json,updated_at=excluded.updated_at',(job,pack(data),time.time()))
    def experiment(self,channel,changes):
        parent=self.active(channel);config=json.loads(parent['config_json'])
        if len(changes)!=1 or not set(changes)<=set(DEFAULT):raise ValueError('An experiment changes exactly one approved creative parameter')
        config.update(changes);validate(config)
        if config==json.loads(parent['config_json']):raise ValueError('Candidate must differ from control')
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT 1 FROM learning_experiments WHERE channel_id=? AND state='running'",(channel,)).fetchone():raise ValueError('One experiment per channel at a time')
            sid,eid=str(uuid4()),str(uuid4());now=time.time()
            c.execute('INSERT INTO learning_strategies VALUES(?,?,?,?,?,?,?)',(sid,channel,parent['id'],'candidate',pack(config),pack({'confidence':0,'minimum_independent_videos_per_arm':MIN_SAMPLES,'minimum_views_per_video':MIN_VIEWS,'comparison_age_days':[7,8]}),now))
            c.execute('INSERT INTO learning_experiments VALUES(?,?,?,?,?,?,?,?)',(eid,channel,parent['id'],sid,next(iter(changes)),'running','{}',now));c.commit()
        return {'experiment_id':eid,'candidate_id':sid,'public_enabled':False}
    def rollback(self,channel,reason,confidence=None):
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE');active=c.execute("SELECT * FROM learning_strategies WHERE channel_id=? AND state='active'",(channel,)).fetchone()
            if not active or not active['parent_id']:raise ValueError('No previous strategy to restore')
            c.execute("UPDATE learning_strategies SET state='rejected',evidence_json=? WHERE id=?",(pack({'rollback_reason':reason,'confidence':confidence}),active['id']))
            c.execute("UPDATE learning_strategies SET state='active' WHERE id=?",(active['parent_id'],))
            c.execute("UPDATE learning_experiments SET state='cancelled' WHERE channel_id=? AND state='running'",(channel,));c.commit()
        self.memory(channel,'mistake','strategy:'+active['id'],{'reason':reason,'block':False})
        return {'restored':active['parent_id']}
    def measurement_platform(self,sid):
        with self.db.connect() as c:r=c.execute('SELECT platform,count(DISTINCT video_id) n FROM learning_outcomes WHERE strategy_id=? GROUP BY platform ORDER BY n DESC,platform LIMIT 1',(sid,)).fetchone()
        return r[0] if r else 'youtube'
    def samples(self,sid,since=0,platform=None,parameter=None):
        platform=platform or self.measurement_platform(sid)
        with self.db.connect() as c:rows=c.execute('SELECT o.video_id,o.data_json,d.context_json FROM learning_outcomes o JOIN original_jobs j ON j.video_id=o.video_id JOIN learning_decisions d ON d.job_id=j.job_id WHERE o.strategy_id=? AND d.created_at>=? AND o.platform=? ORDER BY o.connection_id,o.external_id',(sid,since,platform)).fetchall()
        # One independent video, not one snapshot/platform, is the experimental unit.
        unique={}
        for r in rows:
            d=json.loads(r['data_json'])
            applied=json.loads(r['context_json']).get('applied_parameters',[])
            if parameter=='preferred_hour':
                if not d.get('schedule_strategy_applied'):continue
            elif parameter and parameter not in applied:continue
            if d.get('views',0)>=MIN_VIEWS and d.get('retention') is not None and d.get('quality') is not None and d.get('technical_passed') and d.get('originality_reviewed') and d['quality']>=.7:
                value=.45*d['retention']+.15*min(1,d.get('engagement',0)*10)+.25*d['quality']
                # Unknown revenue is not invented or equated with zero; no views term in the objective.
                if d.get('contribution_score') is not None:value+=.15*d['contribution_score']
                if r['video_id'] not in unique:unique[r['video_id']]=value
        return list(unique.values())
    def decide(self,channel):
        active=self.active(channel)
        with self.db.connect() as c:e=c.execute("SELECT * FROM learning_experiments WHERE channel_id=? AND state='running'",(channel,)).fetchone()
        if e:
            platform=self.measurement_platform(e['control_id'])
            a,b=self.samples(e['control_id'],platform=platform,parameter=e['parameter']),self.samples(e['candidate_id'],platform=platform,parameter=e['parameter'])
            result={'control_n':len(a),'candidate_n':len(b),'platform':platform,'confidence':0,'decision':'insufficient_evidence'}
            if min(len(a),len(b))>=MIN_SAMPLES:
                delta=statistics.mean(b)-statistics.mean(a);margin=3.5*math.sqrt(statistics.variance(a)/len(a)+statistics.variance(b)/len(b))
                threshold=max(.03,abs(statistics.mean(a))*.2)
                result.update(delta=delta,uncertainty_margin=margin,confidence=.95,confidence_basis='conservative 3.5 standard-error heuristic, not proof of causation',decision='keep_collecting')
                if delta-margin>threshold or delta+margin<-threshold:
                    promote=delta>0;result['decision']='promote' if promote else 'reject'
                    if promote:result['activated_at']=time.time()
                    with self.db.connect() as c:
                        c.execute('BEGIN IMMEDIATE')
                        if promote:
                            c.execute("UPDATE learning_strategies SET state='retired' WHERE id=?",(e['control_id'],))
                        c.execute('UPDATE learning_strategies SET state=?,evidence_json=? WHERE id=?',('active' if promote else 'rejected',pack(result),e['candidate_id']))
                        c.execute("UPDATE learning_experiments SET state='completed',result_json=? WHERE id=?",(pack(result),e['id']));c.commit()
                    self.memory(channel,'success' if promote else 'mistake','experiment:'+e['id'],result)
                    return result
            with self.db.connect() as c:c.execute('UPDATE learning_experiments SET result_json=? WHERE id=?',(pack(result),e['id']))
            return result
        # Compare mature, age-matched unique videos; restore parent on supported decline.
        if active['parent_id']:
            platform=self.measurement_platform(active['parent_id'])
            old,new=self.samples(active['parent_id'],platform=platform),self.samples(active['id'],json.loads(active['evidence_json']).get('activated_at',0),platform=platform)
            if min(len(old),len(new))>=MIN_SAMPLES:
                margin=3.5*math.sqrt(statistics.variance(old)/len(old)+statistics.variance(new)/len(new))
                if statistics.mean(new)+margin<statistics.mean(old)-max(.03,abs(statistics.mean(old))*.2):return self.rollback(channel,'Mature composite performance declined beyond the conservative uncertainty margin',.95)
        # Experiments start only after a measured baseline. Never keep trying rejected configurations.
        if len(self.samples(active['id']))>=MIN_SAMPLES:
            with self.db.connect() as c:seen={r[0] for r in c.execute('SELECT config_json FROM learning_strategies WHERE channel_id=?',(channel,))}
            cfg=json.loads(active['config_json'])
            for key,options in OPTIONS.items():
                for value in options:
                    if pack(cfg|{key:value}) not in seen:return self.experiment(channel,{key:value})
        return {'decision':'insufficient_evidence','confidence':0}
    def rank_topics(self,channel,topics):
        with self.db.connect() as c:rows=c.execute('SELECT o.video_id,d.context_json,o.data_json FROM learning_outcomes o JOIN learning_decisions d ON d.strategy_id=o.strategy_id JOIN original_jobs j ON j.job_id=d.job_id AND j.video_id=o.video_id WHERE d.channel_id=? ORDER BY o.platform',(channel,)).fetchall()
        signals={};seen=set()
        for r in rows:
            context,data=json.loads(r['context_json']),json.loads(r['data_json'])
            if r['video_id'] in seen or data.get('views',0)<MIN_VIEWS or data.get('retention') is None or not data.get('technical_passed') or not data.get('originality_reviewed') or (data.get('quality') or 0)<.7:continue
            seen.add(r['video_id']);score=.5*data['retention']+.25*data['quality']+.25*(data.get('contribution_score') or 0)
            for token in set(re.findall(r'[a-z]{5,}',context.get('topic','').lower())):signals.setdefault(token,[]).append(score)
        def score(t):return sum(statistics.mean(signals[w]) for w in set(re.findall(r'[a-z]{5,}',t['title'].lower())) if len(signals.get(w,[]))>=3)
        return sorted(topics,key=score,reverse=True)
    def tick(self):
        if self.studio.queue.state()['state']!='running':return
        now=time.time()
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE');r=c.execute("SELECT next_run FROM studio_runs WHERE key='learning'").fetchone()
            if r and r[0]>now:return
            c.execute("INSERT INTO studio_runs VALUES('learning',?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",(now+300,));c.commit()
        self.ingest()
        for ch in self.studio.channels():self.decide(ch['id'])
    def ingest(self):
        # Reads cached permitted research and already-collected analytics only; no network/authentication.
        if any(c['id']=='curiosity-rendered' for c in self.studio.channels()):
            with self.db.connect() as c:known=c.execute("SELECT 1 FROM learning_memory WHERE channel_id='curiosity-rendered' AND subject='historical-creative-review'").fetchone()
            if not known:self.memory('curiosity-rendered','feedback','historical-creative-review',{'origin':'prior user reviews','note':'Classroom-style moving rings, repetitive backgrounds, robotic narration and basic low-poly cinematics were rejected. Prefer meaningful character actions matching narration, varied cinematic scenes, expressive voices, stronger hooks and readable captions. No objective score or performance improvement is inferred.','block':False})
        with self.db.connect() as c:
            studies=c.execute('SELECT job_id,summary_json FROM creative_studies ORDER BY completed_at DESC LIMIT 5').fetchall()
            failures=c.execute("SELECT channel_id,fingerprint,error,count(*) n FROM original_jobs WHERE stage='rejected' GROUP BY channel_id,fingerprint,error LIMIT 100").fetchall()
            videos=c.execute('SELECT v.*,a.channel_id,a.metadata_json,a.qc_json,a.manifest_json FROM generated_videos v JOIN original_artifacts a ON a.video_id=v.id LEFT JOIN learning_evaluations e ON e.video_id=v.id WHERE e.video_id IS NULL OR e.content_hash!=v.content_hash LIMIT 10').fetchall()
        for r in studies:
            from backend.studio.creative import CATALOG
            self.memory('*','external_research',r['job_id'],{'summary':json.loads(r['summary_json']),'abstract_recipes':CATALOG['recipes'],'authority':'hypothesis only; never promotion evidence or generation assets'})
        with self.db.connect() as c:
            ledger=[dict(r) for r in c.execute("SELECT currency,kind,amount,delivery_id FROM business_ledger WHERE simulated=0 ORDER BY created_at DESC LIMIT 100")]
        if ledger:self.memory('*','earnings','campaign-ledger',{'entries':ledger,'note':'Recorded campaign income/fees; currencies separate; not inferred from view counts or added twice to platform revenue'})
        for r in failures:self.memory(r['channel_id'],'failure','fingerprint:'+r['fingerprint'],{'error':r['error'],'occurrences':r['n'],'block':True,'remedy':'Correct the input/settings; do not automatically regenerate identical rejected content'})
        for r in videos:
            report=self.evaluate(r,json.loads(r['metadata_json']),json.loads(r['qc_json']),json.loads(r['manifest_json']))
            if not report['technical_passed']:self.studio.action('learning-qc:'+r['id'],'Technical evaluation requires review for '+r['id']+': '+','.join(report['errors']))
        self.ingest_metrics()
    def ingest_metrics(self):
        with self.db.connect() as c:
            rows=c.execute("SELECT m.*,u.video_id FROM publishing_metrics m JOIN youtube_uploads u ON m.platform='youtube' AND m.connection_id=u.connection_id AND m.external_id=u.youtube_id WHERE u.status='published' UNION ALL SELECT m.*,o.video_id FROM publishing_metrics m JOIN social_outbox o ON m.platform!='youtube' AND m.connection_id=o.connection_id AND m.external_id=o.external_id WHERE o.status='published'").fetchall()
        for r in rows:
            m=json.loads(r['data_json']);published=m.get('published_at')
            if not isinstance(published,(int,float)) or not 7*86400<=r['captured_at']-published<=8*86400:continue
            with self.db.connect() as c:
                d=c.execute('SELECT d.*,a.reviewed_hash,v.content_hash FROM learning_decisions d JOIN original_jobs j ON j.job_id=d.job_id JOIN original_artifacts a ON a.video_id=j.video_id JOIN generated_videos v ON v.id=a.video_id WHERE j.video_id=?',(r['video_id'],)).fetchone()
                evaluation=c.execute('SELECT data_json FROM learning_evaluations WHERE video_id=?',(r['video_id'],)).fetchone()
                feedback=c.execute("SELECT data_json FROM learning_memory WHERE kind='feedback' AND subject=?",('video:'+r['video_id'],)).fetchone()
            if not d:continue
            rating=json.loads(feedback[0]).get('rating') if feedback else None
            duration=json.loads(evaluation[0])['measured']['duration'] if evaluation else 0
            retention=m.get('average_percentage_viewed');watch=m.get('average_watch_time_seconds')
            retention=retention/100 if isinstance(retention,(int,float)) else watch/duration if isinstance(watch,(int,float)) and duration else None
            views=m.get('views');engagement=sum(m.get(k) or 0 for k in ('likes','comments','shares'))/max(views or 0,1)
            revenue=m.get('estimated_revenue');currency=m.get('revenue_currency')
            # No currency conversion, no double counting campaign payments and platform revenue.
            profit=round(revenue*100) if isinstance(revenue,(int,float)) and currency=='INR' else None
            data={'views':views or 0,'retention':min(1,max(0,retention)) if retention is not None else None,'engagement':engagement,
                  'quality':rating/5 if rating is not None else None,'quality_basis':'user rating, not an objective measurement','technical_passed':json.loads(evaluation[0])['technical_passed'] if evaluation else False,
                  'originality_reviewed':bool(d['reviewed_hash'] and d['reviewed_hash']==d['content_hash']),'estimated_revenue':revenue,'currency':currency,'profit_paise':profit,
                  'contribution_score':math.tanh(revenue) if isinstance(revenue,(int,float)) and currency else None,
                  'contribution_basis':'bounded revenue in native currency; compared only within one platform; local API fee zero, unmeasured costs excluded',
                  'cost_scope':'zero local software/API fee; electricity/manual costs unknown; profit is partial contribution only',
                  'age_days':(r['captured_at']-published)/86400,'source':'official cached analytics','private_test_excluded':True}
            from datetime import datetime,timezone,timedelta
            expected_hour=json.loads(d['context_json'])['settings']['preferred_hour']
            from backend.studio.publishing import profile
            schedule=profile(self.db,('youtube:' if r['platform']=='youtube' else 'social:')+r['connection_id'],d['channel_id'])
            hour=datetime.fromtimestamp(published,timezone(timedelta(minutes=schedule.utc_offset_minutes))).hour
            data['schedule_strategy_applied']=hour==expected_hour and not schedule.audience_windows and schedule.preferred_hours==[18,20]
            with self.db.connect() as c:c.execute('INSERT OR IGNORE INTO learning_outcomes VALUES(?,?,?,?,?,?,?)',(r['video_id'],r['platform'],r['connection_id'],r['external_id'],d['strategy_id'],pack(data),r['captured_at']))
    def snapshot(self):
        with self.db.connect() as c:return {key:[dict(r) for r in c.execute('SELECT * FROM '+table+' ORDER BY '+order+' DESC LIMIT 60')] for key,table,order in [('memory','learning_memory','created_at'),('strategies','learning_strategies','created_at'),('experiments','learning_experiments','created_at'),('evaluations','learning_evaluations','created_at'),('outcomes','learning_outcomes','captured_at'),('resources','learning_resources','updated_at')]}
