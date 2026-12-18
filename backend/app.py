from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4
import asyncio
import shutil
import sqlite3
import stat

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.database import Database
from backend.process_lock import ProcessLock
from backend.workers.queue import Queue
from backend.workers.runner import run_worker,periodic_service
from backend.workers.downloads import Downloads,AssetDownload
from backend.workers.maintenance import Maintenance
from backend.discovery.engine import DiscoveryEngine
from backend.discovery.routes import discovery_router
from backend.providers.models import ProviderError
from backend.generation.pipeline import Pipeline
from backend.generation.routes import generation_router
from backend.business.service import Business
from backend.business.routes import business_router
from backend.youtube.service import YouTube
from backend.youtube.routes import youtube_router
from backend.youtube.http import APIError
from backend.business.acquisition import Acquisition
from backend.notifications import Notifications
from backend.studio.service import Studio
from backend.studio.social import Social
from backend.studio.routes import studio_router

ROOT = Path(__file__).resolve().parents[1]
TABLES = {'streamers','content_permissions','source_clips','generated_videos','publishing_accounts','scheduled_posts','published_posts','analytics_snapshots','error_logs'}


def storage_size(paths):
    total = 0
    for path in paths:
        try:
            info = path.stat()
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
        except FileNotFoundError:
            continue  # SQLite checkpoints and media cleanup can remove listed files.
    return total


