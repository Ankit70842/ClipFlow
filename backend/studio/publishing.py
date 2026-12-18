"""Account-specific scheduling and observed metrics; no media generation."""
import json,math,time
from datetime import datetime,timedelta,timezone
from pydantic import Field,model_validator
from backend.studio.models import Strict

def facebook_reel_audio(path):
    """Metadata-only publishing preflight. Never changes or encodes media."""
    import av
    with av.open(str(path)) as container:
        audio=next(iter(container.streams.audio),None)
        if not audio or audio.codec_context.name!='aac' or audio.codec_context.sample_rate!=48000 or len(audio.codec_context.layout.channels)!=2:
            raise ValueError('Facebook Reels requires 48 kHz stereo AAC audio. Existing file is unchanged; choose compatible reviewed media or request conversion in a later milestone.')
    return True

class Window(Strict):
    weekday:int=Field(ge=0,le=6)
    hour:int=Field(ge=0,le=23)
    score:float=Field(ge=0,le=1000000,allow_inf_nan=False)

class Profile(Strict):
    channel_id:str
    utc_offset_minutes:int=Field(default=330,ge=-720,le=840)
    preferred_hours:list[int]=Field(default_factory=lambda:[18,20],min_length=1,max_length=24)
    daily_limit:int=Field(default=2,ge=1,le=2)
    audience_windows:list[Window]=Field(default_factory=list,max_length=168)
    audience_evidence:str=Field(default='',max_length=2000)
    @model_validator(mode='after')
    def valid(self):
        if any(h<0 or h>23 for h in self.preferred_hours):raise ValueError('Hours must be 0–23')
        if self.audience_windows and len(self.audience_evidence.strip())<30:raise ValueError('Record the actual audience-report source, date and timezone')
        return self

def profile(db,key,channel='scene-decoded'):
    with db.connect() as c:r=c.execute('SELECT * FROM publishing_profiles WHERE key=?',(key,)).fetchone()
    return Profile.model_validate(json.loads(r['config_json'])|{'channel_id':r['channel_id']}) if r else Profile(channel_id=channel)

def save_profile(db,key,body):
    platform,cid=key.split(':',1)
    table={'youtube':'youtube_connections','social':'social_connections'}.get(platform)
    if not table:raise ValueError('Unknown publishing account')
    with db.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute(f'SELECT 1 FROM {table} WHERE id=?',(cid,)).fetchone():raise KeyError(cid)
        if not c.execute('SELECT 1 FROM niche_channels WHERE id=?',(body.channel_id,)).fetchone():raise KeyError(body.channel_id)
        old=c.execute('SELECT channel_id FROM publishing_profiles WHERE key=?',(key,)).fetchone()
        changed=bool(old and old[0]!=body.channel_id)
        c.execute('INSERT INTO publishing_profiles(key,channel_id,config_json) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET channel_id=excluded.channel_id,config_json=excluded.config_json,public_approved=CASE WHEN channel_id!=excluded.channel_id THEN 0 ELSE public_approved END',(key,body.channel_id,body.model_dump_json(exclude={'channel_id'})))
        if platform=='social':
            row=c.execute('SELECT platform,config_json FROM social_connections WHERE id=?',(cid,)).fetchone();cfg=json.loads(row['config_json'])
            if row['platform']=='instagram' and body.channel_id=='curiosity-rendered' and cfg.get('identity',{}).get('username')!='curiosityrendered_':raise ValueError('Curiosity Rendered must use the pinned Instagram account')
            if changed:cfg['public_approved']=False
            c.execute('UPDATE social_connections SET channel_id=?,config_json=? WHERE id=?',(body.channel_id,json.dumps(cfg),cid))
        c.commit()
    return {'saved':True,'public_approval_changed':changed}

