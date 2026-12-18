import json
from pathlib import Path
import time
from uuid import uuid4
from backend.discovery.config import DiscoveryConfig
from backend.discovery.permissions import Permissions
from backend.discovery.store import ingest_page
from backend.discovery.selection import select_candidates
from backend.providers.models import ProviderError,RateLimited,DiscoveryInterrupted
from backend.providers.synthetic import SyntheticProvider
from backend.providers.local import LocalMediaProvider,safe_root
from backend.workers.queue import timestamp


class DiscoveryEngine:
    def __init__(self,db,queue,media_root=None,clock=time.time,providers=None):
        self.db,self.queue,self.clock=db,queue,clock
        self.media_root=Path(media_root or Path(__file__).resolve().parents[2]/'media')
        self.providers=providers or {}
        self.permissions=Permissions(db,clock)

    def config(self):
        with self.db.connect() as conn:
            row=conn.execute('SELECT config_json FROM discovery_settings WHERE id=1').fetchone()
        return DiscoveryConfig.model_validate_json(row[0])

    def configure(self,config: DiscoveryConfig):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('UPDATE discovery_settings SET config_json=?,updated_at=? WHERE id=1',(config.model_dump_json(),timestamp()))
            conn.execute('INSERT INTO discovery_config_audit VALUES(?,?,?)',(str(uuid4()),self.clock(),'Discovery preferences updated'))
            conn.execute('DELETE FROM discovery_config_audit WHERE id IN (SELECT id FROM discovery_config_audit ORDER BY changed_at DESC LIMIT -1 OFFSET 200)')
            conn.commit()
        return config.model_dump()

    def configure_provider(self,provider_id,enabled,interval_seconds=1800,local_folder=None):
        from backend.production import enabled as production_enabled
        with self.db.connect() as check:
            if enabled and provider_id=='synthetic' and production_enabled(check): raise ValueError('Synthetic discovery is disabled in production')
        if not 300<=interval_seconds<=86400:
            raise ValueError('Polling interval must be between five minutes and one day')
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            provider=conn.execute('SELECT * FROM discovery_providers WHERE id=?',(provider_id,)).fetchone()
            if not provider:
                raise KeyError(provider_id)
            if enabled and provider['mode']=='offline adapter':
                raise ValueError('Live external adapters cannot be enabled in Step 2')
            config=json.loads(provider['config_json'])
            if local_folder is not None:
                if provider_id not in ('local','submissions'):
                    raise ValueError('This provider does not accept a local inbox')
                folder=safe_root(self.media_root/local_folder,self.media_root)
                config['folder']=str(folder.relative_to(self.media_root.resolve()))
            conn.execute('UPDATE discovery_providers SET enabled=?,interval_seconds=?,config_json=?,updated_at=? WHERE id=?',
                (int(enabled),interval_seconds,json.dumps(config),timestamp(),provider_id))
            if not enabled:
                conn.execute("UPDATE processing_jobs SET status='cancelled',updated_at=? WHERE provider_id=? AND status IN('pending','running','retry_scheduled')",(timestamp(),provider_id))
            conn.commit()
        return self.status()

    def provider(self,provider_id,guard):
        if provider_id in self.providers:
            return self.providers[provider_id]
        with self.db.connect() as conn:
            config=json.loads(conn.execute('SELECT config_json FROM discovery_providers WHERE id=?',(provider_id,)).fetchone()[0])
        if provider_id=='synthetic':
            return SyntheticProvider(clock=self.clock)
        if provider_id in ('local','submissions'):
            return LocalMediaProvider(self.media_root/config.get('folder','inbox' if provider_id=='local' else 'submissions'),
                allowed_root=self.media_root,db=self.db,guard=guard,clock=self.clock,
                provenance='local' if provider_id=='local' else 'submission')
        raise ProviderError('External provider is not connected')

    def discover_now(self,provider_id=None):
        if provider_id:
            return [self.queue.schedule_discovery(provider_id,force=True)]
        with self.db.connect() as conn:
            ids=[r[0] for r in conn.execute('SELECT id FROM discovery_providers WHERE enabled=1')]
        return [self.queue.schedule_discovery(pid,force=True) for pid in ids]

    def schedule_due(self):
        if self.queue.state()['state']!='running':
            return []
        with self.db.connect() as conn:
            ids=[r[0] for r in conn.execute('SELECT id FROM discovery_providers WHERE enabled=1 AND next_run<=? AND backoff_until<=?',(self.clock(),self.clock()))]
        jobs=[]
        for pid in ids:
            try:
                job=self.queue.schedule_discovery(pid)
                if job:
                    jobs.append(job)
            except ValueError:
                continue  # State may have changed since the due scan.
        return jobs

    def run(self,job,stop=lambda:False):
        provider_id=job['provider_id']
        def guard():
            return not stop() and self.queue.state()['state']=='running' and self.queue.get(job['id'])['status']=='running'
        if not guard():
            raise DiscoveryInterrupted('Discovery paused or stopped')
        config=self.config()
        self.permissions.reconcile()
        with self.db.connect() as conn:
            p=conn.execute('SELECT * FROM discovery_providers WHERE id=?',(provider_id,)).fetchone()
            if not p['enabled'] or p['backoff_until']>self.clock():
                raise RateLimited(max(1,p['backoff_until']-self.clock()))
            cursor=p['cursor']
            run_id=str(uuid4())
            conn.execute('INSERT INTO discovery_runs(id,job_id,provider_id,status,started_at) VALUES(?,?,?, ?,?)',(run_id,job['id'],provider_id,'running',self.clock()))
        counts={'pages':0,'discovered':0,'duplicates':0,'selected':0}
        try:
            provider=self.provider(provider_id,guard)
            seen=set()
            for _ in range(config.max_pages):
                if not guard():
                    raise DiscoveryInterrupted('Discovery paused or stopped')
                if cursor in seen:
                    raise ProviderError('Provider repeated a pagination cursor')
                seen.add(cursor)
                page=provider.clips(cursor,config.page_size)
                if len(page.items)>config.page_size:
                    raise ProviderError('Provider exceeded the requested page size')
                if not guard():
                    raise DiscoveryInterrupted('Discovery paused or stopped')
                added,duplicate=ingest_page(self.db,provider_id,page.items,config,self.clock(),guard)
                counts['pages']+=1
                counts['discovered']+=added
                counts['duplicates']+=duplicate
                cursor=page.next_cursor
                with self.db.connect() as conn:
                    conn.execute('UPDATE discovery_providers SET cursor=?,updated_at=? WHERE id=?',(cursor,timestamp(),provider_id))
                if not cursor:
                    break
            if isinstance(provider,LocalMediaProvider) and guard():
                present=provider.inventory()
                with self.db.connect() as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    if guard():
                        for row in conn.execute('SELECT m.clip_id,c.content_hash FROM discovered_metadata m JOIN source_clips c ON c.id=m.clip_id WHERE m.provider_id=?',(provider_id,)).fetchall():
                            if row['content_hash'] not in present:
                                conn.execute("UPDATE discovered_metadata SET available=0,selection_status='unavailable' WHERE clip_id=?",(row['clip_id'],))
                                conn.execute("UPDATE candidate_tasks SET status='blocked',reason='Local source no longer available',updated_at=? WHERE clip_id=? AND status='queued'",(timestamp(),row['clip_id']))
                    conn.commit()
            if guard():
                counts['selected']=select_candidates(self.db,config,self.clock,guard)
            with self.db.connect() as conn:
                conn.execute("UPDATE discovery_providers SET health=?,last_error=NULL,last_success=?,backoff_until=0 WHERE id=?",('continuation pending' if cursor else 'healthy',self.clock(),provider_id))
                conn.execute("UPDATE discovery_runs SET status='completed',pages=?,discovered=?,duplicates=?,selected=?,finished_at=? WHERE id=?",(*counts.values(),self.clock(),run_id))
            self.event(provider_id,'discovery_completed',counts)
            self.prune()
            return counts
        except Exception as error:
            code=type(error).__name__
            retry_after=error.retry_after if isinstance(error,RateLimited) else min(3600,10*2**max(0,job['attempts']-1))
            with self.db.connect() as conn:
                conn.execute('UPDATE discovery_providers SET health=?,last_error=?,backoff_until=? WHERE id=?',('rate limited' if isinstance(error,RateLimited) else 'interrupted' if isinstance(error,DiscoveryInterrupted) else 'error',code,self.clock()+retry_after,provider_id))
                conn.execute("UPDATE discovery_runs SET status='failed',pages=?,discovered=?,duplicates=?,finished_at=?,error_code=? WHERE id=?",(counts['pages'],counts['discovered'],counts['duplicates'],self.clock(),code,run_id))
            self.event(provider_id,'discovery_failed',{'error_code':code,'retry_after':retry_after})
            self.prune()
            raise

    def event(self,provider_id,event,details):
        with self.db.connect() as conn:
            conn.execute('INSERT INTO discovery_events VALUES(?,?,?,?,?)',(str(uuid4()),provider_id,event,json.dumps(details),self.clock()))
            conn.execute('DELETE FROM discovery_events WHERE id IN (SELECT id FROM discovery_events ORDER BY created_at DESC LIMIT -1 OFFSET 2000)')

    def prune(self):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('DELETE FROM discovery_runs WHERE id IN (SELECT id FROM discovery_runs ORDER BY started_at DESC LIMIT -1 OFFSET 1000)')
            conn.execute("DELETE FROM processing_jobs WHERE id IN (SELECT id FROM processing_jobs WHERE status IN('completed','failed','cancelled') ORDER BY created_at DESC LIMIT -1 OFFSET 1000) AND id NOT IN(SELECT job_id FROM generated_videos) AND id NOT IN(SELECT job_id FROM error_logs WHERE job_id IS NOT NULL)")
            conn.commit()

    def status(self):
        self.permissions.reconcile()
        with self.db.connect() as conn:
            providers=[dict(r) for r in conn.execute('SELECT * FROM discovery_providers ORDER BY id')]
            runs=[dict(r) for r in conn.execute('SELECT * FROM discovery_runs ORDER BY started_at DESC LIMIT 20')]
            counts={t:conn.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('creator_profiles','discovered_metadata','candidate_tasks','duplicate_identities')}
        return {'providers':providers,'runs':runs,'counts':counts,'config':self.config().model_dump(),'publishing_enabled':False,'automation':self.queue.state()['state']}

    def clips(self,limit=50,offset=0,search='',category='',language='',rights='',provider='',selection=''):
        self.permissions.reconcile()
        where,params=['1=1'],[]
        for field,value in (('m.category',category),('m.language',language),('r.status',rights),('m.provider_id',provider),('m.selection_status',selection)):
            if value:
                where.append(field+'=?');params.append(value)
        if search:
            where.append('(c.title LIKE ? OR s.display_name LIKE ?)');params.extend(['%'+search+'%']*2)
        base=' FROM discovered_metadata m JOIN source_clips c ON c.id=m.clip_id JOIN streamers s ON s.id=c.streamer_id LEFT JOIN creator_rights r ON r.streamer_id=s.id WHERE '+' AND '.join(where)
        with self.db.connect() as conn:
            total=conn.execute('SELECT count(*)'+base,params).fetchone()[0]
            rows=conn.execute('SELECT m.*,c.title,c.streamer_id,s.display_name,r.status AS rights_status'+base+' ORDER BY m.score DESC,m.clip_id LIMIT ? OFFSET ?',params+[limit,offset]).fetchall()
        return {'total':total,'items':[dict(r)|{'explanation':json.loads(r['explanation_json'])} for r in rows]}

    def creators(self,limit=50,offset=0,search='',category='',language='',rights=''):
        self.permissions.reconcile()
        where,params=['1=1'],[]
        for field,value in (('p.category',category),('p.language',language),('r.status',rights)):
            if value:
                where.append(field+'=?');params.append(value)
        if search:
            where.append('s.display_name LIKE ?');params.append('%'+search+'%')
        base=' FROM creator_profiles p JOIN streamers s ON s.id=p.streamer_id JOIN creator_rights r ON r.streamer_id=s.id LEFT JOIN content_permissions cp ON cp.id=r.permission_id WHERE '+' AND '.join(where)
        with self.db.connect() as conn:
            total=conn.execute('SELECT count(*)'+base,params).fetchone()[0]
            rows=conn.execute('SELECT p.*,s.display_name,r.status AS rights_status,r.platforms_json,r.restrictions,r.attribution,cp.evidence,cp.expires_at'+base+' ORDER BY p.creator_score DESC,s.id LIMIT ? OFFSET ?',params+[limit,offset]).fetchall()
        return {'total':total,'items':[dict(r) for r in rows]}

    def candidates(self):
        self.permissions.reconcile()
        with self.db.connect() as conn:
            return [dict(r) for r in conn.execute('''SELECT t.*,c.title,c.streamer_id,m.score,m.category FROM candidate_tasks t
                JOIN source_clips c ON c.id=t.clip_id JOIN discovered_metadata m ON m.clip_id=t.clip_id ORDER BY t.created_at DESC LIMIT 200''')]