class DemoJob(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['demo_success','demo_fail_once','demo_fail'] = 'demo_success'
    idempotency_key: str = Field(default_factory=lambda: str(uuid4()),min_length=1,max_length=128)
    max_retries: int = Field(default=2,ge=0,le=5)
    retry_delay: float = Field(default=2,ge=0,le=300,allow_inf_nan=False)
    duration: float = Field(default=1,ge=0,le=30,allow_inf_nan=False)


def create_app(db_path=None, worker_enabled=True, port=8765, media_root=None, discovery_providers=None, production=None):
    db = Database(Path(db_path) if db_path else ROOT / 'data' / 'clipflow.db')
    queue = Queue(db)
    discovery = DiscoveryEngine(db,queue,media_root=media_root,providers=discovery_providers)
    pipeline = Pipeline(db,queue)
    business = Business(db,queue)
    acquisition=Acquisition(business,discovery)
    youtube = YouTube(db,queue,business,port)
    notifications=Notifications(business,port)
    studio=Studio(db,queue,business)
    social=Social(studio)
    notifications.social=social
    downloads=Downloads(db,queue)
    maintenance_jobs=Maintenance(db,queue,studio,youtube)
    social.maintenance=maintenance_jobs;youtube.maintenance=maintenance_jobs
    production=(db.path.resolve()==(ROOT/'data/clipflow.db').resolve()) if production is None else production

    @asynccontextmanager
    async def lifespan(app):
        lock = ProcessLock(db.path.with_suffix('.lock'))
        stop, task = asyncio.Event(), None
        publishing_tasks=[]
        try:
            db.migrate()
            if production:
                from backend.production import initialize
                initialize(db)
            queue.recover()
            youtube.recover()
            acquisition.recover()
            with db.connect() as conn:
                interrupted=conn.execute("SELECT id FROM social_outbox WHERE status='sending'").fetchall()
                conn.execute("UPDATE social_outbox SET status='uncertain',last_error='Process interrupted during provider write; reconcile on platform before any retry' WHERE status='sending'")
                for row in interrupted:
                    business.action(conn,'blocked','Social post outcome uncertain after restart; inspect the actual platform before retrying.','social-recovery:'+row['id'])
            from backend.cleanup import cleanup_temporary
            cleanup_temporary(db)
            discovery.permissions.reconcile()
            with db.connect() as conn:
                conn.execute("UPDATE discovery_runs SET status='interrupted',error_code='ProcessRestart',finished_at=? WHERE status='running'",(discovery.clock(),))
            if worker_enabled:
                from backend.studio.wan_dispatch import resume as resume_approved_wan_job
                resume_approved_wan_job()
                task = asyncio.create_task(run_worker(queue,stop,discovery,pipeline,business,youtube,acquisition,notifications,studio,social,downloads,scheduled_services=False,maintenance=maintenance_jobs))
                from backend.studio.transports import publication_tick
                def maintenance():
                    notifications.tick()
                    social.tick(publication=False)
                    maintenance_jobs.schedule_due()
                publishing_tasks=[
                    asyncio.create_task(periodic_service(stop,youtube.tick,2,lambda:youtube.notice('youtube-worker','YouTube worker needs attention','Persistent state retained; inspect the local account connection.'))),
                    asyncio.create_task(periodic_service(stop,lambda:publication_tick(social),2,lambda:studio.action('social-worker','Publishing worker needs attention; persistent outbox retained.'))),
                    asyncio.create_task(periodic_service(stop,maintenance,15)),
                    asyncio.create_task(periodic_service(stop,studio.learning.tick,300,lambda:studio.action('learning-worker','Learning update needs attention; existing strategies and publishing locks retained.'))),
                ]
            app.state.worker_task=task
            yield
        finally:
            stop.set()
            if task:
                await task
            if publishing_tasks:await asyncio.gather(*publishing_tasks)
            lock.close()

    app = FastAPI(title='ClipFlow',version='0.2.0',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None,
                  telemetry={'auto_configure':False,'tracing':False,'metrics':False,'logs':False,'operation_spans':False})
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])
    origins = {f'http://127.0.0.1:{port}',f'http://localhost:{port}', 'http://127.0.0.1:5173'}

    @app.middleware('http')
    async def local_boundary(request: Request, call_next):
        origin = request.headers.get('origin')
        if origin and origin not in origins:
            return JSONResponse({'detail':'Cross-origin access denied'},status_code=403)
        if request.method not in ('GET','HEAD') and request.headers.get('x-clipflow-request') != '1':
            return JSONResponse({'detail':'ClipFlow request header required'},status_code=403)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    @app.exception_handler(ValueError)
    async def conflict(request, exc):
        return JSONResponse({'detail':str(exc)},status_code=409)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({'detail':'Record not found'},status_code=404)

    @app.exception_handler(sqlite3.Error)
    async def database_error(request, exc):
        return JSONResponse({'detail':'Database operation failed; check storage availability and retry.'},status_code=503)

    @app.exception_handler(ProviderError)
    async def provider_error(request,exc):
        return JSONResponse({'detail':str(exc)},status_code=409)

    @app.exception_handler(PermissionError)
    async def permission_error(request,exc):
        return JSONResponse({'detail':'Content permission does not allow this operation'},status_code=403)

    @app.exception_handler(APIError)
    async def google_error(request,exc):
        return JSONResponse({'detail':str(exc)},status_code=409)

    @app.get('/api/health')
    def health():
        with db.connect() as conn:
            result = conn.execute('PRAGMA quick_check').fetchone()[0]
        task=getattr(app.state,'worker_task',None)
        return {'application':'ClipFlow','database':result,'database_name':db.path.name,'production':production,'worker':('enabled' if task and not task.done() else 'unavailable') if worker_enabled else 'disabled','ffmpeg':'available' if shutil.which('ffmpeg') else 'bundled encoder','publishing':'private-first YouTube; public locked by default'}

    @app.get('/api/overview')
    def overview():
        with db.connect() as conn:
            counts = {table:conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in ('source_clips','generated_videos','scheduled_posts','published_posts')}
            counts['failed_jobs'] = conn.execute("SELECT count(*) FROM processing_jobs WHERE status='failed'").fetchone()[0]
            counts['active_jobs'] = conn.execute("SELECT count(*) FROM processing_jobs WHERE status IN ('pending','running','retry_scheduled')").fetchone()[0]
            counts['discovered_creators']=conn.execute('SELECT count(*) FROM creator_profiles').fetchone()[0]
            counts['queued_candidates']=conn.execute("SELECT count(*) FROM candidate_tasks WHERE status='queued'").fetchone()[0]
            counts['rights_blocked']=conn.execute("SELECT count(*) FROM creator_rights WHERE status!='authorized'").fetchone()[0]
            activity = [dict(r) for r in conn.execute('SELECT * FROM error_logs ORDER BY created_at DESC LIMIT 8')]
        size = storage_size(db.path.parent.glob(db.path.name+'*'))
        media = ROOT / 'media'
        size += storage_size(media.rglob('*')) if media.exists() else 0
        return {'automation':queue.state(),'counts':counts,'storage_bytes':size,'free_bytes':shutil.disk_usage(db.path.parent).free,'activity':activity,'publishing_enabled':False}

    @app.post('/api/automation/{action}')
    def control(action: Literal['start','pause','resume','emergency_stop']):
        return queue.control(action)

    @app.get('/api/jobs')
    def jobs(limit: int=Query(100,ge=1,le=200),offset: int=Query(0,ge=0)):
        rows=queue.list(limit,offset)
        with db.connect() as conn:
            renders={r['job_id']:r['name'] for r in conn.execute('SELECT r.job_id,c.name FROM render_jobs r JOIN campaigns c ON c.id=r.campaign_id WHERE r.job_id IN ('+','.join('?' for _ in rows)+')',[r['id'] for r in rows])} if rows else {}
            originals={r['job_id']:r['name'] for r in conn.execute('SELECT o.job_id,n.name FROM original_jobs o JOIN niche_channels n ON n.id=o.channel_id')}
            assets={r['job_id']:dict(r) for r in conn.execute('SELECT job_id,received_bytes,expected_bytes FROM download_jobs')}
            maintenance={r['job_id']:{'display_operation':r['task'],'progress':__import__('json').loads(r['progress_json'])} for r in conn.execute('SELECT job_id,task,progress_json FROM maintenance_jobs')}
        return [r|maintenance[r['id']] if r['id'] in maintenance else r|{'display_operation':'download',**assets[r['id']]} if r['id'] in assets else r|{'display_operation':'original','campaign_name':originals[r['id']]} if r['id'] in originals else r|{'display_operation':'render','campaign_name':renders[r['id']]} if r['id'] in renders else r for r in rows]

    @app.post('/api/downloads',status_code=202)
    def download_asset(body:AssetDownload):return downloads.enqueue(body)

    @app.post('/api/jobs',status_code=201)
    def enqueue(job: DemoJob):
        if production: raise HTTPException(409,'Demonstration jobs are disabled in production')
        return queue.enqueue(job.kind,job.idempotency_key,job.max_retries,job.retry_delay,job.duration)

    @app.post('/api/jobs/retry-failed')
    def retry():
        return {'retried':queue.retry_failed()}

    @app.get('/api/jobs/{job_id}')
    def job(job_id: str):
        return queue.get(job_id)

    @app.post('/api/jobs/{job_id}/cancel')
    def cancel(job_id: str):
        return queue.cancel(job_id)

    @app.get('/api/records/{table}')
    def records(table: str, limit: int=Query(100,ge=1,le=200),offset: int=Query(0,ge=0)):
        if table not in TABLES:
            raise HTTPException(404,'Unknown collection')
        with db.connect() as conn:
            return [dict(r) for r in conn.execute(f'SELECT * FROM {table} ORDER BY created_at DESC LIMIT ? OFFSET ?', (limit,offset))]

    app.include_router(discovery_router(discovery))
    app.include_router(generation_router(pipeline))
    app.include_router(business_router(business,acquisition))
    app.include_router(youtube_router(youtube))
    app.include_router(studio_router(studio,social))
    @app.post('/api/system/shutdown')
    def shutdown():
        callback=getattr(app.state,'request_shutdown',None)
        if callback is None: raise HTTPException(409,'Shutdown is available through the launcher')
        callback()
        return {'shutting_down':True}
    if (ROOT / 'frontend/dist').exists():
        app.mount('/',StaticFiles(directory=ROOT / 'frontend/dist',html=True),name='dashboard')
    return app