def choose_time(db,key,channel='scene-decoded',now=None,deadline=None,video_id=None):
    now=time.time() if now is None else now;p=profile(db,key,channel);tz=timezone(timedelta(minutes=p.utc_offset_minutes))
    day=datetime.fromtimestamp(now,tz).replace(hour=0,minute=0,second=0,microsecond=0);source='configured local-time fallback; audience data unavailable'
    weights={(w.weekday,w.hour):w.score for w in p.audience_windows}
    if weights:source='recorded audience heatmap: '+p.audience_evidence
    else:
        from backend.studio.learning import Learning
        from types import SimpleNamespace
        active=Learning(SimpleNamespace(db=db)).active(p.channel_id)
        preferred=json.loads(active['config_json'])['preferred_hour']
        if video_id:
            with db.connect() as c:decision=c.execute('SELECT d.context_json FROM learning_decisions d JOIN original_jobs j ON j.job_id=d.job_id WHERE j.video_id=? AND d.channel_id=?',(video_id,p.channel_id)).fetchone()
            if decision:preferred=json.loads(decision[0])['settings']['preferred_hour']
        if p.preferred_hours==[18,20]:p.preferred_hours=[preferred]
        source='versioned creative-strategy timing hypothesis; audience data unavailable'
        # Timing strategy is tested against quality/retention/contribution, never views alone.
    with db.connect() as c:
        reservations=[tuple(r) for r in c.execute("SELECT 'social:'||connection_id,due_at,video_id FROM social_outbox WHERE status IN ('dry_run','queued','processing','sending','published') UNION ALL SELECT 'youtube:'||connection_id,publish_at,video_id FROM youtube_uploads WHERE publish_at IS NOT NULL AND status NOT IN ('cancelled','blocked','failed')")]
        busy=[stamp for account,stamp,vid in reservations if account==key]
    candidates=[]
    for d in range(8):
        date=day+timedelta(days=d)
        for hour in (range(24) if weights else p.preferred_hours):
            dt=date.replace(hour=hour,minute=30);stamp=dt.timestamp()
            if stamp<now+1800 or deadline and stamp>=deadline:continue
            if weights and (dt.weekday(),hour) not in weights:continue
            count=sum(datetime.fromtimestamp(b,tz).date()==dt.date() for b in busy)
            global_videos={vid for account,b,vid in reservations if datetime.fromtimestamp(b,tz).date()==dt.date()}
            if len(global_videos)>=2 and video_id not in global_videos:continue
            if count>=p.daily_limit or any(abs(stamp-b)<90*60 for b in busy):continue
            candidates.append((weights.get((dt.weekday(),hour),0)-d*.01,stamp))
    if not candidates:raise ValueError('No suitable free publishing window before deadline; review the schedule')
    chosen=max(candidates,key=lambda v:(v[0],-v[1]))[1]
    return {'due_at':chosen,'basis':source,'utc_offset_minutes':p.utc_offset_minutes,'not_a_performance_guarantee':True}

def metric(db,platform,cid,pid,data,now=None):
    with db.connect() as c:c.execute('INSERT INTO publishing_metrics VALUES(?,?,?,?,?) ON CONFLICT(platform,connection_id,external_id) DO UPDATE SET data_json=excluded.data_json,captured_at=excluded.captured_at',(platform,cid,pid,json.dumps(data),now or time.time()))

def overview(studio):
    from decimal import Decimal
    with studio.db.connect() as c:
        profiles=[dict(r) for r in c.execute('SELECT * FROM publishing_profiles')]
        metrics=[dict(r) for r in c.execute('SELECT * FROM publishing_metrics ORDER BY captured_at DESC LIMIT 100')]
        totals={}
        for r in c.execute('SELECT currency,kind,amount FROM business_ledger WHERE simulated=0'):
            key=(r['currency'],r['kind']);totals[key]=totals.get(key,Decimal(0))+Decimal(r['amount'])
        earnings=[{'currency':k[0],'kind':k[1],'amount':str(v)} for k,v in totals.items()]
        trends=[dict(r) for r in c.execute('SELECT * FROM publishing_trends ORDER BY observed_at DESC LIMIT 40')]
    return {'profiles':profiles,'metrics':metrics,'recorded_ledger':earnings,'trends':trends,'note':'Unknown metrics/revenue remain unknown. Platform estimates are separate from paid campaign ledger entries; no automatic currency conversion.'}

def trends_due(studio):
    now=time.time();key='publishing-trends'
    with studio.db.connect() as c:
        last=c.execute('SELECT next_run FROM studio_runs WHERE key=?',(key,)).fetchone()
        if last and last[0]>now:return
        c.execute("INSERT INTO studio_runs VALUES(?,?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",(key,now+6*3600))
    from backend.studio.research import feed_leads
    for feed in ['India trends','NASA']:
        try:leads=feed_leads(feed)
        except Exception:continue
        for channel in studio.channels():
            cfg=json.loads(channel['config_json']) if 'config_json' in channel else channel
            keywords=cfg.get('keywords',[])
            for lead in leads:
                matches=[w for w in keywords if w.lower() in lead['title'].lower()]
                if not matches:continue
                lead=lead|{'niche_matches':matches,'score':len(matches),'facts_verified':False,'decision':'research lead only; no generation or publication'}
                with studio.db.connect() as c:c.execute('INSERT INTO publishing_trends VALUES(?,?,?,?) ON CONFLICT(channel_id,url) DO UPDATE SET data_json=excluded.data_json,observed_at=excluded.observed_at',(channel['id'],lead['url'],json.dumps(lead),now))
