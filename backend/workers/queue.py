"""Durable queue: transactions serialize claims with automation controls."""
from datetime import datetime, timezone
import time
from uuid import uuid4
from backend.database import Database


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class Queue:
    def __init__(self, db: Database, clock=time.time):
        self.db, self.clock = db, clock

    def state(self):
        with self.db.connect() as conn:
            return dict(conn.execute('SELECT * FROM automation_settings WHERE id=1').fetchone())

    def log(self, conn, message, job_id=None, level='info'):
        now = timestamp()
        conn.execute('INSERT INTO error_logs VALUES(?,?,?,?,?,?)',
                     (str(uuid4()), job_id, level, message, now, now))
        conn.execute('DELETE FROM error_logs WHERE id IN (SELECT id FROM error_logs ORDER BY created_at DESC LIMIT -1 OFFSET 2000)')
        conn.execute("DELETE FROM processing_jobs WHERE id IN (SELECT id FROM processing_jobs WHERE status IN('completed','failed','cancelled') ORDER BY created_at DESC LIMIT -1 OFFSET 1000) AND id NOT IN(SELECT job_id FROM generated_videos) AND id NOT IN(SELECT job_id FROM error_logs WHERE job_id IS NOT NULL)")

    def control(self, action):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            state = conn.execute('SELECT state FROM automation_settings WHERE id=1').fetchone()[0]
            transitions = {'start': ('idle', 'emergency_stopped'), 'pause': ('running',), 'resume': ('paused',)}
            if action != 'emergency_stop' and (action not in transitions or state not in transitions[action]):
                raise ValueError(f'Cannot {action} automation while {state}')
            target = {'start': 'running', 'resume': 'running', 'pause': 'paused', 'emergency_stop': 'emergency_stopped'}[action]
            conn.execute('UPDATE automation_settings SET state=?,updated_at=? WHERE id=1', (target,timestamp()))
            if action == 'emergency_stop':
                conn.execute("UPDATE processing_jobs SET status='cancelled',updated_at=? WHERE status='running'", (timestamp(),))
            self.log(conn, f'Automation {target}')
            conn.commit()
        return self.state()

    def enqueue(self, kind, key, max_retries=2, retry_delay=2, duration=1):
        now = timestamp()
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute('SELECT * FROM processing_jobs WHERE idempotency_key=?', (key,)).fetchone()
            if existing:
                if (existing['kind'],existing['max_retries'],existing['retry_delay'],existing['duration']) != (kind,max_retries,retry_delay,duration):
                    raise ValueError('Idempotency key already used with different parameters')
                return dict(existing)
            if conn.execute("SELECT count(*) FROM processing_jobs WHERE status IN ('pending','running','retry_scheduled')").fetchone()[0] >= 1000:
                raise ValueError('Queue limit reached; finish or cancel existing jobs')
            job_id = str(uuid4())
            conn.execute('INSERT INTO processing_jobs(id,idempotency_key,kind,status,attempts,max_retries,retry_delay,duration,available_at,last_error,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                         (job_id,key,kind,'pending',0,max_retries,retry_delay,duration,self.clock(),None,now,now))
            self.log(conn, 'Harmless demonstration job queued', job_id)
            conn.commit()
        return self.get(job_id)

    def schedule_discovery(self,provider_id,force=False):
        from backend.production import enabled
        with self.db.connect() as check:
            if provider_id=='synthetic' and enabled(check): raise ValueError('Synthetic discovery is disabled in production')
        now=self.clock()
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            provider=conn.execute('SELECT * FROM discovery_providers WHERE id=?',(provider_id,)).fetchone()
            if provider is None:
                raise KeyError(provider_id)
            if not provider['enabled'] or provider['mode']=='offline adapter':
                raise ValueError('Provider is disabled or has no authenticated live integration')
            if conn.execute('SELECT state FROM automation_settings').fetchone()[0]!='running':
                raise ValueError('Start or resume automation before discovering')
            existing=conn.execute("SELECT * FROM processing_jobs WHERE operation='discovery' AND provider_id=? AND status IN ('pending','running','retry_scheduled')",(provider_id,)).fetchone()
            if existing:
                return dict(existing)
            if provider['backoff_until']>now:
                if force:
                    raise ValueError('Provider is in backoff; wait until its next allowed request')
                return None
            if not force and provider['next_run']>now:
                return None
            if conn.execute("SELECT count(*) FROM processing_jobs WHERE status IN ('pending','running','retry_scheduled')").fetchone()[0]>=1000:
                raise ValueError('Queue limit reached')
            job_id=str(uuid4())
            created=timestamp()
            conn.execute('''INSERT INTO processing_jobs(id,idempotency_key,kind,status,max_retries,retry_delay,duration,available_at,created_at,updated_at,operation,provider_id)
                VALUES(?,?,'demo_success','pending',3,10,0,?,?,?,'discovery',?)''',
                (job_id,'discovery:'+provider_id+':'+str(uuid4()),now,created,created,provider_id))
            conn.execute('UPDATE discovery_providers SET next_run=?,updated_at=? WHERE id=?',(now+provider['interval_seconds'],created,provider_id))
            self.log(conn,'Discovery job queued: '+provider_id,job_id)
            conn.commit()
        return self.get(job_id)

    def get(self, job_id):
        with self.db.connect() as conn:
            row = conn.execute('SELECT * FROM processing_jobs WHERE id=?', (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            return dict(row)

    def list(self, limit=100, offset=0):
        with self.db.connect() as conn:
            return [dict(r) for r in conn.execute('SELECT * FROM processing_jobs ORDER BY created_at DESC LIMIT ? OFFSET ?', (limit,offset))]

    def claim(self):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT state FROM automation_settings').fetchone()[0] != 'running':
                return None
            from backend.production import enabled
            boundary=" AND ((operation='discovery' AND provider_id!='synthetic') OR EXISTS(SELECT 1 FROM render_jobs r WHERE r.job_id=processing_jobs.id) OR EXISTS(SELECT 1 FROM original_jobs o WHERE o.job_id=processing_jobs.id) OR EXISTS(SELECT 1 FROM download_jobs d WHERE d.job_id=processing_jobs.id) OR EXISTS(SELECT 1 FROM maintenance_jobs m WHERE m.job_id=processing_jobs.id))" if enabled(conn) else ''
            row = conn.execute("SELECT * FROM processing_jobs WHERE status IN ('pending','retry_scheduled') AND available_at<=?"+boundary+" ORDER BY available_at,created_at LIMIT 1", (self.clock(),)).fetchone()
            if row is None:
                return None
            conn.execute("UPDATE processing_jobs SET status='running',attempts=attempts+1,updated_at=? WHERE id=?", (timestamp(),row['id']))
            conn.commit()
        return self.get(row['id'])

    def finish(self, job, interrupted=False, error=None, retry_after=None):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT * FROM processing_jobs WHERE id=?', (job['id'],)).fetchone()
            if current['status'] != 'running':
                return  # Cancellation wins over late completion.
            failed = bool(error) or interrupted or current['kind'] == 'demo_fail' or (current['kind'] == 'demo_fail_once' and current['attempts'] == 1)
            error = error or (('Worker interrupted; recovered safely' if interrupted else 'Synthetic demonstration failure') if failed else None)
            status = ('retry_scheduled' if current['attempts'] <= current['max_retries'] else 'failed') if failed else 'completed'
            delay = min(3600, current['retry_delay'] * 2 ** max(0,current['attempts']-1))
            if retry_after is not None:
                delay=max(delay,min(86400,retry_after))
            if current['operation']=='discovery':
                provider=conn.execute('SELECT backoff_until FROM discovery_providers WHERE id=?',(current['provider_id'],)).fetchone()
                delay=max(delay,provider['backoff_until']-self.clock())
            conn.execute('UPDATE processing_jobs SET status=?,available_at=?,last_error=?,updated_at=? WHERE id=?',
                         (status,self.clock()+delay,error,timestamp(),job['id']))
            original=conn.execute('SELECT 1 FROM original_jobs WHERE job_id=?',(job['id'],)).fetchone()
            render=conn.execute('SELECT 1 FROM render_jobs WHERE job_id=?',(job['id'],)).fetchone()
            download=conn.execute('SELECT 1 FROM download_jobs WHERE job_id=?',(job['id'],)).fetchone()
            maintenance=conn.execute('SELECT task FROM maintenance_jobs WHERE job_id=?',(job['id'],)).fetchone()
            completed=('Platform audio conversion completed' if maintenance['task']=='platform_audio' else 'Creative research completed') if maintenance else 'Original video completed' if original else 'Campaign video completed' if render else 'Asset download completed' if download else 'Discovery job completed' if current['operation']=='discovery' else 'Demonstration job completed'
            self.log(conn,error or completed,job['id'],'error' if failed else 'info')
            if status in ('completed','failed'):
                conn.execute('INSERT OR IGNORE INTO job_notifications(job_id,event) VALUES(?,?)',(job['id'],status))
            conn.commit()

    def recover(self):
        # Called only after the process lock has been acquired, before starting the worker.
        for job in self.list_running():
            self.finish(job, interrupted=True)

    def defer_heavy(self,job_id,reason,delay=60):
        """Gaming/resource deferrals are not failed attempts and survive restart."""
        with self.db.connect() as conn:
            conn.execute("UPDATE processing_jobs SET status='retry_scheduled',attempts=max(0,attempts-1),available_at=?,last_error=?,updated_at=? WHERE id=? AND status='running'",
                (self.clock()+delay,reason[:200],timestamp(),job_id))

    def list_running(self):
        with self.db.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM processing_jobs WHERE status='running'")]

    def cancel(self, job_id):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT status FROM processing_jobs WHERE id=?',(job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            if row['status'] not in ('pending','running','retry_scheduled'):
                raise ValueError('Only active jobs can be cancelled')
            conn.execute("UPDATE processing_jobs SET status='cancelled',updated_at=? WHERE id=?",(timestamp(),job_id))
            self.log(conn,'Job cancelled',job_id)
            conn.commit()
        return self.get(job_id)

    def retry_failed(self):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            retried=0
            for job in conn.execute("SELECT * FROM processing_jobs WHERE status='failed' ORDER BY created_at LIMIT 1000").fetchall():
                available=self.clock()
                if job['operation']=='discovery':
                    provider=conn.execute('SELECT * FROM discovery_providers WHERE id=?',(job['provider_id'],)).fetchone()
                    if not provider['enabled'] or conn.execute("SELECT 1 FROM processing_jobs WHERE provider_id=? AND status IN ('pending','running','retry_scheduled')",(job['provider_id'],)).fetchone():
                        continue
                    available=max(available,provider['backoff_until'])
                conn.execute("UPDATE processing_jobs SET status='pending',attempts=0,last_error=NULL,available_at=?,updated_at=? WHERE id=?",(available,timestamp(),job['id']))
                retried+=1
            self.log(conn,f'Operator retried {retried} failed jobs')
            conn.commit()
            return retried
