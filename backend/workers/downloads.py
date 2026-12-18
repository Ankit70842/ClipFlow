"""Authorized free assets, durable queue, byte checkpoints and hash verification.
No marketplace scraping, credentials, purchases or automatic model installation.
"""
import hashlib,time,re,shutil
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from uuid import uuid4
from pydantic import BaseModel,Field,field_validator
from backend.workers.queue import timestamp
from backend.generation.media import Interrupted

ROOT=Path(__file__).resolve().parents[2]
HOSTS={'huggingface.co','hf.co','xethub.hf.co','github.com','githubusercontent.com','download.blender.org','studio.blender.org','cdn.blender.studio','assets.blender.org'}

def allowed(url):
    p=urlsplit(url);host=p.hostname or ''
    if p.scheme!='https' or p.username or p.password or p.port not in (None,443) or not any(host==h or host.endswith('.'+h) for h in HOSTS):
        raise ValueError('Use an authorized official asset HTTPS host; marketplace sources use the existing permitted import workflow')
    return url

class AssetDownload(BaseModel):
    url:str=Field(max_length=4000)
    expected_bytes:int=Field(gt=0,le=8*1024**3)
    sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    evidence:str=Field(min_length=20,max_length=2000)
    free_authorized_asset:bool
    @field_validator('url')
    @classmethod
    def check_url(cls,v):return allowed(v)
    @field_validator('free_authorized_asset')
    @classmethod
    def check_free(cls,v):
        if not v:raise ValueError('Only explicitly authorized free assets can be queued')
        return v

class Redirects(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        allowed(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

class Downloads:
    def __init__(self,db,queue,root=None,opener=None):
        self.db,self.queue=db,queue;self.root=Path(root or ROOT/'media/downloads').resolve()
        self.opener=opener or build_opener(Redirects())
    def enqueue(self,body):
        key='asset:'+body.sha256
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT id FROM processing_jobs WHERE idempotency_key=?',(key,)).fetchone()
            if old:return {'job_id':old[0],'duplicate':True}
            if c.execute("SELECT count(*) FROM processing_jobs WHERE status IN ('pending','running','retry_scheduled')").fetchone()[0]>=1000:raise ValueError('Queue is full')
            job=str(uuid4());output=self.root/(job+'.asset');now=timestamp()
            c.execute("INSERT INTO processing_jobs(id,idempotency_key,kind,status,max_retries,retry_delay,duration,available_at,created_at,updated_at) VALUES(?,?,'demo_success','pending',2,30,0,?,?,?)",(job,key,time.time(),now,now))
            c.execute('INSERT INTO download_jobs(job_id,url,expected_bytes,sha256,evidence,output_path) VALUES(?,?,?,?,?,?)',(job,body.url,body.expected_bytes,body.sha256,body.evidence,str(output)))
            c.commit()
        return {'job_id':job,'output':str(output),'duplicate':False}
    def is_job(self,job):
        with self.db.connect() as c:return bool(c.execute('SELECT 1 FROM download_jobs WHERE job_id=?',(job,)).fetchone())
    def run(self,job,stop=lambda:False):
        with self.db.connect() as c:r=dict(c.execute('SELECT * FROM download_jobs WHERE job_id=?',(job['id'],)).fetchone())
        output=Path(r['output_path']).resolve()
        if output.parent!=self.root:raise ValueError('Unsafe download destination')
        output.parent.mkdir(parents=True,exist_ok=True);part=output.with_suffix('.part');start=time.monotonic()
        def guard():
            if stop() or self.queue.state()['state']!='running' or self.queue.get(job['id'])['status']!='running':raise Interrupted('Download paused; byte checkpoint retained')
            if time.monotonic()-start>3600:raise TimeoutError('Download time budget exceeded')
        candidate=output if output.exists() else part
        offset=candidate.stat().st_size if candidate.exists() else 0
        if offset>r['expected_bytes']:raise ValueError('Download exceeds declared size')
        if offset<r['expected_bytes']:
            guard();allowed(r['url'])
            with self.opener.open(Request(r['url'],headers={'Range':f'bytes={offset}-','Accept-Encoding':'identity'}),timeout=20) as response:
                append=offset>0 and response.status==206
                if response.status not in (200,206):raise ValueError('Unexpected download response')
                if response.status==206 and not re.match(r'bytes '+str(offset)+r'-\d+/'+str(r['expected_bytes'])+r'$',response.headers.get('Content-Range','')):raise ValueError('Invalid range checkpoint')
                if not append:offset=0
                with part.open('ab' if append else 'wb') as stream:
                    while True:
                        guard();chunk=response.read(1024**2)
                        if not chunk:break
                        if offset+len(chunk)>r['expected_bytes'] or shutil.disk_usage(self.root).free-len(chunk)<2*1024**3:raise ValueError('Download size/storage limit reached')
                        stream.write(chunk);stream.flush();offset+=len(chunk)
                        with self.db.connect() as c:c.execute('UPDATE download_jobs SET received_bytes=? WHERE job_id=?',(offset,job['id']))
            candidate=part
        guard();h=hashlib.sha256()
        with candidate.open('rb') as stream:
            while chunk:=stream.read(1024**2):guard();h.update(chunk)
        if offset!=r['expected_bytes'] or h.hexdigest()!=r['sha256']:
            part.unlink(missing_ok=True)
            raise ValueError('Asset checksum/size failed; rejected')
        if candidate!=output:candidate.replace(output)
        with self.db.connect() as c:c.execute('UPDATE download_jobs SET received_bytes=? WHERE job_id=?',(offset,job['id']))
