from datetime import datetime,timezone,timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import shutil
import time
from uuid import uuid4
from backend.business.models import Opportunity,Settings,Account,public_url
from backend.business.intelligence import rank,rank_group,reward,terms_hash
from backend.business.publishing import MockPublisher
from backend.generation.campaigns import Campaign,ROOT
from backend.pipeline.rights import RightsGate
from backend.workers.queue import timestamp


class Business:
    def __init__(self,db,queue,clock=time.time):
        self.db,self.queue,self.clock=db,queue,clock

    def settings(self):
        with self.db.connect() as conn:
            return Settings.model_validate_json(conn.execute('SELECT config_json FROM business_settings').fetchone()[0])

    def catalog(self):
        rows=json.loads((Path(__file__).parent/'marketplaces.json').read_text(encoding='utf-8'))
        return [r|{'checked_at':'2026-11-25','live_integration':False,'discovery_mode':'official research snapshot + manual URL/brief import; not a live campaign feed'} for r in rows]

    def event(self,conn,event,data):
        conn.execute('INSERT INTO business_events VALUES(?,?,?,?)',(str(uuid4()),event,json.dumps(data),timestamp()))
        conn.execute('DELETE FROM business_events WHERE id IN(SELECT id FROM business_events ORDER BY created_at DESC LIMIT -1 OFFSET 2000)')

    def action(self,conn,kind,instruction,key,opportunity_id=None,delivery_id=None,url=None):
        now=timestamp()
        conn.execute('''INSERT INTO business_actions VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dedupe_key) DO UPDATE SET
            instruction=excluded.instruction,target_url=excluded.target_url,updated_at=excluded.updated_at,
            status=CASE WHEN excluded.kind IN('campaign_review','blocked','editorial_review') THEN 'open' ELSE business_actions.status END''',
            (str(uuid4()),delivery_id,opportunity_id,kind,instruction,url,'open',key,now,now))

    def gate(self,o,settings=None):
        s=settings or self.settings()
        reasons=[]
        from backend.production import enabled
        with self.db.connect() as conn: production=enabled(conn)
        if production:
            if o.simulation: reasons.append('Simulation is excluded from production')
            if o.participation_accepted is not True or o.campaign_available is not True or not o.availability_evidence.strip(): reasons.append('Real campaign acceptance, active availability and budget evidence need verification')
        if not o.terms_confirmed or not o.terms_evidence.strip(): reasons.append('Campaign terms need confirmation')
        if not o.reviewed_at or self.clock()-o.reviewed_at.timestamp()>s.terms_max_age_hours*3600 or o.reviewed_at.timestamp()>self.clock()+300: reasons.append('Campaign terms/budget review is missing, stale or future-dated')
        if o.deadline is None or o.deadline.timestamp()<=self.clock(): reasons.append('Deadline missing or campaign expired')
        if not o.budget_verified or o.remaining_budget is None or o.remaining_budget<=0: reasons.append('Remaining budget unknown, unverified or exhausted')
        if s.country not in o.countries and 'ALL' not in o.countries: reasons.append('Creator country not explicitly eligible')
        if not o.audience_countries or s.audience_country not in o.audience_countries and 'ALL' not in o.audience_countries: reasons.append('Audience country eligibility uncertain')
        if o.account_eligible is not True or o.payout_eligible is not True: reasons.append('Account or payout eligibility uncertain')
        if o.generation_allowed is not True: reasons.append('Permission for local automated editing/AI use uncertain')
        if not o.authorized_clip_ids or not o.rights_evidence.strip(): reasons.append('Campaign-authorized footage mapping/evidence missing')
        if not o.platforms: reasons.append('No supported social platform')
        if o.auto_generate and not o.generation_template: reasons.append('Generation template missing')
        if o.generation_template and (o.required_logo and not o.generation_template.logo or o.required_music and not o.generation_template.music): reasons.append('Required licensed assets missing')
        if o.marketplace=='clipconnect' and not o.simulation: reasons.append('No verified self-serve creator agreement')
        if o.marketplace=='clipster' and s.audience_country in ('IN','PK','BD','LK','NP','BT','MV','AF'): reasons.append('Clipster general rules exclude South Asian targeted audiences')
        return reasons

    def save(self,o:Opportunity):
        from backend.production import enabled
        with self.db.connect() as check:
            if enabled(check) and o.simulation: raise ValueError('Simulation campaigns cannot be imported into production')
        known={r['id'] for r in self.catalog()}|{'manual','simulation'}
        if o.marketplace not in known: raise ValueError('Use a researched marketplace or manual entry')
        reasons=self.gate(o)
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            previous=conn.execute('SELECT * FROM business_opportunities WHERE marketplace=? AND source_url=?',(o.marketplace,o.source_url)).fetchone()
            if previous and Opportunity.model_validate_json(previous['config_json']).simulation!=o.simulation:
                raise ValueError('Simulation classification cannot be changed; create a separate real campaign')
            if not previous and conn.execute('SELECT count(*) FROM business_opportunities').fetchone()[0]>=500: raise ValueError('Opportunity cap reached')
            oid=previous['id'] if previous else str(uuid4())
            now=timestamp()
            cid=previous['generation_campaign_id'] if previous else None
            if o.generation_template:
                template=o.generation_template.model_copy(update={
                    'name':('Business '+oid)[:100],
                    'hashtags':list(dict.fromkeys([*o.generation_template.hashtags,*o.required_hashtags])),
                    'attribution':' · '.join(dict.fromkeys(filter(None,[o.generation_template.attribution,o.required_attribution]))),
                    'disclosure':' · '.join(dict.fromkeys(filter(None,[o.generation_template.disclosure,o.required_disclosure])))})
                template=Campaign.model_validate(template.model_dump())
                if o.required_logo and not template.logo or o.required_music and not template.music:
                    reasons.append('Required licensed logo/music asset not configured')
                cid=cid or str(uuid4())
                conn.execute('''INSERT INTO campaigns VALUES(?,?,?,0,?,?) ON CONFLICT(id) DO UPDATE SET config_json=excluded.config_json,updated_at=excluded.updated_at''',
                    (cid,template.name,template.model_dump_json(),now,now))
            elif o.auto_generate:
                reasons.append('Generation template missing')
            state='paused' if reasons else 'eligible'
            conn.execute('''INSERT INTO business_opportunities VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,config_json=excluded.config_json,state=excluded.state,pause_reason=excluded.pause_reason,
                generation_campaign_id=excluded.generation_campaign_id,updated_at=excluded.updated_at''',
                (oid,o.marketplace,o.source_url,o.title,o.model_dump_json(),state,'; '.join(reasons) or None,cid,previous['created_at'] if previous else now,now))
            if previous and terms_hash(Opportunity.model_validate_json(previous['config_json']))!=terms_hash(o):
                conn.execute('DELETE FROM business_reviews WHERE opportunity_id=?',(oid,))
                conn.execute("UPDATE business_deliveries SET status='blocked',last_error='Campaign terms changed; review and reschedule required' WHERE opportunity_id=? AND status IN('scheduled','retry_scheduled','action_required')",(oid,))
            if reasons:
                self.action(conn,'campaign_review','Review before work: '+'; '.join(reasons),'campaign:'+oid,oid,url=o.source_url)
            else:
                conn.execute("UPDATE business_actions SET status='completed',updated_at=? WHERE dedupe_key=?",(now,'campaign:'+oid))
            self.event(conn,'opportunity_saved',{'id':oid,'state':state})
            conn.commit()
        return {'id':oid,'state':state,'pause_reasons':reasons,'ranking':rank(o)}

    def opportunities(self):
        with self.db.connect() as conn:
            rows=conn.execute('SELECT * FROM business_opportunities ORDER BY updated_at DESC LIMIT 500').fetchall()
            rankings=self.rankings(conn,rows)
        return sorted([dict(r)|{'config':Opportunity.model_validate_json(r['config_json']).model_dump(mode='json'),
            'ranking':rankings[r['id']]} for r in rows],key=lambda r:r['ranking']['score'],reverse=True)

    def rankings(self,conn,rows):
        actual={r['opportunity_id']:dict(r) for r in conn.execute("SELECT opportunity_id,count(*) AS reviewed,sum(status IN('approved','paid')) AS approved FROM business_deliveries WHERE status IN('approved','rejected','paid') GROUP BY opportunity_id")}
        formats={}
        for r in conn.execute("SELECT o.config_json,d.status FROM business_deliveries d JOIN business_opportunities o ON o.id=d.opportunity_id WHERE d.status IN('approved','paid','rejected') LIMIT 10000"):
            o=Opportunity.model_validate_json(r['config_json']);key=(o.simulation,o.generation_template.layout if o.generation_template else None)
            f=formats.setdefault(key,[0,0]);f[0]+=1;f[1]+=int(r['status'] in ('approved','paid'))
        rankings=rank_group([(r['id'],Opportunity.model_validate_json(r['config_json']),actual.get(r['id'])) for r in rows])
        for r in rows:
            o=Opportunity.model_validate_json(r['config_json']);f=formats.get((o.simulation,o.generation_template.layout if o.generation_template else None))
            if f and f[0]:
                rankings[r['id']]['score']=round(min(100,rankings[r['id']]['score']+5*f[1]/f[0]),2)
                rankings[r['id']]['reasons'].append('Recorded content-format approval outcomes influence priority; simulation remains separate')
        return rankings

    def save_account(self,a:Account):
        from backend.production import enabled
        with self.db.connect() as check:
            if enabled(check) and a.mode=='mock': raise ValueError('Mock accounts cannot be added to production')
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            old=conn.execute('SELECT id FROM business_accounts WHERE platform=? AND label=?',(a.platform,a.label)).fetchone()
            if not old and conn.execute('SELECT count(*) FROM business_accounts').fetchone()[0]>=20: raise ValueError('Account cap reached')
            aid=old[0] if old else str(uuid4())
            conn.execute('''INSERT INTO business_accounts VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                status=excluded.status,mode=excluded.mode,country=excluded.country,evidence=excluded.evidence''',
                (aid,a.platform,a.label,a.status,a.mode,a.country,a.evidence,None,timestamp()))
            if a.status!='eligible':
                conn.execute("UPDATE business_deliveries SET status='blocked',last_error='Account eligibility changed' WHERE account_id=? AND status IN('scheduled','retry_scheduled','action_required')",(aid,))
            conn.commit()
        return {'id':aid,'mode':a.mode}

    def _op(self,conn,oid):
        row=conn.execute('SELECT * FROM business_opportunities WHERE id=?',(oid,)).fetchone()
        if not row: raise KeyError(oid)
        return row,Opportunity.model_validate_json(row['config_json'])

    def verify_video(self,conn,opportunity_id,video_id,require_review=True):
        row,o=self._op(conn,opportunity_id)
        reasons=self.gate(o)
        if reasons: raise ValueError('; '.join(reasons))
        v=conn.execute('''SELECT v.*,a.metadata_json,a.qc_json,r.template_json FROM generated_videos v
            JOIN video_artifacts a ON a.video_id=v.id JOIN render_jobs r ON r.job_id=v.job_id WHERE v.id=?''',(video_id,)).fetchone()
        if not v: raise ValueError('A completed, quality-checked generation artifact is required')
        if v['source_clip_id'] not in o.authorized_clip_ids: raise PermissionError('Footage is not authorized for this campaign')
        template=Campaign.model_validate_json(v['template_json'])
        for platform in o.platforms:
            RightsGate(self.db).require_commercial_permission(v['source_clip_id'],commentary_required=template.commentary,platform=platform)
        path=(ROOT/v['media_path']).resolve()
        if not path.is_relative_to((ROOT/'media'/'generated').resolve()) or not path.is_file(): raise ValueError('Video file is missing or unsafe')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=v['content_hash']: raise ValueError('Generated file changed since quality control')
        qc=json.loads(v['qc_json']);metadata=json.loads(v['metadata_json'])
        if not qc.get('passed'): raise ValueError('Video failed technical QC')
        if any('#'+t.lstrip('#') not in metadata['description'] for t in o.required_hashtags): raise ValueError('Required campaign hashtags missing')
        if any(t and t not in metadata['description'] for t in (o.required_attribution,o.required_disclosure)): raise ValueError('Attribution/disclosure requirements missing')
        if o.generation_template:
            expected=o.generation_template
            for field in ('layout','facecam','font_size','commentary','narration','captions','logo','music','music_volume','watermark'):
                if getattr(template,field)!=getattr(expected,field): raise ValueError('Rendered template conflicts with campaign '+field)
            duration=qc.get('media',{}).get('duration')
            if duration is None or not expected.min_duration-.15<=duration<=expected.max_duration+.15: raise ValueError('Campaign duration not met')
        if o.required_logo and not template.logo or o.required_music and not template.music: raise ValueError('Required logo/music missing')
        assignment=conn.execute('SELECT opportunity_id FROM business_assignments WHERE clip_id=?',(v['source_clip_id'],)).fetchone()
        if assignment and assignment[0]!=opportunity_id: raise ValueError('Conflicting sponsorship: source already assigned to another campaign')
        if require_review:
            review=conn.execute('SELECT terms_hash FROM business_reviews WHERE video_id=? AND opportunity_id=?',(video_id,opportunity_id)).fetchone()
            if not review or review[0]!=terms_hash(o): raise ValueError('Caption, commentary, native sound and brief compliance need editorial approval')
        return row,o,v,metadata

    def review(self,oid,video_id,evidence):
        if not evidence.strip(): raise ValueError('Record the compliance review evidence')
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            _,o,_,_=self.verify_video(conn,oid,video_id,False)
            conn.execute('INSERT OR REPLACE INTO business_reviews VALUES(?,?,?,?,?)',(video_id,oid,terms_hash(o),evidence,timestamp()))
            conn.execute("UPDATE business_actions SET status='completed',updated_at=? WHERE dedupe_key=?",(timestamp(),'review:'+oid+':'+video_id))
            conn.commit()
        return {'reviewed':True,'live_publishing_enabled':False}

    def schedule(self,oid,video_id,account_id,due_at=None):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            _,o,v,_=self.verify_video(conn,oid,video_id)
            account=conn.execute('SELECT * FROM business_accounts WHERE id=?',(account_id,)).fetchone()
            if not account or account['status']!='eligible' or account['platform'] not in o.platforms: raise ValueError('Account is not eligible for campaign')
            if account['mode']=='mock' and not o.simulation: raise ValueError('Mock accounts can only simulate explicitly simulated campaigns')
            if account['country'] not in o.countries and 'ALL' not in o.countries: raise ValueError('Account country is ineligible')
            due=float(due_at if due_at is not None else self.clock())
            if due>=o.deadline.timestamp(): raise ValueError('Scheduled time is after the campaign deadline')
            existing=conn.execute('SELECT id,status FROM business_deliveries WHERE opportunity_id=? AND video_id=? AND account_id=?',(oid,video_id,account_id)).fetchone()
            if existing:
                if existing['status'] in ('blocked','failed'):
                    conn.execute("UPDATE business_deliveries SET status='scheduled',attempts=0,available_at=0,due_at=?,terms_hash=?,last_error=NULL WHERE id=?",(due,terms_hash(o),existing['id']))
                    conn.execute("UPDATE business_actions SET status='completed' WHERE delivery_id=? AND kind='blocked'",(existing['id'],));conn.commit()
                    return {'id':existing['id'],'rescheduled':True}
                return {'id':existing[0],'duplicate':True}
            limit=1 if o.marketplace=='musubi' else o.max_submissions
            if limit and conn.execute("SELECT count(DISTINCT video_id) FROM business_deliveries WHERE opportunity_id=? AND status NOT IN('cancelled','rejected','failed')",(oid,)).fetchone()[0]>=limit:
                raise ValueError('Campaign submission limit reached; Musubiclip currently permits only one clip per campaign')
            if conn.execute('SELECT count(*) FROM business_deliveries').fetchone()[0]>=10000: raise ValueError('Delivery cap reached; archive first')
            did=str(uuid4());now=timestamp()
            conn.execute('INSERT OR IGNORE INTO business_assignments VALUES(?,?,?,?)',(v['source_clip_id'],oid,o.sponsor or oid,now))
            conn.execute('''INSERT INTO business_deliveries(id,opportunity_id,video_id,account_id,status,due_at,terms_hash,created_at,updated_at)
                VALUES(?,?,?,?,'scheduled',?,?,?,?)''',(did,oid,video_id,account_id,due,terms_hash(o),now,now))
            self.event(conn,'delivery_scheduled',{'id':did,'simulation':o.simulation});conn.commit()
        return {'id':did,'duplicate':False}

    def _generation(self,conn,eligible,settings):
        # Local work only; marketplace access/submission permission is not inferred from an editing permission.
        today=datetime.fromtimestamp(self.clock(),timezone.utc).date().isoformat()
        count=conn.execute('''SELECT count(*),coalesce(sum(coalesce(m.processing_seconds,nullif(r.resource_seconds,0),120)),0) FROM render_jobs r JOIN processing_jobs j ON j.id=r.job_id
            JOIN business_opportunities o ON o.generation_campaign_id=r.campaign_id LEFT JOIN generated_videos v ON v.job_id=r.job_id
            LEFT JOIN video_artifacts m ON m.video_id=v.id WHERE substr(j.created_at,1,10)=?''',(today,)).fetchone()
        if count[0]>=settings.daily_generation_limit or count[1]>=settings.max_daily_processing_seconds or shutil.disk_usage(self.db.path.parent).free<settings.minimum_free_mb*1024**2: return
        for row,o in eligible:
            if not o.auto_generate or not row['generation_campaign_id']: continue
            template=Campaign.model_validate_json(conn.execute('SELECT config_json FROM campaigns WHERE id=?',(row['generation_campaign_id'],)).fetchone()[0])
            for clip_id in o.authorized_clip_ids:
                assignment=conn.execute('SELECT opportunity_id FROM business_assignments WHERE clip_id=?',(clip_id,)).fetchone()
                if assignment and assignment[0]!=row['id']: continue
                clip=conn.execute('SELECT * FROM discovered_metadata WHERE clip_id=? AND local_path IS NOT NULL AND available=1',(clip_id,)).fetchone()
                if not clip or conn.execute('SELECT 1 FROM generated_videos WHERE source_clip_id=?',(clip_id,)).fetchone(): continue
                try:
                    for platform in o.platforms:
                        RightsGate(self.db).require_commercial_permission(clip_id,commentary_required=template.commentary,platform=platform)
                except PermissionError: continue
                conn.execute('INSERT OR IGNORE INTO business_assignments VALUES(?,?,?,?)',(clip_id,row['id'],o.sponsor or row['id'],timestamp()))
                conn.execute('UPDATE campaigns SET active=0')
                conn.execute('UPDATE campaigns SET active=1 WHERE id=?',(row['generation_campaign_id'],))
                # Existing Step 2 selection applies score/diversity/daily budgets. The pipeline additionally limits source IDs.
                return

    def guard_generation(self,conn,campaign_id,clip_id,scheduling=False,runtime_seconds=None,job_id=None):
        row=conn.execute('SELECT * FROM business_opportunities WHERE generation_campaign_id=?',(campaign_id,)).fetchone()
        if not row: return
        o=Opportunity.model_validate_json(row['config_json'])
        reasons=self.gate(o)
        for platform in o.platforms:
            RightsGate(self.db).require_commercial_permission(clip_id,commentary_required=o.generation_template.commentary if o.generation_template else True,platform=platform)
        if clip_id not in o.authorized_clip_ids: reasons.append('Source is outside campaign-authorized footage')
        assigned=conn.execute('SELECT opportunity_id FROM business_assignments WHERE clip_id=?',(clip_id,)).fetchone()
        if assigned and assigned[0]!=row['id']: reasons.append('Conflicting sponsor assignment')
        if scheduling:
            s=self.settings();today=datetime.fromtimestamp(self.clock(),timezone.utc).date().isoformat()
            counts=conn.execute('''SELECT count(*),coalesce(sum(coalesce(a.processing_seconds,nullif(r.resource_seconds,0),120)),0) FROM render_jobs r
                JOIN processing_jobs j ON j.id=r.job_id JOIN business_opportunities o ON o.generation_campaign_id=r.campaign_id
                LEFT JOIN generated_videos v ON v.job_id=r.job_id LEFT JOIN video_artifacts a ON a.video_id=v.id
                WHERE substr(j.created_at,1,10)=?''',(today,)).fetchone()
            if counts[0]>=s.daily_generation_limit or counts[1]+120>s.max_daily_processing_seconds: reasons.append('Daily generation/resource reservation exhausted')
            if shutil.disk_usage(self.db.path.parent).free<s.minimum_free_mb*1024**2: reasons.append('Free storage limit reached')
        if reasons: raise PermissionError('; '.join(reasons))
        if runtime_seconds is not None:
            s=self.settings();today=datetime.fromtimestamp(self.clock(),timezone.utc).date().isoformat()
            used=conn.execute('''SELECT coalesce(sum(CASE WHEN r.job_id=? THEN r.resource_seconds ELSE coalesce(nullif(r.resource_seconds,0),120) END),0)
                FROM render_jobs r JOIN processing_jobs j ON j.id=r.job_id JOIN business_opportunities o ON o.generation_campaign_id=r.campaign_id
                WHERE substr(j.created_at,1,10)=?''',(job_id,today)).fetchone()[0]
            if used+runtime_seconds>=s.max_daily_processing_seconds or shutil.disk_usage(self.db.path.parent).free<s.minimum_free_mb*1024**2:
                raise PermissionError('Actual daily processing time or storage reserve exhausted')

    def tick(self):
        if self.queue.state()['state']!='running': return
        settings=self.settings()
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT state FROM automation_settings').fetchone()[0]!='running': return
            eligible=[]
            for row in conn.execute('SELECT * FROM business_opportunities LIMIT 500').fetchall():
                o=Opportunity.model_validate_json(row['config_json']);reasons=self.gate(o,settings)
                conn.execute('UPDATE business_opportunities SET state=?,pause_reason=? WHERE id=?',('paused' if reasons else 'eligible','; '.join(reasons) or None,row['id']))
                if reasons:
                    self.action(conn,'campaign_review','Resolve before work: '+'; '.join(reasons),'campaign:'+row['id'],row['id'],url=o.source_url)
                    if row['generation_campaign_id']: conn.execute('UPDATE campaigns SET active=0 WHERE id=?',(row['generation_campaign_id'],))
                else: eligible.append((row,o))
            rankings=self.rankings(conn,[r for r,o in eligible])
            eligible.sort(key=lambda pair:rankings[pair[0]['id']]['score'],reverse=True)
            self._generation(conn,eligible,settings)
            deliveries=conn.execute("SELECT * FROM business_deliveries WHERE status IN('scheduled','retry_scheduled','action_required') AND due_at<=? AND available_at<=? ORDER BY due_at LIMIT 25",(self.clock(),self.clock())).fetchall()
            for d in deliveries:
                try:
                    _,o,_,metadata=self.verify_video(conn,d['opportunity_id'],d['video_id'])
                    if terms_hash(o)!=d['terms_hash']: raise ValueError('Terms changed after scheduling')
                    account=conn.execute('SELECT * FROM business_accounts WHERE id=?',(d['account_id'],)).fetchone()
                    if account['status']!='eligible': raise ValueError('Account status uncertain')
                    if d['status']=='action_required': continue
                    day=datetime.fromtimestamp(self.clock(),timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
                    issued=conn.execute('SELECT count(*) FROM business_deliveries WHERE issued_at>=? AND issued_at<?',(day,day+86400)).fetchone()[0]
                    if issued>=settings.daily_publish_limit: continue
                    if account['mode']=='mock':
                        if not o.simulation: raise ValueError('Simulation boundary mismatch')
                        receipt=MockPublisher(account['platform']).publish(d['video_id'],metadata,d['id'])
                        conn.execute("UPDATE business_deliveries SET status='simulated_published',published_url=?,issued_at=?,updated_at=? WHERE id=?",(receipt['url'],self.clock(),timestamp(),d['id']))
                        self.action(conn,'submission','SIMULATION: confirm a mock campaign submission; no marketplace request is made','submit:'+d['id'],d['opportunity_id'],d['id'],o.submission_url or o.source_url)
                    else:
                        target='https://studio.youtube.com/' if account['platform']=='youtube' else 'https://www.instagram.com/'
                        instruction='Upload the finished video, verify paid-promotion/native-sound settings and required disclosures, then record its public URL. Live API publishing is disabled.'
                        self.action(conn,'upload',instruction,'upload:'+d['id'],d['opportunity_id'],d['id'],target)
                        conn.execute("UPDATE business_deliveries SET status='action_required',issued_at=?,updated_at=? WHERE id=?",(self.clock(),timestamp(),d['id']))
                except (ValueError,PermissionError) as error:
                    conn.execute("UPDATE business_deliveries SET status='blocked',last_error=?,updated_at=? WHERE id=?",(str(error),timestamp(),d['id']))
                    self.action(conn,'blocked',str(error),'blocked:'+d['id'],d['opportunity_id'],d['id'])
                except Exception as error:
                    attempts=d['attempts']+1
                    conn.execute('UPDATE business_deliveries SET status=?,attempts=?,available_at=?,last_error=? WHERE id=?',
                        ('failed' if attempts>=3 else 'retry_scheduled',attempts,self.clock()+min(3600,30*2**attempts),type(error).__name__,d['id']))
                    if attempts>=3: self.action(conn,'blocked','Delivery failed after three attempts; review and reschedule.','blocked:'+d['id'],d['opportunity_id'],d['id'])
            conn.commit()
        # Build review actions for finished videos; unknown copy/ASR confidence never triggers publishing.
        for row,o in eligible:
            with self.db.connect() as conn:
                videos=conn.execute('SELECT id,source_clip_id FROM generated_videos WHERE source_clip_id IN ('+','.join('?' for _ in o.authorized_clip_ids)+')',o.authorized_clip_ids).fetchall() if o.authorized_clip_ids else []
                for v in videos:
                    review=conn.execute('SELECT 1 FROM business_reviews WHERE opportunity_id=? AND video_id=? AND terms_hash=?',(row['id'],v['id'],terms_hash(o))).fetchone()
                    if not review:
                        self.action(conn,'editorial_review','Review captions against audio, original commentary accuracy, sponsor conflict and the full campaign brief. Approve only if compliant.','review:'+row['id']+':'+v['id'],row['id'],url=o.source_url)
                    elif o.auto_queue_delivery:
                        accounts=conn.execute("SELECT id FROM business_accounts WHERE status='eligible'").fetchall()
                        for account in accounts:
                            try: self.schedule(row['id'],v['id'],account['id'])
                            except (ValueError,PermissionError): pass

    def actions(self):
        with self.db.connect() as conn:
            rows=conn.execute('''SELECT a.*,o.title,o.config_json,d.video_id,d.status AS delivery_status,d.estimated_amount,d.published_url,
                v.media_path,va.metadata_json FROM business_actions a LEFT JOIN business_opportunities o ON o.id=a.opportunity_id
                LEFT JOIN business_deliveries d ON d.id=a.delivery_id LEFT JOIN generated_videos v ON v.id=d.video_id
                LEFT JOIN video_artifacts va ON va.video_id=v.id WHERE a.status='open' ORDER BY a.created_at LIMIT 200''').fetchall()
        out=[]
        for r in rows:
            item=dict(r);o=Opportunity.model_validate_json(r['config_json']) if r['config_json'] else None
            if r['kind'] in ('editorial_review','original_review'):
                item['video_id']=r['dedupe_key'].split(':')[-1]
                with self.db.connect() as conn:
                    table='original_artifacts' if r['kind']=='original_review' else 'video_artifacts'
                    artifact=conn.execute('SELECT metadata_json FROM '+table+' WHERE video_id=?',(item['video_id'],)).fetchone()
                item['metadata_json']=artifact[0] if artifact else None
            item.update(deadline=o.deadline.isoformat() if o and o.deadline else None,estimated_potential=reward(o,o.scenario_views) if o and o.scenario_views is not None else None,
                        metadata=json.loads(item['metadata_json']) if item['metadata_json'] else None,simulation=o.simulation if o else False)
            out.append(item)
        with self.db.connect() as conn:
            for notice in conn.execute("SELECT id,dedupe_key,title,details,created_at FROM intervention_notices WHERE status='open' ORDER BY created_at LIMIT 100"):
                out.append({'id':'notice:'+notice['id'],'kind':'account_connection','title':notice['title'],'instruction':notice['details'],
                    'dedupe_key':notice['dedupe_key'],'created_at':notice['created_at'],'target_url':None,'metadata':None,'simulation':False,
                    'opportunity_id':None,'delivery_id':None,'video_id':None})
        return {'batch_hint':'Review these actions together; no external messages or OS notifications are sent','actions':out}

    def complete(self,action_id,published_url=None,submission_ref=None,evidence=''):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            a=conn.execute('SELECT * FROM business_actions WHERE id=?',(action_id,)).fetchone()
            if not a: raise KeyError(action_id)
            if a['status']=='completed': return {'completed':True,'duplicate':True}
            if not a['delivery_id']: raise ValueError('Resolve campaign/editorial review through its dedicated confirmation control')
            d=conn.execute('SELECT * FROM business_deliveries WHERE id=?',(a['delivery_id'],)).fetchone()
            _,o,_,_=self.verify_video(conn,d['opportunity_id'],d['video_id'])
            account=conn.execute('SELECT status FROM business_accounts WHERE id=?',(d['account_id'],)).fetchone()
            if not account or account[0]!='eligible' or terms_hash(o)!=d['terms_hash']: raise ValueError('Account or campaign eligibility changed')
            if a['kind']=='upload':
                if d['status']!='action_required' or not published_url: raise ValueError('A public published URL is required')
                public_url(published_url)
                platform=conn.execute('SELECT platform FROM business_accounts WHERE id=?',(d['account_id'],)).fetchone()[0]
                from urllib.parse import urlsplit
                host=urlsplit(published_url).hostname
                if platform=='youtube' and host not in ('youtube.com','www.youtube.com','youtu.be') or platform=='instagram' and host not in ('instagram.com','www.instagram.com'): raise ValueError('Published URL does not match the account platform')
                conn.execute("UPDATE business_deliveries SET status='published',published_url=?,updated_at=? WHERE id=?",(published_url,timestamp(),d['id']))
                self.action(conn,'submission','Submit this published link through the official campaign portal; confirm acceptance/reference. '+o.submission_requirements,'submit:'+d['id'],d['opportunity_id'],d['id'],o.submission_url or o.source_url)
            elif a['kind']=='submission':
                if not evidence.strip() or not submission_ref: raise ValueError('Submission reference and acceptance evidence are required')
                if d['status'] not in ('published','simulated_published'): raise ValueError('Publish before submitting')
                conn.execute('UPDATE business_deliveries SET status=?,submission_ref=?,updated_at=? WHERE id=?',('simulated_submitted' if o.simulation else 'pending_approval',submission_ref,timestamp(),d['id']))
            else: raise ValueError('This action cannot be dismissed without resolving its cause')
            conn.execute("UPDATE business_actions SET status='completed',updated_at=? WHERE id=?",(timestamp(),action_id))
            self.event(conn,'manual_action_recorded',{'id':action_id,'simulation':o.simulation});conn.commit()
        return {'completed':True}

    def metrics(self,did,views,pool_total,evidence,external_ref):
        if not evidence.strip(): raise ValueError('Qualifying view measurements need evidence')
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            d=conn.execute('SELECT * FROM business_deliveries WHERE id=?',(did,)).fetchone()
            if not d: raise KeyError(did)
            _,o=self._op(conn,d['opportunity_id'])
            estimate=reward(o,views,pool_total)
            old=conn.execute('SELECT * FROM business_metrics WHERE external_ref=?',(external_ref,)).fetchone()
            if old:
                if (old['delivery_id'],old['qualifying_views'],old['pool_total_views'],old['evidence'])!=(did,views,pool_total,evidence): raise ValueError('Measurement reference already belongs to another record')
                return estimate
            if conn.execute('SELECT count(*) FROM business_metrics').fetchone()[0]>=100000: raise ValueError('Measurement cap reached')
            conn.execute('INSERT INTO business_metrics VALUES(?,?,?,?,?,?,?)',(str(uuid4()),did,views,pool_total,evidence,external_ref,self.clock()))
            conn.execute('UPDATE business_deliveries SET qualifying_views=?,pool_total_views=?,estimated_amount=? WHERE id=?',(views,pool_total,estimate.get('net'),did));conn.commit()
        return estimate

    def ledger(self,did,kind,amount,currency,evidence,external_ref):
        amount=Decimal(amount)
        if not amount.is_finite() or amount<0 or not evidence.strip(): raise ValueError('Use a nonnegative amount with payment/approval evidence')
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            d=conn.execute('SELECT * FROM business_deliveries WHERE id=?',(did,)).fetchone()
            if not d: raise KeyError(did)
            _,o=self._op(conn,d['opportunity_id'])
            if currency!=o.currency: raise ValueError('Currency must match campaign; no silent FX conversion')
            if kind=='approved' and d['status'] not in ('pending_approval','simulated_submitted','approved','paid'): raise ValueError('Submission is not awaiting approval')
            old=conn.execute('SELECT * FROM business_ledger WHERE external_ref=?',(external_ref,)).fetchone()
            if old:
                if (old['delivery_id'],old['kind'],Decimal(old['amount']),old['currency'],old['evidence'])!=(did,kind,amount,currency,evidence): raise ValueError('Ledger reference already belongs to another record')
                return {'recorded':False,'simulation':o.simulation}
            if kind=='approved' and conn.execute("SELECT 1 FROM business_ledger WHERE delivery_id=? AND kind='approved'",(did,)).fetchone(): raise ValueError('Approval already recorded; do not count it twice')
            if conn.execute('SELECT count(*) FROM business_ledger').fetchone()[0]>=100000: raise ValueError('Ledger cap reached')
            inserted=conn.execute('INSERT INTO business_ledger VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(external_ref) DO NOTHING',
                (str(uuid4()),d['opportunity_id'],did,kind,str(amount),currency,evidence,external_ref,int(o.simulation),timestamp()))
            if inserted.rowcount and kind=='approved': conn.execute("UPDATE business_deliveries SET status='approved',approved_amount=?,updated_at=? WHERE id=?",(str(amount),timestamp(),did))
            if inserted.rowcount and kind=='received':
                received=sum((Decimal(r[0]) for r in conn.execute("SELECT amount FROM business_ledger WHERE delivery_id=? AND kind='received'",(did,))),Decimal(0))
                if d['approved_amount'] is not None and received>=Decimal(d['approved_amount']):
                    conn.execute("UPDATE business_deliveries SET status='paid',updated_at=? WHERE id=?",(timestamp(),did))
            conn.commit()
        return {'recorded':bool(inserted.rowcount),'simulation':o.simulation}

    def earnings(self):
        with self.db.connect() as conn:
            rows=conn.execute('SELECT * FROM business_ledger LIMIT 100000').fetchall()
            deliveries=[dict(r) for r in conn.execute('''SELECT d.*,o.title,o.marketplace,o.config_json,a.platform FROM business_deliveries d
                JOIN business_opportunities o ON o.id=d.opportunity_id JOIN business_accounts a ON a.id=d.account_id ORDER BY d.created_at DESC LIMIT 10000''')]
        totals={};groups={};formats={};by_delivery={}
        for r in rows:
            bucket=('simulated' if r['simulated'] else 'recorded')+':'+r['currency']
            total=totals.setdefault(bucket,{k:Decimal(0) for k in ('approved','received','fee','processing_cost')})
            total[r['kind']]+=Decimal(r['amount'])
            by_delivery.setdefault(r['delivery_id'],[]).append(r)
        for d in deliveries:
            o=Opportunity.model_validate_json(d['config_json'])
            d['simulation']=o.simulation
            key=(d['opportunity_id'],d['platform'],o.currency,o.simulation)
            group=groups.setdefault(key,{'campaign':d['title'],'platform':d['platform'],'revenue_stream':o.revenue_stream,'currency':o.currency,'simulation':o.simulation,'statuses':{},'estimates':Decimal(0),**{k:Decimal(0) for k in ('approved','received','fee','processing_cost')}})
            group['statuses'][d['status']]=group['statuses'].get(d['status'],0)+1
            if d['estimated_amount'] is not None: group['estimates']+=Decimal(d['estimated_amount'])
            for r in by_delivery.get(d['id'],[]): group[r['kind']]+=Decimal(r['amount'])
            layout=o.generation_template.layout if o.generation_template else 'unclassified'
            f=formats.setdefault(('simulated:' if o.simulation else 'recorded:')+layout,{'reviewed':0,'approved':0})
            if d['status'] in ('approved','paid','rejected'):
                f['reviewed']+=1;f['approved']+=int(d['status'] in ('approved','paid'))
        return {'totals':{k:{key:str(value) for key,value in v.items()} for k,v in totals.items()},'deliveries':deliveries[:500],
                'by_campaign_platform':[{k:str(v) if isinstance(v,Decimal) else v for k,v in g.items()} for g in groups.values()],
                'format_results':formats,'display_limit':500,
                'note':'Estimates, approval and receipt are separate. No real platform analytics or bank sync is connected.'}
