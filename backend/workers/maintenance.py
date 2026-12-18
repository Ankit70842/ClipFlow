"""Persistent bounded audio/research jobs; no arbitrary commands or video rendering."""
import json,time
from uuid import uuid4
from backend.workers.queue import timestamp
from backend.generation.media import Interrupted

class Maintenance:
    def __init__(self,db,queue,studio,youtube):self.db,self.queue,self.studio,self.youtube=db,queue,studio,youtube
    def enqueue(self,task,key,payload):
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT id,status FROM processing_jobs WHERE idempotency_key=?',(key,)).fetchone()
            if old:return {'job_id':old['id'],'status':old['status'],'duplicate':True}
            if c.execute("SELECT count(*) FROM processing_jobs WHERE status IN ('pending','running','retry_scheduled')").fetchone()[0]>=1000:raise ValueError('Queue capacity reached')
            job=str(uuid4());now=timestamp()
            c.execute("INSERT INTO processing_jobs(id,idempotency_key,kind,status,max_retries,retry_delay,duration,available_at,created_at,updated_at) VALUES(?,?,'demo_success','pending',1,60,0,?,?,?)",(job,key,time.time(),now,now))
            c.execute('INSERT INTO maintenance_jobs(job_id,task,payload_json) VALUES(?,?,?)',(job,task,json.dumps(payload)))
            c.commit()
        return {'job_id':job,'status':'pending','duplicate':False}
    def audio(self,video_id,platform):
        from backend.studio.platform_audio import cached,PROFILE
        result=cached(self.db,video_id,platform)
        if result['ready']:return result
        job=self.enqueue('platform_audio','audio:'+result['source_hash']+':'+PROFILE,{'video_id':video_id,'platform':platform})
        return result|job
    def research(self,mode='popular'):
        if mode not in ('popular','recent'):raise ValueError('Select popular or recent approved-creator research')
        from backend.studio.creative import seed
        seed(self.db)
        day=self.studio.governor.day();week=int(time.time()//(7*86400))
        result=self.enqueue('creative_research','creative:'+str(week),{'mode':mode,'max_cases':18,'max_requests':20})
        with self.db.connect() as c:c.execute("INSERT INTO studio_runs VALUES('creative-research',?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",(time.time()+7*86400,))
        return result|{'output':'data/creative-intelligence/latest.json','maximum_cases':18,'daily_software_api_cost_paise':0}
    def schedule_due(self):
        if self.queue.state()['state']!='running':return
        with self.db.connect() as c:
            r=c.execute("SELECT next_run FROM studio_runs WHERE key='creative-research'").fetchone()
            if not r:c.execute("INSERT INTO studio_runs VALUES('creative-research',?,'{}')",(time.time()+7*86400,));return
        if r[0]<=time.time():self.research('recent')
    def is_job(self,jid):
        with self.db.connect() as c:return bool(c.execute('SELECT 1 FROM maintenance_jobs WHERE job_id=?',(jid,)).fetchone())
    def progress(self,jid,progress):
        with self.db.connect() as c:c.execute('UPDATE maintenance_jobs SET progress_json=? WHERE job_id=?',(json.dumps(progress),jid))
    def status(self,jid):
        job=self.queue.get(jid)
        with self.db.connect() as c:r=c.execute('SELECT * FROM maintenance_jobs WHERE job_id=?',(jid,)).fetchone()
        if not r:raise KeyError(jid)
        return job|{'task':r['task'],'progress':json.loads(r['progress_json']),'result':json.loads(r['result_json'])}
    def run(self,job,stop=lambda:False):
        with self.db.connect() as c:r=c.execute('SELECT * FROM maintenance_jobs WHERE job_id=?',(job['id'],)).fetchone()
        payload=json.loads(r['payload_json']);start=time.monotonic()
        def guard():
            if stop() or self.queue.state()['state']!='running' or self.queue.get(job['id'])['status']!='running':raise Interrupted('Maintenance paused; saved results retained')
            if time.monotonic()-start>600:raise TimeoutError('Bounded maintenance time budget exceeded')
            if r['task']=='platform_audio':
                try:self.studio.governor.heavy()
                except InterruptedError as e:raise Interrupted(str(e)) from None
        guard()
        try:
            if r['task']=='platform_audio':
                from backend.studio.platform_audio import run
            else:
                from backend.studio.creative import run
            result=run(self,job,payload,guard)
            with self.db.connect() as c:c.execute('UPDATE maintenance_jobs SET result_json=?,progress_json=? WHERE job_id=?',(json.dumps(result),json.dumps({'stage':'completed'}),job['id']))
            return result
        except Exception as error:
            from backend.youtube.http import APIError
            if isinstance(error,ValueError) or isinstance(error,APIError) and error.code in (400,401,403):
                with self.db.connect() as c:c.execute('UPDATE processing_jobs SET max_retries=0 WHERE id=?',(job['id'],))
            with self.db.connect() as c:
                c.execute('UPDATE maintenance_jobs SET result_json=? WHERE job_id=?',(json.dumps({'error_type':type(error).__name__,'details':str(error)[:600] if isinstance(error,(ValueError,APIError,TimeoutError)) else 'Inspect local task log; source files retained'}),job['id']))
            if not isinstance(error,Interrupted):self.studio.action('maintenance:'+job['id'],'Background '+r['task']+' needs attention: '+type(error).__name__+'. Check its saved result and account connection; no public upload was attempted.')
            raise
